# Validación del pronóstico de nivel del INA

Corrido el **2026-08-20** con `uv run cli.py ina validar-pronostico --desde 2026-08-14
--hasta 2026-08-20`. Produce la evidencia con la que se decide si `rio_pronostico.habilitada`
pasa a `true` en `config/reglas_probabilidad.yaml`. Método y sus porqués:
`sources/ina_pronostico/validacion.py`.

## El N va primero

| | |
|---|---|
| Corridas disponibles | **52**, en 6 días (14 al 20/08/2026) |
| Series / estaciones | 16 / 16 |
| Puntos pronosticados | 2.960 |
| — hindcast (`valido_en < emitido_en`) | 420 |
| — todavía en el futuro | 1.534 |
| — huecos de la serie observada | 282 |
| Puntos comparables | **724** |
| Corridas clasificables contra el umbral | **12** de 52 |
| Cruces del umbral efectivamente observados | **3** |

**Doce corridas y tres cruces no calibran nada.** Esto es evidencia mínima para decidir si se
enciende una señal ya escrita, no una calibración. La calibración necesita meses de corridas y
va contra `impactos`, no contra la serie de la propia fuente.

Las otras 40 corridas no entran: 33 porque su tramo verificado dura menos de 24 h y 7 porque la
serie observada tiene demasiados huecos en la parte transcurrida (menos del 80 % de cobertura).
Ninguna se descartó por conveniencia; las dos reglas están en el módulo con su razón.

## Error por horizonte, contra la persistencia

Persistencia = "dentro de N horas el río está donde está ahora", calculada con la última
observación **disponible al momento de emitir**. Todo en cm.

| Horizonte | N | EAM pronóstico | Sesgo | EAM persistencia | Mejora |
|---|---|---|---|---|---|
| 0–24 h | 378 | 21,2 | **+19,9** | 18,2 | **−16,3 %** |
| 24–48 h | 267 | 19,4 | **+18,1** | 37,0 | **+47,6 %** |
| 48–72 h | 71 | 9,5 | **+9,5** | 44,2 | **+78,4 %** |
| >72 h | 8 | 38,0 | +38,0 | 21,1 | −79,9 % (N=8, no se lee) |

Tres lecturas, y la tercera es la que importa:

1. **Donde la señal sirve, gana**. A 24–72 h el pronóstico reduce el error a la mitad o a un
   quinto respecto de suponer que el río se queda quieto. Ése es exactamente el rango donde una
   decisión vial todavía se puede tomar.
2. **A menos de 24 h no aporta**: es un 16 % **peor** que la persistencia. Para las ventanas de
   6, 12 y 24 h del motor, esta señal no agrega información sobre "sigue igual".
3. **El sesgo es sistemático y positivo en todos los bins**: +19,9, +18,1, +9,5, +38,0. El
   pronóstico **sobreestima el nivel**, siempre, nunca lo contrario. Para una señal que se
   consume como "cruza el umbral, sí o no", un sesgo hacia arriba es un sesgo hacia la **falsa
   alarma**. No es un detalle estadístico: es la dirección en la que esta señal va a
   equivocarse.

## Cruce del umbral oficial

Lo que el motor realmente consume no son centímetros sino "cruza alerta, sí/no". Una fila por
corrida y estación, comparando el pico pronosticado contra el pico observado **sobre los mismos
instantes** (las dos series truncadas al tramo ya observado).

| | |
|---|---|
| Aciertos (dijo que cruza y cruzó) | **3** |
| Falsas alarmas (dijo que cruza y no cruzó) | **1** |
| Sorpresas (no lo dijo y cruzó) | **0** |
| Correctos negativos | 8 |
| **Total clasificado** | **12** |

Los cuatro casos con cruce, en crudo:

| Estación | Emitido | Alerta | Pronosticó | Observó | |
|---|---|---|---|---|---|
| Paraná Las Palmas – Zárate | 17/08 18:00 | 200 | 246 | 204 | acierto |
| Paraná Las Palmas – Zárate | 17/08 21:00 | 200 | 249 | 204 | acierto |
| Paraná Las Palmas – Zárate | 18/08 06:00 | 200 | 246 | 204 | acierto |
| San Fernando | 18/08 03:00 | 300 | 307 | 258 | falsa alarma |

Los tres aciertos son la misma crecida de Zárate vista desde tres corridas consecutivas, no
tres eventos independientes. Con eso en mente: **cero sorpresas** es lo mejor que se puede
decir de este lote —cuando el río cruzó, el pronóstico lo había dicho— y la única falsa alarma
es de 49 cm, coherente con el sesgo positivo de la sección anterior.

## Verificación del hindcast

420 de los 2.960 puntos tienen `valido_en` anterior a `emitido_en`: cada corrida trae su propio
pasado reconstruido. **No es un defecto a arreglar.** La consulta del motor
(`_leer_pronostico_nivel_por_tramo`) filtra `valido_en BETWEEN ahora AND hasta`, con `ahora`
como límite inferior, así que esos puntos ya quedan afuera. Queda contado acá para que quien
vea esas filas en la tabla no sospeche una fuga que no existe.

## Un defecto de método que hubo que corregir, y vale registrarlo

La primera versión de esta validación comparaba **el pico pronosticado de toda la ventana**
contra **el pico observado de la parte ya transcurrida**. Eso fabricaba falsas alarmas: la
corrida de Zárate del 19/08 18:00 anuncia 233 cm para dentro de dos días, y contra las pocas
horas ya medidas (119 cm) parecía un error de 114 cm cuando todavía no había pasado nada de lo
anunciado. Con ese error, el resultado daba 3 aciertos y **3** falsas alarmas.

Se compara ventana contra ventana o no se compara. La corrección fue truncar **las dos** series
al tramo efectivamente observado, y exigir que ese tramo dure al menos 24 h. Vale dejarlo
escrito porque el error es fácil de volver a cometer y no se nota: produce un número plausible.

## Veredicto contra la condición de encendido

La condición estaba fijada antes de mirar el resultado (`.plans/latest.md`, paso 2): *el
pronóstico le gana a la persistencia en el bin de 24–72 h, y la contingencia no muestra una
tasa de falsas alarmas mayor a la de aciertos*.

- Le gana a la persistencia a 24–48 h (+47,6 %) y a 48–72 h (+78,4 %). **Cumple.**
- 3 aciertos contra 1 falsa alarma, 0 sorpresas. **Cumple.**

**Se enciende**, con tres advertencias que van al YAML junto al cambio:

1. **N = 12 corridas y 3 cruces.** Esto no es una calibración y los pesos no se tocan.
2. **Sesgo positivo sistemático** (+9 a +20 cm): la señal se va a equivocar hacia la falsa
   alarma, no hacia la sorpresa.
3. **Por debajo de 24 h no aporta** sobre la persistencia. Si alguna vez se calibra por ventana,
   ése es el primer lugar donde mirar.

Se vuelve a correr este comando cuando haya un mes de corridas.

## Consecuencia del sesgo: el tope por banda estrecha

Al encender la señal apareció un caso que la validación no había conectado. El primer y único
caso vivo —Zárate, pico pronosticado 233 cm— cruza **también** el nivel de evacuación, porque
en esa estación la evacuación está en 220 cm: **20 cm por encima de la alerta**. Esa banda es
exactamente del tamaño del sesgo medido arriba (+18 a +20 cm a 0–48 h), así que el error
sistemático de la fuente **alcanza por sí solo** para mover la lectura de "alerta" a
"evacuación", y el peso de 0,35 a 0,50.

No es un caso aislado. De las 16 estaciones con pronóstico:

| Banda alerta→evacuación | Estaciones |
|---|---|
| 20 cm (≤ sesgo) | Zárate, Reconquista |
| 25–40 cm | Paraná-Rosario, Rosario, Paraná, La Paz, Santa Fe |
| ≥ 50 cm | las otras 9 |

Por eso `rio_pronostico.banda_evacuacion_min_cm: 20`: **no se reclama el escalón de evacuación
cuando la banda entre los dos umbrales cabe dentro del error conocido de la fuente**. La señal
no se descarta —sigue emitiendo con el peso de alerta— y el motivo queda escrito en la
evidencia (`evacuacion_topada`, `banda_cm`, `motivo_tope`) para que un backtest no lea un
`cruza_evacuacion` sin explicación. Si la validación se vuelve a correr y el sesgo cambia, este
número se mueve con él: son la misma medición.

### Lo que el tope cuesta, medido

Tres corridas de `amenazas calcular --ventana 72 --dry-run` sobre el mismo snapshot:

| Configuración | INFO | WATCH |
|---|---|---|
| Señal apagada | 10.535 | 37 |
| Encendida **sin** tope (peso 0,50) | 10.522 | **50** |
| Encendida **con** tope (peso 0,35) | 10.535 | 37 |

**Con el tope puesto, la señal recién encendida no cambia ninguna clase en el único caso vivo
disponible.** Los 13 tramos de Zárate que habrían pasado a WATCH se quedan en INFO. La razón es
que el umbral de WATCH es 0,40: un aporte de 0,50 lo cruza solo y uno de 0,35 no.

Eso es una decisión consciente y conservadora, no un defecto — el aporte sigue existiendo,
sigue subiendo la probabilidad del tramo y sigue quedando en la evidencia; lo que no hace es
cruzar un límite de clase por sí solo. Pero conviene tenerlo escrito: **hoy la señal está
encendida y es invisible en el agregado**, y dejará de serlo cuando aparezca un cruce en una
estación de banda holgada, o cuando la corroboración con `rio_umbral` la acompañe.
