#!/bin/bash
# Evaluación de sólo lectura antes de abrir puertos o habilitar el programador.
set -euo pipefail
cd "$(dirname "$0")"
docker compose up --wait --no-build --no-recreate -d web
docker compose run --rm --no-deps -T datos .venv/bin/python - <<'PY'
import os
from core import db
import scheduler

if not os.access("data/raw", os.W_OK):
    raise SystemExit("Faltan permisos para los documentos binarios.")
with db.obtener_conexion() as con:
    fila = con.execute("SELECT current_user, ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()").fetchone()
    if not fila or fila["current_user"] != "obs_ingesta" or not fila["ssl"]:
        raise SystemExit("Revisá la conexión del motor.")
    print(con.execute("SELECT count(*) AS fuentes_activas FROM sources WHERE activa").fetchone())
PY
docker compose exec -T web node --input-type=module - <<'JS'
import assert from "node:assert/strict";
const origin = process.env.DASHBOARD_ORIGIN;
const host = new URL(origin).host;
const url = "http://127.0.0.1:3000";
const headers = {origin, "x-forwarded-host":host, "x-forwarded-proto":"https"};
const get = (ruta) => fetch(url + ruta, {redirect:"manual", headers});
assert.equal((await get("/api/nucleo/salud")).status, 401);
const inicio = await get("/");
assert.equal(inicio.status, 307);
assert.equal(new URL(inicio.headers.get("location")).origin, origin);
const html = await (await get("/login")).text();
const accion = html.match(/name="(\$ACTION_ID_\w+)"/)?.[1];
assert.ok(accion);
const body = new FormData();
body.set(accion, "");
body.set("volver", "/");
body.set("password", process.env.DASHBOARD_PASSWORD);
const entrada = await fetch(url + "/login", {method:"POST", headers, body, redirect:"manual"});
assert.equal(entrada.status, 303);
const sesion = entrada.headers.get("set-cookie");
assert.ok(sesion?.includes("obs_auth=") && /Secure/i.test(sesion) && /HttpOnly/i.test(sesion));
headers.cookie = sesion.split(";")[0];
for (const ruta of ["/", "/fuentes", "/seguimiento", "/api/nucleo/salud", "/api/nucleo/situacion?ventana=24"]) {
  const r = await get(ruta);
  assert.equal(r.status, 200, ruta);
  if (ruta.startsWith("/api/")) assert.ok(await r.json());
  else assert.ok((await r.text()).includes("Guardia supervisada"), ruta);
}
console.log("Acceso, sesión, tablero, fuentes, seguimiento y consultas verificados.");
JS
