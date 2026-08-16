#!/usr/bin/env bash

set -Eeuo pipefail

# Verifica un backup producido por ops/backup-observatorio.sh.
# No necesita servidor: `pg_restore --list` lee el archivo, no la base.
#
# SHA256SUMS es un manifiesto de restore: nunca debe poder hacer que el
# verificador lea (ni que un restore posterior toque) un archivo fuera del
# directorio del backup. Por eso se valida el manifiesto ANTES de comparar
# hashes: rutas absolutas, `..`, symlinks, duplicados y nombres inesperados se
# rechazan primero.

DIR_BACKUP="${1:-}"
if [[ -z "$DIR_BACKUP" || ! -d "$DIR_BACKUP" ]]; then
  echo "uso: $0 <directorio-de-backup>" >&2
  exit 2
fi

PG_BIN_DEFECTO="/opt/homebrew/opt/postgresql@17/bin"
PG_BIN="${PG_BIN:-}"
if [[ -z "$PG_BIN" && -d "$PG_BIN_DEFECTO" ]]; then
  PG_BIN="$PG_BIN_DEFECTO"
fi

if [[ -n "$PG_BIN" && -x "$PG_BIN/pg_restore" ]]; then
  PG_RESTORE="$PG_BIN/pg_restore"
elif command -v pg_restore >/dev/null 2>&1; then
  PG_RESTORE="$(command -v pg_restore)"
else
  echo "error: no se encuentra pg_restore; exporta PG_BIN=/ruta/a/bin" >&2
  exit 1
fi

[[ ! -L "$DIR_BACKUP" ]] || { echo "error: el directorio de backup no puede ser un symlink" >&2; exit 1; }
[[ -f "$DIR_BACKUP/SHA256SUMS" ]] || { echo "error: falta SHA256SUMS" >&2; exit 1; }
[[ -f "$DIR_BACKUP/observatorio.dump" ]] || { echo "error: falta observatorio.dump" >&2; exit 1; }
[[ -f "$DIR_BACKUP/README.txt" ]] || { echo "error: falta README.txt" >&2; exit 1; }

validar_manifiesto() {
  local linea numero=0 ruta
  local tiene_dump=0 tiene_readme=0

  while IFS= read -r linea || [[ -n "$linea" ]]; do
    numero=$((numero + 1))
    if [[ ! "$linea" =~ ^[[:xdigit:]]{64}[[:space:]][[:space:]]\*?[^[:space:]].*$ ]]; then
      echo "error: SHA256SUMS linea $numero tiene formato invalido" >&2
      return 1
    fi

    ruta="${linea#*  }"
    ruta="${ruta#\*}"
    case "$ruta" in
      /*|.|..|./*|../*|*/./*|*/../*|*/..)
        echo "error: SHA256SUMS contiene una ruta no relativa/normalizada: $ruta" >&2
        return 1
        ;;
    esac

    if [[ -L "$DIR_BACKUP/$ruta" ]]; then
      echo "error: SHA256SUMS referencia un symlink: $ruta" >&2
      return 1
    fi

    case "$ruta" in
      observatorio.dump)
        [[ "$tiene_dump" -eq 0 ]] || { echo "error: SHA256SUMS duplica observatorio.dump" >&2; return 1; }
        tiene_dump=1
        ;;
      README.txt)
        [[ "$tiene_readme" -eq 0 ]] || { echo "error: SHA256SUMS duplica README.txt" >&2; return 1; }
        tiene_readme=1
        ;;
      *)
        echo "error: SHA256SUMS referencia un archivo inesperado: $ruta" >&2
        return 1
        ;;
    esac
  done < "$DIR_BACKUP/SHA256SUMS"

  if [[ "$tiene_dump" -ne 1 || "$tiene_readme" -ne 1 ]]; then
    echo "error: SHA256SUMS debe contener exactamente observatorio.dump y README.txt" >&2
    return 1
  fi
}

validar_manifiesto

if command -v shasum >/dev/null 2>&1; then
  (cd "$DIR_BACKUP" && shasum -a 256 -c SHA256SUMS)
elif command -v sha256sum >/dev/null 2>&1; then
  (cd "$DIR_BACKUP" && sha256sum -c SHA256SUMS)
else
  echo "error: se necesita shasum o sha256sum para verificar hashes" >&2
  exit 1
fi

# El archivo tiene que ser un archivo de pg_dump legible, no solo bytes con el
# hash correcto: un dump corrupto con manifiesto coherente sigue siendo inutil.
ENTRADAS_TOC="$("$PG_RESTORE" --list "$DIR_BACKUP/observatorio.dump" 2>/dev/null | grep -c '^[0-9]' || true)"
if [[ "${ENTRADAS_TOC:-0}" -le 0 ]]; then
  echo "error: observatorio.dump no es un archivo de pg_dump legible o esta vacio" >&2
  exit 1
fi

echo "backup integro y legible: $DIR_BACKUP ($ENTRADAS_TOC entradas en el TOC)"
