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

import { NOMBRE_PATRON_BLOQUEO_LINEA, nombreSpriteClaveGlifo, TAMANO_POR_SEVERIDAD } from './simbolos';
import { colorPorSeveridad, pinturaAreas } from './tratamientos-superposicion';
import type { TokensMapa } from './tokens-mapa';
import type { Tratamiento } from './tipos-mapa';

// ---------------------------------------------------------------------------
// Tamaño/zoom compartido por el disco de situación y su glifo (para que
// crezcan juntos): ver `capasEventosPunto`.
// ---------------------------------------------------------------------------

const ZOOM_ICONO_MIN = 4;
const ZOOM_ICONO_MAX = 11;
const FACTOR_ICONO_MIN = 0.72;
const FACTOR_ICONO_MAX = 1.15;

/** Factor de `icon-size` que crece con el zoom (0,72 en z4 → 1,15 en z11). */
function factorZoomIcono(): ExpressionSpecification {
  return ['interpolate', ['linear'], ['zoom'], ZOOM_ICONO_MIN, FACTOR_ICONO_MIN, ZOOM_ICONO_MAX, FACTOR_ICONO_MAX] as ExpressionSpecification;
}

/**
 * Mismo factor que `factorZoomIcono`, multiplicado por una constante — para
 * un `icon-size` que además depende de la severidad (o de cualquier otro
 * dato). IMPORTANTE: MapLibre exige que una expresión con `zoom` sea la capa
 * MÁS EXTERNA de la propiedad ("zoom expression may only be used as input to
 * a top-level step or interpolate"); envolver `factorZoomIcono()` en un `*`
 * afuera de un `interpolate` no tira ninguna excepción en JS — el mapa
 * simplemente descarta la capa en silencio (evento `error` asíncrono, sin
 * throw). Por eso esto NO es `['*', factor, factorZoomIcono()]`: es su
 * propio `interpolate` con el factor ya multiplicado en cada parada.
 */
function escalaZoomIcono(factor: number): ExpressionSpecification {
  return ['interpolate', ['linear'], ['zoom'], ZOOM_ICONO_MIN, factor * FACTOR_ICONO_MIN, ZOOM_ICONO_MAX, factor * FACTOR_ICONO_MAX] as ExpressionSpecification;
}

/** Tamaño lógico (px) del disco de situación según severidad — mismo `TAMANO_POR_SEVERIDAD` que arma los sprites `sit-*`. */
function tamanoDiscoPorSeveridad(): ExpressionSpecification {
  return [
    'match',
    ['get', 'severidad'],
    'critica',
    TAMANO_POR_SEVERIDAD.critica,
    'alta',
    TAMANO_POR_SEVERIDAD.alta,
    'media',
    TAMANO_POR_SEVERIDAD.media,
    'baja',
    TAMANO_POR_SEVERIDAD.baja,
    TAMANO_POR_SEVERIDAD.desconocida,
  ] as ExpressionSpecification;
}

/**
 * `icon-size` del glifo de evento: ~62 % del diámetro del disco de
 * situación, creciendo junto con él. Mismo motivo que `escalaZoomIcono`: el
 * `interpolate` sobre zoom tiene que quedar como envoltorio más externo, así
 * que la severidad se multiplica DENTRO de cada parada, no afuera del todo.
 */
function iconSizeGlifoEvento(): ExpressionSpecification {
  const escala = 0.62 / 32;
  return [
    'interpolate',
    ['linear'],
    ['zoom'],
    ZOOM_ICONO_MIN,
    ['*', FACTOR_ICONO_MIN * escala, tamanoDiscoPorSeveridad()] as ExpressionSpecification,
    ZOOM_ICONO_MAX,
    ['*', FACTOR_ICONO_MAX * escala, tamanoDiscoPorSeveridad()] as ExpressionSpecification,
  ] as ExpressionSpecification;
}

// ---------------------------------------------------------------------------
// Nombres de capa
// ---------------------------------------------------------------------------

export const IDS_CAPAS = {
  eventosAreaRelleno: 'eventos-area-relleno',
  eventosAreaPatron: 'eventos-area-patron',
  eventosAreaContorno: 'eventos-area-contorno',
  eventosAreaGlifoFondo: 'eventos-area-glifo-fondo',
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
  eventosLineaBloqueoPatron: 'eventos-linea-bloqueo-patron',
  eventosLineaExtremos: 'eventos-linea-extremos',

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

// Antes se exigía `fenomeno != null` para dibujar glifo: como ahora hay una
// clave de glifo para TODO evento (`claveIconoEvento`, con la categoría como
// último respaldo), el glifo se dibuja siempre — dejar sin ícono un evento
// 'otro' era justamente el hueco que hacía "un incendio, un humo y una
// barrera" indistinguibles de un punto pelado.
const FILTRO_AREA_GLIFO = ES_POLIGONO;
const FILTRO_PUNTO_GLIFO = ES_PUNTO;

const FILTRO_FORZADA = ['==', ['get', 'forzada_por_cierre'], true] as ExpressionSpecification;
const FILTRO_NO_FORZADA = ['!=', ['get', 'forzada_por_cierre'], true] as ExpressionSpecification;

function filtroSituacionLinea(situacion: Situacion): ExpressionSpecification {
  return ['all', ES_LINEA, ['==', ['get', 'situacion'], situacion]] as ExpressionSpecification;
}

/**
 * "Tránsito imposible": cierres totales (ruta o frontera) mientras están
 * vigentes/en disputa. Sólo compone campos que YA vienen resueltos en
 * `properties` (`tipo`, `situacion`) — no inventa un estado nuevo.
 */
const FILTRO_TRANSITO_IMPOSIBLE = [
  'all',
  ES_LINEA,
  ['in', ['get', 'tipo'], ['literal', ['corte_total', 'frontera_cerrada']]],
  ['in', ['get', 'situacion'], ['literal', ['ACTIVO', 'EN_CONFLICTO']]],
] as ExpressionSpecification;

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
  [IDS_CAPAS.eventosAreaGlifoFondo]: FILTRO_AREA_GLIFO,
  [IDS_CAPAS.eventosAreaGlifo]: FILTRO_AREA_GLIFO,
  [IDS_CAPAS.eventosLineaCasing]: ES_LINEA,
  [IDS_CAPAS.eventosLineaActivo]: filtroSituacionLinea('ACTIVO'),
  [IDS_CAPAS.eventosLineaPronosticado]: filtroSituacionLinea('PRONOSTICADO'),
  [IDS_CAPAS.eventosLineaSinConfirmar]: filtroSituacionLinea('SIN_CONFIRMAR'),
  [IDS_CAPAS.eventosLineaEnConflicto]: filtroSituacionLinea('EN_CONFLICTO'),
  [IDS_CAPAS.eventosLineaEnConflictoOverlay]: filtroSituacionLinea('EN_CONFLICTO'),
  [IDS_CAPAS.eventosLineaVencido]: filtroSituacionLinea('VENCIDO'),
  [IDS_CAPAS.eventosLineaRevocado]: filtroSituacionLinea('REVOCADO'),
  [IDS_CAPAS.eventosLineaBloqueoPatron]: FILTRO_TRANSITO_IMPOSIBLE,
  // Fuente propia ('eventos-extremos'): sus rasgos son Point, no LineString.
  [IDS_CAPAS.eventosLineaExtremos]: ES_PUNTO,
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

/**
 * Ancho de BANDA por `rango_estado`, a un zoom de referencia. Deliberadamente
 * mucho más ancho que un tramo de evento (`anchoBasePorSituacion`, que a la
 * misma referencia da 3,2–4 px): una amenaza es inferencia propia sobre un
 * tramo de `red_vial`, no un hecho puntual, y tiene que leerse como una banda
 * difusa detrás de la ruta, nunca como una línea nítida.
 */
function anchoBandaPorRangoEstadoAmenaza(multiplicador: number, delta: number): ExpressionSpecification {
  return ['interpolate', ['linear'], ['get', 'rango_estado'], 1, 8 * multiplicador + delta, 4, 14 * multiplicador + delta] as ExpressionSpecification;
}

/**
 * Igual que `anchoPorSituacion` (ver ese comentario para la regla de
 * `interpolate` sobre `zoom`): la banda también crece con el zoom, para
 * seguir leyéndose ancha tanto en el país entero como sobre una ciudad.
 */
function anchoBandaAmenaza(delta = 0): ExpressionSpecification {
  return [
    'interpolate',
    ['linear'],
    ['zoom'],
    4,
    anchoBandaPorRangoEstadoAmenaza(0.7, delta),
    8,
    anchoBandaPorRangoEstadoAmenaza(1, delta),
    14,
    anchoBandaPorRangoEstadoAmenaza(1.9, delta),
  ] as ExpressionSpecification;
}

/** Ancho por situación a un zoom de referencia; `delta` sirve para el casing (+6) sin romper la regla de `zoom` de más abajo. */
function anchoBasePorSituacion(multiplicador: number, delta = 0): ExpressionSpecification {
  return [
    'match',
    ['get', 'situacion'],
    'ACTIVO',
    4 * multiplicador + delta,
    'PRONOSTICADO',
    3.2 * multiplicador + delta,
    'SIN_CONFIRMAR',
    2.2 * multiplicador + delta,
    'EN_CONFLICTO',
    4 * multiplicador + delta,
    'VENCIDO',
    2.2 * multiplicador + delta,
    'REVOCADO',
    2.2 * multiplicador + delta,
    3 * multiplicador + delta,
  ] as ExpressionSpecification;
}

/**
 * Ancho por situación que CRECE con el zoom (a z4 no desaparece; a z14 se lee
 * como una calzada, no como un hilo). z8 queda igual que el ancho "de
 * referencia" anterior, para no pegar un salto en el zoom por defecto.
 *
 * `delta`/`factor` se hornean DENTRO de cada parada del `interpolate` (nunca
 * como un `+`/`*` por afuera): MapLibre exige que una expresión con `zoom`
 * quede como la envoltura más externa de la propiedad, y envolverla en otro
 * operador no tira excepción — sólo hace que el mapa descarte la capa en
 * silencio (ver `escalaZoomIcono`, misma regla).
 */
function anchoPorSituacion(delta = 0, factor = 1): ExpressionSpecification {
  return [
    'interpolate',
    ['linear'],
    ['zoom'],
    4,
    anchoBasePorSituacion(0.8 * factor, delta),
    8,
    anchoBasePorSituacion(1 * factor, delta),
    14,
    anchoBasePorSituacion(2 * factor, delta),
  ] as ExpressionSpecification;
}

/**
 * Clave de glifo por evento: `tipo` (el más específico) → `subcategoria`
 * (incendio/humo, crecida, sismo, volcán, que no tienen `tipo` propio) →
 * ícono de `categoria` como último respaldo. Todo sale de campos que YA
 * vienen resueltos en `properties`; esto sólo elige qué sprite pintar.
 */
function claveIconoEvento(): ExpressionSpecification {
  return [
    'match',
    ['get', 'tipo'],
    'corte_total',
    nombreSpriteClaveGlifo('corte-total'),
    'corte_parcial',
    nombreSpriteClaveGlifo('corte-parcial'),
    'obra',
    nombreSpriteClaveGlifo('obra'),
    'accidente',
    nombreSpriteClaveGlifo('accidente'),
    'restriccion_vehicular',
    nombreSpriteClaveGlifo('restriccion'),
    'frontera_cerrada',
    nombreSpriteClaveGlifo('frontera'),
    'frontera_demora',
    nombreSpriteClaveGlifo('frontera'),
    'manifestacion_en_curso',
    nombreSpriteClaveGlifo('manifestacion'),
    'conflicto_anunciado',
    nombreSpriteClaveGlifo('conflicto'),
    ['lluvia', 'tormenta'],
    nombreSpriteClaveGlifo('precipitacion'),
    ['agua_sobre_calzada', 'crecida'],
    nombreSpriteClaveGlifo('agua'),
    'nieve_hielo',
    nombreSpriteClaveGlifo('nieve'),
    'viento_fuerte',
    nombreSpriteClaveGlifo('viento'),
    'visibilidad_reducida',
    nombreSpriteClaveGlifo('visibilidad'),
    // 'otro' (incendio, humo, sismo, volcán, y lo que no tenga tipo propio)
    [
      'match',
      ['get', 'subcategoria'],
      'incendio',
      nombreSpriteClaveGlifo('incendio'),
      'humo',
      nombreSpriteClaveGlifo('incendio'),
      'crecida',
      nombreSpriteClaveGlifo('agua'),
      'sismo',
      nombreSpriteClaveGlifo('sismo'),
      'volcan',
      nombreSpriteClaveGlifo('volcan'),
      ['concat', 'cat-', ['get', 'categoria']],
    ] as ExpressionSpecification,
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

/**
 * Amenazas = inferencia propia del motor sobre un tramo de `red_vial`, NO un
 * hecho reportado: tienen que diferenciarse de un evento por FORMA, no sólo
 * por color, o una predicción se lee a simple vista como un corte real. Acá
 * se dibujan como una banda ancha y translúcida, sin casing nítido ni
 * extremos marcados (a diferencia de `capasEventosLinea`) — el color sigue
 * codificando `estado` (`--amenaza-*`).
 */
function capasAmenazas(tokens: TokensMapa): AddLayerObject[] {
  const color = colorPorEstadoAmenaza(tokens);
  const anchoBanda = anchoBandaAmenaza();
  return [
    {
      // Borde MUY difuso de la propia banda (mismo color, no el halo blanco
      // que usan los eventos): un degradé suave hacia el mapa base, nunca un
      // contorno nítido que se confunda con un `eventos-linea-casing`.
      id: IDS_CAPAS.amenazasCasing,
      type: 'line',
      source: 'amenazas',
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': anchoBandaAmenaza(12), 'line-opacity': 0.12 },
    },
    {
      id: IDS_CAPAS.amenazasLinea,
      type: 'line',
      source: 'amenazas',
      filter: FILTRO_NO_FORZADA,
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': anchoBanda, 'line-opacity': 0.4 },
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
      paint: { 'line-color': color, 'line-width': anchoBanda, 'line-opacity': 0.4, 'line-dasharray': [3, 2] },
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
  const ancho = anchoPorSituacion();

  return [
    {
      // Casing más ancho y más claro que antes (+6, no +2): el color de
      // arriba tiene que "despegar" del mapa base para leerse como ruta
      // afectada y no como un hilo de color.
      id: IDS_CAPAS.eventosLineaCasing,
      type: 'line',
      source: 'eventos',
      filter: ES_LINEA,
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': tokens.halo, 'line-width': anchoPorSituacion(6), 'line-opacity': 0.95 },
    },
    {
      id: IDS_CAPAS.eventosLineaActivo,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('ACTIVO'),
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': ancho, 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaPronosticado,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('PRONOSTICADO'),
      paint: { 'line-color': color, 'line-width': ancho, 'line-dasharray': [2, 2], 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaSinConfirmar,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('SIN_CONFIRMAR'),
      paint: { 'line-color': color, 'line-width': ancho, 'line-dasharray': [1, 3], 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaEnConflicto,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('EN_CONFLICTO'),
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': color, 'line-width': ancho, 'line-opacity': opacidad },
    },
    {
      id: IDS_CAPAS.eventosLineaEnConflictoOverlay,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('EN_CONFLICTO'),
      paint: { 'line-color': tokens.conflicto, 'line-width': anchoPorSituacion(0, 0.5), 'line-dasharray': [1, 1] },
    },
    {
      id: IDS_CAPAS.eventosLineaVencido,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('VENCIDO'),
      paint: { 'line-color': tokens.vencido, 'line-width': ancho },
    },
    {
      id: IDS_CAPAS.eventosLineaRevocado,
      type: 'line',
      source: 'eventos',
      filter: filtroSituacionLinea('REVOCADO'),
      paint: { 'line-color': tokens.revocado, 'line-width': ancho, 'line-dasharray': [1, 2] },
    },
    {
      // "X" repetida a lo largo del tramo: la señal de que ahí no se puede
      // pasar, sin necesidad de abrir la leyenda (sólo cortes/fronteras
      // totales, y sólo mientras están activos o en disputa).
      id: IDS_CAPAS.eventosLineaBloqueoPatron,
      type: 'symbol',
      source: 'eventos',
      filter: FILTRO_TRANSITO_IMPOSIBLE,
      layout: {
        'symbol-placement': 'line',
        'symbol-spacing': ['interpolate', ['linear'], ['zoom'], 4, 26, 14, 64] as ExpressionSpecification,
        'icon-image': NOMBRE_PATRON_BLOQUEO_LINEA,
        'icon-size': ['interpolate', ['linear'], ['zoom'], 4, 0.32, 14, 0.62] as ExpressionSpecification,
        'icon-rotation-alignment': 'map',
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
    },
    {
      // Topes en las puntas del tramo (fuente propia: `eventos-extremos`,
      // ver `mapa-nucleo.tsx`): principio y fin quedan visibles incluso
      // cuando el tramo es corto o el zoom es bajo.
      id: IDS_CAPAS.eventosLineaExtremos,
      type: 'circle',
      source: 'eventos-extremos',
      filter: ES_PUNTO,
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, 3.2, 14, 6.5] as ExpressionSpecification,
        'circle-color': color,
        'circle-stroke-width': 1.6,
        'circle-stroke-color': tokens.halo,
      },
    },
  ];
}

function capasEventosPunto(): AddLayerObject[] {
  const clave = claveIconoEvento();
  const tamanoGlifo = iconSizeGlifoEvento();

  return [
    {
      id: IDS_CAPAS.eventosPunto,
      type: 'symbol',
      source: 'eventos',
      filter: ES_PUNTO,
      layout: {
        'icon-image': ['concat', 'sit-', ['get', 'situacion'], '-', ['get', 'severidad']] as ExpressionSpecification,
        // El tamaño del sprite YA varía por severidad (una imagen por
        // combinación); acá sólo se aplica el factor de zoom.
        'icon-size': factorZoomIcono(),
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
        'symbol-sort-key': ['-', 10, ['get', 'rango_severidad']] as ExpressionSpecification,
      },
    },
    {
      // "Calado" sobre el disco: mismo halo/blanco que el contorno del disco
      // (`colorGlifo` en `registrarSimbolos`), tamaño atado al del disco de
      // abajo para que crezcan juntos. Encima del símbolo de situación, sin
      // sort-key propio (siempre se dibuja después, ya queda arriba).
      id: IDS_CAPAS.eventosGlifo,
      type: 'symbol',
      source: 'eventos',
      filter: FILTRO_PUNTO_GLIFO,
      layout: {
        'icon-image': clave,
        'icon-size': tamanoGlifo,
        'icon-allow-overlap': true,
        'icon-ignore-placement': true,
      },
    },
    {
      // Ficha de fondo para el glifo del polígono: con el relleno ahora
      // mucho más transparente (tratamiento C, ver `tratamientos-superposicion.ts`)
      // un glifo blanco sin nada detrás se perdía contra el mapa base.
      // Mismo sprite de situación que el punto, en el centroide del polígono.
      id: IDS_CAPAS.eventosAreaGlifoFondo,
      type: 'symbol',
      source: 'eventos',
      filter: FILTRO_AREA_GLIFO,
      layout: {
        'symbol-placement': 'point',
        'icon-image': ['concat', 'sit-', ['get', 'situacion'], '-', ['get', 'severidad']] as ExpressionSpecification,
        'icon-size': escalaZoomIcono(0.85),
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
        'icon-image': clave,
        'icon-size': escalaZoomIcono(0.85 * 0.62),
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
    IDS_CAPAS.eventosAreaGlifoFondo,
    IDS_CAPAS.eventosAreaGlifo,
    IDS_CAPAS.eventosLineaCasing,
    IDS_CAPAS.eventosLineaActivo,
    IDS_CAPAS.eventosLineaPronosticado,
    IDS_CAPAS.eventosLineaSinConfirmar,
    IDS_CAPAS.eventosLineaEnConflicto,
    IDS_CAPAS.eventosLineaEnConflictoOverlay,
    IDS_CAPAS.eventosLineaVencido,
    IDS_CAPAS.eventosLineaRevocado,
    IDS_CAPAS.eventosLineaBloqueoPatron,
    IDS_CAPAS.eventosLineaExtremos,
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
