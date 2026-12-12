import { sql } from "@/lib/db";

/**
 * QUÉ ESTÁ PASANDO. Una sola definición para todo el sitio.
 *
 * Existe porque había dos y no coincidían: el mapa del núcleo traía
 * `estado NOT IN ('desmentido','vencido')` y el feed filtraba por
 * `estado = 'activo'` a secas. Dos pantallas del mismo tablero contestaban
 * distinto a la misma pregunta, y ninguna de las dos estaba mal por sí sola:
 * simplemente nadie había escrito la regla en un solo lugar.
 *
 * Las diferencias eran reales, no cosméticas:
 *   - `dudoso` entraba en el mapa y no en el feed. Es un hecho reportado del
 *     que dudamos, no un hecho descartado: se muestra, y la pantalla lo marca
 *     como SIN_CONFIRMAR.
 *   - Un evento `activo` que un humano marcó `incorrecto` o `no_es_vial`
 *     entraba en el feed y no en el mapa. Ese es el caso más grave de los dos:
 *     una persona ya dijo que el hecho no existe o no es vial, y seguía
 *     figurando como si estuviera pasando. El veredicto humano manda.
 *
 * Lo que queda adentro son las cuatro situaciones que afirman algo sobre el
 * presente o el futuro —ACTIVO, SIN_CONFIRMAR, EN_CONFLICTO, PRONOSTICADO— y
 * quedan afuera las dos que hablan del pasado o de un error: VENCIDO y
 * REVOCADO.
 *
 * NO ES UN BORRADO. Un evento vencido sigue en la base, en su ficha
 * (`/eventos/<id>`), en el feed con Estado «Todos» y en todas las métricas
 * históricas. Lo único que deja de hacer es ocupar lugar en las pantallas que
 * contestan "qué está pasando ahora".
 *
 * Se construye con el alias del llamador porque los dos consultan cosas
 * distintas: el núcleo lee la vista `eventos_nucleo` sin alias y el feed
 * `events e`. Un fragmento con el alias escrito adentro compilaría en uno y
 * fallaría en el otro recién en runtime.
 */
export function eventoEstaPasando(alias?: string) {
  const p = alias ? sql`${sql(alias)}.` : sql``;
  // La consulta territorial también descarta fines pasados y fusiones.
  // Una reapertura pendiente queda sólo en revisión.
  return sql`${p}id IN (SELECT id FROM partes_en_seguimiento WHERE vigente)`;
}

/** Valor del selector de estado del feed que significa "lo que está pasando". */
export const ESTADO_VIGENTE = "vigente";

/** Valor del selector que desactiva el filtro y muestra el histórico. */
export const ESTADO_TODOS = "todos";
