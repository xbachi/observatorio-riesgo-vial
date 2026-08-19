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
| GNA | `estado_actual=Cerrado`, régimen no estructural y parte de ≤90 días | `frontera_cerrada` (media) |
| CL `ESTADOINFORME=ACTUAL` | `TRANSITABILIDAD=TRÁNSITO INTERRUMPIDO` o `RESTRICCIONES=SUSPENDIDO` | `frontera_cerrada` (alta) |
| CL `ESTADOINFORME=ACTUAL` | `TRÁNSITO CON RESTRICCIÓN`, precaución declarada, o `HABILITADO` no nulo | `frontera_demora` (media) |

Abierto y sin novedad **no genera evento**, igual que `HABILITADA` en Vialidad Nacional.

Las tres escriben la fecha del parte en `publicado_en` y `naturaleza_ventana = observada`
(el estado de un paso constatado por un organismo es un hecho, no un anuncio ni un
pronóstico). `ocurrido_desde` / `ocurrido_hasta` quedan en `NULL`: **ninguna de las tres dice
desde cuándo está cerrado el paso**, y la ventana del hecho no se inventa con la fecha del
parte. `vigencia_desde` (deprecado) queda vacío: era de donde salían los "cerrado ·
24/09/2021 → sin fin" del feed.

## Régimen operativo: cierre que es noticia vs cierre que es el estado normal

El padrón argentino trae `fecha_schema` en formato OSM `opening_hours`, y de ahí sale la
tabla `regimen` de `ingest/config/pasos_fronterizos.yaml` (154 claves canónicas, relevado el
2026-08-15). Es una **lectura literal de ese campo**, no conocimiento general:

| `fecha_schema` | régimen | cuántos | qué hace el pipeline |
|---|---|---|---|
| `24/7 off` o `off` | `no_habilitado` | 22 | el cierre **nunca** se emite |
| tramo del año en `off` (`Jun-Oct off`) | `estacional` | 1 | no se emite **dentro de esos meses** |
| horario declarado | `operativo` | 115 | se emite |
| vacío | `desconocido` | 16 | se emite (no se puede probar que sea estructural) |

El criterio de fondo: **un cierre estructural o de temporada no es una novedad operativa** y
no puede competir en el feed con un corte de hoy. Es la misma decisión que ya estaba tomada
para el cierre nocturno ("Fuera de Horario de Atención al Público") y para el estacional de
Agua Negra, extendida al padrón entero.

El filtro se aplica **sólo donde la fuente publica un estado pelado sin motivo**: `pasos_gna`
y la rama `listado` de `pasos_ar`. Donde hay motivo real (`detalle_consolidado` de AR,
`TRANSITABILIDAD`/`ESTADOCALZADA` de Chile) no se filtra: ahí la propia fuente distingue el
cierre de verdad del de calendario.

### Límites de la clasificación (leer antes de confiar en ella)

- **16 pasos quedan en `desconocido`** porque el padrón no publica su `fecha_schema`. Todos
  son de `origen` 0. Es un hueco declarado, no una clasificación: se los trata como
  operativos para no tapar un cierre real. Hoy 9 de los 43 eventos vigentes son de estos.
- **`pircas_negras` es el caso más dudoso.** Trae `off` a secas siendo `origen` 2 (paso
  principal); el padrón no dice qué meses abre, así que no se lo puede llamar estacional sin
  inventar los meses. Queda en `no_habilitado`, que es lo que el padrón literalmente dice.
- **Los 6 pasos que sólo publica Chile** (colchane, concordia, hito_cajón, ollagüe,
  tambo_quemado, visviri) no están en el padrón argentino: son fronteras Chile-Bolivia/Perú.
  Quedan sin clasificar por definición.
- Es una **foto** del padrón, no un feed. Si el Ministerio habilita un paso hay que regenerar
  la tabla leyendo `fecha_schema` de nuevo.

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

**4. Los cierres estructurales y estacionales tampoco se emiten.** Ver la sección "Régimen
operativo" más arriba: el filtro sale de `fecha_schema`, no del texto del cierre. No parseamos
`opening_hours` entero (haría falta una dependencia nueva): sólo miramos si el campo declara
`off` para todo el año o para un tramo.

**5. `listado.estado_vialidad` es constante `HABILITADA`** (154 de 154). No se usa.

**6. GNA no dice por qué.** `motivo_cierre`, `cierre_motivo` y `observaciones` vienen `NULL` en
los 99 registros. La única señal útil es `estado_actual`.

**7. GNA es un PADRÓN, no un parte de novedades, y viene atrasada.** La capa trae los 99 pasos
del país con un `estado_actual` y una marca `actualizacion` **por registro**, que es la última
vez que alguien tocó esa fila —no el momento en que el paso se cerró—. El 2026-08-15:

- 81 de los 99 registros tenían marca del 4 o 5 de agosto (un refresco masivo). **Los 38 pasos
  abiertos están todos en ese lote.**
- 17 seguían con marca de 2021-2022, todos `Cerrado`, y 10 de ellos son `24/7 off` en el padrón
  argentino: el registro está dormido, no el paso "cerrado desde 2021".

De ahí el segundo filtro de esta fuente: un registro que GNA no toca hace más de
`DIAS_DATO_VIGENTE` (90 días) no es una afirmación operativa vigente. El corte cae hoy en un
hueco enorme de los datos —el registro no estructural más viejo que se conserva tiene 31 días;
el más nuevo que se descarta, 1.508—, así que el valor exacto no cambia el resultado.

La antigüedad viaja en `publicado_en` (el dashboard la muestra como "parte del X · hace N d",
igual que con los aparcaderos) y además se repite en el texto del resumen. Buena parte de las
discordancias AR-vs-GNA se explican por este atraso.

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

`pasos_gna` y `pasos_cl` son ArcGIS REST estándar: el **protocolo** es estable. **Los
`objectid` no.** Decía acá que sí y era falso, medido: la capa de GNA tenía 99 registros el
2026-08-15 y 98 desde el 2026-08-18, y al perder uno **se renumeró entera** (San Francisco
89 → 88; el 89 pasó a ser San Sebastián, a 2.900 km). Un objectid de ArcGIS es un número de
fila del feature service, no un identificador de negocio, y nada obliga al servidor a
conservarlo entre publicaciones.

Costó 14 eventos `frontera_cerrada` con un MULTIPOINT que abarca dos pasos a 130–2.933 km
(6 activos) y 4 tramos forzados a `CRITICAL` sobre pasos que GNA daba abiertos (RN3 en
Tierra del Fuego, RN7 en Mendoza). Desde entonces **`pasos_gna.id_externo` es el nombre
canónico del paso** (`comun.clave_paso`), que es la única identidad que la fuente publica y
que sobrevive a un reordenamiento — y además la misma llave con la que el dedup cruza las
tres fuentes, así que la identidad de la fuente y la del hecho ya no pueden discrepar. Los
eventos ya fusionados se separan con `cli.py pasos reparar-fusionados`.

`pasos_ar` (`origen:id`) y `pasos_cl` (`ID_IDE`) sí publican un identificador propio y no
dependen del orden de las filas.

### Cadencia: 30 min, no 180

Decía que "la capa viene con días de atraso, consultarla seguido no aporta". Es cierto para
los registros dormidos del padrón y falso para los operativos: el 2026-08-19 las aperturas
matutinas se cargaron entre las 07:06 y las 11:21 ART, varias por hora. Con 180 min (y una
corrida perdida) **mostramos 35 pasos cerrados durante 6 h que el portal daba abiertos**. La
frecuencia pasó a 30 min en la migración 108.

## Legal

Atribuir "Ministerio de Seguridad de la Nación" (`pasos_ar`, `pasos_gna`) y "Dirección de
Vialidad, MOP Chile" (`pasos_cl`). Datos públicos, sin términos explícitos.
