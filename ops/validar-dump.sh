#!/usr/bin/env bash
# Uso interno de backup-observatorio.sh y verify-backup.sh.
# Leer sin ejecutar el SQL ni abrir una conexión. Nunca volcar la salida
# de pg_restore al log. Puede incluir datos del archivo y nombres privados.
entradas_dump_verificado() {
  local programa="$1" archivo="$2" entradas
  # pipefail conserva el fallo aunque pg_restore alcance a emitir una lista
  # parcial y awk ya haya contado alguna entrada.
  if ! entradas="$(
    set -o pipefail
    LC_ALL=C "$programa" --list "$archivo" 2>/dev/null |
      awk '/^[0-9]+;/ {n++} END {print n+0}'
  )"; then
    echo "error: observatorio.dump no es un archivo de pg_dump legible para este pg_restore. Revisá PG_BIN y la versión de pg_dump que generó el archivo." >&2
    return 1
  fi
  if [[ "$entradas" -le 0 ]]; then
    echo "error: el dump no tiene entradas legibles en el TOC" >&2
    return 1
  fi
  # --list termina después del índice y puede aceptar datos truncados.
  if ! "$programa" --exit-on-error --file=/dev/null "$archivo" >/dev/null 2>&1; then
    echo "error: se leyó el índice pero pg_restore no pudo extraer todos los datos. Revisá la integridad del dump y PG_BIN." >&2
    return 1
  fi
  printf '%s\n' "$entradas"
}
