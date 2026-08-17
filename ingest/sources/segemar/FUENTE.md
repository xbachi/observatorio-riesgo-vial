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
