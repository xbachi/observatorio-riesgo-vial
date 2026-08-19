# TomTom Traffic Incident Details v5 — mapeo y presupuesto

Fuente `tomtom` (`categoria_confianza = tomtom`, base 0.6 en `config/confianza.yaml`).

## Consulta

```
GET https://api.tomtom.com/traffic/services/5/incidentDetails
    ?key=<TOMTOM_API_KEY>
    &bbox=minLon,minLat,maxLon,maxLat
    &fields={incidents{type,geometry{type,coordinates},properties{id,iconCategory,
             magnitudeOfDelay,events{description,code,iconCategory},startTime,endTime,
             from,to,length,delay,roadNumbers,probabilityOfOccurrence,lastReportTime}}}
    &language=es-ES
    &timeValidityFilter=present,future
```

- Reintentos, backoff, timeout (35 s) y ritmo mínimo entre bboxes (0,25 s) salen
  de `config/politicas_http.yaml` (clave `tomtom`), aplicados por
  `core.http.cliente("tomtom")` — no de una constante en `cliente.py`.
- Los 4xx no se reintentan y levantan `ErrorTomTom` con mensaje explícito
  (403 = key inválida/deshabilitada o cuota agotada; 400 = parámetros, típicamente
  un bbox de más de 10.000 km²).
- La `url` que se guarda en `raw_documents` es la misma consulta **sin la key**.
- Un `raw_document` por bbox, con el JSON tal cual (`content_type: application/json`).
  El hash del crudo se calcula sobre el contenido, no sobre los metadatos: si un
  bbox devuelve exactamente lo mismo que en la corrida anterior, el runner lo
  cuenta como repetido y no vuelve a extraer. Eso es lo correcto: no hay novedad.

## iconCategory → `tipo_evento`

| icon | TomTom | tipo | por qué |
|---|---|---|---|
| 0 | Unknown | `otro` | sin información; `causa = desconocido` |
| 1 | Accident | `accidente` | directo |
| 2 | Fog | `visibilidad_reducida` | directo |
| 3 | Dangerous Conditions | `otro` | cajón de sastre de TomTom; `causa = condiciones peligrosas` |
| 4 | Rain | `otro` | llover no es un evento de calzada; `causa = lluvia`. **Excepción:** pasa a `agua_sobre_calzada` si la descripción dice inundación / anegamiento / agua sobre la calzada |
| 5 | Ice | `nieve_hielo` | directo |
| 6 | Jam | `otro` con `causa = congestion` | **no es un corte**: es demora. Mezclarlo con `corte_parcial` inflaría los cortes |
| 7 | Lane Closed | `corte_parcial` | directo |
| 8 | Road Closed | `corte_total` | directo |
| 9 | Road Works | `obra` | directo |
| 10 | Wind | `viento_fuerte` | directo |
| 11 | Flooding | `agua_sobre_calzada` | directo |
| 14 | Broken Down Vehicle | `otro` | `causa = vehiculo averiado` |

Cualquier `iconCategory` no listado cae en `otro`.

## magnitudeOfDelay → `severidad`

| magnitud | TomTom | severidad |
|---|---|---|
| 0 | Unknown | `baja` |
| 1 | Minor | `baja` |
| 2 | Moderate | `media` |
| 3 | Major | `alta` |
| 4 | Undefined | `media` |

Decisiones:
- **`corte_total` fuerza severidad ≥ `alta`**, sin importar la magnitud declarada.
  TomTom mide demora, y un corte total suele venir con `magnitudeOfDelay = 4`
  (no cuantificada) porque no hay tránsito que medir.
- **`critica` nunca se asigna automáticamente.** Queda reservada para la revisión
  humana o para el cruce con otras fuentes.
- `4 (Undefined)` va a `media` y no a `baja`: hay demora reportada, TomTom
  simplemente no la clasifica; tratarla como mínima subestimaría el evento.

## probabilityOfOccurrence → probabilidad de ocurrencia (hoy en `confianza_extraccion`)

`certain` → 1.0 · `probable` → 0.8 · `risk_of` → 0.6 · `improbable` → 0.4 ·
**ausente o desconocido → `null`**.

El número **no** es la confianza del extractor: es la probabilidad de que el
hecho ocurra, y `core/confianza.calcular_confianza` la aplica como **factor
multiplicativo** sobre la base de la fuente (lo habilita la lista
`fuentes_probabilidad_ocurrencia` de `config/confianza.yaml`). Viaja en
`observations.confianza_extraccion` por falta de campo propio.

Por eso el campo ausente va en `null` y no a 0.6: ausencia de dato no es
probabilidad media, y ese 0.6 inventado le descontaba un 40% a eventos que
TomTom nunca puso en duda (caso real: obs 1141 «Ruta cerrada por anegamiento»,
RN9 → evento 982 con confianza 0.36 en vez de 0.60). Con `null` la
multiplicación simplemente no se aplica.

## Resto de los campos

| campo del observatorio | origen |
|---|---|
| `descripcion_original` | `join(" \| ", events[].description + "from -> to")` |
| `ruta` | primer `roadNumbers` pasado por `normalizar_ruta` (`None` si no hay) |
| `jurisdiccion` | `nacional` si la ruta normalizada empieza con `RN`; si no, `None` |
| `km_desde` / `km_hasta` | **siempre `None`**: TomTom da metros de extensión del incidente, no kilómetro de ruta. No se infiere (regla de `CLAUDE.md`) |
| `vigencia_desde` / `vigencia_hasta` | `startTime` / `endTime` |
| `causa` | causa canónica del ícono cuando el tipo cae en `otro` (así `congestion`, `lluvia`, etc. quedan filtrables); si no, la descripción del evento principal |
| `localidad` | `from` |
| `provincia` | `None` (TomTom no la informa) |
| `sentido` | `desconocido` |
| `geom` | shapely desde `geometry`: `Point` → `lat`/`lon`; `LineString` (y cualquier otra) → WKT en `geom_wkt`, que el runner inserta con `ST_GeogFromText` |
| `id_externo` | `properties.id` |
| `extraido_por` | `regla` (sin LLM: la API ya viene estructurada) |

## Cajas (`tomtom_bboxes`) y presupuesto

La API rechaza bboxes de más de **10.000 km²**, y los `bboxes` de `corredores.yaml`
son mucho más grandes (el de c1 solo mide ~57.000 km²). Por eso cada corredor tiene
además `tomtom_bboxes`: cajas pegadas a la traza de **≤ 9.500 km²**, generadas
recorriendo la traza densificada cada 10 km, con margen de ±0.08° (~9 km a cada
lado) y cortando cada vez que la caja llegaba al tope. `core/geo.area_bbox_km2`
calcula el área (alto × ancho con haversine) y `cargar_corredores` falla con error
explícito si alguna caja supera los 10.000 km².

| corredor | cajas | área máx. |
|---|---|---|
| c1 (RN9 Rosario–Córdoba) | 3 | 9.328 km² |
| c2 (RN33/RN35 Rosario–Bahía Blanca) | 7 | 9.389 km² |
| c3 (accesos AMBA) | 2 | 8.753 km² |
| **total** | **12** | |

Presupuesto mensual, con tope `TOMTOM_TOPE_MENSUAL = 2300`:

```
12 cajas × 6 ciclos/día × 30 días = 2.160 llamadas/mes   ✔ (2.160 ≤ 2.300)
```

Los 6 ciclos salen de combinar **dos cosas que viven en el scheduler**:

1. `sources.frecuencia_minutos = 180` (migración `011_tomtom_frecuencia.sql`;
   el seed `010` ya deja 180 para instalaciones nuevas). APScheduler dispara el
   job cada 180 min.
2. La **ventana horaria 05:00–21:00 ART**, declarada en
   `sources.ventana_desde` / `sources.ventana_hasta` (migración `073`). Es el
   dato del que salen las dos cosas que dependen del horario: el scheduler
   saltea la corrida (`le_toca_correr`, sin nombres de fuente cableados) y
   `cobertura_fuentes.atraso_ciclos` no cuenta como atraso las horas en que no
   le tocaba correr — antes daba 3,5 ciclos a las 05 h con la fuente sana, por
   encima del tope de `cobertura.atraso_maximo_ciclos`.
   `FuenteTomTom(respetar_ventana=True)` queda como cerrojo local de la cuota:
   no llama a la API fuera de la franja y sólo loguea. El CLI usa
   `respetar_ventana=False` para poder probar a cualquier hora.

16 h de ventana ÷ 3 h = 6 disparos útiles por día. A 60 min serían
12 × 16 × 30 = 5.760 llamadas/mes, muy por encima del tope.

## Contador mensual y tope

`api_call_counters` (`source_clave='tomtom'`, `periodo='YYYY-MM'` en TZ Argentina,
no UTC: el mes lo define el negocio). `contador.reservar_llamada` incrementa y
verifica en una sola sentencia:

```sql
INSERT ... VALUES (..., 1, tope)
ON CONFLICT (source_clave, periodo) DO UPDATE SET llamadas = llamadas + 1, ...
 WHERE api_call_counters.llamadas < EXCLUDED.tope
RETURNING llamadas
```

Si el `WHERE` bloquea el UPDATE no vuelve fila: la reserva se deniega y nunca se
pasa del tope, aun con dos procesos en paralelo. Al llegar al tope se hace
`UPDATE sources SET activa = false, motivo_desactivacion = 'Tope mensual TomTom
alcanzado (N/M) el <fecha>'` y se loguea un WARNING. Reactivar es manual:
`uv run cli.py sources activar --clave tomtom`.

`uv run cli.py sources list` muestra la columna `llamadas <periodo>` (N/tope) para
las claves con contador.

### Excepción a "`--dry-run` no escribe en DB"

En dry-run el runner hace rollback de todo… **pero el contador de TomTom sí se
persiste**. El motivo: en dry-run la llamada HTTP a TomTom se hace igual (hace
falta la respuesta real para mostrar qué se extraería), así que la cuota mensual
se consume de verdad. No contarla nos dejaría pasar el tope sin enterarnos.
Por eso `reservar_llamada_persistida` abre su **propia conexión y commitea**, en
vez de usar la del runner. Es la única escritura que hace una corrida dry-run.

## Fixture

`ejemplo_respuesta.json` tiene 3 incidentes realistas (un `Point` de accidente en
RN9, un `LineString` de obra en RN33 y un `LineString` de corte total con
`magnitudeOfDelay = 4` en RN9) para probar `extraer` sin gastar cuota:

```bash
cd ingest && uv run python -c "
import json
from core.runner import DocumentoCrudo
from sources.tomtom.fuente import FuenteTomTom
doc = DocumentoCrudo(contenido_texto=open('sources/tomtom/ejemplo_respuesta.json').read())
for o in FuenteTomTom().extraer(doc):
    print(o.tipo, o.severidad, o.ruta, o.confianza_extraccion, o.causa)
"
```

## Filtro de calle urbana (agregado 2026-08-15)

Con la primera corrida real contra los tres corredores, TomTom devolvió **978 incidentes**,
de los cuales **631 eran cortes de calles de CABA** ("Cerrado | Calle Navier -> Calle
Guayaquil", "Cerrado | Avenida Corrientes -> Calle Sarmiento"). El bounding box de los
accesos AMBA cubre necesariamente la ciudad, y ahí TomTom tiene cobertura de calle.

Regla: **si el incidente no trae `roadNumbers`, se descarta.** Este es un observatorio de
rutas; un corte en una calle sin numeración no afecta a un camión en tránsito por un
corredor. El filtro se aplica en `_observacion`, después del mapeo, y descarta antes de
crear la `Observacion`.

Costo del filtro: se pierden incidentes sobre accesos sin numeración (algunos ramales de
Panamericana entran como `AU...`, que sí trae número, así que en la práctica se conservan).
Si más adelante hace falta recuperarlos, la alternativa es filtrar por distancia a la traza
del corredor, pero las trazas de `corredores.yaml` son aproximadas (waypoints por ciudad) y
esa medición sería imprecisa.

## Filtro de congestión (agregado 2026-08-15)

Con la primera corrida sobre los tres corredores, TomTom devolvió **274 incidentes de
congestión** (`iconCategory 6`, "Jam"): "Tráfico lento | Calle Máximo Zamudio -> Calle Luro",
"Tráfico parado | Calle Charcas -> Avenida General Paz Bajada". En el AMBA muchas avenidas
llevan número de ruta, así que el filtro de `roadNumbers` no los descarta.

Regla: un incidente de congestión se guarda **solo si `delay` ≥ 600 segundos** (10 minutos).
Un camión en tránsito no necesita saber que hay cola en una avenida; sí le importa una
demora real de más de diez minutos. El umbral vive en `DEMORA_MINIMA_SEG` (`fuente.py`).

Efecto medido: de 274 eventos de congestión se pasó a 0 con los datos de la primera corrida
(ninguno declaraba demora ≥ 10 min). Los eventos activos bajaron de ~77 a 55, todos
accionables: obras, cortes, accidentes, niebla.

## Por qué v5 y no Orbis (medido 2026-08-18)

Este archivo documentaba el endpoint pero no justificaba la versión: v5 fue lo
que se escribió primero y quedó, no una decisión. Al habilitar los productos de
Orbis en la key apareció la pregunta, así que se midió en vez de opinar.

**Misma caja (Rosario/RN9, `-61.0,-33.3,-60.4,-32.6`, ~60×75 km), mismo momento:**

| | v5 (el que usamos) | Orbis v2 |
|---|---:|---|
| incidentes | 41 | 43 |
| `iconCategory` | `8`, `9`, `6` (numérico) | `roadClosed`, `roadWorks`, `jam` (texto) |
| `roadNumbers` | `RN-12` | `RN-A012` |
| `probabilityOfOccurrence` | probable 37 / certain 4 | probable 41 / certain 2 |
| campos extra | — | `delayInSeconds` |

Orbis v2 vive en otra ruta y con otra forma de pedir los campos:
`GET https://api.tomtom.com/maps/orbis/traffic/incidents/details?apiVersion=2&bbox=…&timeValidity=present`,
con la key en el header `TomTom-Api-Key` y los campos en un header `Attributes`
**obligatorio** cuya sintaxis usa PARÉNTESIS, no llaves:
`Attributes: incidents(type, geometry(type, coordinates), properties(iconCategory, …))`.
Con llaves contesta 400 "Unexpected trailing data".

**Lo que Orbis hace mejor y no es menor:** devuelve strings autodescriptivos en
vez de códigos numéricos. Hoy `mapeo.py` traduce `8 → corte_total`; si TomTom
cambiara alguna vez qué significa el `8`, lo ingeriríamos mal y en silencio.
Con `"roadClosed"` ese modo de falla no existe.

**Por qué igual nos quedamos en v5:** el formato de ruta cambia (`RN-12` vs
`RN-A012`) y ese campo entra a `normalizar_ruta` y de ahí al match contra
`red_vial`. Migrar no es cambiar una URL: es rehacer y re-verificar el mapeo de
rutas, que es la parte más delicada del pipeline. Y la cobertura no lo paga: 41
contra 43, con las llamadas separadas por minutos, es indistinguible de la
rotación normal de incidentes.

**Lo que NO se midió**, y hace falta antes de cualquier migración: cobertura
sobre el país entero (esto es UNA caja), latencia, y si `probabilityOfOccurrence`
—el único campo que ninguna otra fuente del observatorio aporta— se comporta
igual en las dos. El disparador natural para revisarlo sería que TomTom
deprecara v5.
