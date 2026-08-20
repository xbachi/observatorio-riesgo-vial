// Copia los assets estáticos de Cesium a public/cesium/.
//
// Por qué: Cesium no es un bundle único. En runtime pide por HTTP sus Workers,
// las texturas de `Assets`, los widgets CSS y las libs de `ThirdParty`,
// resolviéndolos contra `window.CESIUM_BASE_URL`. Bajo webpack (Next) esos
// archivos no entran al grafo de módulos —no hay `import` que los mencione— así
// que si no se copian a /public el visor arranca y queda negro: el terreno
// nunca se teja y la consola escupe 404 de *.js de Workers. Mismo criterio que
// `copiar-worker-maplibre.mjs`: se sirven desde /public para que queden siempre
// alineados con la versión instalada. Corre en `dev` y `build`.
import { cpSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const origen = join(raiz, 'node_modules', 'cesium', 'Build', 'Cesium');
const destino = join(raiz, 'public', 'cesium');
const version = JSON.parse(readFileSync(join(raiz, 'node_modules', 'cesium', 'package.json'), 'utf8')).version;

mkdirSync(destino, { recursive: true });
for (const carpeta of ['Workers', 'Assets', 'ThirdParty', 'Widgets']) {
  cpSync(join(origen, carpeta), join(destino, carpeta), { recursive: true });
}
writeFileSync(join(destino, 'VERSION'), `${version}\n`);
console.log(`[cesium] assets ${version} copiados a public/cesium/`);
