/**
 * Estilo base de MapLibre: un único raster OSM + una capa de fondo (para que
 * el color de espera antes de que carguen los tiles sea el del tema, no
 * blanco). Sin `glyphs`: no hay fuente de glifos servida, así que ninguna
 * capa de `capas.ts` puede usar `text-field`.
 */
import type { Map as MapaLibre, RasterLayerSpecification, StyleSpecification } from 'maplibre-gl';

import type { Tema } from '@/lib/nucleo/tema';

const ATRIBUCION_OSM = '© OpenStreetMap contributors';
const ID_CAPA_RASTER = 'osm';

/**
 * El raster OSM claro sin tratar competía en color con los eventos (era el
 * elemento más saturado de la pantalla). Desaturado a menos de la mitad y
 * con un pelo menos de contraste — no tan lavado como para perder rutas y
 * ríos, que siguen siendo la referencia geográfica.
 */
export const PINTURA_RASTER_CLARO: NonNullable<RasterLayerSpecification['paint']> = {
  'raster-saturation': -0.4,
  'raster-brightness-min': 0.16,
  'raster-brightness-max': 0.98,
  'raster-contrast': -0.08,
};

export const PINTURA_RASTER_OSCURO: NonNullable<RasterLayerSpecification['paint']> = {
  'raster-saturation': -0.85,
  'raster-brightness-min': 0.08,
  'raster-brightness-max': 0.55,
  'raster-contrast': 0.1,
};

const CLAVES_RASTER_TEMA = ['raster-saturation', 'raster-brightness-min', 'raster-brightness-max', 'raster-contrast'] as const;

/** Valores neutros de la especificación: a qué vuelve una clave que el tema claro no toca. */
const DEFECTO_RASTER: Record<(typeof CLAVES_RASTER_TEMA)[number], number> = {
  'raster-saturation': 0,
  'raster-brightness-min': 0,
  'raster-brightness-max': 1,
  'raster-contrast': 0,
};

function pinturaRasterDelTema(tema: Tema): NonNullable<RasterLayerSpecification['paint']> {
  return tema === 'oscuro' ? PINTURA_RASTER_OSCURO : PINTURA_RASTER_CLARO;
}

/** `colorFondo` es el hex de `--mapa-fondo` (MapLibre no parsea `oklch()`, así que se recibe ya resuelto). */
export function estiloBase(tema: Tema, colorFondo: string): StyleSpecification {
  return {
    version: 8,
    sources: {
      osm: {
        type: 'raster',
        tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        tileSize: 256,
        attribution: ATRIBUCION_OSM,
      },
    },
    layers: [
      { id: 'fondo', type: 'background', paint: { 'background-color': colorFondo } },
      { id: ID_CAPA_RASTER, type: 'raster', source: 'osm', paint: pinturaRasterDelTema(tema) },
    ],
  };
}

/** Reaplica el tratamiento raster (saturación/brillo/contraste) cuando cambia el tema, sin reconstruir el estilo. */
export function aplicarTemaRaster(mapa: MapaLibre, tema: Tema): void {
  if (!mapa.getLayer(ID_CAPA_RASTER)) return;
  const pintura = pinturaRasterDelTema(tema);
  for (const clave of CLAVES_RASTER_TEMA) {
    mapa.setPaintProperty(ID_CAPA_RASTER, clave, pintura[clave] ?? DEFECTO_RASTER[clave]);
  }
}
