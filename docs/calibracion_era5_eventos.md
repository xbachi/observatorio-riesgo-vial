# Calibración contra ERA5 — Entregable 3

**ESTADO al 2026-08-25: CORRIDA VÁLIDA, PERO CHICA. No es una calibración de
producción y no se debe usar como tal.**

El piloto del 2026-08-24 se descartó (§1). El 2026-08-25 se encontró la causa
—no era la que este documento suponía— se arreglaron **cuatro defectos en el
código** y se corrió de nuevo. Los resultados de §6 **sí son utilizables como
evidencia**, con la limitación de tamaño que se declara ahí. Lo de abajo se
conserva porque explica por qué no se puede confiar en la corrida anterior.

Una primera corrida piloto (2026-08-24) produjo salida que **no es utilizable** y
cuyas conclusiones estaban mal. Se descartaron. Lo que sigue es qué se intentó,
por qué falló y qué hace falta para una corrida válida.

---

## 1. Por qué se descartó el piloto

Tres defectos, cada uno suficiente por sí solo.

### 1.1 El 81 % de las filas de evento no tiene medición

`data/calibracion/eventos_ventanas.csv` tiene 134 filas. De ellas, **108 tienen
`precip_24h_antes` vacía** (112 en `precip_72h_antes`, 106 en viento y
temperatura). O sea que el análisis corrió sobre ~26 eventos, no sobre 134.

El problema no es la cantidad: es que la tabla de umbrales usa
**`n_eventos = 134`** como denominador. Las 108 filas sin medición entraron como
**falsos negativos**. Eso convierte "no lo medimos" en "el umbral no lo detectó",
que es exactamente la invariante que `core/backtest.py` tiene prohibida: *la
ausencia de una fila de impacto NO es un 0*. Una sensibilidad de 0,134 calculada
así no significa nada.

### 1.2 Los números del documento contradecían los del CSV

El documento descartado publicaba `TP=0` para todos los umbrales. El CSV que
generó la misma corrida dice otra cosa:

| umbral | TP | FN | TN | FP |
|---|---|---|---|---|
| 10 mm | **18** | 116 | 64 | 20 |
| 15 mm | **16** | 118 | 65 | 19 |
| 30 mm | 7 | 127 | 75 | 9 |
| 50 mm | 1 | 133 | 84 | 0 |

Y alrededor de ese `TP=0` inexistente se construyó una explicación —dilución de
señal por tamaño de departamento, fenómenos de mesoescala que ERA5 no resuelve—
que suena razonable y no describe nada de lo que pasó. **Un TP=0 uniforme nunca
es un hallazgo: un umbral de 0 mm captura todo.** Cuando todos los umbrales dan
cero, lo que falló es el join, no el fenómeno.

### 1.3 No se contó la cuota

`ingest/adapters/calibracion_era5.py:95` quedó con un `# TODO: contar en
cuota_diaria`. Las llamadas salieron sin registrarse en `api_call_counters`, así
que el contador de `open_meteo` marca las mismas 6.014 de antes de la corrida y
**no sabemos cuántas se gastaron**. La cuota es compartida con el scheduler en
vivo: un consumo no contabilizado puede dejar sin ingesta a `clima` e
`inundacion` sin que nada avise.

---

## 2. La causa del 81 % faltante — MEDIDA el 2026-08-25

**La hipótesis anterior era falsa y se corrige acá.** Este documento sostenía que
lo más probable era el snapeo de grilla de Open-Meteo, y decía que verificarlo era
lo primero de la próxima corrida. Se verificó, y **no es eso**.

La causa es mucho más simple y está enteramente dentro de
`data/calibracion/eventos_ventanas.csv`: **106 de las 134 filas tienen una fecha
fuera del período de reanálisis que se descargó**. El piloto bajó ERA5 para
**2010-2015** pero seleccionó eventos desde **2005-11-27**.

| Fila | Con medición | Sin medición |
|---|---:|---:|
| Fecha **dentro** de 2010-2015 | **26** | 2 |
| Fecha **fuera** de 2010-2015 | **0** | **106** |

Medido con:

```python
dentro = lambda f: '2010-01-01' <= f <= '2015-12-31'
# 28 filas dentro del periodo -> 26 con medicion (93 %)
# 106 filas fuera del periodo -> 0 con medicion (0 %)
```

**Tres consecuencias, y la primera es buena:**

1. **El método funciona.** Dentro del período descargado la cobertura es del
   **93 %** (26 de 28), no del 19 %. No hay ningún join roto que arreglar.
2. **El defecto 1.1 sigue siendo igual de grave**, pero por otro motivo: esas 106
   filas no son "no lo detectó el umbral" ni "no lo medimos por un bug", son
   **fuera del alcance del experimento** y nunca debieron entrar al denominador.
3. **La corrida válida está más cerca de lo que este documento suponía.** No hace
   falta rediseñar el acoplamiento espacial para destrabarla: hace falta que la
   ventana de eventos y la ventana de descarga sean **la misma**, y declararlo.

⚠️ Esto **no** absuelve al snapeo de grilla: sigue siendo una regla del proyecto
guardar las dos coordenadas y aparear por posición (punto 1 de §3). Lo que se
refuta es que fuera la causa de ESTE 81 %. No se pudo probar sobre el CSV porque
**no guarda ninguna columna de coordenada** — que es, en sí mismo, el
incumplimiento del punto 1.

⚠️ Y **no** absuelve la imprecisión geográfica del corpus (§1 del documento
descartado: 95,2 % de los eventos con precisión de departamento o localidad contra
celdas ERA5 de 28×28 km). Ese defecto es estructural del corpus histórico, es
independiente de éste, y sigue en pie.

---

## 3. Qué necesita una corrida válida

1. **Guardar las DOS coordenadas** —la pedida y la devuelta— y aparear **por
   posición**, nunca por cercanía. Regla del proyecto, no una preferencia.
2. **Contar la cuota de verdad** (`core.cuotas`), consultar antes de cada lote y
   frenar contra el tope.
3. **Una fila sin medición no es un negativo.** Se excluye del denominador y se
   reporta aparte cuántas se excluyeron. Sin esto ninguna métrica significa nada.
4. **Cuota dedicada.** Son 2.834 puntos únicos, una request de serie larga por
   punto. Con el scheduler consumiendo en paralelo hay que correrlo a primera
   hora del día, con el contador diario recién reseteado, y no al final.
5. Las restricciones metodológicas siguen en pie y no se aflojan: corregir el
   sesgo de reporte declarando qué se eligió; **no empalmar A con B/C**
   (`docs/ingesta_eventos_historicos.md` §0.5); **`nivel2_inferido` no calibra**
   (§0.4); reportar el N de cada celda; no interpolar para llenar la tabla; y si
   los umbrales salen flojos, ese es el resultado — pero **flojo por señal débil
   no es lo mismo que vacío por join roto**, y hay que poder distinguirlos.

---

## 4. Qué quedó en el repositorio

| archivo | estado |
|---|---|
| `ingest/adapters/calibracion_era5.py` | andamiaje, **con el TODO de cuota sin resolver**. No correr como está. |
| `ingest/data/calibracion/eventos_ventanas.csv` | 134 filas, 81 % sin medición. Evidencia del fallo, no insumo. |
| `ingest/data/calibracion/controles_dias.csv` | 84 controles. Sin validar. |
| `ingest/data/calibracion/umbrales_candidatos.csv` | inválido: denominador contaminado (§1.1). |
| `docs/calibracion_era5_DESCARTADO_2026-08-24.md` | el documento con los números fabricados, guardado para poder auditar qué se afirmó. |

**Ninguna de esas tablas se usa para nada hasta que se rehaga la corrida.**

---

## 5. Consecuencia para el criterio de aceptación

La pregunta 2 del prompt original — *¿qué llovió en los 3 días previos a cada
evento, y qué llueve normalmente en ese departamento en ese mes?* — **sigue sin
poder contestarse**. Es la única de las cuatro que queda abierta.

---

## 6. Corrida válida del 2026-08-25

### 6.1 Los cuatro defectos que se arreglaron, en `ingest/adapters/calibracion_era5.py`

| # | Qué estaba mal | Efecto |
|---|---|---|
| 1 | La consulta de eventos fijaba `BETWEEN 2005 AND 2015` **a mano** e ignoraba los parámetros `fecha_desde`/`fecha_hasta` que gobiernan la descarga | Es la causa del 81 % faltante (§2). Ahora la ventana es **una sola** y se imprime al arrancar |
| 2 | `evaluar_umbral_candidato` contaba una fila **sin medición** como falso negativo, y un control sin medición como verdadero negativo | Violaba la invariante prohibida del proyecto. Ahora se excluyen del denominador y se publican en `excluidos_*_sin_medicion` |
| 3 | La cuota no se contaba (había un `TODO` en el código) | Open-Meteo tiene tope **diario** y el scheduler gasta de la misma clave. Ahora suma con `core.cuotas.sumar_llamadas` |
| 4 | El CSV no guardaba a qué **variable** pertenecía cada fila, y no se guardaba la coordenada **devuelta** por el modelo | Tres variables mezcladas sin etiqueta; y sin la coordenada devuelta no se puede auditar el snapeo de grilla |

### 6.2 Resultado — ventana 2006-01-01 .. 2009-12-31

Se eligió ese período y no 2010-2015 porque **ahí están los eventos**: 280 contra
61 en el subconjunto calibrable. La elección se declara, como pide §3.5.

**102 eventos · 306 días de control · 10 departamentos · 3 llamadas a la API.**

| Variable | Umbral | Sens. | Espec. | VPP | n eventos | n controles |
|---|---:|---:|---:|---:|---:|---:|
| `precip_72h_antes` | **20 mm** | 0,59 | **0,80** | **0,58** | 94 | 201 |
| `precip_24h_antes` | **25 mm** | 0,62 | 0,76 | 0,47 | 102 | 294 |
| `precip_24h_antes` | 50 mm | 0,42 | 0,87 | 0,54 | 102 | 294 |
| `viento_max_48h` | 40 km/h | **0,02** | 1,00 | — | 102 | 306 |

**Hay separabilidad real en precipitación**, que es lo que el piloto descartado no
podía ver: con el denominador roto, `precip_24h ≥ 10` daba una sensibilidad de
0,134; con el denominador correcto y la ventana alineada da **0,73**.

**En viento no hay ninguna señal** (sensibilidad 0,02 en el mejor umbral). Eso
**no** es un fallo de la corrida: es el hallazgo 3 del documento descartado
—los eventos de "Fenómeno Hidrometeorológico" no correlacionan con las variables
disponibles— y ahora está medido sobre un denominador honesto.

### 6.3 Lo que esto NO autoriza

- **No reemplaza los umbrales del SMN.** Son 102 eventos en 10 departamentos: es
  evidencia de que el método separa, **no** una calibración de producción.
- **La imprecisión geográfica sigue en pie**: 95,2 % de los eventos con precisión
  de centroide de departamento (hasta 100×100 km) contra celdas ERA5 de 28×28 km.
  Todo lo de arriba está medido *a pesar* de ese ruido, no libre de él.
- **`precip_72h` tiene 105 controles excluidos por falta de medición** (de 306).
  Están declarados en el CSV; no se rellenaron ni se interpolaron.
- Sigue sin correrse sobre los 2.834 puntos del corpus completo. Con la API
  multipunto eso ya **no es un problema de cuota** —el piloto entero costó 3
  llamadas— sino de elegir los puntos y declarar el sesgo de reporte.

### 6.4 Cómo reproducirlo

```bash
cd ingest && PYTHONPATH=. uv run python adapters/calibracion_era5.py \
  --desde=2006-01-01 --hasta=2009-12-31
```

Salida en `ingest/data/calibracion/umbrales_candidatos.csv`, con las columnas
`variable`, los denominadores reales y los `excluidos_*_sin_medicion`.
