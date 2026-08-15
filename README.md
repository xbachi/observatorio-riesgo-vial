# Observatorio de Riesgo Vial Argentina — MVP

Observatorio interno: ingiere fuentes dispersas sobre el estado de rutas en tres corredores, las normaliza a `observations`/`events` y las muestra en un dashboard.

## Requisitos
- Postgres 14+ con PostGIS (local vía brew) — `createdb observatorio`
- `uv` (Python 3.12) y `pnpm` (Node 20)
- `.env` en la raíz (copiar de `.env.example`)

## Correr
```bash
# 1) ingesta + scheduler
cd ingest && uv run cli.py db migrate && uv run scheduler.py
# 2) dashboard
cd web && pnpm dev
```

Ver `PLAN.md` (etapas) y `CLAUDE.md` (arquitectura y convenciones).
