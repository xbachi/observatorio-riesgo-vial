# CLAUDE.md — Observatorio de Riesgo Vial Argentina (MVP)

## Qué es
Observatorio **interno** que ingiere fuentes sobre el estado de rutas en 3 corredores (`c1` Rosario–Córdoba RN9; `c2` Rosario–Bahía Blanca RN33/RN35; `c3` Accesos AMBA), las normaliza y las muestra en un dashboard. Objetivo: ver qué devuelve cada fuente, con qué calidad, latencia, errores y costo, y medir cuántos eventos se **anticipan** (`primera_vez_visto < vigencia_desde`).

**Fuera de alcance (no dejar preparado):** riesgo/scoring, viajes/camiones/flotas/clientes, multi-tenant, app chofer, push/WhatsApp, GPS/TMS, facturación, E2E/CI.

## Stack
- `ingest/` Python 3.12 con `uv`. `httpx`, `selectolax`/`bs4`, `pdfplumber`, `feedparser`, `shapely`, `pydantic` v2, `psycopg` (SQL directo, **sin ORM**), `anthropic`, `APScheduler`, `pyyaml`, `python-dotenv`. CLI con `argparse`.
- `web/` Next.js 15 App Router + TS + Tailwind 4 + shadcn/ui + MapLibre GL (tiles OSM). Lee Postgres directo con `postgres` (postgres.js) desde Server Components/Actions vía `web/lib/db.ts` (reemplazable por `supabase-js` al migrar a Supabase). Sin librería de gráficos: SVG a mano.
- DB: PostgreSQL 17 + PostGIS local (brew, puerto 5433; el 14 del sistema no tiene PostGIS). Migraciones SQL puras en `db/migrations/NNN_*.sql`, aplicadas por `uv run cli.py db migrate` (tabla `schema_migrations`). Portables a Supabase.
- LLM: `claude-haiku-4-5` para clasificar, `claude-sonnet-4-6` para extraer. Prompts en `ingest/prompts/*.md`. Precios en `ingest/config/precios_llm.yaml`.
- Sin Docker, sin Redis/Celery, sin API intermedia. **Preguntar antes de agregar dependencias.**

## Modelo de datos (resumen)
`sources` → `ingestion_runs` (una fila por corrida, nunca borrar) → `raw_documents` (crudo, `contenido_hash` único, nunca borrar/modificar) → `observations` (lo que UNA fuente dice de UN hecho) → `events` (hecho consolidado; `estado` activo|vencido|desmentido|dudoso, nunca se borra). **Única excepción**: un evento que quedó sin NINGUNA observación se borra (`core/dedup.eliminar_eventos_huerfanos`). No es un hecho reportado sino residuo técnico de `reprocess` —nadie lo sostiene, la evidencia sigue en `raw_documents`— y cerrarlo como `vencido` no alcanzaba: `stats` cuenta sobre `events` sin filtrar estado y esas cáscaras (970 de 1.144) rompían toda tasa base.
Auxiliares: `corredores` (bboxes + traza), `api_call_counters` (tope TomTom), `extraction_failures` (JSON LLM inválido), `weather_samples` (clima, no son eventos; una fila por punto/hora **y corrida**: la predicción y la observación conviven, ver migración 025), `red_vial` (tramos fijos de 10 km, la unidad espacial estable a la que se le acumulan frecuencias; `cli.py red-vial cargar`, ver migración 024), `schema_migrations`.
Enums Postgres: `tipo_evento`, `severidad`, `sentido`, `estado_evento`, `estado_run`, `tipo_fuente`, `extraido_por`, `veredicto_humano`, `categoria_confianza`.
Todo `timestamptz`; TZ de negocio `America/Argentina/Buenos_Aires`. `geom` es `geography`.

## Reglas de negocio
- Dedup (`core/dedup.py`): misma `ruta` + solape km ±15 + solape de vigencia ⇒ mismo evento.
- Confianza (`core/confianza.py`, pesos en `config/confianza.yaml`): base por categoría de fuente (oficial 0.7, tomtom 0.6, medio 0.4, gremial 0.5); +0.15 por fuente independiente extra (tope 0.95); ×probabilidad de ocurrencia si todas las fuentes la informan; −0.2 si >24 h sin actualizar; −0.3 si otra fuente contradice.
- Contradicción (`core/dedup.detectar_contradicciones`): dos fuentes **distintas** que describen el mismo hecho con tipos **operacionalmente incompatibles** (tabla `tipos_incompatibles` del YAML: uno afirma tránsito imposible, el otro posible). Misma fuente en dos momentos = actualización, no contradicción. Se guarda el detalle (quién discrepa con quién) en `events.contradicciones` (jsonb). Como la dedup separa por `tipo`, la detección cruza además los eventos hermanos del mismo hecho (caso Pino Hachado: GNA `frontera_cerrada` vs Chile `frontera_demora`).
- Probabilidad de ocurrencia: sólo TomTom informa una probabilidad real (`probabilityOfOccurrence`), hoy metida en `observations.confianza_extraccion` por falta de campo propio. En las fuentes con LLM ese campo significa otra cosa (confianza del extractor en su lectura) y **no se mezclan**: la lista de fuentes que informan probabilidad está en `fuentes_probabilidad_ocurrencia` (YAML).
- Vencimiento: `vigencia_hasta` pasada, o sin fin y >6 h sin reporte ⇒ `vencido`.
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
uv run scheduler.py
cd web && pnpm dev
```
