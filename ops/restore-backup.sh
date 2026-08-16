#!/usr/bin/env bash

set -Eeuo pipefail

# Restore seguro de un backup de `observatorio`.
#
# Este script SOLO puede crear una base nueva cuyo nombre empiece con el prefijo
# reservado `restore_`. La base de produccion es un destino imposible: no hay
# forma de apuntarlo a `observatorio` ni con --confirm. Tampoco elimina bases ni
# usa las banderas de pg_restore que vacian el destino; si la base destino ya
# existe, aborta en vez de pisarla.
#
# El modo por defecto es --dry-run: valida el backup y muestra el plan sin
# tocar el servidor. --confirm es lo unico que crea la base y restaura.
#
# Nunca imprime credenciales: la conexion sale de las variables PG* estandar.

DIR_SCRIPT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
VERIFICADOR="$DIR_SCRIPT/verify-backup.sh"

PG_BIN_DEFECTO="/opt/homebrew/opt/postgresql@17/bin"
PG_BIN="${PG_BIN:-}"
if [[ -z "$PG_BIN" && -d "$PG_BIN_DEFECTO" ]]; then
  PG_BIN="$PG_BIN_DEFECTO"
fi

export PGHOST="${PGHOST:-localhost}"
export PGPORT="${PGPORT:-5433}"
DB_PRODUCCION="${DB_ORIGEN:-observatorio}"

DIR_BACKUP=""
DB_DESTINO=""
MODO="dry-run"

uso() {
  cat >&2 <<'EOF'
Uso:
  restore-backup.sh --backup-dir DIR --target-db restore_<nombre> [--dry-run | --confirm]

El modo por defecto es --dry-run (valida y muestra el plan, no toca el servidor).
--target-db debe empezar con el prefijo reservado `restore_`.
EOF
}

error() {
  echo "error: $*" >&2
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backup-dir)
      [[ $# -ge 2 ]] || error "--backup-dir requiere un valor"
      DIR_BACKUP="$2"; shift 2 ;;
    --target-db)
      [[ $# -ge 2 ]] || error "--target-db requiere un valor"
      DB_DESTINO="$2"; shift 2 ;;
    --dry-run)
      [[ "$MODO" == "dry-run" ]] || error "--dry-run y --confirm son excluyentes"
      MODO="dry-run"; shift ;;
    --confirm)
      [[ "$MODO" == "dry-run" ]] || error "--dry-run y --confirm son excluyentes"
      MODO="confirm"; shift ;;
    -h|--help)
      uso; exit 0 ;;
    *)
      uso; error "opcion desconocida: $1" ;;
  esac
done

[[ -n "$DIR_BACKUP" ]] || { uso; error "falta --backup-dir"; }
[[ -n "$DB_DESTINO" ]] || { uso; error "falta --target-db"; }

# --- guardas sobre el destino, antes de cualquier contacto con el servidor ---

if [[ "$DB_DESTINO" == "$DB_PRODUCCION" ]]; then
  error "nunca se restaura sobre la base de produccion $DB_PRODUCCION; el destino debe empezar con restore_"
fi

if [[ ! "$DB_DESTINO" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
  error "--target-db debe ser un identificador PostgreSQL simple en minusculas"
fi

# El prefijo reservado hace que el destino sea inequivocamente efimero. Bloquea
# observatorio y tambien cualquier otro nombre que alguien use en serio.
case "$DB_DESTINO" in
  restore_*) ;;
  *) error "--target-db debe empezar con el prefijo reservado restore_; nunca se restaura sobre la base de produccion $DB_PRODUCCION" ;;
esac

[[ -x "$VERIFICADOR" || -f "$VERIFICADOR" ]] || error "no se encuentra el verificador: $VERIFICADOR"
[[ -d "$DIR_BACKUP" ]] || error "no existe el directorio de backup: $DIR_BACKUP"
[[ ! -L "$DIR_BACKUP" ]] || error "--backup-dir no puede ser un symlink"
DIR_BACKUP="$(CDPATH= cd -- "$DIR_BACKUP" && pwd -P)"

echo "Validando manifiesto y artefactos: $DIR_BACKUP"
bash "$VERIFICADOR" "$DIR_BACKUP"

if [[ "$MODO" == "dry-run" ]]; then
  cat <<EOF
DRY-RUN: no se contacto al servidor, no se creo ninguna base y no se restauro nada.
Destino: $DB_DESTINO (base nueva; $DB_PRODUCCION esta bloqueada como destino)
Origen:  $DIR_BACKUP/observatorio.dump
Para ejecutar de verdad, repeti el comando con: --confirm
EOF
  exit 0
fi

# --- ejecucion real ---------------------------------------------------------

bin() {
  local nombre="$1"
  if [[ -n "$PG_BIN" && -x "$PG_BIN/$nombre" ]]; then
    echo "$PG_BIN/$nombre"
  elif command -v "$nombre" >/dev/null 2>&1; then
    command -v "$nombre"
  else
    error "no se encuentra $nombre; exporta PG_BIN=/ruta/a/bin"
  fi
}

PSQL="$(bin psql)"
PG_RESTORE="$(bin pg_restore)"
CREATEDB="$(bin createdb)"

# La consulta va por stdin, no por -c: psql solo interpola :'variables' cuando
# parsea el script, y asi el nombre viaja citado en vez de concatenado.
EXISTE="$(printf '%s\n' "SELECT 1 FROM pg_database WHERE datname = :'db_destino';" \
  | "$PSQL" -X -A -t -v ON_ERROR_STOP=1 -d postgres -v db_destino="$DB_DESTINO" -f - \
  | tr -d '[:space:]')" \
  || error "no se pudo conectar al servidor (revisa PGHOST/PGPORT/credenciales; no se imprimen aca)"

if [[ -n "$EXISTE" ]]; then
  error "la base destino ya existe; no se la elimina ni se restaura encima: $DB_DESTINO"
fi

echo "Creando unicamente la base nueva $DB_DESTINO..."
"$CREATEDB" --maintenance-db=postgres "$DB_DESTINO"

echo "Restaurando en $DB_DESTINO..."
# Sin banderas que vacien el destino: la base recien creada ya esta vacia.
"$PG_RESTORE" --exit-on-error --no-owner --no-privileges \
  --dbname="$DB_DESTINO" "$DIR_BACKUP/observatorio.dump"

echo "Restore completado en la base aislada $DB_DESTINO."
echo "No se modifico ni se elimino $DB_PRODUCCION ni ningun backup."
echo "Cuando termines de inspeccionar, la base de prueba se elimina a mano."
