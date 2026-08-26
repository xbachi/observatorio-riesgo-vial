# Fuentes provinciales de estado de rutas — relevamiento verificado

Todo lo de acá se probó **en vivo el 2026-08-21** con `curl` y UA identificable. Lo que no se pudo
verificar dice "no verificado", no un supuesto. Un relevamiento previo (hecho por otra vía) proponía cinco
fuentes; **dos se sostuvieron, dos no existen como se describían y una está caída**. Queda escrito porque
una fuente que no sirve es información igual de valiosa que una que sí.

## Implementadas

### Neuquén — DPV · `vialidad_neuquen` (migración 122)
`w2.dpvneuquen.gov.ar/ParteDiario.pdf`. PDF en URL fija, 9 páginas, **sello propio en el encabezado**
(`Información Actualizada a las 09:30hs. del 21/08/2026`), tabla estructurada y vocabulario cerrado
(`T/TCP/TP/I/S-I`). Cubre red provincial + nacionales de la provincia + 5 pasos internacionales.
Medido: 74 tramos con novedad, 3 intransitables. Ver `ingest/sources/provincias/neuquen/FUENTE.md`.

**Trampa encontrada y evitada**: en la tabla de pasos la primera columna se titula *Descripción*, no
*Ruta*, y sus códigos no son todos rutas nacionales — `N013` es Paso Icalma y **`RN13` no existe en
`red_vial`**. Cuatro de cinco coinciden con la nacional correcta, pero acertar cuatro de cinco no es un
mapeo: los pasos salen sin ruta.

### Santa Cruz — AGVP · `vialidad_santa_cruz_agvp` (migración 123)
`transitabilidad.agvp.gob.ar/api.php`. **La mejor fuente vial provincial del país**: JSON con
**LineString por tramo**, 167 tramos, 7 distritos, sello por distrito, catálogo cerrado de 6 estados.
Medido: 141 observaciones, 11 intransitables, **todas con geometría**.

**Hallazgo que contradice el relevamiento previo**: los PDF de `agvp.gob.ar/PartesDiarios/*.pdf`, que se
proponían como "fuente ideal por URL fija", servían el 2026-08-21 el parte del **09/08** — 12 días viejo —
mientras la API daba el de las 08:53 de ese mismo día. Y su tabla escribe el número de ruta **en vertical**
(`3 ° N c. a N` = R.N. N°3), que `pdfplumber` mezcla. Una URL fija que sirve un documento viejo no es una
fuente fresca. El histórico existe del lado del servidor (`api.php?cmd=admin/partes&historico=true`) pero
devuelve `401 Sesión expirada`: no se intenta rodearlo.

## Probadas y descartadas

| Fuente | Qué se afirmaba | Qué se midió |
|---|---|---|
| **Chubut — AVP** `avp.chubut.gov.ar/estado-de-rutas/` | "HTML con estado por tramo, HABILITADA CON PRECAUCIÓN / CORTADA" | Ver la sección corregida más abajo: **sí publica el parte, como MAPA EN JPG**, no como HTML. |
| **Chubut — "API JSON"** `ciencia.chubut.gov.ar/api-situacion` | "posible API JSON, sería la ingesta más limpia" | Es la página institucional de la **Secretaría de Ciencia y Tecnología**, HTML de 25 KB. No es una API de rutas. |
| **Río Negro** `vialidad.rionegro.gov.ar` | "artículos numerados = histórico navegable; app AppSheet" | El sitio entero devuelve **HTTP 500** (home y `/articulo/25158`). Wayback tiene 844 capturas de `/articulo/*` (2024–2026), así que el histórico existe; **queda pendiente reintentar cuando el sitio vuelva**. |
| **Neuquén** `parteopendata/` | "endpoint hermano / dataset abierto" | HTML de **763 bytes** casi vacío. No es un dataset. |
| **rutas.ar** | "espejo que consume datos de Vialidad Nacional" | Responde 200 pero no expone su fuente de datos en el HTML; sólo enlaza a `argentina.gob.ar/vialidad-nacional`. Tercero sin contrato. |
| **La Pampa** `dpv.lapampa.gob.ar/servicios/estados.avfp` | "buscador HTML, robots.txt restrictivo" | Responde 200 (18 KB). **0 capturas en Wayback.** No se implementó: falta verificar si el buscador expone el parte completo sin interacción. |

## Sobre el histórico por Wayback (lo que el relevamiento dejó pendiente)

Consultas CDX ejecutadas (versiones de contenido distintas, `collapse=digest`, sólo `200`):

| URL | Versiones | Por año |
|---|---|---|
| `w2.dpvneuquen.gov.ar/ParteDiario.pdf` | **57** | 2018:4 · 2019:3 · 2020:10 · 2021:11 · 2022:13 · 2023:7 · 2024:6 · 2025:1 · 2026:2 |
| `agvp.gob.ar/PartesDiarios/PartesNacionales.pdf` | **2** | 2024:2 |
| `agvp.gob.ar/PartesDiarios/PartesProvinciales.pdf` | **2** | 2024:2 |
| `avp.chubut.gov.ar/estado-de-rutas/` | **22** | 2019–2026, ≤4 por año |
| `dpv.lapampa.gob.ar/servicios/estados.avfp` | **0** | — |
| `policiacordoba.gov.ar/caminera/estado-de-las-rutas` | **61** | 2018–2026, pico 22 en 2024 |
| `vialidad.rionegro.gov.ar/articulo/*` | **844** | 2024:57 · 2025:488 · 2026:299 |

**Conclusión**: salvo Río Negro, reconstruir duración de cortes desde Wayback sobre estas URLs es inviable
— 57 snapshots en 8 años son ~7 por año, y un corte dura horas o días. Esto confirma por otro camino lo
que midió `cosecha/SESGO.md` con los pasos internacionales: **la duración de cortes no se recupera de la
web abierta; se acumula hacia adelante.** Estas dos fuentes nuevas son exactamente eso — acumulación
prospectiva —, y su valor está en que empiezan a correr hoy, no en lo que puedan contar del pasado.

## Lo que queda pendiente

- **Río Negro**: reintentar cuando el sitio deje de dar 500. Sus 844 capturas de artículos son el único
  histórico provincial navegable que se encontró en todo el país.
- **La Pampa**: verificar si el buscador devuelve el parte completo en un GET.
- **Licencias**: las dos fuentes nuevas quedan en `reuso_comercial='desconocido'` y
  `redistribucion='desconocido'`. **`desconocido` no es `permitido`** (migración 085); van al relevamiento
  de `docs/licencias_fuentes.md`.

## Hallazgo colateral: 30 eventos activos subreportan la severidad de su propia evidencia

Al verificar la primera corrida de Neuquén apareció esto, que **no es de esas fuentes sino general**:
`core/dedup.py` consolida la severidad del evento con `_primero_no_nulo(filas, "severidad")`, sobre filas
ordenadas por `(categoria_confianza='oficial') DESC, creado_en DESC`. Cuando un evento junta varias
observaciones, el evento se queda con la severidad de la más reciente de fuente oficial — que **puede ser
más baja** que la que otra observación viva del mismo evento está afirmando.

Medido sobre la base el 2026-08-21:

```sql
WITH m AS (SELECT event_id, max(severidad) AS max_obs FROM observations
           WHERE event_id IS NOT NULL GROUP BY 1)
SELECT e.severidad || ' <- ' || m.max_obs, count(*) FROM events e JOIN m ON m.event_id = e.id
WHERE e.severidad < m.max_obs AND e.estado = 'activo' GROUP BY 1;
```

| Evento dice | Su evidencia dice | Casos activos |
|---|---|---|
| `media` | `alta` | 13 |
| `baja` | `media` | 12 |
| `baja` | `alta` | **5** |

30 eventos activos en total (sobre 373), más 18 ya vencidos.

**No se cambió.** Un evento nunca debería reportar menos severidad que la máxima que alguna observación
viva sostiene, pero corregirlo sube la severidad de 30 eventos activos de golpe, y una alerta es un
**cambio de estado** de una amenaza (`core/alertas.py`): el arreglo puede disparar una tanda de alertas
de una vez. Es una decisión aparte, con su propia medición previa de cuántas alertas produciría.

## Efecto en el catálogo negativo (`fuentes_viales`)

Las dos fuentes entran en `ingest/config/no_impactos.yaml → fuentes_viales` por el mismo criterio que
`vialidad_cordoba`: publican **hechos de calzada** (transitable / con precaución / intransitable) por
tramo, a diario. Sin eso, un tramo que la AGVP mira todos los días figuraba como **ciego**, y el catálogo
no podía escribir ahí un `sin_impacto` aunque hubiera quien mirara — que es justamente lo que esa lista
decide.

Medido antes y después de `cli.py impactos vigilancia`:

| Provincia | Tramos en `red_vial` | Vigilados antes | Vigilados después |
|---|---|---|---|
| Santa Cruz | 933 | **121 (13 %)** | **920 (99 %)** |
| Neuquén | 676 | 620 (92 %) | 620 (92 %) |

Total nacional: 5.211 de 20.345 tramos observables (25,6 %). Neuquén no se movió porque ya estaba cubierta
por `ruta0` y los pasos; el salto es todo de Santa Cruz, y viene de que su fuente publica geometría (1.298
pares tramo↔observación en una sola corrida).

Ojo con lo que **no** significa: 99 % de tramos *observables* no es 99 % de tramos *observados*. Quiere
decir que ahí un `sin_impacto` ya no sería falso; sigue haciendo falta que el umbral se cruce y que la
fuente no reporte nada para que se escriba el 0.


## CORRECCIÓN — Chubut sí publica el parte, como imagen

Lo primero que escribí acá estaba **mal**, y el error es instructivo: busqué el dato en el HTML y en el
`entry-content` de WordPress, no lo encontré, y concluí "no hay datos". Lo que hay es un **mapa provincial
en JPG** embebido en esa misma página, con el estado **codificado en el color de cada traza**. Un `curl`
del HTML no lo ve porque el HTML sólo tiene el `<img>`.

Es el mismo error que este proyecto se toma el trabajo de evitar en los datos: **un cero no es una
ausencia**. "No lo encontré con la herramienta que usé" no es "no existe".

### Qué publica exactamente

`https://www.avp.chubut.gov.ar/estado-de-rutas/` → `<figure class="wp-block-gallery">` con un JPG de
1.080×757 px (~300 KB en su versión original; la que sirve la página es la de 1.024 px). El mapa dice
`ESTADO DE RUTAS / 20 de Agosto 2026` y trae **leyenda de 12 categorías**:

Transitables · Precaución HIELO/NIEVE · Precaución por HELADAS · Precaución EQUIPOS TRABAJANDO ·
Precaución NIEVE Y BARRO · Precaución POZOS y SERRUCHO · Precaución HUMEDAD-LLUVIAS-LLOVIZNA-ESCARCHA ·
Precaución BARRO · **Extrema Precaución solo 4x4** · **Cerrado al Tránsito para Turismo y Particulares** ·
**Ruta Cortada** · **Cortada por Obra en Construcción**

Leído a resolución completa, los números de ruta son legibles y los colores distinguibles: en el parte del
20/08/2026 se ve una traza **roja (Ruta Cortada)** entre Aldea Shaman y Aldea Apeleg sobre RP64/RP65, una
**negra (solo 4x4)** cerca de Alto Río Senguer, y **azul punteada (HELADAS)** en RP19 hacia Río Pico.

### Y hay archivo diario desde 2020

La API de medios de WordPress lista los partes con su fecha, sin credencial:

```
GET https://www.avp.chubut.gov.ar/wp-json/wp/v2/media?per_page=20&orderby=date&order=desc
→ 2026-08-20 2026/08/1000871058.jpg
  2026-08-19 2026/08/1000869837.jpg
  2026-08-18 2026/08/1000868321.jpg
  ...
```

`X-WP-Total: 593` archivos, el más viejo del **2020-01-15** (`2020/01/15-DE-ENERO-scaled-1.jpg`; en 2020
también hubo PDF). Uno por día hábil, con huecos de fin de semana.

**Esto es lo más parecido a un histórico diario de estado de rutas que se encontró en todo el país** —
mejor que las 57 versiones de Neuquén en Wayback y que las 2 de la AGVP. Corrige también la conclusión
general de más arriba: para Chubut, el histórico **sí** existe y **no** depende de Wayback.

### Por qué NO se implementó igual

El estado está en el **color de una línea sobre un raster**, no en texto. Una extracción tiene que decidir
a qué ruta pertenece cada píxel coloreado, y en el mapa las trazas se cruzan y los rótulos quedan al lado
de varias líneas. Errar la ruta no es un dato de menos: es un **corte atribuido a otro camino**, que es
exactamente el modo de falla contra el que existe la guarda de compatibilidad de ruta.

Lo que sí se puede afirmar sin inventar, con una lectura por LLM de visión: **ruta + categoría de la
leyenda + los parajes entre los que corre el tramo coloreado**, sin km y sin geometría — o sea, el mismo
nivel de precisión que `vialidad_neuquen`, con el mismo problema de dedup documentado ahí. Decidir eso
(costo por día, tolerancia al error de lectura, si se guarda el JPG como crudo para poder reprocesar)
es una decisión aparte, no una consecuencia de este relevamiento.

**Sin urgencia**: el archivo es estable. El parte más viejo (`2020/01/15-DE-ENERO-scaled-1.jpg`)
todavía responde `200`, así que la biblioteca de medios no rota ni borra, y esto **no** es un caso
`tiepre` — no se pierde nada por implementarlo la semana que viene. Verificado, no supuesto: no hay
motivo para inventar apuro.

Cadencia real medida sobre las últimas 100 subidas: **99 son partes diarios**, uno por día corrido
(31 en julio de 2026, 30 en junio), del 2026-04-22 al 2026-08-20.

---

# Barrido de las 23 provincias con el método corregido

Después del error de Chubut hice lo que correspondía: **automatizar el chequeo que había fallado**, en vez
de confiar en que no lo repetiría. `cosecha/recon/barrido_provincias.py` busca el parte en los **seis
lugares** donde un organismo puede tenerlo, no sólo en el texto del HTML:

1. texto del HTML · 2. `<img>` en el contenido · 3. link a PDF/XLS/CSV · 4. `iframe`/`embed`/`object` ·
5. **API de medios de WordPress** (`wp-json/wp/v2/media`) · 6. contenedor vacío que llena JavaScript

Además con **User-Agent de navegador**: varios sitios devuelven otra cosa a un UA no reconocido.

## Resultado: me había equivocado en tres provincias, no en una

| Provincia | Lo que había dicho | Lo que hay realmente |
|---|---|---|
| **Chubut** | "no contiene ningún dato de rutas" | **Mapa JPG diario**, archivo de 593 piezas desde 2020-01-15 |
| **San Juan** | "portal con bloqueo de bots" (repetí el relevamiento sin probar) | **Parte diario EN TEXTO**, con ruta, tramo, estado, causa y desvío. Archivo por URL fechada al menos hasta 2025-09-30 |
| **La Pampa** | "falta verificar si el buscador expone el parte sin interacción" | Sí lo expone: **55 filas** (Ruta/Tramo/Estado/Observaciones/Zona) en un GET. **Pero es el eje equivocado** — ver abajo |

### San Juan — la que más duele haber pasado por alto

`https://sisanjuan.gob.ar/23-servicios/parte-de-rutas` lista un parte por día; cada uno vive en
`/23-parte-de-rutas/AAAA-MM-DD/<id>-parte-de-rutas-DD-MM-AAAA`. Extracto literal del 06/08/2026 08:34:

> **Pocito** — `RP 159`: calle 6, intersección con `RP 64` (calle Chacabuco al oeste). **Intransitable**
> por hundimiento de losa en puente. **Desvío**: circular por calle Chacabuco hasta la `RP 155` […]
>
> **Rivadavia – Chimbas** — `RP 113`: calle Benavídez, tramo `RP 10` – `RP 98`. **Corte parcial.
> Transitable con precaución** por tareas de repavimentación. Equipos trabajando.

Trae **departamento, ruta, tramo entre intersecciones, estado, causa Y desvío**, en texto, con hora de
publicación y URL estable por fecha. Es de la misma calidad que Neuquén y **más rica** (Neuquén no publica
causa estructurada ni desvío). El "bloqueo de bots" no existe: responde 200 con UA de navegador.

### La Pampa — la trampa del eje equivocado

`dpv.lapampa.gob.ar/servicios/estados.avfp` devuelve 55 filas sin interacción, con columnas
Ruta / Tramo / Estado / Observaciones / Zona de Conservación. Pero el vocabulario completo de `Estado` es
**`Bueno` (21) · `Regular` (22) · `Malo` (12)**. No existe `Cortada` ni `Intransitable`.

Eso **no es transitabilidad, es estado de conservación de la calzada**: una ruta "Mala" está abierta. Meter
esto en `events` como si fuera un corte inventaría 12 disrupciones por día que nadie afirmó. Queda afuera —
no por no haberla encontrado, sino por medir otra cosa. (Es el mismo problema que el relevamiento previo ya
había marcado en el buscador de Mendoza: "es de conservación, NO de clima".)

## Confirmaciones de lo que ya estaba bien

- **Jujuy** (160 menciones de ruta en la home): son descripciones de **obras públicas** y un listado de
  comisiones municipales, no un parte. La lectura original era correcta.
- **Tierra del Fuego** y **La Rioja**: las URLs que probé eran el portal general del gobierno y el sitio de
  minería. Sus vialidades no se encontraron; queda pendiente con la URL correcta.
- **Tucumán** (`dpvtucuman.gob.ar`): es el sistema de **recibos de sueldo** de la DPV. 0 menciones de ruta.
- **Corrientes, Misiones, San Luis, Santiago del Estero**: no resuelven por DNS en las URLs
  probadas. **No verificado**, que no es lo mismo que "no existe" — la lección de Chubut aplicada.
- ~~**Mendoza**: no resuelve por DNS.~~ **CORREGIDO el 2026-08-25: era falso**, y es el cuarto caso de
  la misma clase que Chubut y San Juan — una URL probada que no anduvo se escribió como si fuera la
  provincia. La DPV **sí publica**, en `https://www.mendoza.gob.ar/vialidad/reporte/`: un PDF de una
  página con nombre fechado (`.../100826Act2-Estado-de-Rutas-Provinciales-.pdf`) servido desde
  CloudFront. El portal responde **403 con el UA por defecto y 200 con UA de navegador**, que es la
  misma trampa por la que San Juan casi se descarta. El PDF **tiene texto extraíble** (pdfplumber lee
  5.756 caracteres y una tabla de 29×4): no hace falta visión ni OCR. **Incorporada** como fuente
  `vialidad_mendoza` (migración 143) — ver `ingest/sources/provincias/mendoza/FUENTE.md`.

## Costo de leer un mapa por visión (la pregunta que abrió esto)

Calculado con `ingest/config/precios_llm.yaml` y la fórmula de tokens de imagen (`ancho×alto/750`); el
mapa de Chubut es 1.080×757 = **1.090 tokens** de entrada, más ~900 de prompt cacheado y ~1.500 de salida:

| Modelo | Por parte | Backfill 593 partes | Corrida diaria (año) |
|---|---|---|---|
| `claude-sonnet-4-6` | $0,0260 | **$15,44** | $9,50 |
| `claude-haiku-4-5` | $0,0087 | **$5,15** | $3,17 |

**No es caro.** Quince dólares por seis años y medio de partes diarios, y menos de un dólar por mes para
mantenerlo. El costo nunca fue el obstáculo: el obstáculo es que atribuir el color de una línea a la ruta
equivocada mete un corte en otro camino.

## Orden recomendado

1. **San Juan** — texto, causa, desvío, archivo fechado. Sin LLM de visión y sin ambigüedad de raster.
   Es la mejor relación valor/riesgo de las tres, y la más parecida a lo ya construido.
2. **Chubut** — mapa por visión + backfill de 593 partes a $15. El histórico diario desde 2020 no lo tiene
   ninguna otra provincia.
3. **La Pampa** — sólo si alguna vez se quiere el eje de conservación de calzada, que es otra pregunta.

---

# Auditoría de afirmaciones de ausencia ya escritas en el repo

Una afirmación de ausencia ("no publica", "descartar", "sin fuente pública") **envejece mal y nadie la
vuelve a probar**: queda escrita, se cita, y con el tiempo se vuelve indistinguible de un hecho verificado.
Después del error de Chubut re-probé las que tenemos, con el método de los seis lugares y UA de navegador.
Script: `cosecha/recon/auditoria_inactivas.py`.

| Afirmación en el repo | Re-probada el 2026-08-21 | Veredicto |
|---|---|---|
| `vialidad_buenos_aires`: *"La DVBA no publica parte de transitabilidad… sólo un listado de noticias de obras"* | Home, `?p=rutas_iframe` y `?p=estado_rutas`: 200, **0 menciones de ruta**, sin tabla. Las únicas imágenes fechadas son fotos de prensa (una se llama `restricción san martin.jpeg`) y los PDF son organigrama y pliegos | **Se sostiene** |
| `vialidad_santa_fe`: *"la APSV dejó de publicar el parte después de 2019"* | Las cuatro URLs candidatas: 404, 404, 401 y una 200 sin estado ni rutas | **Se sostiene** |
| `fuentes_candidatas.md` §1e: *"SMN API `ws.smn.gob.ar` — descartar: 404/503"* | `/map_items/weather` → **503**, `/forecast/location/4762` → **503**, `/alerts/type/AL` → **404** | **Se sostiene** |
| `sources/dnv_obras`: usa `dnv:Obras_en_ejecución` con `pki`/`pkf` y traza | 82 features, progresivas reales y `MultiLineString`. **Es la única fuente del sistema con km Y geometría** | **Correcto, y mejor de lo que recordaba** |
| San Juan: *"portal con bloqueo de bots"* | Ver `sources/provincias/san_juan/FUENTE.md` | **Medio cierto** — no filtra por UA, pero **sí devuelve 403 por ritmo** |

## Revisión del WFS de la DNV (23 capas)

Aprovechando la auditoría listé el `GetCapabilities` completo de `sigvial.vialidad.gob.ar/geoserver/dnv/ows`
para ver si estábamos dejando algo afuera. **No**:

- `dnv:Obras_en_ejecución` (82) — ya la usa `dnv_obras`.
- `dnv:Puentes_2024` (10.800) — ya la usa `red_vial/sigvial.py`. Existe `dnv:Puentes_2025`, **con el mismo
  conteo y la misma primera fila**: es la capa renombrada, no datos nuevos. No hay que migrar.
- `dnv:Túneles_2024` (24) — ya está en el catálogo de anclas.
- El resto son estáticos ya cubiertos (TMDA, postes kilométricos, red vial, tipo de pavimento) o sin uso
  vial directo (alambrados, señales, topografía).

## La lección, escrita para que sobreviva

De cinco afirmaciones re-probadas, **cuatro se sostuvieron y una era medio falsa** — y la medio falsa es la
que más enseña: descartar una afirmación entera porque una parte es falsa es el mismo error que aceptarla
entera. "No anda con bots" era falso; "bloquea" era verdad.

Lo que hace falsa a una afirmación de ausencia casi nunca es que el organismo haya empezado a publicar:
es que **se buscó en un solo lugar**. Por eso el chequeo quedó escrito como script
(`cosecha/recon/barrido_provincias.py`) y no como prosa: un script se puede volver a correr.

---

# Arreglo: un evento no puede afirmar menos gravedad que su propia evidencia

## El defecto

`core/dedup.recalcular_evento` consolidaba la severidad con
`_primero_no_nulo(filas, "severidad")` sobre filas ordenadas por
`(categoria_confianza = 'oficial') DESC, creado_en DESC`, o sea **"la más reciente de fuente oficial"**.

Entre dos observaciones **simultáneas de la misma fuente oficial** sobre **hechos distintos**, ese orden
es una moneda al aire — y salía la más baja. Medido el 2026-08-21 antes de tocar nada:

| El evento decía | Su evidencia decía | Activos |
|---|---|---|
| `media` | `alta` | 13 |
| `baja` | `media` | 12 |
| `baja` | `alta` | **5** |

30 eventos activos (más 21 vencidos). El caso concreto que lo destapó: las **tres rutas intransitables de
Neuquén** (RP13, RP23, RP26) figuraban `media`, porque cada ruta trae varios tramos y ganó el que la
fuente listó último.

## Por qué un `max` a secas habría estado mal

Sería el arreglo obvio y rompe la **desescalada**: el SMN baja un aviso de naranja a amarillo y un máximo
sobre toda la historia lo dejaría en naranja para siempre. La severidad de un aviso del SMN **es** su
nivel, y tiene que poder bajar.

## La regla que sí es correcta

`severidad_consolidada(filas_extension)`: **la más alta que alguna fuente sostiene HOY**, calculada sobre
`filas_extension` — la última observación de cada `(fuente, id_externo)` — y no sobre la historia entera.
Es la misma elección que ya se había hecho para la **extensión** del evento y por la misma razón, que el
código ya tenía escrita: *"lo que el evento ocupa hoy es lo que cada fuente dice hoy de cada uno de sus
hechos"*. La severidad es presente, no historia (a diferencia de los ejes temporales, que son historia y
siguen leyendo `filas` completas).

Con esa combinación los dos casos salen bien y ninguna otra regla los cubre a los dos:

- **Desescalada del SMN**: las dos observaciones comparten `(fuente, id_externo)`, la vieja no llega a
  `filas_extension`, el evento baja. ✔
- **Dos hechos bajo un evento** (Neuquén sin progresivas): cada tramo es un `id_externo` propio, los dos
  sobreviven, gana el más grave. ✔

## Por qué era seguro aplicarlo

La razón para no haberlo hecho antes era el miedo a una tanda de alertas. Se midió y **no existía**:

- `severidad` alimenta el motor en **un solo lugar** (`core/probabilidad.py:1206`), y **sólo para eventos
  del SMN**, donde codifica el color del aviso. El cierre confirmado depende de `tipo` y `ruta`, no de
  severidad.
- De los 30 eventos activos afectados, **ninguno era del SMN** (los 4 del SMN estaban vencidos). O sea:
  el peso calculado por el motor **no cambia**, las amenazas no se mueven, y sin cambio de amenaza no hay
  `cambio_significativo` ni alerta.

## Resultado

51 eventos reconsolidados (activos y vencidos). Verificado después:

```sql
WITH ult AS (SELECT DISTINCT ON (o.event_id, o.source_id, coalesce(o.id_externo,'#'||o.id))
               o.event_id, o.severidad FROM observations o WHERE o.event_id IS NOT NULL
             ORDER BY o.event_id, o.source_id, coalesce(o.id_externo,'#'||o.id), o.creado_en DESC, o.id DESC),
m AS (SELECT event_id, max(severidad) AS viva FROM ult GROUP BY 1)
SELECT e.estado, count(*) FILTER (WHERE e.severidad < m.viva) FROM events e JOIN m ON m.event_id=e.id GROUP BY 1;
-- activo|0    vencido|0
```

Las tres rutas de Neuquén pasaron a `alta`. Quedan 29 eventos cuya severidad histórica máxima es mayor que
la del evento, y **eso es correcto**: esa gravedad la afirmaba una observación **ya reemplazada**.

El backfill se marcó con `revisiones.marcar_contexto(motivo="reproceso")`, porque reconsolidar es un
cambio de NUESTRA lectura y no del mundo: 28 revisiones salieron `reproceso`. La 29ª salió `cambio`
porque `pasos_ar` corrió a las 13:42:30 y el backfill a las 13:42:34, y el trigger fusionó ambas en la
misma revisión — ahí **sí** hubo un cambio real (de `estado`), así que la etiqueta es la correcta.
