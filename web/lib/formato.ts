export const ZONA_HORARIA = "America/Argentina/Buenos_Aires";

const formateadorFechaHora = new Intl.DateTimeFormat("es-AR", {
  timeZone: ZONA_HORARIA,
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const formateadorFecha = new Intl.DateTimeFormat("es-AR", {
  timeZone: ZONA_HORARIA,
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
});

const formateadorDiaMes = new Intl.DateTimeFormat("es-AR", {
  timeZone: ZONA_HORARIA,
  day: "2-digit",
  month: "2-digit",
});

const formateadorHora = new Intl.DateTimeFormat("es-AR", {
  timeZone: ZONA_HORARIA,
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function aFecha(valor: string | Date | null | undefined): Date | null {
  if (valor === null || valor === undefined) return null;
  const fecha = valor instanceof Date ? valor : new Date(valor);
  return Number.isNaN(fecha.getTime()) ? null : fecha;
}

/** Fecha y hora en horario de Argentina. Devuelve "—" si es nula. */
export function formatearFechaHora(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  return fecha ? formateadorFechaHora.format(fecha) : "—";
}

export function formatearFecha(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  return fecha ? formateadorFecha.format(fecha) : "—";
}

export function formatearDiaMes(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  return fecha ? formateadorDiaMes.format(fecha) : "—";
}

export function formatearHora(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  return fecha ? formateadorHora.format(fecha) : "—";
}

/** Rango de vigencia "desde → hasta"; el fin abierto se muestra como "sin fin". */
export function formatearVigencia(
  desde: string | Date | null | undefined,
  hasta: string | Date | null | undefined,
) {
  if (!desde && !hasta) return "—";
  const inicio = desde ? formatearFechaHora(desde) : "sin inicio";
  const fin = hasta ? formatearFechaHora(hasta) : "sin fin";
  return `${inicio} → ${fin}`;
}

/** Tramo de kilómetros: "km 120,5–134" o "—". */
export function formatearKm(
  kmDesde: number | null | undefined,
  kmHasta: number | null | undefined,
) {
  const numero = (n: number) =>
    new Intl.NumberFormat("es-AR", { maximumFractionDigits: 1 }).format(n);
  if (kmDesde === null || kmDesde === undefined) {
    if (kmHasta === null || kmHasta === undefined) return "—";
    return `km ${numero(kmHasta)}`;
  }
  if (kmHasta === null || kmHasta === undefined || kmHasta === kmDesde) {
    return `km ${numero(kmDesde)}`;
  }
  return `km ${numero(kmDesde)}–${numero(kmHasta)}`;
}

export type Severidad = "baja" | "media" | "alta" | "critica" | null;

/** Clases Tailwind del badge por severidad. */
export function clasesSeveridad(severidad: string | null | undefined) {
  switch (severidad) {
    case "baja":
      return "bg-emerald-100 text-emerald-800 border-emerald-300";
    case "media":
      return "bg-amber-100 text-amber-900 border-amber-300";
    case "alta":
      return "bg-orange-100 text-orange-900 border-orange-300";
    case "critica":
      return "bg-red-100 text-red-800 border-red-300";
    default:
      return "bg-neutral-100 text-neutral-700 border-neutral-300";
  }
}

/** Color sólido por severidad (para SVG y para el mapa). */
export function colorSeveridad(severidad: string | null | undefined) {
  switch (severidad) {
    case "baja":
      return "#10b981";
    case "media":
      return "#eab308";
    case "alta":
      return "#f97316";
    case "critica":
      return "#dc2626";
    default:
      return "#9ca3af";
  }
}

export const SEVERIDADES: Array<Exclude<Severidad, null>> = [
  "baja",
  "media",
  "alta",
  "critica",
];

export const ESTADOS_EVENTO = [
  "activo",
  "vencido",
  "desmentido",
  "dudoso",
] as const;

export const TIPOS_EVENTO = [
  "corte_total",
  "corte_parcial",
  "restriccion_vehicular",
  "obra",
  "agua_sobre_calzada",
  "nieve_hielo",
  "viento_fuerte",
  "visibilidad_reducida",
  "accidente",
  "frontera_cerrada",
  "frontera_demora",
  "conflicto_anunciado",
  "manifestacion_en_curso",
  "otro",
] as const;

/** Etiqueta legible de un enum en snake_case. */
export function etiqueta(valor: string | null | undefined) {
  if (!valor) return "—";
  const conTildes: Record<string, string> = {
    corte_total: "Corte total",
    corte_parcial: "Corte parcial",
    restriccion_vehicular: "Restricción vehicular",
    obra: "Obra",
    agua_sobre_calzada: "Agua sobre la calzada",
    nieve_hielo: "Nieve o hielo",
    viento_fuerte: "Viento fuerte",
    visibilidad_reducida: "Visibilidad reducida",
    accidente: "Accidente",
    frontera_cerrada: "Frontera cerrada",
    frontera_demora: "Demora en frontera",
    conflicto_anunciado: "Corte anunciado",
    manifestacion_en_curso: "Manifestación",
    otro: "Otro",
    critica: "Crítica",
    baja: "Baja",
    media: "Media",
    alta: "Alta",
    activo: "Activo",
    vencido: "Vencido",
    desmentido: "Desmentido",
    dudoso: "Dudoso",
    ok: "OK",
    error: "Error",
    parcial: "Parcial",
    correcto: "Correcto",
    incorrecto: "Incorrecto",
    no_es_vial: "No es vial",
    regla: "Regla",
    llm: "LLM",
    api: "API",
    scraper: "Scraper",
    rss: "RSS",
    pdf: "PDF",
    oficial: "Oficial",
    tomtom: "TomTom",
    medio: "Medio",
    gremial: "Gremial",
    ambos: "Ambos",
    ascendente: "Ascendente",
    descendente: "Descendente",
    desconocido: "Desconocido",
  };
  return conTildes[valor] ?? valor.replace(/_/g, " ");
}

/** Clases del badge según el estado de una corrida. */
export function clasesEstadoRun(estado: string | null | undefined) {
  switch (estado) {
    case "ok":
      return "bg-emerald-100 text-emerald-800 border-emerald-300";
    case "parcial":
      return "bg-amber-100 text-amber-900 border-amber-300";
    case "error":
      return "bg-red-100 text-red-800 border-red-300";
    default:
      return "bg-neutral-100 text-neutral-700 border-neutral-300";
  }
}

export function colorEstadoRun(estado: string | null | undefined) {
  switch (estado) {
    case "ok":
      return "#10b981";
    case "parcial":
      return "#eab308";
    case "error":
      return "#dc2626";
    default:
      return "#9ca3af";
  }
}

export function clasesEstadoEvento(estado: string | null | undefined) {
  switch (estado) {
    case "activo":
      return "bg-sky-100 text-sky-800 border-sky-300";
    case "vencido":
      return "bg-neutral-100 text-neutral-600 border-neutral-300";
    case "desmentido":
      return "bg-red-100 text-red-800 border-red-300";
    case "dudoso":
      return "bg-violet-100 text-violet-800 border-violet-300";
    default:
      return "bg-neutral-100 text-neutral-700 border-neutral-300";
  }
}

export function truncar(texto: string | null | undefined, largo = 120) {
  if (!texto) return "—";
  const limpio = texto.replace(/\s+/g, " ").trim();
  return limpio.length > largo ? `${limpio.slice(0, largo - 1)}…` : limpio;
}

export function formatearUsd(valor: number | null | undefined) {
  const n = valor ?? 0;
  return `US$ ${n.toFixed(n < 1 ? 4 : 2)}`;
}

export function formatearNumero(valor: number | null | undefined, decimales = 0) {
  if (valor === null || valor === undefined) return "—";
  return new Intl.NumberFormat("es-AR", {
    minimumFractionDigits: decimales,
    maximumFractionDigits: decimales,
  }).format(valor);
}

/** Etiqueta cualitativa de la confianza: Alta ≥ 0,8 · Media ≥ 0,5 · Baja. */
export function nivelConfianza(valor: number | null | undefined) {
  const v = valor ?? 0;
  if (v >= 0.8) return "Alta";
  if (v >= 0.5) return "Media";
  return "Baja";
}

/** Confianza como porcentaje entero: "85 %". */
export function formatearConfianza(valor: number | null | undefined) {
  const v = Math.max(0, Math.min(1, valor ?? 0));
  return `${formatearNumero(v * 100, 0)} %`;
}

/** "1 fuente" / "3 fuentes". */
export function formatearFuentes(cantidad: number | null | undefined) {
  const n = cantidad ?? 0;
  return n === 1 ? "1 fuente" : `${n} fuentes`;
}

/** Antigüedad relativa: "recién", "hace 12 min", "hace 2 h", "hace 3 d". */
export function formatearHace(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  if (!fecha) return "—";
  const minutos = Math.round((Date.now() - fecha.getTime()) / 60000);
  if (minutos < 1) return "recién";
  if (minutos < 60) return `hace ${minutos} min`;
  const horas = Math.round(minutos / 60);
  if (horas < 48) return `hace ${horas} h`;
  return `hace ${Math.round(horas / 24)} d`;
}

/** Anticipación relativa a futuro: "en 40 min", "en 5 h", "en 2 d". */
export function formatearEn(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  if (!fecha) return "—";
  const minutos = Math.round((fecha.getTime() - Date.now()) / 60000);
  if (minutos <= 0) return "ya empezó";
  if (minutos < 60) return `en ${minutos} min`;
  const horas = Math.round(minutos / 60);
  if (horas < 48) return `en ${horas} h`;
  return `en ${Math.round(horas / 24)} d`;
}

export function formatearPorcentaje(valor: number | null | undefined, decimales = 1) {
  if (valor === null || valor === undefined) return "—";
  return `${formatearNumero(valor, decimales)} %`;
}
