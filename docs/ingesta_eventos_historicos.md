# Ingesta de las bases históricas de eventos — Entregable 1

Corrida del **2026-08-24**. Todos los números de este documento salieron de una
query contra la base después de la carga; ninguno está estimado.

```bash
uv sync --extra historicos
uv run cli.py departamentos cargar          # 529 polígonos del IGN, primero
uv run cli.py historicos cargar --dir ~/Downloads [--dry-run]
uv run cli.py historicos revision [--motivo M]
```

Decisiones de deduplicación: `docs/dedupe_fuentes.md`. Mapeo de taxonomías:
`ingest/config/taxonomia_historica.yaml`. Esquema: migración 142.

---

## 0. Lo que hay que leer antes de usar estos datos para cualquier cosa

Cinco advertencias. No son notas al pie: cada una invalida un uso concreto.

**0.1 — La ausencia de un evento en estas bases NO significa que no haya
ocurrido.** Son tres registros de protección civil con sesgo de reporte severo y
creciente. Sólo tienen positivos. `observed_negative` no aplica y no se puede
derivar: un departamento-año sin filas es un departamento-año sin *registro*.

**0.2 — Una fila con `condicion_origen = 'extraccion_texto'` nunca cuenta como
negativo observado.** Son **13.242 de 24.679 eventos (53,7 %)**. Su
`tipo_historico` (`agua_sobre_calzada`, `viento_fuerte`, `visibilidad_reducida`)
está condicionado a que detectemos un corte en la prosa, y sobre ~16.500 eventos
hay 283 con corte detectado. Que sólo el 1,7 % de las inundaciones y tormentas
de la Argentina haya cortado una ruta es implausible: ese número mide si el
redactor escribió la palabra, no si la ruta se cortó. En el Brier del backtest
estas filas sólo pueden aportar positivos (misma invariante que
`core/backtest.py` ya tiene: la ausencia de una fila de impacto no es un 0).

**0.3 — `geo_precision` en `localidad` o `departamento` ⇒ no se puede afirmar
nada sobre un tramo de `red_vial`.** Son **23.506 de 24.679 (95,2 %)**. Las
coordenadas de B son centroides de localidad con 7,2 eventos por punto; un radio
de 2.000 m sobre ese centroide agarra cualquier ruta que pase por el pueblo.
Sólo los **1.173 eventos con `punto`** (todos de A) son candidatos a un match
contra `red_vial`, y aun ésos hay que verificarlos uno por uno.

**0.4 — `nivel2_inferido` no se usa para calibrar.** Son 534 eventos con
`nivel2_origen = 'propagacion_localidad'`: se les asignó el subtipo por
propagación desde el KMZ temático, no por declaración de la fuente. Calibrar por
localidad sobre ellos enseña la propagación, no el fenómeno. Además la
recuperación **no es muestra aleatoria**: la fracción sin contraparte va de 0 %
(CABA, Tierra del Fuego) y 2,3 % (Neuquén) a 100 % (Misiones), 58,8 % (Jujuy) y
41,7 % (La Pampa).

**0.5 — La fuente A no se empalma con B/C en ninguna tasa base.** A tiene 1.324
eventos en 2,75 años; B tiene 271 en ese mismo rango. La serie real es
**C (1970 → 2016-01) + A (2016-10 → 2019-07) + un agujero (2019-07 → 2022-11)**.
Tratarlas como una sola serie inventa un pico en 2016 que es cambio de
instrumento, no de clima. Se ve directo en §3.

---

## 1. Por qué esto NO está en `events`

El prompt original pedía normalizar a `observations`/`events`. No se hizo, y la
razón está medida, no argumentada:

- `events` tiene **1.695 filas**. Esto son **32.557**. Lo multiplica por 20.
- **52 lugares** de `ingest/core` y `web/lib` hacen `FROM events` **sin filtrar
  estado**: `stats`, `/cobertura`, el motor de probabilidad, `marcar_vencidos`,
  las alertas. Es el problema de las 970 cáscaras que rompían toda tasa base,
  multiplicado por treinta.
- `tr_events_revision` abriría historial de revisiones para hechos de 1970, y
  `tr_events_match_*` correría el match contra `red_vial` de 32.557 geometrías
  que en el 95,2 % son centroides — un match que no se puede afirmar (§0.3).
- No tienen linaje `sources → ingestion_runs → raw_documents`. No son una fuente
  viva: son tres archivos que alguien mandó una vez.

Es un **corpus de calibración**, mismo criterio que `servicios_emergencia`
(contexto operativo, no entra al motor) y `capas_usuario` (no es evidencia). El
día que uno de estos eventos deba entrar a `events` será por una decisión
explícita, fila por fila.

Verificado después de dos corridas completas: `events` = 1.695,
`observations` = 26.851. Sin cambios.

---

## 2. Conteos

**30.997 observaciones → 24.679 eventos.**

| fuente | filas leídas | colapsadas | observaciones |
|---|---|---|---|
| A | 1.331 | 7 | 1.324 |
| B | 15.174 | 1.147 | 14.027 |
| C | 16.052 | 406 | 15.646 |

### Por `nivel1`

| nivel1 | eventos |
|---|---|
| Inundación | 8.254 |
| Fenómeno Hidrometeorológico | 6.941 |
| Incendio | 6.826 |
| Colapso | 876 |
| Material Peligroso | 715 |
| Sismo | 615 |
| Remoción en Masa | 351 |
| Actividad Volcánica | 55 |
| `__sin_clasificar__` | 43 |
| Sanitario | 3 |

Los 43 `__sin_clasificar__` son las filas de A con `Tipo de Evento` vacío. Tienen
nivel1 propio para que ninguna caiga a un default silencioso.

### Por `tipo_historico`

| tipo | eventos | nota |
|---|---|---|
| `otro` | 8.616 | incendios, sismos, colapsos, material peligroso |
| `agua_sobre_calzada` | 8.254 | **condicionado**, `extraccion_texto` |
| `viento_fuerte` | 4.984 | **condicionado**, `extraccion_texto` |
| `pendiente_clasificacion` | 2.794 | cola de trabajo, no destino final |
| `nieve_hielo` | 21 | **incondicional** (precedente `siname_eventos`) |
| `tornado` | 6 | valor propio, `insuficiente_para_calibrar` |
| `visibilidad_reducida` | 4 | Cenizas Volcánicas, condicionado |

Los 21 `nieve_hielo` son el **único** tipo que estas bases producen sin depender
de la detección de corte en texto: `nevadas` está literal en el
`MAPEO_NIVEL2_TIPO` de `siname_eventos`, donde la nieve sobre la calzada *es* el
efecto vial. Todo el resto de los tipos "útiles" cuelga de §0.2.

Los 2.794 `pendiente_clasificacion` son 1.918 de `fh_sin_subtipo` y 876 de
`colapso_sin_subtipo`. Este último tiene prioridad alta: algunos de esos 876 son
puentes, y un puente caído es el evento vial de mayor impacto que existe.

### Top provincias

Buenos Aires 4.742 · CABA 2.622 · Córdoba 2.335 · Santa Fe 1.778 ·
Mendoza 1.365 · Río Negro 1.191 · Neuquén 1.185 · Chubut 900.

CABA con 2.622 eventos en segundo lugar es un artefacto conocido y no un dato:
son 1.974 eventos apilados en un solo punto (§0.3).

---

## 3. Por quinquenio — el sesgo de reporte, medido

| período | eventos |
|---|---|
| 1970-1974 | 2.711 |
| 1975-1979 | 2.113 |
| 1980-1984 | 2.622 |
| 1985-1989 | 1.728 |
| 1990-1994 | 1.509 |
| 1995-1999 | 1.645 |
| 2000-2004 | 3.524 |
| 2005-2009 | **5.182** |
| 2010-2014 | 1.144 |
| 2015-2019 | 2.412 |
| 2020-2024 | **89** |

De 5.182 a 89 en quince años. **Esto no es variabilidad climática, es cambio en
quién registraba.** Y el repunte de 2015-2019 no es una recuperación: es la
fuente A entrando (§0.5). Cualquier tasa base que cruce esos bordes es inválida.

---

## 4. Geometría y tasa de match

| `geo_precision` | eventos | % |
|---|---|---|
| `localidad` | 14.027 | 56,8 % |
| `departamento` | 9.479 | 38,4 % |
| `punto` | 1.173 | 4,8 % |

**Match contra los 529 polígonos del IGN: 24.557 de 24.679 (99,5 %)** resolvieron
departamento. Los **122 sin resolver** se reportan, no se descartan, y son dos
casos distintos:

- **16 tienen geometría** pero el punto no cae dentro de ningún polígono
  departamental. Son centroides sobre agua o fuera del límite.
- **106 no tienen geometría ni nombre de departamento** utilizable.

**Sin fallback por cercanía**, al revés que `tramo_zona_smn`: darle a un evento
el departamento vecino afirmaría que pasó ahí. La abstención es la falla segura.

---

## 5. Calidad — nada se borra, todo se marca

Flags sobre `observaciones_historicas.calidad`:

| flag | filas |
|---|---|
| `sin_geometria` | 15.798 |
| `sin_codigo` | 3.110 |
| `duplicado_colapsado` | 1.341 |
| `mojibake_reparado` | 499 |
| `sin_clasificacion` | 43 |
| `mojibake_sin_reparar` | 19 |

Los 19 `mojibake_sin_reparar` son la falla segura funcionando: Salliqueló
(Buenos Aires), Gaimán (Chubut) y Maracó (La Pampa) no existen en B con ningún
nombre, así que el comodín no tuvo candidato único y el nombre quedó como vino.
Siguen contando como exclusivos de C, que es lo correcto.

**Cero filas descartadas.** Las 30.997 observaciones están todas en la tabla con
su `raw` original intacto.

---

## 6. Duración — nunca se imputa

De 24.679 eventos, **6.021 (24,4 %) tienen duración**, de los cuales 5.951 con
`duracion_confiable`. **319 quedaron `duracion_censurada`**: superaban el tope de
plausibilidad de su `nivel1` y su duración quedó en `NULL` con la marca puesta.
Son registros que quedaron abiertos en el formulario, no eventos largos (A tiene
valores de 367, 526, 628 y 732 días).

`Duracion` de C no se parsea en absoluto: 63 % en cero y máximo 7.000 días. Es
basura declarada. `FechaFin` tampoco: viene como el entero `0`.

Los topes por `nivel1` (`TOPE_DURACION_DIAS` en el adapter) **no están
calibrados**: son el orden de magnitud por encima del cual una duración deja de
describir el fenómeno y pasa a describir al formulario. Se declaran para poder
discutirlos.

---

## 7. `merged_from` y huella espacial

| fuentes que aportaron | eventos |
|---|---|
| 1 | **22.576 (91,5 %)** |
| 2 | 940 |
| 3 | 447 |
| 4-10 | 616 |
| 11+ | 100 |

**91,5 % de los eventos tiene una sola fila de origen: nadie los corroboró.** Un
`merged_from` de longitud 1 es información, no un hueco, y por eso se escribe
siempre.

Las longitudes altas no son corroboración sino **huella espacial**: son eventos
de C agrupados por `Codigo` que tocaron varios departamentos. **1.502
multi-departamento**, **459 multi-provincia**, máximo **64 departamentos** en un
solo evento.

Recordatorio de `docs/dedupe_fuentes.md` §6: **B y C no son independientes** (99,9 %
de acuerdo en clasificación, mismo vocabulario, mismos nombres de columna). Para
`core/confianza.py` cuentan como **una** fuente, no dos.

---

## 8. Cola de revisión humana

```
gemelo_sin_codigo    450 pares  → 312 filas de C distintas
desfase_temporal      38 pares  →  33 casos únicos
nivel2_ambiguo        35 localidades
```

**Cuidado con la unidad de conteo**: `gemelo_sin_codigo` son pares (fila-sin-código,
fila-con-código) y una fila sin código puede tener dos gemelos.

Estos 312 y 33 son **menos** que los 366 y 34 del Entregable 0, y no es una
contradicción: la cola se calcula **después** de colapsar duplicados, así que las
filas que resultaron copias exactas ya no generan gemelo. Los 366/34 son el
diagnóstico sobre los archivos crudos; los 312/33 son el trabajo que queda.

Nada de esto se resuelve automáticamente. Una fusión falsa borra un evento en
silencio y para siempre; una separación falsa deja un duplicado visible.

---

## 9. Criterios de aceptación

**1. ¿Cuántas veces se registró inundación en el departamento X en los últimos 25
años, y en qué meses?** — contestable:

```sql
SELECT extract(month FROM ocurrido_desde)::int AS mes, count(*)
FROM eventos_historicos
WHERE nivel1 = 'Inundación' AND departamento = 'ROSARIO'
  AND ocurrido_desde >= now() - interval '25 years'
GROUP BY 1 ORDER BY 1;
```
Con la advertencia de §0.5 pegada: 25 años cruza el borde C→A.

**2. ¿Qué llovió en los 3 días previos, y qué llueve normalmente?** —
**NO CONTESTABLE**. El Entregable 3 no está hecho: la corrida piloto produjo
salida inválida y se descartó. Ver `docs/calibracion_era5_eventos.md`, que
explica los tres defectos y qué necesita una corrida válida.

**3. ¿Cuáles mencionan corte de ruta, con qué ruta, causa y desvío?** —
contestable. `data/eval/cortes_gold.jsonl` tiene los **280 de 280** candidatos
(A 33, B 247), sin duplicados y sin faltantes. 170 con número de ruta, 270 con
causa, 13 con kilómetro explícito (el resto no lo dice y **no se infiere**).

Reparto de causa: crecida 91, nieve 74, anegamiento 56, otro 27, derrumbe 11,
incendio 6, alud 3, estructural 2, sin determinar 10.

⚠ El set tiene **dos extractores**, declarado por fila en el campo `extractor`:
92 por API con Sonnet y 188 en sesión con Opus, porque la corrida por API se
cortó al agotarse el crédito. El corte entre extractores está correlacionado con
el corte entre épocas. Ver `data/eval/LEEME.md`: hasta que no se valide a mano,
es un **borrador de gold**, no un gold.

**4. ¿Qué `nivel2` corresponde a cada tipo, y de qué fuentes se fusionó cada
evento?** — contestable:

```sql
SELECT nivel1, nivel2, tipo_historico, condicion FROM taxonomia_nivel2 ORDER BY 1, 2;

SELECT clave_estable, jsonb_array_length(merged_from) AS n_filas, merged_from
FROM eventos_historicos WHERE n_provincias > 1 ORDER BY n_filas DESC LIMIT 10;
```

---

## 10. Un bug que se encontró tarde y por qué importa

La primera carga metió los 1.324 eventos de la fuente A con
`nivel1 = '__sin_clasificar__'`, sin fecha y sin localidad. Causa:
`pandas.itertuples()` **renombra toda columna cuyo nombre no sea un identificador
válido de Python** — `Tipo de Evento` → `_1`, `F. Inicio` → `_10`,
`Localidad/Lugar` → `_5` — así que `d.get("Tipo de Evento")` devolvía `None` y
toda la fuente caía al default.

Lo que lo delató no fue una excepción: fue que `__sin_clasificar__` tenía 1.324
eventos cuando el YAML dice que son 43. **La carga terminó en verde.**

Dos cosas que sobreviven al arreglo:

1. El mecanismo es una **clase**, no un caso. Se barrieron los tres lectores más
   el constructor del mapa de nivel2: cinco usos de `itertuples`, todos
   reemplazados por `to_dict("records")`, que conserva el nombre original — que
   además es el que se guarda en `raw`. Quedan **cero** en el adapter.
2. Sólo se rompieron las columnas con espacios, puntos o barras. `Situación`
   sobrevivió porque la tilde **sí** es carácter válido de identificador en
   Python 3. Por eso el texto libre de A estaba bien y los metadatos no: el bug
   era parcial, que es la peor forma de fallar.
