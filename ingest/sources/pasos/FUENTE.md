# Pasos fronterizos — `pasos_ar`, `pasos_gna`, `pasos_cl`

Tres fuentes sobre el mismo hecho. **El valor no está en ninguna por separado sino en el
cruce**: un paso que Argentina reporta abierto y Chile reporta con tránsito restringido es
una discordancia que hoy nadie detecta.

Verificado el 2026-08-15.

## Los endpoints

| Fuente | URL | HTTP | Qué trae |
|---|---|---|---|
| `pasos_ar` | `GET https://www.argentina.gob.ar/seguridad/pasosinternacionales/listado` | 200 | 155 pasos |
| `pasos_ar` | `GET .../pasosinternacionales/detalle_consolidado/{id}` | 200 | 57 pasos con estado fino |
| `pasos_gna` | `Hosted/Pasos_Fronterizos_GNA/FeatureServer/1` (autenticada) | 200 | 99 pasos con punto |
| `pasos_cl` | `GET https://rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/Pasos_Fronterizos/MapServer/0/query?where=1=1&outFields=*&returnGeometry=true&outSR=4326&f=json` | 200 | 31 pasos |

`detalle_clima/{id}` responde 200 pero devuelve `{"temperatura":null}` (22 bytes). **No se usa.**

## Cómo se unen los tres reportes

Las tres fuentes nombran distinto al mismo paso: *Sistema Cristo Redentor* (AR),
*Cristo Redentor* (GNA), *Paso Fronterizo Cristo Redentor* (CL). `comun.normalizar_nombre_paso`
los lleva a un id canónico (`cristo_redentor`) sacando acentos, paréntesis y palabras de
relleno; lo que el algoritmo no resuelve va en la tabla `alias` de
`ingest/config/pasos_fronterizos.yaml`. Sólo con el algoritmo ya matchean **97/97** de GNA y
**57/57** del detalle argentino; de los 31 de Chile matchean 18 y los 8 con contraparte
argentina van por alias.

El nombre canónico se escribe en `observations.localidad`, **idéntico en las tres fuentes**, y
`core/dedup.py` lo usa como llave para los tipos `frontera_cerrada` / `frontera_demora`.
`ruta` queda en `NULL`: ninguna de las tres publica sobre qué ruta está el paso, y no se inventa.

## Mapeo a tipos de evento

| Fuente | Condición | Tipo |
|---|---|---|
| AR `detalle` (origen 1) | `estado=Cerrado` y motivo ≠ "Fuera de Horario de Atención al Público" | `frontera_cerrada` (alta) |
| AR `detalle` | `demoras != ""` | `frontera_demora` (≥60′ alta · ≥15′ media · resto baja) |
| AR `listado` (origen 2) | `estado_prioridad=CERRADO` y sin `off` en el horario | `frontera_cerrada` (media) |
| GNA | `estado_actual=Cerrado` | `frontera_cerrada` (media) |
| CL `ESTADOINFORME=ACTUAL` | `TRANSITABILIDAD=TRÁNSITO INTERRUMPIDO` o `RESTRICCIONES=SUSPENDIDO` | `frontera_cerrada` (alta) |
| CL `ESTADOINFORME=ACTUAL` | `TRÁNSITO CON RESTRICCIÓN`, precaución declarada, o `HABILITADO` no nulo | `frontera_demora` (media) |

Abierto y sin novedad **no genera evento**, igual que `HABILITADA` en Vialidad Nacional.

## Lo que estas fuentes NO pueden decir (leer antes de confiar en ellas)

**1. `detalle_consolidado` no cubre la cordillera.** El `{id}` de la URL se ignora del lado del
servidor: devuelve siempre los mismos 57 pasos, que son exactamente los de `origen=1`
(fluviales del Litoral). **Ningún paso cordillerano** (Cristo Redentor, Jama, Pino Hachado,
Samoré son `origen` 0 o 2) tiene `demoras`, `motivo_cierre` ni marca sub-horaria. La frescura
sub-horaria que promete esta fuente existe sólo para el Litoral.

**2. `listado.id` no es único.** 49 ids repetidos entre pasos distintos; la clave real es
`(origen, id)`, y eso es lo que va en `id_externo`.

**3. Los `CERRADO` de `origen=0` no se emiten** (41 el día del relevamiento). Son pasos menores
sin parte operativo: sólo tienen `estado_prioridad`, sin motivo, así que no se puede distinguir
un cierre real de uno de horario nocturno o de temporada. Emitirlos sería inventar 41 eventos
por noche. Se cuentan en el log y en `ingestion_runs.nota`. **Cuando el cierre es real, otra de
las dos fuentes lo confirma y el evento sale por esa vía.**

**4. Los cierres estacionales tampoco se emiten.** `fecha_schema` viene en formato OSM
`opening_hours`. No lo parseamos (haría falta una dependencia nueva), pero el token `off` marca
el tramo del año en que el paso no abre: `Jun-Oct off` (Agua Negra) o directamente `off`
(Pircas Negras, que sólo abre Dec-Mar). Un `CERRADO` de un paso así es el cierre de siempre, no
una novedad. **Es la misma decisión que con el cierre nocturno: si no emitimos cierres de
horario rutinarios, tampoco emitimos cierres de temporada rutinarios.** El filtro se aplica
sólo en la rama del listado; si el paso está en `detalle_consolidado` mandamos el
`motivo_cierre` real, que sí distingue un cierre de verdad de uno de calendario.

**5. `listado.estado_vialidad` es constante `HABILITADA`** (154 de 154). No se usa.

**6. GNA no dice por qué.** `motivo_cierre`, `cierre_motivo` y `observaciones` vienen `NULL` en
los 99 registros. La única señal útil es `estado_actual`.

**7. GNA viene atrasada.** La marca `actualizacion` más reciente era del **2026-08-05** (10 días),
y hay 20 registros de 2021-2022. Se guarda como `vigencia_desde` (no como fecha de captura) y la
antigüedad en días se escribe en la descripción, para que el atraso quede a la vista en vez de
pasar por dato de hoy. Buena parte de las discordancias AR-vs-GNA se explican por esto.

**8. `CADENAS` de Chile no es una señal.** Vale `PORTE OBLIGADO DE CADENAS` en **30 de los 31**
pasos, así que no distingue nada: usarlo como disparador generaría 30 eventos falsos. Se publica
en la descripción como contexto y nada más.

**9. Los partes `HISTORICO` de Chile se descartan** (7 de 31, con `FECHA` de hasta 25 días atrás).
La propia fuente los marca como vencidos; emitirlos sería publicar como vigente algo que ya no lo es.

**10. `pasos_cl` deja `provincia` en `NULL` a propósito.** Su campo `REGION` es una región
*chilena*; si fuera a la columna `provincia` del evento pisaría a la provincia argentina que
aportan las otras dos. La región va en la descripción.

## Fragilidad

`pasos_ar` consume endpoints internos de un componente de mapa Drupal, no documentados ni
versionados: pueden cambiar de ruta o de forma sin aviso. Mitigación: `comun.revisar_forma`
loguea un `WARNING` con los campos que faltan y sigue con lo que haya, en vez de romper la
corrida entera y perder también los pasos que sí vinieron bien. Si `detalle_consolidado` se cae,
la corrida sigue sólo con el listado.

`pasos_gna` y `pasos_cl` son ArcGIS REST estándar: estables.

## Legal

Atribuir "Ministerio de Seguridad de la Nación" (`pasos_ar`, `pasos_gna`) y "Dirección de
Vialidad, MOP Chile" (`pasos_cl`). Datos públicos, sin términos explícitos.
