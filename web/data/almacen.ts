/**
 * Store inmutable en memoria para `useSyncExternalStore`. `INSTANTANEA_VACIA` es SIEMPRE
 * la misma referencia (necesario para `getServerSnapshot`, que no puede devolver un objeto
 * nuevo en cada llamada sin romper la invariante de React).
 */
import type { Instantanea } from './tipos-front';

const INSTANTANEA_VACIA: Instantanea = {
  escenario: 'base',
  cargando: true,
  version: 0,
  ahora: '1970-01-01T00:00:00.000Z',
  eventos: [],
  observaciones: [],
  documentos: [],
  revisiones: [],
  amenazas: [],
  fuentes: [],
  corridas: [],
  salud: {
    calculado_en: '1970-01-01T00:00:00.000Z',
    eventos_activos: 0,
    fuentes_online: 0,
    fuentes_con_error: 0,
    fuentes_total: 0,
    observaciones_24h: 0,
    pendientes_revision: 0,
    fuentes_con_problema: [],
  },
};

let estado: Instantanea = INSTANTANEA_VACIA;
const escuchas = new Set<() => void>();

/** snapshot actual (misma referencia si nadie mutó desde la última lectura) */
export function leer(): Instantanea {
  return estado;
}

/** aplica `fn` sobre el estado actual, incrementa `version` y notifica a los suscriptores */
export function mutar(fn: (anterior: Instantanea) => Instantanea): void {
  const anterior = estado;
  const siguiente = fn(anterior);
  estado = { ...siguiente, version: anterior.version + 1 };
  for (const escuchar of escuchas) escuchar();
}

export function suscribir(cb: () => void): () => void {
  escuchas.add(cb);
  return () => escuchas.delete(cb);
}

/** para `useSyncExternalStore(..., leerServidor)`: SIEMPRE la misma referencia */
export function leerServidor(): Instantanea {
  return INSTANTANEA_VACIA;
}
