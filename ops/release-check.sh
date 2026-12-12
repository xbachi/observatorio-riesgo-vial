#!/usr/bin/env bash

set -Eeuo pipefail

# EL GATE ÚNICO ANTES DE PUSHEAR.
#
# Por qué existe, con el caso que lo motivó: el 2026-08-17 dos sesiones que
# trabajaban en paralelo sobre este repo agregaron cada una un subcomando
# `fallos` a `cli.py`, a 106 líneas de distancia. Git mergeó limpio —los hunks
# no se solapaban— y el resultado fue un `cli.py` que **no arranca**:
# `add_parser` duplicado levanta `ArgumentError` al construir el parser, o sea
# que muere todo el CLI y no sólo ese comando. Lo agarró una corrida a mano.
# Nada lo habría agarrado solo.
#
# Cada paso de abajo es una falla que ya pasó o que puede pasar sin que nadie
# se entere. El gate corre TODOS los pasos aunque alguno falle, y recién al
# final resume: enterarse de un problema por vez, corregir, y volver a esperar
# cuatro minutos de suite es la razón por la que un gate deja de usarse.
#
#   uso:  ops/release-check.sh [--rapido]
#         --rapido  saltea la suite completa y el build de web (los dos pasos
#                   largos). Sirve para iterar; NO alcanza para pushear.
#
# Sin Playwright ni ninguna dependencia nueva: bash, lo que ya está instalado y
# los comandos del propio proyecto.

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAPIDO=0
[[ "${1:-}" == "--rapido" ]] && RAPIDO=1
MANTENER_DESPIERTO=()
if command -v caffeinate >/dev/null 2>&1; then
  MANTENER_DESPIERTO=(caffeinate -dimsu)
fi

FALLIDOS=()
SALTEADOS=()

rojo()  { printf '\033[31m%s\033[0m\n' "$*"; }
verde() { printf '\033[32m%s\033[0m\n' "$*"; }
gris()  { printf '\033[90m%s\033[0m\n' "$*"; }

paso() {
  local nombre="$1"; shift
  printf '\n\033[1m== %s ==\033[0m\n' "$nombre"
  # `caffeinate -dimsu`: sin esto la máquina se duerme a mitad de la suite y el
  # paso muere con 144, que se lee como "falló" y no lo es.
  if "${MANTENER_DESPIERTO[@]}" "$@"; then
    verde "ok: $nombre"
  else
    rojo "FALLA: $nombre"
    FALLIDOS+=("$nombre")
  fi
}

saltear() {
  SALTEADOS+=("$1")
  gris "(salteado por --rapido: $1)"
}

# ---------------------------------------------------------------------------
# 1. La secuencia de migraciones puede levantar una base nueva
# ---------------------------------------------------------------------------
# Distinto de "anda mi base": detecta números repetidos (el merge de dos ramas
# que numeraron a la vez), archivos sin aplicar, huecos no declarados en
# db/migrations/NUMEROS_RESERVADOS.md y migraciones aplicadas cuyo archivo ya no
# está en el árbol.
paso "migraciones: secuencia sana" \
  bash -c "cd '$RAIZ/ingest' && uv run cli.py db migrate --check"

# ---------------------------------------------------------------------------
# 2. El CLI arranca
# ---------------------------------------------------------------------------
# Es el paso más barato del archivo y es el que habría agarrado el caso de
# arriba: `--help` construye el parser entero.
paso "cli: el parser se construye" \
  bash -c "cd '$RAIZ/ingest' && uv run cli.py --help >/dev/null"

# ---------------------------------------------------------------------------
# 3. Tests de código
# ---------------------------------------------------------------------------
if [[ $RAPIDO -eq 1 ]]; then
  saltear "pytest (suite completa)"
else
  paso "pytest: suite completa" \
    bash -c "cd '$RAIZ/ingest' && uv run pytest -q -rs"
fi

# ---------------------------------------------------------------------------
# 4. Auditoría de datos, contra la base real
# ---------------------------------------------------------------------------
# Marker aparte a propósito (ver CLAUDE.md): un test afirma sobre código, una
# auditoría afirma sobre datos. Acá corren las dos porque un release necesita
# las dos respuestas, pero siguen siendo pasos distintos: si falla la auditoría
# y no la suite, lo que hay que revisar son los datos, no el diff.
paso "pytest -m auditoria: los datos cargados" \
  bash -c "cd '$RAIZ/ingest' && uv run pytest -q -rs -m auditoria"

# ---------------------------------------------------------------------------
# 5. Web: lint y conservación de puntos al agrupar
# ---------------------------------------------------------------------------
paso "web: lint" bash -c "cd '$RAIZ/web' && pnpm lint"
paso "web: firma y caducidad de sesión" node "$RAIZ/web/scripts/probar-sesion.mjs"
paso "web: mapa, zoom y agrupación territorial" \
  bash -c "cd '$RAIZ/web' && node --experimental-strip-types scripts/verificar-territorio.mjs"

# ---------------------------------------------------------------------------
# 6. Smoke de las pantallas — ANTES del build, y el orden no es casual
# ---------------------------------------------------------------------------
# `pnpm build` y `pnpm dev` comparten `web/.next`: correr el build tumba al dev
# que esté levantado. Con el smoke después, el gate se saltea el smoke siempre
# —lo verificamos rompiéndolo— y un paso que nunca corre no protege nada.
#
# El gate NO arranca un servidor: uno que se levanta y se baja tarda más que
# todo el resto junto, y su ausencia no es una regresión del diff.
URL_WEB="${URL_WEB:-http://localhost:3000}"
# La guarda pregunta por `/fuentes`, no por `/`, y la diferencia importa: `/`
# devuelve 200 desde cualquier cosa que esté escuchando en ese puerto —pasó, con
# el dev server bajado y otro proceso contestando—, así que el gate se creía con
# app y reportaba cinco pantallas en rojo que no eran del diff. Una ruta propia
# de esta app es la única prueba de que la app es la que está atendiendo.
# El tope de la GUARDA es 45 s y no 5: en un `pnpm dev` recién levantado la
# primera visita a una ruta la compila, y con 5 s el gate concluía "no hay nada
# escuchando" con la app perfectamente viva. Una guarda que se equivoca al
# revés —saltear el smoke creyendo que no hay app— es peor que no tenerla,
# porque el paso queda en gris y nadie lo mira.
#
# AUTENTICACIÓN. El dashboard está detrás de un middleware que redirige a
# `/login` (307) todo lo que no traiga la cookie de sesión. `curl -f` NO falla
# ante un 3xx: devuelve 0 y el gate daba las seis pantallas en verde **sin
# haber renderizado ninguna** — medido el 2026-08-18: las seis contestaban 307
# y el paso decía "ok". Un smoke que pasa cuando la app no sirve nada es peor
# que no tenerlo.
#
# El control usa el mismo firmante que el servidor. No escribe cookies en disco.
# Cada pantalla debe responder con HTTP 200 y el tipo de contenido esperado.
# La password se lee del `.env` de la raíz, que es de donde la lee la app; si
# no está (o si se corre con `OBSERVATORIO_SIN_AUTH=1`), la cookie va vacía y
# el smoke igual funciona contra un dashboard sin auth.
PASSWORD_WEB="${DASHBOARD_PASSWORD:-}"
if [[ -z "$PASSWORD_WEB" && -r "$RAIZ/.env" ]]; then
  PASSWORD_WEB="$(sed -n 's/^DASHBOARD_PASSWORD=//p' "$RAIZ/.env" | sed -n '1p' | tr -d "\"'\r")"
fi
if [[ -n "$PASSWORD_WEB" ]]; then
  COOKIE_WEB="obs_auth=$(printf '%s' "$PASSWORD_WEB" | node --input-type=module -e '
    import { readFileSync } from "node:fs";
    import { pathToFileURL } from "node:url";
    const { emitirSesion } = await import(pathToFileURL(process.argv[1]));
    process.stdout.write(await emitirSesion(readFileSync(0, "utf8")));
  ' "$RAIZ/web/lib/sesion.mjs")"
else
  COOKIE_WEB=""
fi

# `smoke_ruta <ruta>`: 200 o falla. Imprime el tiempo para que una pantalla que
# se degrada se vea aunque siga respondiendo.
#
# Se exporta (`export -f` abajo) porque `paso` ejecuta con `caffeinate`, que
# hace `exec` de un BINARIO y no ve las funciones del shell: sin exportarla,
# los seis pasos morían con "smoke_ruta: No such file or directory" y el gate
# los reportaba en rojo. Lo agarró la primera corrida del arreglo.
smoke_ruta() {
  local ruta="$1" codigo tiempo salida tipo
  salida="$(printf 'cookie = "%s"\n' "$COOKIE_WEB" | curl -K - -sS -o /dev/null --max-time 60 \
    -w '%{http_code} %{time_total} %{content_type}' "$URL_WEB$ruta" 2>/dev/null)" || {
      rojo "    No se completó la solicitud a $ruta"
      return 1
    }
  read -r codigo tiempo tipo <<< "$salida"
  tipo="${tipo%%;*}"
  printf '    (%ss)\n' "$tiempo"
  if [[ "$codigo" != "200" ]]; then
    if [[ "$codigo" == "307" || "$codigo" == "302" ]]; then
      rojo "    HTTP $codigo. Revisá la sesión y DASHBOARD_PASSWORD del servidor de prueba."
    else
      rojo "    HTTP $codigo (se esperaba 200)"
    fi
    return 1
  fi
  case "$ruta:$tipo" in
    /api/*:application/json) return 0 ;;
    /api/*) rojo "    Se esperaba JSON y llegó $tipo" ;;
    *:text/html) return 0 ;;
    *) rojo "    Se esperaba HTML y llegó $tipo" ;;
  esac
  return 1
}

export -f smoke_ruta rojo
export COOKIE_WEB URL_WEB

codigo_web="$(printf 'cookie = "%s"\n' "$COOKIE_WEB" | curl -K - -sS -o /dev/null --max-time 45 \
            -w '%{http_code}' "$URL_WEB/fuentes" 2>/dev/null || true)"
if [[ "$codigo_web" == "200" ]]; then
  # El tope es 60 s y no 20 porque el smoke pregunta "¿responde?", no "¿es
  # rápida?". Con 20 s, `/cobertura` daba FALLA en rojo estando en 200: medido
  # el 2026-08-17, tarda 21-23 s por `coberturaFenomenoRol`, que expande
  # `amenaza_evidencia` (~640k filas) con un LATERAL sobre jsonb. Un gate que
  # grita "roto" cuando algo está lento entrena a la gente a ignorarlo.
  #
  # Pero la lentitud no se esconde: se imprime el tiempo de cada página, así que
  # una que se degrada se ve aunque siga dando 200.
  for ruta in / /amenazas /seguimiento /revision /fuentes /cobertura /metricas /mapa \
              /carga /feed /resumen /aparcaderos /explorador-3d /laboratorio \
              /api/nucleo/instantanea /api/nucleo/salud \
              '/api/nucleo/situacion?ventana=24' /api/nucleo/situacion/catalogo \
              '/api/alertas/pendientes?ventana=24'; do
    paso "web: GET $ruta == 200" bash -c "smoke_ruta '$ruta'"
  done
elif [[ -z "$codigo_web" || "$codigo_web" == "000" ]]; then
  SALTEADOS+=("smoke de pantallas (sin conexión al tablero)")
  gris "No hubo conexión. Revisá URL_WEB o iniciá la web de prueba."
else
  FALLIDOS+=("web: GET /fuentes (HTTP $codigo_web)")
  rojo "FALLA: el tablero respondió HTTP $codigo_web en /fuentes. Revisá el servidor y la autenticación."
fi

# ---------------------------------------------------------------------------
# 7. Web: build
# ---------------------------------------------------------------------------
if [[ $RAPIDO -eq 1 ]]; then
  saltear "pnpm build"
else
  paso "web: build" bash -c "cd '$RAIZ/web' && pnpm build"
  gris "(el build reescribió web/.next: si tenías un \`pnpm dev\` levantado, reinicialo)"
fi

# ---------------------------------------------------------------------------
# 8. El último backup se puede leer completo
# ---------------------------------------------------------------------------
# Un backup que nadie verificó no es un backup. `verify-backup.sh` no necesita
# servidor. El ensayo de restauración en una base nueva se hace aparte.
RAIZ_BACKUP="${BACKUP_ROOT:-$HOME/backups/observatorio}"
ULTIMO_BACKUP="$(ls -1d "$RAIZ_BACKUP"/*/ 2>/dev/null | sort | tail -1 || true)"
if [[ -n "$ULTIMO_BACKUP" ]]; then
  paso "backup: el último se verifica ($(basename "$ULTIMO_BACKUP"))" \
    "$RAIZ/ops/verify-backup.sh" "${ULTIMO_BACKUP%/}"
else
  rojo "FALLA: backup: no hay ninguno en $RAIZ_BACKUP"
  FALLIDOS+=("backup: no hay ninguno")
fi

# ---------------------------------------------------------------------------
# Resumen
# ---------------------------------------------------------------------------
printf '\n\033[1m== resumen ==\033[0m\n'
for s in "${SALTEADOS[@]:-}"; do [[ -n "$s" ]] && gris "salteado: $s"; done

if [[ ${#FALLIDOS[@]} -eq 0 ]]; then
  if [[ $RAPIDO -eq 1 || ${#SALTEADOS[@]} -gt 0 ]]; then
    gris "Control incompleto. Quedaron pasos sin ejecutar."
    exit 3
  fi
  verde "todo en verde"
  exit 0
fi

rojo "${#FALLIDOS[@]} paso(s) en rojo:"
for f in "${FALLIDOS[@]}"; do rojo "  - $f"; done
exit 1
