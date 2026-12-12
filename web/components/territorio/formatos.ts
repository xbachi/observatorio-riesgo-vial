import type { Caso, FiltrosTerritoriales, NivelCaso, PuntoCaso } from "@/data/territorio";
import { zonaSMN, etiqueta, formatearDiaMes, formatearHora, formatearKm, formatearFecha, ZONA_HORARIA } from "@/lib/formato";

export const NIVEL: Record<NivelCaso, string> = {
  critico: "Crítico", alto: "Alto", atencion: "Atención", revisar: "Revisar", informativo: "Informativo",
};
export const FENOMENO: Record<string, string> = {
  lluvia: "Lluvia", viento: "Viento", nieve: "Nieve", visibilidad: "Visibilidad reducida",
  crecida: "Crecida", bloqueo: "Bloqueo", conflicto: "Conflicto", fuego: "Incendio",
  sin_clasificar: "Sin clasificar",
};
export const CLASE: Record<NonNullable<FiltrosTerritoriales["clase"]>, string> = {
  oficial: "Cierres oficiales", parte: "Otros partes", estimacion: "Estimaciones",
  revision: "Respaldo pendiente", pendientes: "Por revisar", partes: "Todos los partes",
};

export const FORMATO_DIA = new Intl.DateTimeFormat("es-AR", {
  timeZone: ZONA_HORARIA, day: "numeric", month: "short",
});
const numero = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 });
export const n = (x: number) => numero.format(x);
export const cantidad = (x: number, uno: string, varios: string) => `${n(x)} ${x === 1 ? uno : varios}`;
export const nombreRuta = (ruta: string | null) => ruta?.replace(/^(R[NP])(\d)/i, "$1 $2") ?? "";
export const provinciaCorta = (p?: string | null) =>
  p?.startsWith("Tierra del Fuego") ? "Tierra del Fuego" :
  p === "Ciudad Autónoma de Buenos Aires" ? "Ciudad de Buenos Aires" : p;
export const tramo = (c: Caso) => c.km_desde != null || c.km_hasta != null
  ? (c.km_oficial === false ? "≈ " : "") + formatearKm(c.km_desde, c.km_hasta)
  : "";
export const lugar = (c: Pick<PuntoCaso, "zona_nombre" | "localidad" | "provincia">) => [
  !c.localidad && zonaSMN(c.zona_nombre),
  c.localidad, c.provincia !== c.localidad ? provinciaCorta(c.provincia) : null,
].filter(Boolean).join(", ");
export const fechaCorta = (fecha: string, corte: string) =>
  (formatearFecha(fecha) === formatearFecha(corte) ? "" : `${formatearDiaMes(fecha)} · `) + formatearHora(fecha);

export function tiempoRelativo(fecha: string, corte: string) {
  const mins = Math.floor((Date.parse(corte) - Date.parse(fecha)) / 60000);
  if (mins < 0 || mins >= 1440) return fechaCorta(fecha, corte);
  if (mins === 0) return "recién";
  return mins < 60 ? `hace ${mins} min` : `hace ${Math.floor(mins / 60)} h`;
}

export function tipoCaso(c: Caso) {
  if (c.tipo === "sin_respaldo") return "Revisar respaldo del cierre";
  return c.clase === "estimacion" ? FENOMENO[c.fenomeno] ?? "Riesgo vial" : etiqueta(c.tipo);
}
export function origenCaso(c: Caso) {
  if (c.conflicto) return "Partes en conflicto";
  if (c.clase === "revision") return "Revisión pendiente";
  if (c.clase === "oficial") return "Cierre oficial";
  if (c.clase === "estimacion") return "Estimación";
  if (c.naturaleza === "pronosticada") return c.fuente_cap ? "Pronóstico SMN" : "Pronóstico publicado";
  if (c.pendiente) return "Sin confirmar";
  return c.naturaleza === "anunciada" ? "Anuncio" : "Parte";
}
export const esFuturo = (c: Caso, corte: string) => c.desde && Date.parse(c.desde) > Date.parse(corte);
export function forma(p: Pick<PuntoCaso, "clase" | "pendiente" | "fuente_cap" | "motivo_pendiente" | "naturaleza" | "conflicto">) {
  if (p.clase === "oficial") return "cierre";
  if (p.fuente_cap && p.naturaleza === "pronosticada" && !p.conflicto &&
      (!p.pendiente || p.motivo_pendiente === "confianza")) return "aviso";
  return p.pendiente ? "revision" :
    p.clase === "estimacion" ? "modelo" : "parte";
}
