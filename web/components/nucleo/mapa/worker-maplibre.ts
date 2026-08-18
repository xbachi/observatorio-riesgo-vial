import { getWorkerUrl, setWorkerUrl } from 'maplibre-gl';

/** Ruta pública del worker; la copia la hace `scripts/copiar-worker-maplibre.mjs` en `dev`/`build`. */
export const URL_WORKER_MAPLIBRE = '/maplibre/maplibre-gl-worker.mjs';

let configurado = false;

/**
 * Apunta MapLibre a un worker servido con MIME de JavaScript. Sin esto, con
 * MapLibre ≥ 6 bajo webpack, `import.meta.url` no es http(s) y la librería
 * crea el worker desde la URL de la página: el servidor responde HTML, el
 * worker nace muerto y ninguna fuente GeoJSON llega a dibujarse (el mapa
 * viejo `components/mapa-cliente.tsx` tiene el mismo problema; ver
 * docs/ESTADO-RAMA.md). Idempotente; llamar antes de `new Map(...)`.
 */
export function configurarWorkerMapLibre(): void {
  if (configurado || typeof window === 'undefined') return;
  configurado = true;
  if (getWorkerUrl() !== URL_WORKER_MAPLIBRE) setWorkerUrl(URL_WORKER_MAPLIBRE);
}
