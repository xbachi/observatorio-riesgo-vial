# Patrones de hechos pasados — crecida, 2026-08-22

Primer estudio retrospectivo del observatorio. Contesta: **cuando un organismo
oficial reportó una crecida sobre la ruta, ¿dónde estaba el río?**

Todo lo de acá se produce con `uv run cli.py patrones --desde 2023-09-01`. Regla
del proyecto: ningún número sin el comando que lo produjo.

---

## Por qué esto se puede hacer hoy y el backtest no

El backtest evalúa al **motor**, así que necesita historia de `amenazas` — y hay
**6,9 días** (2026-08-15 → hoy). Está bloqueado por calendario.

Esto no evalúa al motor: **estudia el fenómeno**. Le alcanza con la historia del
**instrumento**, y ahí hay:

```
SELECT min(medido_en), count(*) FROM niveles_rio WHERE es_historico;
  1996-01-01 · 711.583 filas · 398 estaciones
```

Treinta años. Por eso la pregunta *«¿podemos mirar el pasado en vez de esperar
al futuro?»* saltea el bloqueo entero.

## El corpus, y el filtro que lo tapaba

Los casos son `impactos` con `origen='parte_oficial'`: partes de organismos
oficiales importados del formulario histórico SINAME.

Hasta hoy ese importador arrastraba un filtro que la fuente en vivo ya había
abandonado (`nivel1 = 'Transporte' OR danio_transporte IS NOT NULL`), y por eso
traía **92 hechos que eran mayormente choques y cero inundaciones**. Corregido
(commit `d016507`), el mismo período de 36 meses da **738 hechos**, de los cuales
**160 son crecidas** (416 filas sobre 282 tramos).

---

## El resultado

```
crecida · 2023-09-01 .. 2026-08-22 · estación a 25000 m
hechos: 416 | con estación cerca: 310 | CON LECTURA EN LA FECHA: 120 (en 26 estaciones)

  umbral     casos  observado  por azar   veces
  >= p99        35      29.2%      1.0%   29.2x
  >= p95        72      60.0%      5.0%   12.0x
  >= p90        79      65.8%     10.0%    6.6x
  >= p50        98      81.7%     50.0%    1.6x
```

**Cuando un parte oficial declara crecida sobre la ruta, el río está sobre su
propio percentil 95 el 60 % de las veces — doce veces más seguido de lo que
saldría por azar. Sobre el percentil 99, veintinueve veces más.**

### Por qué el control es exacto y no hubo que inventarlo

Mirar sólo los casos diría *«cuando hubo crecida el río estaba a 4 metros»*, que
**no** es lo mismo que *«cuando el río está a 4 metros hay crecida»*. Para lo
segundo hacen falta las veces que estuvo a 4 metros y no pasó nada. Es la misma
trampa que bloquea el Brier (*la ausencia de un impacto no es un 0*).

Acá el control sale gratis y es exacto: se compara contra los **percentiles de
esa misma estación sobre toda su historia**. Un percentil tiene tasa base
conocida por definición — el 5 % de los días de cualquier estación está sobre su
propio p95 — así que no hubo que elegir un grupo de control ni inventar un
umbral. Si los casos no se distinguieran del azar, el 5 % caería sobre p95. Cae
el 60 %.

### El corte que confirma que no es un artefacto del método

```
  Crecida Fluvial      n= 111 est= 24 sobre p95=  70 (63.1%) bajo la mediana=16
  Urbana               n=   9 est=  3 sobre p95=   2 (22.2%) bajo la mediana=6
```

**La inundación urbana no aparece en el limnímetro, y tiene que ser así:** es
lluvia local desbordando el desagüe, no el río subiendo. Seis de sus nueve casos
tienen el río **bajo la mediana**.

Eso es lo que hace creíble el número de arriba. Un artefacto del método —un
error de apareo espacial, un sesgo temporal— afectaría a los dos grupos por
igual. Que el grupo donde la física dice que el río NO debería estar alto sea
justamente el que no lo está, es la prueba de que se está midiendo el fenómeno y
no el procedimiento.

---

## Anticipación: ¿el río avisa antes?

Es la pregunta que convierte un patrón en algo servible. Si el río cruza el
umbral **antes** del reporte, hay margen; si cruza después, sólo confirma.

**Primer intento, y estaba mal.** Medí «primer cruce de p95 dentro de los 20
días previos» y dio *mediana 119 h ≈ 5 días de anticipación*. Al repetirlo con
60 días, la mediana saltó a 313 h y el p75 de 395 a 950. **El número era un
artefacto de mi propia ventana de búsqueda**: el río está sobre p95 semanas
seguidas, así que «el primer cruce» retrocede tanto como uno lo deje. No estaba
midiendo anticipación sino cuándo había empezado la creciente.

Rehecho sobre el **último cruce de abajo hacia arriba** antes del reporte:

| ventana de búsqueda | n | p10 | p25 | mediana | p75 | ≥ 24 h |
|---|---|---|---|---|---|---|
| 20 días | 51 | **26,7 h** | 42,4 h | 82,8 h | 242,5 h | 47 (92 %) |
| 60 días | 63 | **26,7 h** | 54,0 h | 140,4 h | 407,6 h | 59 (94 %) |

La mediana y el p75 **siguen moviéndose con la ventana**: hay casos donde el río
cruzó una vez y se quedó arriba todo el período, así que la cola sigue
censurada. **No se publican.**

Lo que **sí** es estable en las dos mediciones, y es la conclusión:

> **Cuando hay un cruce identificable, ocurre al menos ~27 horas antes del
> reporte en 9 de cada 10 casos** (p10 = 26,7 h, idéntico con las dos ventanas).

Un día de margen, no cinco. Es menos vistoso y es el que se puede defender.

## Dónde y cuándo

```
río                casos  estaciones        mes  casos
PARANAMED             23      6              03     97   <- 31 % del total
PARANAINF             12      2              06     42
Arroyo Las Piedras     6      1              05     38
SALADOSANTAFE          4      1              11     36
San Francisco          4      1              10     29
IGUAZU                 3      1              08      3   <- casi nada
```

El sistema del **Paraná concentra la mayoría** de los casos con río
identificado, y **marzo concentra el 31 %** de los hechos, contra casi cero en
agosto-septiembre. Las dos cosas acotan dónde y cuándo esto sirve: no es un
patrón nacional, es del litoral y del otoño.

## El backfill de ERA5, y las dos cosas que lo bloqueaban

**De dónde sale la lluvia del pasado.** `weather_samples` tiene 7 filas
anteriores a 2026, así que la lluvia vieja no está en la base. Sale del archivo
de reanálisis **ERA5 de ECMWF, vía Open-Meteo** (gratis, 0,25° ≈ 28 km, 6 días
de retraso de publicación), con `cli.py reanalisis cargar --desde --hasta
--celdas N`, que prioriza las celdas que cubren más hechos.

No se pedía la grilla entera y por eso es barato: **60 celdas × 365 días = 1.564
unidades de cuota** contra **55.923 de las 2.145 celdas** (5,6 días del tope
diario). Un factor de 36.

Dos bloqueos, los dos arreglados acá:

1. **La guarda de solapamiento era global y miraba filas que no son de la
   grilla.** `primera_observacion_viva` hacía `min(medido_en)` sobre
   `weather_samples` entera. `weather_samples` guarda dos cosas distintas: las
   celdas de la grilla (`celda_id` puesto) y las estaciones de superficie
   (`celda_id` en NULL). El borde lo fijaban **7 filas sueltas de estaciones
   `ohmc`, una de 2019-03-07**, y eso bloqueaba la reconstrucción de siete años
   sobre las 2.163 celdas. Ahora mira sólo filas de grilla y **sólo las celdas
   que se van a escribir**.
2. **El selector de celdas era ciego al corpus histórico.** Buscaba en `events`,
   que arranca en 2026-05, así que pedir marzo de 2025 daba «0 celdas objetivo».
   Ahora también mira `impactos` con `origen='parte_oficial'`, que ya traen
   `tramo_id` resuelto.

Cargado: **525.600 filas de ERA5 para 2025** en 60 celdas.

## Lluvia: hay señal, y es la mitad de fuerte que la del río

Mismo caso-control, con el acumulado de 24 h de la celda contra todas las
ventanas de 24 h de esa misma celda en 2025. **102 hechos en 46 celdas.**

| | crecida (río, 30 años) | lluvia (ERA5, 1 año) |
|---|---|---|
| n | 120 casos / 26 estaciones | 102 hechos / 46 celdas |
| ≥ p95 | **60,0 % → 12,0×** | 30,4 % → 6,1× |
| ≥ p99 | **29,2 % → 29,2×** | 13,7 % → 13,7× |

**El río es aproximadamente el doble de indicativo que la lluvia local**, y tiene
sentido físico: el río integra toda la cuenca durante días, mientras que la
lluvia de una celda de 28 km es local y ruidosa. Para anticipar un hecho vial por
agua, el limnímetro rinde más que el pluviómetro.

## ⚠️ El mapeo `Tormenta Severa → lluvia` probablemente esté mal

La mediana de lluvia acumulada en los casos es **6,8 mm/24 h**, que es poca agua
para una «tormenta severa». Eso llevó a medir los MISMOS 102 hechos contra la
ráfaga:

| variable medida | ≥ p95 | ≥ p99 |
|---|---|---|
| lluvia | 30,4 % → 6,1× | 13,7 % → 13,7× |
| **ráfaga** | **46,1 % → 9,2×** | **24,5 % → 24,5×** |

**El viento aparea mejor que la lluvia**, y es una corrección a una decisión
tomada esta misma mañana por intuición: `Tormenta Severa → lluvia`. Una tormenta
que afecta una ruta lo hace sobre todo por viento —árboles y postes caídos,
vuelcos— y no por milímetros acumulados.

**No se cambió el mapeo todavía, y el motivo importa:** hay una explicación
alternativa que no se puede descartar con estos datos. ERA5 a 0,25° promedia
sobre 28 km, y **una celda convectiva de tormenta mide ~5 km**: el reanálisis
subestima sistemáticamente los picos de lluvia convectiva mucho más de lo que
suaviza las ráfagas. O sea que parte de la ventaja del viento puede ser
**instrumental y no física**. Distinguirlas necesita comparar contra
pluviómetros reales, no contra reanálisis. Queda como decisión abierta.

## Lo que este resultado NO dice

- **No dice que la crecida haya cortado la ruta.** El parte declara la causa;
  acá sólo se midió si el instrumento la respalda. Es correlación entre lo que
  el organismo reportó y lo que el limnímetro registró.
- **No son 120 observaciones independientes.** Son **26 estaciones**, 4,6 casos
  por estación. La tasa no se puede leer con la confianza de n=120. El módulo
  bloquea por `concentrado_en_pocas_estaciones` arriba de 20 casos por estación;
  este caso pasa, pero por poco margen conceptual.
- **Se perdieron 296 de los 416 casos**, y en dos escalones que son problemas
  distintos: 106 no tienen estación a 25 km (hueco **espacial**, se arregla con
  más estaciones o más radio) y 190 la tienen pero sin dato ese día (hueco
  **temporal**, se arregla con más serie). El vocabulario de motivos los
  distingue a propósito: no medimos **no es** no pasó.
- **La estación es la más cercana, no la de aguas arriba.** No hay topología de
  red hidrográfica cargada. Para un río grande la más cercana puede no ser la que
  gobierna ese tramo. Es una limitación real.
- **No hay modelo.** Se contó y se comparó contra una tasa base conocida. Con
  120 casos sobre 26 estaciones no se ajusta nada.

## Lo que falta para la mitad que no se midió

- **Lluvia previa**: `weather_samples` tiene **7 filas** anteriores a 2026, así
  que la lluvia del pasado no está. La vía es ERA5 (`cli.py reanalisis cargar`),
  dirigido a la ventana y celda de cada caso — no a la grilla entera, que cuesta
  ~5,6 días de cuota.
- **Los otros fenómenos**: el corpus ya tiene 379 hechos de `lluvia`, 72 de
  `rafaga` y 34 de `nieve` esperando el mismo tratamiento. `lluvia` es el más
  numeroso y el que más depende de ERA5.
- **Agua antecedente**: `condicion_antecedente` (API + humedad de suelo) arranca
  el 2026-08-15 y no es retroactiva; habría que recalcularla desde ERA5.
