/**
 * Tres tratamientos de pintura para POLÍGONOS superpuestos de la capa de
 * eventos (alertas SMN/incendios de categorías y severidades distintas sobre
 * la misma zona). `capas.ts` llama a `pinturaAreas` para armar
 * `eventos-area-relleno` / `-patron` / `-contorno`; `mapa-nucleo.tsx` usa
 * `descripcionTratamiento` para mostrar de qué está hecho cada uno.
 */
import type { ExpressionSpecification, FillLayerSpecification, LineLayerSpecification, Map as MapaLibre } from 'maplibre-gl';

import { CATEGORIAS_AMENAZA } from '@/data';

import type { TokensMapa } from './tokens-mapa';
import type { Tratamiento } from './tipos-mapa';

// ---------------------------------------------------------------------------
// Color por severidad — compartido con capas.ts
// ---------------------------------------------------------------------------

/** `['match', ['get','severidad'], 'baja', …, 'critica', …, desconocida]`. Usado por áreas, líneas y observaciones. */
export function colorPorSeveridad(tokens: TokensMapa): ExpressionSpecification {
  return [
    'match',
    ['get', 'severidad'],
    'baja',
    tokens.sev.baja,
    'media',
    tokens.sev.media,
    'alta',
    tokens.sev.alta,
    'critica',
    tokens.sev.critica,
    tokens.sev.desconocida,
  ] as ExpressionSpecification;
}

// ---------------------------------------------------------------------------
// Expresiones de patrón (por categoría / por densidad de severidad)
// ---------------------------------------------------------------------------

function patronPorCategoria(): ExpressionSpecification {
  return ['concat', 'hatch-cat-', ['get', 'categoria']] as ExpressionSpecification;
}

/**
 * Crítica densa, alta media, media rala; baja/desconocida sin patrón. El "sin
 * patrón" es una imagen transparente registrada (`hatch-ninguno`): una cadena
 * vacía o `null` hace que MapLibre loguee "Image null could not be loaded" por
 * cada rasgo.
 */
function patronPorDensidadSeveridad(): ExpressionSpecification {
  return [
    'case',
    ['==', ['get', 'severidad'], 'critica'],
    'hatch-sev-critica',
    ['==', ['get', 'severidad'], 'alta'],
    'hatch-sev-alta',
    ['==', ['get', 'severidad'], 'media'],
    'hatch-sev-media',
    'hatch-ninguno',
  ] as ExpressionSpecification;
}

// ---------------------------------------------------------------------------
// pinturaAreas
// ---------------------------------------------------------------------------

export interface PinturaAreas {
  relleno: NonNullable<FillLayerSpecification['paint']>;
  patron: NonNullable<FillLayerSpecification['paint']> | null;
  contorno: NonNullable<LineLayerSpecification['paint']>;
  layoutRelleno?: NonNullable<FillLayerSpecification['layout']>;
}

export function pinturaAreas(tratamiento: Tratamiento, tokens: TokensMapa): PinturaAreas {
  const color = colorPorSeveridad(tokens);

  switch (tratamiento) {
    case 'a': {
      // La intersección mezcla colores (amarillo+rojo = naranja falso): inútil para daltonismo,
      // por eso es el único tratamiento sin patrón.
      return {
        relleno: { 'fill-color': color, 'fill-opacity': 0.35 },
        patron: null,
        contorno: { 'line-color': color, 'line-width': 1 },
      };
    }
    case 'b': {
      return {
        relleno: { 'fill-color': color, 'fill-opacity': 0.06 },
        patron: { 'fill-pattern': patronPorCategoria() },
        contorno: {
          'line-color': color,
          'line-width': 3,
          'line-offset': ['*', -1.5, ['get', 'rango_severidad']] as ExpressionSpecification,
        },
      };
    }
    case 'c': {
      return {
        // Antes el relleno no fijaba `fill-color` (cae al negro de la spec):
        // una mancha negra al 28 % debajo de la trama es justo la "mancha
        // sucia" que tapaba calles y rutas. Ahora es del color de la
        // severidad, mucho más transparente, y se aclara todavía más a
        // partir de z9 para que el mapa base se vea a través.
        relleno: {
          'fill-color': color,
          'fill-opacity': ['interpolate', ['linear'], ['zoom'], 4, 0.22, 8, 0.16, 9, 0.1, 10, 0.04, 12, 0.02] as ExpressionSpecification,
        },
        layoutRelleno: { 'fill-sort-key': ['get', 'rango_severidad'] as ExpressionSpecification },
        // La trama en sí también se desvanece con el zoom: el SPRITE no
        // cambia (sigue siendo `patronPorDensidadSeveridad()`, con la
        // separación por severidad de `SEPARACION_POR_SEVERIDAD`), así que
        // la densidad de rayado sigue codificando severidad mientras la
        // trama todavía se alcanza a ver.
        patron: {
          'fill-pattern': patronPorDensidadSeveridad(),
          'fill-opacity': ['interpolate', ['linear'], ['zoom'], 4, 0.95, 8, 0.8, 9, 0.45, 10, 0.2, 12, 0.1] as ExpressionSpecification,
        },
        contorno: {
          'line-color': color,
          'line-width': ['interpolate', ['linear'], ['zoom'], 4, 1.3, 12, 2.6] as ExpressionSpecification,
          'line-opacity': 0.95,
          'line-offset': ['*', -1, ['get', 'rango_severidad']] as ExpressionSpecification,
        },
      };
    }
    default: {
      const _exhaustivo: never = tratamiento;
      return _exhaustivo;
    }
  }
}

export const descripcionTratamiento: Record<Tratamiento, { titulo: string; resumen: string; pro: string; contra: string }> = {
  a: {
    titulo: 'A — Relleno por severidad',
    resumen: 'Cada polígono se pinta según su severidad, con un contorno fino del mismo color.',
    pro: 'Simple de leer con una sola capa de color activa.',
    contra: 'La intersección de dos polígonos mezcla colores (amarillo + rojo = naranja falso) e ignora el daltonismo.',
  },
  b: {
    titulo: 'B — Contorno grueso escalonado + rayado por categoría',
    resumen: 'Relleno casi transparente, contorno grueso con offset por severidad y rayado por categoría.',
    pro: 'La categoría se sigue leyendo aunque los polígonos se superpongan.',
    contra: 'A zoom bajo se ensucia, y el color del contorno sigue siendo el único portador de severidad.',
  },
  c: {
    titulo: 'C — Orden por severidad + rayado por densidad (candidato)',
    resumen:
      'La severidad más alta se dibuja siempre arriba, la densidad del rayado codifica severidad, el contorno lleva offset escalonado y el glifo de fenómeno va en el centroide.',
    pro: 'Nunca queda tapada la severidad más alta; codifica severidad por tres canales (orden, densidad de rayado, glifo), no solo color.',
    contra: 'Más capas y sprites que mantener: el rayado requiere generar patrones por canvas.',
  },
};

// ---------------------------------------------------------------------------
// Patrones de rayado (canvas → `mapa.addImage`)
// ---------------------------------------------------------------------------

const TAMANO_PATRON_LOGICO = 16;
const PIXEL_RATIO_PATRON = 2;
// Antes 0.9: a esa opacidad, la trama por sí sola ya ensuciaba el mapa base
// incluso con el relleno bien transparente. Más fina y más espaciada, como
// pide el cliente.
const ALFA_PATRON = 0.55;

const SEPARACION_POR_SEVERIDAD: Record<'critica' | 'alta' | 'media', number> = {
  critica: 6,
  alta: 9,
  media: 13,
};
const SEPARACION_CATEGORIA = 10;

/** Rayado a 45° con separación `separacionPx` (en px lógicos, sin el `pixelRatio`), en `color`. */
function dibujarRayado(color: string, separacionPx: number): ImageData {
  const tamano = TAMANO_PATRON_LOGICO * PIXEL_RATIO_PATRON;
  const separacion = separacionPx * PIXEL_RATIO_PATRON;
  const canvas = document.createElement('canvas');
  canvas.width = tamano;
  canvas.height = tamano;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('No se pudo crear el contexto 2D para el patrón de rayado.');

  ctx.clearRect(0, 0, tamano, tamano);
  ctx.strokeStyle = color;
  ctx.globalAlpha = ALFA_PATRON;
  // Antes `Math.max(1, PIXEL_RATIO_PATRON)` (1 px lógico, grueso). Más fino.
  ctx.lineWidth = Math.max(1, PIXEL_RATIO_PATRON * 0.55);
  ctx.save();
  ctx.translate(tamano / 2, tamano / 2);
  ctx.rotate(Math.PI / 4);
  const mitad = tamano; // de sobra: al rotar 45° hay que cubrir más que el lienzo original
  for (let x = -mitad; x <= mitad; x += separacion) {
    ctx.beginPath();
    ctx.moveTo(x, -mitad);
    ctx.lineTo(x, mitad);
    ctx.stroke();
  }
  ctx.restore();
  return ctx.getImageData(0, 0, tamano, tamano);
}

function agregarPatron(mapa: MapaLibre, nombre: string, color: string, separacionPx: number): void {
  const datos = dibujarRayado(color, separacionPx);
  if (mapa.hasImage(nombre)) mapa.removeImage(nombre);
  mapa.addImage(nombre, datos, { pixelRatio: PIXEL_RATIO_PATRON });
}

/** Imagen 4×4 totalmente transparente: el "sin patrón" explícito de baja/desconocida. */
function imagenTransparente(): ImageData {
  const lienzo = document.createElement('canvas');
  lienzo.width = 4;
  lienzo.height = 4;
  const ctx = lienzo.getContext('2d');
  if (!ctx) throw new Error('canvas 2d no disponible');
  return ctx.getImageData(0, 0, 4, 4);
}

/** Registra `hatch-sev-critica|alta|media`, `hatch-ninguno` y `hatch-cat-<categoria>` (8). Reemplaza si ya existían (tema/tokens cambiaron). */
export function registrarPatrones(mapa: MapaLibre, tokens: TokensMapa): void {
  if (!mapa.hasImage('hatch-ninguno')) mapa.addImage('hatch-ninguno', imagenTransparente(), { pixelRatio: PIXEL_RATIO_PATRON });
  for (const severidad of Object.keys(SEPARACION_POR_SEVERIDAD) as (keyof typeof SEPARACION_POR_SEVERIDAD)[]) {
    agregarPatron(mapa, `hatch-sev-${severidad}`, tokens.sev[severidad], SEPARACION_POR_SEVERIDAD[severidad]);
  }
  for (const categoria of CATEGORIAS_AMENAZA) {
    agregarPatron(mapa, `hatch-cat-${categoria}`, tokens.categoria[categoria], SEPARACION_CATEGORIA);
  }
}
