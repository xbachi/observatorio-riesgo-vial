# PLAN — MVP Observatorio de Riesgo Vial Argentina

Etapas, en orden. Cada una termina con commit y `ingestion_runs` limpio.

| # | Etapa | Contenido |
|---|-------|-----------|
| 0 | Bootstrap | uv + PostGIS local, git, repo GitHub, `.env.example`, skeleton `ingest/` y `web/` |
| 1 | Esquema | `db/migrations/*.sql`: enums, `corredores`, `sources`, `ingestion_runs`, `raw_documents`, `observations`, `events`, `api_call_counters`, `extraction_failures`, `weather_samples`, seeds. `core/modelos.py`, `core/db.py`, configs yaml |
| 2 | Núcleo | `core/geo.py`, `core/confianza.py`, `core/dedup.py` (con tests), `core/llm.py`, `core/runner.py`, `cli.py`, `scheduler.py` |
| 3 | TomTom | Etapa A del brief: por bbox, 60 min 05–21 ART, contador con tope, `MAPEO.md` |
| 4 | Dashboard | Feed, Mapa, Salud de fuentes, Cola de revisión, Métricas. Password simple |
| 5 | Vialidad Nacional | Etapa B: HTML/PDF crudo, reglas + LLM, cada 30 min |
| 6 | Provincias | Etapa C: Santa Fe, Córdoba, Buenos Aires. `FUENTE.md` antes de scrapear |
| 7 | Medios RSS | Etapa D: `medios.yaml`, filtro → Haiku → Sonnet, costo por corrida |
| 8 | Clima | Etapa E: Open-Meteo por puntos cada ~50 km, `weather_samples`, cada 3 h |
| 9 | Cierre | README, CLAUDE.md, `stats`, push |
| — | Investigación | `docs/fuentes_candidatas.md`: SMN, INA, Hidrografía Naval, pasos fronterizos, estacionamiento de camiones. Veredicto vale/no vale |

## Decisiones acordadas
- DB local Postgres + PostGIS (sin Docker). Migraciones SQL puras, portables a Supabase.
- Front lee Postgres directo con `postgres` (postgres.js) vía `web/lib/db.ts`; se reemplaza por `supabase-js` al migrar.
- Deps Python extra a la lista: `pyyaml`, `python-dotenv`, `apscheduler`, `psycopg[binary]`, `anthropic`, `pytest` (dev). CLI con `argparse`.
- Web sin librería de gráficos (SVG a mano). Solo `next`, `tailwind`, `shadcn/ui`, `maplibre-gl`, `postgres`.
- Tablas auxiliares: `corredores`, `api_call_counters`, `extraction_failures`, `weather_samples`. `sources.categoria_confianza`.
- Todo el MVP de corrido; se para solo ante bloqueos reales.
