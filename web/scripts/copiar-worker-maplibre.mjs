// Copia el worker de MapLibre (y el chunk compartido que importa) a public/maplibre/.
//
// Por qué: MapLibre ≥ 6 resuelve la URL de su worker con `import.meta.url` del
// módulo principal. Bajo webpack (Next) esa URL no es http(s), así que MapLibre
// termina creando un *module worker* desde la URL de la página, el servidor
// responde HTML y el worker nace muerto: ninguna fuente GeoJSON se procesa y el
// mapa queda sin rasgos. La solución oficial es `setWorkerUrl(...)` apuntando a
// un archivo servido con MIME de JavaScript; acá se sirve desde /public para
// que quede siempre alineado con la versión instalada. Corre en `dev` y `build`.
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const origen = join(raiz, 'node_modules', 'maplibre-gl', 'dist');
const destino = join(raiz, 'public', 'maplibre');
const version = JSON.parse(readFileSync(join(raiz, 'node_modules', 'maplibre-gl', 'package.json'), 'utf8')).version;

mkdirSync(destino, { recursive: true });
for (const archivo of ['maplibre-gl-worker.mjs', 'maplibre-gl-shared.mjs']) {
  copyFileSync(join(origen, archivo), join(destino, archivo));
}
writeFileSync(join(destino, 'VERSION'), `${version}\n`);
console.log(`[maplibre] worker ${version} copiado a public/maplibre/`);
