/**
 * Helpers internos de fechas relativas a `ahora`, usados sólo por los fixtures
 * (nunca por código consumido por componentes). Nada de `Date.now()` acá:
 * siempre se parte del `ahora` recibido por parámetro.
 */

export function haceMs(ahora: Date, ms: number): string {
  return new Date(ahora.getTime() - ms).toISOString();
}

export function haceMin(ahora: Date, min: number): string {
  return haceMs(ahora, min * 60_000);
}

export function haceHoras(ahora: Date, horas: number): string {
  return haceMs(ahora, horas * 3_600_000);
}

export function haceDias(ahora: Date, dias: number): string {
  return haceMs(ahora, dias * 86_400_000);
}

export function dentroDeHoras(ahora: Date, horas: number): string {
  return new Date(ahora.getTime() + horas * 3_600_000).toISOString();
}

export function dentroDeMin(ahora: Date, min: number): string {
  return new Date(ahora.getTime() + min * 60_000).toISOString();
}

export function dentroDeDias(ahora: Date, dias: number): string {
  return new Date(ahora.getTime() + dias * 86_400_000).toISOString();
}
