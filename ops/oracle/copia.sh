#!/bin/bash
# Leer con obs_copia en el contenedor de PostgreSQL, sin publicar puertos.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
ops="$(cd .. && pwd -P)"
[[ -d privado/copias && ! -L privado/copias ]]
id_db="$(docker compose ps -q db)"
[[ -n $id_db && $(docker inspect -f '{{.State.Health.Status}}' "$id_db") == healthy ]]
docker run --rm --user "$(id -u):$(id -g)" --network "container:$id_db" \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  -v "$ops/backup-observatorio.sh:/ops/backup-observatorio.sh:ro" \
  -v "$ops/verify-backup.sh:/ops/verify-backup.sh:ro" \
  -v "$ops/validar-dump.sh:/ops/validar-dump.sh:ro" \
  -v "$PWD/privado/copias:/copias" -v "$PWD/privado/obs_copia:/credencial:ro" \
  -e PGHOST=127.0.0.1 -e PGPORT=5432 -e PGUSER=obs_copia -e PGSSLMODE=require \
  -e DB_ORIGEN=observatorio_guardia -e BACKUP_ROOT=/copias \
  --entrypoint bash "$(docker inspect -f '{{.Image}}' "$id_db")" -euc '
    export PGPASSWORD="$(cat /credencial)"
    bash /ops/backup-observatorio.sh
    bash /ops/verify-backup.sh "$(ls -d /copias/20*T*Z | sort | tail -1)"
  '
