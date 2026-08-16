import type { FilaAmenaza } from "@/lib/consultas";
import { gravedadAmenaza } from "@/lib/formato";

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

/** Cuántos tramos aporta cada señal. Sirve para decir de qué está hecho el total. */
export function contarPorSenal(filas: FilaAmenaza[]): Array<[string, number]> {
  const conteo = new Map<string, number>();
  for (const f of filas) {
    for (const s of f.senales) conteo.set(s, (conteo.get(s) ?? 0) + 1);
  }
  return [...conteo.entries()].sort((a, b) => b[1] - a[1]);
}
