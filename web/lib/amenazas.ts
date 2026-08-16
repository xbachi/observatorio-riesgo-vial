import type { FilaAmenaza } from "@/lib/consultas";
import { etiquetaSenal, glosaSenal, gravedadAmenaza } from "@/lib/formato";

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
  "bloqueo",
  "conflicto",
] as const;

const ETIQUETAS_FENOMENO: Record<string, string> = {
  lluvia: "Lluvia",
  viento: "Viento",
  nieve: "Nieve",
  visibilidad: "Visibilidad reducida",
  crecida: "Crecida",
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
    };
  }
  return salida;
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
};

/** Tolerancia al comparar kilómetros (los tramos vienen de `numeric`). */
const EPSILON_KM = 0.001;

export function agruparAmenazas(filas: FilaAmenaza[]): GrupoAmenaza[] {
  const ordenadas = [...filas].sort(
    (a, b) => a.ruta.localeCompare(b.ruta) || a.km_desde - b.km_desde,
  );

  const grupos: GrupoAmenaza[] = [];
  for (const f of ordenadas) {
    const ultimo = grupos.at(-1);
    const continua =
      ultimo !== undefined &&
      ultimo.ruta === f.ruta &&
      ultimo.estado === f.estado &&
      ultimo.forzada_por_cierre === f.forzada_por_cierre &&
      f.km_desde <= ultimo.km_hasta + EPSILON_KM;

    if (continua) {
      ultimo.km_hasta = Math.max(ultimo.km_hasta, f.km_hasta);
      ultimo.tramos.push(f);
      ultimo.probabilidad_max = Math.max(ultimo.probabilidad_max, f.probabilidad);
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
      continue;
    }

    grupos.push({
      clave: `${f.ruta}-${f.km_desde}-${f.estado}-${f.forzada_por_cierre}`,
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

/**
 * Resumen por ruta, para la sección INFO. Ahí no interesa el tramo puntual sino
 * "en qué rutas hay ruido de fondo y cuánto", así que se agrupa por ruta entera
 * y se guarda el tramo de mayor probabilidad para poder entrar a ver el detalle.
 */
export type ResumenRuta = {
  ruta: string;
  tramos: number;
  probabilidad_max: number;
  senales: string[];
  provincias: string[];
  /** Id de la amenaza más probable de la ruta: el enlace al detalle. */
  amenaza_id: number;
  km_desde: number;
  km_hasta: number;
};

export function resumirPorRuta(filas: FilaAmenaza[]): ResumenRuta[] {
  const porRuta = new Map<string, ResumenRuta>();
  for (const f of filas) {
    const actual = porRuta.get(f.ruta);
    if (!actual) {
      porRuta.set(f.ruta, {
        ruta: f.ruta,
        tramos: 1,
        probabilidad_max: f.probabilidad,
        senales: [...f.senales],
        provincias: f.provincia ? [f.provincia] : [],
        amenaza_id: f.id,
        km_desde: f.km_desde,
        km_hasta: f.km_hasta,
      });
      continue;
    }
    actual.tramos += 1;
    actual.km_desde = Math.min(actual.km_desde, f.km_desde);
    actual.km_hasta = Math.max(actual.km_hasta, f.km_hasta);
    if (f.probabilidad > actual.probabilidad_max) {
      actual.probabilidad_max = f.probabilidad;
      actual.amenaza_id = f.id;
    }
    for (const s of f.senales) {
      if (!actual.senales.includes(s)) actual.senales.push(s);
    }
    if (f.provincia && !actual.provincias.includes(f.provincia)) {
      actual.provincias.push(f.provincia);
    }
  }

  return [...porRuta.values()]
    .map((r) => ({ ...r, senales: [...r.senales].sort() }))
    .sort(
      (a, b) =>
        b.probabilidad_max - a.probabilidad_max ||
        b.tramos - a.tramos ||
        a.ruta.localeCompare(b.ruta),
    );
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
    rutas: new Set(filas.map((f) => f.ruta)).size,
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
