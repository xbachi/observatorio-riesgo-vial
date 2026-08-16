# Fuente `clima` — Open-Meteo

## Endpoint
`GET https://api.open-meteo.com/v1/forecast` — **sin API key**, sin registro.
Verificado con `curl` (HTTP 200) al implementar la fuente.

Acepta varias coordenadas en una sola llamada (`latitude=a,b,c&longitude=x,y,z`)
y devuelve un **array** JSON con un objeto por punto, en el mismo orden pedido
(si se manda un solo punto devuelve un objeto suelto; el parser contempla los
dos casos). Mandamos **200 puntos por llamada** (ver "Lotes" más abajo).

Parámetros usados:

| parámetro | valor |
|---|---|
| `hourly` | `precipitation,wind_gusts_10m,wind_speed_10m,visibility,snowfall,temperature_2m` |
| `past_hours` | `9` |
| `forecast_hours` | `48` |
| `timezone` | `America/Argentina/Buenos_Aires` |
| `timeformat` | `iso8601` |

`timeformat=iso8601` + `timezone` devuelve horas **locales sin offset**; el
offset viene aparte en `utc_offset_seconds` y con eso se arma el `timestamptz`.

`past_hours=9` no es decorativo: tiene que **cubrir el hueco entre corridas**
(480 min = 8 h) o la serie horaria observada queda con agujeros y el acumulado
de lluvia del motor subestima. `forecast_hours=48` cubre entera la ventana de
24 h del motor aun en el peor momento (ver "Por qué 48 h y por qué no más").
Ninguno de los dos cuesta cuota: Open-Meteo recién cobra doble a partir de **dos
semanas** de datos por punto. Lo que cuestan es filas.

## Puntos de muestreo: la grilla de la red (migración 040)

Hasta la migración 040 se muestreaba `geo.puntos_de_muestreo(traza, cada_km=50)`
sobre la traza de `corredores.yaml`: **53 puntos, todos dentro de los 3
corredores originales**. Con el MVP ya nacional eso dejaba al **91,5 %** de
`red_vial` sin ningún punto de clima a menos de 30 km (`radio_weather_m` del
motor): sólo 1.735 de 20.345 tramos tenían clima. Las señales `clima_lluvia` y
`clima_rafaga` **no podían aportar nunca** — el máximo histórico de
`precipitacion_mm` en toda la tabla era 2,2 mm contra un umbral de 15, y la
ráfaga máxima 40 km/h contra 60. No era un umbral mal puesto: era un muestreo
mal puesto.

Ahora se muestrea la tabla **`celdas_clima`**: una grilla regular de **0,35
grados anclada al origen** (`i = floor(lat/paso)`, `j = floor(lon/paso)`), de la
que sólo se materializan las celdas por las que pasa al menos un tramo de
`red_vial`. Se pide el **centro** de cada celda. Son **2.145 celdas**.

Por qué 0,35 grados (la justificación larga está en
`db/migrations/040_grilla_clima.sql`):

- La peor distancia posible entre un punto de la red y el centro de *su* celda
  es la media diagonal (`geo.media_diagonal_celda_km`): **26,6 km** en el
  extremo norte de la red (lat −21,86) y 22,5 km en Tierra del Fuego. 26,6 < 30
  ⇒ **cobertura garantizada por geometría**, no por suerte.
- A 0,40 grados la media diagonal en el norte da 30,4 km y se pasa del radio.
  0,35 es el paso **más grueso** —o sea el más barato en llamadas— que todavía
  entra en los 30 km en toda la Argentina continental.
- Es más gruesa que la resolución nativa de los modelos que Open-Meteo sirve
  para Argentina (ECMWF IFS 0,25°, GFS 0,11°): muestrear más fino no traería
  información nueva, traería interpolación.

Medido después de construirla: **19.834 de 20.345 tramos (97,5 %) tienen clima
a menos de 30 km**, con una distancia máxima real de **24,5 km** y una media de
11,4 km. Los 511 tramos restantes son exactamente los que tienen `geom IS NULL`:
no se les puede asignar clima porque no sabemos dónde están.

> ⚠️ **El paso no se cambia sin migrar.** El centro de celda es la posición
> (`lat_r`, `lon_r`) que identifica cada serie de `weather_samples`: moverlo
> parte el histórico en dos mitades que no se pueden empalmar. La regla está
> puesta en la base y no en este párrafo: `refrescar_grilla_clima()` aborta si
> encuentra celdas con otro paso, y `weather_samples.celda_id` referencia
> `celdas_clima` con `ON DELETE RESTRICT`.

`celdas_clima` y el mapeo `tramo_celda_clima` los reconstruye
`refrescar_grilla_clima(paso)` (~21 s sobre 20.345 tramos). La fuente lo llama
sola cuando detecta que la grilla quedó desfasada de `red_vial` — típicamente
después de `cli.py red-vial cargar`.

## Lotes y ritmo
2.145 coordenadas en un solo pedido darían una URL de ~38 kB. Se mandan en
**lotes de 200** (URL de 4,6 kB, verificado). Lotear **no cambia el consumo**:
cada coordenada cuenta como una llamada para la cuota, sean 11 pedidos de 200 o
2.145 pedidos de 1.

Lo que sí importa es el **ritmo**. El primer intento de esta grilla mandaba los
lotes tan rápido como respondía la API (2–6 s cada uno) y al tercero devolvió
`429 Minutely API request limit exceeded`: exactamente en la unidad 600. Por eso
el ritmo no se controla con una pausa fija —la que alcanza cuando la API tarda
18 s sobra cuando tarda 2— sino con un **piso de duración por lote**: cada lote
de N puntos no puede empezar antes de `N * 60/(600*0,85)` segundos desde el
anterior. Con 200 puntos son 23,5 s por lote. Un 429 ya no rompe la corrida: se
espera el minuto y se reintenta el lote.

Corrida real medida: **2.145 celdas en 11 lotes, 122.265 filas, 4 min 0 s**. El
tiempo no cambió al pasar el horizonte de 12 a 48 h: lo que manda es el ritmo
impuesto por el tope de 600/min, no el tamaño de la respuesta.

## Variables y unidades
| variable API | columna `weather_samples` | unidad |
|---|---|---|
| `precipitation` | `precipitacion_mm` | mm |
| `wind_gusts_10m` | `rafaga_kmh` | km/h |
| `wind_speed_10m` | `viento_kmh` | km/h |
| `visibility` | `visibilidad_m` | m |
| `snowfall` | `nieve_cm` | **cm** (Open-Meteo ya devuelve cm, no se convierte) |
| `temperature_2m` | `temperatura_c` | °C |

## Decisión: no genera observaciones ni eventos
El clima es una **serie temporal**, no un hecho puntual sobre la ruta. Por eso
`extraer(doc)` devuelve siempre `[]` y las filas van a `weather_samples`.

El runner no le pasaba la conexión a las fuentes, así que se agregó un hook
mínimo en `core/runner.FuenteBase`:

```python
def persistir_extra(self, cur, doc) -> dict | None
```

- Se llama después de `extraer`, dentro de la misma transacción del documento.
- En **dry-run** el runner pasa `cur=None`: la fuente no escribe, sólo imprime
  el resumen de las filas que se escribirían (corredor, puntos, horas, filas,
  rango de `medido_en` y las primeras 5 filas).
- Si devuelve `{"encontrados": n, "nuevos": m}`, esos valores **reemplazan** el
  conteo por documento en `ingestion_runs`. Para `clima`:
  `items_encontrados` = filas de muestra, `items_nuevos` = filas realmente
  insertadas (`ON CONFLICT ... RETURNING (xmax = 0) AS insertada`).

Upsert por `(lat_r, lon_r, medido_en, emitido_en)`: al solaparse las ventanas
entre corridas, sólo se actualiza lo que vuelve a traer **la misma corrida**
(`capturado_en = now()`, o `raw_documents.capturado_en` si es un `reprocess`, ver `SQL_CAPTURADO_EN` en `core/runner.py`); lo que trae una corrida distinta es una fila nueva.

El `DocumentoCrudo` (uno por **lote**) guarda el JSON crudo completo con
`content_type='application/json'` y
`metadatos={'lote':…, 'lotes':…, 'celdas':[id,…], 'puntos':[[lat,lon],…],
'emitido_en':…}`. `celdas` y `puntos` van en el mismo orden que la respuesta:
es lo que hace reproducible a `filas()` al reprocesar el crudo.

`emitido_en` se calcula **una sola vez por corrida**, no por lote: la corrida
dura ~4 minutos y si cada lote calculara la suya, una corrida que cruza la hora
en punto partiría la misma serie en dos emisiones distintas.

Los crudos anteriores a la 040 traen `corredor` + `punto_idx` y ninguna celda.
`filas()` soporta las dos generaciones: `raw_documents` no se modifica nunca y
reprocesar un documento viejo tiene que seguir funcionando.

## Cómo lo lee el motor
`probabilidad._leer_clima_por_tramo` **no** calcula el vecino más cercano: lee
`tramo_celda_clima`, que materializa la celda más cercana a cada tramo. Antes
resolvía un `DISTINCT ON` con `ST_DWithin` contra toda `red_vial`, una vez por
ventana y por corrida (20.345 tramos × 5 ventanas × 48 corridas/día). Medido
sobre la misma base y los mismos datos: **3.987 ms → 157 ms** (25×), con
resultado **idéntico tramo por tramo** (19.834 de 19.834).

`radio_weather_m` se sigue aplicando en la consulta y no al materializar, para
que cambiar el radio en el YAML no obligue a recalcular el mapeo.

Sólo se miran las muestras con `celda_id`. Las filas anteriores a la 040 (los 53
puntos sobre la traza) son una serie muerta: si se las dejara competir por
"punto más cercano", un tramo de corredor podría quedar enganchado a un punto
que ya no se actualiza nunca más y perder el clima que sí tiene.

## Versionado del pronóstico (migración 025)

Cada corrida trae **9 horas ya observadas y 48 pronosticadas** (eran 3 y 6 antes
de la migración 040, con corridas cada 180 min). Con la clave
vieja `(lat_r, lon_r, medido_en)` la observación **pisaba** la predicción cuando
la hora finalmente ocurría: se perdía qué se había pronosticado y con eso la
posibilidad de medir si el pronóstico acierta.

Ahora la identidad de la fila incluye `emitido_en`, la hora de la corrida
truncada a la hora en punto (igual para todas las filas del mismo documento;
`capturado_en` no sirve porque es `now()` fila por fila). Se guarda además en
los metadatos del `DocumentoCrudo`, así que reprocesarlo reescribe las mismas
filas. `es_pronostico` es **generada** por la base (`medido_en >= emitido_en`):
el código no puede desincronizarla.

Pronosticado vs. observado para el mismo punto y la misma hora:

```sql
SELECT p.emitido_en AS corrida,
       p.medido_en  AS hora,
       p.precipitacion_mm AS pronosticado,
       o.precipitacion_mm AS observado
  FROM weather_samples p
  JOIN weather_samples o
    ON (o.lat_r, o.lon_r, o.medido_en) = (p.lat_r, p.lon_r, p.medido_en)
   AND NOT o.es_pronostico
 WHERE p.es_pronostico
   AND p.medido_en = '2026-08-15 18:00-03';
```

**El horizonte es de 48 h** (`forecast_hours`): la corrida de las 06:00 ve hasta
pasado mañana a la madrugada. Con corridas cada 480 min, cada hora queda
pronosticada por **6 corridas** con distinta antelación.

## Por qué 48 h y por qué no más

48 h existe para la **ventana de 24 h del motor**, que es la operativamente
importante y que hasta la migración 040 se evaluaba **a ciegas**: con horizonte
de 6 h (y después de 12 h) el motor no tenía ningún pronóstico de clima dentro
de esa ventana. El mínimo estricto para cubrirla es **32 h** — justo antes de la
corrida siguiente, "las próximas 24 h" son `[T+8, T+32]` contadas desde la
última corrida. 48 deja margen y cubre además los primeros dos tercios de la
ventana de 72 h.

**Las ventanas de 72 y 168 h no se cubren con Open-Meteo, y es deliberado.** A
ese plazo el valor no lo aporta un pronóstico meteorológico puntual sobre una
celda: lo aportan la **hidrología** (ANA + pronóstico de caudal, que tienen
propagación de días y por eso *anticipan* de verdad) y las **alertas del SMN**.
Subir `forecast_hours` a 168 no haría más precisa la ventana de 168 h: la
multiplicaría por 3,5 en filas para agregar predicciones cuya habilidad a ese
plazo es marginal. Si alguien viene a "arreglar" esto subiendo el horizonte,
esto es lo que hay que leer primero.

### Retención
Con 2.145 celdas × 57 horas × 3 corridas/día = **366.795 filas/día**:

| | por día | en régimen |
|---|---|---|
| **Pronóstico** (48 h × 3 corridas) | 308.880 | **55,6 M** vivas (purga a 180 días) |
| **Observación** (9 h × 3 corridas) | 57.915 | **+21,1 M por año**, nunca se borra |

- La observación son 51.480 horas distintas por día (2.145 celdas × 24 h) más
  6.435 filas de solape: `past_hours=9` contra 8 h entre corridas repite la hora
  del borde, con distinto `emitido_en`. Es barato y es el seguro contra un
  agujero si una corrida se atrasa.
- **El pronóstico es el gasto grande y es el único acotado.** 55,6 M filas × 415 B
  (medido, con índices) ≈ **23 GB** que se mantienen planos: `purgar_pronosticos_weather()`
  borra todo lo emitido hace más de 180 días y nunca toca observaciones. 180 días
  alcanzan para medir el sesgo del pronóstico sobre dos estaciones completas, que
  es para lo único que sirve guardarlo.
- La observación crece para siempre: 21,1 M filas ≈ **8,8 GB por año**. Es la serie histórica del
  clima sobre la red y la verdad contra la que se mide todo lo demás. **No
  depende de `forecast_hours`**: bajar el horizonte no la achica en una fila.
- Los crudos suman ~1,8 GB al año (33 documentos/día de ~150 kB ya comprimidos
  por TOAST — el JSON son ~830 kB en texto, pero Postgres lo guarda 5,6× más
  chico).

**Las palancas, en orden, si el volumen molesta:** (1) bajar la retención de
pronóstico de 180 a 90 días —parte a la mitad los 23 GB y sigue cubriendo una
estación—; (2) bajar `forecast_hours` de 48 a 32, el mínimo que todavía cubre la
ventana de 24 h. Lo que **no** es una palanca es el paso de la grilla: cambiarlo
parte el histórico (ver arriba) y además la observación, que es lo que crece sin
techo, no bajaría proporcionalmente sin perder cobertura de la red.

Como parte de esta cuenta se borró `ix_weather_samples_punto_hora`: era
redundante con la constraint única `(lat_r, lon_r, medido_en, emitido_en)`, que
tiene las mismas columnas más una al final y sirve para las mismas consultas
(verificado con `EXPLAIN`). Pesaba 74 B por fila: ~4 GB de índice que no aportaba
un solo plan.

## Frecuencia y presupuesto
Cada **480 min** (fila `sources` `clima`, actualizada por la migración 040:
api / oficial / 480), 3 corridas/día.

**Cómo cuenta Open-Meteo.** Cada coordenada de un pedido multi-punto cuenta como
una llamada. El peso sube por encima de 10 variables o de 2 semanas de datos por
punto; usamos 6 variables y 57 horas, así que el peso es **1 por celda**. Subir
el horizonte de 12 a 48 h **no cambió el consumo en una sola llamada**.

| | valor |
|---|---|
| celdas por corrida | 2.145 |
| corridas por día | 3 |
| **consumo diario** | **6.435** |
| tope diario del plan gratuito | 10.000 → **64 % usado** |
| pico por hora | 2.145 (tope 5.000) |
| pico por minuto | ~510 (tope 600, ver "Lotes y ritmo") |

El 36 % libre no es holgura de sobra: es lo que deja lugar para un reproceso
manual o para un reintento completo de la corrida. **A la frecuencia vieja (180
min, 8 corridas/día) serían 17.160 llamadas/día y la fuente se cortaría sola**;
con la grilla de 0,25 grados (3.778 celdas) tampoco entraría. El paso de grilla
y la frecuencia se eligieron juntos.

## Licencia y límite de uso gratuito
- Datos: modelos meteorológicos abiertos (DWD ICON, NOAA GFS, MeteoFrance,
  ECMWF IFS, …). API bajo **CC BY 4.0** — requiere atribución a Open-Meteo.
- Plan gratuito: sin API key, **10.000 llamadas/día, 5.000/hora, 600/minuto**
  (verificado en <https://open-meteo.com/en/terms>; el 600/minuto lo confirmamos
  a la mala, con un 429).
- **El plan gratuito es de uso NO COMERCIAL.** La licencia CC BY 4.0 de los
  datos sí permite uso comercial, pero los términos de Open-Meteo restringen el
  acceso gratuito a usos no comerciales, así que en la práctica lo que nos ata
  es lo segundo. El observatorio es **interno y sin plazo**, así que hoy
  cumplimos. Queda escrito acá porque **toda la rama meteorológica del motor de
  probabilidad se apoya en esta fuente**: el día que el observatorio se ofrezca
  como producto, esta fuente hay que pasarla al plan pago
  (`customer-api.open-meteo.com` + `apikey`) *antes* de vender, no después.
- **Atribución CC BY: puesta**, en el pie de página de `web/app/layout.tsx`
  (todas las pantallas, no sólo la que se acuerde). Si se rediseña el layout,
  la atribución no es decorativa: es la condición de la licencia.
