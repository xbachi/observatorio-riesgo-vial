# ¿Acierta el pronóstico? Primera verificación contra instrumento

**Fecha:** 2026-08-21 · **Comando:** `cli.py pronostico-pasado verificar`
**Datos:** 2026-08-10 → 2026-08-21 · **27.680 pares** · **3.460 por anticipo**

---

## Por qué esto y no el backtest

`cli.py backtest correr` se niega a dar un veredicto, y tiene razón:

| bloqueo | estado |
|---|---|
| `historia_insuficiente` | **5,79 días** de historia de amenazas contra 42 requeridos (`amenazas` arranca el 2026-08-15) |
| `completitud_del_corpus_no_afirmada` | nadie firmó que el catálogo de impactos esté completo, así que no se puede distinguir "no pasó" de "no lo registramos" |

Lo primero se resuelve **esperando**: da calculable alrededor del **2026-09-26**.
Lo segundo lo firma una persona (`cli.py completitud afirmar`) y firmarlo en
falso corrompe las seis métricas.

Esta verificación es **la mitad previa** y no depende de ninguno de los dos: si
el pronóstico no sirve, nada de lo que se construya encima puede servir; y si
sirve, el error que quede es del motor. Se puede correr hoy.

**No dice si el motor acierta.** Que llueva 30 mm y que la RN9 quede
intransitable son dos hechos distintos.

---

## El método, en una línea

Se compara el acumulado de 24 h **pronosticado N días antes** contra el
acumulado de 24 h **medido por un pluviómetro del INA** sobre la misma ventana
(09:00 → 09:00 ART).

Contra un **instrumento**, no contra el análisis del propio modelo — eso sería
el modelo calificándose a sí mismo.

---

## Resultado, umbral 10 mm/24 h

**325 casos observados** por encima del umbral (mínimo exigido: 30).

| anticipo | POD | FAR | CSI | sesgo | MAE |
|---|---|---|---|---|---|
| *mejor* | 0,70 | 0,56 | 0,37 | 1,58 | 3,33 mm |
| **1 día** | **0,82** | 0,52 | 0,43 | 1,73 | 3,48 mm |
| **2 días** | **0,74** | 0,49 | 0,43 | 1,43 | 3,25 mm |
| **3 días** | **0,79** | 0,49 | **0,45** | 1,54 | 3,14 mm |
| 4 días | 0,67 | 0,55 | 0,37 | 1,48 | 3,79 mm |
| 5 días | 0,74 | 0,59 | 0,36 | 1,82 | 3,86 mm |
| 6 días | 0,52 | 0,62 | 0,28 | 1,37 | 3,89 mm |
| 7 días | 0,19 | 0,74 | 0,12 | 0,75 | 4,06 mm |

*POD = de lo que pasó, cuánto se avisó · FAR = de lo que se avisó, cuánto no
pasó · CSI = aciertos/(aciertos+fallos+falsas alarmas) · sesgo = avisos/eventos*

### Lo que se puede afirmar

1. **A 1–3 días detecta 3 de cada 4 días de lluvia significativa** (POD 0,74–0,82).
   Eso es destreza real, no ruido: 325 casos.
2. **Uno de cada dos avisos no ocurre** (FAR ≈ 0,50). Es el número que un
   despachador siente, y es alto.
3. **Exagera de forma sistemática**: sesgo 1,4–1,8, o sea avisa entre 40 % y 80 %
   más veces de las que pasa. Falla hacia el lado conservador, que operativamente
   es el lado correcto, pero es lo que produce la mitad de las falsas alarmas.
4. **El horizonte útil termina entre el día 5 y el 6.** A 7 días, POD 0,19 y FAR
   0,74: eso no es un pronóstico, es una moneda sesgada.

---

## Y ahora la parte incómoda: cuanto más grave, peor anda

| umbral | casos | POD 1 d | POD 3 d | FAR 3 d |
|---|---|---|---|---|
| 5 mm | 503 | 0,83 | 0,81 | 0,43 |
| **10 mm** | **325** | **0,82** | **0,79** | **0,49** |
| 20 mm | 189 | 0,54 | 0,69 | 0,53 |
| 30 mm | 105 | 0,41 | 0,58 | 0,56 |

**A 30 mm/24 h, a un día de anticipo, el pronóstico detecta el 41 %.** Y 30 mm es
el orden de magnitud donde una ruta empieza a tener agua sobre la calzada.

Es decir: la destreza cae justo en los eventos que importan. Cualquier promesa
comercial construida sobre el POD de 0,82 estaría vendiendo el número del caso
fácil.

---

## Una anomalía que queda abierta

`mejor` —la mejor estimación disponible para esa hora, que **no es un
pronóstico** sino la vara— sale **peor que el pronóstico de 1 a 3 días**, y la
brecha crece con el umbral:

| umbral | POD *mejor* | POD 3 días |
|---|---|---|
| 10 mm | 0,70 | 0,79 |
| 20 mm | 0,44 | 0,69 |
| 30 mm | **0,23** | **0,58** |

Con 325 casos eso no es ruido. **Hipótesis, no conclusión:** el `best_match` de
Open-Meteo mezcla varios modelos, y promediar modelos **suaviza los extremos** —
lo que bajaría el POD en el umbral alto sin empeorar el MAE (3,33 mm, el mejor de
la tabla). Es consistente con lo medido, pero no está verificado.

**Consecuencia práctica si se confirma:** para decidir en el umbral conviene
mirar un modelo solo o el ensemble (`clima_ensemble`, ECMWF IFS025), no el
blend. El blend es mejor para el valor medio y peor para el extremo, y este
observatorio vive del extremo.

---

## Límites de esta medición, dichos en voz alta

- **Once días.** Es una ventana corta; una temporada distinta puede dar otra
  cosa. No es una calibración, es una primera medición.
- **Sesgo geográfico fuerte.** Hay 21 provincias representadas, pero **175 de
  ~350 estaciones son de Entre Ríos** (red RMET). Los números están dominados
  por el litoral y **no describen la cordillera**, que es donde están los cortes
  por nieve.
- **Error de representatividad.** La estación está a **3,6 km del punto de grilla
  del modelo en promedio** (máximo 14,3 km). Parte del error medido es esa
  distancia y no el pronóstico. El MAE casi no cambia entre anticipos
  (3,14–4,06 mm), lo que sugiere que ese piso pesa bastante.
- **Sólo lluvia.** Nieve y viento tienen umbral oficial del SMN y no se
  verificaron acá.
- **Un solo proveedor.** Es Open-Meteo verificado contra el INA. No dice nada
  sobre el SMN ni sobre ningún otro pronóstico.

---

## Qué hacer con esto

**Se puede afirmar hoy, con evidencia:** el pronóstico de lluvia tiene destreza
real a 1–3 días para eventos moderados, exagera ~50 %, y **pierde la mitad de los
eventos severos**.

**No se puede afirmar todavía:** que el observatorio anticipe cortes de ruta. Eso
lo contesta el backtest y está bloqueado hasta ~26/09 y hasta que alguien firme
la completitud del corpus.

**Lo que este número ya recomienda:**

1. No prometer anticipación más allá de **5 días**.
2. Verificar la hipótesis del blend contra `clima_ensemble`: si se confirma, el
   motor debería leer el ensemble y no el determinista en el umbral.
3. Repetir esta corrida **por región** cuando haya más historia — el promedio
   nacional esconde la cordillera.

## Reproducir

```bash
cd ingest
uv run cli.py pronostico-pasado cargar --desde 2026-08-10 --en-estaciones
uv run cli.py pronostico-pasado verificar --desde 2026-08-10 --umbral 10
uv run cli.py pronostico-pasado verificar --desde 2026-08-10 --umbral 30
```
