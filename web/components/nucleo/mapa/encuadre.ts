import type { Caja, GeometriaGeoJSON } from '@/data';

/** Recorre coordenadas anidadas de cualquier geometría y extiende la caja `[oeste, sur, este, norte]`. */
function extenderCaja(caja: [number, number, number, number], coordenadas: unknown): void {
  if (!Array.isArray(coordenadas)) return;
  if (typeof coordenadas[0] === 'number' && typeof coordenadas[1] === 'number') {
    const [lng, lat] = coordenadas as [number, number];
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    caja[0] = Math.min(caja[0], lng);
    caja[1] = Math.min(caja[1], lat);
    caja[2] = Math.max(caja[2], lng);
    caja[3] = Math.max(caja[3], lat);
    return;
  }
  for (const parte of coordenadas) extenderCaja(caja, parte);
}

export function cajaDeGeometrias(geometrias: readonly (GeometriaGeoJSON | null)[]): Caja | null {
  const caja: Caja = [Infinity, Infinity, -Infinity, -Infinity];
  for (const geom of geometrias) {
    if (geom) extenderCaja(caja, geom.coordinates);
  }
  return caja.every(Number.isFinite) ? caja : null;
}
