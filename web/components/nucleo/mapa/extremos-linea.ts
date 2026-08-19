/**
 * Puntos derivados de las PUNTAS de cada tramo afectado (primer y último
 * vértice de la geometría de un evento en línea), para poder dibujar
 * "topes" que marquen principio y fin. Es geometría pura sobre datos que ya
 * vinieron resueltos en `colecciones.eventos`: no agrega ni infiere ningún
 * campo de negocio, sólo relee dos coordenadas que la geometría ya tenía.
 */
import type { Coleccion, GeometriaGeoJSON, Posicion, PropsRasgoEvento, Rasgo, Severidad, Situacion, Subcategoria } from '@/data';

export interface PropsRasgoExtremo {
  evento_id: number;
  extremo: 'inicio' | 'fin';
  situacion: Situacion;
  severidad: Severidad | 'desconocida';
  subcategoria: Subcategoria;
}

function puntas(coordenadas: Posicion[]): [Posicion, Posicion] | null {
  const primero = coordenadas[0];
  const ultimo = coordenadas[coordenadas.length - 1];
  if (!primero || !ultimo) return null;
  return [primero, ultimo];
}

function puntasDeLinea(geom: GeometriaGeoJSON): [Posicion, Posicion] | null {
  if (geom.type === 'LineString') return puntas(geom.coordinates);
  if (geom.type === 'MultiLineString') {
    const partes = geom.coordinates;
    const primeraParte = partes[0];
    const ultimaParte = partes[partes.length - 1];
    if (!primeraParte || !ultimaParte) return null;
    const inicio = primeraParte[0];
    const fin = ultimaParte[ultimaParte.length - 1];
    if (!inicio || !fin) return null;
    return [inicio, fin];
  }
  return null;
}

/** Un `FeatureCollection` de puntos (inicio/fin) por cada evento en línea de `coleccion`. */
export function extremosDeEventos(coleccion: Coleccion<PropsRasgoEvento>): Coleccion<PropsRasgoExtremo> {
  const features: Rasgo<PropsRasgoExtremo>[] = [];
  for (const rasgo of coleccion.features) {
    if (!rasgo.geometry) continue;
    const par = puntasDeLinea(rasgo.geometry);
    if (!par) continue;
    const [inicio, fin] = par;
    const base = {
      evento_id: rasgo.properties.id,
      situacion: rasgo.properties.situacion,
      severidad: rasgo.properties.severidad,
      subcategoria: rasgo.properties.subcategoria,
    };
    features.push({
      type: 'Feature',
      id: `${rasgo.properties.id}-inicio`,
      geometry: { type: 'Point', coordinates: inicio },
      properties: { ...base, extremo: 'inicio' },
    });
    features.push({
      type: 'Feature',
      id: `${rasgo.properties.id}-fin`,
      geometry: { type: 'Point', coordinates: fin },
      properties: { ...base, extremo: 'fin' },
    });
  }
  return { type: 'FeatureCollection', features };
}
