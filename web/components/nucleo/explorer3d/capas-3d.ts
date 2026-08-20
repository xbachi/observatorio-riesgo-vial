/**
 * Catálogo de capas del explorador 3D.
 *
 * Cada capa declara de dónde saca los datos, cómo se pinta y en qué grupo del
 * panel aparece. El componente del mapa no sabe nada de ríos ni de hospitales:
 * recorre este catálogo.
 *
 * Las capas de archivo importado NO están acá — se crean en runtime cuando el
 * usuario sube un KML, y viven en el estado del contexto.
 */
import { Color, type Entity } from 'cesium';

import { colorPorCaudal, colorPorNivel, colorPorServicio, propiedad } from './conversor-geojson-3d';
import {
  COLOR_CAUDAL,
  COLOR_NIVEL_RIO,
  COLOR_SERVICIO,
  ETIQUETA_CAUDAL,
  ETIQUETA_NIVEL_RIO,
  ETIQUETA_SERVICIO,
  TAMANO_PUNTO,
} from './tokens-3d';

export type GrupoCapa = 'hidrologia' | 'servicios';

export type EntradaLeyenda = { color: string; etiqueta: string };

export type CapaEsquema = {
  id: string;
  nombre: string;
  descripcion: string;
  endpoint: string;
  grupo: GrupoCapa;
  /** Si arranca prendida. */
  visiblePorDefecto: boolean;
  tamano: number;
  colorDeEntidad: (entidad: Entity) => Color;
  leyenda: EntradaLeyenda[];
  /** Qué mostrar en el popup al hacer click, en orden. */
  camposPopup: { clave: string; etiqueta: string; unidad?: string }[];
};

function leyendaDe(
  colores: Record<string, string>,
  etiquetas: Record<string, string>,
): EntradaLeyenda[] {
  return Object.keys(colores).map((clave) => ({
    color: colores[clave],
    etiqueta: etiquetas[clave],
  }));
}

export const CAPAS_3D: Record<string, CapaEsquema> = {
  niveles_rio: {
    id: 'niveles_rio',
    nombre: 'Ríos — niveles actuales',
    descripcion:
      'Última medición de cada estación hidrométrica. Telemetría de la ANA (Brasil): es medición aguas arriba, con tiempo de propagación hasta la cuenca argentina.',
    endpoint: '/api/nucleo/explorer3d/niveles-rio',
    grupo: 'hidrologia',
    visiblePorDefecto: true,
    tamano: TAMANO_PUNTO.rio,
    colorDeEntidad: (entidad) => colorPorNivel(propiedad(entidad, 'nivel_cm') as number | null),
    leyenda: leyendaDe(COLOR_NIVEL_RIO, ETIQUETA_NIVEL_RIO),
    camposPopup: [
      { clave: 'rio', etiqueta: 'Río' },
      { clave: 'nivel_cm', etiqueta: 'Nivel', unidad: 'cm' },
      { clave: 'caudal_m3s', etiqueta: 'Caudal', unidad: 'm³/s' },
      { clave: 'lluvia_mm', etiqueta: 'Lluvia', unidad: 'mm' },
      { clave: 'medido_en', etiqueta: 'Medido' },
      { clave: 'pais', etiqueta: 'País' },
    ],
  },

  pronostico_caudal: {
    id: 'pronostico_caudal',
    nombre: 'Ríos — pronóstico de caudal (15 d)',
    descripcion:
      'GloFAS vía Open-Meteo, última emisión por punto. Se excluyen siempre las filas marcadas como sospechosas. El color es el horizonte más cercano; la serie completa está en el detalle.',
    endpoint: '/api/nucleo/explorer3d/pronostico-caudal',
    grupo: 'hidrologia',
    visiblePorDefecto: true,
    tamano: TAMANO_PUNTO.caudal,
    colorDeEntidad: (entidad) => colorPorCaudal(propiedad(entidad, 'caudal_m3s') as number | null),
    leyenda: leyendaDe(COLOR_CAUDAL, ETIQUETA_CAUDAL),
    camposPopup: [
      { clave: 'rio', etiqueta: 'Río' },
      { clave: 'caudal_m3s', etiqueta: 'Caudal previsto', unidad: 'm³/s' },
      { clave: 'fecha', etiqueta: 'Para el' },
      { clave: 'emitido_en', etiqueta: 'Emitido' },
      { clave: 'dias', etiqueta: 'Días de pronóstico' },
    ],
  },

  servicios_emergencia: {
    id: 'servicios_emergencia',
    nombre: 'Servicios de emergencia',
    descripcion:
      'Hospitales, bomberos y comisarías del lote más reciente de CIPET, leídos de los KMZ. Es contexto operativo: qué hay cerca si un tramo se corta. No entra al motor de probabilidad. El dato es de 2021-2023 y la provincia es la declarada en el archivo.',
    endpoint: '/api/nucleo/explorer3d/servicios-emergencia',
    grupo: 'servicios',
    visiblePorDefecto: false,
    tamano: TAMANO_PUNTO.servicio,
    colorDeEntidad: (entidad) => colorPorServicio(propiedad(entidad, 'categoria') as string | null),
    leyenda: leyendaDe(COLOR_SERVICIO, ETIQUETA_SERVICIO),
    camposPopup: [
      { clave: 'categoria', etiqueta: 'Tipo' },
      { clave: 'provincia_declarada', etiqueta: 'Provincia' },
      { clave: 'localidad', etiqueta: 'Localidad' },
      { clave: 'partido', etiqueta: 'Partido' },
      { clave: 'calle', etiqueta: 'Calle' },
      { clave: 'telefono', etiqueta: 'Teléfono' },
      { clave: 'camas', etiqueta: 'Camas' },
    ],
  },
};

export const ORDEN_CAPAS: readonly string[] = [
  'niveles_rio',
  'pronostico_caudal',
  'servicios_emergencia',
];

export const NOMBRE_GRUPO: Record<GrupoCapa | 'archivos', string> = {
  hidrologia: 'Hidrología',
  servicios: 'Servicios',
  archivos: 'Archivos cargados',
};

/**
 * Los servicios arrancan apagados a propósito: son 4.893 puntos y prenderlos de
 * entrada tapa las 16 estaciones hidrológicas, que es lo que esta pantalla
 * mira primero.
 */
export function capasIniciales(): Record<string, boolean> {
  const estado: Record<string, boolean> = {};
  for (const id of ORDEN_CAPAS) estado[id] = CAPAS_3D[id].visiblePorDefecto;
  return estado;
}
