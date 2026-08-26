# Próximos pasos — handoff del 2026-08-19

Sesión cerrada con todo mergeado a `main`. Lo que sigue abierto está en §5, §6 y
en el orden sugerido del final; lo marcado ✅ no hay que rehacerlo.

Dos cosas que se creían y resultaron falsas al medirlas, por si vuelven a
aparecer: el merge **sí** tenía overlap (§2) y las reaperturas de eventos **no**
eran flapping (§4).

---

## 0. Estado del repo AHORA

**Todo cerrado y en `main`.** No queda nada sin commitear de esta sesión.

```
main  ac7c688   ← las dos ramas mergeadas, 23 commits
```

Verificado sobre `main` **después** del merge: 2.123 tests en verde, build de web
limpio, gate completo con las 6 pantallas en 200, migraciones al día (última: 102).

Sistema operativo al cerrar: Postgres 17 arriba, scheduler supervisado corriendo,
17 corridas OK sin errores en 30 min, ninguna fuente pausada, 13 GB de disco.

---

## 1. El incidente: una query mía tildó la máquina

**Qué pasó.** A las 08:44 un agente exploratorio (el de cruces ruta–cauce) corrió
esto y se comió la RAM de la máquina entera:

```sql
WITH cursos AS (SELECT * FROM (VALUES ($1,$2,$3),...) AS t(fna,gna,gj))  -- 2.916 ríos, GeoJSON inline
SELECT count(*) FROM cursos c
  JOIN red_vial r ON ST_Intersects(r.geom::geometry, ST_GeomFromGeoJSON(c.gj))
```

Dos defectos, y los dos importan como regla general:

1. **`r.geom::geometry` anula el índice GiST** de `red_vial`. Sin índice no hay
   filtro previo: producto cartesiano de 2.916 × 20.345 = **59,3 M** de
   comparaciones geométricas.
2. **`ST_GeomFromGeoJSON(c.gj)` re-parsea** el GeoJSON en cada una de esas 59 M.

Postgres lo paralelizó en 1 líder + 2 workers, cada uno materializando la CTE:
**3 procesos de ~15 GB**, 761.520 pageouts, swap masivo. La query tenía 8.748
parámetros y 115 KB de texto.

**Daño.** Postgres cayó 08:38; el scheduler quedó **44 min** sin correr. La base
quedó **íntegra** (último crudo 08:17, sin pérdida). Hubo un segundo crash
distinto el 18/08 19:41 (`checkpointer terminated by signal 6`) que fue por el
disco lleno, no por esto.

**Ya restaurado**: Postgres 17 arriba, scheduler supervisado corriendo, 13 GB de
disco libres. La config de Postgres **no** tuvo nada que ver
(`shared_buffers = 128MB`, el default).

**La regla que sale de acá**, y que hay que respetar en cualquier cruce
geométrico contra `red_vial`:

- `ST_DWithin` sobre `geography`, **sin cast** sobre `geom`.
- Las geometrías de entrada van en **tabla temporal con índice**, nunca inline
  en un `VALUES`.
- Esto no es teoría: es exactamente el patrón que ya usan los triggers de
  `evento_tramo` (migración 074) y por eso `/cobertura` bajó de 41 s a instantáneo.

**Las tres guardas quedaron aplicadas y verificadas** (commit `b514215`):

1. `tests/test_join_red_vial_sin_indice.py` detecta la forma en el **código**,
   antes de que llegue a ejecutarse. No prohíbe `::geometry` en general —el repo
   lo usa bien en varios lados— sino `red_vial` como target de un JOIN cuya
   condición castea su propio `geom`. Deja pasar a propósito el caso legítimo de
   `sources/red_vial/provincias.py` (migración 096), donde `red_vial` entra por
   PK y el cast va contra `provincias_partes`, que tiene su propio GiST y está
   subdividido. Hay un test dedicado que fija esa distinción.
2. `statement_timeout = 30s` como default de la base (**migración 102**, con
   `format`/`current_database()` para que sirva igual en Supabase). Verificado de
   las dos puntas: el antipatrón con 400 geometrías **se corta a los 30 s
   exactos**, y `amenazas calcular` entra en **17,9 s** sobre 9.944 amenazas.
3. La regla escrita en `CLAUDE.md` (Convenciones).

Mediciones que respaldan el umbral: `amenazas calcular` 16–18 s · `cobertura`
21–33 s · `backtest correr` 4,9–7,6 s. La **única** operación legítima que no
entra es `probabilidad.reconstruir_match`, que sube su propio límite con
`SET LOCAL statement_timeout = '10min'` — local a la transacción a propósito,
para no dejar una conexión entera sin tope.

⚠️ **Hallazgo lateral que conviene no perder**: `reconstruir_match` pasó de los
"~15 s sobre 471 eventos" que decía su docstring a **163 s (2 min 43 s)**, con
878 eventos y 9.388 observaciones contra 20.345 tramos. Creció **10×** porque
escala con las **tres** tablas, no sólo con eventos. Los 10 min de margen hoy
sobran, pero no son infinitos: remedir la próxima vez que se toque el radio o se
recargue `red_vial`.

No se instaló `pg_stat_statements` (a propósito): no hay telemetría histórica de
queries lentas más allá de lo medido en vivo ese día.

---

## 1bis. Lo que la guarda destapó: `/cobertura` tardaba 38 s, no 21

El `statement_timeout = 30s` cortó `/cobertura` en el gate post-merge, y al
investigarlo resultó que **la guarda hizo exactamente su trabajo**: no estaba mal
calibrada, expuso una consulta genuinamente patológica que llevaba días
degradándose en silencio.

Lo medido, contra lo que se creía:

| | creído | real |
|---|---:|---:|
| tiempo de `/cobertura` | 21–23 s (comentario en `release-check.sh`) | **38,6–38,9 s** |

**Causa 1** — el CTE `con_clima` dentro de la vista `cobertura_red` hace
`ST_DWithin(rv.geom, p.geom, 30000)` contra `puntos_clima`. El planificador
**estima 7 filas** cuando en la práctica matchean **20.282 de 20.345** tramos:
subestimación de **~2.900×**. Con eso arma un *nested loop* contra `red_vial`,
**~412 M de comparaciones** descartadas. Es el estimador de selectividad de
PostGIS para `ST_DWithin` dentro de un `EXISTS`, que es conocidamente malo —
`ANALYZE` sobre las dos tablas (que **nunca se habían analizado**) no lo corrige.

**Causa 2** — `amenaza_evidencia` creció desde las ~640k filas del comentario
original y su consulta hacía ~1,46 M de *heap fetches* en mal orden.

**Arreglo**: `SET LOCAL enable_nestloop = off` y `SET LOCAL enable_mergejoin =
off` en sus transacciones respectivas (más `statement_timeout = '45s'` de
colchón), scoped a la transacción, nunca a la conexión. **7,2–8,0 s**
reproducibles, sin cambiar una sola fila del resultado.

**La lección que conviene no perder**: un `statement_timeout` no es sólo una
red de seguridad, es un **detector**. Sin él, esa pantalla iba a seguir en 38 s
y empeorando, y nadie se enteraba. Por eso la 103 (`log_min_duration_statement =
10s`) importa tanto como la 102: `-1` significaba que el sistema sólo podía
avisar de una query lenta **cuando ya fallaba**.

⚠️ Quedan queries en la franja 10–20 s (medidas con el log nuevo: el `DISTINCT
ON` sobre `amenazas` en 16,5 s, el agregado por ruta de `cobertura_red` en
11,4 s). Ninguna falla hoy, pero están a un crecimiento de distancia. Ahora se
ven, que es lo que antes no pasaba.

---

## 2. El merge: CERRADO ✅

`main` absorbió las dos ramas, **23 commits, 196 archivos, 22.184 líneas**:

- `30809f4` — merge de `motor-de-probabilidad` (12 commits)
- `ac7c688` — merge de `ui-ux` (9 commits)

**Corrección respecto de lo que se creía**: sí había overlap, en 5 archivos
(`ingest/cli.py`, `ops/release-check.sh`, `docs/independencia_siname.md` y dos
salidas). El "cero overlap" era falso. Pero **no conflictuaron**: verificado con
`git merge-tree --write-tree` antes de mergear, y confirmado al mergear.

Verificado **después** del merge, no antes: 2.123 tests en verde sobre `main`,
build de web limpio, gate completo con las 6 pantallas en 200. Importaba correrlo
después porque `main` combina dos ramas que nunca se habían probado juntas.

⚠️ **El smoke del gate necesita un truco en esta máquina**: el puerto 3000 lo
ocupa otro proyecto (`~/sevenweb/kimitest`), así que el gate se saltea el smoke y
avisa "esto NO alcanza para pushear". Se resuelve levantando este proyecto en
otro puerto y apuntando el gate ahí:
```bash
cd web && PORT=3001 pnpm start &
URL_WEB=http://localhost:3001 ./ops/release-check.sh
```

---

## 3. SEGEMAR: CERRADO ✅

Commiteado en `4a05e9f`. Era el punto más urgente porque la base y el repo no
coincidían: la migración 101 había corrido (19/08 08:20) y las tablas tenían
datos, pero el código estaba sin commitear — quien clonara el repo no podía
reproducir esa base.

Contenido: **1.457** peligros del WFS público de SEGEMAR (956 inundaciones, 321
movimientos de ladera, 96 sísmicos, 84 de erosión) tocando **2.348 tramos** de
`red_vial`. 21 tests verdes, `cli.py peligros cargar` registrado.

Sigue el patrón de `volcanes` (087) y `presas` (090): prior estático, **no
produce `events`** — que en un lugar haya pasado un alud en 2004 no es un hecho
vigente, es una propiedad del lugar. Ningún fenómeno del motor lo consume
todavía (ver §6).

---

## 4. Lo que se cerró (no rehacer)

Nueve commits pusheados, del más viejo al más nuevo:

| commit | qué resolvió |
|---|---|
| `60b8ea0` | el dashboard no mostraba la evidencia que sostiene hechos e inferencias |
| `d035d9f` | hash de 4 fuentes dependía del orden de claves de ArcGIS |
| `d3a57d9` | las 8 fuentes ahora ordenan en un solo lugar (`serializar_estable`) |
| `99c6db8` | flapping: 1.150 cambios de estado que nunca pasaron |
| `6c4f391` | volcanes con alerta viva sin credencial (Nevados de Chillán) |
| `8674c7a` | fuente que corre "ok" y no trae nada en 68 h ahora se ve |
| `cebafca` | el smoke del gate daba verde sin renderizar nada |
| `1780ebc` | **las mismas 33 extracciones se pagaban cada 30 min** |
| `79db690` | TomTom v5 vs Orbis: medido, no supuesto |

### El fix de flapping quedó VERIFICADO (era lo que faltaba)

Medido sobre las revisiones posteriores al deploy (18/08 17:30):

| | antes | ahora |
|---|---:|---:|
| eventos oscilando (≥2 cambios de estado) | 42 (`snmf`, todos ≥4×) | **1** |
| peor fuente, revisiones por evento | 9,1 (`snmf`) | **2,0** (`dnv_obras`) |

`snmf` **ya no aparece** en el top 10. El único que osciló es el evento 12
(RP1, tipo `otro`, 2 cambios).

**Las 116 reaperturas quedaron explicadas, y no son flapping**: son un
desajuste entre la frecuencia **real** de las fuentes y la regla de vencimiento
de 6 h sin reporte. Medido sobre 4 días:

| fuente | configurada | corridas/día reales | intervalo real | reaperturas |
|---|---:|---:|---:|---:|
| `dnv_obras` | cada 4 h | 2–4 | **6–12 h** | 43 |
| `ruta0` | cada 3 h | 5 | **~4,8 h** | 61 |
| `tomtom` | cada 3 h | — (caída AUTH 11 h) | — | 14 |

`dnv_obras` **supera las 6 h de forma sistemática**, así que sus eventos vencen
entre corridas y se reabren en la siguiente, siempre. `ruta0` queda al filo y
cualquier demora lo cruza. Es exactamente el caso que el plan de flapping dejó
anotado para remedir (`horas_vencimiento_sin_fin`), y ahora está medido.

**No lo toqué a propósito.** Bajar la frecuencia configurada o subir el umbral de
6 h cambia la métrica de vencimiento de todo el sistema. Antes hay que contestar
por qué esas fuentes corren a la mitad de lo configurado: ¿el scheduler tiene
jitter, las corridas fallan, o hay un lock? Esa es la pregunta previa.

---

## 5. El hallazgo grande — RESUELTO EN SOMBRA el 2026-08-25

> **Actualización 2026-08-25.** Esto ya no está sin resolver. Se implementó
> `rio_relativo`, la señal geométrica sobre las estaciones sin umbral oficial, y
> **arranca en sombra**: se calcula y se persiste, no decide. Alcanza 1.036 tramos
> desde 83 estaciones. Medido: encenderla agregaría **+35 a +52 WATCH** y **ni un
> WARNING ni un CRITICAL**. Ver `docs/validacion_rio_relativo.md`.
>
> Dos correcciones a lo que dice abajo: (a) el catálogo tiene hoy **473**
> estaciones, **96** con umbral y **377** sin, no 367/271 — se re-midió; (b) la
> recomendación de abajo (engancharlas a la señal relativa) era la correcta y es
> la que se siguió, pero **no** se pudo hacer extendiendo `_leer_subidas_rio`:
> ésa devuelve `{ruta → …}` y las del INA no tienen `rutas_afectadas`, así que
> hizo falta un lector nuevo por geometría.

### Lo que decía originalmente (19/08)

**271 estaciones hidrométricas del INA miden en vivo y su dato NO llega al motor
por ningún camino.** Medido:

| | |
|---|---:|
| estaciones del INA cargadas | 367 |
| con umbral → alimentan `rio_umbral` | 96 |
| **sin umbral → no alimentan nada** | **271** |
| lecturas en 30 días | 46.138 |

La causa: `core/probabilidad.py::_leer_subidas_rio` (L4500) —la señal
**relativa** de río— arranca con `cargar_estaciones_hidro()`, que lee **el YAML**
`config/estaciones_hidro.yaml`, o sea las **8 estaciones de ANA (Brasil)**. La
tabla `estaciones_hidro` no entra a esa señal. La señal **absoluta**
(`rio_umbral`) sí la usa, pero exige `nivel_alerta_cm`, que 271 no tienen.

En el NOA se ve entero: **0 de 49 estaciones con umbral**, y no es un filtro mal
puesto — **el umbral no existe publicado** por ningún organismo (verificado en
tres endpoints del INA + SNIH + Pilcomayo + COREBE). Detalle en
`docs/hidrologia_noa.md`.

Expuesto: **4.096 km de red** a ≤15 km de esas estaciones, con **RN9 y RN34**
adentro y 12 estaciones **sobre la traza** (0,0 km).

**Recomendación**: enganchar las estaciones sin umbral a la **señal relativa**
(subida contra su propio pasado), el mismo mecanismo que ya existe para ANA. No
inventa ningún umbral.

**Lo que NO hay que hacer**: derivar un umbral de percentiles y guardarlo en
`nivel_alerta_cm`. Un percentil no es un umbral oficial. Precedente medido en
`sources/ina/catalogo.py` (`SQL_UMBRAL_SOSPECHOSO`): Federación, con umbral mal
referido, daba **94,8 % de los días "en alerta"**.

---

## 6. Deuda estructural conocida

1. **Sismo**: `inpres` ingiere cada 15 min y **ningún fenómeno del motor lo
   consume**. Tenemos el dato, no lo usamos.
2. **Volcán**: hay `nivel_alerta` vivo y 125 volcanes, pero **no hay señal de
   ceniza**. Agregar un fenómeno exige vocabulario cerrado, procedencia declarada
   y calibración — es una feature, no un parche.
3. **Peligros geológicos** (§3): mismo caso, recién cargado.
4. **Cruces ruta–cauce**: la investigación quedó **sin terminar** — es la que
   tiró la máquina (§1). Rehacerla con `ST_DWithin` sobre `geography` y tabla
   temporal. La pregunta original sigue abierta: cuántos tramos de `red_vial`
   cruzan un curso de agua, para un prior de corte por crecida.
5. **Nieve**: sin evaluar si Open-Meteo ya da pronóstico de nevada aprovechable.

---

## 7. Cosas operativas que muerden

- **TomTom: resuelto.** La key estaba bien; el problema era que **el scheduler
  carga el `.env` al arrancar y se quedó con la vieja en memoria**. Se cambió la
  key con el scheduler corriendo, así que la corrida manual de las 22:01 usó la
  nueva (`ok`) y las del scheduler siguieron con la vieja (`AUTH`). Tras
  reiniciarlo: 68 incidentes, 3 eventos nuevos, `estado=ok`.
  **Regla que sale de acá: después de tocar el `.env`, reiniciar el scheduler**
  (`launchctl kickstart -k gui/$(id -u)/observatorio.scheduler`).
  ⚠️ La key anterior quedó **en texto plano en el transcript** de ayer; conviene
  rotarla igual.
- **Postgres/disco**: 13 GB libres. La base son 4,1 GB y crece
  (`/opt/homebrew/var/postgresql@17` — **no tocar**). El disco ya se llenó una vez
  (169 MB de 228 GB) y bloqueó *todo*, incluido git. Va a volver a pasar; se libera
  con `~/Library/Caches/Google`, `ms-playwright`, `Firefox`.
- **Scheduler**: supervisado por launchd (`observatorio.scheduler`). Hoy estuvo
  44 min caído. El hueco de `tiepre` es **irrecuperable**. Levantar con
  `launchctl kickstart -k gui/$(id -u)/observatorio.scheduler`; verificar con
  `tail ~/Library/Logs/observatorio/scheduler.log`.
- **Gasto de LLM**: US$0,67 de un tope mensual de **US$15**
  (`TOPE_USD_MENSUAL_LLM`, `core/cuotas.py`). Al agotarse deja de llamar y las
  fuentes siguen con reglas; no apaga nada.
- **Modelo de extracción**: se **midió** Haiku 4.5 vs Sonnet 4.6 sobre 5 textos
  reales. **Sonnet ganó 4 de 5.** Caso decisivo: donde el texto decía
  `Emp.R.P.N°29`, Haiku contestó `RN 29` — le cambió la jurisdicción, que en
  `red_vial` es otra ruta en otra provincia. Haiku es 3,7× más barato pero con el
  caché la diferencia real es US$1,70/mes. **Queda Sonnet.**
- **El gate** (`ops/release-check.sh`) se autentica solo contra el dashboard. Si
  el smoke da 307, falta `DASHBOARD_PASSWORD` en el `.env`.

---

## 8. Dónde estamos contra SINAME

Tres preguntas distintas, tres números:

| pregunta | respuesta |
|---|---|
| ¿Vemos los mismos hechos? | **~100 %** en los dominios con actividad real (incendio, hidromet, inundación) |
| ¿Cuánto del catálogo consumimos? | **58 %** (19 de 33 capas, sacando las 5 fuera de alcance) |
| ¿Cuánto depende de la credencial? | **27 %** — 24 de 33 fuentes activas ya no la necesitan |

El marco que conviene no perder: **SINAME es un portal de reporte; esto es un
sistema de inferencia.** 66.657 amenazas vigentes, 756.005 lecturas de río,
520.690 muestras de clima — nada de eso existe del otro lado. En focos de calor
incluso vamos adelante: su capa está congelada en 2024-07-19.

---

## Orden sugerido para la sesión nueva

Lo de esta sesión quedó cerrado (§1 guarda, §2 merge, §3 SEGEMAR, §7 TomTom).
Lo que sigue abierto, por impacto:

1. **Las 271 estaciones huérfanas** (§5) — es el de más impacto: 46.138 lecturas
   por mes que hoy no alimentan nada, sobre 4.096 km de red con RN9 y RN34
   adentro. Enganchar a la señal **relativa**, sin inventar umbrales.
2. **Por qué `ruta0` y `dnv_obras` corren a la mitad de lo configurado** (§4).
   Hasta contestar eso no tiene sentido tocar `horas_vencimiento_sin_fin`.
3. **Cruces ruta–cauce, rehecho bien** (§6.4) — con `ST_DWithin` sobre
   `geography` y tabla temporal. Es la investigación que tiró la máquina.
4. **Un fenómeno que consuma los priors** (§6): sismo, volcán y peligros
   geológicos están los tres cargados y ninguno se usa. Exige vocabulario
   cerrado, procedencia y calibración contra `impactos`.
