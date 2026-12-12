# Observatorio de Riesgo Vial de Argentina

El mapa nacional y la bandeja de casos muestran la misma situación vial para el horario y la zona elegidos. El equipo de guardia puede distinguir un cierre informado de una estimación, consultar la evidencia por tramo y dejar una decisión con responsable y plazo de revisión.

![Situación vial de Argentina con datos simulados. A la derecha, los casos de las próximas 24 horas.](docs/operacion/portada.jpg)

[Ver en móvil](docs/operacion/movil.jpg) · [Guía de guardia y cambios del motor](docs/plan-operacion.md) · [Pruebas de extremo a extremo](docs/auditoria-logica/reproducir.md)

[Uso y administración de la guardia en línea](docs/guardia-online.md)

## Probar la guardia en local

Desde la raíz, en Linux o macOS con Bash, Docker local, `psql`, `uv`, Node 22 con Corepack o pnpm 10.34.9, `curl` y OpenSSL. El primer inicio descarga las dependencias y la imagen de PostGIS. El piloto crea su propia base temporal, carga casos ficticios y compila una copia de la web. Se accede sólo desde este equipo, sin contraseña.

```bash
bash ops/piloto-local.sh
```

Cuando aparezca **Simulación local**, abrí [el tablero](http://127.0.0.1:36220/). Si ya usás ese puerto, elegí otro con `PUERTO_PILOTO=36230 bash ops/piloto-local.sh`. Para cerrar y descartar esta sesión presioná Ctrl+C.

1. Alterná entre **Ahora** y **24 h**. El cierre de RN 3 en Comodoro Rivadavia comienza más tarde.
2. Elegí **Santa Fe**. Abrí el conflicto de RN 9, revisá sus fuentes y volvé a la misma selección. En RN 33 podés seguir cada uno de los dos tramos.
3. Buscá **Pergamino**. El parte sigue en la bandeja aunque falten coordenadas. El filtro por área visible exige ubicación.

Los horarios y vencimientos avanzan durante la prueba. Para recuperar la situación inicial, reiniciá el piloto. La simulación usa límites esquemáticos de Natural Earth y el catálogo de zonas incluido en el repositorio. Para el análisis operativo, cargá la cartografía oficial en otra base. Validá las fuentes y los resultados con especialistas antes de usar los cálculos para decisiones reales.

## Instalación propia

- PostgreSQL 17 + PostGIS (brew `postgresql@17` y `postgis`), **puerto 5433** (el `postgresql@14` del sistema no tiene PostGIS)
- `uv` (Python 3.12) y `pnpm` 10.34.9 (Node 22)
- `.env` en la raíz del repo, copiado de `.env.example`

```bash
brew install postgresql@17 postgis uv
brew services start postgresql@17          # con port = 5433 en postgresql.conf
createdb -h localhost -p 5433 observatorio
psql -h localhost -p 5433 -d observatorio -c "create extension postgis"
cp .env.example .env                       # completar TOMTOM_API_KEY; el LLM va por `claude` logueado (LLM_MOTOR)
```

## Iniciar servicios manualmente

La instalación propia necesita una red vial y datos para producir estimaciones. Revisá la [transición a la nueva versión](docs/plan-operacion.md#puesta-en-marcha) antes de conectarla a un entorno existente. Los corredores históricos son `c1` Rosario–Córdoba, `c2` Rosario–Bahía Blanca y `c3` accesos al AMBA. La disponibilidad de cada fuente, provincia y variable determina dónde hay cobertura.

```bash
# 1) ingesta
cd ingest
uv sync
uv run cli.py db migrate
uv run cli.py corredores sync
# Ver los comandos individuales en la sección CLI.

# 2) Dashboard en otra terminal, desde la raíz.
# Definir DATABASE_URL y DASHBOARD_PASSWORD en el entorno de la web.
cd web
corepack pnpm install --frozen-lockfile
corepack pnpm dev -H 127.0.0.1        # http://127.0.0.1:3000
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
