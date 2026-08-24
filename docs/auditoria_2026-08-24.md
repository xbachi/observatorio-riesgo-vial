# Auditoría del trabajo delegado — 2026-08-24

Revisión de todo lo que produjo un modelo o un agente sin que un humano lo mirara
línea por línea. Motivo: se encontró que el extractor `claude-sonnet-4-6` había
deducido datos que el texto no dice, y eso puso bajo sospecha el resto.

**Precisión de alcance.** Lo único que produjo Sonnet son las 92 filas del set
gold. Los subagentes que corrieron en paralelo eran *forks*, que heredan el
modelo del padre (Opus), y al agente de ERA5 no se le pasó override de modelo.
Así que "lo que hizo Sonnet" y "lo que hicieron los agentes" son dos cosas
distintas, y las dos se auditan acá.

Método: contrastar cada campo contra el texto fuente en la base y, donde había
un tercero disponible, contra ese tercero (`red_vial`, 20.345 tramos).

---

## Parte 1 — Set gold de cortes (280 filas)

### 1.1 Lo que los dos extractores hicieron bien

**Cero kilómetros inventados en las 280 filas.** Se verificó que cada
`referencia_km` aparece literalmente en el texto de origen. Era la única
prohibición dura del prompt y la respetaron los dos.

**Cero `referencia_texto` y `desvio_mencionado` sin respaldo.** 223 y 11 valores
respectivamente, todos con sus palabras significativas presentes en la fuente.

### 1.2 Defecto de Sonnet: deduce el prefijo de la ruta

Cuando el parte dice "Ruta 34" sin aclarar si es nacional o provincial, Sonnet
completó `RN 34` o `RP 34` con conocimiento externo. **24 de 64 rutas (37,5 %)**.

Cuatro son errores demostrables, verificados contra `red_vial`:

| fila | Sonnet | provincia | `red_vial` |
|---|---|---|---|
| 1064 | `RN 22` | Jujuy | RN22 no existe en Jujuy (sólo Bs.As., La Pampa, Neuquén, Río Negro) |
| 2158 | `RP 226` | Buenos Aires | RN226 es **nacional**, 62 tramos en Buenos Aires |
| 2209 | `RP 237` | Neuquén | RN237 es **nacional**, 36 tramos en Neuquén |
| 1160 | `RP 144` | Mendoza | RN144 es **nacional**, 14 tramos; San Rafael–Malargüe es su traza |

Tres de los cuatro degradan una nacional a provincial. Importa porque la
jurisdicción decide qué organismo publica el estado de esa ruta.

**Corregido**, y no por convención sino contra la evidencia: si la nacional de
ese número existe en esa provincia según `red_vial`, se escribe `RN` con
`ruta_origen: red_vial`; si no se puede confirmar, se abstiene a `Ruta N` con
`jurisdiccion: desconocida` y `ruta_origen: abstencion`.
Resultado: **262 del texto · 4 de `red_vial` · 14 en abstención**.

### 1.3 Defecto de Sonnet: "limpia" la cita

9 de sus 92 `cita_literal` no eran substring del texto: colapsó espacios dobles,
sacó los separadores `|`, borró cláusulas intermedias y corrigió una errata de la
fuente (`Bloqueode` → `Bloqueo de`). Una cita corregida **no se puede grepear
contra el crudo**, que es para lo único que sirve ese campo.

Corregido: las 9 reemplazadas por el fragmento contiguo real, marcadas
`cita_recortada: true`. **Verificado: las 280 citas son substring exacto.**

### 1.4 Defectos MÍOS, que la misma auditoría encontró

No son menos que los de Sonnet. En un eje fui peor.

**(a) Inferí `nieve` de la geografía y la estación.** 13 filas donde el parte
dice sólo `Otra causa | rutas cortadas | población aislada` y yo escribí
`causa: nieve` porque era Chubut en julio o un paso andino en mayo. El texto no
lo dice en ninguna. Es exactamente el mismo mecanismo que le señalé a Sonnet:
completar un campo desde el contexto en vez de desde la fuente.

**(b) Inferí `estado_final: normalizada` de una duración declarada.** 4 filas
("cortada 3 días", "(4 días)", "por 2hs"). Que el parte sepa cuánto duró no es
que diga que se normalizó. Sonnet tuvo **0** de estos.

**(c) Pegué citas de tramos no contiguos** con `|`, 12 filas. Mismo defecto que
el de Sonnet en 1.3, distinta causa.

Corregido todo: `causa` anulada donde el texto **y** el `nivel1` declarado por la
fuente no la respaldan; `estado_final` revertido a `desconocido`; citas
recortadas al fragmento real.

### 1.5 Un criterio que se afinó durante la auditoría

El primer detector anulaba toda `causa` sin respaldo léxico y marcaba 19 filas.
Estaba mal en dos direcciones:

- Falsos positivos por las abreviaturas de época (`Llu y desb` no matchea
  `lluvia|desborde`) y por acentos (`camión` contra el patrón `camion`).
- **Le faltaba una fuente de evidencia legítima: `nivel1`.** Es la clasificación
  que la propia fuente le puso al evento, no una lectura nuestra. Un evento que
  la fuente clasificó `Incendio` respalda `causa: incendio` sin que haga falta
  que la prosa lo repita. Es la misma distinción que
  `condicion_origen: campo_estructurado` contra `extraccion_texto`.

Con eso, 3 filas se restituyeron y quedaron **16 anuladas: 13 mías y 3 de
Sonnet**.

### 1.6 Estado final

| | |
|---|---|
| filas | 280 |
| citas que son substring exacto de la fuente | 280 / 280 |
| km inventados | 0 |
| `ruta_origen` | texto 262 · `red_vial` 4 · abstención 14 |
| `causa` nula (no determinable) | 26 |
| filas con `nota_auditoria` | 23 |

**Sigue siendo un borrador de gold**, no un gold: falta la validación humana.

---

## Parte 2 — `ingest/adapters/calibracion_era5.py` (agente, 549 líneas)

Nunca se revisó. Está **inutilizable como está** y ya se documentó en
`docs/calibracion_era5_eventos.md`, pero la auditoría del código encontró más de
lo que se sabía.

### 2.1 Ya conocido

- **Línea 95: `# TODO: contar en cuota_diaria`.** Las llamadas salen sin
  registrarse en `api_call_counters`. El contador de `open_meteo` no se movió, y
  la cuota es compartida con el scheduler en vivo: no sabemos cuánto gastó.
- El documento que escribió publicaba `TP=0` cuando su propio CSV decía `TP=18`.

### 2.2 Nuevo, y es la causa de fondo

**(a) El grupo de control está contaminado.** `extraer_grupo_control` promete en
su docstring "mismo mes-año pero **sin evento registrado**" y en el cuerpo sólo
excluye `evento_day`, el día de *ese* evento. Nunca consulta la tabla de eventos.
Un día de "control" puede ser un día en que hubo otro evento en el mismo
departamento. Eso acerca el grupo control al grupo evento y destruye la
separación que se está tratando de medir.

**(b) El control no es una muestra, son los primeros N días del mes.**
`control_dates[:muestreo_dias]` corta la lista en orden de calendario. No hay
aleatorización. En un mes con un evento a fin de mes, el control queda
sistemáticamente en la primera quincena.

**(c) Un dato faltante cuenta como verdadero negativo.** Línea 320:

```python
tn = sum(1 for c in controles if not c.get(variable) or c[variable] < umbral)
```

`not c.get(variable)` es verdadero cuando la medición **no existe**. Sumado a que
`fn = len(eventos) - tp` mete los eventos sin medición como falsos negativos, la
matriz de confusión está contaminada por datos faltantes **en los dos ejes**.
Con el 81 % de las filas de evento sin medición, eso explica los números del
piloto mejor que cualquier hipótesis sobre el clima.

**(d) No guarda la coordenada devuelta.** Sólo manda `latitude`/`longitude` en el
request (líneas 75-76) y descarta las que devuelve Open-Meteo. El apareo por
índice está bien hecho —es lo que manda el `CLAUDE.md`— pero sin la coordenada
devuelta no se puede auditar después en qué celda de grilla cayó cada punto.

**(e) `cliente("era5")` con una clave que no existe** en
`config/politicas_http.yaml`. Sin política propia de reintentos, UA ni intervalo
mínimo.

### 2.3 Qué se hizo

Nada, a propósito. El código queda con sus defectos **enumerados** y el documento
dice "NO HECHO" en la primera línea. Arreglarlo sin poder correrlo (no hay cuota
hoy) produciría un segundo entregable no verificado, que es el problema que esta
auditoría existe para no repetir.

---

## Parte 3 — Lo que NO se auditó

Decirlo importa tanto como lo auditado.

- **`data/corpus/situacion_pc.jsonl`** (76.520 fragmentos). Se verificó el
  conteo por fuente y que no queden fechas nulas. **No** se verificó fragmento
  por fragmento que el texto coincida con `observaciones_historicas`.
- **Las 24.679 filas de `eventos_historicos`**. Se auditaron los agregados
  (conteos, `geo_precision`, match departamental, `merged_from`) pero no la
  consolidación fila por fila.
- **La clasificación semántica de las 280 filas del gold.** Se verificó que cada
  campo esté *respaldado por la fuente*; no que la lectura sea la mejor posible.
  Eso es la validación humana que sigue pendiente.
- **`data/calibracion/*.csv`**: inválidos por la Parte 2, no se auditaron más.

---

## Lo que hay que llevarse de esto

Los tres defectos graves de esta auditoría —el `TP=0` inventado, el dato faltante
contado como negativo, y la `causa` inferida del contexto— **no rompieron nada**.
Los tres terminaron en verde y produjeron números creíbles.

Se encontraron porque un número no cuadraba con otro: `TP=0` contra un CSV que
decía 18, `__sin_clasificar__` con 1.324 filas contra un YAML que decía 43,
`RN 22` en una provincia por la que RN22 no pasa.

Es el mismo patrón que los cuatro bugs del adapter (`itertuples`, la firma
parcial, el `ON CONFLICT` incompleto, el `"w"` del gold): **una lista enumerada a
mano que se desactualiza, y falla sin excepción**. La defensa no es revisar más:
es que haya siempre un segundo número con el cual el primero tenga que cuadrar.
