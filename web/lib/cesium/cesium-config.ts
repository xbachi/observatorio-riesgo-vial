/**
 * Arranque de Cesium sin cuenta de Cesium Ion.
 *
 * El plan original pedía un token de Ion para bajar terreno con relieve real.
 * Acá no hay token, así que el globo se arma con lo mismo que ya usa el mapa
 * 2D —tiles raster de OSM— sobre un elipsoide liso: se navega en 3D, se
 * inclina la cámara y se orbita, pero el terreno no tiene altura. La
 * diferencia es visual, no de datos: ninguna de las capas de este explorador
 * depende de la elevación.
 *
 * Si algún día aparece el token, `NEXT_PUBLIC_CESIUM_ION_API_KEY` lo enchufa
 * sin tocar el resto: `terrenoPorDefecto()` devuelve el terreno de Ion en vez
 * del elipsoide.
 */
import {
  Ion,
  EllipsoidTerrainProvider,
  OpenStreetMapImageryProvider,
  Rectangle,
  type TerrainProvider,
} from 'cesium';

/** Dónde busca Cesium sus Workers y Assets: `scripts/copiar-cesium-assets.mjs` los deja acá. */
export const RUTA_BASE_CESIUM = '/cesium/';

/**
 * Encuadre inicial: Argentina continental con un margen. No incluye el sector
 * antártico a propósito — arrancar con él mete la cámara tan arriba que el
 * país queda ilegible.
 */
export const RECTANGULO_ARGENTINA = Rectangle.fromDegrees(-74, -56, -52, -21);

let inicializado = false;

/** Token de Ion, si alguien lo configuró. Sin él el visor igual funciona. */
export function tokenIon(): string | null {
  const token = process.env.NEXT_PUBLIC_CESIUM_ION_API_KEY;
  return token && token.trim() !== '' ? token.trim() : null;
}

/**
 * Se llama una vez antes de construir el primer `Viewer`. Idempotente: el
 * componente del mapa puede remontarse y no pasa nada.
 */
export function inicializarCesium(): void {
  if (inicializado) return;
  inicializado = true;

  // Cesium lee esta global para resolver sus Workers y Assets. Tiene que estar
  // puesta ANTES de construir el primer `Viewer`.
  (window as unknown as { CESIUM_BASE_URL: string }).CESIUM_BASE_URL = RUTA_BASE_CESIUM;

  const token = tokenIon();
  if (token) {
    Ion.defaultAccessToken = token;
  } else {
    // Cesium trae un token de demo embebido que caduca y ensucia la consola con
    // 401. Vaciarlo deja explícito que acá no se usa ningún servicio de Ion.
    Ion.defaultAccessToken = '';
  }
}

/** Capa base: los mismos tiles OSM del mapa 2D, sin credencial. */
export function proveedorImagenBase(): OpenStreetMapImageryProvider {
  return new OpenStreetMapImageryProvider({
    url: 'https://tile.openstreetmap.org/',
    credit: '© OpenStreetMap contributors',
  });
}

/** Elipsoide liso mientras no haya token de Ion. */
export function terrenoPorDefecto(): TerrainProvider {
  return new EllipsoidTerrainProvider();
}
