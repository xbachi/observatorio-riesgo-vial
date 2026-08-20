/**
 * Tokens de color del explorador 3D.
 *
 * Cesium no lee custom properties de CSS: cada símbolo se pinta con un
 * `Cesium.Color` construido en JS. Por eso los colores viven acá como hex
 * literales y no en `nucleo.css`, igual que `tokens-mapa.ts` mantiene su
 * respaldo hex para MapLibre.
 *
 * Los cortes de nivel y caudal son los del plan. Advertencia que conviene no
 * perder: **son umbrales de presentación, no umbrales calibrados**. Los cortes
 * hidrológicos reales de este proyecto están por estación en
 * `ingest/sources/pna/umbrales.py` (alerta/evacuación) y no coinciden con estos
 * cuatro escalones fijos, que sirven para leer un mapa de un vistazo y no para
 * decidir un despacho.
 */

export type NivelRio = 'normal' | 'atencion' | 'alerta' | 'evacuacion';
export type NivelCaudal = 'bajo' | 'normal' | 'alto' | 'critico';
export type CategoriaServicio = 'hospital' | 'bomberos' | 'comisaria';

export const COLOR_NIVEL_RIO: Record<NivelRio, string> = {
  normal: '#22C55E',
  atencion: '#EAB308',
  alerta: '#F97316',
  evacuacion: '#DC2626',
};

export const ETIQUETA_NIVEL_RIO: Record<NivelRio, string> = {
  normal: 'Normal (< 300 cm)',
  atencion: 'Atención (300–500 cm)',
  alerta: 'Alerta (500–700 cm)',
  evacuacion: 'Evacuación (> 700 cm)',
};

export const COLOR_CAUDAL: Record<NivelCaudal, string> = {
  bajo: '#3B82F6',
  normal: '#10B981',
  alto: '#F59E0B',
  critico: '#EF4444',
};

export const ETIQUETA_CAUDAL: Record<NivelCaudal, string> = {
  bajo: 'Bajo (< 500 m³/s)',
  normal: 'Normal (500–2.000 m³/s)',
  alto: 'Alto (2.000–5.000 m³/s)',
  critico: 'Crítico (> 5.000 m³/s)',
};

export const COLOR_SERVICIO: Record<CategoriaServicio, string> = {
  hospital: '#DC2626',
  bomberos: '#EA580C',
  comisaria: '#2563EB',
};

export const ETIQUETA_SERVICIO: Record<CategoriaServicio, string> = {
  hospital: 'Hospitales',
  bomberos: 'Bomberos',
  comisaria: 'Comisarías',
};

/** Un dato que la fuente no informa. No es 0 ni un valor bajo: es "no sabemos". */
export const COLOR_SIN_DATO = '#6B7280';

/** Archivos que sube el usuario: paleta rotativa, un color por archivo. */
export const COLORES_ARCHIVO: readonly string[] = [
  '#7C3AED',
  '#0891B2',
  '#DB2777',
  '#65A30D',
  '#C2410C',
  '#4F46E5',
];

/** Resaltado de la entidad bajo el cursor y de la seleccionada. */
export const COLOR_HOVER = '#FFFFFF';
export const COLOR_SELECCION = '#FACC15';

/** Tamaños en píxeles de los puntos, por capa. */
export const TAMANO_PUNTO = {
  rio: 14,
  caudal: 12,
  servicio: 7,
  archivo: 9,
} as const;
