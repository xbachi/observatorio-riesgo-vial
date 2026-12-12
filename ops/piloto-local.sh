#!/usr/bin/env bash
# Sesión efímera. No usa los archivos .env, la base ni la compilación instalados.
set -euo pipefail

cd "$(dirname "$0")/.."
modo="${1:-}"
puerto="${PUERTO_PILOTO:-36220}"
if [[ $# -gt 1 || ( -n "$modo" && "$modo" != --verificar ) || ! "$puerto" =~ ^[1-9][0-9]{3,4}$ ]] ||
   (( puerto < 1024 || puerto > 65535 )); then
  echo "Uso: PUERTO_PILOTO=36220 bash ops/piloto-local.sh [--verificar]" >&2
  exit 2
fi
for herramienta in docker uv psql node openssl curl; do
  command -v "$herramienta" >/dev/null || { echo "Falta $herramienta" >&2; exit 1; }
done
if command -v corepack >/dev/null; then
  pnpm=(corepack pnpm)
elif command -v pnpm >/dev/null; then
  pnpm=(pnpm)
else
  echo "Instalá Corepack o pnpm 10.34.9" >&2; exit 1
fi
if [[ "$modo" == --verificar ]]; then
  python3 -c 'from playwright.sync_api import sync_playwright'
fi
# El host de la base y el del navegador tienen que ser esta misma máquina.
motor="${DOCKER_HOST:-$(docker context inspect --format '{{.Endpoints.docker.Host}}')}"
[[ "$motor" == unix://* ]] || { echo "El piloto requiere un Docker local" >&2; exit 1; }
node -e 'require("node:net").createServer().on("error", err => {
  console.error("El puerto " + process.argv[1] + " no está disponible (" + err.code + "). Elegí otro con PUERTO_PILOTO.")
  process.exitCode = 1
}).listen(+process.argv[1],"127.0.0.1",function(){this.close()})' "$puerto"

trabajo=$(mktemp -d "${TMPDIR:-/tmp}/observatorio-piloto.XXXXXXXX")
contenedor=""
servidor=""
detener_web() {
  if [[ -n "$servidor" ]]; then
    kill "$servidor" 2>/dev/null || true
    wait "$servidor" 2>/dev/null || true
    servidor=""
  fi
}
limpiar() {
  detener_web
  if [[ -n "$contenedor" ]]; then docker stop -t 5 "$contenedor" >/dev/null || true; fi
  rm -r -- "$trabajo"
}
trap limpiar EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

unset DATABASE_URL NODE_ENV NODE_PATH PGHOSTADDR PGSERVICE PGSERVICEFILE PGOPTIONS
unset PYTHONPATH PYTHONOPTIMIZE VIRTUAL_ENV
export UV_PROJECT_ENVIRONMENT="$trabajo/venv" PYTHON_DOTENV_DISABLED=1
export ENTORNO=development NEXT_TELEMETRY_DISABLED=1 OBSERVATORIO_SIN_AUTH=1 DASHBOARD_PASSWORD=""
export ALERTAS_WEBHOOK_URL="" TOMTOM_API_KEY="" OBSERVATORIO_STANDALONE=0
echo "Preparando el entorno temporal de la simulación…"
uv sync --project ingest --frozen --quiet
python="$trabajo/venv/bin/python"
paso() {
  echo "$1"
  shift
  if ! "$@" >"$trabajo/paso.log" 2>&1; then
    cat "$trabajo/paso.log" >&2
    return 1
  fi
}
migrar() {
  paso "Aplicando migraciones a ${DATABASE_URL##*/}…" "$python" cli.py db migrate
}
mkdir "$trabajo/web"
cp -R web/{app,components,data,lib,public,scripts} web/{middleware,next.config}.ts \
  web/{components,package,tsconfig}.json web/{eslint,postcss}.config.mjs web/pnpm-lock.yaml "$trabajo/web/"
(cd "$trabajo/web"; paso "Instalando la web…" "${pnpm[@]}" install --frozen-lockfile --prefer-offline --reporter=append-only)

export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=observatorio_piloto PGSSLMODE=disable
PGPASSWORD=$(openssl rand -hex 24)
export PGPASSWORD
contenedor=$(POSTGRES_PASSWORD="$PGPASSWORD" docker run -d --rm -p 127.0.0.1::5432 \
  -e POSTGRES_PASSWORD -e POSTGRES_DB="$PGDATABASE" postgis/postgis:17-3.5)
direccion=$(docker port "$contenedor" 5432/tcp)
[[ "$direccion" =~ ^127\.0\.0\.1:[0-9]+$ ]] || exit 1
export PGPORT="${direccion##*:}"
export DATABASE_URL="postgresql://$PGUSER:$PGPASSWORD@$PGHOST:$PGPORT/$PGDATABASE"
for intento in {1..60}; do
  if psql -XAtq -c 'SELECT 1' >/dev/null 2>&1; then break; fi
  sleep 1
done
psql -XAtq -c 'SELECT current_database()'
(cd "$trabajo/web"; paso "Compilando la web…" "${pnpm[@]}" build)
url="http://127.0.0.1:$puerto"
iniciar_web() {
  (cd "$trabajo/web"; exec node_modules/.bin/next start -H 127.0.0.1 -p "$puerto") &
  servidor=$!
  for intento in {1..60}; do
    kill -0 "$servidor"
    if curl --noproxy '*' -fs --max-time 5 "$url/api/nucleo/situacion" -o "$trabajo/estado.json"; then kill -0 "$servidor"; return; fi
    sleep 1
  done
  echo "El tablero no respondió en $url" >&2
  return 1
}
if [[ "$modo" == --verificar ]]; then
  echo "Probando la actualización, el motor y la recepción de documentos…"
  psql -X -v ON_ERROR_STOP=1 -c 'CREATE DATABASE observatorio_actualizacion' \
    -c 'CREATE DATABASE observatorio_auditoria' -c 'CREATE DATABASE observatorio_e2e'
  raiz_pg="${DATABASE_URL%/*}"
  export DATABASE_URL="$raiz_pg/observatorio_actualizacion"
  (cd ingest; PYTHONPATH=. "$python" ../docs/auditoria-logica/actualizacion.py)
  export DATABASE_URL="$raiz_pg/observatorio_auditoria"
  (cd ingest; migrar; "$python" -m pytest -q --tb=short ../docs/auditoria-logica/escenarios.py)
  (cd ingest; "$python" -m pytest -q --tb=short tests/test_entregas.py)
  export DATABASE_URL="$raiz_pg/observatorio_e2e"
  (cd ingest; migrar)
  iniciar_web
  (cd ingest; PYTHONPATH=. paso "Ingesta, cálculo, descarte y reingreso…" "$python" ../docs/auditoria-logica/recorrido.py --puerto "$puerto")
  python3 docs/auditoria-logica/turno.py recorrido --puerto "$puerto"
  (cd ingest; PYTHONPATH=. "$python" ../docs/auditoria-logica/recorrido.py --respuesta)
  psql -Xq -d observatorio_e2e -v ON_ERROR_STOP=1 -f docs/auditoria-logica/medir.sql >/dev/null
  (cd ingest; PYTHONPATH=. "$python" ../docs/auditoria-logica/proveedor.py)
  python3 docs/auditoria-logica/turno.py entrega --puerto "$puerto"
  python3 docs/auditoria-logica/avisos.py --puerto "$puerto"
  python3 docs/auditoria-logica/informativos.py --puerto "$puerto"
  python3 docs/auditoria-logica/puentes.py --puerto "$puerto" --python "$python"
  detener_web
  export DATABASE_URL="$raiz_pg/$PGDATABASE"
fi

(cd ingest; migrar; "$python" -m sources.smn.zonas)
psql -Xq -v ON_ERROR_STOP=1 -f ops/piloto.sql
(cd ingest; PYTHONPATH=. "$python" ../ops/provincias-piloto.py; "$python" cli.py corredores sync)

iniciar_web
"$python" -c 'import json, sys
if json.load(open(sys.argv[1])).get("simulacion") is not True:
    sys.exit("El tablero no reconoce el piloto")' "$trabajo/estado.json"
echo "Simulación local en $url · Casos ficticios y límites esquemáticos de Natural Earth"
if [[ "$modo" == --verificar ]]; then
  # El piloto trae hechos cerrados y fechas de inicio para estas dos pruebas.
  (cd ingest; "$python" -m pytest -q -rs -o addopts="" \
    tests/test_auditoria_datos.py::test_un_hecho_no_puede_terminar_antes_de_empezar \
    tests/test_impactos.py::test_firmar_marca_corroborado_y_no_lo_pisa_el_job)
  "$python" docs/auditoria-logica/capas.py --puerto "$puerto"
  python3 docs/auditoria-logica/portada.py --puerto "$puerto"
  python3 docs/auditoria-logica/turno.py piloto --puerto "$puerto"
  python3 docs/auditoria-logica/uso.py --puerto "$puerto"
  echo "Recorrido de guardia verificado. Se descartan los cambios de prueba."
else
  echo "Ctrl+C cierra la sesión y elimina los datos del piloto."
  wait "$servidor"
fi
