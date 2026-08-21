# Fuente `ina` — Alerta hidrológico del INA (a5)

**Nivel de río observado en Argentina, con el UMBRAL OFICIAL al lado.**
`https://alerta.ina.gob.ar/a5` — sin credencial, sin registro, sin cuota
declarada.

```bash
uv run cli.py ina catalogo [--radio-km 15] [--dry-run]      # barrido único
uv run cli.py run --source ina [--dry-run]                  # en vivo, cada 180 min
uv run cli.py ina cargar --desde 1996-01-01 --hasta 2026-08-09 [--nativa] [--dry-run]
```

## Por qué esta fuente y no una más de nivel de río

`reglas_probabilidad.yaml` declara en voz alta la carencia que esto tapa: la
señal de crecida hoy es **relativa** (la serie de una estación de ANA subiendo
contra sí misma) porque *"la API no publica umbral de inundación ni período de
retorno, y un umbral absoluto sería un número inventado"*. Y es cierto: el cero
de cada regla limnimétrica es local y arbitrario, así que "700 cm" no significa
nada por sí solo.

El INA es **el único lugar de Argentina que publica, junto al dato, el umbral
contra el cual medirlo**: `nivel_alerta`, `nivel_evacuacion`,
`nivel_aguas_bajas`, el `cero_ign` (cota IGN del cero de la regla, lo único que
hace comparables dos estaciones) y, en 21 de las 92 elegidas, los percentiles de
referencia de la serie histórica. La señal pasa de "subió" a **"está 40 cm por
encima del nivel de alerta oficial de Paraná"**.

Y como el umbral es estable, la serie histórica contesta una pregunta que el
observatorio hoy no puede contestar de ninguna forma: **¿cada cuánto el río
supera, en este punto, el nivel de alerta oficial?** Eso es una *tasa base* de
inundación por punto de la red.

## Contrato de la API (verificado el 2026-08-16)

| | |
|---|---|
| Base | `https://alerta.ina.gob.ar/a5` |
| Autenticación | **ninguna** para observado |
| Catálogo | `GET /obs/puntual/series` → `{rows, total, is_last_page}` |
| Metadata de una serie | `GET /obs/puntual/series/{id}` |
| Serie de una estación | `GET /obs/puntual/series/{id}/observaciones?timestart=&timeend=` |
| **Varias series de una** | `GET /obs/puntual/observaciones?series_id=A&series_id=B&…` |
| Formato | JSON por defecto, `format=csv` (mismo contenido, ~4x más liviano) |
| Zona horaria | ISO 8601 con offset explícito (`…Z`). No hay que adivinarla. |
| Unidades | **metros** para altura (`unidades.abrev = "m"`). Se guardan en cm. |
| Tope de filas | ninguno hasta 1.000.000 (probado: 127.579 filas / 16,8 MB en una respuesta) |
| Documentación | **no hay**: `/a5/doc` y `/a5/obs/puntual/redes` dan 404 |

### Seis cosas del catálogo que no son obvias (y una que estaba mal)

1. **`nivel_alerta` cuelga de la ESTACIÓN, no de la serie.** Contar *series* con
   umbral (1.319 sobre el catálogo entero, 174 filtrando por altura
   instantánea) sobreestima el universo por un factor de casi 14: son
   **96 estaciones**. Una estación publica muchas series de la misma variable
   —altura instantánea, media diaria, media mensual, máxima, mínima, caudal— y
   además, en 47 casos, **más de una serie de altura instantánea** (distinto
   `procedimiento` o `fuente`, alguna sin un solo dato). Se elige una y se fija
   en `estaciones_hidro.serie_id`: alternar partiría la serie temporal bajo el
   mismo `codigo_estacion`.

2. **La paginación por `offset` no es estable.** No hay `ORDER BY`
   determinista, así que dos páginas consecutivas repiten filas y se saltean
   otras. Medido: 3 páginas de 4.000 devolvieron 10.699 filas —el total
   declarado, así que la cuenta "cierra"— pero sólo **8.423 ids distintos**;
   2.276 duplicados y otros tantos que nunca aparecieron. No se puede arreglar
   desde el cliente: lo que se puede es deduplicar por id y **no creerle a la
   cuenta de filas**. Por eso el barrido filtra por `var_id=2` (altura
   hidrométrica), que baja el catálogo a 1.131 series y entra en **una sola
   página**, sin paginar.

3. **`limit` tiene un techo abrupto.** `limit=4000` responde bien;
   `limit=12000` devuelve **HTTP 500**. El barrido usa 2.000.

4. **`total` viene como `int` sin filtro y como `string` con `var_id`.** Sale de
   un `count(*)` bigint que sólo una de las dos ramas del servidor castea.

5. **Los filtros del catálogo son casi todos decorativos.** `var_id` y
   `estacion_id` funcionan; `bbox`, `rio` y `has_obs` se ignoran en silencio
   (devuelven el total completo). Validar lo que llega, no confiar en el filtro.

6. **`"public": false` no significa nada.** La red *RHN - SAT* lo declara en su
   metadato y sus 14 series se leen igual sin token. Es una inconsistencia del
   servidor, no un permiso: **no depender de ese campo** (confirmado; estaba en
   el diagnóstico original y se sostiene).

**Lo que estaba mal en el diagnóstico previo:** "1.319 series con `nivel_alerta`
oficial" leído como 1.319 puntos de medición. Son 1.319 *filas del catálogo*
sobre **96 estaciones**, y el catálogo además repite filas al paginar. El número
útil es 96, y después del filtro por red vial, **92**.

**Lo que no estaba y cambia el diseño:** el endpoint
`/obs/puntual/observaciones` acepta `series_id` repetido y devuelve **las 92
series en una sola respuesta** (1.020 observaciones, 136 kB, URL de 1,2 kB). La
fuente en vivo hace **un GET por corrida**, no 92.

**Lo que sigue cerrado:** los modelos calibrados (`/a5/sim/calibrados/{id}/corridas`
devuelve `[]` sin token) y el visor `a6`. Tenemos **observado + umbral**, no
pronosticado. La mitad pronosticada del problema de crecida la sigue cubriendo
`sources/inundacion` (GloFAS), que da caudal pronosticado sin umbral.

### Y una de las observaciones: hay valores centinela sin marcar

La serie **70** (*La Cruz*, río Uruguay) trae el **2017-12-17** un valor de
**1.000.000.000.000 m**. El siguiente máximo de esa misma serie es 13,62 m. No
viene marcado de ninguna forma —es un `valor` más del CSV, con su `timestart`
normal— y el catálogo lo cuenta como una observación válida. En la carga de las
92 estaciones aparecieron **9 valores así**, todos entre el 2017-11-26 y el
2017-12-24 y todos de 10¹¹ o 10¹² m: parece un incidente de carga del propio INA
en esas semanas, no ruido del sensor.

Sin filtro rompe el `INSERT` (`nivel_cm` es `numeric(10,2)` y desborda a partir
de 10⁸) y, si la columna fuera más ancha, entraría como el máximo histórico de
la estación y contaminaría el pico diario, el percentil y la tasa base. Se filtra
con una **banda de plausibilidad de −50 m a +150 m** sobre el cero de la regla:
el umbral de alerta más alto de las 92 estaciones es 35,5 m y el mínimo
observado −0,74 m, así que la banda deja un factor 4 de aire sobre lo que la
propia fuente declara posible y no puede recortar un dato real. Los descartes se
loguean como `WARNING`.

### El INTA viene gratis, pero no por esta variable

El catálogo agrega redes que no son hidrológicas (INTA con precipitación,
viento, temperatura y humedad horarias, ACUMAR, Salto Grande, provinciales).
Ninguna estación del INTA tiene `nivel_alerta` —no lo tendría sentido: no mide
un río— así que **no entra por el filtro de esta fuente**. Está a un `var_id`
distinto de distancia y sería una fuente de clima, no de crecida; la decisión de
si conviene sumarla al lado de `sources/clima` y `sources/tiepre` es aparte y no
se toma acá.

## Los dos filtros que dejan 92 de 10.699

| Paso | Quedan |
|---|---|
| Catálogo entero | 10.699 filas / 8.423 series distintas |
| Sólo altura hidrométrica instantánea (`var_id=2`) | 1.131 series |
| Una serie por estación, con **nivel de alerta oficial** y coordenadas | **96 estaciones** |
| A menos de **15 km** de un tramo de `red_vial` | **92 estaciones** |

### Por qué 15 km

Es la **misma tolerancia con la que el observatorio ya decide que dos reportes
hablan del mismo hecho** (`core/dedup.py`, solape de km ±15). Otro número
significaría que la estación "cubre" un tramo que el dedup considera otro lugar.
Además es mayor que el largo de un tramo de `red_vial` (10 km), así que una
estación nunca cae entre dos tramos sin tocar ninguno.

Medido, el corte descarta exactamente cuatro estaciones y son las cuatro
correctas: **Guazucito** (39,9 km), **Martín García** (38,5 km), **Chaná Miní**
(23,2 km) y **Canal Nuevo** (19,7 km) — escalas de delta e islas del Paraná,
donde no hay ruta que se pueda cortar. Bajar el radio a 5 km tiraría 19
estaciones más, entre ellas Bouvier (Paraguay, 12,8 km) y Campichuelo (Uruguay,
12,7 km), que sí miran cuencas que cortan la RN11 y la RN14.

### Qué queda cubierto

92 estaciones, **761 tramos** de `red_vial` (7.610 km de red) y **155 rutas**
distintas, de las cuales **25 son nacionales**. Las más cubiertas: RN12 (61
tramos), RN11 (35), RN14 (32), RN9 (25).

Por red: 70 escalas de Prefectura Nacional, 14 de RHN-SAT, 8 de la Red
Hidrológica Nacional (SSRH). Por provincia: Entre Ríos 22, Corrientes 18,
Buenos Aires 15, Santa Fe 13, Misiones 10, Formosa 4, Chaco 1, Chubut 1, y 8
que el INA no informa.

## `estaciones_hidro` deja de ser un YAML

Migración **047**. Hasta hoy era `ingest/config/estaciones_hidro.yaml`, ocho
filas escritas a mano para la fuente `ana`. Ocho filas se escriben a mano;
noventa y dos que salen de un catálogo remoto y traen umbral, provincia, red,
rango de la serie y distancia a la ruta más cercana, no.

**El YAML no se borra.** Queda como semilla y como override: es donde viven los
campos que ningún catálogo publica (`propagacion_dias_min/max`,
`rutas_afectadas`, las notas de por qué una estación está apagada) y es lo que
se edita a mano. `cli.py ina catalogo` sincroniza las dos mitades — ANA desde el
YAML, INA desde la API — y el upsert **no pisa `activa` ni `notas`**: un barrido
del catálogo no puede reactivar sola una estación que alguien apagó.

`niveles_rio` **no cambia de forma**: las filas argentinas entran por las mismas
columnas con `pais = 'AR'` y `codigo_estacion = 'ina:<id>'` (prefijado porque la
tabla es de todos los operadores y hoy no chocarían, pero depender de eso es una
bomba de tiempo).

## La marca anti-fuga

Mismo problema que resolvió la migración 045 con el reanálisis, con **una
diferencia que hay que decir en voz alta porque el reflejo intuitivo es el
equivocado**: acá el valor de 1996 *sí* era sabible en 1996. La fuga es otra:

1. **No es *este* valor.** Los `timeupdate` de la API lo muestran: la serie de
   San Fernando de 2015 viene con `timeupdate = 2022-11-14`. Lo que bajamos hoy
   es la serie **validada y corregida a posteriori** (outliers sacados, huecos
   rellenados), no lo que estaba en el cable ese día.
2. **El umbral es de hoy.** `nivel_alerta` es el vigente en 2026 y el INA lo
   revisa. Comparar una lectura de 1996 contra el umbral de 2026 es un juicio
   retrospectivo: válido para una **tasa base**, inválido para medir
   anticipación.
3. **El observatorio no tenía la fila.** Un backtest de anticipación mide la
   capacidad del sistema, y el sistema no tenía esta serie hasta hoy.

Se resuelve estructuralmente, con dos mecanismos que se refuerzan:

- **`carga`** (`'vivo'` \| `'historico'`) y **`es_historico`**, columna
  **GENERADA** — el código no la escribe, así que no puede desincronizarla.
  Filtro explícito: `WHERE NOT es_historico`.
- **`emitido_en`** = "desde cuándo este número estuvo disponible **para
  nosotros**". En vivo es la hora de la corrida; en la carga histórica es la
  hora de la carga. Es más fuerte que la columna, porque la protección cae sola
  de una semántica que todo backtest honesto ya usa (`emitido_en <= momento de
  la decisión`) y no depende de que alguien se acuerde de `es_historico`.
- Un **`CHECK`** (`niveles_rio_historico_sin_fuga`) impide aflojar la
  convención: una fila histórica no puede declarar que estuvo disponible dentro
  de los **7 días** de haber sido medida. Eso obliga a que la carga histórica
  termine 7 días antes de hoy, que además es lo correcto — esa última semana la
  trae la fuente en vivo, con su `emitido_en` de verdad.
- El upsert histórico lleva `WHERE niveles_rio.es_historico` en el `DO UPDATE`:
  un backfill **nunca** pisa una fila que llegó en vivo.

## El pico diario: la decisión que acota el disco

La carga histórica guarda por defecto **una observación por estación y por día**
(hora local ART): la de **mayor nivel** de ese día.

- **No es un promedio ni un resumen inventado.** Cada fila guardada es una
  lectura real con su instante real; la serie guardada es una *subsecuencia* de
  la original.
- **Para la pregunta que motiva la carga es exacto.** Un día cruzó el umbral si
  y sólo si su máximo lo cruzó: ninguna excedencia se pierde.
- **Lo que se pierde** es la forma intradiaria de la onda (cuántas horas estuvo
  arriba, con qué pendiente subió). Para eso está la serie en vivo, que se
  guarda a resolución nativa de acá en adelante, y `--nativa` para rescatar una
  estación puntual.
- **Cuesta menos de la mitad del disco**: 741.724 filas en vez de 1.619.148
  sobre la ventana cargada, 2,2 veces menos.

### Volumen (medido, no estimado)

`presupuestar()` corre **antes** de bajar nada y el CLI lo imprime siempre.
Medido sobre lo ya cargado, `niveles_rio` pesa **276 bytes por fila** con sus
cinco índices; el presupuesto usa 340 a propósito, porque tiene que ser cota
superior.

Lo cargado: **1996-01-01 → 2026-08-09**, 92 estaciones, pico diario.

| | |
|---|---|
| Observaciones nativas leídas | 1.677.783 |
| Filas escritas | **711.583** (91 estaciones; una no tiene serie en la ventana) |
| `pg_total_relation_size('niveles_rio')` | **189 MB** / 714.950 filas |
| Crecimiento de la base | 256 MB → **445 MB** |
| Presupuestado de antemano | 741.724 filas (error del 4 %) |

Alternativas descartadas, con su costo estimado:

| Alcance | Filas nativas | Filas (pico diario) | Disco |
|---|---|---|---|
| 92 estaciones, rango completo (1884→) | 2.745.889 | 1.845.054 | ~630 MB |
| 92 estaciones, **1996→2026** (lo cargado) | 1.619.148 | 741.724 | **~250 MB** |
| 92 estaciones, 2006→2026 | 1.427.701 | 566.413 | ~190 MB |

30 años es el período climatológico estándar de la OMM y es la ventana donde
casi todas las 92 estaciones tienen serie. El rango completo llega a 1884
(Rosario, río Paraná) pero cuesta 2,5 veces más para agregar décadas con una
lectura cada tantos días y con una red de medición que no es la de hoy.

El cuello de botella es el **disco**, no la API: no declara cuota y respondió
495 pedidos seguidos sin degradarse.

## El umbral también puede estar mal, y hay una forma de verlo

Es el único error de esta fuente que **no se ve mirando el dato**: la serie está
bien, el umbral está bien, y compararlos da basura.

Caso real: **Federación** (código 76, río Uruguay, 1,27 km de la RPA04) declara
`nivel_alerta = 3,90 m` y `nivel_evacuacion = 4,20 m`, pero la mediana de su
serie 2006-2026 es **34,20 m**. La estación quedó dentro del embalse de Salto
Grande y el umbral que el catálogo publica es el del río anterior a la represa.
Resultado: **94,8 % de los días "en alerta"**, que como tasa base es veneno.

No se puede corregir —el INA no publica la fecha de vigencia del umbral ni el
valor anterior— pero sí se puede **detectar**, y de una forma que sirve para
cualquier estación futura: *si la mediana histórica de la serie ya está por
encima del umbral, el umbral no es un umbral*. `cli.py ina catalogo` corre esa
comprobación después de cada barrido y lo imprime como bloque
`UMBRAL SOSPECHOSO`. Hoy dispara en **1 de las 91** estaciones con historia.

Quien cablee `aporte_rio` tiene que excluir a las que aparecen ahí, o su prior
por punto va a decir que el río Uruguay está desbordado nueve de cada diez días.

## Límites

- **No hay pronóstico.** Los 242 modelos calibrados del INA requieren token. Lo
  que hay es observado + umbral.
- **El umbral no tiene fecha de vigencia.** El catálogo publica el
  `nivel_alerta` actual y no dice desde cuándo rige ni cuál era antes. La tasa
  base se calcula contra el umbral de hoy; si el INA lo revisa, la tasa cambia
  retroactivamente y no hay forma de detectarlo salvo guardando el catálogo
  entre barridos (`estaciones_hidro.actualizado_en` deja la marca, no el
  historial).
- **13 de las 92 estaciones no publicaron nada en la ventana de 3 días** de la
  primera corrida en vivo. No es un error: son escalas de lectura manual con
  cadencia irregular. `nota()` de la corrida lo cuenta.
- **La provincia del catálogo no es confiable, y no hay con qué corregirla.**
  8 de las 92 no la informan, y de las que sí, la estación 174 (*San Justo -
  Ruta Provincial nº 2*, río Salado santafesino, −30,744 / −60,624) figura en
  **Chubut**. La geometría está bien —el tramo de `red_vial` más cercano es la
  RP2 de Santa Fe— pero **`red_vial.provincia` es NULL en 78 de los 92 tramos
  apuntados** (sólo los orígenes `rutas_ra:*` la traen), así que no sirve de
  respaldo. Se guarda lo que dice la fuente y se usa como indicativo; para un
  desglose provincial confiable haría falta una capa de límites provinciales,
  que el proyecto no tiene.
- **Cobertura geográfica sesgada al litoral.** Paraná, Uruguay, Paraguay y sus
  afluentes; una sola estación en Chubut y ninguna en Cuyo ni en el NOA. Es la
  red que existe, no un recorte nuestro.
- **`percentiles_ref` sólo en 21 de 92.** Es la alternativa cuando no hay
  umbral, pero acá todas tienen umbral, así que es información redundante y
  bienvenida, no un sustituto.

---

# La capa WFS: 360 estaciones en un GET, y por qué **no** reemplaza a `a5`

```bash
cd ingest
uv run python -m sources.ina.wfs sincronizar [--dry-run] [--sin-series] [--sin-tramos]
uv run cli.py run --source ina_wfs [--dry-run]      # en vivo, cada 180 min
```

```
GET https://alerta.ina.gob.ar/geoserver/public2/ows
    ?service=WFS&version=2.0.0&request=GetFeature
    &typeNames=public2:ultimas_alturas_con_timeseries
    &outputFormat=application/json
→ HTTP 200, totalFeatures = 360, SIN TOKEN, 1,5 MB
```

## Lo primero es lo que NO aporta

El reflejo al ver "360 contra 92" es que la capa nueva es cuatro veces mejor.
Medido, en la dimensión que hace valiosa a esta fuente —el **umbral oficial**,
que ninguna otra fuente del país publica— **es al revés: la capa es un
subconjunto de la API `a5`**.

| | `a5` | WFS |
|---|---|---|
| Estaciones | 10.699 series / 8.423 distintas | **360** |
| Con nivel de alerta | **96** | 89 |
| Con nivel de evacuación | 88 | 81 |
| Llamadas | 1 catálogo + 92 detalle | **1** |
| Serie histórica | 30 años, `--nativa` disponible | **7 días** |

El cruce se hace por `unid` de la capa contra `estaciones_hidro.codigo`
(verificado: `unid` es el id de ESTACIÓN de `a5`, y `series_id` el id de SERIE;
la serie 6706 del WFS reporta `unid = 2203` y `a5/obs/puntual/series/6706`
devuelve `estacion.id = 2203`). Resultado:

* **85** de las 89 con umbral **ya las teníamos**, y el umbral coincide **al
  centavo en las 85** (0 discrepancias);
* las **4** que agrega son *exactamente* las cuatro que el filtro de 15 km
  descartó a propósito por estar en delta e islas: Canal Nuevo, Martín García,
  Guazucito y Chaná Miní. Entran al catálogo pero **apagadas** (`activa = false`),
  igual que antes;
* y la capa **pierde 7** de las nuestras: Rosario del Tala, Bouvier, Federación,
  Puerto Maní, Paraná-Goya, Paraguay-Pto. Pilcomayo y Paraná-Túnel.

**Ganancia neta de estaciones con umbral oficial cerca de una ruta: cero.**
Por eso `sincronizar` de la capa **une** y no reemplaza, y por eso el upsert
está escrito para que **a5 gane siempre** (ver abajo).

## Lo que sí aporta, que es otra cosa

| | |
|---|---|
| Estaciones nuevas | **275** (360 − 85 compartidas) |
| Tramos de `red_vial` a ≤15 km de una estación | **777 → 3.065** (x3,9) |
| Lecturas por respuesta (con serie) | 33.100, últimos 7 días |
| Campos que `a5` no da | `tendencia`, `estado`, `condicion`, `percentil`, `valor_precedente` |
| Geometría de curso de agua | 17 tramos de río (`tramos_rio`) |

Por red de origen (`tabla_origen`), sobre las 367 estaciones del INA que quedan:

| red | total | nuevas | con alerta |
|---|---|---|---|
| `sat2` (Sistema de Alerta Temprana, telemétrica) | 254 | 243 | 11 |
| `alturas_prefe` (escalas de Prefectura Naval) | 77 | 10 | 71 |
| `ina_delta` | 9 | 9 | 0 |
| `alturas_bdhi` | 7 | 0 | 7 |
| sólo `a5` (las 7 que el WFS no publica) | 7 | 0 | 7 |
| `estaciones_shn` | 5 | 5 | 0 |
| `alturas_varios` | 4 | 4 | 0 |
| `estaciones_pvnymm` | 3 | 3 | 0 |
| `quilmes` | 1 | 1 | 0 |
| **total** | **367** | **275** | **96** |

**La red de Prefectura no era una red que no teníamos.** El diagnóstico de
partida decía que las 77 escalas de `alturas_prefe` eran "una red hidrológica
entera" que faltaba. Ya teníamos **67 de las 77** desde el barrido de `a5`
(figuran como `red = escalas Prefectura Nacional`). Las nuevas son **10**, y
sólo **4** traen umbral.

Lo que de verdad es masivo y nuevo es **`sat2`: 243 estaciones telemétricas sin
umbral**. Son señal RELATIVA, del mismo tipo que `ana` (Brasil): dicen que el
río subió, no que pasó un umbral. Pero triplican la cobertura vial, que es la
métrica que estaba realmente floja.

## Dos payloads para la misma capa

`GeoServer` acepta `propertyName`, y eso cambia el costo por un factor de 8:

| modo | tamaño | filas | quién lo usa |
|---|---|---|---|
| completo (con `timeseries`) | 1,5 MB | 33.100 | `sincronizar` (backfill de 7 días) |
| liviano (sin `timeseries`) | **189 kB** | 360 | la fuente en vivo, cada 180 min |

A 8 corridas por día, el modo completo serían más de 4 GB de crudo al año para
reescribir siete veces la misma semana. `propertyName=the_geom` da **HTTP 400**:
la columna de geometría de esta vista se llama `geom`, y el texto del error
lista los nombres válidos, que es la única documentación que hay del esquema.

## Tres trampas de la capa

1. **`0` no es un umbral, es un `NULL`.** `nivel_de_alerta`,
   `nivel_de_evacuacion` y `nivel_de_aguas_bajas` vienen en 0 cuando la estación
   no los tiene. Tomarlo literal pone toda la red en "evacuación"
   (`registro >= 0` siempre) y además rompe el CHECK
   `estaciones_hidro_niveles_ordenados` (evacuación 0 por debajo de alerta 4,70).
2. **`timeseries` es un *string* con un JSON adentro**, y los valores dentro del
   JSON también son strings: `[["2026-08-10T15:28:00.000Z","3.61"], …]`.
3. **En `tramos_condicion_params` la geometría de la feature es el PUNTO de la
   estación.** La traza del tramo está en la propiedad `geom_tramo`. Es fácil
   cargar 25 puntos creyendo que son 25 líneas.

Y una cuarta que ya estaba prevista: **la banda de plausibilidad sigue haciendo
falta**. `Dique Sotomayor - Embalse` publica 451,03 m, que no es un centinela
sino una **cota IGN absoluta** puesta en el campo de una altura de regla. Entra
perfecto en `numeric(10,2)`: lo único que la para es la banda de −50 a +150 m.
Son 42 lecturas descartadas de 33.100, todas de esa estación.

## `estado` y `tendencia` son dos ejes, y no se mezclan

La capa informa las dos cosas por separado y el proyecto las guarda por
separado (`estaciones_hidro.estado_fuente` y `.tendencia_fuente`):

* **`tendencia`** (`baja` | `crece` | `permanece`) es la **derivada**: qué está
  haciendo el río. Hoy: 185 bajando, 94 estables, 81 creciendo.
* **`estado`** (`normal` | `alerta` | `evacuacion`) es la posición frente al
  **umbral**. Hoy: 86 normales, 3 en alerta, 271 sin umbral (que **no** es lo
  mismo que "normal").

Un río puede estar en evacuación y bajando, o normal y creciendo rápido.
Combinarlos en un campo pierde información que la fuente sí dio.

### La cascada de umbral (`sources/ina/umbral.py` + `estado_por_umbral()` en SQL)

```python
if registro >= evacuacion:   EVACUACION
elif registro >= alerta:     ALERTA
else:                        NORMAL
```

Los `>=` son inclusivos en las dos ramas: un registro **exactamente igual** al
nivel de evacuación es EVACUACION, no ALERTA. Un umbral es una cota que se
alcanza.

Dos errores que el módulo existe para no volver a cometer:

* **la desigualdad invertida** (`registro <= alerta`), que es el error más caro
  posible porque no rompe nada: no tira excepción, no deja columnas vacías, no
  aparece en ningún log; devuelve números plausibles y al revés;
* **`registro >= alerta AND registro <> evacuacion`**, que aparece en
  documentación de visores. Esa cláusula final sólo sirve como exclusión mutua
  entre clases de símbolo de un mapa. Hidrológicamente implica que un río
  exactamente en cota de evacuación no está en alerta. **No se copia**: la
  exclusión sale sola del `elif`.

Hay dos copias de la regla —Python y SQL— porque las dos mitades del proyecto la
necesitan, y un test las compara sobre los mismos casos, bordes incluidos.

**El `estado` de la fuente no se recalcula, se guarda al lado.** Verificado sobre
las 89 con umbral: el `estado` del INA coincide con esta cascada en **las 89**.
Precisamente por eso se calcula aparte: la única forma de enterarse el día que
dejen de coincidir es no copiar el campo.

## Duplicadas: unir dos catálogos del mismo organismo tiene un precio

`a5` publica la **misma escala física bajo dos ids de estación distintos**. Y no
llegó con el WFS: **2356 (`Río Paraná Túnel`) y 5901 (`Paraná - Túnel
subfluvial`) ya estaban las dos entre nuestras 92**, a 31 m y con el mismo nivel
de alerta (470 cm). El catálogo viejo ya venía con duplicados y nadie los había
mirado.

No se borra ninguna: se elige una **canónica** y la otra queda con
`duplicada_de`. Toda consulta del motor lleva **`duplicada_de IS NULL`**.

**La proximidad sola no alcanza, y es el error que hubo que corregir.** La
primera versión marcaba por distancia (500 m) y fusionó 17 pares, varios mal:

* **Salto Grande Arriba** (alerta 35,50 m) y **Salto Grande Abajo** (17,30 m):
  el catálogo les da las **mismas coordenadas** y son los dos lados de la
  represa;
* Dique Belén y Dique Sotomayor, cada uno con "Embalse" y "Aguas abajo";
* Cruz Bajada: embalse, azud aguas abajo y canal, tres escalas en 120 m.

Fusionarlas **apaga un limnímetro real y nadie se entera**. La regla final pide
distancia **y** una razón positiva para creer que son la misma: que los umbrales
no se contradigan (con tolerancia de 10 cm o 2 %, porque Itatí figura con 680 y
684 cm y eso es redondeo) **y** que el umbral coincida o que un nombre contenga
al otro. Quedan **8**:

```
1700 Boca Gualeguaychú CARU     -> 84    (0,0 m)
2131 Paraná - Itatí             -> 17    (56,6 m)
2203 Gualeguay - Rosario del Tala -> 2   (18,0 m)
2356 Río Paraná Túnel           -> 5901  (30,8 m)
5907 Paraná Las Palmas - Zárate -> 40    (395,4 m)
6354 Paraná - La Paz            -> 26    (194,3 m)
6458 Paraná - Puerto Libertad   -> 10    (58,0 m)
6569 Paraná - Goya              -> 2132  (0,0 m)
```

El sesgo es deliberado y va hacia **no fusionar**: dejar dos filas de la misma
escala hace que el motor cuente dos veces una evidencia; fusionar dos escalas
distintas apaga un sensor. El segundo error es peor.

## El detector de umbral sospechoso, sobre toda la red

El de `catalogo.py` sólo mira filas `es_historico`, porque nació con la carga de
30 años. `wfs.umbrales_sospechosos()` aplica el mismo criterio —*si la mediana
de la serie ya está por encima del umbral, el umbral no es un umbral*— sobre
**todas** las filas de `niveles_rio`, con un piso de 20 muestras.

Aplicado a las 96 estaciones con umbral (91 tienen ≥20 muestras): **dispara en
1**, la misma de siempre:

```
  cod nombre        alerta   mediana  muestras  % del tiempo en alerta
   76 Federación    390 cm   3.420 cm    7.236                   94,8
```

El piso de muestras no es decorativo. Sin él aparecería **RP38**, que tiene
7 lecturas y las 7 por encima de su umbral de 350 cm — porque **está pasando una
crecida real ahora mismo**. Con 7 días de muestra "la mediana supera el umbral"
significa "hay una crecida"; con 20 años significa "el umbral está mal".

## `tramos_rio`: la primera geometría de curso de agua del proyecto

`public2:tramos_condicion_params` → 25 filas sobre **17 tramos distintos** (cada
tramo aparece una vez por variable: altura y, en 7 casos, caudal), **5.188 km**
de traza sobre Paraná, Uruguay, Paraguay e Iguazú.

Se cargó porque hasta hoy había puntos de medición y 20.345 tramos de
`red_vial`, y ninguna forma de preguntar *por dónde cruza esta ruta este río*.
Un punto a 3 km de una ruta no dice si la ruta cruza el río o corre paralela.

Medido contra `red_vial`: **3 tramos viales intersectan** una traza de río y
**55 están a menos de 1 km**. Es poco, y la razón está a la vista: 17 tramos
cubren la red navegable del litoral y nada más. **No es una capa hidrográfica
nacional.** Sirve como semilla del cruce ruta–río, no como su solución.

## Cómo se une con `a5`, y en qué dirección

El upsert de la capa entra con `COALESCE(estaciones_hidro.x, EXCLUDED.x)`:
**lo que `a5` ya escribió no se pisa**. La dirección importa por dos razones
que no dependen de la geometría: `a5` es el catálogo primario del organismo (el
WFS es una vista derivada), y trae el histórico de 30 años que el WFS no tiene.

Aclaración honesta, porque una versión anterior de este párrafo afirmaba otra
cosa: se dijo que el WFS "pisaba la geometría" de las 85 estaciones compartidas
y corría la cobertura vial de 777 a 793 tramos. **Es falso.** Medido después:
las coordenadas de los dos catálogos son idénticas en las 85 (diferencia máxima
0,0 m), así que ese efecto no pudo existir y el 793 nunca se midió. Se deja
constancia en vez de borrarlo, para que nadie vuelva a "verificar" un número
que no salió de ninguna consulta.

Lo único que el WFS pisa siempre es lo que es estado del momento y no dato de
catálogo: `tendencia_fuente`, `estado_fuente`, `valor_ultimo_cm`,
`medido_ultimo_en`, `tabla_origen`, y `dist_ruta_km`/`tramo_id`, que son
derivados de `red_vial` y se recalculan en cada barrido.

`activa` y `notas` no se pisan nunca. Una estación a más de 15 km de todo tramo
entra al catálogo pero apagada: unir no es lo mismo que activar.

## Límites de la capa, dichos en voz alta

* **Menos umbrales que `a5`** (89 contra 96) y **menos historia** (7 días contra
  30 años). En las dos cosas que definen el valor de esta fuente, la capa nueva
  es peor. Se usa por densidad y por costo, no por calidad.
* **271 de 360 estaciones no tienen umbral.** Su señal es relativa y hoy el
  motor no la usa (ver abajo).
* **`percentil` sólo en 24 de 360, y en apenas 2 de las 275 nuevas.** No es un
  sustituto del umbral para la red nueva.
* **`cero_ign` en 58 de 360.** Sin él dos estaciones no son comparables entre sí.
* **No hay pronóstico** tampoco por acá. Lo observado sigue siendo lo único.
* **Se descartó `public2:ultimas_alturas`** (526 features, 166 estaciones más,
  entre ellas 57 de AGP): no trae umbral, ni `rio`, ni `cero_ign`, ni serie. Es
  estrictamente menos que la capa que sí se carga. Queda anotada por si alguna
  vez interesa la cobertura pura.
* **`public2:estaciones_redes`** (1.950 estaciones de todas las redes, incluido
  INTA, pluviómetros y presas) es metadatos sin valores ni umbrales: no entra
  por esta fuente. Es el candidato natural si algún día se quiere el catálogo
  completo de estaciones del INA, hidrológicas o no.

## Qué falta para que el motor use el umbral

Fuera del alcance de esta fuente (`core/probabilidad.py` y
`config/reglas_probabilidad.yaml` no se tocaron). Queda escrito con precisión
para que otro lo aplique sin volver a investigar: ver la sección
**"Qué falta para `aporte_rio`"** al final del informe de esta entrega y la
consulta de referencia abajo.

```sql
-- Nivel actual de cada estación contra su umbral oficial, y el tramo al que
-- le habla. Es la consulta que le falta a `aporte_rio`.
SELECT e.codigo, e.nombre, e.rio, e.tramo_id, e.dist_ruta_km,
       n.nivel_cm, e.nivel_alerta_cm, e.nivel_evacuacion_cm,
       n.nivel_cm - e.nivel_alerta_cm AS sobre_alerta_cm,
       n.medido_en
FROM estaciones_hidro e
JOIN LATERAL (
    SELECT nivel_cm, medido_en
    FROM niveles_rio
    WHERE codigo_estacion = 'ina:' || e.codigo
      AND NOT es_historico          -- en vivo: nunca el histórico
    ORDER BY medido_en DESC
    LIMIT 1
) n ON true
WHERE e.operador = 'ina' AND e.activa AND e.nivel_alerta_cm IS NOT NULL;

-- Tasa base por estación: qué fracción de los días de la serie histórica
-- estuvo por encima del umbral oficial. ACÁ SÍ va `es_historico`.
SELECT e.codigo, e.nombre,
       count(*) AS dias,
       count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm) AS dias_alerta,
       round(100.0 * count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm)
             / count(*), 2) AS pct
FROM estaciones_hidro e
JOIN niveles_rio n ON n.codigo_estacion = 'ina:' || e.codigo AND n.es_historico
WHERE e.operador = 'ina' AND e.nivel_alerta_cm IS NOT NULL
GROUP BY e.codigo, e.nombre
ORDER BY pct DESC;
```

---

# El caudal observado: 21 estaciones, y por qué **no** enciende una señal

`public2:ultimos_caudales_con_timeseries`, misma casa y mismo `unid` que la capa
de alturas. Se baja en el mismo `descargar()` de `ina_wfs`, en un documento
crudo aparte.

## Son 21, no 360 (medido 2026-08-21)

El número importa porque es fácil arrastrar el 360 de la capa de alturas. Las 21
no son una muestra: son las que tienen curva de descarga publicada.

| `tabla` | estaciones | qué son |
|---|---|---|
| `alturas_prefe` | 15 | el eje Paraná / Paraguay / Uruguay de Prefectura, valor diario a las 00:00 ART |
| `sat2` | 5 | telemétricas horarias (Luján, Gualeguay, Corriente, Los Laureles, Túnel subfluvial) |
| `alturas_bdhi` | 1 | Recreo, RP 70 |

Escribe 795 filas por corrida (el último valor + los 7 días embebidos de cada
una), de las cuales 748 caen sobre filas que ya existían con `nivel_cm`.

## Qué aporta sobre la altura que ya leemos

La altura tiene un cero **local y arbitrario**: 700 cm en Corrientes y 700 cm en
Santa Fe no son la misma crecida, y el umbral que las separa es de esa estación
y de ninguna otra. El caudal es absoluto y aditivo — 17.420 m³/s es la misma
agua en cualquier lado —, así que se puede comparar entre estaciones y sumar
aportes de tributarios. Es como razona el INA.

## Es la MISMA estación, no una serie nueva

`unid` es la misma identidad que en alturas, así que el caudal entra en la misma
fila de `niveles_rio` cuando el instante coincide, y en una fila propia con
`nivel_cm` NULL cuando no. Por eso hay un `SQL_UPSERT_CAUDAL` propio en vez de
reusar `SQL_UPSERT_NIVEL`: el upsert toca `caudal_m3s` y nada más, porque la
altura de esa misma `(codigo_estacion, medido_en)` la escribe la otra capa en la
misma corrida. No hizo falta migración: `niveles_rio.caudal_m3s` existe desde la
026.

## La trampa del `Z` que acá sí está

En la capa de **alturas**, `fecha` coincide exacto con el último punto de
`timeseries` (verificado 2026-08-21 en 5 estaciones). En la de **caudales** no:
`fecha` va siempre **3 h adelante** de `timeend` y del último punto de la serie,
con el **mismo valor**.

| `unid` | `fecha` | último de `timeseries` | valor |
|---|---|---|---|
| 103 | `2026-08-20T16:08Z` | `2026-08-20T13:08Z` | 203,58 |
| 8, 19, 30, 55, 57 | `2026-08-20T03:00Z` | `2026-08-20T00:00Z` | — |

O sea: `fecha` es UTC de verdad (es la que concuerda con la capa de alturas de la
misma estación) y la serie embebida está en hora ART con un `Z` que le puso
GeoServer a un `timestamp` sin zona. Es la misma trampa que documentan los
pluviómetros.

El desfase **no se asume**: se verifica por estación (mismo instante, mismo
valor) y una serie que no cierra se descarta **entera**, conservando el último
valor. Una serie corrida 3 h sería peor que ninguna: quedaría intercalada con
las alturas de la misma estación como si fuera otro instante. La tolerancia es
**relativa**, porque GeoServer redondea a cifras significativas (`203.578` →
`"203.58"`, pero `12798.334` → `"12798.3"`): una tolerancia fija de 0,02
descartaba Confluencia por redondeo y no por desfase.

## Por qué NO enciende una señal del motor

Porque no hay con qué. La capa **no publica umbral de caudal** — ni alerta, ni
evacuación, ni aguas bajas —, así que una señal `rio_caudal` necesitaría
números en m³/s inventados por nosotros, que es exactamente lo que este
proyecto no hace con umbrales (ver la advertencia sobre los umbrales del SMN en
CLAUDE.md).

`public2:ultimos_caudales_cume_dist` sí publica un percentil climatológico
(`cume_dist`; Paso de los Libres 0,87 el 2026-08-20), pero son **16** estaciones
y es el mismo tipo de número que el `percentil` que la capa de alturas ya trae
para las mismas estaciones y que ya guardamos en
`estaciones_hidro.percentil_actual`. Agregarlo sería una segunda copia del mismo
percentil, no una señal nueva.

Así que hoy el caudal es **serie guardada, no señal**: sirve para calibrar la
cascada por estación de `umbral.py` contra una magnitud comparable, y para el
día que haya umbral operativo o corpus de impactos suficiente. Encenderlo antes
sería una heurística disfrazada de dato oficial.

# Los pluviómetros: precipitación MEDIDA, y por qué es `weather_samples`

Tercer producto del mismo GeoServer `public2` (verificado el 2026-08-16). Es la
fuente `ina_pluviometros` (`sources/ina/pluviometros.py`), con fila propia en
`sources` (migración 066) por el mismo criterio que `snmf` / `focos_viirs`: otra
frecuencia, otra tabla destino, otra nota, otra cobertura.

Es **medición**, la capa que no es hecho reportado ni inferencia. No genera
`observations` ni `events` (una lluvia de 40 mm no es "un corte de ruta"), no
toca `amenazas`. Va a `weather_samples`, como `smn-tiepre`, y es lo que hace
que la señal `lluvia_observada` del motor (rol `observacion` del fenómeno
`lluvia`, `core/probabilidad._leer_lluvia_observada_por_tramo`) tenga dato:
`lluvia_observada.fuentes = [ina-pluviometro]` en `reglas_probabilidad.yaml`
era el contrato y esto es lo que lo cumple.

## Las tres vistas

| Vista | Estaciones (2026-08-16) | Contenido | Retención | `weather_samples.fuente` |
|---|---|---|---|---|
| `public2:precip_horario_view` | 39 (todas `RHN - SAT`) | 24 valores horarios por estación (`var_id` 31 `precip_horaria`, mm) | **las últimas 24 h y nada más** | `ina-pluviometro` |
| `public2:precip_3horario_view` | 0 | (vacía; se pide igual) | — | `ina-pluviometro-3h` |
| `public2:precip_diarias_view` | 399 (213 `RHN - SAT`, 184 Hidráulica de Entre Ríos, 2 EMAs ER) | 7 valores diarios 09:00 → 09:00 ART (`var_id` 1, mm) | 7 días | `ina-pluviometro-diario` |

Campos: `nombre`, `id_externo`, `series_id`, `red`, `unid`/`sitecode`, `geom`
(Point lon/lat), `timestart`, `timeend`, `suma`, `n_obs`, y **`valor`, que es
un TEXTO con un JSON adentro** `{"2026-08-15 18:00:00": "0.200000003", …}` —
la serie entera embebida en una sola propiedad. `suma` coincide con la suma de
`valor` en las 437 features (0 discrepancias medidas). Peso: 48 kB la horaria,
322 kB la diaria.

## Tres decisiones que no son obvias

**1. Las claves de `valor` son hora ART aunque `timestart` diga `Z`.**
La vista publica `timestart = 2026-08-15T18:00:00.000Z` y claves
`"2026-08-15 18:00:00"`. Comparado contra la API `a5` de la MISMA serie
(39586, Pedro Luro): la secuencia horaria de `valor` (0 · 0,2 · 0,6 · 0 · 0,2)
coincide con la de `a5` en `21Z · 22Z · 23Z · 00Z · 01Z`, o sea corrida tres
horas; y la diaria (43895, Ugarteche) arranca en `a5` a las `12:00Z` cuando la
vista dice `09:00`. Las claves son ART (UTC−3, sin horario de verano) y el `Z`
es un artefacto de GeoServer sobre un `timestamp` sin zona. Se parsean como ART
y se guardan en UTC. Si algún día la vista pasa a publicar con zona, el parser
la respeta (`_momento_local`).

**2. `medido_en` es el CIERRE del intervalo; `emitido_en = medido_en + 1 h`.**
Cada clave es el inicio de la acumulación (`a5`: `timestart` 21Z → `timeend`
22Z, valor = lo que llovió entre las dos). En `weather_samples` la fila lleva
`medido_en = inicio + acumulación`, igual que Open-Meteo ("preceding hour sum")
y ERA5, para que el self-join pronosticado-contra-observado sobre `(lat_r,
lon_r, medido_en)` compare la misma hora. `emitido_en` sigue la convención de
`tiepre`: `es_pronostico` es una columna generada `medido_en >= emitido_en`, y
con `+1 h` queda `false` siempre y la clave `(fuente, lat_r, lon_r, medido_en,
emitido_en)` depende del dato y no de la corrida — 24 corridas que ven la
misma hora escriben la misma fila (`ON CONFLICT … DO UPDATE`, idempotente).
`capturado_en` usa `SQL_CAPTURADO_EN` para que un `reprocess` conserve cuándo
se bajó el crudo.

**3. Tres acumulados, tres `fuente`, nunca una misma fila.**
`precipitacion_mm` no tiene columna de período: en toda la tabla era el
acumulado de UNA hora, y el motor lo **suma** por `(fuente, estacion)` en 12 h y
24 h. Si la diaria compartiera `fuente` con la horaria, Pedro Luro (que está en
las dos) contaría su lluvia dos veces: 24 filas de 1 h + 1 fila de 24 h. Por
eso la diaria es `ina-pluviometro-diario` y la 3-horaria `ina-pluviometro-3h`,
y **sólo `ina-pluviometro` (la horaria) está en `lluvia_observada.fuentes`**.
La diaria no sirve para el acumulado de 12 h y el motor no la lee; queda para
calibrar contra ERA5/Open-Meteo y porque cubre 360 estaciones que no tienen
horaria. Test: `tests/test_ina_pluviometros.py::test_segunda_corrida_no_duplica_y_diaria_no_se_suma_a_la_horaria`
escribe las dos series de una estación sintética y verifica que el motor suma
24 y no 48.

## Cadencia y qué se pierde

**La horaria retiene 24 h y no tiene backfill** (la API `a5` no expone estas
series con permiso público). Con una corrida cada 12 h no se pierde nada; con
menos, sí, y para siempre — mismo régimen que `tiepre`. Pero el motor exige
además que la ÚLTIMA lectura tenga menos de `lluvia_observada.vigencia_horas`
(3 h), y la vista ya llega con **2 a 3 h de atraso**: a las 20:28 ART del
2026-08-16 la última hora cerrada era las 18:00 (a5 ya tenía hasta las 20:00).
Por eso `frecuencia_minutos = 60`: con 360 la señal estaría viva unos minutos
por ciclo. Los tres GET suman ~370 kB por hora; `raw_documents` deduplica por
hash, así que la diaria (cambia una vez al día) no se reescribe.

## Qué NO afirma

* **No es lluvia sobre la calzada.** Es lluvia sobre el pluviómetro de la
  estación; el motor la lleva al tramo más cercano a ≤25 km
  (`radio_lluvia_observada_m`) y ese salto —y su error, sobre todo en lluvia
  convectiva— es del motor, no de la fuente.
* **No es una alerta ni un umbral.** El INA no publica umbral de precipitación;
  el que aplica el motor es el del SMN, regionalizado.
* **No cubre el país.** 39 estaciones horarias, casi todas en el Litoral, la
  cuenca del Salado y el Colorado; la diaria suma Entre Ríos denso y poco más.
  Un tramo sin estación a 25 km no tiene señal, y eso es lo correcto.
* **No valida el sensor.** Se descartan negativos (centinelas) y valores por
  encima de 300 mm/h · 500 mm/3 h · 800 mm/día, y se cuentan en la nota de la
  corrida. Un sensor pegado (Puente Lavalle: exactamente 1 mm en cada una de
  las 24 horas del 16-08) pasa; detectarlo es trabajo del motor o de un
  chequeo aparte, no del ingestor.

## Comandos

```bash
uv run cli.py run --source ina_pluviometros --dry-run   # imprime por capa, no escribe
uv run cli.py run --source ina_pluviometros
```

```sql
-- Últimas 24 h por estación horaria, como las ve el motor
SELECT estacion, count(*) AS horas, sum(precipitacion_mm) AS mm_24h, max(medido_en)
  FROM weather_samples
 WHERE fuente = 'ina-pluviometro' AND medido_en > now() - interval '24 hours'
 GROUP BY estacion ORDER BY mm_24h DESC;
```
