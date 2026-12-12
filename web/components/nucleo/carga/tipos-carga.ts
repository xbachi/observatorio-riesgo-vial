import { rutaCanonica } from '@/lib/nucleo/normalizar';
/**
 * Tipos locales de la pantalla de carga manual (pantalla D). `BorradorCarga` es
 * `CargaManual` con los campos que todavía pueden estar vacíos mientras se
 * completa el formulario; recién al enviar se arma el `CargaManual` real.
 */
import type { ClaseCarga, EvidenciaAdjunta, Posicion, Sentido, Severidad, TipoEvento, TipoOrigenCarga, UbicacionCarga } from '@/data';

/** Pestaña activa del selector de ubicación. No es 1:1 con `UbicacionCarga['modo']`:
 * 'coordenadas' produce `{modo:'punto', ...}` y 'pin' produce `{modo:'pin', ...}` —
 * misma forma, distinto origen (clic en el mapa vs. tipeo). */
export type ModoUbicacion = 'pin' | 'coordenadas' | 'linea' | 'poligono' | 'ruta_km' | 'localidad';

export interface BorradorCarga {
  clase: ClaseCarga | null;
  tipo: TipoEvento | null;
  ubicacion: UbicacionCarga | null;
  /** Fecha y hora de Argentina del control datetime-local, todavía sin zona. */
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  severidad: Severidad | null;
  descripcion: string;
  causa: string | null;
  evidencia: EvidenciaAdjunta[];
  origen: { tipo: TipoOrigenCarga | null; nombre: string; url: string | null };
  cargado_por: string;
}

export function borradorVacio(cargadoPor: string): BorradorCarga {
  return {
    clase: null,
    tipo: null,
    ubicacion: null,
    ocurrido_desde: null,
    ocurrido_hasta: null,
    severidad: null,
    descripcion: '',
    causa: null,
    evidencia: [],
    origen: { tipo: null, nombre: '', url: null },
    cargado_por: cargadoPor,
  };
}

/** Vértices/puntos dibujados en el mapa para los 3 modos que se resuelven por clic (no por texto). */
export interface VerticesDibujo {
  pin: Posicion[];
  linea: Posicion[];
  poligono: Posicion[];
}

export const VERTICES_DIBUJO_VACIO: VerticesDibujo = { pin: [], linea: [], poligono: [] };

/** `UbicacionCarga` (o `null` si todavía no alcanza el mínimo) a partir de los vértices dibujados. */
export function ubicacionDesdeVertices(modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]): UbicacionCarga | null {
  if (modo === 'pin') {
    const punto = coordenadas[0];
    return punto ? { modo: 'pin', coordenadas: punto } : null;
  }
  if (modo === 'linea') {
    return coordenadas.length >= 2 ? { modo: 'linea', coordenadas } : null;
  }
  return coordenadas.length >= 3 ? { modo: 'poligono', anillo: coordenadas } : null;
}

/** Campos de texto de las 3 pestañas que no dibujan sobre el mapa. Viven en `SelectorUbicacion`
 * para que cambiar de pestaña no borre lo tipeado en las otras. */
export interface CamposUbicacionTexto {
  lat: string;
  lng: string;
  puntoConfirmado: Posicion | null;
  ruta: string;
  kmDesde: string;
  kmHasta: string;
  sentido: Sentido;
  localidad: string;
  provincia: string;
}

export const CAMPOS_UBICACION_TEXTO_VACIO: CamposUbicacionTexto = {
  lat: '',
  lng: '',
  puntoConfirmado: null,
  ruta: '',
  kmDesde: '',
  kmHasta: '',
  sentido: 'desconocido',
  localidad: '',
  provincia: '',
};

export function ubicacionDesdeTexto(modo: ModoUbicacion, campos: CamposUbicacionTexto): UbicacionCarga | null {
  if (modo === 'coordenadas') {
    return campos.puntoConfirmado ? { modo: 'punto', coordenadas: campos.puntoConfirmado } : null;
  }
  if (modo === 'ruta_km') {
    const ruta = rutaCanonica(campos.ruta);
    if (!ruta) return null;
    const desde = campos.kmDesde === '' ? NaN : Number(campos.kmDesde);
    if (!Number.isFinite(desde) || desde < 0) return null;
    const hastaTexto = campos.kmHasta.trim();
    const hasta = hastaTexto === '' ? null : Number(hastaTexto);
    if (hasta !== null && (!Number.isFinite(hasta) || hasta < desde)) return null;
    return { modo: 'ruta_km', ruta, km_desde: desde, km_hasta: hasta, sentido: campos.sentido };
  }
  if (modo === 'localidad') {
    const localidad = campos.localidad.trim();
    const provincia = campos.provincia.trim();
    return localidad && provincia ? { modo: 'localidad', localidad, provincia } : null;
  }
  return null; // 'pin' | 'linea' | 'poligono': se resuelven por `ubicacionDesdeVertices`
}
