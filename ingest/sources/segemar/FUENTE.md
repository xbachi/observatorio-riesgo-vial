# Catálogo `volcanes` — Inventario de SEGEMAR

**No es una `source` del pipeline.** Es un catálogo estático, cargado una vez
con `uv run cli.py volcanes cargar`, igual que `mojones_km`/`red_vial`/
`puentes_limitados`. Esta sección documenta por qué (spike) y el contrato
observado, siguiendo el mismo formato que las fuentes del pipeline.

## Endpoint (verificado 2026-08-17)

```
GET https://sigam.segemar.gov.ar/geoserver217/ows
    ?service=WFS&version=1.0.0&request=GetFeature
    &typeName=e2.5M.VolcanesInventario
    &outputFormat=application/json&maxFeatures=200
```

WFS **1.0.0** (no pagina; `maxFeatures=200` alcanza para las 65 filas reales),
sin token. Se usa `core.geoservicios.wfs_getfeature(..., version="1.0.0")`.

## Spike: por qué catálogo y no `sources`

La tarea preveía que la capa pudiera traer un **nivel de alerta vivo**, y en
ese caso sí correspondería una fila de `sources` con corrida periódica. No es
el caso, verificado bajando las capas completas:

- `e2.5M.VolcanesInventario` (65 features): identidad y clasificación
  **estructural** del volcán (`estado`: `Activo` 34 / `Potencialmente Activo`
  29 / `Nd` 1 / `Activo ` 1 — con espacio final, dato tal cual viene). No hay
  fecha de vigencia ni "última actividad reportada".
- `e2.5M.VolcanesRiesgoRelativo` (mismas 65 features, mismo `codigo`, misma
  geometría — verificado 1:1) trae `nivel_de_riesgo` (`Muy alto` 6 / `Alto` 4
  / `Moderado` 8 / `Bajo` 11 / `Muy bajo` 9 / `No evaluado` 27) y
  `nivel_de_peligrosidad`/`nivel_de_exposicion`. **Las 65 filas tienen la
  misma `fecha`: `03-04-2024`.** Es una evaluación hecha una vez, no un
  boletín que se re-emite: no hay nada que una corrida periódica fuera a
  encontrar distinto al día siguiente.
- `e2.5M.VolcanesEvaluacionPeligrosidad` (mismas 65, mismo `codigo`) sólo
  trae `indice_peligrosidad`/`nivel_de_peligrosidad`, que ya vienen en
  `VolcanesRiesgoRelativo`: es un subconjunto, no se baja aparte.
- `e5M.AMS.Fallas` no se usó: la tarea la lista como "capa relacionada" pero
  esta migración no pide una tabla de fallas geológicas, y agregar una sin
  que nada la consuma sería alcance no pedido.

**Conclusión: catálogo estático.** Si SEGEMAR publica alguna vez una fuente de
alerta volcánica viva (nivel de alerta con fecha de emisión, tipo SERNAGEOMIN
en Chile), ESA sí entraría como `sources` con `frecuencia_minutos` real; hoy
no existe.

## Contrato observado

`VolcanesInventario.properties`: `codigo` (clave compartida con las otras
capas), `nombre`, `sigla`, `otros_nombres`, `pais` (`"Argentina"` / `"Argentina,
Chile"` para los binacionales / `"Información no disponible"` en 1 caso),
`provincia`, `region1`, `region2`, `elevacion`, `tipo`, `composicion`,
`edad_superior`, `edad_inferior`, `estado`, `global_volcan_program` (URL o
`"Información no disponible"`), `observaciones`, `referencia`. Geometría:
`Point` en las 65 filas (ninguna sin geometría).

`VolcanesRiesgoRelativo.properties`: `codigo`, `numero_posicion`, `nombre`,
`indice_peligrosidad`, `nivel_de_peligrosidad`, `indice_exposicion`,
`nivel_de_exposicion`, `riesgo_relativo`, `nivel_de_riesgo`, `orden_rvr`,
`riesgo_relativo_aviacion`, `unrest`, `observaciones`, `fecha`, `referencia`.
Varios campos numéricos (`indice_*`, `riesgo_relativo`, `orden_rvr`) vienen en
`null` para casi todas las filas — sólo `nivel_de_*` (categórico) está
completo; no se inventan los números que faltan.

`combinar()` (en `sources/segemar/carga.py`) las une por `codigo` (join en
memoria, sin red extra): las 65 tienen contraparte en las dos capas.

## Mapeo a `volcanes`

| Columna | De dónde sale |
|---|---|
| `nombre` | `VolcanesInventario.nombre` |
| `geom` | `VolcanesInventario.geometry` (Point, lon/lat -> `ST_MakePoint(lon, lat)`) |
| `riesgo_relativo` | `VolcanesRiesgoRelativo.nivel_de_riesgo` |
| `nivel_alerta` | **siempre `NULL`** (no existe ese dato, ver spike arriba) |
| `propiedades` | jsonb con el resto de los campos de las dos capas, sin normalizar |
| `capa` | `'e2.5M.VolcanesInventario'` (capa primaria de identidad) |

`tramo_volcan` se puebla con `ST_DWithin(red_vial.geom, volcanes.geom, 30000)`
(30 km, `RADIO_TRAMO_VOLCAN_M`), recalculado en cada `volcanes cargar` — es
catálogo estático contra red fija, no hace falta un trigger como el match
evento↔tramo de la migración 074 (ese sí depende de geometría que cambia
corrida a corrida).

## Frecuencia y presupuesto

Ninguno: no hay corrida periódica. `cli.py volcanes cargar` se corre una vez
y de nuevo sólo con `--forzar` (si SEGEMAR actualiza el inventario) o después
de un `red-vial cargar` (para que `tramo_volcan` refleje la traza nueva: el
comando siempre recalcula esa tabla, aunque no vuelva a descargar el WFS).

## Limitaciones

- Sin nivel de alerta viva (ver spike). Un volcán "Activo" en este catálogo
  no dice nada sobre si está en erupción hoy.
- `pais` incluye binacionales (`"Argentina, Chile"`): no se filtra, `volcanes`
  guarda el inventario completo tal cual lo publica SEGEMAR, incluidos
  volcanes submarinos lejanos del Atlántico Sur (ej. "Orca", "Spanish Rise")
  que no van a matchear ningún tramo por estar a miles de km de `red_vial`.
- `elevacion` viene como texto en el WFS (no siempre numérico limpio): se
  guarda tal cual en `propiedades`, sin convertir.
- No hay backfill posible más allá del snapshot actual del WFS: es un
  inventario, no una serie temporal.

## Muestras

`muestras/volcanes_inventario.json` y `muestras/volcanes_riesgo_relativo.json`
— reales, las 65 features de cada capa, bajadas el 2026-08-17.

## Licencia ⚑

SEGEMAR no publica términos de uso ni licencia de datos para este GeoServer
(revisado `segemar.gov.ar` y el propio `sigam.segemar.gov.ar`: sin mención).
**No relevado.** Por prudencia, ninguna fila de `sources` corresponde acá (es
catálogo, no fuente — ver spike), pero si se sumara alguna vez como fuente
real, correspondería `licencia = NULL` + `requiere_atribucion = true` con
atribución "SEGEMAR", mismo criterio que `inpres`.

---

# Catálogo `peligros_geologicos` — Inventario histórico de SEGEMAR

**Tampoco es una `source` del pipeline.** Igual que `volcanes` arriba: carga
estática, a demanda, con `uv run cli.py peligros cargar`. Ver migración
`101_peligros_geologicos.sql` (cabecera) para el resumen; esta sección trae
el contrato observado y la medición del radio.

## Endpoint (verificado 2026-08-19)

```
GET https://sigam.segemar.gov.ar/geoserver217/ows
    ?service=WFS&version=2.0.0&request=GetFeature
    &typeName=sigam:<CAPA>&outputFormat=application/json
    &srsName=EPSG:4326&count=<n>
```

Mismo host y mismo GeoServer que `carga.py` (volcanes), WFS **2.0.0** en vez
de 1.0.0, workspace `sigam` (con prefijo, a diferencia de las capas
`e2.5M.*` de volcanes). Sin token.

| capa | `totalFeatures` verificado |
|---|---:|
| `sigam:PeligrosidadMovimientosLadera` | 321 |
| `sigam:PeligroInundaciones` | 956 |
| `sigam:PeligroSismos` | 96 |
| `sigam:PeligroErosionHidrica` | 84 |

**Total: 1.457 registros**, los 1.457 con geometría de punto válida (ninguno
se salteó por falta de geometría en la carga real).

## Veredicto: catálogo estático, NO fuente del pipeline

Los cuatro campos por los que se verificó esto leyendo las capas completas
(no una muestra): `fecha_inicio`, `fecha_fin`, `tipos_mov_ladera`/
`tipo_movimiento`/`tipo_erosion`, `causas`, `provincia`, `localidad`,
`muertos`, `heridos`, `volumen`, `velocidad_cualitativa`. Son **fichas de
eventos ya ocurridos**, con un registro de 1939 (inundación en Mendoza) al
lado de uno de 2004 sin que haya ninguna forma de saber cuál sigue "vigente"
— porque la pregunta no tiene sentido para este dato: no es un boletín, es
un archivo histórico. **No son superficies de susceptibilidad**: la
geometría es un PUNTO por ficha, no un polígono de zona de riesgo. Por eso:

- No hay `frecuencia_minutos` que tenga sentido (no hay nada que una corrida
  periódica encontraría distinto).
- Nada de acá puede escribirse en `observations`/`events`: no son "hechos
  reportados" en el sentido del proyecto (no hay `naturaleza_ventana` que
  aplique — no son observados/anunciados/pronosticados, son historia).
- Sirve sólo como **prior estático**: cuántos eventos históricos de cada
  tipo hay cerca de un tramo, para que quien calibre el motor algún día lo
  use como una covariable más — no como señal directa.

## Campos vacíos o basura (verificado, no supuesto)

- `fecha_inicio`/`fecha_fin`: vienen como `"d/m/YYYY"` cuando están
  completos, pero **una fracción no despreciable** viene `"//"` (vacío) o
  con un componente faltante (`"/7/2004"`, sin día) — el mismo defecto que
  la capa equivalente de SINAME (`Peligro_RemocionenMasa`). `_parsear_fecha`
  sólo acepta el patrón completo y válido; todo lo demás da `NULL`, nunca se
  infiere el componente que falta.
- Muchos campos numéricos de detalle (`volumen`, `velocidad_cualitativa`,
  `caudal_max`, `magnitud` en algunos sismos antiguos, etc.) vienen `null`
  en una parte importante de las fichas más viejas — no se completan, se
  guardan tal cual en `propiedades`.
- `id`/`objectid` como propiedad consultable: sólo lo tienen dos de las
  cuatro capas (`PeligrosidadMovimientosLadera.id`,
  `PeligroInundaciones.objectid`); `PeligroSismos` y `PeligroErosionHidrica`
  no exponen ningún campo de id en `properties` (tienen clave primaria
  interna del GeoServer, no publicada). Por eso `id_externo` usa el id de
  FEATURE (`feature["id"]`, ej. `"PeligroSismos.1"`), que es el único campo
  uniforme y único en las 4 capas.

## `sortBy`: dos capas lo exigen, dos lo rechazan

Verificado pidiendo cada capa con `startIndex=0` (lo que `wfs_getfeature`
2.0.0 siempre manda, aunque sea la primera página — mismo problema que
`sources/gvp/carga.py` documentó para `ign:vial_provincial`/GVP):

- `PeligrosidadMovimientosLadera` y `PeligroInundaciones`: **sin** `sortBy`
  responden HTTP 400 `Cannot do natural order without a primary key`. Con
  `sortBy=id` / `sortBy=objectid` (su campo de id real) responden bien.
- `PeligroSismos` y `PeligroErosionHidrica`: tienen PK interna del
  GeoServer y **rechazan** cualquier `sortBy` sobre un campo que no sea esa
  PK oculta (probado `objectid`, `id`, `OBJECTID`, `gid`, `fid`: los cinco
  dan 400). Para estas dos no se manda `sortBy`.

`CAPAS` en `sources/segemar/peligros.py` codifica esto por capa.

## Radio de `tramo_peligro`: medido, no copiado de volcanes/presas

Medido 2026-08-19 contra los 1.457 registros reales y los 20.345 tramos de
`red_vial`:

| radio | pares (`tramo_peligro`) | tramos con algún peligro cerca | peligros con algún tramo cerca |
|---:|---:|---:|---:|
| 5 km  |  6.744 | 2.348 (11,5 %) | 1.329 / 1.457 (91 %) |
| 10 km | 15.896 | 3.948 (19,4 %) | 1.394 / 1.457 (96 %) |
| 20 km | 39.101 | 6.496 (31,9 %) | 1.434 / 1.457 (98 %) |

De 5 a 10 km los PARES casi se duplican (+9.152) pero el catálogo cubierto
sólo crece 65 peligros: el ensanche agrega sobre todo tramos adicionales
para puntos que YA estaban matcheados, no cobertura nueva. Comparado con
`RADIO_TRAMO_VOLCAN_M` (30 km, pero sólo 35 volcanes relevantes) y
`RADIO_TRAMO_PRESA_M` (20 km, 21 presas): acá hay 1.457 puntos, así que no
hace falta un radio grande para tener cobertura — a 5 km ya queda el 91 %
del catálogo con algún tramo cerca. Un deslizamiento, una inundación local o
una réplica sísmica también son, físicamente, fenómenos de mucho menor
alcance que una erupción o el embalse de una presa. Elegido: **5 km**
(`RADIO_TRAMO_PELIGRO_M` en `sources/segemar/peligros.py`).

`SQL_TRAMO_PELIGRO` recalcula la tabla completa en cada `peligros cargar`
(`DELETE` + `INSERT` — no sólo upsert, a diferencia de `tramo_volcan`/
`tramo_presa`): con un radio que se midió y puede volver a ajustarse, dejar
pares "de más" de una corrida con un radio mayor sería un bug silencioso.

## Reemplaza a SINAME en "remoción en masa" (ver `docs/catalogo_siname.md`)

`docs/catalogo_siname.md` tenía `Peligro_RemocionenMasa` (467 registros,
detrás de la credencial de SINAME) anotada como "candidata, preferir el WFS
público de SEGEMAR si publica las mismas capas". Las publica:
`sigam:PeligrosidadMovimientosLadera` es la misma familia de dato (SEGEMAR
es la fuente primaria de la que SINAME la reproduce). Los conteos no
coinciden 1:1 (321 acá vs 467 en SINAME, que junta cuatro capas de remoción
en masa en un solo registro — ver esa nota) y no se concilian acá: lo que
importa es que el sector "remoción en masa" deja de depender de la
credencial protegida para tener un prior público.

## Fuera de alcance (a propósito)

Esto es sólo el catálogo. **No** cablea ninguna señal en
`core/probabilidad.py`: un fenómeno nuevo en el motor exige vocabulario
cerrado, procedencia declarada y calibración contra `impactos`, y este
inventario histórico no pasó por ninguna de esas tres cosas — decidir CÓMO
convertir "N eventos históricos a X km" en una covariable calibrada es
trabajo aparte, deliberadamente no hecho acá.

## Licencia ⚑

Mismo criterio que arriba (volcanes): SEGEMAR no publica licencia para este
GeoServer. **No relevado.**
