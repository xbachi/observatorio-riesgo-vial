# Catálogo `servicios_emergencia` — CIPET (hospitales, comisarías, bomberos)

**No es una `source` del pipeline** y **no produce `events`**. Es un catálogo
estático, igual que `sources/segemar/carga.py` (volcanes, migración 087) y
`presas` (090). Se carga con `uv run cli.py servicios cargar`, y un job del
scheduler vigila una carpeta para que la carga no dependa de que alguien se
acuerde.

## Qué es

Tres KMZ que llegan a diario por mail, atribuidos a **CIPET**. Cada uno es un
extracto nacional de una tabla CartoDB (`cartodb_id` en cada registro):

| Archivo (como llegó) | Puntos | Schema interno |
|---|---|---|
| `cipet_hospitales.shp.kmz` | 1.338 | `cipet_hospitales` |
| `comisarias.kmz` | 2.352 | `cipet_policia` |
| `bomberos(fuente CIPET) (1).kmz` | 1.203 | `cipet_bomberos` |

4.893 puntos, las 24 jurisdicciones, todos `<Point>`.

Para qué: **contexto operativo**. Ver los servicios en el mapa y, parado sobre un
evento, contestar *qué hay cerca*. **No entra al motor de riesgo**: la
probabilidad de que un tramo se corte y la capacidad de respuesta si se corta son
dos ejes distintos, y mezclarlos ensucia la única métrica que el observatorio
sabe calibrar.

## Spike (2026-08-19) — por qué es catálogo y no `sources`

**El archivo llega a diario; el dato tiene tres años.** La `fecha_de_a` (fecha de
actualización del registro) más nueva de los tres archivos es de **2023**: 1
hospital y 211 bomberos en 2023, todo el resto en 2021–2022. La cadencia diaria
es del **envío**, no del contenido.

Eso descarta la fila en `sources`: `frecuencia_minutos` no significaría nada
porque no hay nada que cambie entre corridas. Lo que sí hace falta es poder
contestar *¿alguna vez cambia?*, y para eso está `servicios_cargas`: una fila por
entrega, con el hash del contenido y si hubo novedad.

## Trampas del formato, todas verificadas

### 1. El orden de los `<Placemark>` no es estable

Los KML los exportó Google Earth Pro 7.3.7 y los `cartodb_id` vienen
desordenados (380, 1116…; 563, 2000…). Un `sha256` de los bytes del archivo diría
"cambió" todos los días.

Es el mismo problema que CLAUDE.md documenta para `rutas_ra` —que estuvo 68 h
"sin novedad" con 25 cortes reales activos— y que resolvió
`core.geoservicios.serializar_estable` para ArcGIS/GeoServer. Acá se resuelve
igual: **el hash es canónico**, sobre las filas normalizadas y ordenadas por
`fuente_id`, nunca sobre el archivo.

### 2. `x_coord` / `y_coord` son basura; la geometría es la verdad

Cada `<Placemark>` trae la posición **dos veces**: como atributos `x_coord` /
`y_coord` y como `<Point><coordinates>`. No coinciden.

- `x_coord = 0` en **345 hospitales** y **80 comisarías**.
- Cuando no vale 0, difiere del punto real: hospital `cartodb_id` 380 tiene
  atributo `-59,7925 / -34,1747` y geometría `-59,79969978 / -34,17909226`,
  unos 800 m.
- Las 4.893 geometrías `<coordinates>`, en cambio, caen **todas** dentro del
  bbox argentino, son **todas distintas** y ninguna es `0,0`.

Es el mismo caso que `siname_eventos`, donde `properties.latitud/longitud` vienen
invertidas y la geometría está bien. **Se usa siempre `<Point><coordinates>`**;
los atributos van a `propiedades` (jsonb) para poder auditar sin volver a pedir
el archivo, pero no se usan para nada.

### 3. La provincia declarada no es confiable

Viene sin normalizar (`Cordoba`, `Sgo. Del Estero`, `Neuquen`) y hay registros
que se contradicen a sí mismos: `HOSPITAL MUNICIPAL DE SAN CARLOS - SALTA` tiene
`provincia = "Buenos Aires"` y `localidad = "Capitan Sarmiento"`.

Se resuelve por geometría contra `provincias` (migración 095) y se guardan las
**dos**, con `provincia_origen` diciendo de dónde salió cada una — el mismo
criterio que `red_vial.provincia_origen`, por la misma razón: una provincia
deducida de un campo de texto y una calculada contra el polígono no son la misma
afirmación.

### 4. Doble encoding UTF-8 en 11 registros

`GRAL: BÃ¡sicas` por `GRAL: Básicas`: 10 en hospitales, 1 en comisarías. Se
repara en el parser.

### 5. La anidación XML difiere entre archivos

Hospitales y comisarías: `<Document><Schema>…<Placemark>`.
Bomberos: `<Folder><Document id="root_doc"><Schema>…<Folder><Placemark>`.

El parser busca los `Placemark` **a cualquier profundidad**, no en una ruta fija.

### 6. La categoría sale del schema, no del nombre del archivo

El nombre del archivo ya llegó sucio (`bomberos(fuente CIPET) (1).kmz`) y el
`<Document>` interno de bomberos se llama `bomberos santa fe.kml` aunque traiga
los 1.203 puntos de todo el país. La categoría se detecta por el `name`/`id` del
`<Schema>`: `cipet_hospitales`, `cipet_policia`, `cipet_bomberos`.

### 7. Dos bomberos sin `<SchemaData>`, cargados a mano

Dos `<Placemark>` del KMZ de bomberos (Bernardo de Irigoyen, Misiones; Arroyo
Baru, Entre Ríos) no traen **ningún** `<SimpleData>` —ni siquiera `cartodb_id`—:
alguien los agregó a mano en Google Earth y todo el contenido quedó en el
`<description>` (primera línea el nombre, el teléfono en otra línea). El
`<Point>` es bueno y cae dentro del bbox.

Son servicios reales, así que **no se descartan**: el parser los rescata leyendo
el `<description>` y les da identidad sintética `sd:<hash del nombre + punto>`,
con `_sin_schemadata: "true"` en `propiedades` para que quede por escrito que su
identidad NO es un `cartodb_id`. Sin este rescate el conteo da 1.201 y no 1.203.

### 8. `camas` no siempre es un número

931 hospitales traen algo en `camas`, pero 20 de esos "algo" son texto (`No`,
`Principal`, `Dr Castineiras`, `ATENCION DE 08:00 A 13:00 Hs`). Quedan **911**
con un entero real; el valor crudo va igual a `propiedades`. "Con contenido" y
"con un número" no son lo mismo y el catálogo publica el segundo.

### 9. La provincia se resuelve contra `provincias_partes`, no `provincias`

Medido acá: `ST_Intersects` de un punto contra los polígonos provinciales
enteros no había terminado a los 90 s para una sola categoría. El índice descarta
por bbox y el bbox de Tierra del Fuego —que incluye el reclamo antártico, 3,2 M
de vértices— es medio país. Contra `provincias_partes` (el `ST_Subdivide` que ya
mantiene `sources/red_vial/provincias.py`) son ~2 s para las tres categorías.
Resultado de la primera carga: **4.893 de 4.893** resueltos por geometría, 1.370
de ellos con un texto declarado distinto del nombre oficial.

La carga sube su propio `statement_timeout` con `SET LOCAL` (el global de la base
son 30 s y esto es una reconstrucción de catálogo: 4.893 puntos contra 20.345
tramos a 25 km), igual que `core.probabilidad.reconstruir_match`.

## Campos

`cartodb_id` es **único dentro de cada archivo** (0 duplicados en los tres): con
la categoría forma la identidad estable (`UNIQUE (categoria, fuente_id)`).

Comunes: `descripcio` (nombre), `calle`, `nro`, `localidad`, `partido`,
`provincia`, `telefono`, `fecha_de_r` (relevamiento), `fecha_de_a`
(actualización).

Propios y con contenido real:

- hospitales: `camas` (931 con valor), `modalidad` (290 dicen "24 Horas"),
  `tipo_de_es`, `ca_digo_po`, `referencia`.
- bomberos: `autobombas` (602), `ambulancia` (373), `br_emerg_e`, `mail`.
- comisarías: `telefon_ce`, `fax`, `mail`, `barrio`, `piso`.

Todo lo que no se normaliza a columna queda en `propiedades` (jsonb).

## Licencia

**`desconocido`** hasta relevar. CLAUDE.md es explícito en que `desconocido` no
es `permitido`: el archivo llega por mail sin términos adjuntos y la atribución a
CIPET es lo único que se sabe. No se redistribuye hasta relevarlo (ver
`docs/licencias_fuentes.md`).

## Radio contra `red_vial`

`RADIO_TRAMO_SERVICIO_M = 25_000` (en `carga.py`). Distinto del de volcanes
(30 km, que es alcance de ceniza): acá lo que importa es tiempo de respuesta, y a
más de 25 km el servicio ya no es el que llega primero. `tramo_servicio` se
puebla con `ST_DWithin` sobre `geography` **sin cast** y se recalcula a demanda,
no por trigger: es catálogo fijo contra red fija, igual que `tramo_volcan`.

## Bajas

Un registro que deja de venir en una entrega **no se borra**: se le pone
`visto_hasta`. Un servicio que desaparece del archivo no es un servicio que dejó
de existir — puede ser un error de la entrega. Si vuelve, se reabre
(`visto_hasta = NULL`).
