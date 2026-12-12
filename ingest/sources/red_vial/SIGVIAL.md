# SIGVIAL — GeoServer de Vialidad Nacional

## Actualización del 12 de diciembre de 2026

El [catálogo publicado por DNV](https://sigvial.vialidad.gob.ar/geoserver/dnv/ows?service=WFS&request=GetCapabilities&version=2.0.0) cambió de edición. La consulta de las capas vigentes devolvió 27.519 postes kilométricos, 37.361 drenajes, 10.800 registros de puentes con 5.400 identificadores únicos y 25 túneles. La importación local dio 70.305 anclas en 146 rutas. Se valida el total de la descarga si el servidor lo informa. La capa puntual de conteos de 2024 dejó de figurar. Las líneas de tránsito medio diario pertenecen a otro proceso.

En una instalación nueva, `cli.py mojones cargar` usa `dnv:Postes_Kilometricos_2025`. En una instalación con datos respeta la edición registrada. Al actualizar, las filas anteriores de `mojones_km` se identifican como `siname` por ser el único conector anterior. Si la instalación hizo una importación manual, revisar esa identificación. La carga de anclas guarda el nombre de la capa de procedencia en `anclas_km.edicion`. Los registros previos sin edición quedan identificables.

## Estudio de la edición 2024

`https://sigvial.vialidad.gob.ar/geoserver/dnv/ows` — WFS 2.0, **público y sin
token**. Es el GeoServer propio de la DNV, no un espejo.

Durante mucho tiempo se dio por cerrado en este proyecto que *ninguna fuente
pública argentina publica progresiva*: el WFS del IGN no la trae, la capa de
mojones del portal SINAME no alcanza y `indicadores_km` resultó ser 2.202 puntos
sin campo de ruta. **Era falso.** Este GeoServer publica 19 capas y todas traen
`cod_ruta` + progresiva + geometría.

## Cómo se consulta

```
GET https://sigvial.vialidad.gob.ar/geoserver/dnv/ows
    ?service=WFS&version=2.0.0&request=GetFeature
    &typeNames=dnv:Postes_Kilometricos_2024
    &outputFormat=application/json&count=10000&startIndex=0
    &sortBy=id_mojon
```

* `sortBy` **es obligatorio** para paginar. Sin él, la segunda página de una
  capa sin clave primaria devuelve HTTP 400 con
  `Cannot do natural order without a primary key`.
* `GetCapabilities` lista las 19 capas; `DescribeFeatureType` con varios
  `typeNames` separados por coma devuelve todos los esquemas en una llamada.
* Las geometrías vienen en **EPSG:4326 y en 3D**: la tercera coordenada es la
  altura en metros.

## Las 19 capas

| capa | features | campo de km | geometría |
|---|---:|---|---|
| `Señales_2024` | 59.640 | `progresiva` | punto |
| `Drenajes_Transversales_2024` | 37.361 | `progresiva_i` | punto |
| `Postes_Kilometricos_2024` | 27.519 | `progresiva` | punto |
| `Puentes_2024` | 10.800 | `Prog_inicial` | punto |
| `Alambrados_2024` | 5.092 | `progresiva_i` / `_f` | línea |
| `Banquinas_2024` | 3.973 | `progresiva_i` / `_f` | línea |
| `Tipo_de_pavimento_2024` | 3.039 | `prog_inicial` / `_final` | línea |
| `Interseccion_2024` | 2.358 | `progresiva` | punto |
| `TMDA_Vehículos_Pesados_2024` | 1.266 | `progresiva_i` / `_f` | línea |
| `Nivel_Servicio_H_2018` / `_NH_2018` | 1.220 c/u | — | línea |
| `Topografía_2024` | 730 | `progresiva_i` / `_f` | línea |
| `Tipos_de_Caminos_2024` | 656 | `progresiva_i` / `_f` | línea |
| `Cruces_FFCC_anivel2024` | 321 | `progresiva` | punto |
| `Red_Vial_Nacional_2024` | 296 | `Progresiva_Final` | línea (el eje) |
| `Conteos_vehiculares_2024` | 252 | `progresiva` | punto |
| `Control_acceso_2024` | 142 | `progresiva_i` / `_f` | línea |
| `Obras_en_ejecución` | 82 | `pki` / `pkf` | línea |
| `Túneles_2024` | 24 | `Prog_inicial` | punto |

El nombre del campo de progresiva **cambia por capa** y hasta de mayúsculas
(`progresiva`, `progresiva_i`, `Prog_inicial`, `prog_inicial`), igual que el del
código de ruta (`cod_ruta` o `RTN`). Por eso el cargador tiene un catálogo
explícito (`sigvial.CATALOGO`) y no adivina nada.

## Qué se carga, y por qué no se cargan las más densas

Sólo capas de **punto**, que son las que sirven como ancla, y sólo las que
pasaron la medición de error. Se midió cada capa contra la posición que dan los
postes, mirando únicamente las anclas encerradas por dos postes a ≤ 2 km (ahí la
interpolación es confiable y lo que se mide es el error de la capa, no el del
método):

| capa | evaluables | mediana | p99 | > 2 km |
|---|---:|---:|---:|---:|
| drenajes | 27.634 | 6,9 m | 238 m | **0,00 %** |
| puentes | 7.314 | 10,5 m | 233 m | **0,00 %** |
| conteos | 174 | 0,0 m | 109 m | **0,00 %** |
| túneles | 24 | 63,8 m | 736 m | **0,00 %** |
| señales | 47.020 | 37,6 m | 4.492 m | **5,70 %** |
| intersecciones | 1.499 | 38,0 m | 5.619 m | **7,47 %** |
| cruces de FFCC | 205 | 83,3 m | 14.322 m | **6,34 %** |

Las tres últimas son las más densas y son las peores: la progresiva de una señal
suele ser la del hecho que anuncia, no la del cartel. Y aportan poco: sumarlas
sube el cierre del hueco de 448 a 456 tramos de 511 (+1,5 pp) a cambio de meter
un 6 % de anclas con más de 2 km de error. Una ancla mal ubicada es peor que
ninguna, así que quedan en el catálogo con `usable=False` y su motivo.

## La discrepancia con `mojones_km` (importante)

Las dos capas comparten 24.381 claves `(ruta, km)`. **Las dos caen sobre el eje
de la ruta**: los postes de DNV son literalmente vértices del eje (mediana 0 m
contra `Red_Vial_Nacional_2024`) y los mojones del espejo SINAME están a 0,8 m de
mediana y 4,9 m de p90. Ninguna está mal ubicada.

Pero el punto que cada una le asigna al **mismo número de km** difiere: mediana
19,6 m, p90 1.506 m, y en cuatro rutas la diferencia es sistemática y de
kilómetros.

| ruta | claves | mediana | p90 |
|---|---:|---:|---:|
| RN38 | 507 | 2.078 m | 4.198 m |
| RN60 | 339 | 1.484 m | 2.928 m |
| RN152 | 273 | 1.057 m | 3.166 m |
| RN34 | 1.015 | 1.043 m | 4.064 m |

Son dos épocas distintas del mismo sistema de referencia lineal: el camino es el
mismo y el km se corrió (rebalizado / variante). Por eso **no se mezclan**: la
vista `anclas_ruta_km` toma DNV 2024 para toda ruta que DNV publique y deja a
`mojones_km` sólo las rutas que DNV no tiene. Hoy esa lista está vacía: las 107
rutas de `mojones_km` están todas cubiertas, y `anclas_km` llega a **146**.

## Elevación

Se **descarta** a propósito: `anclas_km.geom` es `geography(POINT, 4326)` igual
que `mojones_km`, y meter Z dejaría media red en 2D y media en 3D. Queda anotado
que el dato existe y es gratis de volver a bajar: **hoy no tenemos altimetría por
ninguna otra vía**, y sirve tanto para la trampa del puente como para
deslizamientos.

## `Puentes_2024` como geolocalizador de `puentes_limitados` (spike 2026-08-17)

`puentes_limitados` (el listado de puentes con restricción de PESO que publica
la DNV en PDF, ver migración 018 y `sources/vialidad_nacional/puentes.py`)
nunca trae coordenadas: su `geom` se completaba interpolando `mojones_km`, lo
que dejaba 17 de 123 puentes (14 %) sin geometría — sobre todo en códigos de
ruta no numéricos (`1V08`, `A001`, `PEPS`) o tramos sin mojones cerca.

Se evaluó si `dnv:Puentes_2024` podía reemplazar al PDF como fuente primaria.
**No**: verificado contra `DescribeFeatureType` el 2026-08-17, la capa trae
`id_estructura`, `RTN` (ruta), `FNA` (nombre genérico tipo `"RN_A014"`, no el
nombre real del puente), `Distrito`, `Ubicación`, `Tipo_estructura`,
`Descripción` (autogenerada, `"Ruta Nac. A014 Km 0.00"`), `Año_construcción`,
`Longitud` (longitud de la estructura, no el km), `Prog_inicial`, `Prog_final`
y `geom` — **ninguna columna de límite de carga, gálibo o ancho**. Solo sirve
para identificación + geometría, no reemplaza al PDF.

Por eso se usa como lo que sí puede: `cli.py puentes cargar --wfs` cruza cada
fila de `puentes_limitados` sin `geom` contra las anclas de `dnv:Puentes_2024`
por `ruta` (misma normalización que `anclas_km`) + `km` con tolerancia de
2 km, y toma la más cercana (`sources/vialidad_nacional/puentes.py::
mejor_ancla_wfs` / `completar_geom_wfs`). Resultado: 106/123 (86 %) → 119/123
(97 %). Los 4 que quedan son los puentes de acceso a CABA del listado (código
`PEPS`: Avellaneda, Pueyrredón, Victorino De La Plaza, Alsina), que no forman
parte de la Red Troncal Nacional (`RTN`) y por lo tanto no están en la capa.
Quedan documentados en `docs/puentes_sin_geom.md`. El origen de `geom` queda
en `puentes_limitados.geom_fuente` (migración 093): `'mojones_km'` o
`'dnv_wfs_puentes_2024'`.

Licencia: la misma que las otras capas de este GeoServer ya relevadas en
`docs/licencias_fuentes.md` (no declarada).

## Rarezas verificadas

* `Puentes_2024` publica **cada puente exactamente dos veces**: 10.800 features
  para 5.400 `id_estructura`, y los 5.400 pares son idénticos (misma coordenada
  al metro, misma progresiva). La clave `(capa, id_externo)` los colapsa sola.
* Los códigos de ruta no numéricos (`A007`, `1V08`, `24CI`: accesos, variantes y
  ramales) se guardan tal cual, igual que en `mojones_km`, y nunca matchean con
  lo que reportan las fuentes.
* `Red_Vial_Nacional_2024` es **el eje completo de la red nacional** en 296
  features (la RN3 sentido A tiene 14.229 vértices). No se carga todavía; se usó
  para verificar que las dos capas de anclas caen sobre el camino.

## Comandos

```bash
cd ingest
uv run python -m sources.red_vial.sigvial capas    # catálogo y qué se usa
uv run python -m sources.red_vial.sigvial cargar   # llena anclas_km
uv run python -m sources.red_vial rellenar         # dibuja los tramos sin traza
```

No hay subcomando en `cli.py`: es dato estático y de carga única, como
`mojones cargar`.
