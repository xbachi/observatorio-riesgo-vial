/**
 * Herramienta de dibujo imperativa sobre el canvas del mapa: no usa React,
 * mantiene su propio estado en la source `dibujo` y notifica cambios por
 * `modo.onCambio`. `mapa-nucleo.tsx` la reinstala cada vez que cambia
 * `modoDibujo` (efecto (f)) y siempre debe invocar la función de limpieza
 * que devuelve, en el cleanup de ese efecto.
 */
import type { GeoJSONSource, Map as MapaLibre, MapMouseEvent } from 'maplibre-gl';

import type { Posicion } from '@/data';

import type { ModoDibujo } from './tipos-mapa';

export interface RefsDibujo {
  /** Espejo síncrono de los vértices en curso: el manejador de teclado/click lo lee y lo muta directamente. */
  coordenadas: Posicion[];
}

const ID_FUENTE = 'dibujo';

type DatosFuenteDibujo = Parameters<GeoJSONSource['setData']>[0];

function rasgoVertices(coordenadas: Posicion[]) {
  return coordenadas.map((coordenada, indice) => ({
    type: 'Feature' as const,
    id: indice,
    geometry: { type: 'Point' as const, coordinates: coordenada },
    properties: {},
  }));
}

function geometriaDelTrazo(tipo: ModoDibujo['tipo'], coordenadas: Posicion[]) {
  if (tipo === 'punto') {
    return coordenadas.length > 0 ? { type: 'Point' as const, coordinates: coordenadas[0]! } : null;
  }
  if (tipo === 'linea') {
    return coordenadas.length >= 2 ? { type: 'LineString' as const, coordinates: coordenadas } : null;
  }
  // 'poligono': el anillo se cierra repitiendo el primer vértice al final.
  return coordenadas.length >= 3 ? { type: 'Polygon' as const, coordinates: [[...coordenadas, coordenadas[0]!]] } : null;
}

function actualizarFuente(mapa: MapaLibre, tipo: ModoDibujo['tipo'], coordenadas: Posicion[]): void {
  const fuente = mapa.getSource(ID_FUENTE) as GeoJSONSource | undefined;
  if (!fuente) return;
  const geometria = geometriaDelTrazo(tipo, coordenadas);
  const rasgos = [
    ...(geometria ? [{ type: 'Feature' as const, id: 'trazo', geometry: geometria, properties: {} }] : []),
    ...rasgoVertices(coordenadas),
  ];
  fuente.setData({ type: 'FeatureCollection', features: rasgos } as unknown as DatosFuenteDibujo);
}

/** Instala los manejadores de dibujo y devuelve la función de limpieza. Si `modo` es `null`, no hace nada y limpia enseguida. */
export function instalarDibujo(mapa: MapaLibre, modo: ModoDibujo | null, refs: RefsDibujo): () => void {
  // Aplicar también los cambios hechos desde la lista de vértices, las
  // coordenadas escritas y el cambio de pestaña (incluido limpiar el trazo).
  actualizarFuente(mapa, modo?.tipo ?? 'punto', refs.coordenadas);
  if (!modo || modo.soloLectura) return () => {};

  const canvas = mapa.getCanvas();
  const cursorPrevio = canvas.style.cursor;
  canvas.style.cursor = 'crosshair';

  const notificar = () => {
    actualizarFuente(mapa, modo.tipo, refs.coordenadas);
    modo.onCambio(refs.coordenadas);
  };

  const alClick = (e: MapMouseEvent) => {
    canvas.focus({ preventScroll: true });
    const punto: Posicion = [e.lngLat.wrap().lng, e.lngLat.lat];
    const anterior = refs.coordenadas.at(-1);
    if (e.originalEvent.detail > 1 || (anterior && anterior[0] === punto[0] && anterior[1] === punto[1])) return;
    refs.coordenadas = modo.tipo === 'punto' ? [punto] : [...refs.coordenadas, punto];
    notificar();
  };

  const cerrar = (e: MapMouseEvent) => e.preventDefault();

  const deshacer = () => {
    refs.coordenadas = refs.coordenadas.slice(0, -1);
    notificar();
  };

  const limpiar = () => {
    refs.coordenadas = [];
    notificar();
  };

  const alTeclado = (e: KeyboardEvent) => {
    if (e.defaultPrevented || e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Backspace' || e.key === 'Escape') {
      e.preventDefault();
      if (e.key === 'Backspace') deshacer();
      else limpiar();
    }
  };

  mapa.on('click', alClick);
  mapa.on('dblclick', cerrar);
  canvas.addEventListener('keydown', alTeclado);

  return () => {
    mapa.off('click', alClick);
    mapa.off('dblclick', cerrar);
    canvas.removeEventListener('keydown', alTeclado);
    canvas.style.cursor = cursorPrevio;
  };
}
