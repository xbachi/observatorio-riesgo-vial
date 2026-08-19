/**
 * Conversión de las entidades del núcleo a GeoJSON con `properties` planas, listas para
 * fuentes de MapLibre (sin cargar el objeto completo dentro de cada `Feature`).
 */
import type { AmenazaNucleo, CategoriaAmenaza, EventoNucleo, Fenomeno, ObservacionNucleo, Situacion, Subcategoria } from './tipos-front';
import type { Coleccion, DocumentoCrudo, EstadoAmenaza, GeometriaGeoJSON, Posicion, Rasgo, Severidad, TipoEvento } from './tipos';
import { RANGO_SEVERIDAD } from './orden';

export interface PropsRasgoEvento {
  id: number;
  situacion: Situacion;
  severidad: Severidad | 'desconocida';
  categoria: CategoriaAmenaza;
  subcategoria: Subcategoria;
  fenomeno: Fenomeno | null;
  tipo: TipoEvento;
  ruta: string | null;
  pendiente_validacion: boolean;
  cantidad_fuentes: number;
  contradicho: boolean;
  rango_severidad: number;
}

export interface PropsRasgoObservacion {
  id: number;
  event_id: number | null;
  tipo: TipoEvento;
  categoria: CategoriaAmenaza;
  subcategoria: Subcategoria;
  severidad: Severidad | 'desconocida';
  fuente_clave: string;
  ruta: string | null;
}

export interface PropsRasgoAmenaza {
  id: number;
  estado: EstadoAmenaza;
  probabilidad: number;
  forzada_por_cierre: boolean;
  ventana_horas: number;
  fenomeno: Fenomeno | null;
  categoria: CategoriaAmenaza;
  ruta: string | null;
  rango_estado: number;
}

export interface PropsRasgoCrudo {
  id: number;
  source_id: number;
  capturado_en: string;
}

const RANGO_ESTADO_AMENAZA: Record<EstadoAmenaza, number> = { CRITICAL: 4, WARNING: 3, WATCH: 2, INFO: 1 };

export function aColeccionEventos(eventos: readonly EventoNucleo[]): Coleccion<PropsRasgoEvento> {
  const features: Rasgo<PropsRasgoEvento>[] = eventos
    .filter((e) => e.geom !== null)
    .map((e) => ({
      type: 'Feature',
      id: e.id,
      geometry: e.geom,
      properties: {
        id: e.id,
        situacion: e.situacion,
        severidad: e.severidad ?? 'desconocida',
        categoria: e.categoria,
        subcategoria: e.subcategoria,
        fenomeno: e.fenomeno,
        tipo: e.tipo,
        ruta: e.ruta,
        pendiente_validacion: e.pendiente_validacion,
        cantidad_fuentes: e.cantidad_fuentes,
        contradicho: e.contradicciones.length > 0,
        rango_severidad: RANGO_SEVERIDAD[e.severidad ?? 'null'],
      },
    }));
  return { type: 'FeatureCollection', features };
}

export function aColeccionObservaciones(observaciones: readonly ObservacionNucleo[]): Coleccion<PropsRasgoObservacion> {
  const features: Rasgo<PropsRasgoObservacion>[] = observaciones
    .filter((o) => o.geom !== null)
    .map((o) => ({
      type: 'Feature',
      id: o.id,
      geometry: o.geom,
      properties: {
        id: o.id,
        event_id: o.event_id,
        tipo: o.tipo,
        categoria: o.categoria,
        subcategoria: o.subcategoria,
        severidad: o.severidad ?? 'desconocida',
        fuente_clave: o.fuente_clave,
        ruta: o.ruta,
      },
    }));
  return { type: 'FeatureCollection', features };
}

export function aColeccionAmenazas(amenazas: readonly AmenazaNucleo[]): Coleccion<PropsRasgoAmenaza> {
  const features: Rasgo<PropsRasgoAmenaza>[] = amenazas
    .filter((a) => a.geom !== null)
    .map((a) => ({
      type: 'Feature',
      id: a.id,
      geometry: a.geom,
      properties: {
        id: a.id,
        estado: a.estado,
        probabilidad: a.probabilidad,
        forzada_por_cierre: a.forzada_por_cierre,
        ventana_horas: a.ventana_horas,
        fenomeno: a.fenomeno,
        categoria: a.categoria,
        ruta: a.ruta,
        rango_estado: RANGO_ESTADO_AMENAZA[a.estado],
      },
    }));
  return { type: 'FeatureCollection', features };
}

/** un punto por documento, ubicado en el centroide de la geometría de (alguna de) sus observaciones */
export function aColeccionCrudos(documentos: readonly DocumentoCrudo[], observaciones: readonly ObservacionNucleo[]): Coleccion<PropsRasgoCrudo> {
  const geomPorDocumento = new Map<number, GeometriaGeoJSON>();
  for (const o of observaciones) {
    if (o.raw_document_id !== null && o.geom !== null && !geomPorDocumento.has(o.raw_document_id)) {
      geomPorDocumento.set(o.raw_document_id, o.geom);
    }
  }

  const features: Rasgo<PropsRasgoCrudo>[] = [];
  for (const d of documentos) {
    const geom = geomPorDocumento.get(d.id);
    if (!geom) continue;
    const centro = centroide(geom);
    if (!centro) continue;
    features.push({
      type: 'Feature',
      id: d.id,
      geometry: { type: 'Point', coordinates: centro },
      properties: { id: d.id, source_id: d.source_id, capturado_en: d.capturado_en },
    });
  }
  return { type: 'FeatureCollection', features };
}

/** `Point` → sí mismo; `LineString`/`MultiLineString` → primer vértice; `Polygon`/`MultiPolygon` → promedio del anillo exterior. */
export function centroide(geom: GeometriaGeoJSON | null): Posicion | null {
  if (!geom) return null;
  switch (geom.type) {
    case 'Point':
      return geom.coordinates;
    case 'LineString':
      return geom.coordinates[0] ?? null;
    case 'MultiLineString':
      return geom.coordinates[0]?.[0] ?? null;
    case 'Polygon':
      return promedio(geom.coordinates[0] ?? []);
    case 'MultiPolygon':
      return promedio(geom.coordinates[0]?.[0] ?? []);
  }
}

function promedio(puntos: readonly Posicion[]): Posicion | null {
  if (puntos.length === 0) return null;
  let sumaLng = 0;
  let sumaLat = 0;
  for (const [lng, lat] of puntos) {
    sumaLng += lng;
    sumaLat += lat;
  }
  return [sumaLng / puntos.length, sumaLat / puntos.length];
}
