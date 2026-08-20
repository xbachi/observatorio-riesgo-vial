# Fuente `inundacion` — Open-Meteo Flood (GloFAS v4)

Pronóstico de **caudal** (m³/s) hasta 15 días en los puntos donde el Paraná, el
Uruguay, el Paraguay y el Salado cruzan rutas argentinas.

## Por qué esta fuente

La fuente `ana` (ver `ingest/sources/ana/FUENTE.md`) da nivel **medido** aguas
arriba, en Brasil: dato duro, pero de algo que ya pasó, y con un agujero
documentado —ninguna estación del Alto Paraná cerca de la frontera publica
telemetría, todas son de ITAIPU/IAT‑PR—. Esta fuente es lo complementario:
**pronóstico** sobre puntos argentinos, incluido Posadas, que es hoy la única
anticipación hidrológica que tenemos sobre la RN12. Las dos juntas son la
anticipación hidrológica del sistema: `ana` mide lo que viene, esto estima lo
que va a llegar.

El resto del observatorio anticipa horas. Esto anticipa **quince días**.

## Qué NO es

Las filas **no son eventos ni observaciones**, igual que `weather_samples` y
`niveles_rio`. Son pronósticos de una serie temporal: un modelo dice que dentro
de nueve días por el Paraná en Rosario van a pasar 15.239 m³/s; nadie reportó
que la RN174 esté cortada. Por eso `extraer()` devuelve siempre `[]` y todo se
escribe en `pronostico_caudal` desde el hook `persistir_extra`. Sin `event_id`,
sin `tipo_evento`, sin vigencia: no hay hecho que consolidar ni contra el cual
deduplicar. Convertir un caudal en probabilidad de corte es trabajo del **motor
de probabilidad**, que va a leer esta tabla.

## Por qué Open-Meteo y no Copernicus

`docs/glofas.md` tiene el veredicto completo. Resumen: GloFAS migró del CDS al
EWDS, sólo sirve **GRIB2/NetCDF** (obligaría a `cfgrib` + `eccodes`, binario de
sistema), **no acepta lat/lon suelto** (sólo bbox) y su API es **asíncrona**.
Open-Meteo Flood sirve el mismo GloFAS v4 en JSON, sin API key y sin
dependencias nuevas (`httpx` ya estaba).

## Contrato del servicio (verificado 2026-08-15)

```
GET https://flood-api.open-meteo.com/v1/flood
    ?latitude=-27.375,-27.475,...&longitude=-55.925,-58.925,...
    &daily=river_discharge,river_discharge_mean,river_discharge_median,
           river_discharge_min,river_discharge_max,
           river_discharge_p25,river_discharge_p75
    &forecast_days=15
```

- **Sin API key, sin auth, JSON puro.** HTTP 200 en ~1 s.
- **Multi-punto en una sola llamada**: los 10 puntos × 15 días entran en un
  request de ~13 KB. Devuelve una **lista** de bloques (un objeto suelto si se
  pide un solo punto) **en el mismo orden** de las coordenadas pedidas.
- Devuelve el **centro de la celda** de 0,05°, no la coordenada pedida
  (`-27.36` → `-27.374996`).
- `river_discharge` es el *control forecast*; `_mean/_median/_min/_max/_p25/_p75`
  son los estadísticos del ensamble de 50 miembros. **Vienen en la misma llamada
  sin costo extra** (809 bytes contra 587): se guardan todos, porque `p25`–`p75`
  es la única medida de incertidumbre que ofrece la API.
- **No hay períodos de retorno ni umbrales de inundación.** Se verificó: no
  existen en este endpoint. Habría que derivarlos del histórico (`past_days`
  llega lejos), y no está hecho.
- Resolución temporal **diaria**: no hay resolución horaria.
- Límite del plan gratuito: 10.000 llamadas/día. Nosotros hacemos **2**.
- Licencia: el **dato** (GloFAS por el CEMS Early Warning Data Store) es
  "CEMS-FLOODS datasets licence" **sin cláusula non-commercial** (y CC-BY en EWDS
  desde el 2025-07-02); lo no comercial es el **plan gratuito de Open-Meteo**, por
  contrato. Atribución obligatoria de CEMS: *"Generated using Copernicus Emergency
  Management Service information [Year]"*. Para un observatorio interno alcanza; si
  se comercializa, hay que pasar a plan pago de Open-Meteo — y con eso queda
  habilitado, no hay que cambiar de fuente. Ver `docs/licencias_fuentes.md`.

## LA TRAMPA: la grilla de 0,05° devuelve basura sin avisar

La red de drenaje de GloFAS **no coincide con el cauce real**: corre unas celdas
al costado. Si se consulta con la coordenada de la ciudad o del puente, la API
devuelve el caudal de la celda vecina —planicie de inundación, un arroyo, o
nada— y lo hace **sin error, sin `null` y sin aviso**. Devuelve un número
plausible y equivocado, que es exactamente el tipo de dato falso que este
proyecto no puede permitirse.

Medido el 2026-08-15, en una sola llamada, coordenada de ciudad vs. calibrada:

| Punto | Río | Nominal (ciudad) | Calibrado | Factor |
|---|---|---:|---:|---:|
| parana_santa_fe | Paraná | 0,14 | 12.646,37 | ×90.331 |
| parana_rosario | Paraná | 0,20 | 13.898,53 | ×69.493 |
| parana_corrientes | Paraná | 0,55 | 12.049,36 | ×21.908 |
| uruguay_colon | Uruguay | 0,59 | 7.327,25 | ×12.419 |
| parana_posadas | Paraná | 1,33 | 8.809,49 | ×6.624 |
| uruguay_paso_libres | Uruguay | 3,35 | 6.279,59 | ×1.875 |
| uruguay_gualeguaychu | Uruguay | 34,16 | 7.429,19 | ×217 |
| uruguay_concordia | Uruguay | 7.193,49 | 7.193,49 | = |
| paraguay_formosa | Paraguay | 1.451,11 | 1.451,11 | = |
| salado_santo_tome | Salado | 938,72 | 873,98 | ~ |

Siete de diez estaban mal. Los tres últimos son las excepciones: la ciudad quedó
justo encima del cauce del modelo. **No hay forma de saber de antemano cuál cae
en cuál grupo**, así que se calibran todos.

El caso peligroso no es Rosario (0,20 m³/s es obviamente absurdo) sino
**Gualeguaychú: 34 m³/s**. Es un número que un humano podría creerse para un río
chico y que no dispara ninguna alarma intuitiva.

### Método de calibración (reproducible)

1. Barrido de **7×7 celdas** (±0,15° en pasos de 0,05°) alrededor del punto
   nominal, en **una sola llamada** multi-punto con `forecast_days=1`.
2. Se imprime la **grilla completa** y se identifica el cauce a ojo: es una
   línea continua de celdas con caudal del mismo orden, rodeada de ceros. Así se
   ve el Salado, por ejemplo:

   ```
              -60.9250   -60.8750   -60.8250   -60.7750   -60.7250   -60.6750   -60.6250
   -31.5250        0.5        0.7      872.0        0.2        3.0       56.5        0.1
   -31.6250        0.5        0.2      872.0      874.0       61.1        0.1        0.3
   -31.6750        0.2        0.2      874.0      938.7      938.7        0.5    12646.4
   -31.7250        0.5        0.3        4.5        0.2      940.9    13582.1    12646.4
   -31.7750        4.1        4.3        0.4        0.1        0.1    13582.1        0.1
   ```

3. De esa línea se elige la celda **más cercana al cruce de la ruta**.
4. Se verifica el **orden de magnitud** contra el río real (el Paraná en
   Corrientes son decenas de miles de m³/s, no decenas).

**El máximo del barrido NO sirve como criterio automático.** En Santa Fe y en
Santo Tomé la caja de 7×7 tapa dos ríos distintos (Paraná y Salado) y el máximo
se va al río equivocado: en el barrido del Salado el máximo es 13.582 m³/s, que
es el Paraná. Por eso la calibración es manual y quedó congelada en el YAML.

Verificación física de que las celdas están sobre el mismo cauce: el caudal
**crece río abajo**. Paraná: Posadas 8.809 → Corrientes 12.049 → Santa Fe 12.646
→ Rosario 13.898. Uruguay: Paso de los Libres 6.280 → Concordia 7.193 → Colón
7.327 → Gualeguaychú 7.429.

### Contramedida en el código

`es_sospechoso()` compara cada caudal contra el `caudal_referencia_m3s` del
punto (el valor observado al calibrar). Si se aparta más de `factor_cordura`
veces (10 por defecto), la fila se guarda con **`sospechoso = true`** y se
loguea un WARNING; `nota()` lo deja además en `ingestion_runs`, para que se vea
en la salud de fuentes sin leer logs.

La fila **no se descarta**: si el modelo mueve la red de drenaje, borrar la
evidencia impediría darse cuenta de que pasó. Pero **`sospechoso = true`
equivale a dato ausente**: toda consulta que use estos caudales tiene que
filtrar `WHERE NOT sospechoso`.

El factor 10 es holgado a propósito para un río grande: el Paraná va de ~6.000
m³/s (bajante histórica de 2021) a >40.000 m³/s (crecida grande), o sea entre
0,5× y 3× la referencia, y nunca dispara; la basura de las celdas vecinas está
entre 200 y 90.000 veces por debajo, y siempre dispara. El **Salado usa factor
30** (`factor_cordura` por punto): un río de llanura oscila mucho más (de ~20
m³/s en estiaje a ~3.500 en la crecida de 2003) y con factor 10 se marcaría
sospechoso un estiaje verdadero.

Hay una segunda guarda, ésta **fatal**: `parsear()` verifica que la celda
devuelta esté a menos de media celda de la pedida. Si Open-Meteo cambiara el
orden de la respuesta, escribiríamos el caudal del Uruguay bajo el nombre del
Paraná; eso rompe la corrida entera en vez de marcarse.

## Puntos cubiertos

La lista viva está en `ingest/config/puntos_hidro_pronostico.yaml`, con
nominal, calibrado, referencia, rutas y notas por punto.

| Punto | Río | Celda calibrada | Ref. m³/s | Rutas |
|---|---|---|---:|---|
| parana_posadas | Paraná | −27,3750 / −55,9250 | 8.809,49 | RN12, RN105 |
| parana_corrientes | Paraná | −27,4750 / −58,9250 | 12.049,36 | RN12, RN16, RN11 |
| parana_santa_fe | Paraná | −31,6750 / −60,5750 | 12.646,37 | RN168, RN11, RN12, RN174 |
| parana_rosario | Paraná | −32,9250 / −60,6750 | 13.898,53 | RN174, RN9, RN11, RN34 |
| uruguay_paso_libres | Uruguay | −29,7250 / −57,1250 | 6.279,59 | RN14, RN117 |
| uruguay_concordia | Uruguay | −31,3750 / −58,0250 | 7.193,49 | RN14, RN015, RN135 |
| uruguay_colon | Uruguay | −32,2250 / −58,1750 | 7.327,25 | RN135, RN14 |
| uruguay_gualeguaychu | Uruguay | −33,1250 / −58,3250 | 7.429,19 | RN136, RN14 |
| paraguay_formosa | Paraguay | −26,1750 / −58,1750 | 1.451,11 | RN11, RN81 |
| salado_santo_tome | Salado del Norte | −31,6250 / −60,7750 | 874,00 | RN11, RN168, RN A007 |

Los diez están `activo: true`: los diez calibraron. `parana_rosario` es el único
que toca un corredor del observatorio (c1, RN9).

## `emitido_en`: por qué una corrida no pisa a la anterior

La clave única es **`(punto, fecha, emitido_en)`**, no `(punto, fecha)`. Sin
`emitido_en` cada corrida pisaría lo que la anterior había pronosticado para la
misma fecha y se perdería lo único que permite medir si el pronóstico acierta.
Es la lección de la migración 025, donde `weather_samples` estuvo pisando la
predicción con la observación hasta que se agregó el instante de emisión.

`emitido_en` es el instante de **nuestra corrida**, truncado al minuto e igual
para todas las filas del documento. **Es una aproximación**: Open-Meteo no
expone la hora de corrida del modelo GloFAS, así que no sabemos cuándo se emitió
realmente el pronóstico, sólo cuándo lo pedimos. GloFAS corre una vez por día y
nosotros consultamos dos, así que `emitido_en` puede adelantar hasta ~12 h
respecto de la emisión real del modelo.

Se trunca al **minuto** y no a la hora (a diferencia de `clima`) porque acá cada
corrida es una emisión distinta y no hay razón para fusionar dos corridas de la
misma hora. El valor viaja en `raw_documents.metadatos`, así que reprocesar un
crudo reescribe las **mismas** filas en vez de inventar una emisión nueva.

La columna derivada `dias_antelacion` (`fecha − día de emisión`) es la variable
contra la que se mide el error del pronóstico.

## Presupuesto y frecuencia

`frecuencia_minutos = 720` ⇒ **2 llamadas/día, ~60/mes**. Los 10 puntos entran
en una sola llamada multi-punto y GloFAS se actualiza una o dos veces por día:
consultar más seguido es desperdicio y descortesía con un servicio gratuito.

**Sin LLM, sin costo**: el JSON se parsea con `json` de la stdlib,
`extraido_por` no aplica porque no hay observaciones.

Volumen: 10 puntos × 15 días × 2 corridas = 300 filas/día, ~110 k al año. No se
purga: un pronóstico viejo es justamente el insumo del backtest.

Un detalle del runner que acá **no** molesta: el dedup por `contenido_hash` corre
antes de `persistir_extra`, pero la respuesta trae `generationtime_ms`, que
cambia en cada llamada, así que dos corridas seguidas nunca colisionan por hash.

## Limitaciones (leerlas antes de confiar en un número)

1. **La calibración es un congelado del 2026-08-15.** Si Copernicus cambia la
   red de drenaje de GloFAS en una versión nueva, las celdas pueden dejar de
   estar sobre el cauce. El chequeo de cordura lo detectaría (todo el punto
   pasaría a `sospechoso`), pero **hay que recalibrar a mano**: el sistema avisa,
   no se arregla solo.
2. **`caudal_referencia_m3s` no es una media histórica.** Es el caudal de un día
   cualquiera. Sirve como ancla de orden de magnitud y para nada más; en
   particular **no es un umbral de crecida**.
3. **No hay umbral de inundación ni período de retorno.** Esta fuente dice
   cuántos m³/s vienen, no si eso corta una ruta. Sin una curva de descarga por
   punto (nivel ↔ caudal) y sin la cota de la calzada, no se puede pasar de
   caudal a corte. Ese trabajo es del motor de probabilidad y **no está hecho**.
4. **Concordia está aguas abajo de Salto Grande**: el caudal está regulado por
   la represa y GloFAS no modela la operación del embalse. Pronostica el agua
   que llega, no la que la CTM decide soltar. Leerlo como presión sobre el
   sistema, no como nivel garantizado.
5. **Posadas está aguas abajo de Itaipu y Yacyretá**, con la misma reserva.
6. **GloFAS subestima la cuenca del Paraguay** por el efecto de laminación del
   Pantanal: 1.451 m³/s en Formosa es bajo contra la media histórica
   (~2.500–4.000). Sirve la tendencia, no el valor absoluto.
7. **El caudal del modelo no es el caudal medido.** GloFAS es un modelo
   hidrológico global de 5 km, no un aforo. Nadie contrastó todavía estos
   valores contra el INA ni contra `niveles_rio`. El único punto donde ese
   contraste es posible hoy es `uruguay_paso_libres`, que está enfrente de la
   estación 77150000 (Uruguaiana) de la fuente `ana`.
8. **La fecha es GMT**, no hora argentina: el "día" del pronóstico está corrido
   respecto del día local. Con resolución diaria y horizonte de 15 días, el
   error de encuadre es despreciable, pero está.
9. **Lo no comercial es el plan gratuito de Open-Meteo, no el dato.** La licencia
   CEMS-FLOODS de GloFAS no tiene cláusula NC. Si el observatorio se comercializa,
   alcanza con pasar a plan pago de Open-Meteo (mismo plan que `clima` y
   `reanalisis`) y agregar la atribución de CEMS.
