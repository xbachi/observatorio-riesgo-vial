# ¿Cuánto del LLM de `vialidad_nacional` reemplazan las reglas?

Medición del **2026-08-22** sobre las **1.585 observaciones** que la fuente marcó `extraido_por='llm'`.
La pregunta la abrió el crédito de API agotado: las otras cinco fuentes viales son 100 % reglas y no se
caen cuando falta saldo; ésta es la única que sí.

## Un experimento que salió mal, y por qué queda escrito

El primer intento fue comparar el mismo documento reprocesado con y sin LLM:

```bash
uv run cli.py reprocess --raw-document 40569                       # 40 observaciones
env -u ANTHROPIC_API_KEY uv run cli.py reprocess --raw-document 40569   # 40 observaciones
```

Idéntico — y **la conclusión "el LLM no aporta nada" habría sido falsa**. `env -u ANTHROPIC_API_KEY` no
quita la credencial: `python-dotenv` la carga del `.env` de la raíz, así que las dos corridas tuvieron
LLM. El mensaje `LLM salteado (sin ANTHROPIC_API_KEY)` nunca apareció, y eso era la señal de que el
experimento no estaba probando lo que yo creía.

Queda anotado porque el número que salió era *plausible* y coincidía con lo que yo esperaba encontrar.

## Lo que sí se puede afirmar

### 1. Los km: el LLM aporta **cero**

`fuente.py:766-768` corre **primero** las reglas y sólo cae al LLM si no encuentran nada:

```python
km_desde, km_hasta = kms_en_texto(texto)
if km_desde is None:
    km_desde, km_hasta = extraida.km_desde, extraida.km_hasta
```

De las 1.585 observaciones, **560 tienen km**, y `kms_en_texto` los encuentra **en las 560, con el valor
idéntico**. Cero casos donde el fallback del LLM haya tenido que actuar. La misma estructura vale para
`restriccion_explicita` (`fuente.py:355`), que además encuentra **382** contra las 310 guardadas.

### 2. Las fechas: el LLM aporta **cero**

```sql
count(*) FILTER (WHERE ocurrido_desde IS NOT NULL) → 0 de 1.585
count(*) FILTER (WHERE ocurrido_hasta IS NOT NULL) → 0 de 1.585
```

El prompt pide los ejes temporales y el modelo no los devuelve nunca. Ese pedazo del trabajo no produce
nada, y es candidato a sacarse del prompt para que la llamada sea más barata.

### 3. El sentido: acá el LLM **sí** aporta, y mucho

| | |
|---|---|
| Observaciones con sentido guardado | **805** |
| Que `sentido_en_texto` recupera | **92** (11,4 %) |
| **Aporte exclusivo del LLM** | **713** |

Donde las dos coinciden, coinciden en el valor (92/92). Pero las reglas se pierden **el 88,6 %**.

### 4. Los tramos `HABILITADA` con evento escondido

`fuente.py:442-445`: un tramo declarado `HABILITADA` cuyo texto tiene una "palabra fuerte" se convierte en
observación **sólo si el LLM lo confirma**. No se pudo aislar cuántas de las 1.585 vienen por ahí sin un
experimento con la credencial realmente ausente, que no se hizo. **Queda sin medir**, y por eso no se
cuenta ni a favor ni en contra.

## Conclusión

**No conviene sacar el LLM de esta fuente.** Reemplaza cero en km, cero en fechas y cero en restricciones
—esas tres ya las hacen las reglas y el LLM es un fallback que nunca se dispara— pero **el 88,6 % de los
sentidos se perdería**, más lo que aporte en confirmar tramos `HABILITADA`, que no se midió.

Lo que sí conviene: **dejar el respaldo por suscripción** (`LLM_RESPALDO_SUSCRIPCION=1`,
`core/llm_suscripcion.py`) como puente para el próximo corte de saldo, que es lo que originó todo esto.

> **Actualización 2026-10-15:** la suscripción dejó de ser un puente y pasó a ser el motor POR DEFECTO
> (`LLM_MOTOR=suscripcion`); la API paga sólo corre con `LLM_MOTOR=api`. Ver `core/llm_suscripcion.py`
> y `sources/vialidad_nacional/FUENTE.md`.

Contexto de escala: el gasto real de esta fuente fue **$6,22 en 6 días** (`ingestion_runs.costo_llm_usd`).
El LLM no es el problema de costo que parecía; el problema era no tener puente cuando se corta.


---

## ⚠️ Corrección — la propuesta de sacar los ejes temporales del prompt era MALA

En la primera versión de este documento propuse sacar los ejes temporales de `prompts/extraer_evento.md`,
con el argumento de que devuelven `null` en las 1.585 observaciones de `vialidad_nacional`. **El argumento
era correcto y la conclusión estaba mal**, por dos razones que aparecieron al verificar antes de editar:

**1. El prompt es COMPARTIDO, y la otra fuente sí los usa.** `sources/medios/fuente.py:547` carga el mismo
`extraer_evento`:

| Fuente | Observaciones LLM | Con `ocurrido_desde` | Con `ocurrido_hasta` |
|---|---|---|---|
| `medios` | 136 | **51** (37,5 %) | 2 |
| `vialidad_nacional` | 1.585 | **0** | 0 |

Sacarlos habría roto justo la fuente donde más importan: `medios` reporta hechos de ruta desde noticias, y
la fecha del hecho es lo que sostiene la **métrica de anticipación**, que es lo que el observatorio mide.

**2. El propio prompt los declara centrales.** El encabezado de esa sección dice, textual:
*"## Los tres ejes temporales (lo más importante de este prompt)"*.

La alternativa —un prompt aparte para `vialidad_nacional`— se descarta por la razón de siempre: dos
versiones del mismo prompt divergen y nadie se entera. Y el ahorro sería marginal: el prompt son 6.681
caracteres (~1.670 tokens), por encima del mínimo cacheable, así que su costo de entrada ya viaja con el
descuento de caché.

**Que un campo venga vacío en una fuente no significa que el prompt esté de más: puede significar que ese
texto no tiene fechas.** Que es exactamente el caso — un parte de estado de rutas dice qué pasa ahora, no
desde cuándo.