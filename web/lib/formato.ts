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

export const NATURALEZAS = [
  "observada",
  "anunciada",
  "pronosticada",
  "desconocida",
] as const;

export type Naturaleza = (typeof NATURALEZAS)[number];

/** Tipos de evento que no tienen ruta: se ubican por el nombre del paso. */
export const TIPOS_FRONTERA = ["frontera_cerrada", "frontera_demora"] as const;

export function esFrontera(tipo: string | null | undefined) {
  return tipo === "frontera_cerrada" || tipo === "frontera_demora";
}

export { TIPOS_EVENTO } from "@/data/tipos";

type FechaEntrada = string | Date | null | undefined;
type TiemposParte = { publicado_en: FechaEntrada; creado_en: FechaEntrada };

export function emisionPosterior(publicado: FechaEntrada, recibido: FechaEntrada) {
  const emision = aFecha(publicado);
  const recepcion = aFecha(recibido);
  return !!(emision && recepcion && emision > recepcion);
}

export function horaIncierta(publicado: FechaEntrada, partes: TiemposParte[]) {
  const fecha = aFecha(publicado);
  return !!fecha && partes.some((o) =>
    aFecha(o.publicado_en)?.getTime() === fecha.getTime() && emisionPosterior(fecha, o.creado_en));
}

export function horaDeParte(o: { publicado_en: string | null; creado_en: string }) {
  return emisionPosterior(o.publicado_en, o.creado_en) ? o.creado_en : o.publicado_en ?? o.creado_en;
}

export function estadoAreaCap(control?: string | null) {
  if (control === "catalogo") return "El CAP unía dos anillos. Se verificó el contorno con el catálogo del SMN y se conservó el área excluida.";
  if (control === "sin_area") return "El CAP contiene un contorno inválido. El parte se conserva sin ubicar ni vincular por proximidad.";
  if (control === "revisar") return "El contorno de este parte histórico requiere revisión. Verificá la ubicación y los cálculos antes de usarlos.";
  return null;
}

export const REVISAR_EMISION =
  "La emisión declarada es posterior a la recepción. Ese horario queda fuera del cálculo de anticipación.";

export function esAvisoDeAgua(tipo: string) {
  return tipo === "lluvia" || tipo === "tormenta" || tipo === "crecida";
}

export const ADVERTENCIA_FENOMENO =
  "El aviso describe el fenómeno en la zona. Para confirmar un impacto en la calzada hace falta evidencia vial.";

/** La hora CAP ya se muestra en ART con su recepción. El original se conserva en la evidencia. */
export function resumenParte(texto: string, tipo: string) {
  return esAvisoDeAgua(tipo)
    ? texto.replace(/^[^:()]+ \(emitido \d{4}-\d\d-\d\dT[^)]+\):\s*/, "")
    : texto;
}

/** Etiqueta legible de un enum en snake_case. */
export function etiqueta(valor: string | null | undefined) {
  if (!valor) return "—";
  const conTildes: Record<string, string> = {
    corte_total: "Corte total",
    corte_parcial: "Corte parcial",
    restriccion_vehicular: "Restricción vehicular",
    obra: "Obra",
    agua_sobre_calzada: "Agua sobre la calzada",
    lluvia: "Lluvia",
    tormenta: "Tormenta",
    crecida: "Crecida",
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
    permitido: "Permitido",
    prohibido: "Prohibido",
    requiere_autorizacion: "Requiere autorización",
    observada: "Hecho",
    anunciada: "Anuncio",
    pronosticada: "Pronóstico",
    desconocida: "Sin declarar",
  };
  return conTildes[valor] ?? valor.replace(/_/g, " ");
}

/** Clases del badge de `reuso_comercial` (migración 085). `desconocido`
 * (el default) se pinta neutro a propósito: no es ni un permiso ni una
 * prohibición, es "no relevado" — ver `docs/licencias_fuentes.md`. */
export function clasesReusoComercial(valor: string | null | undefined) {
  switch (valor) {
    case "permitido":
      return "border-emerald-300 bg-emerald-100 text-emerald-800";
    case "prohibido":
      return "border-red-300 bg-red-100 text-red-800";
    case "requiere_autorizacion":
      return "border-amber-300 bg-amber-100 text-amber-900";
    default:
      return "border-neutral-300 bg-neutral-100 text-neutral-600";
  }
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
  if (valor == null || !Number.isFinite(valor)) return "Sin dato";
  const v = valor;
  if (v >= 0.8) return "Alta";
  if (v >= 0.5) return "Media";
  return "Baja";
}

/** Confianza como porcentaje entero: "85 %". */
export function formatearConfianza(valor: number | null | undefined) {
  if (valor == null || !Number.isFinite(valor)) return "Sin dato";
  const v = Math.max(0, Math.min(1, valor));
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

// ------------------------------------ Naturaleza del dato (hecho/anuncio)

/**
 * Qué clase de afirmación es el dato:
 *   - `observada`   → alguien vio el fenómeno: está pasando.
 *   - `anunciada`   → una fuente avisa que va a pasar (corte programado, paro).
 *   - `pronosticada`→ un modelo lo predice (alertas del SMN).
 *   - `desconocida` → la fuente no declara la ventana; solo sabemos cuándo se
 *     publicó el parte. No se puede afirmar si ya pasó.
 */
export function glosaNaturaleza(naturaleza: string | null | undefined) {
  switch (naturaleza) {
    case "observada":
      return "Está pasando: una fuente lo observó en la ruta.";
    case "anunciada":
      return "Todavía no pasó: lo anunció la fuente con antelación.";
    case "pronosticada":
      return "Todavía no pasó: es un pronóstico, puede no ocurrir.";
    default:
      return "La fuente no declara si es un hecho o un anuncio.";
  }
}

/** Clases del badge de naturaleza. El futuro se distingue del hecho a la vista. */
export function clasesNaturaleza(naturaleza: string | null | undefined) {
  switch (naturaleza) {
    case "observada":
      return "bg-rose-100 text-rose-900 border-rose-300";
    case "anunciada":
      return "bg-indigo-100 text-indigo-900 border-indigo-300";
    case "pronosticada":
      return "bg-sky-100 text-sky-900 border-sky-300";
    default:
      return "bg-neutral-100 text-neutral-600 border-neutral-300 border-dashed";
  }
}

/** `true` para lo que todavía no pasó (anuncio o pronóstico). */
export function esFuturoDeclarado(naturaleza: string | null | undefined) {
  return naturaleza === "anunciada" || naturaleza === "pronosticada";
}

// ------------------------------------------------ Antigüedad de un dato

/** Días enteros transcurridos desde `valor`, o `null` si no hay fecha. */
export function diasDesde(valor: string | Date | null | undefined) {
  const fecha = aFecha(valor);
  if (!fecha) return null;
  return Math.floor((Date.now() - fecha.getTime()) / 86_400_000);
}

/** Umbral (en días) a partir del cual un dato se considera viejo y se degrada. */
export const DIAS_DATO_VIEJO = 7;

/**
 * Antigüedad explícita y en palabras: "sin actualizar hace 426 días".
 * Se usa donde mostrar solo el número sería engañoso (ocupación de playas).
 */
export function formatearAntiguedad(valor: string | Date | null | undefined) {
  const dias = diasDesde(valor);
  if (dias === null) return "sin fecha de actualización";
  if (dias < 0) return "fecha futura sin verificar";
  if (dias === 0) {
    const minutos = Math.floor((Date.now() - aFecha(valor)!.getTime()) / 60000);
    if (minutos < 60) return `actualizado hace ${Math.max(minutos, 0)} min`;
    return `actualizado hace ${Math.round(minutos / 60)} h`;
  }
  if (dias === 1) return "sin actualizar hace 1 día";
  return `sin actualizar hace ${formatearNumero(dias)} días`;
}

/** Clases para degradar visualmente un número cuyo dato está viejo. */
export function clasesDatoViejo(
  valor: string | Date | null | undefined,
  umbralDias = DIAS_DATO_VIEJO,
) {
  const dias = diasDesde(valor);
  if (dias === null || dias < 0 || dias >= umbralDias) {
    return "text-muted-foreground line-through";
  }
  return "text-foreground";
}

export function zonaSMN(nombre?: string | null) {
  return nombre?.toLocaleLowerCase("es-AR").replace(/(^|\s)(\p{L}+)/gu, (palabra, espacio, texto) =>
    espacio && ["de", "del", "las", "los"].includes(texto) ? palabra :
      espacio + texto[0].toLocaleUpperCase("es-AR") + texto.slice(1));
}

/**
 * Cómo se ubica un evento en el territorio. Los pasos fronterizos no tienen
 * ruta ni km: se identifican por el nombre del paso (`localidad`).
 */
export function ubicacionEvento(e: {
  tipo: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  localidad: string | null;
  provincia: string | null;
  zona_smn?: { id: number; nombre: string } | null;
}) {
  if (!e.ruta && !e.localidad && e.zona_smn) {
    return { principal: zonaSMN(e.zona_smn.nombre) || "Área meteorológica", secundario: `Zona SMN ${e.zona_smn.id}` };
  }
  if (esFrontera(e.tipo)) {
    return {
      principal: e.localidad ? `Paso ${e.localidad}` : "Paso sin nombre",
      // La provincia va en su propia columna: no se repite acá.
      secundario: "",
    };
  }
  const km = formatearKm(e.km_desde, e.km_hasta);
  return {
    principal: e.ruta ?? (e.localidad ? e.localidad : "—"),
    secundario: km === "—" ? "" : km,
  };
}

// ==========================================================================
// AMENAZAS — inferencia nuestra, NO un hecho reportado
// ==========================================================================
//
// Todo lo de acá abajo describe `amenazas`, que es una CONCLUSIÓN del motor de
// probabilidad, no algo que una fuente haya afirmado. Los helpers están
// separados a propósito de los de eventos (`clasesEstadoEvento`,
// `clasesSeveridad`): si compartieran paleta y vocabulario, en pantalla una
// inferencia nuestra terminaría leyéndose como un parte de Vialidad, que es
// justo lo que arruinaría la métrica de anticipación.

/** Horizontes que calcula el motor (`ventanas_horas` de reglas_probabilidad.yaml). */
export const VENTANAS_AMENAZA = [6, 12, 24, 72, 168] as const;

export type VentanaAmenaza = (typeof VENTANAS_AMENAZA)[number];

export function esVentanaValida(n: number): n is VentanaAmenaza {
  return (VENTANAS_AMENAZA as readonly number[]).includes(n);
}

/** "24 h" / "7 días" — las ventanas largas se leen mejor en días. */
export function formatearVentana(horas: number) {
  if (horas >= 48 && horas % 24 === 0) return `${horas / 24} días`;
  return `${horas} h`;
}

export const ESTADOS_AMENAZA = ["CRITICAL", "WARNING", "WATCH", "INFO"] as const;

export type EstadoAmenaza = (typeof ESTADOS_AMENAZA)[number];

/** Orden por gravedad, de peor a mejor. Sirve para ordenar la lista. */
export function gravedadAmenaza(estado: string | null | undefined) {
  switch (estado) {
    case "CRITICAL":
      return 3;
    case "WARNING":
      return 2;
    case "WATCH":
      return 1;
    default:
      return 0;
  }
}

/**
 * Umbrales de `reglas_probabilidad.yaml` (`umbrales`). Se muestran en pantalla
 * porque sin ellos "0,51" y "WATCH" son dos números sueltos: el lector no puede
 * saber que uno se deriva del otro, ni cuánto falta para el escalón siguiente.
 */
export const UMBRALES_AMENAZA = { watch: 0.4, warning: 0.65, critical: 0.85 };

/** El umbral con coma decimal, como se escribe en castellano: "0,40". */
export function formatearUmbral(valor: number) {
  return formatearNumero(valor, 2);
}

/** Etiqueta en castellano del estado. El enum vive en inglés y en mayúsculas. */
export function etiquetaEstadoAmenaza(estado: string | null | undefined) {
  switch (estado) {
    case "CRITICAL":
      return "Crítico";
    case "WARNING":
      return "Alerta";
    case "WATCH":
      return "Atención";
    case "INFO":
      return "Informativo";
    default:
      return estado ?? "—";
  }
}

/**
 * Qué significa cada estado, en términos de qué hacer.
 * `forzada` cambia el texto por completo: ahí no hay estimación que interpretar.
 */
export function glosaEstadoAmenaza(
  estado: string | null | undefined,
  forzada = false,
) {
  if (forzada) {
    return "Una autoridad vial reportó el tramo cerrado. Es un hecho, no una estimación nuestra.";
  }
  switch (estado) {
    case "CRITICAL":
      return "El modelo estima corte muy probable en la ventana.";
    case "WARNING":
      return "El modelo estima corte probable en la ventana.";
    case "WATCH":
      return "Hay evidencia acumulada suficiente para mirar el tramo.";
    default:
      return "Hay algo cerca del tramo, sin impacto previsto sobre el tránsito.";
  }
}

/**
 * Clases del badge de estado. Paleta deliberadamente distinta de la de
 * severidad de eventos (rojo/naranja/ámbar/verde): las amenazas usan la escala
 * violeta→ámbar y el gris para INFO, que es mayoría y no tiene que competir.
 */
export function clasesEstadoAmenaza(estado: string | null | undefined) {
  switch (estado) {
    case "CRITICAL":
      return "bg-fuchsia-100 text-fuchsia-900 border-fuchsia-300";
    case "WARNING":
      return "bg-purple-100 text-purple-900 border-purple-300";
    case "WATCH":
      return "bg-amber-100 text-amber-900 border-amber-300";
    default:
      return "bg-neutral-100 text-neutral-500 border-neutral-200";
  }
}

export function colorEstadoAmenaza(estado: string | null | undefined) {
  switch (estado) {
    case "CRITICAL":
      return "#a21caf";
    case "WARNING":
      return "#7e22ce";
    case "WATCH":
      return "#d97706";
    default:
      return "#d4d4d4";
  }
}

/**
 * Clases del badge de un cierre confirmado por autoridad. Es un HECHO y por eso
 * usa el rojo sólido de la escala de eventos, no la paleta de inferencia.
 */
export const CLASES_CIERRE_CONFIRMADO =
  "bg-red-600 text-white border-red-700";

/**
 * Probabilidad de una amenaza, redondeada a múltiplos de 5 puntos.
 *
 * REGLA DURA: nunca se muestra con decimales. Los pesos del motor no están
 * calibrados contra ninguna verdad de campo (0,28 días de historia), así que
 * escribir "68,4 %" sugiere una precisión que el número no tiene. El redondeo
 * grueso y el "≈" son la forma honesta de decir el mismo dato.
 */
export function formatearProbabilidadAmenaza(valor: number | null | undefined) {
  if (valor === null || valor === undefined) return "—";
  const v = Math.max(0, Math.min(1, valor));
  const redondeado = Math.round(v * 20) * 5;
  if (v > 0 && redondeado === 0) return "menos de 5 %";
  return `≈ ${redondeado} %`;
}

/** Aporte de una señal: mismo criterio de redondeo que la probabilidad. */
export function formatearAporte(valor: number | null | undefined) {
  if (valor === null || valor === undefined) return "—";
  const v = Math.max(0, Math.min(1, valor));
  const puntos = Math.round(v * 100);
  if (v > 0 && puntos === 0) return "< 1 pto";
  return `${puntos} ptos`;
}

/**
 * Señales de origen hídrico. Necesitan una advertencia propia: la fuente dice
 * cuánta agua viene, NO si la ruta se corta. Sin curva nivel-caudal ni cota de
 * calzada no hay forma de traducir m³/s a "tramo cortado".
 */
const SENALES_HIDRICAS = new Set(["caudal", "rio", "rio_umbral", "prior_crecida"]);

export function esSenalHidrica(senal: string) {
  return SENALES_HIDRICAS.has(senal);
}

export const ADVERTENCIA_HIDRICA =
  "El pronóstico hidrológico dice cuánta agua va a pasar por el cruce, no si la ruta se corta. " +
  "No tenemos la curva nivel-caudal del punto ni la cota de la calzada, así que la señal mide " +
  "la subida relativa al caudal de hoy y nada más.";

/** Etiqueta legible de una señal. `evento_<tipo>` se arma con `etiqueta()`. */
export function etiquetaSenal(senal: string) {
  const fijas: Record<string, string> = {
    cierre_confirmado: "Cierre confirmado por autoridad",
    alerta_smn: "Alerta del SMN",
    caudal: "Pronóstico de caudal",
    rio: "Nivel de río aguas arriba",
    rio_umbral: "Río sobre su nivel de alerta oficial",
    prior_crecida: "Frecuencia histórica de crecida en el punto",
    clima_lluvia: "Lluvia pronosticada",
    clima_rafaga: "Viento pronosticado",
    clima_visibilidad: "Visibilidad observada",
    clima_nieve: "Nieve pronosticada",
    tasa_base: "Frecuencia histórica del tramo",
    indice_fuego: "Peligro de incendio pronosticado",
    foco_calor: "Foco de calor visto por satélite",
    // `fuego` es una clave de FENÓMENO, no de señal. Entra acá porque
    // `etiquetaGrupo()` (lib/amenazas.ts) cae a `etiquetaSenal()` cuando el
    // fenómeno no está en su tabla, y sin esto el desglose mostraría un
    // "fuego" pelado sin explicación.
    fuego: "Fuego",
  };
  if (fijas[senal]) return fijas[senal];
  if (senal.startsWith("evento_")) {
    return `Evento reportado: ${etiqueta(senal.slice("evento_".length))}`;
  }
  return senal.replace(/_/g, " ");
}

/** De dónde sale la señal y qué NO afirma. Es el texto que evita el malentendido. */
export function glosaSenal(senal: string) {
  const fijas: Record<string, string> = {
    cierre_confirmado:
      "Una fuente con potestad sobre la calzada reportó la ruta cerrada. No pasa por el modelo: fuerza el estado crítico.",
    alerta_smn:
      "Pronóstico del Servicio Meteorológico sobre un área grande. No es un parte sobre la calzada y por eso pesa mucho menos que el mismo fenómeno reportado por una vialidad.",
    caudal:
      "GloFAS pronostica cuántos m³/s van a pasar por el cruce. La señal mide el crecimiento contra el caudal de hoy en ese mismo punto; no afirma que la ruta se vaya a cortar.",
    rio:
      "Subida medida en una estación aguas arriba. El cero de cada regla es local, así que se mira la tendencia de la serie contra sí misma, nunca el valor absoluto.",
    rio_umbral:
      "Nivel medido por una estación del INA a menos de 15 km del tramo, comparado contra el nivel de alerta y el de evacuación OFICIALES de esa misma estación. Es la única señal de crecida que no se compara contra sí misma. Lo que no afirma: que el agua esté sobre la calzada — el nivel de evacuación es el de la población ribereña y la ruta puede estar terraplenada varios metros más arriba.",
    prior_crecida:
      "Cada cuánto, en este punto, el río superó su nivel de alerta oficial en 30 años de serie del INA. Es un piso climatológico, no una medición de hoy: si hoy hay una crecida en curso, manda la medición y este número no suma.",
    clima_lluvia:
      "Lluvia acumulada pronosticada sobre el punto de clima más cercano al tramo, clasificada con el umbral oficial del SMN para la región.",
    clima_rafaga:
      "Viento sostenido o ráfaga pronosticados sobre el punto de clima más cercano al tramo. El criterio del SMN mira los dos.",
    clima_visibilidad:
      "Visibilidad medida por una estación del SMN, no pronosticada por un modelo: de 20 casos de visibilidad bajo 5 km, el modelo no la vio en 18. El SMN la trata como advertencia (niebla, ceniza, polvo, humo), sin escala de color.",
    clima_nieve: "Nieve acumulada pronosticada sobre el punto de clima más cercano al tramo.",
    tasa_base:
      "Frecuencia histórica de eventos sobre el tramo. Con la historia que hay hoy devuelve cero para casi todo, y esa es la respuesta honesta.",
    indice_fuego:
      "Índice de peligro de incendio (FWI) que el Servicio Nacional de Manejo del Fuego publica para hoy y los tres días siguientes. La clase 1 a 5 y los cortes de clase son del organismo y son distintos en cada estación: acá no se reclasifica nada. Lo que NO afirma: que la ruta se vaya a cortar. Dice que las condiciones son propicias para que el fuego arranque y se propague, que es varios pasos antes de que el humo cruce la traza.",
    foco_calor:
      "Un píxel de 375 m que un satélite VIIRS vio caliente cerca de la traza. No es un incendio reportado por nadie: es una medición. Pesa poco mientras ninguna estación de superficie declare humo o polvo en suspensión, y se atenúa cuando la firma es la de una antorcha de gas (potencia radiativa baja y detección nocturna) — aproximación declarada, no una máscara de instalaciones petroleras.",
    fuego:
      "Todo lo que habla de fuego sobre este tramo, junto: el índice de peligro del SNMF, los focos de calor del satélite y los incendios que el sistema federal de manejo del fuego reportó. Se toma la lectura más alta, no la suma: un píxel caliente y un incendio cargado en el formulario sobre el mismo lugar son el mismo fuego visto dos veces. Lo que la segunda mirada aporta es corroboración, no un segundo fuego. Y ninguna de las tres afirma que la ruta se corte: lo que corta no es el fuego sino el humo.",
  };
  if (fijas[senal]) return fijas[senal];
  if (senal.startsWith("evento_")) {
    return "Un hecho que alguna fuente reportó sobre el tramo. Su peso baja con la antigüedad del parte, con el solape con la ventana y si la ruta del evento no coincide con la del tramo.";
  }
  return "";
}
