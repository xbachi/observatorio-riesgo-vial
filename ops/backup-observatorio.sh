#!/usr/bin/env bash

set -Eeuo pipefail

# Backup local de la base `observatorio` (Postgres 17 + PostGIS, puerto 5433).
#
# Por que existe: `raw_documents` guarda la unica copia de fuentes que no tienen
# backfill posible (tiepre del SMN borra su archivo al dia siguiente, los focos
# VIIRS retienen 7 dias en origen). Perder la base es perder historia
# irrecuperable.
#
# Reglas:
# - Se escribe a un temporal, se verifica, y recien ahi se mueve al destino
#   final. Un backup a medio escribir que parece completo es peor que nada.
# - No se imprime ninguna credencial ni cadena de conexion. La conexion se toma
#   de las variables PG* estandar (PGHOST/PGPORT/PGUSER/PGPASSWORD/~/.pgpass);
#   este script nunca lee .env ni ecoa nada de eso.
# - No toca la base: solo lee. No borra backups viejos (no hay retencion
#   automatica; ver docs/BACKUP.md).

DIR_SCRIPT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

PG_BIN_DEFECTO="/opt/homebrew/opt/postgresql@17/bin"
PG_BIN="${PG_BIN:-}"
if [[ -z "$PG_BIN" && -d "$PG_BIN_DEFECTO" ]]; then
  PG_BIN="$PG_BIN_DEFECTO"
fi

export PGHOST="${PGHOST:-localhost}"
export PGPORT="${PGPORT:-5433}"
DB_ORIGEN="${DB_ORIGEN:-observatorio}"
BACKUP_ROOT="${BACKUP_ROOT:-$HOME/backups/observatorio}"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DIR_FINAL="$BACKUP_ROOT/$STAMP"
DIR_TMP=""
INICIO="$(date +%s)"

limpiar() {
  # Un temporal incompleto no debe sobrevivir a un corte.
  if [[ -n "$DIR_TMP" && -d "$DIR_TMP" ]]; then
    rm -rf -- "$DIR_TMP"
  fi
}
trap limpiar EXIT

error() {
  echo "error: $*" >&2
  exit 1
}

bin() {
  local nombre="$1"
  if [[ -n "$PG_BIN" && -x "$PG_BIN/$nombre" ]]; then
    echo "$PG_BIN/$nombre"
  elif command -v "$nombre" >/dev/null 2>&1; then
    command -v "$nombre"
  else
    error "no se encuentra $nombre; instalalo o exporta PG_BIN=/ruta/a/bin"
  fi
}

PG_DUMP="$(bin pg_dump)"
PG_RESTORE="$(bin pg_restore)"
PSQL="$(bin psql)"

if command -v shasum >/dev/null 2>&1; then
  hashear() { shasum -a 256 "$@"; }
elif command -v sha256sum >/dev/null 2>&1; then
  hashear() { sha256sum "$@"; }
else
  error "se necesita shasum o sha256sum para generar SHA256SUMS"
fi

# --- conectividad y version -------------------------------------------------

VERSION_SERVIDOR="$("$PSQL" -X -A -t -v ON_ERROR_STOP=1 -d "$DB_ORIGEN" \
  -c "SHOW server_version;" 2>/dev/null | sed 's/^ *//; s/ *$//')" \
  || error "no se pudo conectar a la base '$DB_ORIGEN' (revisa PGHOST/PGPORT/credenciales; no se imprimen aca)"
[[ -n "$VERSION_SERVIDOR" ]] || error "no se pudo leer la version del servidor"

MAYOR_SERVIDOR="$(printf '%s' "$VERSION_SERVIDOR" | grep -oE '^[0-9]+')"
VERSION_DUMP="$("$PG_DUMP" --version | grep -oE '[0-9]+(\.[0-9]+)*' | head -1)"
MAYOR_DUMP="${VERSION_DUMP%%.*}"

# Un dump hecho con pg_dump 18 no se restaura en un servidor 17. El pg_dump del
# PATH en esta maquina es el de libpq (18), por eso PG_BIN apunta al 17.
if [[ "$MAYOR_DUMP" != "$MAYOR_SERVIDOR" ]]; then
  error "pg_dump es $VERSION_DUMP y el servidor es $VERSION_SERVIDOR; usa el pg_dump de la misma major (exporta PG_BIN=$PG_BIN_DEFECTO)"
fi

TAMANO_BASE="$("$PSQL" -X -A -t -v ON_ERROR_STOP=1 -d "$DB_ORIGEN" \
  -c "SELECT pg_size_pretty(pg_database_size(current_database()));" | tr -d '\n')"
CONTEOS="$("$PSQL" -X -A -t -v ON_ERROR_STOP=1 -d "$DB_ORIGEN" -c "
  SELECT format('raw_documents=%s events=%s observations=%s',
    (SELECT count(*) FROM raw_documents),
    (SELECT count(*) FROM events),
    (SELECT count(*) FROM observations));" | tr -d '\n')"

# --- dump a temporal --------------------------------------------------------

mkdir -p -- "$BACKUP_ROOT"
[[ ! -e "$DIR_FINAL" ]] || error "ya existe el destino $DIR_FINAL; no se sobrescribe"

DIR_TMP="$(mktemp -d "$BACKUP_ROOT/.tmp.${STAMP}.XXXXXX")"

echo "Respaldando $DB_ORIGEN ($TAMANO_BASE, Postgres $VERSION_SERVIDOR)..."
"$PG_DUMP" --format=custom --no-owner --no-privileges \
  --dbname="$DB_ORIGEN" --file="$DIR_TMP/observatorio.dump"

# --- verificacion del archivo recien creado ---------------------------------
# pg_dump puede salir con codigo 0 y dejar un archivo ilegible. Se lee el TOC
# del archivo real antes de darlo por bueno.
echo "Verificando el dump recien creado..."
ENTRADAS_TOC="$("$PG_RESTORE" --list "$DIR_TMP/observatorio.dump" | grep -c '^[0-9]' || true)"
[[ "${ENTRADAS_TOC:-0}" -gt 0 ]] || error "el dump no tiene entradas legibles en el TOC"

TAMANO_DUMP="$(du -h "$DIR_TMP/observatorio.dump" | awk '{print $1}')"
BYTES_DUMP="$(wc -c < "$DIR_TMP/observatorio.dump" | tr -d ' ')"
FIN="$(date +%s)"
DURACION=$((FIN - INICIO))

cat > "$DIR_TMP/README.txt" <<EOF
Backup local — Observatorio de Riesgo Vial Argentina
Generado (UTC): $STAMP
Base de origen: $DB_ORIGEN
Servidor: PostgreSQL $VERSION_SERVIDOR
pg_dump: $VERSION_DUMP
Tamano de la base al momento del dump: $TAMANO_BASE
Conteos al momento del dump: $CONTEOS
Entradas en el TOC: $ENTRADAS_TOC
Bytes del dump: $BYTES_DUMP
Duracion del backup: ${DURACION}s

Contenido:
- observatorio.dump: pg_dump en formato custom de la base $DB_ORIGEN.
- SHA256SUMS: hashes de observatorio.dump y README.txt.

Verificar:  bash ops/verify-backup.sh <este directorio>
Restaurar:  bash ops/restore-backup.sh --backup-dir <dir> --target-db restore_<nombre> --confirm

Este backup no contiene credenciales deliberadamente.
No esta cifrado y no sale de esta maquina. Ver docs/BACKUP.md.
EOF

(cd "$DIR_TMP" && hashear observatorio.dump README.txt > SHA256SUMS)

# --- publicacion atomica ----------------------------------------------------

mv -- "$DIR_TMP" "$DIR_FINAL"
DIR_TMP=""

echo "Backup creado: $DIR_FINAL"
echo "Tamano del dump: $TAMANO_DUMP ($BYTES_DUMP bytes) — duracion: ${DURACION}s"
echo "Verificar con: bash $DIR_SCRIPT/verify-backup.sh $DIR_FINAL"
