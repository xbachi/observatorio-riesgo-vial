/**
 * Filtrado y orden de la lista de eventos. PURO y sin backend: lo usan por
 * igual el mock y la implementación contra Postgres, para que "lo que muestra
 * la lista" sea una sola definición y no dos que se parecen.
 *
 * OJO: el orden acordado (`compararEventos`) también está escrito en SQL en
 * `web/lib/nucleo/consultas-nucleo.ts`. Son dos copias de la misma regla a
 * propósito —la API tiene que devolver ya ordenado (REQUERIMIENTOS §2) y el
 * cliente reordena lo que filtra sobre la instantánea— y tienen que cambiar
 * juntas.
 */
import { rutaCanonica } from '@/lib/nucleo/normalizar';
import { compararEventos } from './orden';
import type { EventoNucleo, FiltrosEventos, Instantanea } from './tipos-front';

function normalizarTexto(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

function coincideTexto(evento: EventoNucleo, textoBuscado: string): boolean {
  const candidatos = [evento.ruta, evento.localidad, evento.provincia, evento.resumen, String(evento.id)];
  const normalizado = normalizarTexto(textoBuscado);
  if (evento.ruta && normalizarTexto(rutaCanonica(evento.ruta)).includes(normalizarTexto(rutaCanonica(textoBuscado)))) return true;
  return candidatos.some((c) => c !== null && normalizarTexto(c).includes(normalizado));
}

/** filtra y ORDENA (severidad → urgencia → certeza → confianza desc → id). */
export function filtrarYOrdenar(inst: Instantanea, filtros?: FiltrosEventos): EventoNucleo[] {
  let resultado = inst.eventos;

  if (filtros?.situaciones && filtros.situaciones.length > 0) {
    const set = new Set(filtros.situaciones);
    resultado = resultado.filter((e) => set.has(e.situacion));
  }
  if (filtros?.severidades && filtros.severidades.length > 0) {
    const set = new Set(filtros.severidades);
    resultado = resultado.filter((e) => e.severidad !== null && set.has(e.severidad));
  }
  if (filtros?.categorias && filtros.categorias.length > 0) {
    const set = new Set(filtros.categorias);
    resultado = resultado.filter((e) => set.has(e.categoria));
  }
  if (filtros?.subcategorias && filtros.subcategorias.length > 0) {
    const set = new Set(filtros.subcategorias);
    resultado = resultado.filter((e) => set.has(e.subcategoria));
  }
  if (filtros?.soloPendientes) {
    resultado = resultado.filter((e) => e.pendiente_validacion);
  }
  if (filtros?.texto && filtros.texto.trim().length > 0) {
    resultado = resultado.filter((e) => coincideTexto(e, filtros.texto!));
  }
  if (filtros?.idsVisibles) {
    const ids = filtros.idsVisibles;
    // "sólo en vista" no debe esconder lo no geolocalizable: se conservan además los eventos sin `geom`.
    resultado = resultado.filter((e) => ids.has(e.id) || e.geom === null);
  }

  return [...resultado].sort(compararEventos);
}
