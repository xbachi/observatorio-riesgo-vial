# Mendoza — Dirección Provincial de Vialidad (parte "ESTADO DE RUTAS DE MENDOZA")

## Qué publica

La DPV de Mendoza publica el parte en `https://www.mendoza.gob.ar/vialidad/reporte/` como **PDF de una
página con nombre fechado**, servido desde CloudFront:

```
https://media.mendoza.gob.ar/informacion-oficial/uploads/sites/20/2026/08/100826Act2-Estado-de-Rutas-Provinciales-.pdf
                                                                          └DDMMYY┘└Act┘
```

El PDF **tiene texto extraíble**: `pdfplumber` lee 5.756 caracteres y una tabla de 29 filas × 4 columnas
en el parte del 10/08/2026. **No hace falta visión ni OCR.** La página embebe además un PNG del mismo
parte (`…-622x1024.png`); se usa el PDF.

Forma del documento (verificada sobre los partes del 23/07, 28/07 y 10/08 de 2026):

```
ESTADO DE RUTAS DE MENDOZA                            ← fila de título (1 columna)
DIRECCIÓN PROVINCIAL DE VIALIDAD                      ← fila de título (1 columna)
Ruta Nacional 40 Malargüe - El Sosneado …: Transitable con extrema precaución …   ← ATENCIÓN (1 columna)
RP 222 Las Leñas: Habilitada de Las Leñas a RN 40 con uso de cadenas …            ← ATENCIÓN (1 columna)

Ruta + tramo descripto  | Carpeta            | Estado                  | Observaciones      ← 4 columnas
RP 220 El Sosneado -    | Enripiado y suelo  | Intransitable por       | Rutas nacionales
De RN 40 al hotel …     | natural.           | nevadas.                | 40 y 144 …

Intransitable                     ← leyenda de color (rojo)
Transitable con precaución        ← leyenda de color (amarillo)

IMPORTANTE. Malargüe: Transitables RP 180, RP 190, RP 189 y RP 221. Con precaución RP 186 por
nevadas … CERRADO hasta el verano próximo: … RP 98 - Laguna del Diamante (San Carlos); RP 222 a
Valle Hermoso; y Paso del Carqueque …                       ← pie IMPORTANTE (prosa, fuera de tabla)
```

## Descubrimiento en dos pasos (nada de URL fija)

El nombre del archivo cambia por fecha y por número de actualización, así que **no hay URL fija**:

1. `GET https://www.mendoza.gob.ar/vialidad/reporte/` con **User-Agent de navegador**.
   Medido el 25/08/2026: con el UA por defecto del proyecto responde **403**; con UA de navegador, **200**.
2. Del HTML se extrae el href del PDF que matchea `DDMMYY[ActN]-Estado-de-Rutas-Provinciales-.pdf` y se
   lo baja con el mismo UA y `Referer` de la página del reporte.

⚠️ **Corrección de un hecho que la sesión anterior dio por verificado:** se había anotado que el media
respondía **403 sin `Referer`**. Medido el 25/08/2026, `media.mendoza.gob.ar` devolvió **200 sin
`Referer`**. Puede ser caché de CloudFront o una regla que cambió. El `Referer` se manda igual —es lo
que haría un navegador y no cuesta nada— pero **no se afirma que sea obligatorio**.

## `publicado_en`: la fecha sale del nombre del archivo

El PDF **no trae encabezado con hora** (a diferencia de Neuquén, que sella
`Actualizada a las 09:30hs. del 21/08/2026`). Lo único fechado es el nombre: `DDMMYY` más un sufijo
`ActN` opcional cuando hay varias actualizaciones el mismo día.

Por eso `publicado_en` = **esa fecha a las 00:00 ART**, y la hora **no se inventa**. `ActN` no se
convierte en hora (no hay tabla que diga a qué hora salió `Act2`); viaja en `id_externo` y en los
metadatos del crudo para que dos actualizaciones del mismo día se distingan. Si algún día el PDF trae
sello horario propio, ese sello manda sobre el nombre.

## Es snapshot

`es_snapshot = True`. El parte publica el **estado completo** de la red que la DPV cubre: una ruta que
figuraba `Intransitable` y ya no aparece con novedad, se normalizó. El runner cierra los ausentes en la
misma corrida, con las tres guardas de siempre (sólo con la corrida en `ok`, nunca con snapshot vacío,
nunca cerrando lo que otra fuente sostiene).

## Cadencia

Diaria, con varias actualizaciones por día cuando el estado cambia (`Act1`, `Act2`…). Se consulta cada
**60 min**, igual que Neuquén: el `contenido_hash` descarta los repetidos sin costo y un documento
idéntico **reafirma** los eventos que sostiene, que es lo correcto para una capa de estado.

## Vocabulario: texto libre, medido, y PROVISIONAL

A diferencia del `T/TCP/TP/I/S-I` de Neuquén, la columna "Estado" de Mendoza es **texto libre**:

| Familia | Ejemplos textuales del parte |
|---|---|
| Intransitable | `Intransitable por nevadas.` |
| Corte declarado | `Corte vial: Serpa a Cervantes y de RP 33/LM a Lamadrid.` |
| Calzada reducida / desvío | `Media calzada y desvío por colectoras, por obras viales.` · `De RP 33 a Lamadrid, desvíos por colectoras.` |
| Restricción vehicular | `Transitable con portación obligatoria de cadenas.` · `Transitable solo 4x4 hasta Arroyo del Yeso.` · `Transitable, uso de cadenas de Infiernillo a RN 40.` |
| Precaución | `Transitable con precaución. Nieve en La Carrera.` · `Con precaución hasta el camping del arroyo Blanco.` · `Precaución: renovación de 100 km de carpeta asfáltica.` |
| Transitable sin novedad | `Transitable.` · `Transitables.` · `Transitable de Uspallata al Cerro 7 Colores.` |

El mapeo se midió con `cosecha/recon/mza_vocabulario.py` sobre **3 partes** (23/07, 28/07 y 10/08 de
2026) y **84 celdas de Estado**, con este resultado (2026-08-25):

```
partes: 3 | celdas de Estado: 84 | clasificadas: 84 (100.0%) | SIN CLASIFICAR: 0
    48  transitable            18  precaucion             8  corte
     4  calzada_reducida        4  restriccion_vehicular  2  intransitable
```

⚠️ **100 % sobre 84 celdas de 3 partes no es un vocabulario cerrado, y el mapeo se declara
PROVISIONAL.** Los 3 partes son de dos meses de invierno: no hay una sola celda de crecida, viento
zonda ni corte por manifestación, así que las ramas de `_causa` que cubren eso **no están medidas, están
escritas**. No se midió sobre más porque no se pudo: ver "Backfill" abajo.

**Una celda que no clasifica no produce observación** y se loguea. Abstención, no invento — mismo
criterio que `S/I` en Neuquén y que `Estado general:` en San Juan.

### El ESTADO manda sobre la causa

`Intransitable por nevadas` sale `corte_total`, **no** `nieve_hielo`. Es la misma regla que
`vialidad_neuquen` y `vialidad_cordoba`, y no es cosmética: el motor fuerza `CRITICAL` sin pasar por el
modelo cuando una **autoridad vial** declara un tipo de `cierre_confirmado.tipos_cierre_vial`, que es
`[corte_total]`. Tipar por la causa hace que la autoridad diga "no transitar" y el sistema lo trate como
una amenaza más a discutir con una probabilidad. La causa no se pierde: viaja en `causa` y en
`descripcion_original`.

## Qué produce observación y qué no

| Parte del documento | ¿Observación? |
|---|---|
| Fila de tabla con Estado clasificable y ruta `RP n`/`RN n` en la primera columna | **Sí** |
| Fila de tabla con Estado `Transitable.` sin novedad | **No** — es el estado normal; su ausencia del conjunto con novedad es lo que dispara el cierre por snapshot |
| Fila de tabla sin número de ruta (`Dique El Carrizal`, `Caverna de las Brujas`, `Castillos de Pincheira`) | **No** — circuito turístico o destino sin ruta numerada. Ver abajo |
| Filas de ATENCIÓN de arriba (1 sola columna) | **Sí**, sólo si nombran una ruta **y** un estado explícito |
| Leyenda de colores (`Intransitable`, `Transitable con precaución` sueltas) | **No** — es la referencia del color, no un hecho |
| Pie `IMPORTANTE` | **Sólo** las rutas explícitamente numeradas del bloque `CERRADO hasta el verano próximo` |
| Resto de la prosa del pie (`Malargüe: Transitables RP 180…`) | **No** — es un conjunto sin corte que reportar |

### Limitación medida: la columna "Observaciones" no decide, y a veces dice más

El tipo sale **sólo** de la columna "Estado". Eso deja pasar cortes que la fuente escribió en
"Observaciones": en el parte del 10/08, la RN 143 tiene `Estado = Precaución: renovación de 100 km de
carpeta asfáltica.` (⇒ `obra`) mientras "Observaciones" dice `…corte total de Bertani a Zamarbide; y en
RN 143 y RP 157`. **Es un corte real que sale tipado como obra.**

No se arregla leyendo también "Observaciones" para decidir el tipo, y la razón es la misma que hace que
el estado mande: "Observaciones" mezcla el hecho de esta fila con contexto de otras rutas (ahí mismo
nombra la RP 157, que no es la fila), y tipar por ella mandaría el corte a la ruta equivocada. El texto
completo **no se pierde** —viaja en `causa` y en `descripcion_original`—, y el arreglo correcto necesita
partir la observación por tramo, que sin km no se puede. Queda anotado, contado y sin arreglar.

**Los destinos sin ruta numerada no producen observación** aunque el parte les asigne estado: sin número
de ruta la observación no tiene a qué tramo de `red_vial` colgarse, y adivinar la ruta que lleva a
"Caverna de las Brujas" es exactamente el error que se documentó en Neuquén con `N013 = Paso Icalma`
(cuatro de cinco códigos acertaban y el quinto mandaba el corte a otro camino). Se cuentan y se loguean.

**El pie `IMPORTANTE` produce observación para los `CERRADO` estacionales** porque ahí sí hay ruta
numerada y estado explícito (`RP 98`, `RP 222`). Su `vigencia_hasta` queda en `NULL`: "hasta el verano
próximo" no es una fecha, y convertirlo en una lo inventaría. Que sean cierres largos ya lo maneja la
regla de vencimiento (el parte los republica todos los días y eso los reafirma).

## Sin km, sin LLM

- **Sin LLM.** La tabla es estructurada y el vocabulario, aunque libre, es acotado y se clasifica con
  regex. Cero tokens.
- **Sin km.** La ubicación es "de X a Y" **por lugares**, nunca por progresiva: `km_desde` y `km_hasta`
  van `NULL`. Misma limitación de dedup que Neuquén, Santa Cruz y San Juan — con `provincia='Mendoza'` y
  sin km ni geometría, la dedup consolida **todos los tramos de una misma ruta en un solo evento**. La
  explicación completa y medida está en [`../neuquen/FUENTE.md`](../neuquen/FUENTE.md), sección
  "Limitación conocida y medida".

⚠️ Y vale la trampa de siempre: `red_vial.ruta` **no incluye la provincia**, así que `RP 22` de Mendoza
comparte clave con la RP22 de otras provincias. Por eso toda observación sale con `provincia='Mendoza'`.

## Restricciones vehiculares (cadenas, 4x4)

El parser **no reimplementa** la extracción de tonelaje / cadenas / clase: eso lo hace
`core/restricciones.restriccion_explicita`, que es el único extractor determinista de las tres columnas
de la migración 069. El parser sólo le pasa el texto y rellena lo que quedó vacío.

## Backfill: no confirmado, y el 403 no distingue

- `wp-json/wp/v2/media` del multisite responde **403 en las cuatro rutas probadas**
  (`/wp-json/`, `/vialidad/wp-json/`, `/informacion-oficial/wp-json/`, con y sin `search`).
- El corpus se armó por **fuerza bruta** sobre el patrón `DDMMYY[ActN]` — 248 URLs probadas sobre julio
  y agosto de 2026, más 93 sobre abril–junio. Encontró **3 partes**: `230726`, `280726`, `100826Act2`.
- ⚠️ **CloudFront devuelve 403 también para un objeto inexistente**, así que un 403 **no distingue "no
  existe" de "prohibido"**. Lo que se publica es cuántos partes se consiguieron, **no cuántos hay**.
  Que abril–junio dieran cero **no prueba** que no haya partes de esos meses: puede ser otro patrón de
  nombre. Es una hipótesis sin verificar.

Mientras el corpus sea chico, el mapeo se sigue midiendo con las corridas diarias y el **DLQ de parseo**
atrapa lo que el parser no entienda.

## Frescura: la pregunta abierta del canal WhatsApp

El 25/08/2026 la página del reporte servía el parte del **10/08** mientras el circuito de WhatsApp
(AFE / Ministerio de Seguridad) tenía el del **25/08**. Puede ser rezago real de la web o caché de CDN:
**no está medido**.

La fuente arranca **sólo web**. Tras ~1 semana de corridas se mide, sobre `raw_documents`, la distancia
entre la fecha del parte y el día de captura, y **recién ahí** se decide si hace falta un canal manual
(carpeta vigilada tipo `job_cipet`). El resultado se anota acá.

La consulta, para que no haya que volver a derivarla:

```sql
-- Distancia entre la fecha del parte y el día en que lo capturamos.
-- `raw_documents` NO tiene columna `id_externo`: la fecha del parte vive en los
-- metadatos que escribe la fuente (`parte_fecha`, sacada del nombre del archivo).
SELECT date(rd.capturado_en AT TIME ZONE 'America/Argentina/Buenos_Aires')      AS dia_captura,
       rd.metadatos->>'actualizacion'                                           AS act,
       date(rd.capturado_en AT TIME ZONE 'America/Argentina/Buenos_Aires')
         - date((rd.metadatos->>'parte_fecha')::timestamptz
                AT TIME ZONE 'America/Argentina/Buenos_Aires')                  AS dias_de_atraso
  FROM raw_documents rd
  JOIN sources s ON s.id = rd.source_id
 WHERE s.clave = 'vialidad_mendoza'
   AND rd.metadatos->>'parte_fecha' IS NOT NULL
 ORDER BY 1 DESC;
```

Si la mediana de `dias_de_atraso` se queda cerca de 0, la web va al día y **no hace falta ningún canal
manual**. Si se queda alta y estable mientras el WhatsApp trae partes más nuevos, es rezago real y ahí
sí se diseña la carpeta vigilada.

> **Frescura medida:** _pendiente — se completa a partir del 2026-09-01._

## Fuera de alcance: los PDF "PRONOSTICOS" de la AFE

Por el mismo canal llegan a diario PDFs de pronóstico del SMN a 7 días por localidad. **No se ingieren**:
es el mismo pronóstico del SMN que ya tenemos con mejor estructura (grilla Open-Meteo sobre `red_vial`,
alertas del SMN, umbrales oficiales regionalizados). Decidido con el usuario el 25/08/2026.

## Legal

Sitio oficial del Gobierno de Mendoza. `reuso_comercial` y `redistribucion` quedan en `desconocido`
hasta relevarlos, y **`desconocido` no es `permitido`** (migración 085).
