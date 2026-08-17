# Cadena de decisión — de un documento crudo a un despacho

**Fecha:** 2026-08-17 · **Commit:** `5d2848f` (`git log -1 --format=%h`) · **Datos medidos:** 2026-08-17 13:07 ART, base local `observatorio` (puerto 5433), scheduler corriendo (pid 48558, arrancado 12:39).

Esto no es un glosario: `CLAUDE.md` ya explica **qué** es cada tabla. Esto es el **recorrido** — qué le pasa a un documento desde que se baja hasta que alguien decide si despacha, nombrando cada tabla, cada trigger y cada regla por las que pasa, con el número medido de lo que se pierde en cada paso.

Todos los números traen la consulta que los produjo, para poder re-medirlos. Los que salen de un comando salen de `--dry-run` o de `--no-guardar`: nada de lo que se corrió para escribir esto tocó la base.

> **Advertencia de lectura.** La base tiene 41 h de historia de amenazas y el scheduler corre cada 30 min. Los números de este documento son una foto, no un régimen. Los que dependen del volumen (todo lo de `amenazas` y `amenaza_evidencia`) se mueven en horas.

---

## La cadena

```mermaid
flowchart TD
    subgraph ING["Ingesta"]
        F["sources<br/>32 fuentes"] --> R["ingestion_runs<br/>715"]
        R --> RD["raw_documents<br/>5.695 · INMUTABLE"]
        RD -.->|"parser revienta"| PF["parse_failures<br/>0"]
        RD --> O["observations<br/>5.699"]
        RD --> SER["weather_samples 270.298<br/>niveles_rio 749.548<br/>pronostico_caudal 300<br/>condicion_antecedente 2.145"]
    end

    subgraph HECHO["Hecho reportado"]
        O -->|"dedup.consolidar_observacion"| E["events<br/>633 · 229 alimentan"]
        E -->|"trigger tr_events_revision"| ER["event_revisiones<br/>1.353"]
        E -.->|"revisión humana"| VH["events.veredicto_humano<br/>0 de 633"]
    end

    subgraph GEO["Puente espacial"]
        E -->|"trigger tr_events_match_*"| EM["evento_match 546<br/>evento_tramo 22.739"]
        O -->|"trigger tr_observations_match_*"| OM["observacion_match<br/>5.122"]
        RV["red_vial<br/>20.345 tramos"] --> EM
        PCV["paso_continuidad_vial<br/>15"] -->|"trigger"| EM
    end

    subgraph INF["Inferencia propia"]
        EM --> AM["amenazas<br/>314.837"]
        SER --> AM
        AM -->|"trigger tr_amenaza_evidencia_revision"| AE["amenaza_evidencia<br/>572.923"]
        ER --> AE
        AM --> RI["riesgo<br/>47.358 de 314.837"]
    end

    subgraph DEC["Decisión"]
        AM -->|"alertas.evaluar"| AL["alertas<br/>75 · 0 entregadas"]
        AL -->|"alertas responder"| AR["alerta_respuestas<br/>2"]
        AR --> IM["impactos origen=manual<br/>2"]
    end

    subgraph VAL["Validación"]
        E -->|"impactos.registrar_*"| IMA["impactos origen=automatico<br/>31.781"]
        IMA --> BT["backtest_corridas<br/>2 · 0 calculables"]
        AM --> BT
        AC["afirmaciones_completitud<br/>0 filas"] --> BT
    end

    classDef corte fill:#7f1d1d,stroke:#ef4444,stroke-width:2px,color:#fff
    class VH,AC corte
```

Los dos nodos en rojo son los eslabones **vacíos**: no tienen ninguna fila y no hay código de producción que las escriba. Ver *Dónde se corta la cadena*.

---

## Eslabón 0 — descarga → `raw_documents`

**Entra:** lo que devuelve `FuenteBase.descargar()` (`ingest/core/runner.py:119`), un `DocumentoCrudo` por documento.
**Sale:** una fila en `raw_documents` (`source_id`, `ingestion_run_id`, `url`, `contenido_hash`, `contenido_texto`, `contenido_binario_path`, `content_type`, `metadatos`, `capturado_en`), más una fila por corrida en `ingestion_runs`.

**Quién escribe:** Python. `runner._procesar_documento` (`ingest/core/runner.py:489`), el `INSERT` en `runner.py:559-574`. La corrida se abre en `runner.py:599-607` y se cierra en `runner.py:696-711`.

**Orden que importa:** el crudo se persiste **antes** de intentar `extraer()` (`runner.py:492-504`). Es la pieza central del DLQ de la migración 079: un parser que revienta ya no se lleva el documento, deja una fila en `parse_failures` y el crudo queda reprocesable.

**Trigger:** `trg_raw_documents_inmutable` → `impedir_modificacion_raw_documents()` (`db/migrations/006_raw_documents.sql:19` y `:28`). Es `BEFORE DELETE OR UPDATE` y hace `RAISE EXCEPTION`. **Motivo escrito:** *"Inmutable: no se modifica ni se borra"* (`006:1`) — el crudo es la única evidencia que sobrevive a que cambiemos de opinión sobre cómo parsearlo.

**Invariante:** `raw_documents` es inmutable y `contenido_hash` es único. Si se rompe: `reprocess` deja de ser reproducible y `event_revisiones` pierde su ancla — no se puede volver a preguntar *qué decía el documento que produjo esta revisión*.

**Dónde se pierde información:** nada, hoy. `parse_failures` = 0 y `extraction_failures` = 0.

```sql
SELECT (SELECT count(*) FROM raw_documents) crudos,
       (SELECT count(*) FROM ingestion_runs) corridas,
       (SELECT count(*) FROM parse_failures) fallos_parseo,
       (SELECT count(*) FROM extraction_failures) fallos_llm;
-- 5695 | 715 | 0 | 0
```

---

## Eslabón 1 — crudo → `observations`

**Entra:** `FuenteBase.extraer(doc) -> list[Observacion]`.
**Sale:** filas en `observations`, con `raw_document_id`, `source_id`, `tipo`, `ruta`, `km_desde/hasta`, los cuatro ejes temporales (`ocurrido_*`, `publicado_en`, `naturaleza_ventana`, `creado_en`), `geom`, `confianza_extraccion`, `probabilidad_ocurrencia`, y desde la migración 069 `restriccion_tonelaje_max_kg` / `restriccion_cadenas` / `restriccion_clase_vehiculo`.

**Quién escribe:** Python. `runner._insertar_observacion` (`ingest/core/runner.py:181`), llamado desde `runner.py:478` (corrida normal y reintento del DLQ) y `runner.py:952` (reproceso).

**El otro camino:** ocho fuentes tienen `extraer()` que devuelve `[]` por contrato y todo su parseo vive en `persistir_extra` (`runner.py:125`): `clima`, `conae`, `ina`, `ana`, `tiepre`, `fwi`, `inundacion`, `snmf`. Escriben en la capa de **medición**, no de hechos. El hook corre con SAVEPOINT dentro del DLQ (`runner.py:450-472`).

**Trigger:** `tr_observations_match_alta` / `tr_observations_match_geom` → `observations_match_trigger()` (`db/migrations/074_match_geografico.sql:317,325,332`). Escriben `observacion_match`. **Motivo escrito:** el match es función pura de la geometría, y hacerlo por trigger lo pone en la **misma transacción** que cambia la geometría, así que no hay ventana en la que la pantalla muestre un match viejo (`CLAUDE.md` línea 26). Lo que dispara el trigger es `geom IS NOT NULL`: **una observación sin geometría no tiene ni fila en `observacion_match`.**

**Invariante:** `creado_en` es *cuándo leímos esto*, no *cuándo lo releímos*. En reintento del DLQ y en reproceso se pasa `capturado_en` del crudo (`runner.py:382`, `runner.py:947-955`). Si se rompe: el evento recupera frescura y **la confianza salta +0,2** al perder la penalidad de −0,2 por >24 h sin actualizar.

**Dónde se pierde información — el hueco más grande de toda la cadena.**

5.443 de 5.695 crudos (95,6 %) no producen ninguna observación:

```sql
SELECT s.clave, count(*) crudos,
       count(*) FILTER (WHERE NOT EXISTS (
         SELECT 1 FROM observations o WHERE o.raw_document_id = r.id)) sin_obs,
       (SELECT count(*) FROM observations o WHERE o.source_id = s.id) obs
  FROM raw_documents r JOIN sources s ON s.id = r.source_id
 GROUP BY s.clave, s.id ORDER BY crudos DESC;
-- medios       5163 | 5129 | 41
-- ana           172 |  172 |  0   (serie, por contrato)
-- clima          52 |   52 |  0   (serie, por contrato)
-- smn_alertas    44 |    0 | 2886
-- pasos_ar       47 |    0 | 1023
-- ruta0           7 |    0 |  773
```

`medios` es el 90,7 % de los crudos y el 0,7 % de las observaciones. Su embudo interno **no está en la base**: los contadores viven en memoria y sólo se loguean en `finalizar()` (`ingest/sources/medios/fuente.py:625-637`). Medido sobre el log del scheduler, que es el único lugar donde existe:

```bash
grep -o "medios: [0-9]* notas / [0-9]* pasan filtro / [0-9]* clasificadas / [0-9]* positivas / [0-9]* observaciones" \
  ~/Library/Logs/observatorio/scheduler.log \
| awk '{n+=$2;f+=$5;c+=$9;p+=$12;o+=$15;k++} END {printf "corridas=%d notas=%d filtro=%d clasificadas=%d positivas=%d obs=%d\n",k,n,f,c,p,o}'
# corridas=59 notas=81326 filtro=77 clasificadas=77 positivas=32 obs=39
```

**81.249 de 81.326 notas (99,905 %) las descarta el filtro de palabras clave** (`ingest/sources/medios/filtro.py:204`, `pasa_filtro`) **antes de que ningún LLM las vea**, y esa decisión no deja fila en ninguna tabla. El crudo sobrevive (inmutable), pero no hay `descartado_por_filtro` ni contador persistido: para re-medir esto en tres meses hay que tener el log, y el log rota.

Segunda pérdida, en la geometría:

```sql
SELECT count(*) obs, count(geom) con_geom,
       count(*) FILTER (WHERE km_desde IS NOT NULL) con_km,
       count(*) FILTER (WHERE geom IS NULL AND km_desde IS NULL) sin_nada
  FROM observations;
-- 5699 | 5122 | 287 | 372

SELECT s.clave, count(*) obs, count(o.km_desde) con_km
  FROM observations o JOIN sources s ON s.id = o.source_id
 WHERE o.geom IS NULL GROUP BY 1 ORDER BY 2 DESC;
-- vialidad_nacional 369 | 99
-- vialidad_cordoba  143 | 98
-- medios             41 |  5
-- fadeeac            24 |  3
```

**`vialidad_nacional` — la autoridad vial nacional, 369 observaciones, la segunda fuente de hechos del sistema — entrega el 0 % con geometría** y sólo 99 con km. Es la razón por la que su `pct_en_tramo` en `cli.py cobertura` es 0,0: sus observaciones nunca llegan a un tramo por sí solas, sólo el **evento** consolidado puede llegar, y sólo si `dedup.completar_geom_derivada` (`ingest/core/dedup.py:1119`) consigue derivar la posición de `mojones_km`.

---

## Eslabón 2 — observación → `events`

**Entra:** un `observations.id`.
**Sale:** `observations.event_id` apuntado, y una fila en `events` creada o recalculada.

**Quién escribe:** Python. `dedup.consolidar_observacion` (`ingest/core/dedup.py:1061`), llamado desde `runner.py:481` y `runner.py:956`. Recalcula en `dedup.recalcular_evento` (`dedup.py:1157`), un solo `UPDATE` que fija a la vez `contradicciones`, `confianza` y `estado` (`dedup.py:1198-1297`) — para que la fila nunca diga dos cosas distintas.

**Orden de búsqueda de identidad** (`dedup.py:1064-1072`): 1) `events.clave_estable` (migración 038), 2) `buscar_evento_candidato` (`dedup.py:319`: ruta + solape km ±15 + solape de vigencia), 3) crear con `ON CONFLICT (clave_estable)`.

**Cierre:** `dedup.marcar_vencidos` (`dedup.py:1331`), tres reglas, desde `scheduler.job_marcar_vencidos` (`ingest/scheduler.py:141`).

**Trigger:** `tr_events_revision` → `event_revision_registrar()` (`db/migrations/053_event_revisiones.sql:297` y `:489`), `AFTER INSERT OR UPDATE`. **Motivo escrito** (`053:8-16`): *"`events` se actualiza EN SU LUGAR... no se puede reconstruir qué decía el sistema hace ocho horas... la pregunta que define un backtest es «¿qué sabía el sistema en el momento T?» y hasta esta migración la respuesta era «lo que sabe ahora»"*. Es trigger y no Python porque `events` se toca desde seis lugares (`CLAUDE.md` línea 21).

También `tr_events_match_alta` / `_geom` / `_localidad` (`074:299,311`; `077:370`) — ver eslabón 3.

**Invariantes:**
- **`reprocess` relee un documento; no es un hecho nuevo en el mundo.** Tres consecuencias, las tres implementadas: no reabre un `vencido` salvo que la evidencia releída lo sostenga (`dedup.evidencia_sostiene_el_evento`, `dedup.py:930`); reinserta con `creado_en = raw_documents.capturado_en`; y marca la transacción con `revisiones.marcar_contexto(motivo="reproceso")` (`ingest/core/revisiones.py:40`), un GUC local que leen el trigger y la dedup.
- **No se cierra lo que todavía no ocurrió** (`dedup.py:1359,1398`: `ocurrido_desde IS NULL OR ocurrido_desde <= momento`). Si se rompe, se borran los anuncios y pronósticos que sostienen toda la métrica de anticipación.
- **Un evento sin ninguna observación se borra, no se cierra** — única excepción a "nunca se borra" (`dedup.eliminar_eventos_huerfanos`, `dedup.py:862`): es residuo técnico de `reprocess`, y como `stats` cuenta sobre `events` sin filtrar estado, esas cáscaras rompían toda tasa base.

**Dónde se pierde información:** 5.699 observaciones colapsan en 633 eventos (9,00 obs/evento). No es pérdida: es dedup, y es el punto. Lo que sí hay que mirar es cuántos eventos **quedan vivos** para alimentar el motor:

```sql
SELECT estado, count(*) FROM events GROUP BY 1 ORDER BY 2 DESC;
-- vencido 404 | activo 229 | dudoso 0 | desmentido 0

SELECT count(*) obs, count(DISTINCT event_id) eventos,
       round(count(*)::numeric / NULLIF(count(DISTINCT event_id),0), 2) ratio
  FROM observations;
-- 5699 | 633 | 9.00
```

`dudoso` = 0 y `desmentido` = 0: el enum de cinco valores usa dos.

---

## Eslabón 2b — evento → `event_revisiones` (el historial)

**Entra:** cualquier `INSERT`/`UPDATE` sobre `events`.
**Sale:** una fila en `event_revisiones` con `conocido_desde`/`conocido_hasta` (transaction time), el snapshot de los campos y un `motivo`.

**Quién escribe:** el trigger, nunca Python.

**Qué registra:** sólo cambios significativos — enums y ejes temporales, cualquiera; números, ≥0,05 — más un latido de 24 h.

**Invariante:** `motivo = 'backfill'` **no es un estado observado** (lo reconstruyó la migración con los valores de hoy) y `motivo = 'reproceso'` es un cambio nuestro de lectura, no del mundo. Un backtest de cambios reales filtra `motivo IN ('alta','cambio')`.

```sql
SELECT motivo, count(*) n, min(conocido_desde), max(conocido_desde)
  FROM event_revisiones GROUP BY 1 ORDER BY n DESC;
-- cambio    644 | 2026-08-16 11:49 | 2026-08-17 12:54
-- backfill  468 | 2026-08-15 12:54 | 2026-08-16 10:45
-- alta      165 | 2026-08-16 12:30 | 2026-08-17 12:54
-- latido     73
-- reproceso   3
```

**468 de 1.353 revisiones (34,6 %) son `backfill`**, o sea el pasado reconstruido con los valores de hoy. Es la cifra que hace que el backtest descarte más de la mitad de sus amenazas (eslabón 9).

---

## Eslabón 2c — evento → revisión humana

**Entra:** un operador mirando `web/app/revision/page.tsx`.
**Sale:** debería escribir `events.veredicto_humano`, `events.revisado_por_humano`, `events.revisado_en`, `events.notas_revision`.

```sql
SELECT count(*) total,
       count(*) FILTER (WHERE revisado_por_humano) revisados,
       count(veredicto_humano) con_veredicto,
       count(revisado_en) con_fecha
  FROM events;
-- 633 | 0 | 0 | 0
```

**Este eslabón está vacío: 0 de 633.** El enum `veredicto_humano` existe, las cuatro columnas existen, la página existe, y ninguna fila las usa. La página misma explica la decisión (`web/app/revision/page.tsx:14-18`): media hora diaria de presupuesto de verificación, y se la lleva entera la otra pregunta (*"¿qué pasó en la ruta?"*, que escribe `impactos`) porque *"el veredicto sobre la fuente se puede reconstruir después leyendo el crudo, la consecuencia sobre la calzada no se puede reconstruir nunca"*. O sea: es un eslabón **conscientemente no cableado**, no un olvido. Pero está en cero, y `estado_evento = 'desmentido'` — que es veredicto humano y sólo humano — es por eso inalcanzable.

---

## Eslabón 3 — evento → tramo de `red_vial` (el puente espacial)

**Entra:** `events.geom`, o `events.ruta` + `km_desde` contra `mojones_km`.
**Sale:** pares en `evento_tramo` (evento ↔ tramo), un resumen por evento en `evento_match` (`tramos`, `distancia_m`, `radio_aplicado_m`, `calculado_en`), y el conteo en `observacion_match`.

**Quién escribe:** **triggers**, nunca Python. `tr_events_match_alta` / `_geom` (`074:299,311`), `tr_events_match_localidad` (`077:370`), `tr_observations_match_alta` / `_geom` (`074:325,332`), `tr_paso_continuidad_match` (`077:397`), `tr_red_vial_toca_match` (`074:352`). Las funciones: `evento_match_recalcular` (`077:178`, reemplaza la de `074:137`), `observacion_match_recalcular` (`074:192`), `match_geo_reconstruir` (`077:267`).

**Motivo escrito** (`CLAUDE.md` línea 26): `ST_DWithin` sobre `geography` cuesta ~0,43 ms por par y ese join se recalculaba en cada lectura — 41 s de `/cobertura`, de los cuales 35 eran `observaciones_en_tramo`. Como `red_vial` es fija, el match es función pura de la geometría; hacerlo por trigger lo escribe en la misma transacción, así que **no hay ventana en la que la pantalla muestre un match viejo como si fuera de ahora**. Un `red-vial cargar` invalida: el trigger de `red_vial` marca `match_geo_meta.red_vial_tocada_en` y `probabilidad.reconstruir_match` (`ingest/core/probabilidad.py:3075`) reconstruye en la próxima corrida.

**La única excepción a "función pura"** (migración 077): `paso_continuidad_vial` (`terrestre|fluvial|desconocida`, `motivo` obligatorio, clasificado a mano porque ninguna fuente publica la modalidad del cruce). `radio_geom_m` = 2.000 m para todos; `radio_frontera_m` = 5.000 m es **fallback y no reemplazo**: se aplica sólo si el radio estricto no matcheó nada y el paso está clasificado `terrestre`. `evento_match.radio_aplicado_m` deja escrito con qué radio se resolvió cada evento.

**Invariante:** en `evento_match`, `distancia_m = NULL` **con la fila presente** significa *más lejos que el tope de 25 km*, no *sin medir*. Y un paso **sin fila** en el catálogo no recibe trato especial (falla segura); `desconocida` es una abstención declarada, distinta de la ausencia.

**Dónde se pierde información.** La identidad cierra exacta:

```bash
cd ingest && uv run cli.py cobertura
# == eventos sin ubicación utilizable: 32 de 229 que alimentan el motor ==
# == eventos CON ubicación que no llegan a ningún tramo: 39 de 229 ==
#    geom_lejos 18 | ruta_sin_km_oficial 12 | sin_continuidad_vial 8 | ruta_desconocida 1
#    km_fuera_de_rango 0 | km_sin_ruta 0
# 158 matchean + 32 sin ubicación + 39 con ubicación y sin tramo = 229
```

```sql
SELECT count(*) filas, count(*) FILTER (WHERE tramos>0) con_tramo,
       count(*) FILTER (WHERE tramos=0) sin_tramo, radio_aplicado_m
  FROM evento_match GROUP BY radio_aplicado_m;
-- 545 | 472 | 73 | 2000
--   1 |   1 |  0 | 5000

SELECT count(*) filas, count(*) FILTER (WHERE tramos>0) con_tramo,
       count(*) FILTER (WHERE tramos=0) sin_tramo FROM observacion_match;
-- 5122 | 4330 | 792
```

**71 de 229 eventos vivos (31,0 %) nunca llegan a un tramo**, así que no aportan a ninguna amenaza aunque estén sostenidos por una fuente.

Del lado de las observaciones: 5.122 filas en `observacion_match` (las que tienen geom) de 5.699 observaciones — las **577 sin geometría no tienen ni fila**, y de las 5.122 que sí, 792 (15,5 %) no tocan ningún tramo.

**Una asimetría que hay que leer completa hoy:** el recupero por radio de frontera existe, se aplicó una vez (evento 63986, Paso del Agua Negna – Guanta) y ese evento ya está `vencido`. Como `eventos_recuperados_por_frontera` (`probabilidad.py:3296`) filtra `estado IN ('activo','dudoso')`, hoy se publica **8 abstenciones contra 0 recuperados** — exactamente la lectura de "mejora sin costo" que `CLAUDE.md` línea 28 advierte que hay que evitar, sólo que invertida: hoy el par publicado hace ver la migración 077 como puro costo.

**Cobertura de la red, que es el techo de todo lo que sigue:**

```sql
SELECT count(*) tramos,
       count(*) FILTER (WHERE km_oficial) con_km_oficial FROM red_vial;
-- 20345 | 3171 tramos con mojones (según cli.py cobertura); TMDA en 3399
```

`cli.py cobertura`: 20.345 tramos, 20.282 con clima, 3.171 con mojones, 3.399 con TMDA, 11.462 con alguna señal, 18 sin ninguna capa. Las 10 peores rutas por tramos sin capa son todas provinciales (RP6 390, RP2 363, RP1 353…) con `con_mojones = 0`: **ninguna ruta provincial tiene progresiva oficial cargada**, y no hay fuente pública que las publique.

---

## Eslabón 4 — tramo + señales → `amenazas`

**Entra:** los eventos matcheados (`_leer_eventos_activos`, `probabilidad.py:2772`, filtro `ESTADOS_QUE_ALIMENTAN = ('activo','dudoso')`, `probabilidad.py:2764`), más 14 lecturas de la capa de medición, una función `_leer_*_por_tramo` cada una (`probabilidad.py:3495-4831`).
**Sale:** una fila en `amenazas` por `(tramo_id, ventana_horas, calculado_en)` con `probabilidad`, `estado`, `forzada_por_cierre`, `senales` (jsonb), `composicion`, `procedencia`, `cobertura_degradada`, `exposicion`, `vulnerabilidad`, `riesgo`, `riesgo_detalle`.

**Quién escribe:** Python. `probabilidad.calcular_amenazas` (`probabilidad.py:5272`) orquesta; `probabilidad.evaluar_tramo` (`probabilidad.py:2532`) decide una amenaza; `probabilidad._persistir` (`probabilidad.py:5842`) escribe. Lo dispara `scheduler.job_amenazas` (`ingest/scheduler.py:205`), cada 30 min.

**El bypass:** `es_cierre_confirmado` (`probabilidad.py:898`) se evalúa **antes** del cálculo (`probabilidad.py:2574-2627`) y lo cortocircuita: `probabilidad = 1,0`, `estado = CRITICAL`, `forzada_por_cierre = True`, sin pasar por el modelo. Guarda de compatibilidad de ruta en `probabilidad.py:920` — sin ella el 35 % de los bloqueos duros caía sobre un tramo de otra ruta a menos de 2 km.

**El gate de escritura:** `cambio_significativo` (`probabilidad.py:5780`). `amenazas` es un **registro de cambios**, no un muestreo: no se inserta si repite estado y probabilidad (±`delta_minimo` = 0,05) de la última del mismo (tramo, ventana), con latido forzado cada 12 h.

**Invariantes:**
- **La ventana de amenaza siempre arranca ahora.** `desde = ahora` (`probabilidad.py:5510`), `hasta = ahora + ventana` (`probabilidad.py:5460`). Verificado sobre las 314.837 filas sin una sola excepción. Consecuencia dura: el motor **no puede** ser preguntado retroactivamente *qué habría predicho para el martes pasado*; sólo predice hacia adelante desde el instante de la corrida. Todo el backtest depende de que existan corridas viejas, no de poder recalcular.
- **El estado sale de la probabilidad y sólo de la probabilidad** (`probabilidad.py:2718`, `estado_por_probabilidad`, `probabilidad.py:2492`). La exposición entra recién en la línea siguiente, sobre la amenaza ya construida (`anotar_riesgo`, `probabilidad.py:2465`), y la firma recibe la amenaza ya hecha *"justamente para que no exista ningún camino por el cual la exposición pueda influir en el estado"*.
- **Una amenaza forzada por cierre no es una predicción.** `forzada_por_cierre` lo deja escrito en la fila, y `composicion = 'solo_origen_oficial'` con `calibracion = 'afirmacion_de_autoridad'`: el 1,00 no es un número calibrado, es una definición (`probabilidad.py:2599-2603`).
- **`cobertura_degradada` es NULL cuando nadie evaluó la cobertura, no False** (`probabilidad.py:5890-5892`): *"no miramos si estábamos mirando" no es "estábamos mirando"*.

```sql
SELECT count(*) total,
       count(*) FILTER (WHERE desde = calculado_en) desde_es_ahora,
       count(*) FILTER (WHERE hasta = calculado_en + (ventana_horas||' hours')::interval) hasta_ok
  FROM amenazas;
-- 314837 | 314837 | 314837

SELECT estado, count(*) n, sum(forzada_por_cierre::int) forzadas,
       round(max(probabilidad),4) maxp
  FROM amenazas GROUP BY estado ORDER BY 1;
-- CRITICAL  1920 | 1911 | 1.0000
-- INFO    308597 |    0 | 0.4000
-- WARNING    246 |    0 | 0.8270
-- WATCH     4074 |    0 | 0.6310

SELECT estado, count(*) n, round(max(probabilidad),4) maxp
  FROM amenazas WHERE NOT forzada_por_cierre GROUP BY estado ORDER BY 1;
-- CRITICAL     9 | 0.9600
-- INFO    308597 | 0.4000
-- WARNING    246 | 0.8270
-- WATCH     4074 | 0.6310
```

**Dónde se pierde información:** el embudo espacial.

```sql
SELECT (SELECT count(*) FROM red_vial) tramos_red,
       (SELECT count(DISTINCT tramo_id) FROM amenazas) alguna_amenaza,
       (SELECT count(DISTINCT tramo_id) FROM amenazas WHERE estado <> 'INFO') watch_o_peor,
       (SELECT count(DISTINCT tramo_id) FROM alerta_amenaza) con_alerta;
-- 20345 | 11462 | 740 | 158
```

20.345 tramos → 11.462 (56,3 %) tuvieron alguna amenaza en 41 h → 740 (3,6 %) llegaron a WATCH o peor → 158 (0,78 %) llegaron a una alerta. Los 8.883 tramos que nunca tuvieron ni una amenaza INFO no son "tramos tranquilos": son tramos sin señal. `cobertura_degradada` no los cubre, y su propio punto ciego está documentado en el handoff: si una fuente se atrasa tanto que deja de producir *cualquier* señal en el tramo, el tramo se calla y la marca se calla con él.

---

## Eslabón 5 — amenaza → `amenaza_evidencia`

**Entra:** los `Aporte` de la amenaza más las **lecturas verdes** (aporte 0: el sensor miró y no vio).
**Sale:** una fila por aporte con `amenaza_id`, `senal`, `fenomeno`, `rol`, `calibracion`, `event_id`, `observation_id`, `event_revision_id`, `aporte`, `detalle`.

**Quién escribe:** Python inserta (`probabilidad.py:5909-5944`), y un **trigger** completa la pieza que Python no puede.

**Trigger:** `tr_amenaza_evidencia_revision` → `amenaza_evidencia_revision()` (`db/migrations/054_evidencia_revision.sql:104` y `:148`), `BEFORE INSERT`. Llena `event_revision_id`. **Motivo escrito** (`054:8-16`): *"un evento cambia en su lugar... cuando el backtest abre una amenaza del 12 de agosto y pregunta «¿sobre qué la calculamos?», el JOIN por `event_id` le devuelve el evento de HOY. Eso no es una imprecisión menor: es exactamente la fuga de información futura que invalida una medición de precisión"*. Y el segundo motivo, fatal: se rompe del todo cuando `event_id` quedó en NULL — 47.845 de 135.222 filas en el momento de escribir la migración, daño ya hecho por el reproceso anterior a la 038.

**Invariante:** el enlace a la revisión sobrevive a que `event_id` se ponga en NULL, porque son dos FK distintas.

```sql
SELECT count(*) total,
       count(event_id) con_event, count(event_revision_id) con_revision,
       count(observation_id) con_obs FROM amenaza_evidencia;
-- 572923 | 376595 | 376595 | 372103
```

El invariante **se cumple hoy sin excepciones**: las 376.595 filas con `event_id` tienen las 376.595 su `event_revision_id`. Las 196.328 sin `event_id` no son enlaces perdidos: son señales de la capa de medición, que no salen de ningún evento.

```sql
SELECT senal, count(*) n FROM amenaza_evidencia
 WHERE event_id IS NULL GROUP BY 1 ORDER BY n DESC LIMIT 6;
-- indice_fuego 83725 | foco_calor 34785 | alerta_smn 28385
-- prior_crecida 20583 | clima_lluvia 16068 | clima_rafaga 4926
```

**Dónde se pierde información:** en ningún lado — y ahí está el problema. La política de retención de la migración 034 (`purgar_evidencia_amenazas()`, `db/migrations/034_retencion_amenazas.sql:50`) borra la evidencia de los INFO más viejos que N días, *"el 94 % de las filas"*. Está declarada, la función existe en la base, y **nadie la llama**:

```bash
grep -rn "purgar_evidencia_amenazas" ingest db web --include="*.py" --include="*.ts" --include="*.sql"
# db/migrations/034_retencion_amenazas.sql:25  (el comentario)
# db/migrations/034_retencion_amenazas.sql:50  (la definición)
# db/migrations/034_retencion_amenazas.sql:66  (el COMMENT ON)
```

```sql
SELECT a.estado, count(ae.id) filas_evidencia, count(DISTINCT a.id) amenazas
  FROM amenazas a LEFT JOIN amenaza_evidencia ae ON ae.amenaza_id = a.id
 GROUP BY 1 ORDER BY 1;
-- CRITICAL   2161 |   1920
-- INFO     556063 | 308597
-- WARNING     714 |    246
-- WATCH     13985 |   4074
```

556.063 de 572.923 filas (97,1 %) son evidencia de INFO, sin purgar, creciendo a ~335 k/día. La mitad en escritura del criterio (`cambio_significativo`) funciona; la mitad en limpieza está escrita y sin ejecutar.

---

## Eslabón 6 — amenaza → riesgo

**Entra:** `probabilidad` (ya fijada) × `exposicion` (TMDA del tramo, migración 056) × `vulnerabilidad` (puente + prior de crecida).
**Sale:** `amenazas.exposicion`, `.vulnerabilidad`, `.riesgo`, `.riesgo_detalle`.

**Quién escribe:** Python. `calcular_riesgo` (`probabilidad.py:2444`), `anotar_riesgo` (`probabilidad.py:2465`), `factor_vulnerabilidad` (`probabilidad.py:2370`).

**Invariante:** **`riesgo = None` sin exposición, no 0** (`probabilidad.py:2450-2459`). Es la trampa del modelo multiplicativo: con exposición cero cualquier riesgo da cero, y *"no sabemos cuánto tránsito pasa por acá" no es "no pasa nadie"*. Un tramo sin TMDA queda sin riesgo, se ordena por probabilidad y la pantalla lo dice. `exposicion_desconocida` va escrito en la propia fila (`probabilidad.py:2487`).

```sql
SELECT count(*) total, count(*) FILTER (WHERE riesgo IS NULL) riesgo_null,
       round(100.0*count(*) FILTER (WHERE riesgo IS NULL)/count(*),1) pct
  FROM amenazas;
-- 314837 | 267479 | 85.0
```

**85,0 % de las amenazas no tienen riesgo**, porque sólo 3.399 de 20.345 tramos (16,7 %) tienen TMDA. Cualquier ranking por riesgo está hablando de una sexta parte de la red. El propio motor lo publica desagregado a propósito (`con_riesgo` / `sin_exposicion`, `probabilidad.py:5732-5733`), *"porque si un día el segundo número es el 80 %, el ranking por riesgo está hablando de una quinta parte de la red y hay que saberlo"*. Hoy es el 85 %.

---

## Eslabón 7 — amenaza → `alertas`

**Entra:** las corridas de `amenazas` que el productor no evaluó (cursor propio en `alertas_corridas`).
**Sale:** filas en `alertas` (con `cuerpo` jsonb congelado, `expira_en`, `entrega`) y en `alerta_amenaza`.

**Quién escribe:** Python. `alertas.evaluar` (`ingest/core/alertas.py:936`), `_insertar` (`alertas.py:1099`). Lo dispara `scheduler.job_alertas` (`ingest/scheduler.py:228`), después de `job_amenazas` y **no adentro**, porque el productor lee un cursor propio y se banca que el motor corra sin él.

**Los cuatro filtros, en orden:**
1. `corridas_pendientes` (`alertas.py:757`) — sólo la ventana **24 h** (`config/alertas.yaml`: `ventanas: [24]`), tope 8 corridas por pasada, y lo que pasa de `frescura_maxima_horas` = 3 se saltea marcado `backlog`.
2. `estado_minimo = WATCH` y `solo_ascensos` (`alertas.py:988-991`, `es_ascenso`, `alertas.py:222`). **Una alerta es un cambio de estado, no una amenaza alta.**
3. `agrupar` (`alertas.py:235`) — los tramos de 10 km se agrupan por ruta: una nevada sobre 200 km de la RN40 no son 20 alertas.
4. `pasa_exigencias` (`alertas.py:325`) — en WATCH hace falta `forzada_por_cierre` **o** `corroborada`. De WARNING para arriba no se exige nada. Efecto documentado: 103 alertas/día → 6,4.

Después, `silenciada` (`alertas.py:384`) por `clave_episodio` (`alertas.py:370`, sin los km a propósito: un temporal avanza y el rango se corre solo) y `tope_por_corrida` = 12.

**Invariante:** **una ausencia de alerta no autoriza el despacho** (`alertas.py:80`, `LEYENDA`, que viaja dentro de `cuerpo`).

```sql
SELECT sum(candidatos) candidatos, sum(grupos) grupos, sum(emitidas) emitidas,
       sum((suprimidas->>'sin_corroborar')::int) sin_corroborar,
       sum((suprimidas->>'silencio')::int) silencio,
       sum((suprimidas->>'tope')::int) tope, count(*) corridas
  FROM alertas_corridas;
-- 739 | 361 | 75 | 134 | 11 | 141 | 74

SELECT entrega, estado, count(*) n, count(entregada_en) entregadas
  FROM alertas GROUP BY 1,2 ORDER BY 1,2;
-- sin_canal | WATCH    | 34 | 0
-- sin_canal | WARNING  | 14 | 0
-- sin_canal | CRITICAL | 27 | 0
```

**Dónde se pierde información:** 6.240 amenazas WATCH+ → 739 candidatos (el filtro de ascensos) → 361 grupos → **75 emitidas**. Y de las suprimidas, **141 lo fueron por el tope de 12 por corrida — más que las 75 emitidas**. Ese número está contado (`alertas_corridas.suprimidas.tope`) pero *cuáles* se cayeron no queda escrito en ninguna parte: el tope corta la lista ordenada por `gravedad` (`alertas.py:306`) en `alertas.py:1016` y las que quedan afuera no dejan fila.

Además, 5 corridas se saltearon por `backlog`, y 42 de las 74 corridas evaluadas tuvieron 0 candidatos.

**Y el corte:** las 75 alertas tienen `entrega = 'sin_canal'` y **0 entregadas**. `enviar_webhook` (`alertas.py:599`) exige `ALERTAS_WEBHOOK_URL`; sin URL la alerta se registra igual, que es la decisión correcta, pero significa que ninguna alerta salió del sistema.

---

## Eslabón 8 — alerta → respuesta humana → `impactos`

**Entra:** `cli.py alertas responder --alerta N --decision ... --que-paso ...`.
**Sale:** una fila en `alerta_respuestas` (`decision` ∈ `sin_accion|despacho|demora|desvia|cancela`, `alertas.py:68`) y **una fila en `impactos` con `origen = 'manual'`**, enlazada por `alerta_respuestas.impacto_id`.

**Quién escribe:** Python. `alertas.responder` (`alertas.py:1179`) y `_escribir_impacto_manual` (`alertas.py:1273`).

**Esta es la única fila del sistema que es verdad de campo de verdad.** Todo lo demás en `impactos` es traducción mecánica de lo que dijo la fuente.

```sql
SELECT id, alerta_id, decision, que_paso, impacto_id FROM alerta_respuestas;
-- 26 | 16 | desvia   | corte_parcial | 2371403
-- 27 | 15 | despacho | sin_impacto   | 2371404

SELECT count(*) total, count(*) FILTER (WHERE expira_en < now()) expiradas,
       count(*) FILTER (WHERE expira_en < now() AND NOT EXISTS (
         SELECT 1 FROM alerta_respuestas r WHERE r.alerta_id = alertas.id)) expiradas_sin_respuesta
  FROM alertas;
-- 75 | 12 | 12
```

**2 respuestas de 75 alertas (2,7 %).** 12 alertas expiraron sin que nadie contestara. Y ese `2` es el numerador de **toda** la verdad firmada del sistema:

```sql
SELECT count(*) total, count(verificado_por) verificados FROM impactos;
-- 31783 | 2
```

**La otra mitad: el catálogo automático.** `impactos.registrar_impactos_de_hechos_cerrados` (`ingest/core/impactos.py:528`) deriva una fila por (hecho cerrado, tramo, fenómeno medido) usando `CONSECUENCIA_POR_TIPO` (`impactos.py:109`) y la magnitud de `weather_samples`. Lo dispara `scheduler.job_impactos` (`ingest/scheduler.py:261`), cada 30 min.

**Invariantes:**
- Los dos `None` de `CONSECUENCIA_POR_TIPO` son deliberados: `conflicto_anunciado` es un anuncio, no un hecho consumado; `otro` significa literalmente *no sabemos qué fue*. Un tipo sin mapear **no entra** al catálogo y el job lo reporta (`impactos.py:573,657`).
- `SIN_MEDICION` (`impactos.py:97`) no es un fenómeno: es el marcador de *"no había NINGUNA medición sobre este tramo en esta ventana"*, guardado para que el hueco de cobertura sea contable en vez de invisible.

```sql
SELECT magnitud_fuente, count(*) n FROM impactos GROUP BY 1 ORDER BY n DESC;
-- open-meteo 30380 | (NULL) 1199 | era5 204

SELECT origen, consecuencia, count(*) n FROM impactos GROUP BY 1,2 ORDER BY n DESC;
-- automatico | precaucion    | 24859
-- automatico | restriccion   |  4491
-- automatico | corte_total   |  1598
-- automatico | corte_parcial |   833
-- manual     | sin_impacto   |     1
-- manual     | corte_parcial |     1

SELECT count(*) filas, count(DISTINCT (tramo_id,hecho_id)) episodios,
       count(DISTINCT hecho_id) hechos FROM impactos;
-- 31783 | 7326 | 266
```

**31.783 filas son 266 hechos.** El catálogo escribe una fila por cada fenómeno **medido** en la ventana (lluvia, ráfaga, nieve, visibilidad, temperatura mínima), no por el que causó el corte, así que un solo corte aparece cinco veces. `backtest.agrupar_en_episodios` (`ingest/core/backtest.py:484`) existe justamente para deshacer eso, y su docstring lo dice medido: *"en la corrida real eso convertía 311 episodios en 1.545 «impactos»"*.

**La magnitud de 30.380 de 31.783 filas (95,6 %) sale de `open-meteo`** — la misma fuente que alimenta la probabilidad. El eslabón "el catálogo mide la consecuencia" está midiendo la misma serie con la que se hizo la predicción.

**La mitad negativa (migración 057) escribió 0 filas.**

```sql
SELECT count(*) FILTER (WHERE consecuencia='sin_impacto') total,
       count(*) FILTER (WHERE consecuencia='sin_impacto' AND origen='automatico') automaticos
  FROM impactos;
-- 1 | 0
```

```bash
cd ingest && uv run cli.py impactos no-impactos --dry-run
# ventana 2026-08-10T15:59 .. 2026-08-17T15:59  [dry-run: no escribe]
# tramos observables: 3842/20345 | EXCLUIDOS por no ser observables: 16503
# celdas con serie observada: 437 | episodios sobre umbral: 0 | candidatos: 0
# filas negativas: nuevas=0 actualizadas=0 sin cambio=0
# descartes: ... episodio abierto=14
```

**16.503 de 20.345 tramos (81,1 %) de la red no tienen ninguna fuente vial que los mire**, y donde sí hay quien mire (3.842 tramos, 18,9 %), en los últimos 7 días **no cerró ni un episodio** de cruce de umbral sin hecho reportado. El único `sin_impacto` del sistema es el que firmó una persona a mano el 16 de agosto.

---

## Eslabón 9 — amenaza + impacto → `backtest_corridas`

**Entra:** `amenazas` en `[desde, hasta)`, `impactos` agrupados en episodios, `event_revisiones` para auditar honestidad, y `afirmaciones_completitud`.
**Sale:** una fila en `backtest_corridas` con `resultados` jsonb (las **seis** métricas), `calculable`, `motivo_no_calculable`.

**Quién escribe:** Python. `backtest.correr` (`ingest/core/backtest.py:1344`), `backtest.guardar` (`backtest.py:1717`). **No lo dispara nadie automáticamente**: no hay `job_backtest` en `ingest/scheduler.py` (jobs registrados: `marcar_vencidos`, `amenazas`, `impactos`, `alertas`, `sincronizar_fuentes`, `heartbeat`). Sólo `cli.py backtest correr`.

**Las tres invariantes que no se aflojan:**
- **La ausencia de una fila de impacto NO es un 0** en el Brier. `desenlace_de_amenaza` (`backtest.py:920`) devuelve `1`, `0` o **`None`**, y el docstring lo dice: *"el `None` es la mitad del valor de esta función... un negativo no observado no es un negativo: es un punto ciego"*.
- **Un lead time sobre un `desde` que salió de `primera_vez_visto` no es lead time**, y viaja aparte con el nombre `de_nuestra_lectura` (`calcular_lead_time`, `backtest.py:1014`).
- **Un error espacial de 0 km se publica siempre junto a `tramos_marcados`** (`calcular_error_espacial`, `backtest.py:1125`), porque acertar marcando 18 tramos no es puntería sino una escopeta.

**El bloqueo vive en el tipo de retorno** (`None` + `motivos` de vocabulario cerrado, `MOTIVOS` en `backtest.py:242`), no en una nota al pie, *"porque una nota al pie no sobrevive a un copy-paste a una planilla"*.

**Medición completa** (única corrida read-only, no guarda):

```bash
cd ingest && uv run cli.py backtest correr --desde 2026-07-01 --no-guardar
```

| Métrica | Valor observado | Estado |
|---|---|---|
| historia real | **1,72 d** contra `DIAS_MINIMOS = 42` (`backtest.py:204`) | bloqueante |
| honestidad | 6.240 WATCH+ → **2.843 admisibles**, 3.397 descartadas por apoyarse sólo en `backfill` (54,4 %), 0 con revisión del futuro | — |
| verdad de campo | 7.326 episodios (31.783 filas) → **2.274** de restricción o peor → **1 firmado por humano**, **1 negativo** | — |
| DETECCIÓN | 809/2.273 (35,6 %) | no calculable |
| PREDICCIÓN | **140/2.274 (6,2 %)** | no calculable |
| ACIERTO | 1.378/2.843 (48,5 %) | no calculable |
| LEAD TIME | **n = 0**. 945/2.274 episodios con inicio declarado; 2.134 sin ningún aviso previo; `de_nuestra_lectura` n=140 mediana 4,34 h | no calculable |
| ERROR ESPACIAL | n=402, mediana **5,94 km**, exactos 140, **`tramos_marcados` mediana 17** | no calculable |
| BRIER | observado **0,211**, sesgo optimista. 1.378 unos, **0 ceros observados**. Circulares **1.228 de 1.378 (89,1 %)**: 470 forzados por cierre + 758 resueltos por el mismo hecho de su evidencia | no calculable |
| resultado global | `calculable = false`, motivos `historia_insuficiente, completitud_del_corpus_no_afirmada` | — |

Desglose de PREDICCIÓN por tipo de hecho, que es el número más informativo de todo el backtest:

```
corte_parcial 0/641 · corte_total 108/509 · frontera_cerrada 0/42
frontera_demora 0/9 · obra 32/1072 · sin_clasificar 0/1
```

Y por región: `litoral_misiones 0/247 · patagonia_sur 0/275 · pampeana_sur 0/42 · centro_buenos_aires 4/538`.

```sql
SELECT id, corrido_en, calculable, motivo_no_calculable FROM backtest_corridas ORDER BY id;
-- 2 | 2026-08-16 12:28 | f | solo hay 0.7 dias de historia de amenazas; hacen falta 42...
-- 6 | 2026-08-16 12:35 | f | (idem)
```

---

## El embudo completo

Medido 2026-08-17 13:07 ART. La consulta consolidada está al pie.

| Paso | Entra | Sale | Se pierde | % que pasa |
|---|---|---|---|---|
| feeds → crudo (`medios`) | 81.326 notas | 5.163 crudos | 76.635 repetidos por hash | 6,3 % |
| filtro de palabras (`medios`) | 81.326 notas | 77 pasan | **81.249, sin rastro en la base** | 0,095 % |
| Haiku → Sonnet (`medios`) | 77 clasificadas | 39 observaciones | 45 negativas del clasificador | 50,6 % |
| crudo → observación (todo) | 5.695 crudos | 5.699 obs | 5.443 crudos sin obs (95,6 %) | 4,4 % de los crudos |
| observación → geometría | 5.699 obs | 5.122 con geom | 577 sin geom · 372 sin geom ni km | 89,9 % |
| observación → evento | 5.699 obs | 633 eventos | dedup (no es pérdida) | 9,00 obs/evento |
| evento → vivo | 633 eventos | 229 alimentan | 404 vencidos | 36,2 % |
| evento → tramo | 229 vivos | **158 matchean** | 32 sin ubicación + 39 con ubicación sin tramo (31,0 %) | 69,0 % |
| tramo → amenaza | 20.345 tramos | 11.462 con amenaza | 8.883 sin ninguna señal | 56,3 % |
| amenaza → WATCH+ | 314.837 amenazas | 6.240 WATCH+ | 308.597 INFO | 2,0 % |
| amenaza → riesgo | 314.837 | 47.358 con riesgo | 267.479 sin TMDA (85,0 %) | 15,0 % |
| WATCH+ → candidato | 6.240 | 739 | filtro de ascensos | 11,8 % |
| candidato → grupo | 739 | 361 | agrupación por ruta | — |
| grupo → alerta | 361 | **75** | 134 sin corroborar + 141 por tope + 11 silencio | 20,8 % |
| alerta → canal | 75 | **0** | `entrega = 'sin_canal'` en las 75 | **0 %** |
| alerta → respuesta | 75 | **2** | 12 expiradas sin responder | 2,7 % |
| impacto → firmado | 31.783 | **2** | 31.781 automáticos sin verificar | 0,006 % |
| impacto → episodio | 31.783 filas | 7.326 episodios | explosión por fenómeno medido | 266 hechos |
| episodio → denominador | 7.326 | 2.274 | 5.052 `precaucion` bajo `CONSECUENCIA_MINIMA` | 31,0 % |
| amenaza → admisible (backtest) | 6.240 | 2.843 | 3.397 sólo con `backfill` | 45,6 % |
| backtest → calculable | 2 corridas | **0** | `historia_insuficiente` + `completitud_del_corpus_no_afirmada` | **0 %** |

```sql
-- El embudo, en una consulta
SELECT 'crudos' k, count(*)::text v FROM raw_documents
UNION ALL SELECT 'crudos de medios', count(*)::text FROM raw_documents r JOIN sources s ON s.id=r.source_id WHERE s.clave='medios'
UNION ALL SELECT 'observaciones', count(*)::text FROM observations
UNION ALL SELECT 'eventos', count(*)::text FROM events
UNION ALL SELECT 'eventos que alimentan', count(*)::text FROM events WHERE estado IN ('activo','dudoso')
UNION ALL SELECT 'eventos con >=1 tramo', count(*)::text FROM evento_match m JOIN events e ON e.id=m.event_id WHERE e.estado IN ('activo','dudoso') AND m.tramos>0
UNION ALL SELECT 'amenazas', count(*)::text FROM amenazas
UNION ALL SELECT 'amenazas WATCH+', count(*)::text FROM amenazas WHERE estado<>'INFO'
UNION ALL SELECT 'grupos candidatos', sum(grupos)::text FROM alertas_corridas
UNION ALL SELECT 'alertas emitidas', count(*)::text FROM alertas
UNION ALL SELECT 'alertas entregadas', count(entregada_en)::text FROM alertas
UNION ALL SELECT 'respuestas humanas', count(*)::text FROM alerta_respuestas
UNION ALL SELECT 'impactos filas', count(*)::text FROM impactos
UNION ALL SELECT 'impactos episodios', count(DISTINCT (tramo_id,hecho_id))::text FROM impactos
UNION ALL SELECT 'impactos firmados', count(verificado_por)::text FROM impactos
UNION ALL SELECT 'impactos sin_impacto', count(*)::text FROM impactos WHERE consecuencia='sin_impacto'
UNION ALL SELECT 'afirmaciones_completitud', count(*)::text FROM afirmaciones_completitud
UNION ALL SELECT 'backtest calculable', count(*) FILTER (WHERE calculable)::text FROM backtest_corridas;
```

---

## Dónde se CORTA la cadena

Un eslabón cortado es uno donde el dato entra y no sale, o sale transformado en algo que no se puede verificar. Hay **nueve**.

### Corte 1 — El backtest no tiene puerto de entrada. `afirmaciones_completitud` sólo la escriben los tests.

El más grave, porque no lo cura el tiempo. `completitud_afirmada` (`backtest.py:533`) exige una fila HUMANA que cubra **entera** la ventana pedida; si no hay, todas las métricas se bloquean con `completitud_del_corpus_no_afirmada` — y eso aplica a las **seis**, no sólo al recall (`_motivos_de_blooqueo`, `backtest.py:944-978`).

```sql
SELECT count(*) FROM afirmaciones_completitud;  -- 0
```

```bash
grep -rn "afirmaciones_completitud" ingest web db --include="*.py" --include="*.ts" --include="*.tsx" --include="*.sql"
# backtest.py:80,549,554,560   -> sólo LEE
# db/migrations/061_...:150    -> la crea
# tests/test_backtest.py:253,267,280 -> los únicos INSERT del repo
# tests/test_auditoria_datos.py:218  -> la audita en 0
```

**No existe comando de CLI, ni pantalla, ni job que escriba en esa tabla.** Los únicos `INSERT` del repositorio están en la suite de tests. El handoff dice *"el backtest hay que dejarlo acumular... no hay nada que programar hasta que haya 42 días de historia"*, y eso es cierto para `historia_insuficiente`; pero el 1 de octubre de 2026, con 46 días de historia, el backtest va a seguir devolviendo `calculable = false` con el mismo segundo motivo, porque nada en producción puede afirmar la completitud. La cadena termina en una tabla que sólo los tests saben llenar.

### Corte 2 — El eslabón "una persona mira el evento" no existe: 0 de 633.

```sql
SELECT count(*), count(*) FILTER (WHERE revisado_por_humano), count(veredicto_humano) FROM events;
-- 633 | 0 | 0
```

Cuatro columnas, un enum (`veredicto_humano`) y una pantalla (`web/app/revision/page.tsx`) sin una sola fila. Consecuencia: `estado_evento = 'desmentido'` es inalcanzable, y `dedup.recalcular_evento` lo sabe — su `CASE` (`dedup.py:1239-1242`) sólo mueve entre `activo` y `dudoso` porque *"un `desmentido` es veredicto humano: no se deriva"*. El estado existe y nada puede producirlo. La decisión de no cablearlo está escrita y es razonable (`page.tsx:14-18`); el hueco es real igual.

### Corte 3 — Ninguna alerta salió del sistema: 0 de 75 entregadas.

```sql
SELECT entrega, count(*), count(entregada_en) FROM alertas GROUP BY 1;
-- sin_canal | 75 | 0
```

`enviar_webhook` (`alertas.py:599`) necesita `ALERTAS_WEBHOOK_URL` y no hay ninguna configurada. Está bien que la alerta se registre igual — *"sin URL la alerta se registra igual"* — pero el eslabón "la alerta llega a alguien" tiene 0 de 75, incluidas las **27 CRITICAL**. Todo lo que viene después (la respuesta, el impacto manual, la verdad de campo) depende de que un humano abra el CLI por su cuenta.

### Corte 4 — La señal alta por cálculo propio acaba de nacer y son 9 filas de 314.837.

Esto **cambió hoy**. La premisa de partida ("las 295 CRITICAL son 100 % `forzada_por_cierre`, el máximo propio es 0,681") ya no se sostiene:

```sql
SELECT estado, count(*) n, sum(forzada_por_cierre::int) forzadas, round(max(probabilidad),4) maxp
  FROM amenazas GROUP BY estado;
-- CRITICAL | 1920 | 1911 | 1.0000

SELECT id, tramo_id, ventana_horas, calculado_en, probabilidad, composicion
  FROM amenazas WHERE estado='CRITICAL' AND NOT forzada_por_cierre ORDER BY probabilidad DESC;
-- 315933..317375 | 7384 (RP190 km 0-10) | 6,12,24,72,168 | 2026-08-17 12:44:24 | 0.960 | mixta
-- 316224,316225  | 6067,6068 (RP145S)   | 24             | 2026-08-17 12:44:24 | 0.863 | solo_origen_oficial
-- 316226,316227  | 6069,6071 (RP145S)   | 24             | 2026-08-17 12:44:24 | 0.850 | solo_origen_oficial
```

**Las 9 nacieron en la misma corrida, la de 12:44:24 de hoy, y no existen en ninguna de las 79 anteriores.** El eslabón existe, pero con n=9 sobre 314.837 (0,003 %) y una sola corrida de vida, no se puede afirmar que el motor produzca señales altas: se puede afirmar que hoy produjo nueve. El techo por estado sigue siendo apretado: WATCH máx 0,631 (umbral WARNING 0,65), WARNING máx 0,827 (umbral CRITICAL 0,85).

### Corte 5 — La corroboración que abre el WATCH puede ser pronóstico sobre pronóstico.

Este es el corte más silencioso, porque el dato **sí sale** — sale transformado en algo que no dice lo que parece.

`aporte_evento` asigna `rol = "reporte"` a todo evento, **hardcodeado** (`probabilidad.py:1009`), con el comentario *"un evento es siempre un REPORTE: alguien en el terreno afirma que está pasando"*. Pero los eventos de `smn_cap`, `smn_acp` y `shn` son **avisos meteorológicos**: el propio evento lleva `naturaleza_ventana = 'pronosticada'`.

```sql
SELECT e.naturaleza_ventana, count(*) filas, count(DISTINCT ae.amenaza_id) amenazas
  FROM amenaza_evidencia ae JOIN events e ON e.id = ae.event_id
 WHERE ae.rol = 'reporte' GROUP BY 1 ORDER BY 2 DESC;
-- observada     41209 | 32443
-- pronosticada  28609 | 19001
-- desconocida    1010 |   935
```

**28.609 de 70.828 filas con `rol = 'reporte'` (40,4 %) salen de eventos cuya ventana es pronosticada**, y afectan a 19.001 amenazas. Eso no es cosmético: la corroboración entre roles es el **único camino donde la corroboración SUBE la probabilidad**, y es la exigencia que deja pasar un WATCH a alerta (`pasa_exigencias`, `alertas.py:325`).

La amenaza 315933 —el 0,960 CRITICAL del corte 4— es exactamente este caso. Su desglose:

```sql
SELECT jsonb_pretty(senales) FROM amenazas WHERE id = 315933;
-- "nieve": { "base": 0.8, "nivel": "rojo", "aporte": 0.96,
--            "roles": ["pronostico","reporte"],
--            "motivo": "corroborada_por_rol_independiente",
--            "senales": ["alerta_smn","clima_nieve","evento_nieve_hielo"] }
-- ... "senal":"evento_nieve_hielo", "rol":"reporte", "fuentes":["smn_cap"],
--     "naturaleza":"pronosticada", "horas_antelacion":2.3
```

El `0,96` está *"corroborado por rol independiente"*, y los dos roles son el pronóstico de nieve de Open-Meteo y **el aviso de nieve del SMN**, o sea dos pronósticos del mismo fenómeno. Nadie miró la ruta. El código conserva el dato que lo delata (`naturaleza: pronosticada` viaja en el detalle), así que es auditable — pero ninguna métrica lo cuenta.

Sobre las alertas que llegaron a un humano:

```sql
SELECT count(DISTINCT al.id) FROM alertas al
  JOIN alerta_amenaza aa ON aa.alerta_id = al.id
  JOIN amenaza_evidencia ae ON ae.amenaza_id = aa.amenaza_id
  JOIN events e ON e.id = ae.event_id
 WHERE al.corroborada AND ae.rol='reporte' AND e.naturaleza_ventana='pronosticada';
-- 13
```

**13 de las 44 alertas corroboradas (29,5 %)** tienen su rol `reporte` provisto por un pronóstico. Como el `WATCH` sin corroboración no alerta, esas 13 pasaron el filtro por una corroboración que no es un segundo ojo.

### Corte 6 — El catálogo de verdad y el motor no hablan del mismo fenómeno.

`impactos.fenomeno` es el fenómeno **medido** en la ventana; el motor emite un fenómeno **causal**. Los dos vocabularios casi no se tocan:

```sql
SELECT 'evidencia (motor)' capa, fenomeno, count(*) n FROM amenaza_evidencia WHERE fenomeno IS NOT NULL GROUP BY 1,2
UNION ALL SELECT 'impactos (verdad)', fenomeno, count(*) FROM impactos GROUP BY 1,2 ORDER BY 1, 3 DESC;
-- evidencia (motor) | lluvia         132477
-- evidencia (motor) | fuego          118522
-- evidencia (motor) | nieve           73845
-- evidencia (motor) | viento          58179
-- evidencia (motor) | bloqueo         39775
-- evidencia (motor) | crecida         23109
-- evidencia (motor) | visibilidad      1938
-- impactos (verdad) | rafaga           6127
-- impactos (verdad) | lluvia           6127
-- impactos (verdad) | nieve            6127
-- impactos (verdad) | temperatura_min  6127
-- impactos (verdad) | visibilidad      6076
-- impactos (verdad) | sin_medicion     1197
-- impactos (verdad) | reporte_vial        1
-- impactos (verdad) | bloqueo             1
```

- **`fuego`: 118.522 filas de evidencia (20,7 % de toda la evidencia del sistema, y el único fenómeno con los tres roles cubiertos) contra 0 filas de impacto.** No hay una sola fila en el catálogo contra la cual validar el fenómeno mejor instrumentado del motor.
- **`crecida`: 23.109 filas de evidencia, 0 impactos.**
- **`bloqueo`: 39.775 de evidencia, 1 impacto** — y es el manual.
- **`temperatura_min`: 6.127 impactos (19,3 % del catálogo), 0 evidencia.** El motor no tiene fenómeno de temperatura (`FENOMENOS`, `probabilidad.py:205-213`): esas 6.127 filas no pueden ser predichas ni por accidente.

El único puente declarado es `FENOMENO_A_IMPACTO = {"viento": "rafaga"}` (`alertas.py:87`): un mapeo de un solo par.

`backtest._leer_impactos` (`backtest.py:453`) conoce el problema y lo esquiva: lee `detalle->>'tipo_evento'` en vez de `fenomeno`, con el comentario explícito de que *"`fenomeno` no lo es \[el eje causal]"*. Pero entonces el eje causal se vuelve el tipo del evento, y ahí aparece el corte 7.

### Corte 7 — El denominador del backtest es obra pública; el numerador es meteorología.

```sql
SELECT detalle->>'tipo_evento' tipo_hecho, consecuencia,
       count(DISTINCT (tramo_id, hecho_id)) episodios
  FROM impactos WHERE hecho_id IS NOT NULL GROUP BY 1,2 ORDER BY episodios DESC;
-- agua_sobre_calzada | precaucion    | 2056
-- viento_fuerte      | precaucion    | 1747
-- nieve_hielo        | precaucion    | 1242
-- obra               | restriccion   | 1072
-- corte_parcial      | corte_parcial |  641
-- corte_total        | corte_total   |  509
-- frontera_cerrada   | corte_total   |   42
-- frontera_demora    | restriccion   |    9
-- accidente          | precaucion    |    6
```

`CONSECUENCIA_MINIMA = 'restriccion'` (`backtest.py:186`), así que `clasificar_verdad` (`backtest.py:587`) descarta todo lo que sea `precaucion`. Resultado: los **5.051 episodios de `agua_sobre_calzada` + `viento_fuerte` + `nieve_hielo`** — o sea **exactamente los fenómenos que el motor predice** — quedan fuera del denominador. Lo que queda dentro está dominado por **`obra`: 1.072 de 2.274 (47,1 %)**, obra pública programada, que el motor no infiere de ninguna serie meteorológica. Su recall medido: **32/1.072 = 3,0 %**.

O sea: el backtest le pide al motor que anticipe lo que no puede (obra) y descarta lo que sí ve (precaución meteorológica). No es un error del backtest —`precaucion` no es un impacto de despacho— es que las dos mitades del catálogo se llenaron desde distintos lados de la cadena y no se encuentran.

### Corte 8 — El acierto se empareja por tramo y tiempo, nunca por causa.

`desenlace_de_amenaza` (`backtest.py:920`) es de siete líneas y ahí está todo:

```python
ini, fin = amenaza["desde"] - gracia, amenaza["hasta"] + gracia
if any(_solapa(e, ini, fin) for e in positivos): return 1
```

`_solapa` (`backtest.py:915`) compara sólo ventanas temporales, y los `positivos` ya vienen filtrados por `tramo_id`. **No hay ninguna condición sobre el fenómeno.** Una amenaza de `fuego` cuenta como acierto si en ese tramo, en esa ventana ±6 h, hubo cualquier impacto de cualquier causa. Combinado con el corte 6 (0 impactos de fuego), los **368/1.087 "aciertos" de fuego** del backtest son fuegos predichos emparejados con impactos de obra, agua o corte. El propio backtest cuenta 1.228 de 1.378 unos como **circulares** (89,1 %) por otros dos criterios —forzados por cierre (470) y resueltos por el mismo hecho de su evidencia (758)—, pero el desacople de fenómeno no está entre ellos y no se cuenta.

### Corte 9 — Dos políticas escritas que nadie ejecuta.

- **`purgar_evidencia_amenazas()`** (`034:50`): definida en la base, cero llamadores en todo el repo. `amenaza_evidencia` tiene 556.063 filas de INFO sin purgar (97,1 % de la tabla) y crece ~335 k/día. La mitad en escritura del criterio de retención funciona; la mitad en limpieza es una función huérfana.
- **El backtest no está en el scheduler.** `ingest/scheduler.py` registra seis jobs (`marcar_vencidos`, `amenazas`, `impactos`, `alertas`, `sincronizar_fuentes`, `heartbeat`) y ninguno es el backtest. Las dos filas de `backtest_corridas` son de un `cli.py` a mano el 16 de agosto. Nada mide automáticamente si el motor acierta.

---

## Los triggers, y el motivo escrito de cada uno

Doce triggers no internos. La regla del proyecto: se usa trigger cuando el dato tiene que escribirse en **la misma transacción** que lo causa, o cuando la tabla se toca desde demasiados lugares para confiar en que todos se acuerden.

```sql
SELECT c.relname tabla, t.tgname trigger, p.proname funcion
  FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid
 WHERE NOT t.tgisinternal ORDER BY c.relname, t.tgname;
```

| Trigger | Tabla | Motivo escrito |
|---|---|---|
| `trg_raw_documents_inmutable` (`006:28`) | `raw_documents` | *"Inmutable: no se modifica ni se borra"*. Es una guarda, no un derivado: hace `RAISE EXCEPTION`. |
| `tr_events_revision` (`053:489`) | `events` | *"`events` se actualiza EN SU LUGAR... la pregunta que define un backtest es «¿qué sabía el sistema en el momento T?»"*. Trigger porque `events` se toca desde seis lugares. |
| `tr_amenaza_evidencia_revision` (`054:148`) | `amenaza_evidencia` | Fija **qué versión** del evento usó el motor. *"El JOIN por `event_id` le devuelve el evento de HOY... la fuga de información futura que invalida una medición de precisión"*. |
| `tr_events_match_alta` (`074:299`) · `tr_events_match_geom` (`074:311`) | `events` | El match es función pura de la geometría; en trigger se escribe en la misma transacción, *"así que no hay ventana en la que la pantalla muestre un match viejo como si fuera de ahora"*. Y bajó `/cobertura` de 41 s a 1,3 s. |
| `tr_events_match_localidad` (`077:370`) | `events` | Migración 077: la localidad decide la continuidad vial del paso, así que cambiarla tiene que recalcular el match. |
| `tr_observations_match_alta` (`074:325`) · `_geom` (`074:332`) | `observations` | Igual que arriba. 35 de los 41 s de `/cobertura` eran un `EXISTS` contra `red_vial` por observación. |
| `tr_paso_continuidad_match` (`077:397`) | `paso_continuidad_vial` | *"Un paso terrestre y un puerto de barcaza no son el mismo hecho vial"*. Clasificar un paso a mano cambia el radio aplicable, y el match tiene que enterarse en el acto. |
| `tr_red_vial_toca_match` (`074:352`) | `red_vial` | `FOR EACH STATEMENT`. Marca `match_geo_meta.red_vial_tocada_en`: un `red-vial cargar` invalida todo el match y `/cobertura` avisa mientras se reconstruye. |
| `tr_weather_samples_punto` (`075:89`) | `weather_samples` | Mantiene `puntos_clima`, el catálogo indexado de posiciones distintas, para no volver a hacer el `DISTINCT` sobre 270.298 filas en cada lectura. |
| `tr_sources_linaje_raiz` (`067:75`) | `sources` | *"Un espejo no es un testigo nuevo"*: por defecto `linaje_raiz = clave`, para que `fadeeac` como espejo de `dvba` no sume `bonus_fuente_extra` indebido. |

**Lo que NO es trigger, y por qué importa:** `evento_tramo`/`evento_match` los mantiene el trigger, pero **quién decide qué evento entra al motor** es Python (`_leer_eventos_activos`, `probabilidad.py:2772`). Y la asimetría deliberada de la migración 077: el recupero por radio de frontera **no se extendió a `observacion_match`**, porque llevarlo ahí obligaría a resolver la continuidad por `observations.event_id → events.localidad`, o sea **por un FK mutable** que la dedup re-vincula sin que el trigger de `observations` se entere. Cuesta 7 filas medidas, y *"un match que se desactualiza en silencio es peor que 7 filas de menos"*.

---

## Las invariantes, ubicadas en la cadena

| Invariante | Eslabón | Dónde vive | Qué se rompe si se viola |
|---|---|---|---|
| `raw_documents` es inmutable | 0 | trigger `006:19,28` | `reprocess` deja de ser reproducible; `event_revisiones` pierde su ancla documental |
| `reprocess` no es un hecho nuevo | 1–2 | `runner.py:731-798`, `dedup.py:930`, `revisiones.py:40` | resucita `vencidos` (crudo 25 → eventos 182/439/441), la confianza salta +0,2, y el backtest cuenta relecturas como cambios del mundo |
| no se cierra lo que todavía no ocurrió | 2 | `dedup.py:1359,1398` | se borran los 63 anuncios y pronósticos con ventana futura, que son la métrica de anticipación |
| un evento sin observaciones se borra | 2 | `dedup.py:862` | 970 de 1.144 cáscaras rompían toda tasa base en `stats` |
| `motivo = 'backfill'` no es un estado observado | 2b | `053`, filtro en `backtest.py:318` | el backtest mide su propio backfill; hoy son 468 de 1.353 revisiones |
| `distancia_m` NULL con fila presente = más lejos que el tope | 3 | `evento_match`, `077:178` | se confunde "no llega" con "no medimos" |
| `desconocida` ≠ ausencia de fila | 3 | `paso_continuidad_vial`, `077` | un paso sin clasificar recibiría trato especial en vez de la falla segura |
| la ventana de amenaza siempre arranca ahora | 4 | `probabilidad.py:5460,5510` | el motor no se puede interrogar retroactivamente; verificado 314.837/314.837 |
| el estado sale sólo de la probabilidad | 4 | `probabilidad.py:2718`, `anotar_riesgo` `:2465` | la exposición contaminaría el estado y la probabilidad deja de ser verificable |
| una amenaza forzada por cierre no es una predicción | 4 | `forzada_por_cierre`, `probabilidad.py:2614` | 1.911 de 1.920 CRITICAL se leerían como acierto del modelo |
| `cobertura_degradada` NULL ≠ False | 4 | `probabilidad.py:5890` | "no miramos si mirábamos" se leería como "mirábamos" |
| `riesgo = None` sin exposición, no 0 | 6 | `probabilidad.py:2450` | 267.479 amenazas se hundirían al fondo del ranking con un cero que nadie midió |
| una ausencia de alerta no autoriza el despacho | 7 | `alertas.py:80` | el silencio se lee como vía libre; con 0 de 75 entregadas, todo es silencio |
| la ausencia de una fila de impacto NO es un 0 | 9 | `backtest.py:920` | el denominador del Brier se multiplica por cinco y la calibración mejora sola |
| lead time sobre `primera_vez_visto` no es lead time | 9 | `backtest.py:1014` | los 140 valores de mediana 4,34 h se publicarían como anticipación real |
| 0 km se publica con `tramos_marcados` | 9 | `backtest.py:1125` | acertar marcando 17 tramos (170 km) se leería como puntería |
| `probabilidad_ocurrencia` NULL no es 0 ni 1 | 2,4 | `probabilidad.py:1066-1070` | el factor se aplicaría donde nadie informó nada |

---

## Cómo re-medir todo esto

```bash
cd /Users/sebpelella/logisticaapp
git log -1 --format=%h                                    # commit de referencia
psql -p 5433 -d observatorio -f <la consulta del embudo>  # el cuadro entero
cd ingest
uv run cli.py cobertura                                   # eslabón 3 y cobertura de red
uv run cli.py impactos no-impactos --dry-run              # eslabón 8, mitad negativa
uv run cli.py backtest correr --desde 2026-07-01 --no-guardar   # eslabón 9, seis métricas
uv run pytest -m auditoria                                # los goldens sobre datos reales
```

Los tres comandos son read-only (`--dry-run` / `--no-guardar`). El único efecto lateral posible de un `--dry-run` en este proyecto es el contador mensual de TomTom y el registro de un gasto de LLM ya consumido (`runner.py:280-336`), y ninguno de los tres lo toca.
