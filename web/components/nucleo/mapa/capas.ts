/**
 * Construcción de todas las capas de MapLibre a partir de tokens + tratamiento,
 * en el orden en que se agregan al mapa (corredor de abajo hacia arriba:
 * áreas → amenazas → crudos → observaciones → eventos-línea → eventos-punto →
 * halos de selección → dibujo). Todas las capas usan `source` GeoJSON;
 * la selección se resuelve con `setFilter` sobre las mismas 4 fuentes de
 * datos, no con una fuente propia.
 */
import type { AddLayerObject, ExpressionSpecification, FilterSpecification } from 'maplibre-gl';

import type { CapaConceptual, Situacion, Subcategoria } from '@/data';

import { colorPorSeveridad, pinturaAreas } from './tratamientos-superposicion';
import type { TokensMapa } from './tokens-mapa';
import type { Tratamiento } from './tipos-mapa';

// ---------------------------------------------------------------------------
// Nombres de capa
// ---------------------------------------------------------------------------

export const IDS_CAPAS = {
  eventosAreaRelleno: 'eventos-area-relleno',
  eventosAreaPatron: 'eventos-area-patron',
  eventosAreaContorno: 'eventos-area-contorno',
  eventosAreaGlifo: 'eventos-area-glifo',

  amenazasCasing: 'amenazas-casing',
  amenazasLinea: 'amenazas-linea',
  amenazasLineaForzada: 'amenazas-linea-forzada',

  crudosPunto: 'crudos-punto',

  observacionesLinea: 'observaciones-linea',
  observacionesPunto: 'observaciones-punto',

  eventosLineaCasing: 'eventos-linea-casing',
  eventosLineaActivo: 'eventos-linea-activo',
  eventosLineaPronosticado: 'eventos-linea-pronosticado',
  eventosLineaSinConfirmar: 'eventos-linea-sin-confirmar',
  eventosLineaEnConflicto: 'eventos-linea-en-conflicto',
  eventosLineaEnConflictoOverlay: 'eventos-linea-en-conflicto-overlay',
  eventosLineaVencido: 'eventos-linea-vencido',
  eventosLineaRevocado: 'eventos-linea-revocado',

  eventosPunto: 'eventos-punto',
  eventosGlifo: 'eventos-glifo',

  // Un halo por (source, tipo de geometría) — no uno solo — porque la
  // selección puede caer en cualquiera de las 4 fuentes (`IdSeleccion.capa`
  // incluye 'amenaza' y 'crudo', no solo 'evento') y un layer de MapLibre
  // está atado a una única source.
  seleccionEventosLinea: 'seleccion-halo-linea',
  seleccionEventosPunto: 'seleccion-halo-punto',
  seleccionObservacionesLinea: 'seleccion-halo-observaciones-linea',
  seleccionObservacionesPunto: 'seleccion-halo-observaciones-punto',
  seleccionAmenazasLinea: 'seleccion-halo-amenazas-linea',
  seleccionCrudosPunto: 'seleccion-halo-crudos-punto',

  dibujoLinea: 'dibujo-linea',
  dibujoRelleno: 'dibujo-relleno',
  dibujoVertices: 'dibujo-vertices',
} as const;

export type IdCapa = (typeof IDS_CAPAS)[keyof typeof IDS_CAPAS];

// ---------------------------------------------------------------------------
// Filtros base (compuestos con el filtro de subcategoría en mapa-nucleo.tsx)
// ---------------------------------------------------------------------------

// Tipadas como `ExpressionSpecification` (no `FilterSpecification`, que además
// admite la sintaxis legacy): componerlas dentro de un `['all', …]` con el
// tipo unión ancho rompe la inferencia de TS contra las variantes legacy.
const ES_POLIGONO = ['==', ['geometry-type'], 'Polygon'] as ExpressionSpecification;
const ES_LINEA = ['==', ['geometry-type'], 'LineString'] as ExpressionSpecification;
const ES_PUNTO = ['==', ['geometry-type'], 'Point'] as ExpressionSpecification;
const TIENE_FENOMENO = ['!=', ['get', 'fenomeno'], null] as ExpressionSpecification;

const FILTRO_AREA_GLIFO = ['all', ES_POLIGONO, TIENE_FENOMENO] as ExpressionSpecification;
const FILTRO_PUNTO_GLIFO = ['all', ES_PUNTO, TIENE_FENOMENO] as ExpressionSpecification;

const FILTRO_FORZADA = ['==', ['get', 'forzada_por_cierre'], true] as ExpressionSpecification;
const FILTRO_NO_FORZADA = ['!=', ['get', 'forzada_por_cierre'], true] as ExpressionSpecification;

function filtroSituacionLinea(situacion: Situacion): ExpressionSpecification {
  return ['all', ES_LINEA, ['==', ['get', 'situacion'], situacion]] as ExpressionSpecification;
}

/** Filtro inicial (sin nada seleccionado) para las capas de halo. */
const SIN_SELECCION = ['==', ['id'], -1] as ExpressionSpecification;

/** `id ?? -1`: -1 nunca matchea un id real, así se "apaga" el halo sin tocar `visibility`. */
export function filtroSeleccion(id: number | null): FilterSpecification {
  return ['==', ['id'], id ?? -1];
}

// ---------------------------------------------------------------------------
// Filtros base por capa — para recomponer `['all', base, filtroSubcategoria]`
// sin perder el filtro de geometría/situación que cada capa ya tenía.
// ---------------------------------------------------------------------------

export const FILTROS_BASE_SUBCATEGORIA: Partial<Record<IdCapa, FilterSpecification>> = {
  [IDS_CAPAS.eventosAreaRelleno]: ES_POLIGONO,
  [IDS_CAPAS.eventosAreaPatron]: ES_POLIGONO,
  [IDS_CAPAS.eventosAreaContorno]: ES_POLIGONO,
  [IDS_CAPAS.eventosAreaGlifo]: FILTRO_AREA_GLIFO,
  [IDS_CAPAS.eventosLineaCasing]: ES_LINEA,
  [IDS_CAPAS.eventosLineaActivo]: filtroSituacionLinea('ACTIVO'),
  [IDS_CAPAS.eventosLineaPronosticado]: filtroSituacionLinea('PRONOSTICADO'),
  [IDS_CAPAS.eventosLineaSinConfirmar]: filtroSituacionLinea('SIN_CONFIRMAR'),
  [IDS_CAPAS.eventosLineaEnConflicto]: filtroSituacionLinea('EN_CONFLICTO'),
  [IDS_CAPAS.eventosLineaEnConflictoOverlay]: filtroSituacionLinea('EN_CONFLICTO'),
  [IDS_CAPAS.eventosLineaVencido]: filtroSituacionLinea('VENCIDO'),
  [IDS_CAPAS.eventosLineaRevocado]: filtroSituacionLinea('REVOCADO'),
  [IDS_CAPAS.eventosPunto]: ES_PUNTO,
  [IDS_CAPAS.eventosGlifo]: FILTRO_PUNTO_GLIFO,
  [IDS_CAPAS.observacionesLinea]: ES_LINEA,
  [IDS_CAPAS.observacionesPunto]: ES_PUNTO,
};

/** `['in', ['get','subcategoria'], ['literal', [...]]]`. Amenazas y crudos no tienen subcategoría: no se filtran. */
export function filtroSubcategorias(subs: ReadonlySet<Subcategoria>): FilterSpecification {
  return ['in', ['get', 'subcategoria'], ['literal', [...subs]]] as FilterSpecification;
}

// ---------------------------------------------------------------------------
// Expresiones compartidas
// ---------------------------------------------------------------------------

function colorPorEstadoAmenaza(tokens: TokensMapa): ExpressionSpecification {
  return [
    'match',
    ['get', 'estado'],
    'INFO',
    tokens.amenaza.INFO,
    'WATCH',
    tokens.amenaza.WATCH,
    'WARNING',
    tokens.amenaza.WARNING,
    'CRITICAL',
    tokens.amenaza.CRITICAL,
    tokens.amenaza.INFO,
  ] as ExpressionSpecification;
}

function anchoPorRangoEstadoAmenaza(): ExpressionSpecification {
  return ['interpolate', ['linear'], ['get', 'rango_estado'], 1, 2, 4, 5] as ExpressionSpecification;
}

/** Ancho base por situación (el casing de abajo suma 2 a este mismo valor). */
function anchoPorSituacion(): ExpressionSpecification {
  return [
    'match',
    ['get', 'situacion'],
    'ACTIVO',
    4,
    'PRONOSTICADO',
    3,
    'SIN_CONFIRMAR',
    2,
    'EN_CONFLICTO',
    4,
    'VENCIDO',
    2,
    'REVOCADO',
    2,
    3,
  ] as ExpressionSpecification;
}

/** Opacidad con feature-state: hover o seleccionado ⇒ 1; si no, 0.85. */
function opacidadHoverSeleccion(): ExpressionSpecification {
  return [
    'case',
    ['boolean', ['feature-state', 'hover'], false],
    1,
    ['boolean', ['feature-state', 'seleccionado'], false],
    1,
    0.85,
  ] as ExpressionSpecification;
}

// ---------------------------------------------------------------------------
// Grupos de capas
// ---------------------------------------------------------------------------

function capasArea(tokens: TokensMapa, tratamiento: Tratamiento): AddLayerObject[] {
  const pintura = pinturaAreas(tratamiento, tokens);
  const relleno: AddLayerObject = {
    id: IDS_CAPAS.eventosAreaRelleno,
    type: 'fill',
    source: 'eventos',
    filter: ES_POLIGONO,
    paint: pintura.relleno,
    ...(pintura.layoutRelleno ? { layout: pintura.layoutRelleno } : {}),
  };
  // Siempre existe (aunque el tratamiento no use patrón): así el efecto de
  // cambio de tratamiento sólo repinta claves, nunca agrega/saca capas.
  const patron: AddLayerObject = {
    id: IDS_CAPAS.eventosAreaPatron,
    type: 'fill',
    source: 'eventos',
    filter: ES_POLIGONO,
    paint: pintura.patron ?? { 'fill-opacity': 0 },
  };
  const contorno: AddLayerObject = {
    id: IDS_CAPAS.eventosAreaContorno,
    type: 'line',
    source: 'eventos',
    filter: ES_POLIGONO,
    paint: pintura.contorno,
  };
  return [relleno, patron, contorno];
}

function capasAmenazas(tokens: TokensMapa): AddLayerObject[] {
  const color = colorPorEstadoAmenaza(tokens);
  const ancho = anchoPorRangoEstadoAmenaza();
  return [
    {
      id: IDS_CAPAS.amenazasCasing,
      type: 'line',
      source: 'amenazas',
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': tokens.halo, 'line-width': ['+', ancho, 2] as ExpressionSpecification, 'line-opacity': 0.9 },
    },
    {
      id: IDS_CAPAS.amenazasLinea,
      type: 'line',
      source: 'amenazas',
      filter: FILTRO_NO_FORZADA,
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': ancho },
    },
    {
      // Cierre confirmado por autoridad vial: `line-dasharray` no es
      // data-driven, así que la única forma confiable de puntear SOLO estas
      // amenazas es una segunda capa con el filtro complementario, no un
      // `case` en el paint (ver la misma decisión en `mapa-cliente.tsx`).
      id: IDS_CAPAS.amenazasLineaForzada,
      type: 'line',
      source: 'amenazas',
      filter: FILTRO_FORZADA,
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': ancho, 'line-dasharray': [2, 1] },
    },
  ];
}

function capaCrudos(tokens: TokensMapa): AddLayerObject {
  return {
    id: IDS_CAPAS.crudosPunto,
    type: 'circle',
    source: 'crudos',
    paint: {
      'circle-radius': 3,
      'circle-color': tokens.capa.crudo,
      'circle-stroke-width': 1,
      'circle-stroke-color': tokens.halo,
    },
  };
}

function capasObservaciones(tokens: TokensMapa): AddLayerObject[] {
  const color = colorPorSeveridad(tokens);
  return [
    {
      id: IDS_CAPAS.observacionesLinea,
      type: 'line',
      source: 'observaciones',
      filter: ES_LINEA,
      paint: { 'line-color': color, 'line-width': 2, 'line-opacity': 0.8 },
    },
    {
      // Círculo hueco: opacidad de relleno 0 + sólo el trazo, para no
      // confundirse con el punto lleno de `eventos-punto`.
      id: IDS_CAPAS.observacionesPunto,
      type: 'circle',
      source: 'observaciones',
      filter: ES_PUNTO,
      paint: { 'circle-radius': 5, 'circle-opacity': 0, 'circle-stroke-width': 2, 'circle-stroke-color': color },
    },
  ];
}

function capasEventosLinea(tokens: TokensMapa): AddLayerObject[] {
  const color = colorPorSeveridad(tokens);
  const opacidad = opacidadHoverSeleccion();
  const anchoBase = anchoPorSituacion();

  return [
    {
      id: IDS_CAPAS.eventosLineaCasing,
      type: 'line',
      source: 'eventos',
      filter: ES_LINEA,
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': tokens.halo, 'line-width': ['+', anchoBase, 2] as ExpressionSpecification },
    },
    {
      id: IDS_CAPAS.eventosLineaActivo,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('ACTIVO'),
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': 4, 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaPronosticado,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('PRONOSTICADO'),
      paint: { 'line-color': color, 'line-width': 3, 'line-dasharray': [2, 2], 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaSinConfirmar,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('SIN_CONFIRMAR'),
      paint: { 'line-color': color, 'line-width': 2, 'line-dasharray': [1, 3], 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaEnConflicto,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('EN_CONFLICTO'),
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': 4, 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaEnConflictoOverlay,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('EN_CONFLICTO'),
      paint: { 'line-color': tokens.conflicto, 'line-width': 2, 'line-dasharray': [1, 1] },
    },
    {
      id: IDS_CAPAS.eventosLineaVencido,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('VENCIDO'),
      paint: { 'line-color': tokens.vencido, 'line-width': 2 },
    },
    {
      id: IDS_CAPAS.eventosLineaRevocado,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('REVOCADO'),
      paint: { 'line-color': tokens.revocado, 'line-width': 2, 'line-dasharray': [1, 2] },
    },
  ];
}

function capasEventosPunto(): AddLayerObject[] {
  return [
    {
      id: IDS_CAPAS.eventosPunto,
      type: 'symbol',
      source: 'eventos',
      filter: ES_PUNTO,
      layout: {
        'icon-image': ['concat', 'sit-', ['get', 'situacion'], '-', ['get', 'severidad']] as ExpressionSpecification,
        'icon-size': ['interpolate', ['linear'], ['zoom'], 4, 0.6, 10, 1] as ExpressionSpecification,
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
        'symbol-sort-key': ['-', 10, ['get', 'rango_severidad']] as ExpressionSpecification,
      },
    },
    {
      // Encima del símbolo de situación: mismo `icon-size` chico, sin sort-key
      // propio (siempre se dibuja después, ya queda arriba).
      id: IDS_CAPAS.eventosGlifo,
      type: 'symbol',
      source: 'eventos',
      filter: FILTRO_PUNTO_GLIFO,
      layout: {
        'icon-image': ['concat', 'fen-', ['coalesce', ['get', 'fenomeno'], 'ninguno']] as ExpressionSpecification,
        'icon-size': 0.55,
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
    },
    {
      // MapLibre ubica un symbol `point` en el centroide del polígono automáticamente.
      id: IDS_CAPAS.eventosAreaGlifo,
      type: 'symbol',
      source: 'eventos',
      filter: FILTRO_AREA_GLIFO,
      layout: {
        'symbol-placement': 'point',
        'icon-image': ['concat', 'fen-', ['coalesce', ['get', 'fenomeno'], 'ninguno']] as ExpressionSpecification,
        'icon-size': 0.55,
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
    },
  ];
}

function capasSeleccion(tokens: TokensMapa): AddLayerObject[] {
  function halo(id: string, source: string, tipo: 'line' | 'circle'): AddLayerObject {
    if (tipo === 'line') {
      return {
        id,
        type: 'line',
        source,
        filter: SIN_SELECCION,
        layout: { 'line-cap': 'round' },
        paint: { 'line-color': tokens.seleccion, 'line-width': 10, 'line-opacity': 0.45 },
      };
    }
    return {
      id,
      type: 'circle',
      source,
      filter: SIN_SELECCION,
      paint: { 'circle-radius': 20, 'circle-color': tokens.seleccion, 'circle-opacity': 0.3 },
    };
  }

  return [
    halo(IDS_CAPAS.seleccionEventosLinea, 'eventos', 'line'),
    halo(IDS_CAPAS.seleccionEventosPunto, 'eventos', 'circle'),
    halo(IDS_CAPAS.seleccionObservacionesLinea, 'observaciones', 'line'),
    halo(IDS_CAPAS.seleccionObservacionesPunto, 'observaciones', 'circle'),
    halo(IDS_CAPAS.seleccionAmenazasLinea, 'amenazas', 'line'),
    halo(IDS_CAPAS.seleccionCrudosPunto, 'crudos', 'circle'),
  ];
}

function capasDibujo(tokens: TokensMapa): AddLayerObject[] {
  return [
    {
      id: IDS_CAPAS.dibujoLinea,
      type: 'line',
      source: 'dibujo',
      filter: ['!=', ['geometry-type'], 'Point'],
      paint: { 'line-color': tokens.seleccion, 'line-width': 2, 'line-dasharray': [2, 1] },
    },
    {
      id: IDS_CAPAS.dibujoRelleno,
      type: 'fill',
      source: 'dibujo',
      filter: ES_POLIGONO,
      paint: { 'fill-color': tokens.seleccion, 'fill-opacity': 0.15 },
    },
    {
      id: IDS_CAPAS.dibujoVertices,
      type: 'circle',
      source: 'dibujo',
      filter: ES_PUNTO,
      paint: { 'circle-radius': 4, 'circle-color': tokens.halo, 'circle-stroke-color': tokens.seleccion, 'circle-stroke-width': 2 },
    },
  ];
}

/** Todas las capas, en el orden en que se agregan al mapa. */
export function construirCapas(tokens: TokensMapa, tratamiento: Tratamiento): AddLayerObject[] {
  return [
    ...capasArea(tokens, tratamiento),
    ...capasAmenazas(tokens),
    capaCrudos(tokens),
    ...capasObservaciones(tokens),
    ...capasEventosLinea(tokens),
    ...capasEventosPunto(),
    ...capasSeleccion(tokens),
    ...capasDibujo(tokens),
  ];
}

// ---------------------------------------------------------------------------
// Visibilidad por capa conceptual (checkboxes de la UI)
// ---------------------------------------------------------------------------

export const visibilidadPorCapaConceptual: Record<CapaConceptual, IdCapa[]> = {
  eventos: [
    IDS_CAPAS.eventosAreaRelleno,
    IDS_CAPAS.eventosAreaPatron,
    IDS_CAPAS.eventosAreaContorno,
    IDS_CAPAS.eventosAreaGlifo,
    IDS_CAPAS.eventosLineaCasing,
    IDS_CAPAS.eventosLineaActivo,
    IDS_CAPAS.eventosLineaPronosticado,
    IDS_CAPAS.eventosLineaSinConfirmar,
    IDS_CAPAS.eventosLineaEnConflicto,
    IDS_CAPAS.eventosLineaEnConflictoOverlay,
    IDS_CAPAS.eventosLineaVencido,
    IDS_CAPAS.eventosLineaRevocado,
    IDS_CAPAS.eventosPunto,
    IDS_CAPAS.eventosGlifo,
    IDS_CAPAS.seleccionEventosLinea,
    IDS_CAPAS.seleccionEventosPunto,
  ],
  observaciones: [IDS_CAPAS.observacionesLinea, IDS_CAPAS.observacionesPunto, IDS_CAPAS.seleccionObservacionesLinea, IDS_CAPAS.seleccionObservacionesPunto],
  predicciones: [IDS_CAPAS.amenazasCasing, IDS_CAPAS.amenazasLinea, IDS_CAPAS.amenazasLineaForzada, IDS_CAPAS.seleccionAmenazasLinea],
  crudos: [IDS_CAPAS.crudosPunto, IDS_CAPAS.seleccionCrudosPunto],
};

/** Capas de eventos que participan de la interacción (click/hover) y de `queryRenderedFeatures` para `idsVisibles`. */
export const CAPAS_INTERACTIVAS_EVENTOS: IdCapa[] = [
  IDS_CAPAS.eventosPunto,
  IDS_CAPAS.eventosLineaActivo,
  IDS_CAPAS.eventosLineaPronosticado,
  IDS_CAPAS.eventosLineaSinConfirmar,
  IDS_CAPAS.eventosLineaEnConflicto,
  IDS_CAPAS.eventosLineaVencido,
  IDS_CAPAS.eventosLineaRevocado,
  IDS_CAPAS.eventosAreaRelleno,
];

export const CAPAS_INTERACTIVAS_OBSERVACIONES: IdCapa[] = [IDS_CAPAS.observacionesPunto, IDS_CAPAS.observacionesLinea];
export const CAPAS_INTERACTIVAS_AMENAZAS: IdCapa[] = [IDS_CAPAS.amenazasLinea, IDS_CAPAS.amenazasLineaForzada];
export const CAPAS_INTERACTIVAS_CRUDOS: IdCapa[] = [IDS_CAPAS.crudosPunto];

/** Layer id de halo por `(capa, tipo de geometría)`. */
export const HALO_POR_CAPA: Record<'evento' | 'observacion' | 'amenaza' | 'crudo', { linea?: IdCapa; punto?: IdCapa }> = {
  evento: { linea: IDS_CAPAS.seleccionEventosLinea, punto: IDS_CAPAS.seleccionEventosPunto },
  observacion: { linea: IDS_CAPAS.seleccionObservacionesLinea, punto: IDS_CAPAS.seleccionObservacionesPunto },
  amenaza: { linea: IDS_CAPAS.seleccionAmenazasLinea },
  crudo: { punto: IDS_CAPAS.seleccionCrudosPunto },
};

/** `source` de cada capa seleccionable, para `setFeatureState`. */
export const SOURCE_POR_CAPA: Record<'evento' | 'observacion' | 'amenaza' | 'crudo', string> = {
  evento: 'eventos',
  observacion: 'observaciones',
  amenaza: 'amenazas',
  crudo: 'crudos',
};
