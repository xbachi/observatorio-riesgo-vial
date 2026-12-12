#!/bin/bash
# Sólo para un destino nuevo. Los secretos no forman parte del código ni del dump.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
dominio="${1:-}"
if ! python3 - "$dominio" <<'PYTHON'
import ipaddress, re, sys
host = sys.argv[1]
if re.fullmatch(r"[0-9.]+", host):
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        sys.exit(1)
    sys.exit(0 if ip.is_global and not ip.is_multicast else 1)
dns = r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
sys.exit(0 if len(host) <= 253 and re.fullmatch(dns, host) else 1)
PYTHON
then
  echo 'Indicá el dominio o la IPv4 pública sin protocolo, puerto ni ruta.' >&2
  exit 2
fi
[[ ! -e .env && ! -L .env ]] || { echo 'Ya existe una configuración.' >&2; exit 1; }
mkdir -m 700 privado
mkdir privado/copias
openssl rand -hex 32 >privado/postgres
for rol in obs_web obs_ingesta obs_copia; do
  openssl rand -hex 32 >"privado/$rol"
done
printf 'DATABASE_URL=postgresql://obs_web:%s@db:5432/observatorio_guardia?sslmode=require\nDASHBOARD_PASSWORD=%s\n' \
  "$(cat privado/obs_web)" "$(openssl rand -hex 24)" >privado/web.env
printf 'DATABASE_URL=postgresql://obs_ingesta:%s@db:5432/observatorio_guardia?sslmode=require\n' \
  "$(cat privado/obs_ingesta)" >privado/datos.env
printf 'DOMINIO=%s\n' "$dominio" >.env
echo 'Accesos nuevos en privado/. Entregá sólo la clave del tablero al responsable.'
