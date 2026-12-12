#!/bin/bash
# Se ejecuta como postgres una sola vez en un volumen vacío.
set -euo pipefail
umask 077
cd "$PGDATA"
openssl req -x509 -newkey rsa:3072 -nodes -days 730 -subj '/CN=db' \
  -addext 'subjectAltName=DNS:db' -keyout server.key -out server.crt
printf '\nssl = on\n' >>postgresql.conf
sed -i '1i hostnossl all all all reject' pg_hba.conf
