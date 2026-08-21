# `pronostico_pasado` — qué decía el pronóstico antes

`GET https://previous-runs-api.open-meteo.com/v1/forecast` · sin credencial ·
**no corre en el scheduler** · cuota `open_meteo`.

## El agujero que tapa

`core/backtest.py` puede preguntar si el motor acertó, pero sobre el pasado sólo
puede mirar lo que capturamos **en vivo**. `weather_samples` guarda el pronóstico
con su `emitido_en`, sí — pero sólo desde que la fuente `clima` existe y sólo en
las horas en que el scheduler corrió.

Para todo lo anterior, y para cada hueco, la pregunta *"cuando el motor dijo
WATCH a 24 h, ¿qué decía el pronóstico en ese momento?"* **no tiene respuesta**. Y
sin esa respuesta no se puede separar un error del **motor** de un error del
**pronóstico**, que son dos cosas distintas y se arreglan distinto.

Es el mismo agujero que `event_revisiones` (migración 053) tapó para los eventos:
sin historial de lo que sabíamos, no se puede responder *qué sabía el sistema en
el momento T*, que es la pregunta que define un backtest.

## Qué devuelve

Para cada hora, el valor del mejor pronóstico y además lo que decía la corrida de
hace 1, 2, … 8 días.

Ejemplo real, punto de Santa Fe, **2026-08-18 12:00**:

| | mm |
|---|---|
| mejor estimación | **1,9** |
| corrida de 1 día antes | 0,1 |
| corrida de 2 días antes | 0,0 |
| corrida de 3 días antes | 0,7 |

A 24 h de anticipo el pronóstico **se perdió esa lluvia**. Eso es exactamente lo
que hay que poder medir antes de vender una anticipación.

Y la degradación con el anticipo se ve en cuanto hay datos. Sobre las primeras 20
celdas cargadas (2026-08-14 → 21, acumulado diario contra la mejor estimación):

| anticipo | error medio |
|---|---|
| 1 día | 0,44 mm |
| 2 días | 0,57 mm |
| 3 días | 0,63 mm |
| 4 días | 0,72 mm |
| 5 días | 1,19 mm |
| 6 días | 1,76 mm |

Que la curva crezca es la señal de que las series están bien alineadas: si el
anticipo estuviera corrido, el error no tendría por qué ordenarse.

## Por qué `dias_de_anticipo` y no un `emitido_en`

Sería natural convertirlo a timestamp y meterlo en `weather_samples`, que ya tiene
`emitido_en` y donde predicción y observación conviven. **No se hace**, y la razón
no es de comodidad:

La API publica el anticipo en **días**, no la hora de inicialización de la
corrida. Convertirlo a un `emitido_en` exige **inventar** esa hora. Y `emitido_en`
no es un campo cualquiera acá: es la mitad de la clave de `weather_samples`, el
eje que separa *cuándo pasa* de *cuándo lo supimos*, y el que decide
`es_pronostico`. Meterle una precisión fabricada contamina la tabla que el motor
lee todos los días.

Se guarda la unidad que la fuente publica. Si algún día publica la hora de
inicialización, se agrega una columna; lo que no se puede es deshacer un número
inventado una vez escrito.

`dias_de_anticipo = 0` es la mejor estimación de esa hora — para una hora ya
pasada, prácticamente el análisis. Es la vara contra la que se comparan los otros
ocho, y por eso entra a la misma tabla y no a otra.

## Un hueco no es un cero

`previous_day8` **responde pero viene todo nulo** (medido 2026-08-21: 3.360 huecos
sobre 20 celdas × 168 h, exactamente una serie completa). Escribirlo como 0 diría
que el modelo pronosticó **seco**, que es lo contrario de *no tener archivo*. Los
huecos se cuentan en `descartes` y no se escriben.

Lo mismo si un nivel de anticipo no viene: se cuenta
(`sin_precipitation_previous_dayN`) y se sigue. Que la API no tenga archivo tan
atrás no es un fallo de la corrida.

## `past_days` cuenta desde HOY

No desde `--desde`. Así que la respuesta arrastra todos los días del medio y hay
que recortar por fecha **al parsear**. Recortar ahí y no en el pedido es lo
barato: la llamada cuesta lo mismo y las filas de más sí cuestan.

Y el rango se valida **antes** de pedir: más de 180 días atrás se rechaza con un
mensaje, en vez de dejar que la API recorte en silencio y quede un backfill con
huecos que nadie nota. Para más atrás está ERA5 (`cli.py reanalisis cargar`), que
es **otra cosa**: es lo que pasó, no lo que se pronosticaba.

## La coordenada que vuelve no es la que se pidió

Medido el 2026-08-21: se pidió `-51.6808,-72.0783` (un pluviómetro del INA) y la
API respondió `-51.704746,-72.131165`.

Y **no es una particularidad de este endpoint**: la migración 126 había
encontrado lo mismo en la API de ensemble y se asumió que era propio de esa capa.
No lo es — **todo endpoint de Open-Meteo snapea a la grilla de su modelo**.

La consecuencia fue concreta: la verificación contra pluviómetros unía por
`(lat_r, lon_r)` y daba **cero pares**. No *"el pronóstico no acierta"*, sino
*"no hay con qué compararlo"* — y **un cero por join fallido se ve exactamente
igual que un cero por falta de destreza** en una planilla. Es la peor clase de
error que puede tener una verificación.

Arreglado en la migración 128: se guardan **las dos** coordenadas
(`lat`/`lon` del modelo, `lat_pedida`/`lon_pedida` la nuestra) y la
correspondencia se hace **por posición** en la respuesta, nunca por cercanía:
aparear por distancia sería adivinar, y con estaciones a pocos km adivinaría mal
justo donde más importa.

Tiene un costo que conviene decir: dos estaciones cercanas que caen en la misma
celda del modelo comparten fila, así que la verificación las cuenta **una** vez.
Es lo correcto —el pronóstico es el mismo para las dos y contarlo dos veces
inflaría la muestra sin agregar información— pero significa que
`pares comparables` puede ser menor que la cantidad de estaciones.

## `cli.py pronostico-pasado verificar`

Lo que esta tabla habilita hoy, sin esperar los 42 días de historia del backtest:
comparar el pronóstico contra un **instrumento real**, por día de anticipo.

Contra `weather_samples` de estación (`ina-pluviometro-diario`, `ohmc`), **no**
contra el análisis del propio modelo, que sería el modelo calificándose a sí
mismo. La diaria del INA cierra a las **09:00 ART** y acumula 24 h, así que el
pronóstico se acumula sobre la misma ventana: comparar contra un acumulado de
calendario mezcla dos días distintos y no se nota.

Cuatro métricas, **por anticipo y nunca agregadas**:

| | qué dice |
|---|---|
| **POD** | de lo que pasó, cuánto se había pronosticado |
| **FAR** | de lo que se avisó, cuánto **no** pasó |
| **CSI** | aciertos / (aciertos + fallos + falsas alarmas) |
| **sesgo** | veces que avisó / veces que pasó (>1 exagera) |

El **error medio en mm no alcanza** y por eso no es la métrica principal: casi
todos los días son de 0 mm, así que un modelo que pronostique *"nunca llueve"*
tiene error medio bajísimo y es inútil. Lo que decide un despacho es el
comportamiento **en el umbral**.

`dias_de_anticipo = 0` aparece como `mejor`: **no es un pronóstico**, es la vara.
Su error contra el pluviómetro es el piso de todo lo demás — si la mejor
estimación ya erra, ningún anticipo puede errar menos.

Por debajo de **30 casos observados** por encima del umbral se imprime un aviso:
con menos, POD y FAR son dos o tres episodios y no tasas.

## Y lo que esto NO contesta

Si acierta **el motor**. Que llueva 30 mm y que la RN9 quede intransitable son
dos hechos distintos. Eso lo mide `cli.py backtest correr` y hoy no es
calculable: faltan días de historia de amenazas y nadie firmó completitud del
corpus de impactos.

Esta es la mitad **previa**: si el pronóstico no sirve, nada de lo que se
construya encima puede servir — y si sirve, el error que quede es del motor.

## Por qué no corre en el scheduler

El pasado no cambia: correrlo en cada ciclo sería reescribir lo mismo.

Y el volumen obliga a acotarlo — 2.163 celdas × 180 días × 24 h × 9 anticipos son
**84.000 millones de filas**. Por eso el cargador pide siempre un rango y un
conjunto de celdas, y **por defecto usa las celdas donde de verdad pasó algo en
ese rango**: comparar un pronóstico con la realidad sólo tiene sentido donde hay
realidad registrada.

Medido el 2026-08-21 para `--desde 2026-08-14`: 1.049 celdas con eventos, 1.049
llamadas, hasta 1,8 M de filas. `--dry-run` imprime ese presupuesto sin pedir
nada, y conviene mirarlo antes de un backfill largo.

## Cuota

Una llamada por coordenada; el rango de fechas va en el **mismo** pedido, así que
ampliarlo no cuesta llamadas. Tope de 600/min, mismo ritmo por punto que `clima`.
Al agotar la cuota el backfill **se corta y lo dice** (`AVISO: N celdas quedaron
SIN PEDIR`), con commit por lote: lo que ya bajó no se pierde ni hay que volver a
pedirlo.

## Licencia

Mismo canal y mismo plan que `clima`: el dato es CC BY 4.0, el plan gratuito de
Open-Meteo es de **uso no comercial por contrato**. Ver `docs/licencias_fuentes.md`.

## Comandos

```bash
cd ingest
uv run cli.py pronostico-pasado cargar --desde 2026-08-14 --dry-run   # presupuesto
uv run cli.py pronostico-pasado cargar --desde 2026-08-14 --limite 20
uv run cli.py pronostico-pasado cargar --desde 2026-08-10 --en-estaciones
uv run cli.py pronostico-pasado verificar --desde 2026-08-10 [--umbral 10]
```
