# Calibración contra ERA5 — Entregable 3

**ESTADO: NO HECHO. Este documento existe para que nadie lo dé por hecho.**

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

## 2. La causa más probable del 81 % faltante

**Hipótesis sin verificar** (se escribe como hipótesis a propósito, no está
medida): es el snapeo de grilla de Open-Meteo, que el `CLAUDE.md` ya documenta
para `ensemble_clima`, `pronostico_pasado` y `calidad_aire`.

> Se pide −51,6808 y devuelve −51,7047. Cualquier tabla que guarde sólo la
> coordenada de la respuesta pierde la relación con el punto por el que se
> preguntó, y unir por coordenada da **CERO filas** — que se lee exactamente
> igual que "la señal no acierta".

Es el mismo mecanismo que ya nos costó caro dos veces: en la recuperación de
`nivel2` unir por coordenada a 9 decimales daba 20 coincidencias de 1.010 (2 %) y
a 6 decimales da 853 (84 %). Verificarlo es lo primero de la próxima corrida.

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
