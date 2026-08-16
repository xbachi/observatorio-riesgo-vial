# Fuente `tiepre` — SMN, estado del tiempo horario

**Qué es.** El archivo horario de observación de superficie del Servicio
Meteorológico Nacional: 121 estaciones, 24 jurisdicciones (23 provincias +
CABA) más Antártida y Malvinas, cadencia horaria, sin credencial y sin cuota.

**Por qué existe esta fuente.** Es **la única fuente de visibilidad OBSERVADA
que hay en Argentina**. No hay segunda. Y trae, en texto, el mecanismo físico:
`niebla`, `neblina`, `humo`, `polvo en suspensión`, `nevada`, `ventisca baja`
— exactamente la categoría de "advertencia violeta" del SMN, y exactamente por
lo que un foco de calor o una tormenta terminan cortando una ruta.

**Qué NO es.** No genera `observations` ni `events`. Las mediciones van a
`weather_samples` con `fuente = 'smn-tiepre'`, igual que `clima` (Open-Meteo) y
que `niveles_rio` (ANA). Una visibilidad de 300 m no es un corte: es una
condición. Convertirla en evento acá inventaría un hecho que nadie reportó y
ensuciaría la tasa de anticipación.

---

## Endpoints

| Qué | URL |
|---|---|
| Archivo horario (directo) | `https://ssl.smn.gob.ar/dpd/descarga_opendata.php?file=observaciones/tiepre<YYYYMMDD>.txt` |
| Archivo horario (ZIP, respaldo) | `https://ssl.smn.gob.ar/dpd/zipopendata.php?dato=tiepre` → `estado_tiempo<YYYYMMDD>.txt` |
| Catálogo de estaciones | `https://ssl.smn.gob.ar/dpd/zipopendata.php?dato=estaciones` → `estaciones_smn.txt` |

CSV separado por `;`, **encoding latin-1**, sin encabezado, ~11,5 kB.
Los dos primeros son el mismo contenido por dos rutas distintas del servidor;
el ZIP se usa sólo como respaldo si la directa falla.

### La trampa: error con HTTP 200

```
$ curl -i '.../descarga_opendata.php?file=observaciones/tiepre.txt'
HTTP/1.1 200 OK
Content-Type: text/plain;charset=iso-8859-1

observaciones/tiepre.txtEl archivo no existe.
```

**HTTP 200, 45 bytes, `El archivo no existe.` en el cuerpo.** Un cliente que
mire sólo el status guarda ese texto como si fuera un día de observaciones. Y
no es teórico: **el archivo del día anterior ya responde eso** (verificado el
2026-08-16 a las 00:22 ART: `tiepre20260815.txt`, de hacía media hora, ya no
estaba). `cliente._validar()` trata ese cuerpo como error, y también una
respuesta de menos de 1 kB o sin separadores.

---

## Estructura (10 campos, verificada el 2026-08-16)

```
Azul;16-agosto-2026;00:00;Cielo invisible con niebla;300 mts;12;No se calcula; 97;Este  9;995.2 /
```

| # | Campo | Va a |
|---|---|---|
| 1 | Estación | `weather_samples.estacion` |
| 2 | Fecha (`16-agosto-2026`, en castellano) | `medido_en` |
| 3 | Hora ART | `medido_en` |
| 4 | **Estado del tiempo (texto)** | `estado_tiempo` |
| 5 | **Visibilidad (unidades mixtas)** | `visibilidad_m` |
| 6 | Temperatura °C | `temperatura_c` |
| 7 | Sensación térmica (`No se calcula` en 91 de 121 filas) | — |
| 8 | Humedad relativa % | — (no hay columna) |
| 9 | Viento `Dirección  velocidad` km/h | `viento_kmh` (la dirección se pierde) |
| 10 | Presión hPa, cerrada con ` / ` | — (no hay columna) |

Humedad, presión y dirección del viento **no se guardan**: no hay columna en
`weather_samples` y agregarlas quedó fuera de alcance. No se pierden del todo,
el archivo completo queda en `raw_documents`. La humedad es la que más va a
faltar el día que se quiera modelar niebla.

### Trampa 1 — la visibilidad viene en dos unidades

Valores reales del mismo archivo: `300 mts`, `1.0 km`, `45 km`,
`Menor a 100 mts`. Asumir kilómetros convierte 300 m de niebla cerrada en
300 km de visibilidad perfecta: **invierte el signo de la señal**, que es el
peor error posible. `parser.parsear_visibilidad()` lee la unidad y normaliza a
metros. `Menor a 100 mts` se guarda como 100, que es una cota superior: todo
umbral del tipo "visibilidad < X" se dispara igual.

### Trampa 2 — el viento tiene casos sin número

`Calma` es **0 km/h medidos**, no un dato ausente; `Direcciones Variables`
puede venir con o sin velocidad.

### Trampa 3 — el archivo es una FOTO, no un archivo del día

Esto contradice lo que parece decir el nombre con fecha y es lo que más cambia
las conclusiones operativas. `tiepre20260816.txt` **no** son las observaciones
del 16 de agosto: son **una fila por estación con su última observación
disponible, sea de cuando sea**. El archivo bajado a las 00:22 del 16 traía:

```
53 filas  16-agosto 00:00
63 filas  15-agosto 21:00
 3 filas  15-agosto 23:00
 1 fila   15-agosto 15:00
 1 fila   14-agosto 21:00   <- de dos días antes
```

121 filas, 121 estaciones distintas, siempre. No acumula durante el día
(verificado bajándolo dos veces con 20 minutos de diferencia: byte por byte lo
mismo).

Consecuencias, las dos importantes:

1. **Un "catch-up" a las 23:50 no recupera nada.** No hay nada que recuperar:
   a esa hora el archivo tiene lo mismo que a las 23:10. Por eso el scheduler
   NO tiene un job de cierre de día — sería una descarga por día que no aporta
   una sola fila. Que no esté es deliberado.
2. **Pero el arrastre es, él mismo, la red de seguridad.** Como cada estación
   arrastra su último dato hasta que publica uno nuevo (incluso cruzando la
   medianoche), una corrida perdida no pierde el ESTADO: la corrida siguiente
   lo trae igual. Lo que se pierde son los valores intermedios de las
   estaciones que sí actualizaron. Ver "Si el scheduler se cae".

---

## Estaciones: por qué hay un YAML congelado

`ingest/config/estaciones_tiepre.yaml`, generado **una sola vez** por
`construir_estaciones.py` (mismo criterio que `estaciones_hidro.yaml`). El
archivo horario **no trae coordenadas**: hay que sacarlas del catálogo, y el
catálogo tiene tres problemas:

1. **Lat/lon en grados y minutos, en columnas separadas**, con el signo sólo en
   los grados: `-34 | 37` es −34° 37′ = −34,6167. Hacer `-34 + 37/60` da
   −33,38, o sea 130 km al norte.
2. **El campo NOMBRE mide 30 caracteres y los nombres más largos se cortan, con
   la cola en la línea siguiente.** Pasa en dos estaciones
   (`PRESIDENCIA ROQUE SAENZ PEÑA A` + `ERO`, `ESCUELA DE AVIACION MILITAR AE`
   + `RO`). Un parser línea a línea las pierde a las dos.
3. **Los nombres del catálogo no son los del archivo horario**: `AZUL AERO` vs
   `Azul`, `SAUCE VIEJO AERO` vs `Santa Fe`, `JUJUY U N` vs
   `Jujuy Universidad Nacional`. Lo que no cierra por normalización está en el
   diccionario `ALIAS`, explícito y revisable.

Y una cuarta cosa: **tres estaciones que reportan todos los días no están en el
catálogo** (`Cipolletti`, `Río Colorado`, `Mount Pleasant Airport`). Sus
coordenadas son del ejido urbano y van marcadas `origen: manual`.

Congelarlo en YAML es a propósito: un emparejamiento de nombres que se
recalcula en cada corrida es un emparejamiento que puede empezar a mentir sin
que nadie se entere, y el síntoma sería una estación con las coordenadas de
otra. Si el SMN suma estaciones, la corrida lo denuncia en
`ingestion_runs.nota` (`N estación(es) del archivo sin coordenada…`) y se
regenera con:

```bash
cd ingest && uv run python -m sources.tiepre.construir_estaciones
```

El script **falla** si alguna estación queda sin coordenada, en vez de
descartarla en silencio.

---

## Escritura en `weather_samples`

Columnas que se llenan: `lat`, `lon`, `medido_en`, `emitido_en`,
`visibilidad_m`, `temperatura_c`, `viento_kmh`, `estacion`, `estado_tiempo`,
`fuente = 'smn-tiepre'`. `precipitacion_mm`, `rafaga_kmh` y `nieve_cm` quedan
en NULL: el archivo no las publica.

### `emitido_en = medido_en + 1 h`

`es_pronostico` es una columna GENERADA: `medido_en >= emitido_en`. Si acá se
usara la hora de la corrida (como hace `clima`), una medición de las 21:00
bajada a las 21:20 quedaría con `emitido_en = 21:00` y **marcada como
pronóstico** — lo contrario de lo que es.

Se usa la convención "la observación de la hora H se considera emitida a H+1".
Hace dos cosas:

* `medido_en < emitido_en` siempre ⇒ `es_pronostico = false` siempre, que es la
  verdad para una estación en tierra;
* la clave la determina el DATO y no el reloj, así que las 24 corridas del día
  que ven la misma fila escriben **la misma fila**. Sin esto, la estación
  pegada en el 14-08 a las 21:00 generaría 24 copias por día de la misma
  medición.

`capturado_en` (que es `now()`) conserva cuándo se bajó realmente.

### `celda_id` queda en NULL, y el motor todavía NO lee esta fuente

Ver el bloque correspondiente en `db/migrations/042_tiepre.sql`. Resumido:
`core/probabilidad._muestras_clima()` filtra `celda_id IS NOT NULL` y sólo
selecciona `precipitacion_mm`, `rafaga_kmh` y `nieve_cm`. **No hay ninguna
señal que mire `visibilidad_m`.** Colgarle a cada estación la celda más cercana
para "que entre sola" sería un bug: el `DISTINCT ON (celda_id, medido_en) …
ORDER BY emitido_en DESC` se quedaría con la fila de tiepre (que no trae
precipitación) y borraría la lluvia pronosticada de ese tramo.

O sea: la fuente queda **lista, no conectada**. Conectarla es una señal nueva
en `reglas_probabilidad.yaml` más una lectura por cercanía estación→tramo.

### La clave de `weather_samples` incluye `fuente` desde la migración 042

Dos fuentes que midan el mismo punto no pueden pisarse: una es un modelo global
interpolado y la otra es un tipo mirando el horizonte. Hoy no chocan (medido: 0
colisiones, y es demostrable — ver la migración), pero la garantía depende del
paso de la grilla de `celdas_clima`, que es configuración. Cuesta una línea en
`sources/clima/fuente.py` (Postgres no infiere el índice único con un prefijo
de columnas, así que el `ON CONFLICT` tiene que nombrarlas todas).

---

## Frecuencia y scheduler

`sources.frecuencia_minutos = 60`. El `Programador` del scheduler lee esa fila
y programa el job solo: **no hubo que tocar `scheduler.py`**. Gracia de misfire
1.800 s (medio ciclo).

En producción lo supervisa launchd con `KeepAlive`
(`ops/observatorio.scheduler.plist`).

### Si el scheduler se cae

**No hay backfill de ningún tipo.** El archivo del día anterior devuelve
`El archivo no existe.` a partir de la medianoche. No hay API histórica, no hay
paginación, no hay parámetro de fecha que sirva hacia atrás.

Qué se pierde exactamente, con la Trampa 3 en la mano:

* Caído **N horas**: se pierden hasta N−1 muestras horarias por estación. El
  ESTADO no se pierde: la primera corrida después de volver trae la última
  observación de cada estación, aunque sea de hace tres días.
* Lo que sí se pierde para siempre es la **serie fina**: la hora exacta en que
  la visibilidad bajó de 10 km a 300 m. Que es justamente lo que hace falta
  para calibrar la regla "un foco no emite evento hasta que la visibilidad lo
  confirme".

Cómo nos enteramos:

* `heartbeats` (migración 037) — el scheduler late cada 5 min.
* `ingestion_runs` de `tiepre` — un hueco > 1 h en `iniciada_en` es una hora
  perdida. Se ve en `uv run cli.py sources list` y en la página de fuentes.
* Un hueco en `weather_samples` con `fuente = 'smn-tiepre'` es el registro
  definitivo, y **no se puede tapar**.

---

## Comandos

```bash
cd ingest
uv run cli.py run --source tiepre --dry-run   # imprime, no escribe
uv run cli.py run --source tiepre
uv run python -m sources.tiepre.construir_estaciones   # regenerar el YAML
uv run pytest tests/test_tiepre.py -q
```

## Licencia

Datos abiertos del SMN (`ssl.smn.gob.ar/dpd/`). Sin credencial, sin cuota
declarada. Corresponde citar al SMN como fuente.
