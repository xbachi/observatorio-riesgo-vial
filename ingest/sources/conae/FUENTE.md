# Fuente `conae` — Condición antecedente del suelo

## Por qué existe

El SMN define su criterio de alerta con tres parámetros, y el tercero se llama
**«factor adverso»**: una situación *no necesariamente meteorológica* que
aumenta el impacto. El primer ejemplo que cita el propio organismo es **suelo
saturado**.

Es la diferencia entre 60 mm de lluvia sobre suelo seco —que se absorben— y los
mismos 60 mm sobre suelo ya saturado, que corren por arriba e inundan. Hasta
esta fuente el motor no tenía **ninguna** noción de condición antecedente:
`weather_samples` mide lo que cae, y nada medía en qué estado está el suelo
donde cae. Las dos situaciones entraban al motor como el mismo número.

Esta fuente llena ese hueco. **No es una señal que dispare sola** —el suelo
mojado no corta una ruta— sino un **modulador** de las señales de lluvia y de
crecida. Ver «El enganche al motor» al final.

> **Decisión de diseño (aprobada): la variable rectora es el índice de
> precipitación antecedente (API), no la humedad de suelo.** El producto que se
> llama «humedad de suelo» sólo se genera para la región pampeana (~28 % de la
> red, efectivo) y es salida de un modelo agronómico; el API cubre el 100 % de
> las celdas, todos los días. La humedad de suelo queda como **corroboración
> donde existe**. La justificación con números está en «Cobertura».

---

## Los cuatro geoservicios: veredicto de accesibilidad

Los cuatro GeoServers responden **HTTP 200 sin credencial**. Verificado con
`curl` el 2026-08-16:

| Endpoint | GetCapabilities | Capas con fecha |
|---|---|---|
| `geoservicios3…/HumedadDeSuelos/wms` | 200, 258 kB | 28 |
| `geoservicios2…/EstatusHidrico/wms` | 200, 240 kB | 21 |
| `geoservicios2…/Inundaciones/wms` | 200, 212 kB | 7 |
| `geoservicios2…/PrecipitacionAcumulada/wms` | 200, 376 kB | 86 |

### ¿Hay vía de datos y no sólo de imagen? — Se probaron las tres

**1. WCS: NO. Está deshabilitado en los dos hosts.**

```
$ curl "https://geoservicios3.conae.gov.ar/geoserver/HumedadDeSuelos/wcs?service=WCS&version=2.0.1&request=GetCapabilities"
<ows:ExceptionReport version="1.0.0">
  <ows:Exception exceptionCode="ServiceUnavailable">
    <ows:ExceptionText>Service WCS is disabled</ows:ExceptionText>
  </ows:Exception>
</ows:ExceptionReport>
```

Idéntico en `geoservicios2`. Un WCS habría dado el valor del píxel directamente
y en bloque; no está.

**2. WFS: responde, pero está vacío.** `GetCapabilities` devuelve 91 kB de XML
válido y **cero `FeatureType`**. Es coherente: son workspaces de raster puro, no
hay nada vectorial que publicar.

**3. `GetMap` con `format=image/geotiff`: NO sirve, y es la trampa más fácil.**
El formato figura en las capacidades, así que parece la solución obvia —bajar el
raster entero de una y muestrear localmente. Pero lo que devuelve es la imagen
**ya coloreada con el SLD**:

```
$ curl -o t.tif "…request=GetMap&layers=MHS_GPMIMERG_APIDIARIO_1&…&format=image/geotiff"
$ file t.tif
t.tif: TIFF image data, big-endian, height=40, bps=8, compression=none,
       PhotometricIntepretation=RGB Palette, width=60
```

`bps=8` + `RGB Palette`: 8 bits de índice de paleta, no el float del dato.
Recuperar el valor exigiría invertir el colormap, que además es de tipo
`intervals` —o sea que cuantiza en escalones de 25 mm— y devolvería el escalón,
no el número. **Es exactamente el caso de «una imagen no es un dato».**

**4. `GetFeatureInfo` con `INFO_FORMAT=application/json`: SÍ, y da el valor
crudo del píxel.** Es la única vía.

```
$ curl "…request=GetFeatureInfo&layers=MHS_GPMIMERG_APIDIARIO_1&query_layers=…&info_format=application/json&…"
{"type":"FeatureCollection","features":[{"type":"Feature","id":"","geometry":null,
  "properties":{"APIDIARIO":10.392066955566406}}], …}
```

Float completo, sin cuantizar. Requiere `styles=` aunque no se pida imagen (si
falta: `GetMap STYLES parameter is mandatory`).

### Lo que rescata el costo

`GetFeatureInfo` es punto a punto, así que a priori serían 4 llamadas por celda.
Dos hallazgos lo bajan a **1**:

- **`feature_count` > 1 con `query_layers=a,b,c` devuelve todas las capas.** Sin
  `feature_count` GeoServer devuelve **sólo la primera, en silencio** — un bug
  de ingesta listo para pasar desapercibido.
- **El endpoint *global* `/geoserver/wms` cruza workspaces.** No hace falta
  pegarle por separado a `EstatusHidrico` y a `Inundaciones`: una sola llamada
  a `geoservicios2.conae.gov.ar/geoserver/wms` trae API + percentil + número de
  curva + agua en superficie.

```
$ curl -G "https://geoservicios2.conae.gov.ar/geoserver/wms" \
   --data-urlencode "request=GetFeatureInfo" \
   --data-urlencode "layers=MHS_GPMIMERG_APIDIARIO_1,MHS_GPMIMERG_PCNTLAPI_1,MHS_GPMIMERG_CNDINAMICO_2,NOAA20-SNPP-GOES19_VIIRS-VIIRS-ABI_FLD_1" \
   … --data-urlencode "feature_count=20"
{"features":[{"properties":{"APIDIARIO":10.392066955566406}},
             {"properties":{"PCNTLAPI":57.87234878540039}},
             {"properties":{"CNDinamico":-3.3999999521443642E38}},
             {"properties":{"FLD":1}}], "numberReturned":4, …}
```

### `PrecipitacionAcumulada`: se descarta, y no por no poder

Es el cuarto servicio y **funciona igual de bien**; no se ingiere por decisión,
no por barrera técnica. Sus 86 capas son precipitación acumulada (CHIRPS,
CMORPH2, GPM-IMERG diaria y mensual), predicción de nieve GFS y densidad de
rayos GLM. **La precipitación ya la tenemos**, con más resolución temporal
(horaria, no diaria) y con pronóstico a 48 h, vía `clima`/Open-Meteo; y la
lluvia ya observada por satélite está *adentro* del API, que es su integral
decaída. Ingerirla sería pagar 2.145 llamadas diarias para duplicar una
variable que ya está mejor cubierta. Los rayos (`GOES19_GLM_DEDT`) sí serían
información nueva, pero son un fenómeno distinto de la rama hídrica y no entran
en el alcance de esta fuente.

---

## La trampa de los sufijos `_1 .. _7`

Los sufijos son **una ventana móvil de los últimos siete días y rotan todos los
días**. `DSS_MSM_1` es el 14 de agosto hoy y va a ser el 15 mañana.

Y **no rotan parejo**. Medido en el `GetCapabilities` real del 2026-08-16:

```
MHS_GPMIMERG_APIDIARIO_1   -> 2026-08-15   (el día anterior, como se espera)
MHS_GPMIMERG_CNDINAMICO_1  -> 2025-05-25   (¡quince meses atrás!)
MHS_GPMIMERG_CNDINAMICO_2  -> 2026-08-15   (el día anterior)
```

En la capa de Número de Curva el `_1` apunta a un mapa viejo y el dato fresco
está en el `_2`. Código que asuma «el `_1` es el más nuevo» guardaría un dato de
hace más de un año creyendo que es de ayer — **y no fallaría**: guardaría un
número perfectamente plausible.

**Por eso la fecha se lee siempre del `<Title>` de `GetCapabilities` y la capa se
elige por fecha, nunca por sufijo** (`capas.py`). Lo mismo vale para el nombre de
la familia de inundaciones, que lleva el satélite adentro: en el servicio
conviven hoy `…GOES16_…` (congelada en 2025-06) y `…GOES19_…` (viva). El nombre
se matchea por expresión regular, no literal.

---

## Qué se ingiere, en qué unidad, y con qué escala oficial

La escala es **siempre la del organismo**, leída del manual de usuario del
producto y del SLD que publica el propio GeoServer (`request=GetStyles`).

| Columna | Producto | Unidad / escala | Fuente de la escala |
|---|---|---|---|
| `api_mm` | API diario | **mm** | SLD rotula «0 mm, 10 mm, 25 mm … 300 mm» |
| `api_percentil` | Percentiles del API semanal | **percentil 0–100** vs. 20 años | Abstract de la capa + manual |
| `cn_dinamico` | Número de Curva dinámico | **[0, 100] adimensional** (no es %) | manual, textual |
| `agua_pct` | Fracción de agua en superficie | **% 0–100** | manual |
| `humedad_suelo_pct` | Humedad del perfil 0–50 cm | **% volumétrico** | manual (`100 × Vol.agua/Vol.matriz`) |
| `humedad_percentil` | Rango de percentiles de humedad | **percentil 1–100** | manual |
| `humedad_clase` | ídem, clasificado | **5 clases de la CONAE** | Tabla 1 del manual + SLD |

### Las clases de humedad son de la CONAE, no nuestras

Del SLD `estilo_DSS_PSM`, que las publica valor por valor (la Tabla 1 del manual
da los mismos cortes pero como intervalos abiertos, y no dice de qué lado cae
el 84):

| Percentil | Clase |
|---|---|
| 1–2 | Extremadamente seco |
| 3–16 | Seco |
| 17–83 | Normal |
| 84–98 | Húmedo |
| 99–100 | Extremadamente húmedo |
| 0 / 255 | No dato / Misceláneas |

### Para `api_percentil` NO hay clasificación oficial, y no se inventa una

La CONAE publica para el percentil del API sólo **intervalos de dibujo** en su
leyenda (0, 2, 5, 10, 20 … 90, 95, 100), que son cortes de color y no clases
nombradas. El manual del producto no define categorías. **Por eso no existe una
columna `api_clase`**: se guarda el número y se declara acá que no hay
clasificación oficial. Poner cortes propios sería exactamente lo que la casa no
hace.

### Los centinelas, que es donde esto se rompe en silencio

Un raster servido como imagen no falla cuando miente: devuelve un número
plausible. Los tres casos reales, todos manejados en `valores.py` y testeados:

- **`-3.4e38`** — nodata de GeoTIFF float. Llega tal cual en el JSON
  (`{"CNDinamico": -3.3999999521443642E38}`).
- **`0` en el producto de humedad de suelo = «dato no válido»**, *no* 0 % de
  humedad. Es lo que devuelve buena parte de la región pampeana cualquier día
  (31 de 80 celdas muestreadas). Leerlo como medición convertiría un agujero del
  producto en el suelo más seco del país — la conclusión opuesta a la correcta.
  `255` es «miscelánea» (cuerpos de agua, ciudades).
- **La capa de agua en superficie mezcla códigos con una rampa desplazada.**
  Literal del manual:

  ```
  0        -> no dato
  1        -> nubes
  2        -> cuerpos de agua permanente
  100..200 -> fracción de agua, donde (valor - 100) = % de inundación
  ```

  Un `1` o un `2` leídos como si la banda fuera continua darían «1 % y 2 % de
  agua», cuando significan «no vi nada porque había nubes» y «acá siempre hay un
  río». Por eso hay dos columnas, `agua_clase` y `agua_pct`, y un CHECK en la
  base que impide escribir un porcentaje si la clase no es `fraccion`.

---

## Cobertura: el número que decidió el diseño

Contado contra las **2.145 celdas vigentes** de `celdas_clima`:

| Producto | bbox declarado | Celdas cubiertas |
|---|---|---|
| API diario / percentil del API | lat −56…−9, lon −79…−34 | **2.145 (100 %)** |
| Agua en superficie | lat −55,9…−15, lon −75…−45 | 2.145, salvo **79 al sur de −50** (el manual declara que no hay producto ahí) |
| Humedad de suelo (SAOCOM) | lat −40,6…−28, lon −68,3…−56,3 | **1.008 (47 %)** |
| Número de curva dinámico | lat −41,1…−27,9, lon −68,3…−56,5 | 1.024 (48 %) |

Y dentro de su propio bbox el producto de humedad de suelo **tampoco está
completo**: sobre 80 celdas muestreadas al azar dio dato real en 48 (60 %), `0`
en 31 y `255` en 1. O sea que **la capa que da nombre al producto —«humedad de
suelo», la que uno iría a buscar primero— cubre en la práctica ~28 % de la red
en un día dado.**

Reconfirmado el **2026-08-20** contra el `GetCapabilities` en vivo: las 28 capas `DSS_*`
siguen declarando `lon −68,3…−56,3 / lat −40,6…−28,0`, mientras las de API y percentil declaran
`lon −79…−34 / lat −56…−9`. Traducido a la unidad que le importa al motor: **8.858 de los
20.282 tramos de `red_vial` con geometría (43,7 %) caen fuera del bbox de humedad**, entre
ellos toda la Patagonia y todo Cuyo.

Y desde esa misma fecha **la ausencia dejó de ser silenciosa**: `persistir_extra` cuenta las
celdas que volvieron sin humedad ni percentil y lo publica en las métricas de la corrida y en
la `nota()` de la fuente. No es un fallo y no pausa nada —es cobertura declarada del producto—
pero antes no quedaba ningún rastro de que la celda se había pedido y había vuelto vacía, que
es justo lo que hace falta para no confundir "no hay dato" con "el suelo está seco".

**Y la causa no es la que uno supondría.** No son las pasadas del satélite: el
manual dice que el producto sólo se *genera* para la Región Pampeana, que es el
dominio donde la CONAE corre el modelo de suelos y cultivos (DSSAT) en el que
asimila la humedad superficial de SAOCOM. Fuera de ese dominio **no hay producto
y no lo va a haber por esperar más días**. Lo mismo el Número de Curva, limitado
a Buenos Aires, Córdoba, Santa Fe, Entre Ríos y La Pampa por disponibilidad de
datos de suelo.

> **Por eso el orden de esta fuente es el inverso al que sugiere la intuición.**
> La variable principal **no** es la humedad de suelo: es el **API**, el índice
> de precipitación antecedente, que es un producto derivado de GPM IMERG —no de
> un radar de apertura sintética— y por eso cubre el país entero todos los días.
> La humedad de suelo es **corroboración donde existe**, y donde existe es
> justamente sobre los corredores `c1` y `c2`.

Un detalle que importa para no sobreestimar el producto de humedad: **no es la
lectura directa del radar de SAOCOM.** Es la salida de un modelo de cultivos
(DSSAT) que asimila la humedad superficial de SAOCOM por filtro de Kalman. Y
dentro de cada «Zona Homogénea» el valor es idéntico, así que la resolución
nominal de 0,01° es aparente. La variante `…KR` (krigeada) es esa misma salida
interpolada entre centroides de zonas; se usa **sólo como respaldo** cuando la
cruda no trae dato, y queda marcada en `humedad_krigeada` para que el motor sepa
cuál está leyendo.

### Las 49 celdas sin API: la máscara terrestre de IMERG

En la carga real, 2.096 de las 2.145 celdas trajeron API. Las 49 restantes
(2,3 %) devuelven el centinela `-3.4e38` en la propia capa, no un feature
omitido: son centros de celda que caen **sobre el mar** —canal Beagle, costa
atlántica de Santa Cruz y Chubut, Río de la Plata—, donde el producto, que es
sólo terrestre, no tiene píxel. 39 de esas 49 tienen tramos de red asignados
(la ruta corre por la costa y el centro de la celda de 0,35° queda en el agua).
Quedan en `NULL` y el modulador es neutro ahí. **No es una falla de la
ingesta y no se «arregla»** moviendo el punto de muestreo: la clave de la serie
es el centro de la celda y no se toca (ver `clima/FUENTE.md`).

### Resolución nativa, medida y no supuesta

Transecto de 45 puntos cada 0,02° sobre lat −33, leyendo el valor del píxel:
el API cambia **exactamente cada 0,10°** (0,1° es la grilla de GPM IMERG, ~11
km). La grilla `celdas_clima` es de 0,35°, o sea **más gruesa que el producto**:
cada celda cae dentro de un píxel IMERG y lo submuestrea. Es el mismo
compromiso que ya toma `clima`, y por la misma razón: muestrear más fino no
traería información nueva.

---

### La prueba de que discrimina (carga real del 2026-08-16, día 2026-08-15)

| | celda | lat, lon | `api_mm` | `api_percentil` |
|---|---|---|---|---|
| **Saturado** | 630 | −38,68, −70,88 (cordillera neuquina) | **83,7** | **100,0** |
| **Seco** | 8 | −54,43, −68,08 (Tierra del Fuego) | **0,6** | **0,0** |

Distribución nacional del percentil del API (2.096 celdas con dato): recorre
los diez tramos, con la moda en 90–100 (673 celdas: invierno húmedo en la
Patagonia andina y el centro) y 64 celdas en 0–10. No está «todo igual».

Y un cruce que vale más que la distribución: **dos productos independientes
coinciden.** Sobre las 576 celdas donde SAOCOM y el API existen a la vez, la
clase oficial de humedad de suelo ordena `seco < normal < húmedo` y el
percentil promedio del API acompaña monótonamente:

| `humedad_clase` (SAOCOM) | celdas | percentil API promedio | API promedio (mm) |
|---|---|---|---|
| seco | 9 | 45,3 | 2,0 |
| normal | 427 | 67,5 | 10,1 |
| húmedo | 140 | 70,5 | 11,1 |

Un modelo agronómico que asimila radar y una integral de lluvia satelital
llegan al mismo orden. Es la evidencia de que usar el API como rector y SAOCOM
como corroboración no es un compromiso por cobertura: es coherente.

## Muestreo, ritmo y costo

Se muestrea por **celda de `celdas_clima`** (2.145), no por tramo (20.345). Los
tramos llegan igual y gratis: el mapeo `tramo_celda_clima` de la migración 040 ya
resuelve tramo → celda más cercana, y la vista
`condicion_antecedente_por_tramo` lo aprovecha. Muestrear por tramo sería
pedirle diez veces lo mismo al servidor de un organismo público.

| | valor |
|---|---|
| Llamadas a `geoservicios2` (4 capas, 1 por celda) | 2.145 |
| Llamadas a `geoservicios3` (4 capas, sólo dentro del bbox) | 1.008 |
| **Total por corrida** | **3.153** (medido: 3.153 exactas) |
| Frecuencia | **1440 min (diaria)** |
| Techo de ritmo | 4 consultas/s (`SEGUNDOS_POR_CONSULTA = 0.25`) |
| Duración medida | **14 min 24 s** (864 s), 0 errores, 0 reintentos |
| Filas | 2.145 (una por celda) |
| Disco | tabla + índices **1,2 MB**; 9 `raw_documents`, 318 kB |

Las 1.137 celdas fuera del bbox de humedad **no se consultan**: son llamadas que
no se le piden al organismo para que conteste «nada».

**La frecuencia es diaria porque los productos son diarios.** El API se publica
una vez por día y el percentil es semanal: correr más seguido no traería un
número nuevo, sólo martillaría el servicio.

La CONAE **no publica ningún límite de uso**, así que 4/s no sale de un tope
declarado: sale de elegir un ritmo que no le mueva la aguja a nadie. El
`User-Agent` es honesto e identificable —
`ObservatorioRiesgoVial/1.0 (observatorio interno de riesgo vial; spelella@gmail.com)` —
para que si el tráfico molesta puedan pedirnos que paremos en vez de bloquear
una IP a ciegas.

---

## Modelo: es medición, no hecho reportado

Igual que `weather_samples`, `niveles_rio`, `focos_calor` e
`indices_peligro_fuego`: **`extraer()` devuelve siempre `[]`** y las filas van a
`condicion_antecedente` desde `persistir_extra(cur, doc)`. **No genera
`observations` ni `events`.** Un suelo mojado no es un hecho sobre la ruta.

Un `DocumentoCrudo` por **lote de 250 celdas** (9 por corrida). Un documento por
celda serían 783.000 `raw_documents` al año para guardar nueve números cada uno.

La URL del documento lleva la **fecha y el lote, y no la hora**: dos corridas del
mismo día con el mismo dato dan el mismo `contenido_hash` y el runner las
reconoce como el mismo documento en vez de duplicar. El upsert va por
`(celda_id, fecha)`, así que **la segunda corrida del día actualiza y no
duplica**.

`filas(doc)` es función del documento y de nada más: reprocesar un
`raw_document` reescribe exactamente las mismas filas.

> **Ojo con `cli.py reprocess`.** `core/runner.reprocesar_raw_document` sólo
> vuelve a llamar a `extraer`, **nunca a `persistir_extra`**: para las fuentes
> que escriben series (`clima`, `conae`) no reescribe nada, y termina con
> «0 observaciones» sin avisar. Es una limitación del runner, no de esta
> fuente. Mientras exista, el camino es
> `uv run python -m sources.conae reprocesar <raw_document_id>`, que llama al
> upsert directamente. Verificado: 145 encontradas, 0 nuevas, misma cantidad
> de filas antes y después.

### Volumen
2.145 filas/día ⇒ **~783.000 filas/año, ~0,2 GB** con índices. **No se define
purga**: es tres órdenes de magnitud más barata que `weather_samples` (367.000
filas/día) y su valor está justamente en el histórico — para calibrar el
modulador hay que poder cruzar «cómo estaba el suelo» con «qué pasó después».

---

## El enganche al motor

`core/probabilidad.py` **no se tocó** (lo está trabajando otro agente). Esto es
la especificación para que otro lo aplique sin volver a investigar.

### La forma (decidida): modulador explícito, no fenómeno propio

La condición antecedente **no es un fenómeno del motor y no dispara nada por sí
sola**. Nunca debe existir una señal `suelo_saturado` que aporte probabilidad
por su cuenta: el suelo mojado no corta una ruta, y una fuente que aportara sola
convertiría media Argentina en riesgo permanente cada invierno.

Es un **modulador explícito**: multiplica la señal de lluvia y la de crecida que
ya existen, y nada más.

```
p_lluvia_modulada  = min(p_lluvia  × factor_antecedente(celda), techo_absoluto)
p_crecida_modulada = min(p_crecida × factor_antecedente(celda), techo_absoluto)
```

Tres propiedades que no son negociables:

1. **Nunca crea una señal.** Si `p_lluvia` es 0 porque no llovió, el producto
   es 0 con cualquier suelo. El multiplicador se aplica a señales que ya se
   dispararon.
2. **Va con tope.** Ni el suelo más saturado del país convierte una llovizna
   en corte: el factor está acotado (`techo` del YAML) y además el resultado
   modulado no puede superar el techo absoluto que el motor ya usa para cada
   señal. Un factor de 1,30 sobre una señal de 0,10 da 0,13, no un corte.
3. **Es simétrico alrededor de 1,0**: sube cuando el suelo está más húmedo que
   lo normal, baja cuando está más seco, y es exactamente neutro en la mediana
   climatológica y ante ausencia de dato.

### La variable rectora: `api_percentil`, no la humedad de suelo ni los milímetros

Primero la jerarquía, porque es la decisión de diseño de esta fuente:

- **Rector: `api_percentil`.** 100 % de cobertura, diario, normalizado.
- **Corroboración: `humedad_clase`.** Sólo refuerza (o atenúa) el factor que
  ya salió del percentil del API, y sólo donde existe. Nunca es la entrada
  única, o el 72 % de la red quedaría sin modulador.
- **No entran:** `cn_dinamico` (48 % de cobertura) y `agua_clase` (sesgo de
  nubes sin cuantificar; y `agua_permanente` no es novedad).

Y después el porqué del percentil y no de los milímetros:

`api_percentil`, no `api_mm`. El percentil está normalizado **contra 20 años de
climatología del propio píxel**, y eso es lo que hace comparable a Misiones con
la meseta patagónica: 10 mm de API es sequía en una y mucho en la otra. Un
umbral en mm sería un umbral distinto en cada punto del país — el mismo error
que la migración 040 corrigió en el muestreo de clima.

### La forma propuesta, **declarada sin calibrar**

```yaml
# reglas_probabilidad.yaml  (PROPUESTA, NO CALIBRADA)
factor_antecedente:
  variable: api_percentil        # 0-100, percentil vs. 20 años
  # Lineal por tramos entre estos puntos de control:
  #   percentil 20  -> 0,85   (suelo más seco que lo normal: absorbe)
  #   percentil 50  -> 1,00   (normal: no modifica nada)
  #   percentil 80  -> 1,15
  #   percentil 95  -> 1,30   (suelo saturado: la lluvia corre por arriba)
  puntos: [[20, 0.85], [50, 1.00], [80, 1.15], [95, 1.30]]
  # Fuera de estos bordes se satura, no se extrapola.
  piso: 0.85
  techo: 1.30
  # Si no hay dato o está viejo, el modulador es NEUTRO. Nunca se supone
  # saturación por ausencia de información.
  sin_dato: 1.00
  dias_atraso_max: 3
  # Corroboración por humedad de suelo SAOCOM, SOLO donde existe. Ajusta el
  # factor que ya salió del percentil del API; nunca lo reemplaza.
  corroboracion_humedad:
    extremadamente_humedo: +0.05
    humedo:                +0.02
    normal:                 0.00
    seco:                  -0.02
    extremadamente_seco:   -0.05
    sin_dato:               0.00     # el 72 % de la red cae acá: neutro
  # El producto modulado nunca supera el techo que el motor ya aplica a la
  # señal de lluvia/crecida: el modulador no habilita valores nuevos.
  respeta_techo_de_la_senal: true
```

**Estos números no están calibrados y no deben presentarse como si lo
estuvieran.** Son una forma razonable —monótona, centrada en 1,0 en la mediana,
acotada arriba y abajo— para que exista algo que medir. La regla de la casa es
que se declaran sin calibrar y se calibran contra el histórico; para eso está
guardada la serie completa sin purga. El backtest natural es: sobre eventos de
corte por anegamiento ya registrados, ¿el percentil del API de los días previos
era sistemáticamente alto? Hasta que ese número exista, el techo de 1,30 es una
elección conservadora, no un resultado.

### Reglas de uso que no son negociables

1. **`humedad_clase` es corroboración, no la variable principal.** Está en el
   ~28 % de la red. Si se usa, es para *reforzar* un modulador que ya salió del
   percentil del API, nunca como entrada única — o el 72 % de la red quedaría
   sin modulador y las dos mitades del país no serían comparables.
2. **`agua_clase = 'nubes'` es ausencia de información, no ausencia de agua**, y
   en un temporal es justamente cuando más nublado está. **No** tratarlo como
   «no hay inundación».
3. **`agua_clase = 'agua_permanente'` es un río o una laguna que está siempre.**
   No es novedad y no debe aportar nada.
4. **`cn_dinamico` no alcanza para sostener una regla**: 48 % de cobertura. Se
   guarda por completitud.
5. **Chequear `dias_atraso`** (lo expone la vista). Si la CONAE deja de publicar,
   la fila anterior sigue estando y el motor no debe tratarla como fresca.

### Por dónde entra

```sql
SELECT tramo_id, api_percentil, humedad_clase, agua_clase, dias_atraso
  FROM condicion_antecedente_por_tramo
 WHERE dias_atraso <= 3;
```

La vista ya resuelve tramo → celda por `tramo_celda_clima`, igual que
`probabilidad._leer_clima_por_tramo`. No hay que construir ningún vecino más
cercano nuevo.

---

## Comandos

No se agregó subcomando a `cli.py` a propósito (lo está tocando otro agente, y
un diagnóstico de una sola fuente no se gana un lugar en la CLI general):

```bash
cd ingest
uv run cli.py run --source conae [--dry-run]

# Qué publica hoy cada geoservicio y a qué día corresponde cada capa
uv run python -m sources.conae capas

# Todos los valores, crudos y decodificados, en un punto
uv run python -m sources.conae punto -32.95 -60.65

# Distribución de lo cargado (la prueba de que la variable discrimina)
uv run python -m sources.conae distribucion

# Reescribir la tabla desde un crudo (cli.py reprocess NO lo hace, ver arriba)
uv run python -m sources.conae reprocesar <raw_document_id>
```

---

## Licencia y condiciones de uso

**No hay un solo régimen: hay tres, y conviene no mezclarlos.**

- **Agua en superficie (`…_FLD`)** — el manual declara explícitamente
  **CC BY 4.0**. Es una redistribución del *Joint ABI/VIIRS Flood Product* de la
  NOAA (SSEC/CIMSS, Univ. de Wisconsin) recortado a la Argentina.
- **Productos SAOCOM (`DSS_MSM`, `DSS_MSMKR`, `DSS_PSM`, `DSS_PSMKR`)** — acceso
  libre y gratuito, pero **no** son datos abiertos en sentido de licencia libre.
  Rigen los *Términos y Condiciones de acceso al catálogo* de la CONAE, que:
  (a) exigen la leyenda literal **«Producto SAOCOM® - ©CONAE - año de
  adquisición. Todos los derechos reservados»** en toda publicación o uso
  derivado; (b) piden «especial atención a las restricciones respecto de la
  utilización de los productos, su disponibilidad hacia terceros, **o el uso
  comercial**»; (c) permiten a la CONAE restringir o cancelar el acceso en
  cualquier momento, sin derecho a reclamo.
- **API diario, percentiles del API y número de curva** — los tres documentos
  técnicos **no contienen sección de licencia, política de datos ni atribución**.
  No se encontró declaración publicada.

**Lo que esto implica para nosotros, dicho ahora y no después.** El observatorio
es **interno**, así que hoy no hay problema. Pero es la misma trampa que ya está
anotada en `clima/FUENTE.md` para Open-Meteo: **el día que el observatorio se
ofrezca como producto, la restricción de uso comercial de los productos SAOCOM
hay que resolverla *antes* de vender, no después.** La rama que no tiene ese
problema —API, percentiles, número de curva— es justamente la que sostiene el
modulador; la de SAOCOM es sólo corroboración. Si hubiera que apagar SAOCOM por
licencia, **el modulador sigue funcionando**, y eso no es casualidad: es
consecuencia de haber puesto el API como variable principal.

Si algún día esto se muestra en la web, la atribución de SAOCOM **no es
decorativa**: es la condición de acceso.

---

## Qué quedó frágil

0. **`GetFeatureInfo` omite en silencio las capas que no cubren el punto.**
   No devuelve un hueco ni un aviso: devuelve una lista más corta. La primera
   carga apareaba por posición y dejó 493 de 500 celdas con `api_mm` en NULL
   sin que nada fallara. Se aparea por nombre de propiedad y está testeado,
   pero es el tipo de contrato implícito que puede cambiar con una versión de
   GeoServer. Si la CONAE actualiza el servidor, **lo primero a re-verificar es
   esto**, con `python -m sources.conae punto -51.62 -69.22` (un punto sin CN:
   tiene que dar «3 features para 4 capas» y el API presente).
1. **Todo cuelga de `GetFeatureInfo`, que es un método pensado para el clic de
   un usuario en un mapa, no para ingesta.** Es la única vía que hay, pero es la
   más frágil: si la CONAE le pone rate limit o lo restringe, la fuente se cae
   entera y no hay plan B (WCS está deshabilitado). Si eso pasa, el pedido
   correcto al organismo es **que habiliten WCS**, no buscarle la vuelta al WMS.
2. **La humedad de suelo cubre ~28 % de la red y encima es salida de modelo, no
   medición directa.** Si alguien la toma como «la» variable de suelo saturado
   —que es lo que sugiere el nombre— va a construir una regla sobre menos de un
   tercio del país.
3. **El sesgo de nubes del producto de agua en superficie está sin cuantificar.**
   Sé que existe y que es peor justo durante los temporales; no medí cuánto. En
   el punto de Rosario, un día sin lluvia, ya devolvió `nubes`.
4. **El modulador está sin calibrar** y así está declarado. Los cuatro puntos de
   control son una forma, no un resultado.
5. **El percentil del API se apoya en 20 valores por semana-del-año**, ajustados
   a una Gamma. El propio documento de la CONAE reconoce que 20 no alcanzan para
   una muestra estadísticamente robusta. Es la mejor normalización disponible,
   pero no es una climatología profunda.
6. **`agua_pct` es una columna que casi nunca se llena.** Es correcta y está
   testeada, pero en la carga real no hubo casi fracción de agua sobre la red:
   sirve para el día que haya, no para hoy.
