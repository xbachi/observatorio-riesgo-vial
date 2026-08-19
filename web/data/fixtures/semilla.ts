/**
 * Generador pseudoaleatorio determinista (mulberry32). Nada de `Math.random`
 * en el paquete `web/data`: toda variación controlada nace de una semilla numérica
 * para que el mismo escenario produzca siempre la misma salida (byte a byte).
 */

export interface Aleatorio {
  /** siguiente número en [0, 1) */
  siguiente(): number;
  /** entero uniforme en [min, max] (inclusive en ambos extremos) */
  entero(min: number, max: number): number;
  /** elige un elemento uniforme de un array no vacío */
  elegir<T>(arr: readonly T[]): T;
  /** true con probabilidad p (0..1) */
  probabilidad(p: number): boolean;
}

/** mulberry32: PRNG de 32 bits, rápido y suficientemente uniforme para fixtures. */
export function crearAleatorio(semilla: number): Aleatorio {
  let estado = semilla >>> 0;

  function siguiente(): number {
    estado = (estado + 0x6d2b79f5) >>> 0;
    let t = estado;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }

  function entero(min: number, max: number): number {
    return Math.floor(siguiente() * (max - min + 1)) + min;
  }

  function elegir<T>(arr: readonly T[]): T {
    if (arr.length === 0) throw new Error('elegir: array vacío');
    return arr[entero(0, arr.length - 1)] as T;
  }

  function probabilidad(p: number): boolean {
    return siguiente() < p;
  }

  return { siguiente, entero, elegir, probabilidad };
}
