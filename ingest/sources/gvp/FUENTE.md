# Catálogo `volcanes` (extensión) — GVP / Smithsonian Institution

**No es una `source` del pipeline**, igual que `sources/segemar/carga.py`: es
una carga estática, a demanda, con `uv run cli.py volcanes cargar --gvp`.
Este documento sólo cubre lo que agrega sobre `sources/segemar/FUENTE.md`
(léase ese primero).

## Por qué hace falta

El WFS de SEGEMAR (`sources/segemar/carga.py`, migración 087) trae 65
volcanes de **Argentina** (binacionales incluidos, ej. Copahue, Lanín), pero
ningún volcán puramente chileno. SINAME muestra hoy en Amarillo a **Nevados
de Chillán**, enteramente en Chile, a 27 km de un tramo de RP45 en Neuquén —
relevante para la red vial argentina y ausente de nuestro catálogo. Hacía
falta un catálogo público con volcanes chilenos y coordenadas: el GVP
(Global Volcanism Program, Smithsonian Institution) es justo eso.

## Endpoint (verificado 2026-08-18)

```
GET https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows
    ?service=WFS&version=2.0.0&request=GetFeature
    &typeNames=GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes
    &outputFormat=json
    &bbox=-75,-56,-62,-21,EPSG:4326&srsName=EPSG:4326
    &count=400&startIndex=0&sortBy=Volcano_Number
```

WFS **2.0.0** de un GeoServer público, sin token. El bbox cubre el arco
volcánico andino sur (Chile, Argentina, sur de Bolivia): 97 features en esa
caja, todas del período Holoceno (`Geologic_Epoch = "Holocene"`). Se usa
`core.geoservicios.wfs_getfeature(..., version="2.0.0", bbox=..., srsName=...,
sort_by="Volcano_Number")` — sin paginar de verdad (las 97 entran en un solo
pedido), pero el `sortBy` **es obligatorio igual**: en 2.0.0
`wfs_getfeature` siempre manda `startIndex` (aunque sea la primera página) y
esta capa no tiene clave primaria natural, así que sin `sortBy` explícito
GeoServer devuelve `NoApplicableCode: Cannot do natural order without a
primary key` (verificado 2026-08-18, el mismo problema que ya resolvió
`ign:vial_provincial` en `sources/red_vial/ign.py`, documentado en el
docstring de `wfs_getfeature`).

## Contrato observado

`properties`: `Volcano_Number` (id numérico del GVP), `Volcano_Name`
(**"Apellido, Nombre"** cuando el nombre tiene un genérico — ej.
`"Chillan, Nevados de"`, `"Blanco, Cerro"` — y orden natural cuando no lo
tiene — ej. `"Copahue"`, `"Lanin"`), `Volcanic_Landform`,
`Primary_Volcano_Type`, `Last_Eruption_Year` (puede ser negativo: años antes
de la era común), `Country` (`"Argentina"`, `"Chile"`, o multipaís separado
por coma para binacionales), `Region`, `Subregion`, `Elevation`,
`Tectonic_Setting`, `Geologic_Epoch`, `Evidence_Category`,
`Major_Rock_Type`, y texto largo que **no se guarda**:
`Geological_Summary` (varios párrafos), `Primary_Photo_Link`,
`Primary_Photo_Caption`, `Primary_Photo_Credit` (créditos de fotos, no
aportan a nada que este proyecto consuma — ver `CAMPOS_PROPIEDADES` en
`carga.py`). Geometría: `Point`, `[lon, lat]`, en todas las features
observadas.

## Nombre invertido: "Apellido, Nombre" → orden natural

El GVP escribe varios nombres con el genérico al final, separado por coma:
`"Chillan, Nevados de"`. `_normalizar_nombre` invierte la coma ANTES de sacar
acentos y pasar a minúsculas, así que `"Chillan, Nevados de"` y
`"Nevados de Chillán"` (como lo escribe SEGEMAR) normalizan al mismo string:
`"nevados de chillan"`. Sin la inversión, el match por nombre nunca
funcionaría para ningún volcán con genérico antepuesto.

## Filtro de relevancia vial: ≤ 100 km de `red_vial`

`RADIO_RELEVANCIA_M = 100_000`. Un volcán del bbox completo (97 features,
Andes de Perú/Bolivia a Tierra del Fuego) que está a cientos de km de
cualquier ruta argentina no aporta nada al motor de probabilidad y sólo
ensuciaría el catálogo. El filtro es `ST_DWithin(red_vial.geom, punto,
100000)`: SQL, no se puede probar sin DB (por eso el test de esta carga es
lógica pura + un test de auditoría corto, no un mock de cursor completo).

## No duplicar SEGEMAR

Dos catálogos, dos formas de nombrar el mismo cráter. `cargar_volcanes_gvp`
no inserta si:

1. **El nombre normalizado matchea** un volcán ya en `volcanes` (SEGEMAR o
   una corrida GVP previa) — `_normalizar_nombre` aplicado a los dos lados.
2. Si no matchea por nombre, **la distancia a un volcán existente es
   ≤ 5 km** (`RADIO_MATCH_M`): dos catálogos pueden ubicar el mismo edificio
   volcánico a cientos de metros por proyecciones o puntos de referencia
   distintos, y eso no es un volcán nuevo.

Cuando matchea, no se inserta fila nueva: opcionalmente se completa
`propiedades->'gvp'->'Volcano_Number'` sobre la fila existente, para poder
cruzarla contra el catálogo del GVP más adelante sin tener que volver a
adivinar el nombre.

## Mapeo a `volcanes` (para lo que SÍ se inserta)

| Columna | De dónde sale |
|---|---|
| `nombre` | `Volcano_Name` tal cual lo publica el GVP (sin invertir la coma: eso es sólo para matchear, no para mostrar) |
| `geom` | `geometry` (Point, lon/lat) |
| `riesgo_relativo` | `NULL` (el GVP no trae una evaluación comparable a la de SEGEMAR) |
| `nivel_alerta` | `NULL` (el GVP tampoco publica alerta viva; eso lo llena `sources/sernageomin_alertas`) |
| `propiedades` | jsonb con `CAMPOS_PROPIEDADES` (ver arriba), casing original del GVP |
| `capa` | `'GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes'` |

`propiedades->>'Country'` se deja con el casing original del GVP (no se
renombra a `pais`) a propósito: `sources/sernageomin/fuente.py` lo lee para
decidir qué volcanes están bajo la cobertura chilena de SERNAGEOMIN, igual
que lee `propiedades->>'pais'` en las filas que vienen de SEGEMAR.

`tramo_volcan` se recalcula con el mismo `SQL_TRAMO_VOLCAN`/
`RADIO_TRAMO_VOLCAN_M` (30 km) que usa `cargar_volcanes` de SEGEMAR —
importados, no reimplementados.

## Qué NO hace esta carga

- No trae nivel de alerta vivo (el GVP es un catálogo, no un boletín): eso
  es `sources/sernageomin_alertas`.
- No filtra por país: un candidato relevante puede ser argentino, chileno o
  binacional; lo único que decide si entra es la distancia a `red_vial`.
- No borra ni actualiza volcanes existentes salvo el campo puntual
  `propiedades->'gvp'`.

## Licencia ⚑

No relevado: el GVP/Smithsonian no publica en el propio GeoServer ninguna
licencia de reuso. La política general del Smithsonian Institution para sus
bases de datos públicas suele ser "uso educativo/investigación, atribución
requerida, reuso comercial no garantizado" — pero eso es lo que dicen otras
páginas del sitio, no algo verificado contra este endpoint puntual. Por
prudencia, mismo criterio que `segemar`/`inpres`: no se asume `permitido`.
Como esta carga no tiene fila en `sources` (es catálogo, no fuente
periódica), no hay columna `reuso_comercial` que llenar; si algún día se
promueve a fuente con corrida propia, correspondería `desconocido` con este
mismo comentario.

## Muestras

No se guardó un JSON de muestra en este directorio (a diferencia de
`segemar/muestras/`): el bbox y la capa están fijos y verificados en el
spike (97 features), y `parsear_features` se testea con un
`FeatureCollection` mínimo armado a mano en `tests/test_gvp.py`, no con un
volcado completo.
