#!/bin/bash
# Restauración ÚNICA de la copia propia, con la ingesta detenida en origen.
set -euo pipefail
umask 077
[[ $# == 1 && -d $1 && ! -L $1 ]] ||
  { echo 'Uso: restaurar.sh /directorio/de/copia' >&2; exit 2; }
origen="$(cd "$1" && pwd -P)"
cd "$(dirname "$0")"
ops="$(cd .. && pwd -P)"
docker compose up -d --no-build --no-recreate --wait db
pg() {
  docker compose exec -T -u postgres db "$@"
}
psql_admin() {
  pg psql -X -v ON_ERROR_STOP=1 -At -d postgres "$@"
}
# No actualizar, reemplazar, borrar ni renombrar bases existentes.
[[ "$(psql_admin -c "SELECT count(*) FROM pg_database WHERE datname NOT IN ('postgres','template0','template1')")" == 0 &&
   "$(psql_admin -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('obs_web','obs_ingesta','obs_copia')")" == 0 ]] ||
  { echo 'El servidor de destino ya tiene bases o roles. Se cancela la restauración.' >&2; exit 1; }
for rol in obs_web obs_ingesta obs_copia; do
  [[ $(cat "privado/$rol") =~ ^[a-f0-9]{64}$ ]] || exit 1
done
# Se usa el mismo cliente 17 que en destino y se valida sin acceso a la red.
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  -v "$ops/verify-backup.sh:/ops/verify-backup.sh:ro" \
  -v "$ops/validar-dump.sh:/ops/validar-dump.sh:ro" \
  -v "$origen:/origen:ro" --entrypoint bash \
  "$(docker compose images -q db)" /ops/verify-backup.sh /origen
grep -Fxq 'Base de origen: observatorio_guardia' "$origen/README.txt"
esperado="$(sed -n 's/^Conteos al momento del dump: //p' "$origen/README.txt")"
[[ $esperado =~ ^raw_documents=[0-9]+\ events=[0-9]+\ observations=[0-9]+$ ]]
pg createdb -T template0 observatorio_guardia
pg pg_restore --no-owner --no-privileges --exit-on-error --single-transaction \
  -d observatorio_guardia <"$origen/observatorio.dump"
psql_guardia() {
  pg psql -X -v ON_ERROR_STOP=1 -At -d observatorio_guardia "$@"
}
real="$(psql_guardia -c "SELECT format('raw_documents=%s events=%s observations=%s',
    (SELECT count(*) FROM raw_documents), (SELECT count(*) FROM events),
    (SELECT count(*) FROM observations))")"
[[ $real == "$esperado" ]] || { echo 'No coinciden los conteos de la copia.' >&2; exit 1; }
psql_guardia <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM schema_migrations WHERE nombre = '160_paso_y_ruta_de_acceso.sql')
     OR (SELECT array_agg(clave::text ORDER BY clave) FROM sources WHERE activa)
       IS DISTINCT FROM ARRAY['dnv_obras','ina','inpres','manual','pasos_ar','shn','smn_cap','tiepre','vialidad_nacional']
     OR EXISTS (SELECT FROM raw_documents WHERE contenido_binario_path IS NOT NULL)
  THEN RAISE EXCEPTION 'Verificá la versión, las fuentes y los binarios externos antes de continuar'; END IF;
END $$;
SQL
{
  for rol in obs_web obs_ingesta obs_copia; do
    printf "CREATE ROLE %s LOGIN PASSWORD '%s';\n" "$rol" "$(cat "privado/$rol")"
  done
} | psql_admin -1
psql_guardia <"$ops/guardia/permisos.sql"
psql_guardia -c 'ANALYZE'
echo "Restauración verificada. $real"
