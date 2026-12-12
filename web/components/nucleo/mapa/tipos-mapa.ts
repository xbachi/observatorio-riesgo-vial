/**
 * Contrato público del núcleo de mapa. Lo escribe ESTE agente primero y tal
 * cual: el agente que construye `components/nucleo/eventos/**` importa este
 * módulo para tipar la lista/filtros en paralelo, antes de que exista
 * `mapa-nucleo.tsx`. No cambiar esta API sin avisar.
 */
import type { Map as MapaLibre } from 'maplibre-gl';

import type { Caja, Coleccion, Posicion } from '@/data';
import type { CapasVisibles, PropsRasgoAmenaza, PropsRasgoCrudo, PropsRasgoEvento, PropsRasgoObservacion } from '@/data';
import type { MedicionRendimiento } from '@/components/nucleo/cascara/panel-rendimiento';
import type { Tema } from '@/lib/nucleo/tema';

export type CapaSeleccion = 'evento' | 'observacion' | 'amenaza' | 'crudo';

export interface IdSeleccion {
  capa: CapaSeleccion;
  id: number;
}

/** Los tres tratamientos de superposición para polígonos de eventos (ver `tratamientos-superposicion.ts`). */
export type Tratamiento = 'a' | 'b' | 'c';

/** Lo que quedó en pantalla tras un `moveend`: para filtrar la lista de eventos por lo visible en el mapa. */
export interface VistaMapa {
  caja: Caja;
  zoom: number;
  /** ids de EVENTOS renderizados en pantalla */
  idsVisibles: ReadonlySet<number>;
}

export interface ModoDibujo {
  tipo: 'punto' | 'linea' | 'poligono';
  coordenadas: Posicion[];
  /** Coordenadas escritas. Se marca el punto sin aceptar clics como entrada. */
  soloLectura?: boolean;
  onCambio(coordenadas: Posicion[]): void;
}

export interface ColeccionesMapa {
  eventos: Coleccion<PropsRasgoEvento>;
  observaciones: Coleccion<PropsRasgoObservacion>;
  amenazas: Coleccion<PropsRasgoAmenaza>;
  crudos: Coleccion<PropsRasgoCrudo>;
}

export interface PropsMapaNucleo {
  colecciones: ColeccionesMapa;
  visibles: CapasVisibles;
  seleccionado: IdSeleccion | null;
  onSeleccionar(seleccion: IdSeleccion | null): void;
  /** throttled a 1 por frame */
  onHover?(seleccion: IdSeleccion | null): void;
  /** en moveend (debounce 120 ms), NUNCA en move */
  onMoverVista?(vista: VistaMapa): void;
  /** desde montaje hasta el primer idle con datos */
  onPrimerRender?(ms: number): void;
  onListo?(): void;
  tema: Tema;
  /** default 'c' */
  tratamiento?: Tratamiento;
  modoDibujo?: ModoDibujo | null;
  /** default Argentina continental */
  encuadreInicial?: Caja | null;
  /** default true; false = sin drag/zoom (ficha chica) */
  interactivo?: boolean;
  className?: string;
  ariaLabel: string;
  alternativa?: string;
}

export interface RefMapaNucleo {
  encuadrar(caja: Caja, opciones?: { maxZoom?: number; animar?: boolean }): void;
  /** encuadra el rasgo por id (usa la colección) */
  volarA(seleccion: IdSeleccion): void;
  /** hover imperativo desde la lista (setFeatureState) */
  resaltar(seleccion: IdSeleccion | null): void;
  medirPan(): Promise<MedicionRendimiento>;
  obtenerMapa(): MapaLibre | null;
}

export const CAJA_ARGENTINA: Caja = [-73.6, -55.1, -53.6, -21.8];

/**
 * Tope de navegación: Argentina y sus limítrofes (Chile, Bolivia, Paraguay,
 * Brasil, Uruguay). El mapa no es un globo: fuera de esta caja no hay red vial
 * cargada ni fuentes que la miren, así que alejarse hasta ver el mundo entero
 * sólo servía para perder el encuadre. Con `maxBounds`, MapLibre además ata el
 * zoom de salida al tamaño de esta caja.
 */
export const CAJA_LIMITE_REGION: Caja = [-82, -57.5, -32, -8];
