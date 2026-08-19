/**
 * Orden de presentación acordado con UX; NO es un score de impacto ni una regla de negocio.
 * La API real debe devolver la lista ya ordenada server-side con este mismo criterio.
 */
import type { Certeza, EventoNucleo, Urgencia } from './tipos-front';
import type { Severidad } from './tipos';

export const RANGO_SEVERIDAD: Record<Severidad | 'null', number> = {
  critica: 4,
  alta: 3,
  media: 2,
  baja: 1,
  null: 0,
};

export const RANGO_URGENCIA: Record<Urgencia, number> = {
  inmediata: 4,
  esperada: 3,
  futura: 2,
  desconocida: 1,
  pasada: 0,
};

export const RANGO_CERTEZA: Record<Certeza, number> = {
  observada: 4,
  probable: 3,
  posible: 2,
  desconocida: 1,
  improbable: 0,
};

function rangoSeveridad(s: Severidad | null): number {
  return RANGO_SEVERIDAD[s ?? 'null'];
}

/** Lexicográfico: severidad → urgencia → certeza → confianza desc → id asc. */
export function compararEventos(a: EventoNucleo, b: EventoNucleo): number {
  const porSeveridad = rangoSeveridad(b.severidad) - rangoSeveridad(a.severidad);
  if (porSeveridad !== 0) return porSeveridad;

  const porUrgencia = RANGO_URGENCIA[b.urgencia] - RANGO_URGENCIA[a.urgencia];
  if (porUrgencia !== 0) return porUrgencia;

  const porCerteza = RANGO_CERTEZA[b.certeza] - RANGO_CERTEZA[a.certeza];
  if (porCerteza !== 0) return porCerteza;

  const porConfianza = b.confianza - a.confianza;
  if (porConfianza !== 0) return porConfianza;

  return a.id - b.id;
}
