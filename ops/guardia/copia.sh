#!/usr/bin/env bash
# Usar el cliente de la misma imagen sin publicar PostgreSQL en otra interfaz.
set -euo pipefail
umask 077
raiz="$HOME/.local/share/obs-guardia"
ops="$(cd "$(dirname "$0")/.." && pwd)"
destino=/mnt/datos/backups/obs-guardia
mountpoint -q /mnt/datos
test -d "$destino" && test ! -L "$destino"
test "$(docker inspect -f '{{.Id}}' obs-guardia-pg17)" = "$(cat "$raiz/pgid")"
imagen="$(docker inspect -f '{{.Image}}' obs-guardia-pg17)"
docker run --rm --user "$(id -u):$(id -g)" --network container:obs-guardia-pg17 \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  -v "$ops:/ops:ro" -v "$destino:/copias" -v "$raiz/secrets/obs_copia:/credencial:ro" \
  -e PGHOST=127.0.0.1 -e PGPORT=5432 -e PGUSER=obs_copia -e PGSSLMODE=require \
  -e DB_ORIGEN=observatorio_guardia -e BACKUP_ROOT=/copias \
  --entrypoint bash "$imagen" -euc '
    export PGPASSWORD="$(cat /credencial)"
    bash /ops/backup-observatorio.sh
    bash /ops/verify-backup.sh "$(ls -d /copias/20*T*Z | sort | tail -1)"
  '
