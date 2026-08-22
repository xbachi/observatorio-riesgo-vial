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
