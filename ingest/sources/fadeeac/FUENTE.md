# FUENTE: `fadeeac` — Restricciones a la circulación (FADEEAC)

- **API**: `https://www.fadeeac.org.ar/wp-json/wp/v2/pages?slug=restricciones-a-la-circulacion`
  (WordPress REST, sin auth, HTTP 200). Devuelve una lista de 1 elemento.
- **Página pública**: `https://www.fadeeac.org.ar/restricciones-a-la-circulacion/`
- **Categoría de confianza**: `gremial` (0.50 de base). FADEEAC **republica**: el emisor
  oficial es la Agencia Provincial de Transporte, y quien lo publica con fecha propia es la
  DVBA (ver `sources/dvba/FUENTE.md`).
- **Linaje**: `linaje_raiz = 'dvba'` (migración 067). Consecuencia concreta: cuando esta
  fuente y `dvba` caen en el mismo evento **no suman `bonus_fuente_extra`**, porque no son
  dos testigos sino una noticia leída dos veces. Sigue valiendo la pena ingerirla (llega con
  otra latencia y a veces primero), pero no infla la confianza.
- **Frecuencia**: 720 min. Son anuncios que cambian poco; se publican con días de antelación.
- **Sin LLM**: las dos tablas son estructuradas y de vocabulario cerrado. Costo US$ 0.

## Por qué se prefiere la API al HTML

La página renderizada son ~200 KB de markup de Avada/Fusion. La API devuelve el mismo
contenido en `content.rendered` (~14.600 chars) **más `modified`**, que es el dato que hace
posible versionar. No hay fallback al HTML: si la API cambia de slug o se cierra, la corrida
falla con un error explícito en vez de scrapear a ciegas.

## `modified` va DENTRO del contenido hasheado

**Es una única página que se sobreescribe, sin historial ni permalinks por edición.** Si el
`DocumentoCrudo` hasheara sólo el HTML, dos publicaciones distintas con el mismo cuerpo
(el mismo feriado otro año, o una corrección que no toca las tablas) colapsarían en un
único `raw_documents` y **perderíamos la evolución de la restricción**.

Por eso `contenido_texto` es un JSON con `{id, modified, modified_gmt, link, html}`. Cada
versión publicada queda como un crudo distinto.

Se guarda un JSON **curado** y no el payload entero de WordPress a propósito: el payload
trae `_links`, `yoast_head`, etc., que cambian solos y generarían crudos nuevos espurios.

## Estructura del contenido (verificado 2026-08-15, `modified` 2026-08-10T11:17:01)

Dos `<table>`, ubicadas **por su cabecera**, nunca por posición:

1. `FECHA | HORARIO | SENTIDO DE FLUJO VEHICULAR` — 3 filas:
   - `Viernes 14 de agosto` / `De 18:00 a 23:59` / `ASCENDENTE (SALIDA)`
   - `Sábado 15 de agsoto` / `De 06:00 a 14:00` / `ASCENDENTE (SALIDA)`  ← **errata del original**
   - `Lunes 17 de agosto` / `De 14:00 a 23:59` / `DESCENDENTE (REGRESO)`
2. `RUTA PROVINCIAL | TRAMO` — 8 filas: `Autopista Bs.As. – La Plata`, `RP N.º 2 (Autovía 2)`,
   `RP N.º 11`, `RP N.º 36`, `RP N.º 56`, `RP N.º 63`, `RP N.º 74`, `RP N.° 88`.

Más un párrafo con el **umbral de 7 toneladas** y un `<ul>` con **12 excepciones** por tipo
de carga.

## Producto cartesiano: una observación por (ventana × ruta)

La restricción aplica a **todas** las rutas en **todas** las ventanas, así que se emite una
`Observacion` por combinación: 3 × 8 = **24**. No se agrupa a propósito: cada ventana futura
tiene que poder contarse por separado como evento anticipado.

## Fechas: erratas y heurística del año

- **Meses tolerantes a erratas** (`mes_por_nombre`): exacto → tabla de variantes
  (`setiembre`, `sept`, `ago`…) → **distancia de edición (Levenshtein propio)** con umbral 2.
  `agsoto` → `agosto` (distancia 2).
  **Regla de mínimo único**: si dos meses empatan en la distancia mínima devuelve `None`.
  Es imprescindible porque `mayo` y `marzo` están a distancia 2 entre sí.
- **Si una fecha no se entiende, `vigencia_desde = None`, se loguea y se cuenta en
  `ingestion_runs.nota`. Nunca se inventa una fecha.**
- **Heurística del año** (`anio_probable`): la celda casi nunca trae el año. La referencia es
  `modified`. Se prueban los tres años vecinos (`año-1`, `año`, `año+1`) y gana el que deja la
  fecha **más cerca** de la publicación; a igual distancia gana el futuro, porque FADEEAC
  publica antes del fin de semana largo, no después.
  Si la celda trae año explícito, gana el explícito.

  Antes la regla era "el año de `modified`, o el siguiente si la fecha quedó más de 30 días en
  el pasado". Como la página es **una sola que se sobreescribe**, `modified` avanza mientras
  las filas siguen nombrando el finde ya pasado: `"Viernes 14 de agosto"` con
  `modified = 2026-09-20` daba **2027-08-14**, once meses en el futuro. Eso genera una
  restricción fantasma con ~8.700 h de anticipación que sola arruina el promedio de la métrica
  de anticipación. Elegir el año más cercano cubre los dos casos reales (la página que sigue
  publicada después del finde largo y el feriado de enero anunciado en diciembre) sin
  constantes mágicas.

## Mapeo

| Campo | Origen |
|---|---|
| `tipo` | siempre `restriccion_vehicular` |
| `severidad` | siempre `media` |
| `ruta` | celda RUTA vía `core.geo.normalizar_ruta` (`RP N.º 2 (Autovía 2)` → `RP2`) |
| `km_desde` / `km_hasta` | `kms_de_tramo` sobre la celda TRAMO: parte por el primer «hasta» y lee cada mitad por separado, así el km cae del lado que la celda le asigna. El extremo sin km explícito queda en `None` (ver abajo) |
| `sentido` | `ASCENDENTE (SALIDA)` → `ascendente`; `DESCENDENTE (REGRESO)` → `descendente` |
| `vigencia_desde` / `hasta` | fecha + horario en ART (si el fin < inicio, cruza medianoche) |
| `causa` | **umbral de toneladas + las 12 excepciones**, completas |
| `restriccion_tonelaje_max_kg` | el mismo umbral de `causa`, en kilogramos enteros (`mayor a 7 toneladas` → `7000`). `None` si el párrafo no trae cifra: nunca se elige un umbral típico (migración 069) |
| `restriccion_clase_vehiculo` | `pesado` si el párrafo dice «vehículos de transporte de cargas». Se lee del texto, no se cablea: si la página deja de decirlo, queda `None` |
| `restriccion_cadenas` | siempre `None`: FADEEAC restringe cargas en rutas de la Costa Atlántica y nunca habla de cadenas. `None` = la fuente no dice nada, **no** «no se exigen» |
| `provincia` / `jurisdiccion` | `Buenos Aires` / `provincial` |
| `id_externo` | `{modified}|{fecha}|{ruta}|{sentido}` |
| `lat` / `lon` | siempre `None`: la geometría la deriva el dedup de `mojones_km` |

### Un solo km declarado no es un tramo de un punto

La celda de TRAMO casi nunca declara los dos extremos en kilómetros: lo normal es que uno sea
un lugar y el otro un mojón («Desde intersección con RP N.º 36 (Pipinas) hasta el Km. 537
(Chapadmalal)»). Leyendo min/max sobre la celda entera esos casos daban `km_desde = km_hasta`
y en la base quedó **RP11 con 537 en los dos extremos**: un tramo de ~400 km declarado como si
empezara y terminara en el mismo mojón. `kms_de_tramo` parte por el «hasta» y deja en `None`
el extremo que la celda no expresa en kilómetros — **no se inventa el otro punto**.

Consecuencia conocida: con `km_desde = NULL` el evento no recibe geometría
(`core.geo.geom_por_ruta_km` exige `km_desde`). Hoy no cambia nada porque `mojones_km` no
tiene rutas provinciales y estos eventos ya venían sin `geom`.

**El umbral y las excepciones no se pierden**: para una flota, saber que transporta leche
cruda, animales vivos o combustible cambia por completo la decisión.

## `AU BS.AS.-LA PLATA`

La Autopista Buenos Aires – La Plata no tiene número de ruta. Sin un alias, el fallback de
`normalizar_ruta` devolvía strings distintos por fuente (`AUTOPISTABS.AS.–LAPLATA` desde
FADEEAC, `AUTOPISTABUENOSAIRES–LAPLATA` desde DVBA) y el dedup **nunca** cruzaba las dos.
El alias vive en `core/geo.py` (`_ALIAS_RUTAS`) junto con `Autovía 2` → `RP2`.
