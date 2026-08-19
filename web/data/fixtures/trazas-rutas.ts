/**
 * Polilíneas aproximadas de rutas nacionales usadas por los fixtures para ubicar
 * eventos/observaciones/amenazas por (ruta, km). Coordenadas reales aproximadas
 * (no oficiales, no aptas para navegación): alcanza para que el mapa se vea coherente.
 */
import type { Caja, GeometriaGeoJSON, Posicion } from '../tipos';

export interface Traza {
  ruta: string;
  vertices: Posicion[];
  /** km acumulado, mismo largo que `vertices`, estrictamente creciente */
  km: number[];
}

export const TRAZAS: Record<string, Traza> = {
  RN9: {
    ruta: 'RN9',
    vertices: [
      [-58.42, -34.61], // CABA
      [-58.56, -34.44], // San Fernando
      [-59.01, -34.16], // Campana
      [-59.03, -34.1], // Zárate
      [-60.0, -33.48], // Ramallo
      [-60.22, -33.33], // San Nicolás
      [-60.55, -32.95], // acceso Rosario norte
      [-60.65, -32.95], // Rosario
      [-61.4, -32.82], // Cañada de Gómez
      [-62.1, -32.7], // Marcos Juárez
      [-62.68, -32.63], // Bell Ville
      [-63.24, -32.41], // Villa María
      [-64.18, -31.42], // Córdoba
    ],
    km: [0, 20, 67, 80, 175, 207, 260, 300, 353, 420, 468, 522, 695],
  },
  RN33: {
    ruta: 'RN33',
    vertices: [
      [-60.65, -32.95], // Rosario
      [-61.16, -33.03], // Casilda
      [-61.5, -33.45], // Firmat
      [-61.97, -33.75], // Venado Tuerto
      [-62.7, -34.27], // Rufino
      [-64.37, -34.83], // Huinca Renancó
      [-62.42, -37.02], // Guaminí
      [-61.93, -37.47], // Coronel Suárez
      [-62.28, -38.72], // Bahía Blanca
    ],
    km: [0, 45, 100, 150, 230, 330, 430, 480, 560],
  },
  RN35: {
    ruta: 'RN35',
    vertices: [
      [-64.29, -36.62], // Santa Rosa
      [-63.83, -37.06], // Doblas
      [-63.53, -37.68], // Guatraché
      [-63.03, -37.85], // Bordenave
      [-62.38, -37.6], // Pigüé
      [-61.93, -37.47], // Coronel Suárez
      [-62.28, -38.72], // Bahía Blanca
    ],
    km: [0, 70, 140, 205, 260, 330, 430],
  },
  RN7: {
    ruta: 'RN7',
    vertices: [
      [-58.42, -34.61], // CABA
      [-59.11, -34.57], // Luján
      [-60.02, -34.9], // Chivilcoy
      [-60.93, -34.58], // Junín
      [-65.45, -33.68], // Villa Mercedes
      [-66.34, -33.3], // San Luis
      [-67.1, -33.45], // Desaguadero
      [-68.83, -32.89], // Mendoza
    ],
    km: [0, 65, 160, 260, 700, 780, 850, 1040],
  },
  RN3: {
    ruta: 'RN3',
    vertices: [
      [-58.42, -34.61], // CABA
      [-58.76, -35.05], // Cañuelas
      [-59.1, -36.02], // Las Flores
      [-59.86, -36.78], // Azul
      [-60.28, -38.38], // Tres Arroyos
      [-62.28, -38.72], // Bahía Blanca
      [-62.98, -40.8], // Carmen de Patagones
      [-64.95, -40.73], // San Antonio Oeste
      [-65.03, -42.77], // Puerto Madryn
      [-65.31, -43.25], // Trelew
      [-67.48, -45.86], // Comodoro Rivadavia
    ],
    km: [0, 65, 175, 290, 490, 700, 900, 1050, 1350, 1400, 1780],
  },
  RN40: {
    ruta: 'RN40',
    vertices: [
      [-68.83, -32.89], // Mendoza
      [-69.02, -33.58], // Tunuyán
      [-68.33, -34.62], // San Rafael
      [-69.58, -35.48], // Malargüe
      [-70.27, -37.38], // Chos Malal
      [-70.06, -38.9], // Zapala
      [-71.31, -41.13], // San Carlos de Bariloche
    ],
    km: [0, 90, 240, 400, 650, 850, 1180],
  },
  RN11: {
    ruta: 'RN11',
    vertices: [
      [-60.65, -32.95], // Rosario
      [-60.74, -32.75], // San Lorenzo
      [-60.7, -31.63], // Santa Fe
      [-59.65, -29.15], // Reconquista
      [-59.05, -27.45], // Resistencia
    ],
    km: [0, 20, 170, 440, 700],
  },
  RN14: {
    ruta: 'RN14',
    vertices: [
      [-58.8, -33.48], // Ceibas
      [-58.51, -33.01], // Gualeguaychú
      [-58.23, -32.48], // Concepción del Uruguay
      [-58.14, -32.22], // Colón
      [-58.02, -31.39], // Concordia
      [-57.09, -29.7], // Paso de los Libres
    ],
    km: [0, 70, 140, 170, 270, 500],
  },
};

/** Claves de `TRAZAS`: rutas que el mock puede geolocalizar por (ruta, km). Usada por la carga
 * manual (pantalla D) para el `<datalist>` de rutas conocidas — texto libre sigue permitido. */
export const RUTAS_CONOCIDAS: readonly string[] = Object.keys(TRAZAS);

/** Interpola linealmente entre los dos vértices que rodean `km`. `null` si la ruta no existe o el km está fuera de traza. */
export function puntoEnKm(ruta: string, km: number): Posicion | null {
  const traza = TRAZAS[ruta];
  if (!traza) return null;
  const { vertices, km: kms } = traza;
  if (km < kms[0]! || km > kms[kms.length - 1]!) return null;

  for (let i = 0; i < kms.length - 1; i++) {
    const kmA = kms[i]!;
    const kmB = kms[i + 1]!;
    if (km >= kmA && km <= kmB) {
      const t = kmB === kmA ? 0 : (km - kmA) / (kmB - kmA);
      const [lngA, latA] = vertices[i]!;
      const [lngB, latB] = vertices[i + 1]!;
      return [lngA + (lngB - lngA) * t, latA + (latB - latA) * t];
    }
  }
  return null;
}

/** Vértices interpolados entre kmDesde y kmHasta (incluye los vértices intermedios de la traza original). `null` si la ruta no existe o el rango es inválido. */
export function segmentoEntreKm(ruta: string, kmDesde: number, kmHasta: number): Posicion[] | null {
  const traza = TRAZAS[ruta];
  if (!traza) return null;
  if (kmHasta < kmDesde) return null;

  const inicio = puntoEnKm(ruta, kmDesde);
  const fin = puntoEnKm(ruta, kmHasta);
  if (!inicio || !fin) return null;

  const { vertices, km: kms } = traza;
  const puntos: Posicion[] = [inicio];
  for (let i = 0; i < kms.length; i++) {
    const kmV = kms[i]!;
    if (kmV > kmDesde && kmV < kmHasta) {
      puntos.push(vertices[i]!);
    }
  }
  puntos.push(fin);
  return puntos;
}

/**
 * Aproximación gruesa (no oficial, sólo para que el fixture tenga una provincia plausible
 * por punto de ruta) usada por `amenazas-base.ts` y `generador-masivo.ts`.
 */
export function provinciaAproximada(ruta: string, km: number): string {
  switch (ruta) {
    case 'RN9':
      if (km < 207) return 'Buenos Aires';
      if (km < 522) return 'Santa Fe';
      return 'Córdoba';
    case 'RN33':
      if (km < 330) return 'Santa Fe';
      return 'Buenos Aires';
    case 'RN35':
      if (km < 205) return 'La Pampa';
      return 'Buenos Aires';
    case 'RN7':
      if (km < 260) return 'Buenos Aires';
      if (km < 700) return 'Córdoba';
      if (km < 850) return 'San Luis';
      return 'Mendoza';
    case 'RN3':
      if (km < 900) return 'Buenos Aires';
      if (km < 1350) return 'Río Negro';
      return 'Chubut';
    case 'RN40':
      if (km < 500) return 'Mendoza';
      if (km < 1050) return 'Neuquén';
      return 'Río Negro';
    case 'RN11':
      if (km < 600) return 'Santa Fe';
      return 'Chaco';
    case 'RN14':
      if (km < 350) return 'Entre Ríos';
      return 'Corrientes';
    default:
      return 'Argentina';
  }
}

/** Bounding box [oeste, sur, este, norte] de cualquier geometría; `null` si `geom` es `null`. */
export function cajaDe(geom: GeometriaGeoJSON | null): Caja | null {
  if (!geom) return null;

  const posiciones: Posicion[] = [];
  function recolectar(coords: unknown): void {
    if (Array.isArray(coords) && typeof coords[0] === 'number') {
      posiciones.push(coords as Posicion);
      return;
    }
    if (Array.isArray(coords)) {
      for (const c of coords) recolectar(c);
    }
  }
  recolectar(geom.coordinates);
  if (posiciones.length === 0) return null;

  let oeste = posiciones[0]![0];
  let este = posiciones[0]![0];
  let sur = posiciones[0]![1];
  let norte = posiciones[0]![1];
  for (const [lng, lat] of posiciones) {
    if (lng < oeste) oeste = lng;
    if (lng > este) este = lng;
    if (lat < sur) sur = lat;
    if (lat > norte) norte = lat;
  }
  return [oeste, sur, este, norte];
}
