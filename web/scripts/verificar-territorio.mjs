// Desde web con Node 22. Prueba las funciones del visor sin dependencias de navegador.
// node --experimental-strip-types scripts/verificar-territorio.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  agrupar, encuadrar, limitesDe, PAIS, proyectar, traza,
} from "../components/territorio/proyeccion.ts";

const archivo = new URL("../public/cartografia/referencia-v1.json", import.meta.url);
const base = JSON.parse(readFileSync(archivo, "utf8"));
assert.equal(Object.keys(base.provincias).length, 24);
assert.ok(base.paises.ARG && base.ciudades.length > 100 && base.rutas.length > 1000);
const casos = Array.from({ length: 25000 }, (_, i) => ({
  id: i, lon: -73 + (i % 251) * .075, lat: -55 + Math.floor(i / 251) * .335,
}));
for (const [ancho, alto] of [[880, 720], [1280, 575], [390, 330], [320, 520], [1440, 1120]]) {
  const t = { ancho, alto };
  const p = proyectar(encuadrar(PAIS, t), t);
  const grupos = agrupar(casos, p, 32);
  assert.equal(new Set(grupos.flatMap((g) => g.miembros.map((m) => m.id))).size, casos.length);
  assert.equal(grupos.reduce((suma, g) => suma + g.miembros.length, 0), casos.length);
  for (const it of casos) {
    const { x, y } = p.aPantalla(it.lon, it.lat);
    const c = proyectar(p.acercar(2.4, x, y), t).aTierra(x, y);
    assert.ok(Math.abs(it.lon - c.lon) < 1e-8 && Math.abs(it.lat - c.lat) < 1e-8);
  }
  const vista = encuadrar(limitesDe(casos.slice(0, 1)), t);
  assert.deepEqual(proyectar(vista, t).aPantalla(casos[0].lon, casos[0].lat), { x: ancho / 2, y: alto / 2 });
}
assert.equal(traza({ type: "LineString", coordinates: [[-68, -34], [-67, -33]] }), "M12000 14000 13000 13000");
console.log("25.000 puntos conservados en cinco tamaños. Proyección, trazas y anclaje del zoom correctos.");
