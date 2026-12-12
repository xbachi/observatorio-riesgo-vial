import { strict as assert } from "node:assert";
import { emitirSesion, sesionValida, duracionSegundos } from "../lib/sesion.mjs";

const clave = crypto.randomUUID();
const inicio = 1797000000;
const token = await emitirSesion(clave, inicio);
assert.notEqual(token, await emitirSesion(clave, inicio));
assert.ok(await sesionValida(token, clave, inicio));
assert.ok(await sesionValida(token, clave, inicio + duracionSegundos - 1));
assert.equal(await sesionValida(token, clave, inicio - 1), false);
assert.equal(await sesionValida(token, clave, inicio + duracionSegundos), false);
assert.equal(await sesionValida(token, "cambiada", inicio), false);
for (const valor of [undefined, "", "a".repeat(64), token.slice(0, -2),
  token.replace(String(inicio), String(inicio - 1)), token.replace("v1.", "v2.")]) {
  assert.equal(await sesionValida(valor, clave, inicio), false);
}
