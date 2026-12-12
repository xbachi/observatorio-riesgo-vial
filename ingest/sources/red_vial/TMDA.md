# TMDA — tránsito medio diario anual (Vialidad Nacional)

Es la **E** de `Riesgo = Amenaza × Exposición × Vulnerabilidad` (doctrina OMM,
WMO-No. 1150). Hasta la migración 056 el motor calculaba sólo la amenaza, así
que 26 tramos `CRITICAL` con probabilidad 1,00 eran 26 problemas
indistinguibles.

**No es una fuente del pipeline.** Es dato estático y estructural, como
`mojones_km` y `puentes_limitados`: no genera `observations` ni `events`, no
tiene corrida periódica y no aparece en `sources`.

## Cómo se carga

```bash
cd ingest
uv run python -m sources.red_vial.tmda cargar --anio 2025
# o, si ya hay un CSV scrapeado aparte:
uv run python -m sources.red_vial.tmda cargar --anio 2025 --csv /ruta/tmda.csv
```

### SIG Vial de la DNV

Para la edición 2025 se consulta por defecto la [capa oficial `TMDA_2025_DNV`](https://sigvial.vialidad.gob.ar/geoserver/dnv/ows?service=WFS&version=2.0.0&request=GetCapabilities) mediante WFS 2.0. Se solicitan `cod_ruta`, `progresiva_i`, `progresiva_f` y `tmda`. Se comprueba el total declarado, la validez de cada intervalo y la ausencia de superposiciones por ruta. Un error revierte la carga. Los registros de ediciones previas quedan disponibles para auditoría y el cruce usa sólo las secciones de la descarga actual.

Medición del 12/12/2026 sobre una base de referencia recién instalada con los postes nacionales de 2025 y las trazas provinciales del IGN. Se recibieron 1.381 secciones en 135 rutas. El aforo se pudo asociar a 3.636 de 3.706 tramos nacionales (98,1 %), 17,7 % del total de 20.576. Ninguno de los 16.870 tramos provinciales recibió aforo por progresiva. Estas cifras miden cobertura del insumo de exposición. La probabilidad se evalúa por separado.

Las filas indican `dnv-sigvial` en `tmda_fuente`. La alternativa histórica `--origen selce` requiere el visor HTML disponible. El 12/12/2026 el servidor rechazó la conexión desde el entorno de prueba. Un CSV de SelCE conserva `dnv-selce` como origen. La carga se ejecuta manualmente después de preparar la red vial.

## SelCE y relevamiento histórico de agosto de 2026

`SelCE_WEB`, el visor de tránsito de la DNV, enlazado desde
<https://www.argentina.gob.ar/transporte/vialidad-nacional/institucional/informacion-publica/tmda>.

| | |
|---|---|
| índice de rutas | `http://transito.vialidad.gob.ar:8080/SelCE_WEB/tmda/{año}/index.html` |
| tabla por ruta | `.../tmda/{año}/html_rutas/{ruta}.html` |
| ficha de estación | `.../tmda/{año}/html_tramos/{id}.html` |

Verificado el 2026-08-16 con llamadas reales:

* años con HTTP 200: **2006 … 2025**. `2026` y `2005` dan **404**.
* HTML plano sobre **HTTP sin TLS, puerto 8080**. Encoding **cp1252**,
  decimales con **coma**.
* columnas: `Número | Distrito | Límites del Tramo | Inicio | Fin | TMDA |
  Detalle | Observaciones`.
* 2025: **1.523 filas, 146 rutas, 24 distritos**. 254 filas sin aforo (194
  vacías, 60 `s/d`), que se descartan.
* distribución del TMDA 2025 sobre las 1.269 filas con valor: min **10**,
  p25 1.500, mediana **3.685**, p75 8.500, max **242.258** (RN9 km 20,11–25,88).

Es frágil (HTML de una app vieja), así que el crudo se persiste en
`tmda_secciones` **antes** de mapear nada: si mañana cambia el markup, lo ya
cargado sigue estando y el mapeo se puede rehacer sin volver a bajar.

## Lo que se descartó, y por qué

Todo verificado con llamadas reales, no supuesto:

* **datos.gob.ar** tiene **un solo** dataset (`package_search?q=TMDA` → count=1)
  y sus tres recursos apuntan al mismo WFS con la capa de **2017-2018**, que
  **no trae kilómetros**: `cod_ruta, valor, sentido, color, id_distrit, tmda17`.
  Sin km no hay forma de mapearlo a `red_vial` por progresiva. El GeoJSON además
  **timeoutea a los 180 s**; el ZIP (20 MB) baja bien pero tiene el mismo
  esquema. Inservible para esto.
* El GeoServer de transporte tiene capas con km pero de **2013**
  (`tmda_a_view`, 1.374 filas) y **2016** (`tmda_2016_view`, 1.412 filas), y la
  de 2016 trae progresivas corruptas (km 117.615).
* `publico:tmda_p` tiene 426.200 filas con progresivas y TMDA, pero **sólo 6
  rutas** (0033, 0034, 0035, 0036, 0038, 0040) y no pagina.
* **No existe ningún ArcGIS/FeatureServer propio de la DNV**:
  `sig.vialidad.gob.ar`, `geoserver.vialidad.gob.ar`, `ide.vialidad.gob.ar`,
  `servicios.vialidad.gob.ar`, `mapas.vialidad.gob.ar`, `gis.vialidad.gob.ar` y
  `www.vialidad.gob.ar` dan **NXDOMAIN**.

En agosto de 2026 se utilizó SelCE para relacionar rutas, intervalos y tránsito.

## El mapeo a `red_vial`, y la trampa que ya nos mordió

Va por `(ruta, km)` y **exige `km_oficial`**. Sin ese filtro, un "km 4" de la
RP13 cae en la RP13 de cada provincia que publica una: en la red provincial el
km de `red_vial` es un desplazamiento medido sobre la traza, no una progresiva
oficial (migración 024). Es el mismo error ya documentado en
`matching.tolerancia_km_refuerzo` del YAML de reglas.

**Cobertura histórica de SelCE** (carga del 2026-08-16, año 2025):

| jurisdicción | tramos | con `km_oficial` | con TMDA | sin TMDA |
|---|---:|---:|---:|---:|
| nacional | 3.618 | 3.618 | **3.399** (93,9 %) | 219 |
| provincial | 16.727 | 0 | **0** | 16.727 |
| **total** | **20.345** | 3.618 | **3.399 (16,7 %)** | 16.946 |

Los 16.727 provinciales quedan sin exposición **por construcción**, no por un
bug. Los 219 nacionales que faltan son rutas sin aforo publicado en 2025 (la
DNV publica 136 rutas de las 107 que tienen mojones más las que no).

Cuando una sección de la DNV cubre parcialmente un tramo de 10 km se toma el
**promedio ponderado por el solape**: el TMDA es un promedio sobre la sección,
así que ponderar por cuánto de cada sección cae adentro del tramo es la lectura
sin sesgo. La mediana de largo de sección es 14,6 km, o sea que la mayoría de
los tramos cae entero dentro de una; importa en los accesos urbanos, donde las
secciones son de 2-5 km y el TMDA salta un orden de magnitud entre una y la
siguiente.

## La normalización: percentil, no división por el máximo

`red_vial.exposicion` es el **percentil (`cume_dist`)** del TMDA dentro de la
distribución de los tramos que tienen dato.

No se divide por el máximo: la distribución es de cola larguísima —máximo
218.443 veh/día contra una mediana de 2.272 sobre `red_vial`— y dividir por el
máximo dejaría al 95 % de la red bajo 0,05, con el orden decidido por tres
tramos del acceso a Buenos Aires.

`cume_dist` y no `percent_rank`: `percent_rank` le da exactamente **0** al tramo
de menor tránsito, y un cero reintroduce el problema multiplicativo por la
ventana. `cume_dist` está en (0, 1].

**Sesgo que hay que decir**: el percentil se calcula sobre los tramos *con*
dato, casi todos de la red nacional troncal. Un percentil 0,5 quiere decir "la
mitad de los tramos nacionales medidos transita menos que este", **no** "la
mitad de la red argentina".

## Lo que esto NO hace

**No toca `amenazas.probabilidad`.** Esa columna significa *P(tramo no
transitable)* y es la única magnitud del sistema que algún día se puede
verificar contra la realidad —el catálogo `impactos` existe para eso—. Si se le
multiplicara el TMDA, el backtest se volvería imposible para siempre. La
exposición, la vulnerabilidad y el riesgo viven en columnas nuevas, y el
`estado` (INFO/WATCH/WARNING/CRITICAL) sigue saliendo **sólo** de la
probabilidad.

Verificado sobre datos reales: corriendo el motor anterior y el nuevo contra la
misma base y el mismo instante, **42.933 pares (tramo, ventana) dieron
probabilidad y estado idénticos, con 0 diferencias**.

## Lo que queda sin hacer

* **Susceptibilidad geológica** (WFS de SEGEMAR,
  `https://sigam.segemar.gov.ar/geoserver217/wfs`, capas de remoción en masa y
  avalancha). Es dato estático y el lugar correcto sería una columna más de
  `red_vial`, cargada una vez, igual que esto. No se implementó: hoy la
  vulnerabilidad de un tramo cordillerano con ladera inestable es la misma que
  la de uno de llanura.
* **Composición vehicular.** 441 tramos de 2025 tienen ficha
  (`html_tramos/{id}.html`) con % de pesados, hora de diseño H30 y distribución
  por sentido. Para un observatorio de **carga**, el % de camiones es mejor
  proxy de exposición que el TMDA total: 3.000 veh/día con 40 % de pesados
  importan más que 10.000 con 3 %. No se ingirió; es la primera mejora obvia.
* **Serie histórica.** Las fichas traen 2017-2025. Serviría para ver si un
  tramo está creciendo, que es otra cosa que el nivel.
