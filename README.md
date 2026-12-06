# Observatorio de Riesgo Vial Argentina — MVP

Observatorio **interno**: ingiere fuentes dispersas sobre el estado de las rutas en tres corredores, las normaliza a `observations` / `events` y las muestra en un dashboard. Sirve para ver qué devuelve cada fuente, con qué calidad, latencia, errores y costo, y para medir **cuántos eventos se ven antes de que ocurran**.

Corredores: `c1` Rosario–Córdoba (RN9) · `c2` Rosario–Bahía Blanca (RN33/RN35) · `c3` Accesos AMBA (RN9/RN8/RN7/RN3, Panamericana, Acceso Oeste).

## Requisitos

- PostgreSQL 17 + PostGIS (brew `postgresql@17` y `postgis`), **puerto 5433** (el `postgresql@14` del sistema no tiene PostGIS)
- `uv` (Python 3.12) y `pnpm` (Node 22)
- `.env` en la raíz del repo, copiado de `.env.example`

```bash
brew install postgresql@17 postgis uv
brew services start postgresql@17          # con port = 5433 en postgresql.conf
createdb -h localhost -p 5433 observatorio
psql -h localhost -p 5433 -d observatorio -c "create extension postgis"
cp .env.example .env                       # completar TOMTOM_API_KEY; el LLM va por `claude` logueado (LLM_MOTOR)
```

## Correr

```bash
# 1) ingesta
cd ingest
uv sync
uv run cli.py db migrate
uv run cli.py corredores sync
uv run scheduler.py            # o corridas sueltas, ver abajo

# 2) dashboard
cd web && pnpm install && pnpm dev     # http://localhost:3000
```

## CLI

```bash
uv run cli.py run --source tomtom --corredor c1 [--dry-run]
uv run cli.py run --all [--dry-run]
uv run cli.py reprocess --raw-document <id>      # reprocesa el crudo guardado, sin volver a descargar
uv run cli.py stats --desde 2026-08-01
uv run cli.py sources list
uv run cli.py sources activar|desactivar --clave <clave>
uv run pytest -q                                  # confianza, dedup, geo, filtro de medios
```

`--dry-run` corre el pipeline entero, imprime lo que extraería, **no escribe en la base y no gasta tokens de Sonnet**.

## Fuentes implementadas

| Clave | Qué trae | Formato | Frecuencia |
|---|---|---|---|
| `tomtom` | Incidentes de tránsito por bounding box | API v5 | 180 min, 05–21 ART |
| `vialidad_nacional` | Estado de rutas nacionales (tramos no habilitados) | Google Sheet pública en CSV | 30 min |
| `vialidad_cordoba` | Parte de la Policía Caminera de Córdoba | HTML latin-1 | 120 min |
| `medios` | Notas de 13 medios locales → filtro → Haiku → Sonnet | RSS | 30 min |
| `clima` | Series por puntos cada ~50 km sobre cada corredor | API Open-Meteo | 180 min |

Inactivas con motivo documentado: `vialidad_santa_fe` (solo publica en Facebook/X) y `vialidad_buenos_aires` (no publica parte; su GIS es interno). Ver `ingest/sources/provincias/*/FUENTE.md`.

**TomTom** tiene tope mensual duro (`TOMTOM_TOPE_MENSUAL`, default 2300) persistido en `api_call_counters`: al llegar al tope la fuente se desactiva sola. Con 12 cajas y 6 ciclos diarios da ~2.160 llamadas/mes.

## Dashboard

`/` feed de eventos con filtros y panel de observaciones · `/mapa` MapLibre con trazas y deslizador temporal (incluye el futuro) · `/fuentes` salud de cada fuente · `/revision` cola de revisión humana · `/metricas` eventos anticipados, confianza, acierto y costo.

Definí `DASHBOARD_PASSWORD` en el entorno de Next.js o en `web/.env.local` para acceder al dashboard. En desarrollo local se puede optar por `OBSERVATORIO_SIN_AUTH=1`.

## Documentación

- `CLAUDE.md` — arquitectura, modelo de datos, reglas de negocio y convenciones
- `docs/demo-online.md` — despliegue económico con una base de muestra y resultados de la auditoría
- `PLAN.md` — etapas del MVP
- `docs/fuentes_candidatas.md` — SMN, INA, Hidrografía Naval, pasos fronterizos
- `docs/siname.md` — evaluación de SINAME
- `docs/canales_difusion.md` — canales de WhatsApp y concesionarias de accesos
