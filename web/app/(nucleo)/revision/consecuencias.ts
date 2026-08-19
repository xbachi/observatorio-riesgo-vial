/**
 * La escala de consecuencias sobre la calzada (enum `consecuencia_impacto`,
 * migración 043) y sus etiquetas.
 *
 * Archivo aparte de `acciones.ts` por una restricción de Next.js: un módulo
 * "use server" sólo puede exportar funciones async, así que una constante
 * compartida entre la acción y el componente no puede vivir ahí.
 *
 * El orden es ORDINAL y operativo (de "no pasó nada" a "no se pasa"), no
 * alfabético: el que verifica está eligiendo una intensidad, y una lista
 * desordenada lo obliga a leer las cinco opciones cada vez. Media hora por día
 * se va en detalles así.
 */
export type Consecuencia =
  | "sin_impacto"
  | "precaucion"
  | "restriccion"
  | "corte_parcial"
  | "corte_total";

export const CONSECUENCIAS: Consecuencia[] = [
  "sin_impacto",
  "precaucion",
  "restriccion",
  "corte_parcial",
  "corte_total",
];

export const ETIQUETA_CONSECUENCIA: Record<Consecuencia, string> = {
  sin_impacto: "Sin impacto",
  precaucion: "Precaución",
  restriccion: "Restricción",
  corte_parcial: "Corte parcial",
  corte_total: "Corte total",
};

/** Qué tiene que responder el que verifica, en criollo. */
export const AYUDA_CONSECUENCIA: Record<Consecuencia, string> = {
  sin_impacto: "La ruta siguió normal",
  precaucion: "Se pasaba, había que bajar la velocidad",
  restriccion: "Sólo pasaba parte del tránsito",
  corte_parcial: "Parte de la calzada cortada",
  corte_total: "No se pasaba",
};

export const CLASES_CONSECUENCIA: Record<Consecuencia, string> = {
  sin_impacto: "border-emerald-300 text-emerald-800 hover:bg-emerald-50",
  precaucion: "border-yellow-300 text-yellow-800 hover:bg-yellow-50",
  restriccion: "border-amber-400 text-amber-900 hover:bg-amber-50",
  corte_parcial: "border-orange-400 text-orange-900 hover:bg-orange-50",
  corte_total: "border-red-400 text-red-900 hover:bg-red-50",
};

export function etiquetaConsecuencia(valor: string | null | undefined) {
  if (!valor) return "—";
  return ETIQUETA_CONSECUENCIA[valor as Consecuencia] ?? valor;
}

/**
 * Fenómenos del catálogo. `sin_medicion` NO es un fenómeno: es el marcador de
 * que no había ninguna medición sobre ese tramo en esa ventana. Se muestra
 * igual, y en gris, porque un hueco de cobertura invisible es peor que uno feo.
 */
export const ETIQUETA_FENOMENO: Record<string, string> = {
  lluvia: "Lluvia",
  rafaga: "Ráfaga",
  nieve: "Nieve",
  visibilidad: "Visibilidad",
  temperatura_min: "Temp. mín.",
  sin_medicion: "Sin medición",
};

export function etiquetaFenomeno(valor: string) {
  return ETIQUETA_FENOMENO[valor] ?? valor;
}
