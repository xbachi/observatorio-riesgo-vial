# Fuente `clima` — Open-Meteo

## Endpoint
`GET https://api.open-meteo.com/v1/forecast` — **sin API key**, sin registro.
Verificado con `curl` (HTTP 200) al implementar la fuente.

Acepta varias coordenadas en una sola llamada (`latitude=a,b,c&longitude=x,y,z`)
y devuelve un **array** JSON con un objeto por punto, en el mismo orden pedido
(si se manda un solo punto devuelve un objeto suelto; el parser contempla los
dos casos). Por eso hacemos **una llamada por corredor** con todos sus puntos.

Parámetros usados:

| parámetro | valor |
|---|---|
| `hourly` | `precipitation,wind_gusts_10m,wind_speed_10m,visibility,snowfall,temperature_2m` |
| `past_hours` | `3` |
| `forecast_hours` | `6` |
| `timezone` | `America/Argentina/Buenos_Aires` |
| `timeformat` | `iso8601` |

`timeformat=iso8601` + `timezone` devuelve horas **locales sin offset**; el
offset viene aparte en `utc_offset_seconds` y con eso se arma el `timestamptz`.

## Puntos de muestreo
`geo.puntos_de_muestreo(traza, cada_km=50)` por corredor activo (o el pedido con
`--corredor`). Hoy: **c1 = 9 puntos, c2 = 24, c3 = 26** (59 en total, 3 llamadas).
`punto_idx` es la posición en esa lista y se guarda junto al `lat`/`lon`
**pedido** (no el nodo de grilla que devuelve Open-Meteo), para que la clave
`(corredor, punto_idx, medido_en)` sea estable.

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

Upsert por `(corredor, punto_idx, medido_en)`: al solaparse las ventanas entre
corridas, las horas ya vistas se actualizan (`capturado_en = now()`) y sólo las
horas nuevas suman a `items_nuevos`.

El `DocumentoCrudo` (uno por corredor) guarda el JSON crudo completo con
`content_type='application/json'` y `metadatos={'corredor':…, 'puntos':[[lat,lon],…]}`.

## Frecuencia y presupuesto
Cada **180 min** (fila `sources` `clima`: api / oficial / 180). 3 corredores ⇒
**3 llamadas por corrida**, 8 corridas/día ⇒ ~24 llamadas/día. Cada punto
cuenta como una unidad de cuota, así que el consumo real es ~59 unidades por
corrida (~470/día), muy por debajo del límite.

## Licencia y límite de uso gratuito
- Datos: modelos meteorológicos abiertos (DWD ICON, NOAA GFS, MeteoFrance,
  ECMWF IFS, …). API bajo **CC BY 4.0** — requiere atribución a Open-Meteo.
- Plan gratuito: **uso no comercial**, sin API key, aproximadamente
  **10.000 llamadas/día** (con límites de cortesía por minuto y por hora).
  Nuestro uso está uno o dos órdenes de magnitud por debajo.
- Si el uso pasara a ser comercial o superara el tope, hay planes pagos con
  `customer-api.open-meteo.com` + `apikey`.
