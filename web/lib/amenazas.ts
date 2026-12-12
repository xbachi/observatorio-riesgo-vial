import type { FilaAmenaza } from "@/lib/consultas";
import {
  etiquetaSenal,
  formatearNumero,
  glosaSenal,
  gravedadAmenaza,
} from "@/lib/formato";

// ---------------------------------------------------------------------------
// FENÓMENOS Y CORROBORACIÓN
// ---------------------------------------------------------------------------
//
// Desde la v3 de las reglas, `amenazas.senales` NO está indexado por señal sino
// por FENÓMENO: lo que la amenaza dice que está pasando (nieve, lluvia, viento,
// visibilidad, crecida, bloqueo, conflicto), con las señales que lo sostienen
// adentro.
//
// El cambio no es cosmético. `clima_nieve` y `alerta_smn` sobre el mismo tramo
// no son dos evidencias: son el pronóstico del SMN leído dos veces —el alerta
// que publica y nuestra clasificación de Open-Meteo contra sus propios
// umbrales—. Mostrarlas como dos etiquetas sueltas era exactamente el
// malentendido que inflaba el número.
//
// Lo que sí es evidencia acumulada es que un fenómeno lo vean ROLES distintos:
// un pronóstico y una observación, un pronóstico y el parte de una vialidad.
// Eso es lo que la pantalla tiene que decir, porque es la diferencia entre una
// alerta que un transportista cree y una que ignora.

export const FENOMENOS = [
  "lluvia",
  "viento",
  "nieve",
  "visibilidad",
  "crecida",
  "fuego",
  "bloqueo",
  "conflicto",
] as const;

const ETIQUETAS_FENOMENO: Record<string, string> = {
  lluvia: "Lluvia",
  viento: "Viento",
  nieve: "Nieve",
  visibilidad: "Visibilidad reducida",
  crecida: "Crecida",
  fuego: "Fuego",
  bloqueo: "Ruta bloqueada",
  conflicto: "Conflicto",
};

const GLOSAS_FENOMENO: Record<string, string> = {
  lluvia:
    "Todo lo que habla de lluvia sobre este tramo, junto: el pronóstico clasificado con el umbral del SMN, la alerta que el SMN publicó y cualquier parte de agua sobre la calzada. Se toma la lectura más alta, no la suma: son el mismo fenómeno.",
  viento:
    "Viento sostenido o ráfaga sobre el tramo, del pronóstico, de la alerta del SMN o de un parte. Se toma la lectura más alta: son el mismo fenómeno.",
  nieve:
    "Nevada sobre el tramo. El SMN puede publicar varias alertas del mismo episodio —dos zonas que solapan, dos días seguidos— y además nosotros clasificamos el pronóstico contra sus umbrales. Es una sola nevada: se toma la lectura más alta.",
  visibilidad:
    "Visibilidad reducida. La medición viene de una estación de superficie del SMN, no de un modelo: es de las pocas cosas que el sistema OBSERVA en vez de pronosticar.",
  crecida:
    "Crecida del río en el cruce. Puede venir del pronóstico de caudal (GloFAS) o de la medición de una estación aguas arriba; ninguna de las dos afirma que la ruta se corte.",
  fuego:
    "Fuego cerca del tramo: el índice de peligro que publica el organismo, un foco detectado por satélite, o un incendio reportado. Lo que corta la ruta no es el fuego sino el humo, y eso sólo lo confirma una estación de superficie que declare humo o polvo — no alcanza con que la visibilidad esté baja, porque en invierno la baja la niebla.",
  bloqueo:
    "Hechos reportados que impiden o limitan el paso: cortes, obras, accidentes, demoras de frontera. Son partes de fuentes en el terreno, no inferencias meteorológicas.",
  conflicto:
    "Manifestaciones y medidas de fuerza reportadas o anunciadas sobre el tramo.",
};

/** Los fenómenos de origen hídrico llevan la advertencia propia de la fuente. */
export function esGrupoHidrico(clave: string) {
  return clave === "crecida";
}

/**
 * Etiqueta de una clave del desglose. Las claves que NO son fenómenos —tasa
 * base histórica, cierre confirmado, alerta de temperatura extrema— siguen
 * entrando por su nombre de señal, porque eso es lo que son: aportes que no
 * describen ningún fenómeno y por eso el motor los deja combinar aparte.
 */
export function etiquetaGrupo(clave: string) {
  return ETIQUETAS_FENOMENO[clave] ?? etiquetaSenal(clave);
}

export function glosaGrupo(clave: string) {
  return GLOSAS_FENOMENO[clave] ?? glosaSenal(clave);
}

const ETIQUETAS_ROL: Record<string, string> = {
  pronostico: "pronóstico",
  observacion: "observación",
  reporte: "reporte en el terreno",
};

export function etiquetaRol(rol: string) {
  return ETIQUETAS_ROL[rol] ?? rol;
}

// ---------------------------------------------------------------------------
// COBERTURA fenómeno × rol — "qué ojo tiene cada fenómeno"
// ---------------------------------------------------------------------------
//
// De qué fuente sale cada señal, para poder decir de qué está armada cada
// celda del tablero de `/cobertura`. Tiene que coincidir EXACTO con el
// homónimo `FUENTE_POR_SENAL` de `ingest/core/probabilidad.py`: si alguno de
// los dos cambia sin el otro, la pantalla miente sobre quién mira qué.
//
// Las señales `evento_*` no están acá a propósito: su fuente viaja en
// `detalle.fuentes` de `amenaza_evidencia` (columna `fuentes_evento` de la
// consulta), no es fija por señal.
export const FUENTE_POR_SENAL: Record<string, string> = {
  clima_lluvia: "open-meteo",
  clima_rafaga: "open-meteo",
  clima_nieve: "open-meteo",
  clima_visibilidad: "smn-tiepre",
  viento_observado: "smn-tiepre",
  lluvia_observada: "ina-pluviometro",
  alerta_smn: "smn_alertas",
  rio: "ana",
  rio_umbral: "ina",
  prior_crecida: "ina",
  caudal: "glofas",
  // Apagada por defecto (`rio_pronostico.habilitada` en el YAML). La clave va
  // igual: el mapa de Python ya la tiene, y las dos mitades tienen que
  // coincidir EXACTO aunque la señal no emita nada todavía.
  rio_pronostico: "ina",
  indice_fuego: "snmf",
  foco_calor: "viirs-firms",
};

// ---------------------------------------------------------------------------
// PROCEDENCIA: de qué está hecho el número
// ---------------------------------------------------------------------------
//
// El motor emite un 0,42 y hasta hoy la pantalla no decía de qué estaba hecho.
// Ese 0,42 puede venir de un umbral oficial del SMN calibrado contra impacto
// real (sólo Patagonia), de un umbral oficial que es percentil climatológico
// (todo el resto del país), del nivel de alerta oficial de una estación del
// INA, o de un peso elegido a ojo que el propio YAML declara sin calibrar. Los
// cuatro salían iguales, y un naranja del NEA y uno de Chubut no son la misma
// afirmación: el primero dice «llovió más que casi nunca», el segundo dice
// «hubo consecuencias».
//
// ⚠️ REGLA DE PANTALLA: esto NO puede tapar el número. El estado de calibración
// es un sello chico y monocromo al lado del fenómeno, nunca un cartel al lado
// de la probabilidad. Quien mira una alerta quiere saber cuánto y dónde; de qué
// está hecha es la segunda pregunta, y tiene que estar ahí cuando se la hace.
//
// ⚠️ SON DOS EJES Y ESTE VOCABULARIO DESCRIBE UNO: el UMBRAL, o sea quién puso
// el corte. El otro —quién tradujo ese nivel a probabilidad— hoy es siempre
// nuestro y siempre sin calibrar, y por eso `notaPeso()` va una sola vez al pie
// en vez de repetirse en cada sello: ninguna señal está calibrada de punta a
// punta, ni siquiera la más oficial.

/** Vocabulario cerrado, el mismo de `procedencia.vocabulario` y del CHECK. */
export const CALIBRACIONES = [
  "umbral_oficial_calibrado_impacto",
  "umbral_oficial_climatologico",
  "umbral_oficial_operativo",
  "umbral_oficial_sin_base_declarada",
  "afirmacion_de_autoridad",
  "juicio_propio_sin_calibrar",
  "no_declarada",
] as const;

export type Calibracion = (typeof CALIBRACIONES)[number];

type FichaCalibracion = {
  /** Lo que entra en el sello. Corto a propósito: es un chip, no una frase. */
  sello: string;
  /** Lo que aparece al pasar el mouse. Acá sí se explica. */
  glosa: string;
  /** ¿El corte lo puso un organismo? Es el eje del conteo por composición. */
  oficial: boolean;
  clases: string;
};

const FICHAS: Record<Calibracion, FichaCalibracion> = {
  umbral_oficial_calibrado_impacto: {
    sello: "umbral oficial · calibrado",
    glosa:
      "El corte lo publica el organismo Y salió de comparar eventos pasados contra datos de impacto real. Es el único escalón que afirma «esto rompe cosas». Hoy lo alcanza una sola cosa en todo el sistema: los umbrales de lluvia patagónicos del SMN (Anaya y otros, 2020).",
    oficial: true,
    clases: "border-emerald-300 bg-emerald-50 text-emerald-900",
  },
  umbral_oficial_climatologico: {
    sello: "umbral oficial · climatología",
    glosa:
      "El corte lo publica el organismo, pero es percentil climatológico: dice «esto es raro acá», no «esto rompe cosas acá». Seis de las ocho regiones de lluvia del SMN. No se puede comparar con un umbral calibrado contra impacto como si fueran la misma escala.",
    oficial: true,
    clases: "border-sky-300 bg-sky-50 text-sky-900",
  },
  umbral_oficial_operativo: {
    sello: "umbral oficial · operativo",
    glosa:
      "El corte lo publica el organismo y lo usa para declarar una emergencia suya, sin publicar de dónde lo sacó. Es oficial y accionable, pero no está validado contra impacto vial: el nivel de evacuación del INA es el de la población ribereña, no el de la calzada.",
    oficial: true,
    clases: "border-sky-300 bg-sky-50 text-sky-900",
  },
  umbral_oficial_sin_base_declarada: {
    sello: "umbral oficial · sin base declarada",
    glosa:
      "El corte lo publica el organismo y el organismo no dice de dónde salió. Se informa así en vez de suponerlo: inventar la procedencia sería peor que no tenerla. Viento y nieve del SMN, y el color de un alerta ya emitido.",
    oficial: true,
    clases: "border-sky-300 bg-sky-50 text-sky-900",
  },
  afirmacion_de_autoridad: {
    sello: "afirmado por la autoridad",
    glosa:
      "No hay umbral ni peso: una fuente con potestad sobre la calzada afirma el hecho. El 1,00 del cierre confirmado no es una inferencia calibrada, es una definición.",
    oficial: true,
    clases: "border-emerald-300 bg-emerald-50 text-emerald-900",
  },
  juicio_propio_sin_calibrar: {
    sello: "criterio propio · sin calibrar",
    glosa:
      "Ningún organismo puso ningún corte en esta cadena: el número es nuestro de punta a punta, elegido por criterio operativo y nunca ajustado contra verdad de campo.",
    oficial: false,
    clases: "border-amber-300 bg-amber-50 text-amber-900",
  },
  no_declarada: {
    sello: "origen sin declarar",
    glosa:
      "Esta señal no declaró de qué está hecha. No significa «calibrada» ni «propia»: significa que nadie lo dijo. Es el valor por defecto a propósito, para que olvidarse sea visible.",
    oficial: false,
    clases: "border-red-300 bg-red-50 text-red-900",
  },
};

const CALIBRACION_POR_DEFECTO: Calibracion = "no_declarada";

export function esCalibracion(v: unknown): v is Calibracion {
  return typeof v === "string" && (CALIBRACIONES as readonly string[]).includes(v);
}

export function fichaCalibracion(clase: string) {
  return FICHAS[esCalibracion(clase) ? clase : CALIBRACION_POR_DEFECTO];
}

export type ProcedenciaGrupo = {
  /** La del aporte que sostiene el número de este fenómeno. */
  dominante: Calibracion;
  /** Todas las presentes: dentro de un fenómeno pueden convivir clases distintas. */
  clases: Calibracion[];
  organismos: string[];
};

/** Lee la procedencia de un grupo del jsonb, sin confiar en su forma. */
export function leerProcedencia(crudo: unknown): ProcedenciaGrupo {
  const o =
    typeof crudo === "object" && crudo !== null
      ? (crudo as Record<string, unknown>)
      : {};
  const clases = Array.isArray(o.clases)
    ? o.clases.filter(esCalibracion)
    : [];
  return {
    // Sin dato NO se asume calibrada: se asume que nadie lo dijo.
    dominante: esCalibracion(o.dominante) ? o.dominante : CALIBRACION_POR_DEFECTO,
    clases: clases.length > 0 ? clases : [CALIBRACION_POR_DEFECTO],
    organismos: Array.isArray(o.organismos)
      ? o.organismos.filter((x): x is string => typeof x === "string")
      : [],
  };
}

export const COMPOSICIONES = [
  "con_senal_sin_declarar",
  "solo_origen_oficial",
  "mixta",
  "solo_juicio_propio",
] as const;

export type Composicion = (typeof COMPOSICIONES)[number];

const FICHAS_COMPOSICION: Record<Composicion, { titulo: string; glosa: string }> = {
  con_senal_sin_declarar: {
    titulo: "Alguna señal no declara su origen",
    glosa:
      "Una amenaza con un hueco no se puede describir por lo que sí declaró, así que la composición se degrada entera. Debería ser imposible: si aparece, hay una señal nueva sin procedencia.",
  },
  solo_origen_oficial: {
    titulo: "Se apoya sólo en cortes de organismos",
    glosa:
      "Todos los umbrales que decidieron los niveles los publicó un organismo (SMN, INA, SNMF) o el hecho lo afirma una autoridad vial. Aun así, la traducción de esos niveles a probabilidad es nuestra y no está calibrada.",
  },
  mixta: {
    titulo: "Mezcla umbrales oficiales con criterio propio",
    glosa:
      "Convive al menos un corte de organismo con al menos una señal que es nuestra de punta a punta. El número final no se puede atribuir a ninguno de los dos por separado.",
  },
  solo_juicio_propio: {
    titulo: "Es criterio propio, sin calibrar",
    glosa:
      "Ningún organismo puso ningún corte detrás de este número: sale enteramente de pesos elegidos por criterio operativo y nunca ajustados contra verdad de campo.",
  },
};

/**
 * De qué está hecha la amenaza entera, derivada de sus grupos.
 *
 * Se calcula acá y no se lee de una columna a propósito: el desglose ya viaja
 * en `amenazas.senales` y así la pantalla no depende de que la consulta
 * agregue una columna más. La regla es la misma que la del motor —lo sin
 * declarar gana, y alcanza un peso propio para que deje de ser sólo oficial—,
 * que es la lectura conservadora.
 */
export function composicionDeGrupos(
  desglose: Record<string, GrupoSenal>,
): { composicion: Composicion; clases: Calibracion[] } {
  const clases = [
    ...new Set(Object.values(desglose).flatMap((g) => g.procedencia.clases)),
  ].sort();
  if (clases.length === 0) {
    return { composicion: "con_senal_sin_declarar", clases: [] };
  }
  const sinDeclarar = clases.includes("no_declarada");
  const oficiales = clases.filter((c) => FICHAS[c].oficial);
  const propias = clases.filter((c) => c === "juicio_propio_sin_calibrar");
  const composicion: Composicion = sinDeclarar
    ? "con_senal_sin_declarar"
    : oficiales.length > 0 && propias.length === 0
      ? "solo_origen_oficial"
      : propias.length > 0 && oficiales.length === 0
        ? "solo_juicio_propio"
        : "mixta";
  return { composicion, clases };
}

export function fichaComposicion(c: Composicion) {
  return FICHAS_COMPOSICION[c];
}

/**
 * El segundo eje, dicho una sola vez. Va al pie y no en cada sello porque es
 * igual para todas: repetirlo en cada fenómeno lo volvería ruido y dejaría de
 * leerse justo donde importa.
 */
export function notaPeso() {
  return "Los porcentajes se basan en pesos del modelo. Falta calibrarlos con observaciones de campo.";
}

// ---------------------------------------------------------------------------
// MODULADORES — puente, precipitación antecedente, humo observado
// ---------------------------------------------------------------------------
//
// Capa que multiplica el aporte de un fenómeno y deja rastro de POR QUÉ, en
// vez de mezclarse en el número sin dejar huella. Cada modulador es un factor
// (aplicado o no, con motivo) y el grupo guarda además el aporte SIN modular
// para que se pueda ver el antes y el después, no sólo el resultado.

/** Un modulador del jsonb: campos fijos + detalle libre (percentil, estación, etc). */
export type Modulador = {
  modulador: string;
  fenomeno: string;
  factor: number;
  aplicado: boolean;
  motivo: string | null;
  tope_conjunto?: number | null;
  confirmacion?: { event_id: number; observation_id: number; fuente: string; tipo: string };
  [detalle: string]: unknown;
};

function parseModulador(v: unknown): Modulador | null {
  if (typeof v !== "object" || v === null) return null;
  const m = v as Record<string, unknown>;
  if (
    typeof m.modulador !== "string" ||
    typeof m.fenomeno !== "string" ||
    typeof m.factor !== "number"
  ) {
    return null;
  }
  const c = m.confirmacion as Record<string, unknown> | null;
  const confirmacion = c && typeof c.event_id === "number" && typeof c.observation_id === "number"
    && typeof c.fuente === "string" && typeof c.tipo === "string"
    ? { event_id: c.event_id, observation_id: c.observation_id, fuente: c.fuente, tipo: c.tipo }
    : undefined;
  return {
    ...m,
    confirmacion,
    modulador: m.modulador,
    fenomeno: m.fenomeno,
    factor: m.factor,
    aplicado: m.aplicado === true,
    motivo: typeof m.motivo === "string" ? m.motivo : null,
    tope_conjunto: typeof m.tope_conjunto === "number" ? m.tope_conjunto : null,
  };
}

/** Lo que midió una estación que NO confirma el fenómeno pronosticado (nivel verde). */
export type ObservacionNegativa = {
  senal: string;
  nivel: string;
  estacion: string;
  distancia_km: number;
  medido_en: string | null;
  horas_desde_medicion: number;
  magnitud: number | null;
  confirma: false;
};

function parseObservacionNegativa(v: unknown): ObservacionNegativa | null {
  if (typeof v !== "object" || v === null) return null;
  const o = v as Record<string, unknown>;
  if (typeof o.senal !== "string" || typeof o.nivel !== "string") return null;
  return {
    senal: o.senal,
    nivel: o.nivel,
    estacion: typeof o.estacion === "string" ? o.estacion : "estación sin nombre",
    distancia_km: typeof o.distancia_km === "number" ? o.distancia_km : 0,
    medido_en: typeof o.medido_en === "string" ? o.medido_en : null,
    horas_desde_medicion:
      typeof o.horas_desde_medicion === "number" ? o.horas_desde_medicion : 0,
    magnitud: typeof o.magnitud === "number" ? o.magnitud : null,
    confirma: false,
  };
}

const ETIQUETAS_MODULADOR: Record<string, string> = {
  puente: "puente con límite de peso en el tramo",
  precipitacion_antecedente: "precipitación antecedente (CONAE)",
  humo_observado: "humo/polvo observado (SMN)",
};

/** Etiqueta corta de un modulador por su clave. */
export function etiquetaModulador(nombre: string) {
  return ETIQUETAS_MODULADOR[nombre] ?? nombre.replace(/_/g, " ");
}

/**
 * Detalle libre relevante de un modulador, si lo trae (percentil, estación,
 * atraso...). `precipitacion_antecedente` guarda el percentil en `valor` con
 * `variable: "api_percentil"`, no en un campo `percentil` aparte.
 */
function detalleModulador(m: Modulador): string | null {
  if (
    typeof m.variable === "string" &&
    m.variable.includes("percentil") &&
    typeof m.valor === "number"
  ) {
    return `percentil ${Math.round(m.valor)}`;
  }
  if (typeof m.percentil === "number") return `percentil ${Math.round(m.percentil)}`;
  if (typeof m.mecanismo === "string") return m.mecanismo;
  if (typeof m.estacion === "string" && typeof m.distancia_km === "number") {
    return `${m.estacion}, ${formatearNumero(m.distancia_km, 1)} km`;
  }
  if (typeof m.dias_atraso === "number") return `${m.dias_atraso} días de atraso`;
  return null;
}

/**
 * La frase de un modulador: "×1,15 precipitación antecedente (percentil 82)"
 * o, si no se aplicó, "no aplicado: <motivo>".
 */
export function fraseModulador(m: Modulador): string {
  const etiqueta = etiquetaModulador(m.modulador);
  if (!m.aplicado && m.modulador === "puente" && m.motivo === "confirmado_por_autoridad") {
    const c = m.confirmacion;
    return c
      ? `Sin atenuación por puente. ${c.fuente.replace(/_/g, " ")} informó ${c.tipo.replace(/_/g, " ")}`
      : "Sin atenuación por puente. El cálculo anterior no identifica el parte que lo confirmó.";
  }
  if (!m.aplicado) {
    const motivo = m.motivo ? m.motivo.replace(/_/g, " ") : "condición no cumplida";
    return `no aplicado: ${motivo}`;
  }
  const factorTexto = `×${m.factor.toLocaleString("es-AR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
  const detalle = detalleModulador(m);
  return detalle ? `${factorTexto} ${etiqueta} (${detalle})` : `${factorTexto} ${etiqueta}`;
}

/** Un grupo del jsonb `amenazas.senales`, ya indexado por fenómeno. */
export type GrupoSenal = {
  clave: string;
  fenomeno: string | null;
  aporte: number | null;
  base: number | null;
  roles: string[];
  senales: string[];
  corroborada: boolean;
  corroborable: boolean;
  factor_corroboracion: number | null;
  motivo: string | null;
  nivel: string | null;
  veces: number | null;
  /** De qué está hecho este fenómeno (ver el bloque de PROCEDENCIA más arriba). */
  procedencia: ProcedenciaGrupo;
  /** Moduladores que multiplicaron este fenómeno (puente, precipitación antecedente, humo). */
  moduladores: Modulador[];
  factor_modulacion: number | null;
  aporte_sin_modular: number | null;
  tope_modulacion: number | null;
  topeado_por_modulacion: boolean;
  escalado_por_tope_conjunto: number | null;
  /** Estación que midió y NO confirmó el fenómeno (segundo ojo negativo). */
  observacion_negativa: ObservacionNegativa | null;
};

/** Lee `amenazas.senales` sin confiar en su forma: es jsonb libre. */
export function leerDesglose(crudo: unknown): Record<string, GrupoSenal> {
  const salida: Record<string, GrupoSenal> = {};
  if (typeof crudo !== "object" || crudo === null) return salida;
  for (const [clave, valor] of Object.entries(crudo as Record<string, unknown>)) {
    const o =
      typeof valor === "object" && valor !== null
        ? (valor as Record<string, unknown>)
        : {};
    const textos = (v: unknown) =>
      Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
    salida[clave] = {
      clave,
      fenomeno: typeof o.fenomeno === "string" ? o.fenomeno : null,
      aporte: typeof o.aporte === "number" ? o.aporte : null,
      base: typeof o.base === "number" ? o.base : null,
      roles: textos(o.roles),
      senales: textos(o.senales),
      corroborada: o.corroborada === true,
      corroborable: o.corroborable === true,
      factor_corroboracion:
        typeof o.factor_corroboracion === "number" ? o.factor_corroboracion : null,
      motivo: typeof o.motivo === "string" ? o.motivo : null,
      nivel: typeof o.nivel === "string" ? o.nivel : null,
      veces: typeof o.veces === "number" ? o.veces : null,
      procedencia: leerProcedencia(o.procedencia),
      moduladores: Array.isArray(o.moduladores)
        ? o.moduladores.map(parseModulador).filter((m): m is Modulador => m !== null)
        : [],
      factor_modulacion:
        typeof o.factor_modulacion === "number" ? o.factor_modulacion : null,
      aporte_sin_modular:
        typeof o.aporte_sin_modular === "number" ? o.aporte_sin_modular : null,
      tope_modulacion: typeof o.tope_modulacion === "number" ? o.tope_modulacion : null,
      topeado_por_modulacion: o.topeado_por_modulacion === true,
      escalado_por_tope_conjunto:
        typeof o.escalado_por_tope_conjunto === "number"
          ? o.escalado_por_tope_conjunto
          : null,
      observacion_negativa: parseObservacionNegativa(o.observacion_negativa),
    };
  }
  return salida;
}

// ---------------------------------------------------------------------------
// COBERTURA DEGRADADA (migración 072)
// ---------------------------------------------------------------------------
// Vive en `amenazas.procedencia->cobertura` y responde una pregunta que la
// pantalla no podía hacerse: ¿este número se calculó mirando, o mirando para
// otro lado? Una fuente que lleva más ciclos de atraso que el tope está ciega,
// y sus señales callan igual que si no pasara nada.
//
// ⚠️ NO ES UN ESTADO PEOR. La amenaza marcada tiene exactamente el mismo estado
// y la misma probabilidad que tendría sin la marca: el motor declara el hueco,
// no lo castiga. La pantalla tiene que decirlo con esa misma voz, la de la
// observación negativa y la del modulador no aplicado: información sobre lo que
// no se pudo ver, no una alarma que compita con el número.

/** Una fuente que alimenta la amenaza y lleva demasiados ciclos sin correr. */
export type FuenteCiega = {
  clave: string;
  motivo: string | null;
  atraso_ciclos: number | null;
  atraso_ciclos_ok?: number | null;
  frecuencia_minutos: number | null;
  senales: string[];
  fenomenos: string[];
};

export type CoberturaAmenaza = {
  degradada: boolean;
  tope_ciclos: number | null;
  /** Todas las fuentes detrás de las señales, atrasadas o no: el denominador. */
  fuentes_evaluadas: string[];
  fuentes: FuenteCiega[];
};

/** Lee `amenazas.procedencia->cobertura` sin confiar en su forma. */
export function leerCobertura(crudo: unknown): CoberturaAmenaza | null {
  if (typeof crudo !== "object" || crudo === null) return null;
  const raiz = (crudo as Record<string, unknown>).cobertura;
  if (typeof raiz !== "object" || raiz === null) return null;
  const o = raiz as Record<string, unknown>;
  const textos = (v: unknown) =>
    Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  const fuentes = Array.isArray(o.fuentes) ? o.fuentes : [];
  return {
    degradada: o.degradada === true,
    tope_ciclos: typeof o.tope_ciclos === "number" ? o.tope_ciclos : null,
    fuentes_evaluadas: textos(o.fuentes_evaluadas),
    fuentes: fuentes
      .map((f): FuenteCiega | null => {
        if (typeof f !== "object" || f === null) return null;
        const x = f as Record<string, unknown>;
        if (typeof x.clave !== "string") return null;
        return {
          clave: x.clave,
          motivo: typeof x.motivo === "string" ? x.motivo : null,
          atraso_ciclos: typeof x.atraso_ciclos === "number" ? x.atraso_ciclos : null,
          atraso_ciclos_ok: typeof x.atraso_ciclos_ok === "number" ? x.atraso_ciclos_ok : null,
          frecuencia_minutos:
            typeof x.frecuencia_minutos === "number" ? x.frecuencia_minutos : null,
          senales: textos(x.senales),
          fenomenos: textos(x.fenomenos),
        };
      })
      .filter((f): f is FuenteCiega => f !== null),
  };
}

/** "hace 4,2 ciclos (cada 30 min)" / "nunca corrió". */
export function fraseFuenteCiega(f: FuenteCiega): string {
  const cada =
    f.frecuencia_minutos !== null ? ` (debería correr cada ${f.frecuencia_minutos} min)` : "";
  if (f.motivo === "interrumpida") return "la última descarga se interrumpió";
  if (f.motivo === "entrega_parcial") return "la última entrega fue parcial";
  if (f.motivo === "serie_incompleta") return "faltaron mediciones en la última entrega";
  if (f.motivo === "nunca_ok") return `sin entregas completas${cada}`;
  if (f.motivo === "sin_corridas") return `nunca corrió${cada}`;
  if (f.atraso_ciclos_ok != null) {
    return `${formatearNumero(f.atraso_ciclos_ok, 1)} ciclos sin una entrega completa${cada}`;
  }
  if (f.atraso_ciclos === null) return "sin registro de la última entrega";
  return `${formatearNumero(f.atraso_ciclos, 1)} ciclos desde la última ejecución${cada}`;
}

/** Enumeración en castellano: "a, b y c". */
function enumerar(partes: string[]) {
  if (partes.length <= 1) return partes[0] ?? "";
  return `${partes.slice(0, -1).join(", ")} y ${partes.at(-1)}`;
}

/**
 * La frase que decide si la alerta se cree o se ignora.
 *
 * Tres cosas distintas y las tres se dicen tal cual son:
 *   a) más de un rol independiente lo vio → está corroborada, y se dice quién;
 *   b) es un pronóstico que ya debería estar pasando y nadie lo confirma → el
 *      motor le bajó el peso, y la pantalla dice por qué;
 *   c) un solo rol, sin nada que confirmar todavía → no se finge corroboración.
 */
export function fraseCorroboracion(g: GrupoSenal): string {
  if (g.corroborada) {
    return `corroborada por ${enumerar(g.roles.map(etiquetaRol))}`;
  }
  if (g.motivo === "pronostico_en_curso_sin_respaldo") {
    return "pronóstico sin respaldo: el fenómeno ya debería estar ocurriendo y ninguna observación ni parte lo confirma";
  }
  if (g.motivo === "pronostico_todavia_no_empezado") {
    return "pronóstico: todavía no empezó, no hay nada que confirmar";
  }
  if (g.motivo === "sin_fenomeno") {
    return "no describe un fenómeno: cuenta como evidencia aparte";
  }
  const rol = g.roles[0];
  return rol ? `una sola mirada: ${etiquetaRol(rol)}` : "sin rol declarado";
}

/** Cuántas señales distintas sostienen el grupo, para decir si se colapsó algo. */
export function frasePlural(g: GrupoSenal): string | null {
  if ((g.veces ?? 0) <= 1) return null;
  return `${g.veces} lecturas del mismo fenómeno — se toma la más alta, no se suman`;
}

/**
 * Agrupación de amenazas para que la pantalla sea legible.
 *
 * POR QUÉ AGRUPAR: `red_vial` está partida en tramos fijos de 10 km, así que un
 * corte de 400 km de la RN40 son 40 filas idénticas. Una lista plana de 3.500
 * filas no es un tablero, es un volcado. Se juntan los tramos CONTIGUOS que
 * están en el mismo estado y con el mismo origen (forzado por cierre o no), que
 * es exactamente lo que un humano leería como "un problema".
 *
 * Lo que NO se hace: mezclar estados distintos en un grupo. Un tramo crítico y
 * uno informativo pegados no son "un tramo con probabilidad promedio": son dos
 * cosas y se muestran como dos.
 */
export type GrupoAmenaza = {
  clave: string;
  ruta: string;
  km_desde: number;
  km_hasta: number;
  estado: string;
  forzada_por_cierre: boolean;
  tramos: FilaAmenaza[];
  probabilidad_max: number;
  probabilidad_min: number;
  senales: string[];
  /** El inicio de racha más antiguo del grupo: "desde cuándo pasa esto". */
  estado_desde: Date;
  provincias: string[];
  /**
   * Cuántos tramos del grupo se calcularon con alguna fuente CIEGA
   * (`amenazas.cobertura_degradada`, migración 072). Se cuenta y no se colapsa a
   * un booleano: "3 de 20 tramos a ciegas" y "20 de 20" son dos afirmaciones muy
   * distintas sobre el mismo grupo, y un booleano las haría indistinguibles.
   *
   * Sólo se puede mostrar en el listado desde la migración 083: hasta entonces
   * `amenazas_vigentes` no exponía la columna y había que abrir cada amenaza de a
   * una para saberlo.
   */
  tramos_cobertura_degradada: number;
  // -------------------------------------------------------------------
  // RIESGO. `null` = ningún tramo del grupo tiene dato de tránsito.
  // -------------------------------------------------------------------
  // Se toma el MÁXIMO del grupo y no el promedio: el grupo es "un problema"
  // (RN9 km 100–260) y lo que lo prioriza es su tramo más expuesto, no la media
  // con los tramos rurales del medio. Promediar escondería justamente el punto
  // por el que hay que empezar.
  riesgo_max: number | null;
  mayorProbabilidad: FilaAmenaza;
  mayorRiesgo: FilaAmenaza | null;
  /** Cuántos tramos del grupo NO tienen dato de tránsito. Se muestra. */
  tramos_sin_exposicion: number;
};

function conMayorRiesgo(actual: FilaAmenaza | null, otra: FilaAmenaza) {
  return otra.riesgo !== null && (actual?.riesgo == null || otra.riesgo > actual.riesgo) ? otra : actual;
}

/** Tolerancia al comparar kilómetros (los tramos vienen de `numeric`). */
const EPSILON_KM = 0.001;

function ambitoVial(fila: FilaAmenaza) {
  const provincial = /^RP/i.test(fila.ruta) || fila.jurisdiccion?.toLowerCase() === "provincial";
  const zona = provincial || !fila.km_oficial ? (fila.provincia?.trim().toLowerCase() || fila.tramo_id) : "";
  return [fila.ruta, fila.jurisdiccion, zona, fila.km_oficial, fila.ventana_horas].join("|");
}

export function agruparAmenazas(filas: FilaAmenaza[]): GrupoAmenaza[] {
  const ordenadas = [...filas].sort(
    (a, b) => ambitoVial(a).localeCompare(ambitoVial(b)) || a.km_desde - b.km_desde || a.tramo_id - b.tramo_id,
  );

  const grupos: GrupoAmenaza[] = [];
  for (const f of ordenadas) {
    const ultimo = grupos.at(-1);
    const continua =
      ultimo !== undefined &&
      ambitoVial(ultimo.tramos[0]) === ambitoVial(f) &&
      ultimo.estado === f.estado &&
      ultimo.forzada_por_cierre === f.forzada_por_cierre &&
      f.km_desde <= ultimo.km_hasta + EPSILON_KM;

    if (continua) {
      ultimo.km_hasta = Math.max(ultimo.km_hasta, f.km_hasta);
      ultimo.tramos.push(f);
      if (f.probabilidad > ultimo.probabilidad_max) {
        ultimo.probabilidad_max = f.probabilidad;
        ultimo.mayorProbabilidad = f;
      }
      ultimo.probabilidad_min = Math.min(ultimo.probabilidad_min, f.probabilidad);
      for (const s of f.senales) {
        if (!ultimo.senales.includes(s)) ultimo.senales.push(s);
      }
      if (f.provincia && !ultimo.provincias.includes(f.provincia)) {
        ultimo.provincias.push(f.provincia);
      }
      if (new Date(f.estado_desde) < new Date(ultimo.estado_desde)) {
        ultimo.estado_desde = f.estado_desde;
      }
      ultimo.mayorRiesgo = conMayorRiesgo(ultimo.mayorRiesgo, f);
      ultimo.riesgo_max = ultimo.mayorRiesgo?.riesgo ?? null;
      if (f.exposicion === null) ultimo.tramos_sin_exposicion += 1;
      if (f.cobertura_degradada) ultimo.tramos_cobertura_degradada += 1;
      continue;
    }

    grupos.push({
      clave: `${ambitoVial(f)}-${f.km_desde}-${f.estado}-${f.forzada_por_cierre}`,
      ruta: f.ruta,
      km_desde: f.km_desde,
      km_hasta: f.km_hasta,
      estado: f.estado,
      forzada_por_cierre: f.forzada_por_cierre,
      tramos: [f],
      probabilidad_max: f.probabilidad,
      probabilidad_min: f.probabilidad,
      senales: [...f.senales],
      estado_desde: f.estado_desde,
      provincias: f.provincia ? [f.provincia] : [],
      tramos_cobertura_degradada: f.cobertura_degradada ? 1 : 0,
      riesgo_max: f.riesgo,
      mayorProbabilidad: f,
      mayorRiesgo: f.riesgo !== null ? f : null,
      tramos_sin_exposicion: f.exposicion === null ? 1 : 0,
    });
  }

  for (const g of grupos) g.senales.sort();
  return grupos.sort(ordenarPorGravedad);
}

/** Peor primero: estado, después cierre confirmado, después probabilidad. */
export function ordenarPorGravedad(a: GrupoAmenaza, b: GrupoAmenaza) {
  return (
    gravedadAmenaza(b.estado) - gravedadAmenaza(a.estado) ||
    Number(b.forzada_por_cierre) - Number(a.forzada_por_cierre) ||
    b.probabilidad_max - a.probabilidad_max ||
    a.ruta.localeCompare(b.ruta) ||
    a.km_desde - b.km_desde
  );
}

// ---------------------------------------------------------------------------
// ORDEN POR RIESGO — y por qué NO se mezcla con el orden por probabilidad
// ---------------------------------------------------------------------------
//
// `Riesgo = Amenaza × Exposición × Vulnerabilidad` (doctrina OMM, WMO-No. 1150).
// El motor calculaba sólo la amenaza, así que 26 tramos cerrados con
// probabilidad 1,00 eran 26 problemas indistinguibles.
//
// La regla de la pantalla, y no admite atajos:
//
//   * el ESTADO (Informativo/Atención/Alerta/Crítico) sigue saliendo SOLO de la
//     probabilidad, que es la única magnitud verificable contra la realidad;
//   * el ORDEN sale del riesgo;
//   * un tramo SIN dato de tránsito no tiene riesgo, y eso NO es riesgo cero.
//
// Ese último punto es el que obliga a partir la lista en dos en vez de ordenar
// todo junto con un `?? 0`. Con `?? 0`, los 16.946 tramos sin TMDA —toda la red
// provincial— se hundirían al fondo con una prioridad que nadie midió. Y con
// `?? Infinity` pasaría lo contrario. La única salida honesta es no mezclar los
// dos criterios en la misma columna: dos bloques, cada uno con SU criterio
// escrito arriba.

export function tieneRiesgo(g: GrupoAmenaza) {
  return g.riesgo_max !== null;
}

/** Mayor riesgo primero. Sólo se aplica a grupos que TIENEN riesgo. */
export function ordenarPorRiesgo(a: GrupoAmenaza, b: GrupoAmenaza) {
  return (
    (b.riesgo_max ?? 0) - (a.riesgo_max ?? 0) ||
    b.probabilidad_max - a.probabilidad_max ||
    a.ruta.localeCompare(b.ruta) ||
    a.km_desde - b.km_desde
  );
}

export type ListaPriorizada = {
  /** Con dato de tránsito: ordenados por riesgo. */
  priorizados: GrupoAmenaza[];
  /** Sin dato de tránsito: ordenados por probabilidad, y se dice que lo están. */
  sin_exposicion: GrupoAmenaza[];
};

/**
 * Parte los grupos en los dos bloques y ordena cada uno con SU criterio.
 *
 * No es una decisión estética. Ordenar todo junto exigiría inventar un riesgo
 * para los tramos sin TMDA, y cualquier número que se invente ahí es una
 * afirmación sobre 16.946 tramos de los que no sabemos cuánto transita.
 */
export function priorizar(grupos: GrupoAmenaza[]): ListaPriorizada {
  return {
    priorizados: grupos.filter(tieneRiesgo).sort(ordenarPorRiesgo),
    sin_exposicion: grupos.filter((g) => !tieneRiesgo(g)).sort(ordenarPorGravedad),
  };
}

/**
 * El riesgo como texto. Escala propia y deliberadamente DISTINTA de la de la
 * probabilidad: no se formatea como porcentaje porque no es una probabilidad.
 * Un 0,93 de riesgo no significa "93 % de chances" de nada.
 */
export function formatearRiesgo(valor: number | null | undefined) {
  if (valor === null || valor === undefined) return "—";
  return valor.toLocaleString("es-AR", {
    minimumFractionDigits: 3,
    maximumFractionDigits: 3,
  });
}

/** Percentil de tránsito, en palabras y en número. */
export function formatearExposicion(valor: number | null | undefined) {
  if (valor === null || valor === undefined) return "sin dato de tránsito";
  return `percentil ${Math.round(valor * 100)}`;
}

export function formatearTmda(valor: number | null | undefined) {
  if (valor === null || valor === undefined) return "—";
  return `${valor.toLocaleString("es-AR")} veh/día`;
}

/** Resúmenes informativos. El área administrativa siempre queda explícita.
 * Una ruta puede tener tramos sin señal entre el primero y el último.
 * Los máximos de riesgo y probabilidad pueden corresponder a tramos distintos.
 */
export type ResumenRuta = {
  clave: string;
  tramos: FilaAmenaza[];
  sectores: number;
  km_hasta: number;
  mayorProbabilidad: FilaAmenaza;
  mayorRiesgo: FilaAmenaza | null;
  senales: string[];
  parciales: number;
  sinControl: number;
};

export function resumirPorRuta(filas: FilaAmenaza[]): ResumenRuta[] {
  const porRuta = new Map<string, ResumenRuta>();
  const ordenar = new Intl.Collator("es-AR", { numeric: true });
  for (const f of [...filas].sort((a,b) => a.km_desde - b.km_desde || a.tramo_id - b.tramo_id)) {
    const clave = `${ambitoVial(f)}|${f.provincia ?? ""}`;
    let grupo = porRuta.get(clave);
    if (!grupo) {
      grupo = { clave, tramos: [], sectores: 0, km_hasta: f.km_hasta, mayorProbabilidad: f,
        mayorRiesgo: null, senales: [], parciales: 0, sinControl: 0 };
      porRuta.set(clave, grupo);
    }
    if (!grupo.tramos.length || f.km_desde > grupo.km_hasta + EPSILON_KM) grupo.sectores++;
    grupo.tramos.push(f);
    grupo.km_hasta = Math.max(grupo.km_hasta, f.km_hasta);
    if (f.probabilidad > grupo.mayorProbabilidad.probabilidad) grupo.mayorProbabilidad = f;
    grupo.mayorRiesgo = conMayorRiesgo(grupo.mayorRiesgo, f);
    if (f.cobertura_degradada) grupo.parciales++;
    if (f.cobertura_degradada == null) grupo.sinControl++;
    for (const senal of f.senales) {
      if (!grupo.senales.includes(senal)) grupo.senales.push(senal);
    }
  }
  for (const g of porRuta.values()) g.senales.sort();
  return [...porRuta.values()].sort((a,b) =>
    b.mayorProbabilidad.probabilidad - a.mayorProbabilidad.probabilidad ||
    b.tramos.length - a.tramos.length || ordenar.compare(a.clave, b.clave) ||
    a.tramos[0].tramo_id - b.tramos[0].tramo_id);
}

/** Conteo por estado, con los forzados por cierre separados de los calculados. */
export type ConteoAmenazas = {
  total: number;
  forzadas: number;
  critical_calculadas: number;
  warning: number;
  watch: number;
  info: number;
  rutas: number;
};

export function contarAmenazas(filas: FilaAmenaza[]): ConteoAmenazas {
  const c: ConteoAmenazas = {
    total: filas.length,
    forzadas: 0,
    critical_calculadas: 0,
    warning: 0,
    watch: 0,
    info: 0,
    rutas: new Set(filas.map(ambitoVial)).size,
  };
  for (const f of filas) {
    if (f.forzada_por_cierre) c.forzadas += 1;
    else if (f.estado === "CRITICAL") c.critical_calculadas += 1;
    else if (f.estado === "WARNING") c.warning += 1;
    else if (f.estado === "WATCH") c.watch += 1;
    else c.info += 1;
  }
  return c;
}

/**
 * Cuántos tramos aporta cada FENÓMENO. Sirve para decir de qué está hecho el
 * total. Antes contaba señales y eso mentía por partida doble: un tramo con
 * `clima_nieve` y `alerta_smn` figuraba dos veces cuando es una sola nevada.
 */
export function contarPorSenal(filas: FilaAmenaza[]): Array<[string, number]> {
  const conteo = new Map<string, number>();
  for (const f of filas) {
    for (const s of f.senales) conteo.set(s, (conteo.get(s) ?? 0) + 1);
  }
  return [...conteo.entries()].sort((a, b) => b[1] - a[1]);
}
