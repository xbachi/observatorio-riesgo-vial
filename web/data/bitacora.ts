/**
 * Mutaciones del usuario persistidas en `sessionStorage` para sobrevivir a F5. Cada entrada
 * lleva su propio `en` (string ISO), calculado por el caller a partir de `instantanea().ahora`
 * — este módulo NUNCA lee el reloj.
 */
import type { CambiosEdicion, CargaManual, NombreEscenario } from './tipos-front';

export interface MutacionConfirmar {
  tipo: 'confirmar';
  eventoId: number;
  nota: string | null;
  en: string;
}
export interface MutacionEditar {
  tipo: 'editar';
  eventoId: number;
  cambios: CambiosEdicion;
  en: string;
}
export interface MutacionDescartar {
  tipo: 'descartar';
  eventoId: number;
  veredicto: 'incorrecto' | 'no_es_vial';
  nota: string | null;
  en: string;
}
export interface MutacionCombinar {
  tipo: 'combinar';
  idOrigen: number;
  idDestino: number;
  en: string;
}
export interface MutacionCarga {
  tipo: 'carga';
  carga: CargaManual;
  en: string;
}

export type Mutacion = MutacionConfirmar | MutacionEditar | MutacionDescartar | MutacionCombinar | MutacionCarga;

function clave(escenario: NombreEscenario): string {
  return `nucleo:mutaciones:${escenario}`;
}

export function registrar(escenario: NombreEscenario, mutacion: Mutacion): void {
  if (typeof window === 'undefined') return;
  const actuales = leer(escenario);
  actuales.push(mutacion);
  try {
    window.sessionStorage.setItem(clave(escenario), JSON.stringify(actuales));
  } catch {
    // El escenario de demostración se mantiene en memoria.
  }
}

export function leer(escenario: NombreEscenario): Mutacion[] {
  if (typeof window === 'undefined') return [];
  try {
    const crudo = window.sessionStorage.getItem(clave(escenario));
    if (!crudo) return [];
    const parseado = JSON.parse(crudo) as unknown;
    return Array.isArray(parseado) ? (parseado as Mutacion[]) : [];
  } catch {
    return [];
  }
}

export function limpiar(escenario: NombreEscenario): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem(clave(escenario));
  } catch {
    // Puede estar deshabilitado el almacenamiento de esta pestaña.
  }
}
