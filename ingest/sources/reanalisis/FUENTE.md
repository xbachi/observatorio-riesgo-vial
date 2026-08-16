# Fuente `reanalisis` — Open-Meteo Historical Weather API (ERA5)

**Backfill manual.** No la corre el scheduler. Reconstruye el clima horario del
pasado sobre las mismas celdas de `celdas_clima` que muestrea `sources/clima`,
y lo escribe en `weather_samples` con `fuente = 'era5'`.

```bash
uv run cli.py reanalisis cargar --desde 2026-05-12 --hasta 2026-08-13 [--celdas N] [--todas] [--dry-run]
```

## Por qué esta fuente

El catálogo de impactos (migración 043) vincula **magnitud** con
**consecuencia**: "hubo 78 mm en 12 h en este tramo y el tramo se cortó". Para
que eso calibre algo hacen falta las dos mitades, y sólo teníamos una.

- La **consecuencia** la tenemos desde el 2026-05-12 (`events` cerrados).
- La **magnitud** no: `weather_samples` arranca el 2026-08-14 21:00, porque una
  API de pronóstico devuelve las últimas horas y nada más. Todo hecho anterior
  entraba al catálogo como `sin_medicion` y no calibraba nada.

Open-Meteo publica el **mismo dato horario desde 1940** en otro endpoint
(`archive-api.open-meteo.com/v1/archive`, reanálisis ERA5/ERA5-Land). O sea: la
mitad "condiciones" es reconstruible hacia atrás hasta 1940. La mitad
"consecuencia" no lo es —eso lo decide `events`, que arranca cuando arrancó el
observatorio— así que esto rinde exactamente hasta donde lleguen nuestros
propios hechos, y cada hecho nuevo que se cierre en el futuro va a poder
mirarse contra el clima real del día en que pasó.

Con el motor de probabilidad usando los **umbrales oficiales del SMN**
regionalizados (acumulados móviles de 12 h y 24 h), el reanálisis permite además
clasificar **cualquier día del pasado con esos mismos umbrales** y obtener la
tasa base que hoy no existe: cuántos días de amarillo hubo en un tramo, y en
cuántos de ellos efectivamente pasó algo.

## Lo que sirve y lo que es fraude

| Uso | ¿Vale? | Por qué |
|---|---|---|
| Calibrar umbrales de impacto (¿con cuántos mm se corta este tramo?) | **Sí** | Es el método del SMN para la Patagonia (Anaya y otros, 2020), la única región del país con umbrales calibrados contra impacto en vez de contra percentil climatológico. |
| Construir la tasa base (¿cada cuánto se cruza el umbral acá?) | **Sí** | Es una pregunta sobre el clima, no sobre nuestra capacidad de aviso. |
| Medir si habríamos avisado a tiempo | **NO** | **Fuga de información.** El reanálisis asimila observaciones *posteriores* al hecho: sabe lo que pasó, no lo que era sabible la noche anterior. Un backtest que lo mezcle da una habilidad de anticipación que el sistema no tiene. |

Esa distinción **está en el esquema**, no en este archivo (migración 045), de
dos formas que se refuerzan:

1. **`weather_samples.es_reanalisis`** — columna GENERADA (`fuente = 'era5'`),
   el código no puede desincronizarla. Filtro explícito: `WHERE NOT es_reanalisis`.
2. **`emitido_en = medido_en + 6 días`** — más fuerte que la columna, porque la
   protección cae sola de la semántica que la tabla ya tenía. `emitido_en` es
   "desde cuándo este número estuvo disponible" y todo backtest honesto filtra
   `emitido_en <= momento de la decisión`. Con el lag adentro, la fila de la
   hora H es invisible para cualquier decisión anterior a H+6d. La fuga deja de
   ser un error posible y pasa a ser imposible de cometer por accidente.
   Un `CHECK` impide que alguien afloje esa convención sin que la carga falle.
3. **`impactos.magnitud_de_reanalisis`** — la misma marca propagada al catálogo,
   generada de `magnitud_fuente`, para poder partir las filas de calibración de
   las de anticipación con un booleano y no con un `LIKE` sobre texto libre.

## Contrato de la API (verificado el 2026-08-16)

| | |
|---|---|
| Endpoint | `https://archive-api.open-meteo.com/v1/archive` |
| Autenticación | ninguna |
| Rango | 1940-01-01 hasta hoy menos el retraso de publicación |
| Modelos | `era5` (0,25°), `era5_land` (0,1°), `ecmwf_ifs` (9 km), `era5_ensemble`, `cerra`, `best_match` (default) |
| Multipunto | sí, `latitude=-32.9,-33.1&longitude=-60.6,-60.8` |
| Unidades | idénticas a la API de pronóstico: mm, km/h, cm, °C |
| Tope gratuito | 600/min, 5.000/h, 10.000/día, 300.000/mes |
| Peso de una llamada | "more than 10 weather variables or ... more than 2 weeks for a single location are considered multiple API calls" → con 5 variables, **`max(1, días/14)` unidades por celda** |

### El modelo se fija en `era5` a propósito

El default `best_match` **empalma ERA5 con el análisis de IFS** para tapar los
últimos días. Medido sobre la misma celda y el mismo rango, el 2026-08-16:

```
models=best_match  ->  120 de 120 horas con dato (hasta 2026-08-16 23:00)
models=era5        ->    0 de 120 horas con dato
```

y pidiendo `2026-08-01..2026-08-16` con `models=era5`, **el último dato es
2026-08-10 20:00** (5,1 días de retraso real).

Con `best_match` eso no se ve: la respuesta viene llena y nada distingue las
horas reanalizadas de las que no lo son. Serían filas de IFS guardadas bajo
`fuente = 'era5'` —mentira en la columna que decide si la fila sirve para
calibrar— y con un `LAG_PUBLICACION` que no les corresponde, porque IFS llega
en horas. Se fija `models=era5` y las horas que ERA5 todavía no publicó
**faltan**, que es lo correcto. `LAG_PUBLICACION` se redondea a **6 días**
(medidos 5,1) porque `emitido_en` tiene que ser cota *superior*: errar por
exceso descarta alguna fila de más, errar por defecto deja usar información del
futuro, que es el único error que no se detecta mirando el resultado.

La API **no avisa** de ese borde: devuelve el rango pedido lleno de `null`. La
carga cuenta las horas faltantes y las loguea como `WARNING`, para que una
ventana demasiado reciente no termine en "lotes ok=1, 0 filas" leído como éxito.

### Visibilidad: no está, y no se tapa

ERA5 **no publica visibilidad**. El endpoint acepta el parámetro y devuelve 24
nulos de 24. El fenómeno `visibilidad` del catálogo de impactos **no se puede
reconstruir hacia atrás**, y la única fuente de visibilidad observada del país
(`smn-tiepre`) borra su archivo al día siguiente. Ese hueco se declara, no se
rellena con un proxy.

## Volumen y presupuesto

`presupuestar()` calcula esto antes de bajar nada y el CLI lo imprime siempre,
incluido el costo hipotético de la grilla entera — porque el error caro de esta
fuente no es un bug, es pedir 2.145 celdas por un año sin haber hecho la cuenta.

Medido: **402 bytes por fila** en `weather_samples` con índices.

| Alcance | Celdas | Ventana | Filas | Disco | Unidades de cuota |
|---|---|---|---|---|---|
| Lo cargado hoy | 8 | 94 días | 17.448 | ~7 MB | 54 (0,5 % de un día) |
| Celdas con hechos cerrados | 335 | 1 año | 2,93 M | ~1,2 GB | 8.735 (0,9 días) |
| Grilla entera | 2.145 | 94 días | 4,84 M | ~1,9 GB | 14.402 (1,4 días) |
| Grilla entera | 2.145 | 1 año | 18,8 M | ~7,8 GB | 55.930 (5,6 días) |

El cuello de botella es el **disco**, no la cuota.

### Qué celdas baja

Por defecto, **sólo las que le sirven al catálogo para esa ventana**: las que
cubren un tramo tocado por un hecho ya cerrado cuya ventana cae adentro,
ordenadas por cuántos hechos cubren (así `--celdas N` se queda con las que más
rinden). El criterio de localización es copia del de `core/impactos.py`
(geometría a `radio_geom_m`, más km sobre tramos con `km_oficial`): si bajara
clima para un conjunto distinto del que el catálogo consulta, la mitad de los
hechos seguiría saliendo `sin_medicion` y nadie entendería por qué.

`--todas` pide la grilla completa. Es lo que hace falta para la **mitad negativa**
del catálogo —las magnitudes altas donde *no* pasó nada, sin la cual un umbral
no se puede calibrar— y cuesta ~26 veces más.

## Decisiones

**Reusa `weather_samples`, no una tabla nueva.** Mismo criterio que la migración
042 con `smn-tiepre`: es la misma clase de dato (serie horaria de variables
meteorológicas en un punto de la grilla), sobre las mismas celdas, con las
mismas columnas y unidades. La clave única `(fuente, lat_r, lon_r, medido_en,
emitido_en)` ya separa las tres fuentes. Una tabla aparte obligaría a
`core/impactos.py` a consultar dos veces y a unir dos esquemas idénticos.

**No guarda `raw_documents`.** En las fuentes en vivo el crudo es irrecuperable
—el pronóstico de ayer ya no lo sirve nadie— y por eso se guarda siempre. El
reanálisis es lo contrario: es determinista, la misma consulta devuelve el mismo
JSON dentro de cinco años. Guardarlo duplicaría el costo en disco para poder
reconstruir algo que se reconstruye con un GET.

**No es una `FuenteBase` ni entra al runner.** Trae el pasado, que no cambia.
La fila en `sources` existe con `activa = false` y `frecuencia_minutos = 0` para
que aparezca en `sources list` y quede registrado de dónde salieron esas filas.

**Guarda la posición PEDIDA, no la devuelta.** El nodo de grilla de ERA5 está a
hasta ~14 km del centro de la celda; usar el devuelto partiría la serie de la
celda en dos posiciones distintas, que es justo lo que la clave `(lat_r, lon_r)`
no perdona.

**Es idempotente y eso no es casualidad.** `emitido_en` es determinista
(`medido_en + LAG_PUBLICACION`), así que volver a correr la misma carga reescribe
las mismas filas. Si `emitido_en` fuera la hora de la corrida —como en las
fuentes en vivo, donde es lo correcto— cada rescate de la misma ventana crearía
una serie paralela nueva. Verificado: segunda corrida, `nuevas 0`.

**No pisa lo que medimos en vivo.** Si la ventana pedida se superpone con la
primera observación propia, el comando **falla** con el `--hasta` correcto en el
mensaje. `--permitir-solape` lo fuerza. Y donde hubiera solape, `core/impactos.py`
ordena `es_reanalisis` antes que `emitido_en DESC` para que la observación
propia gane igual: el reanálisis lleva 6 días de lag y si no ganaría siempre.

## La otra mitad: por qué las consecuencias NO se reconstruyen

La pregunta obvia es si el Internet Archive permite hacer con los **cortes** lo
que ERA5 hace con el clima. **No.** Medido el 2026-08-16 sobre las cuatro
páginas oficiales que publican estado de rutas:

| Sitio | Capturas 200 / distintas | Rango | Mediana entre capturas | ¿El dato está en el HTML archivado? |
|---|---|---|---|---|
| Vialidad Nacional (`/estado-de-rutas`) | 66 / 66 | 2019–2026, **hueco 2020–2023** | 4,5 d (hueco máx. 1.683 d) | **No.** Cascarón de 1.173 caracteres, 0 patrones `RN/RP + número`, 0 `km`. La tabla la rellena JS desde Google Sheets. |
| Policía Caminera Córdoba | 83 / 56 | 2018–2026 | **25,6 d** | **No.** 0 ocurrencias de "cortad/transitable/intransitable". El estado se pide por **POST** y el div de resultados viene comentado. 0 de 511 URLs archivadas del path son endpoints de datos. |
| Vialidad Buenos Aires | 21 / 19 | 2019–2026 | 27,6 d (hueco 745 d) | **No.** De 2.578 URLs archivadas del dominio, **cero** contienen `estado`, `corte`, `transit`, `alerta`. La página de estado de rutas no existe. |
| FADEEAC | 73 / 70 | 2017–**2023** | 24,6 d | **Sí**, pero es el calendario de **restricciones programadas** a camiones (feriados), no cortes observados. Y la página viva no se archiva desde 2023-01-29. |

El único snapshot con estado real de la red nacional en toda la historia del
Wayback es **un JSON de Google Sheets del 2023-12-09** (15.207 filas, 665
tramos: 658 habilitados, 2 corte total, 2 corte parcial, 2 restringida). Una
foto, dos años y medio antes de que arrancara nuestra serie.

Y aunque el HTML tuviera el dato: una mediana de **25–30 días entre capturas**
contra cortes que duran horas o días es un muestreo dos órdenes de magnitud
demasiado grueso. Se perdería más del 95 % de los eventos y no habría forma de
datar el inicio ni el fin de ninguno.

**La asimetría es estructural y hay que tenerla presente:** las condiciones
tienen reanálisis horario continuo desde 1940; las consecuencias no tienen nada
equivalente. La serie histórica de cortes hay que generarla hacia adelante desde
el propio observatorio.

## Límites

- **No reconstruye consecuencias.** Sólo condiciones. Los `events` del pasado
  anterior al observatorio no existen y esta fuente no los inventa (ver arriba).
- **Sin visibilidad** (ver arriba).
- **ERA5 es 0,25° (~28 km).** Una celda promedia una superficie grande: sirve
  para acumulados y sinópticos, no para una tormenta convectiva de 5 km.
- **No hay solape con la observación propia todavía.** Validar ERA5 contra
  nuestro `open-meteo` observado sobre la misma celda y hora recién va a ser
  posible cuando ERA5 alcance el 2026-08-14, o sea alrededor del 2026-08-20.
