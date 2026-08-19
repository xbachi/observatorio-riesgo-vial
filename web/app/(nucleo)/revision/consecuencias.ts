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
  sin_impacto: "bg-(--sev-baja) text-(--sev-baja-texto) hover:opacity-90",
  precaucion: "bg-(--sev-media) text-(--sev-media-texto) hover:opacity-90",
  restriccion: "bg-(--sev-alta) text-(--sev-alta-texto) hover:opacity-90",
  corte_parcial: "bg-(--sev-critica) text-(--sev-critica-texto) hover:opacity-90",
  corte_total: "bg-(--sev-critica) text-(--sev-critica-texto) hover:opacity-90",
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
