# CLAUDE.md — Observatorio de Riesgo Vial Argentina (MVP)

## Qué es
Observatorio **interno** de alcance **nacional** que ingiere fuentes públicas sobre el estado de las rutas de todo el país (incluidos pasos fronterizos), las normaliza, **infiere probabilidad de disrupción por tramo** y lo muestra en un dashboard. Objetivo: ver qué devuelve cada fuente —con qué calidad, latencia, errores y costo— y medir cuántos hechos se **anticipan** (`ocurrido_desde − primera_vez_visto` sobre ventanas `anunciada` o `pronosticada`).

Los 3 corredores originales (`c1` Rosario–Córdoba RN9; `c2` Rosario–Bahía Blanca RN33/RN35; `c3` Accesos AMBA) siguen existiendo como **etiqueta**, no como límite: el 80 % de lo que se ingiere cae fuera de ellos. La unidad espacial real es `red_vial`.

**Fuera de alcance (no dejar preparado):** viajes/camiones/flotas/clientes, multi-tenant, app chofer, push/WhatsApp, GPS/TMS, facturación, E2E/CI.

## Stack
- `ingest/` Python 3.12 con `uv`. `httpx`, `selectolax`/`bs4`, `pdfplumber`, `feedparser`, `shapely`, `pydantic` v2, `psycopg` (SQL directo, **sin ORM**), `anthropic`, `APScheduler`, `pyyaml`, `python-dotenv`. CLI con `argparse`.
- `web/` Next.js 15 App Router + TS + Tailwind 4 + shadcn/ui + MapLibre GL (tiles OSM). Lee Postgres directo con `postgres` (postgres.js) desde Server Components/Actions vía `web/lib/db.ts` (reemplazable por `supabase-js` al migrar a Supabase). Sin librería de gráficos: SVG a mano.
- DB: PostgreSQL 17 + PostGIS local (brew, puerto 5433; el 14 del sistema no tiene PostGIS). Migraciones SQL puras en `db/migrations/NNN_*.sql`, aplicadas por `uv run cli.py db migrate` (tabla `schema_migrations`). Portables a Supabase.
- LLM: `claude-haiku-4-5` para clasificar, `claude-sonnet-4-6` para extraer. Prompts en `ingest/prompts/*.md`. Precios en `ingest/config/precios_llm.yaml`.
- Sin Docker, sin Redis/Celery, sin API intermedia. **Preguntar antes de agregar dependencias.**

## Modelo de datos (resumen)
`sources` → `ingestion_runs` (una fila por corrida, nunca borrar) → `raw_documents` (crudo, `contenido_hash` único, nunca borrar/modificar) → `observations` (lo que UNA fuente dice de UN hecho) → `events` (hecho consolidado; `estado` activo|vencido|desmentido|dudoso, nunca se borra). **Única excepción**: un evento que quedó sin NINGUNA observación se borra (`core/dedup.eliminar_eventos_huerfanos`). No es un hecho reportado sino residuo técnico de `reprocess` —nadie lo sostiene, la evidencia sigue en `raw_documents`— y cerrarlo como `vencido` no alcanzaba: `stats` cuenta sobre `events` sin filtrar estado y esas cáscaras (970 de 1.144) rompían toda tasa base.
**Tres capas que no se mezclan nunca**, y confundirlas destruye la métrica de anticipación:
- **Medición** — no es un hecho ni una inferencia. `weather_samples` (grilla nacional de 0,35° sobre `red_vial` + estaciones de `tiepre`; la predicción y la observación conviven, clave `(fuente, lat_r, lon_r, medido_en, emitido_en)`, ver migraciones 025/040/042), `niveles_rio` (ANA Brasil, medición aguas arriba con tiempo de propagación), `pronostico_caudal` (GloFAS vía Open-Meteo, filtrar **siempre** `WHERE NOT sospechoso`).
- **Hecho reportado** — `observations` → `events`, con `event_revisiones` (migración 053) como historial: `events` se actualiza EN SU LUGAR, así que sin esa tabla no se puede responder *qué sabía el sistema en el momento T*, que es la pregunta que define un backtest. Es bitemporal: `conocido_desde`/`conocido_hasta` son NUESTRO conocimiento (transaction time), distintos de `ocurrido_*`/`vigencia_*` del hecho (valid time). La escribe un **trigger** (`tr_events_revision`), nunca el código Python, porque `events` se toca desde seis lugares. Sólo registra cambios significativos (enums y ejes temporales: cualquiera; números: ≥0,05) + un latido de 24 h. Se consulta con `evento_como_se_veia(event_id, instante)` / `eventos_como_se_veian(instante)` o `cli.py eventos historial|como-se-veia|verificar-revisiones`. `motivo = 'backfill'` **no es un estado observado** (lo reconstruyó la migración con los valores de hoy) y `motivo = 'reproceso'` es un cambio nuestro de lectura, no del mundo: un backtest de cambios reales filtra `motivo IN ('alta','cambio')`.
- **Inferencia propia** — `amenazas` × `red_vial` × ventana (6/12/24/72/168 h), con `amenaza_evidencia` (FK a los eventos y observaciones que la originaron; queda en NULL si la observación se borró después, ver migración 035) y **`event_revision_id`** (migración 054): qué VERSIÓN del evento usó el motor. Sin eso, un backtest que hace JOIN por `event_id` juzga la inferencia con el evento de hoy —información que en el momento de inferir no existía— y no puede juzgar nada en las 47.845 filas cuyo `event_id` ya se perdió. Lo llena el trigger `tr_amenaza_evidencia_revision`, no `core/probabilidad.py`; se lee con la vista `amenaza_evidencia_como_se_veia`. **Las amenazas no se mezclan con `events`.**

Auxiliares: `corredores` (bboxes + traza), `api_call_counters` (tope TomTom), `extraction_failures` (JSON LLM inválido), `red_vial` (20.345 tramos fijos de 10 km anclados al km 0 de cada ruta; es la unidad espacial estable a la que se acumulan frecuencias — `cli.py red-vial cargar`, migración 024. **No cambiar `LARGO_TRAMO_KM`: destruye todo el histórico por tramo**), `mojones_km`, `puentes_limitados`, `aparcaderos`, `celdas_clima` + `tramo_celda_clima` (grilla materializada), `zonas_smn` + `tramo_zona_smn` (las 168 zonas del SMN, que resuelven la regionalización de umbrales porque `red_vial.provincia` es NULL en toda la red nacional), `impactos` (**el catálogo que vincula magnitud con consecuencia; es lo único que no se puede recuperar después y sin él no hay calibración posible**, migración 043), `heartbeats`, `schema_migrations`.

Enums Postgres: `tipo_evento`, `severidad`, `sentido`, `estado_evento`, `estado_run`, `tipo_fuente`, `extraido_por`, `veredicto_humano`, `categoria_confianza`, `naturaleza_ventana`, `estado_amenaza`, `consecuencia_impacto`, `origen_impacto`.

**Ejes temporales separados** (migración 022), y no son intercambiables: `ocurrido_desde`/`ocurrido_hasta` (cuándo pasa el fenómeno) · `publicado_en` (cuándo lo publicó la fuente) · `naturaleza_ventana` (`observada|anunciada|pronosticada|desconocida`) · `capturado_en`/`primera_vez_visto`/`ultima_actualizacion` (cuándo lo supimos nosotros). `vigencia_*` quedó deprecado.
Todo `timestamptz`; TZ de negocio `America/Argentina/Buenos_Aires`. `geom` es `geography`.

## Reglas de negocio
- Dedup (`core/dedup.py`): misma `ruta` + solape km ±15 + solape de vigencia ⇒ mismo evento.
- Confianza (`core/confianza.py`, pesos en `config/confianza.yaml`): base por categoría de fuente (oficial 0.7, tomtom 0.6, medio 0.4, gremial 0.5); +0.15 por fuente independiente extra (tope 0.95); ×probabilidad de ocurrencia si todas las fuentes la informan; −0.2 si >24 h sin actualizar; −0.3 si otra fuente contradice.
- Contradicción (`core/dedup.detectar_contradicciones`): dos fuentes **distintas** que describen el mismo hecho con tipos **operacionalmente incompatibles** (tabla `tipos_incompatibles` del YAML: uno afirma tránsito imposible, el otro posible). Misma fuente en dos momentos = actualización, no contradicción. Se guarda el detalle (quién discrepa con quién) en `events.contradicciones` (jsonb). Como la dedup separa por `tipo`, la detección cruza además los eventos hermanos del mismo hecho (caso Pino Hachado: GNA `frontera_cerrada` vs Chile `frontera_demora`).
- Probabilidad de ocurrencia: va en `observations.probabilidad_ocurrencia` / `events.probabilidad_ocurrencia` (migración 029), **separada** de `confianza_extraccion`, que significa otra cosa (cuánto confía el extractor en su propia lectura). Hoy sólo TomTom informa una probabilidad real. `NULL` = nadie la informa, y **NULL no es 0 ni 1**: el factor no se aplica.
- Identidad de eventos: `events.clave_estable` (migración 038). `reprocess` **re-vincula** por esa clave en vez de destruir y recrear — antes la identidad vivía en `observations.id_externo` y el reproceso borraba esas observaciones justo antes de necesitarlas. Sin identidad estable no hay backtest, ni calibración, ni auditoría.
- `reprocess` **relee un documento; no es un hecho nuevo en el mundo**, y todo lo que se derive de él tiene que respetarlo. Tres consecuencias, las tres medidas y arregladas: (a) **no cambia el estado de un evento** por el solo hecho de releer — reabrir un `vencido` sólo se permite si la evidencia releída todavía lo sostendría (`dedup.evidencia_sostiene_el_evento`, las mismas reglas de `marcar_vencidos` aplicadas a la observación); sin esto, reprocesar el `raw_document` 25 resucitaba los eventos 182, 439 y 441; (b) las observaciones se reinsertan con `creado_en = raw_documents.capturado_en`, no `now()`, o el evento recupera la frescura y **la confianza salta +0,2** al perder la penalidad por desactualización (y además "cuándo leímos esto por primera vez" deja de ser reconstruible); (c) la transacción se marca con `revisiones.marcar_contexto(motivo="reproceso")`, GUC local que leen el trigger de `event_revisiones` y la dedup: un reproceso que no cambia nada no deja ninguna revisión. (d) **también reescribe las series** (`persistir_extra`: `weather_samples`, `condicion_antecedente`, `niveles_rio`…) con el mismo hook que la corrida normal, upsert idempotente, `emitido_en` del documento y `capturado_en = raw_documents.capturado_en` (`SQL_CAPTURADO_EN`, GUC local), no `now()`; quedan afuera los hooks que cierran eventos según lo que falta en el snapshot (`smn_acp`, `shn`, `dnv_obras`: `persistir_extra_en_reproceso = False`), porque un crudo viejo cerraría hoy lo que ese día no existía.
- Alertas (`core/alertas.py`, `config/alertas.yaml`, migración 060): una alerta es un **cambio de estado** de una amenaza (`cambio_significativo`), no una amenaza alta. Umbral WATCH exige corroboración entre roles o cierre confirmado. Webhook opcional por `ALERTAS_WEBHOOK_URL` (https, allowlist de hosts, token sólo en `Authorization`, cuerpo redactado); sin URL la alerta se registra igual. **Una ausencia de alerta no autoriza el despacho.**
- Vencimiento: `vigencia_hasta`/`ocurrido_hasta` pasada, o sin fin y >6 h sin reporte, o **>48 h sin ningún reporte aunque haya declarado un fin lejano** (`horas_abandono_sin_reporte`) ⇒ `vencido`. Salvaguarda innegociable: **no se cierra lo que todavía no ocurrió** (`ocurrido_desde` en el futuro), o se borrarían los anuncios y pronósticos que sostienen toda la métrica de anticipación.
- Umbrales meteorológicos: son los **oficiales del SMN**, regionalizados por las 8 regiones del organismo (`config/umbrales_smn.yaml`, `config/zonas_smn.yaml`). Se acumulan en ventanas de 12 h o 24 h **según el umbral y la región** — nunca sobre la ventana entera de la amenaza. Advertencia que tiene que sobrevivir a cualquier refactor: **fuera de la Patagonia son percentil climatológico, no calibrados contra impacto real**, así que un naranja del NEA y uno de Chubut no son la misma afirmación.
- Un **cierre confirmado por autoridad vial** fuerza `CRITICAL` sin pasar por el modelo, con guarda de compatibilidad de ruta (sin ella, el 35 % de los bloqueos duros caía sobre un tramo de otra ruta a menos de 2 km).
- LLM: JSON estricto validado con Pydantic; 1 reintento y luego `extraction_failures`. Campos ausentes ⇒ `null`. **Nunca inferir km ni horarios.**
- `--dry-run`: corre el pipeline, imprime, no escribe en DB, no llama a Sonnet. Única excepción: el contador mensual de TomTom sí se persiste, porque la llamada a la API se hace igual y consume cuota (ver `sources/tomtom/MAPEO.md`).
- TomTom: por `tomtom_bboxes` de corredor (12 cajas de ≤9.500 km²), cada 180 min 05–21 ART ⇒ 2.160 llamadas/mes; contador mensual persistido con tope (`TOMTOM_TOPE_MENSUAL`, default 2300) que desactiva la fuente. Mapeo y presupuesto en `sources/tomtom/MAPEO.md`.

## Convenciones
- Todo en castellano (tablas, campos, variables, comentarios, UI). Inglés solo donde es idiomático del lenguaje.
- Commits chicos, mensajes en castellano.
- Tests solo en `core/confianza.py`, `core/dedup.py`, `core/geo.py` (`uv run pytest`).
- Config editable en `ingest/config/*.yaml`; secretos en `.env` (raíz).
- Cada fuente nueva: `sources/<fuente>/FUENTE.md` antes del scraper.

## Comandos
```bash
cd ingest && uv run cli.py db migrate
uv run cli.py run --source tomtom --corredor c1 [--dry-run]
uv run cli.py run --all | reprocess --raw-document <id> | stats --desde YYYY-MM-DD | sources list
uv run cli.py cobertura                      # qué datos faltan, por tramo y por fuente
uv run cli.py mojones cargar | red-vial cargar | puentes cargar
uv run cli.py amenazas calcular [--ventana 6|12|24|72|168] [--dry-run]
uv run cli.py impactos registrar | impactos backfill --desde YYYY-MM-DD
uv run cli.py reanalisis cargar --desde YYYY-MM-DD --hasta YYYY-MM-DD [--celdas N] [--todas]  # backfill de clima historico (ERA5)
uv run cli.py alertas evaluar | alertas listar | alertas responder --alerta N --decision ... --que-paso ...   # alerta = cambio de estado; la respuesta humana alimenta `impactos` (origen manual)
uv run cli.py backtest correr --desde YYYY-MM-DD [--hasta ...] [--no-guardar]  # detección/predicción/acierto por separado; excluye revisiones `backfill`
uv run cli.py eventos historial|como-se-veia|verificar-revisiones
uv run scheduler.py                          # o supervisado: ops/observatorio.scheduler.plist
cd web && pnpm dev
```

El scheduler tiene que correr **supervisado** (launchd con `KeepAlive`), no a mano: la fuente `tiepre` publica un archivo que se borra al día siguiente y **no tiene backfill posible**. Cada hora que el scheduler no corre se pierde para siempre.
