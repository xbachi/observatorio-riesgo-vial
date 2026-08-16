/**
 * Las dos respuestas que se le piden al operador, y sus etiquetas.
 *
 * Archivo aparte de `app/amenazas/acciones.ts` por la misma restricción de
 * Next.js que obligó a partir `app/revision/consecuencias.ts`: un módulo
 * "use server" sólo puede exportar funciones async.
 *
 * SON DOS PREGUNTAS DISTINTAS Y NO SE FUNDEN:
 *
 *   `decision` — qué HIZO el operador con el aviso. Mide si la alerta sirvió.
 *   `que_paso` — qué pasó en la CALZADA. Es la verdad de campo.
 *
 * Que alguien haya cancelado el despacho no dice que la ruta estuviera cortada:
 * dice que decidió no arriesgarse. Mezclarlas convertiría la prudencia del
 * operador en evidencia de que el modelo acertó, que es la forma más rápida de
 * construir una tasa de acierto falsa.
 */

export type Decision = "sin_accion" | "despacho" | "demora" | "desvia" | "cancela";

/** Orden de intervención creciente: el operador elige una intensidad. */
export const DECISIONES: Decision[] = [
  "sin_accion",
  "despacho",
  "demora",
  "desvia",
  "cancela",
];

export const ETIQUETA_DECISION: Record<Decision, string> = {
  sin_accion: "No hice nada",
  despacho: "Despaché igual",
  demora: "Demoré la salida",
  desvia: "Desvié",
  cancela: "Cancelé",
};

export const AYUDA_DECISION: Record<Decision, string> = {
  sin_accion: "Lo leí y no cambié nada. Es una respuesta válida y hay que registrarla.",
  despacho: "Salí igual, la alerta no cambió la decisión",
  demora: "Esperé antes de salir",
  desvia: "Tomé otro camino",
  cancela: "No salí",
};

export const CLASES_DECISION: Record<Decision, string> = {
  sin_accion: "border-neutral-300 text-neutral-700 hover:bg-neutral-50",
  despacho: "border-emerald-300 text-emerald-800 hover:bg-emerald-50",
  demora: "border-yellow-300 text-yellow-800 hover:bg-yellow-50",
  desvia: "border-amber-400 text-amber-900 hover:bg-amber-50",
  cancela: "border-red-400 text-red-900 hover:bg-red-50",
};

export function etiquetaDecision(valor: string | null | undefined) {
  if (!valor) return "—";
  return ETIQUETA_DECISION[valor as Decision] ?? valor;
}

/** La línea que va en la alerta y en el dashboard. Ver `ingest/core/alertas.py`. */
export const LEYENDA_ALERTAS = "Una ausencia de alerta no autoriza el despacho.";
