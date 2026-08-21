# Fuente `clima_ensemble` — Ensemble ECMWF IFS025 (Open-Meteo)

`GET https://ensemble-api.open-meteo.com/v1/ensemble` · sin credencial ·
cadencia 480 min · cuota `open_meteo` (compartida con `clima`, `inundacion`,
`reanalisis`).

## Qué es, y por qué no es "una fuente más"

Un ensemble son **50 corridas del mismo modelo** con condiciones iniciales apenas
distintas. No dice *"van a caer 30 mm"*: dice *"de 50 futuros posibles, 12 pasan
los 20 mm"*.

Todo el motor produce una **probabilidad**, y hasta hoy esa probabilidad sale de
pesos elegidos por criterio operativo sobre un pronóstico determinista. El propio
JSON de `amenazas` lo confiesa en cada fila: `"peso": "juicio_propio_sin_calibrar"`.

Esto cambia eso **en un punto y sólo en uno**, pero es el que importa: la
probabilidad de que se **supere un umbral meteorológico** deja de ser un número
inventado y pasa a ser una frecuencia contada sobre miembros. Y el umbral con el
que se cuenta es **oficial** (los del SMN, `config/umbrales_smn.yaml`), así que
ninguna de las dos mitades la ponemos nosotros.

## Lo que sigue sin ser

**Probabilidad de que la ruta se corte.** Que llueva más de 20 mm y que la RN9
quede intransitable son dos hechos distintos, y el segundo necesita `impactos`,
no meteorología. Esta fuente acerca la primera mitad y no toca la segunda.

Por eso **no enciende ninguna señal todavía**: encenderla cambia lo que el
tablero dice, y eso se hace con evidencia escrita, como se hizo con
`rio_pronostico` el 2026-08-20 (`docs/validacion_rio_pronostico.md`).

## Por qué ECMWF IFS025

Medido el 2026-08-21 sobre un punto de Santa Fe:

| modelo | miembros | horas |
|---|---|---|
| **`ecmwf_ifs025`** | **50** | **168** |
| `icon_seamless` | 39 | 168 |
| `gfs_seamless` | 30 | 168 |
| `gem_global` | 20 | 168 |
| `bom_access_global_ensemble` | 17 | 168 |

Más miembros y 168 h, que es exactamente la ventana más larga del motor. No se
mezclan modelos en una fila: `modelo` es parte de la clave, así que sumar otro
después es **agregar filas, no migrar**.

## Por qué no corre sobre las 2.163 celdas

La respuesta con 50 miembros, 168 h y una variable pesa **49 kB por punto**.
Sobre la grilla entera son **106 MB de crudo por corrida**, y `raw_documents` no
se borra nunca: **77 GB al año**. Es el mismo motivo por el que `ina_wfs` no pide
la serie embebida en cada corrida.

Pero el recorte no es por recortar: un ensemble **sólo informa donde el
resultado es incierto**. Donde el determinista dice 0 mm, los 50 miembros dicen
0 mm y no hay nada que contar.

Así que corre sobre las celdas que el pronóstico determinista de `clima` marca
con **≥ 1 mm en 72 h**. Medido el 2026-08-21:

| corte | celdas |
|---|---|
| ≥ 0,2 mm / 72 h | 200 |
| **≥ 1 mm / 72 h** | **82** |
| ≥ 5 mm / 72 h | 19 |
| (grilla entera) | 2.163 |

82 celdas son **4 MB por corrida** en vez de 106. En un día de temporal serán
más, que es justo cuando se lo quiere.

`ensemble_clima.umbral_disparo_mm` deja escrito en cada fila qué corte la hizo
entrar, para que **la ausencia sea legible**: una celda sin fila no dice que el
ensemble haya pronosticado seco, dice que **no se le preguntó**.

## La coordenada que vuelve no es la que se pidió

Encontrado la primera vez que corrió (2026-08-21): se pidieron **82** celdas y
volvieron **81** puntos distintos.

La API **no devuelve la coordenada pedida**: devuelve el punto de la grilla **del
modelo** (ECMWF IFS025, 0,25°) que la contiene. Se pidió `-54.775,-68.075` y
respondió `-54.75,-68.0`. Como nuestra grilla es de 0,35°, **dos celdas nuestras
pueden caer en el mismo punto del modelo**: la relación es N a 1.

Eso rompía dos cosas:

1. `umbral_disparo_mm` quedaba **siempre NULL** — el código buscaba el disparo
   por la coordenada de la respuesta y ninguna coincidía. Justo la columna que
   existe para que la ausencia sea legible era la que no se llenaba nunca.
2. No había forma de volver de una fila a la celda que la originó.

Arreglado en la migración 126: se guardan **las dos** coordenadas (`lat`/`lon`
del modelo, `lat_pedida`/`lon_pedida` nuestras) y la correspondencia se hace **por
posición**, que es la única que funciona. Reescribir la coordenada del modelo con
la nuestra sería mentir sobre de dónde sale el número.

Si el número de bloques no coincide con el de pedidos, se pierde la celda de
origen **a propósito**: adivinarla por cercanía sería inventar.

## Tres decisiones que no son obvias

**El miembro de control no entra en la cuenta.** La API devuelve `precipitation`
(sin sufijo) además de `precipitation_memberNN`. El primero es una corrida más
determinista: contarlo junto a los perturbados le daría a ese escenario **el
doble de peso** que a cualquier otro en toda frecuencia que se calcule después.

**Se guardan acumulados, no horas.** 50 miembros × 168 h × N celdas es la misma
explosión por otro lado, y el motor no lee horas: lee acumulados en ventanas
(6/12/24/72/168 h). Se acumula por miembro **antes** de guardar.

**`miembros` se guarda entero, no sólo los percentiles.** Los umbrales del SMN
son regionales y pueden cambiar, y con percentiles **no se puede recalcular** la
frecuencia de excedencia contra un umbral nuevo. Con los 50 números, sí.

Y el percentil se toma **por posición, sin interpolar**: un miembro *es* un
escenario completo y coherente, y promediar dos escenarios da uno que ningún
modelo produjo. Con 50 miembros la diferencia numérica es despreciable; la razón
no es numérica sino de significado.

## Un hueco no es un cero

Un `None` en el medio de la serie de un miembro es un hueco del modelo. Sumarlo
como 0 subestimaría la lluvia de ese miembro y correría la distribución entera
hacia abajo, así que ese miembro **descarta la ventana completa** y se cuenta en
`descartes`.

## Cuota

Cada coordenada cuenta como una llamada. Una corrida son ~82 unidades contra las
**600/min** y 10.000/día del plan gratuito — al lado de las 2.163 de `clima`, es
ruido. Se respeta igual el mismo ritmo por punto que `clima`, porque el tope es
del proveedor y no de la fuente.

Medido en 30 días: **ningún 429 por límite diario ni mensual**. El único fue el
2026-08-16, `Minutely API request limit exceeded`, que es el de 600/min y lo
maneja la espera de 62 s.

## Licencia

Mismo canal y mismo plan que `clima`: el **dato** es CC BY 4.0, pero el **plan
gratuito de Open-Meteo es de uso no comercial por contrato**. En `sources` va
`reuso_comercial = 'prohibido'`, que describe el canal. Ver
`docs/licencias_fuentes.md`.

## Un día sin lluvia no es un fallo

Si ninguna celda supera el corte, la fuente **no pide nada** y la corrida queda
en `ok` con la nota explicándolo. Un error ahí haría que el cortacircuito
(`core/salud_fuentes.py`) pausara la fuente por tener buen tiempo.

## Comandos

```bash
cd ingest
uv run cli.py run --source clima_ensemble [--dry-run]
```
