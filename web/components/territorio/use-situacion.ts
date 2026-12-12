"use client";

import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  CAPAS, FILTROS_INICIALES, type Capa, type CatalogoTerritorial, type FiltrosTerritoriales as Filtros,
  type DatosDeCapa, type Situacion,
} from "@/data/territorio";
import { leerFiltros, parametrosDe } from "@/lib/territorio/filtros";

function formatos() {
  return typeof DecompressionStream === "function" ? "application/gzip, application/json" : "application/json";
}

async function contenido(r: Response) {
  if (!r.ok) throw Error();
  if (r.headers.get("content-type")?.startsWith("application/gzip") && r.body) {
    return new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).json();
  }
  return r.json();
}

export interface Inicio {
  inicial: Situacion | null;
  catalogo: CatalogoTerritorial | null;
  filtrosIniciales: Filtros;
}

function interpretar(parametros: string) {
  const p = new URLSearchParams(parametros);
  const solicitadas = p.get("capas")?.split(",") ?? [];
  const capas = CAPAS.filter((c) => solicitadas.includes(c));
  try {
    if (solicitadas.some((c) => !capas.includes(c as Capa))) throw Error("La capa pedida no existe.");
    return { filtros: leerFiltros(p), capas, problema: "" };
  } catch (error) {
    return { filtros: FILTROS_INICIALES, capas: [], problema: (error as Error).message };
  }
}

function cambiar(f: Filtros, capas: Capa[], guardar = false) {
  const url = new URL(window.location.href);
  const p = parametrosDe(f);
  if (capas.length) p.set("capas", capas.join(","));
  // La ruta de un aviso o el tramo de una estimación se conservan al
  // activar una capa. Un caso distinto empieza con su propia selección.
  if (f.caso && f.caso === url.searchParams.get("caso")) {
    for (const k of ["tramo", "rutaAviso"]) {
      const valor = url.searchParams.get(k);
      if (valor) p.set(k, valor);
    }
  }
  for (const k of ["escenario", "vertical", "dev"]) {
    if (url.searchParams.has(k)) p.set(k, url.searchParams.get(k)!);
  }
  url.search = p.toString();
  if (url.href === window.location.href) return;
  if (guardar) history.pushState(null, "", url);
  else history.replaceState(null, "", url);
}

function clave(f: Filtros) {
  return parametrosDe({ ...f, caso: undefined, pagina: 1 }).toString();
}

/** Una sola instantánea para las dos vistas. Descarta respuestas tardías y
 * permite abrir cualquier caso ya cargado sin pedir de nuevo toda la red. */
export function useSituacion({ inicial, filtrosIniciales, catalogo }: Inicio) {
  const parametros = useSearchParams().toString();
  const { filtros, capas, problema } = useMemo(() => interpretar(parametros), [parametros]);
  const [recarga, refrescar] = useState(0);
  const [ultimo, guardar] = useState({
    datos: inicial, criterios: filtrosIniciales, recarga: 0,
  });
  const [fallo, fallar] = useState<{ consulta: string; recarga: number }>();
  const consulta = parametrosDe(filtros).toString();
  const coincide = clave(filtros) === clave(ultimo.criterios);
  const disponible = coincide && ultimo.datos && (
    (filtros.caso && (filtros.caso === ultimo.criterios.caso ||
      ultimo.datos.casos.some((c) => c.id === filtros.caso))) ||
    (!filtros.caso && (filtros.pagina === ultimo.datos.pagina ||
      (!ultimo.criterios.caso && filtros.pagina === ultimo.criterios.pagina)))
  );
  const datos = disponible && !problema ? ultimo.datos : null;
  const pedir = !problema && (!disponible || recarga !== ultimo.recarga);
  const error = pedir && fallo?.consulta === consulta && fallo.recarga === recarga;
  const actualizar = useCallback(() => refrescar((x) => x + 1), []);

  useEffect(() => {
    if (!pedir) return;
    const c = new AbortController();
    const tiempo = window.setTimeout(() => c.abort("timeout"), 30000);
    consultarTablero(`/api/nucleo/situacion?${consulta}`, { signal: c.signal, headers: { Accept: formatos() }, cache: "no-store" })
      .then(async (r) => {
        const valor: Situacion = await contenido(r);
        if (!valor.corte || !Array.isArray(valor.casos)) throw Error();
        if (!c.signal.aborted) {
          guardar({ datos: valor, criterios: leerFiltros(new URLSearchParams(consulta)), recarga });
          fallar(undefined);
        }
      })
      .catch(() => {
        if (!c.signal.aborted || c.signal.reason === "timeout") fallar({ consulta, recarga });
      }).finally(() => window.clearTimeout(tiempo));
    return () => { c.abort(); window.clearTimeout(tiempo); };
  }, [pedir, consulta, recarga]);

  useEffect(() => {
    // Conserva una respuesta aún legible si se corta la conexión. Un fallo
    // con filtros nuevos nunca presenta los casos de otra región.
    function visible() {
      if (document.visibilityState === "visible") actualizar();
    }
    const intervalo = window.setInterval(visible, 60_000);
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("online", actualizar);
    return () => {
      window.clearInterval(intervalo);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("online", actualizar);
    };
  }, [actualizar]);

  const filtrar = useCallback((cambios: Partial<Filtros>) => {
    const actual = interpretar(location.search);
    cambiar({ ...actual.filtros, pagina: 1, caso: undefined, ...cambios }, actual.capas);
  }, []);
  const seleccionar = useCallback((caso?: string) => {
    const actual = interpretar(location.search);
    cambiar({ ...actual.filtros, caso, pagina: datos?.pagina ?? actual.filtros.pagina },
      actual.capas, !!caso && !actual.filtros.caso);
  }, [datos?.pagina]);
  function alternar(capa: Capa) {
    cambiar(filtros, capas.includes(capa) ? capas.filter((c) => c !== capa) : [...capas, capa]);
  }

  return {
    filtros, datos, capas, catalogo, problema, actualizar, filtrar, seleccionar, alternar,
    error, cargando: pedir && !error, limpiar: () => cambiar(FILTROS_INICIALES, []),
    caso: datos?.casos.find((c) => c.id === filtros.caso),
  };
}
export type Consulta = ReturnType<typeof useSituacion>;

export type ResultadoCapa = { estado: "cargando" | "fallo" } | { estado: "lista"; capa: DatosDeCapa };
export type Lecturas = Partial<Record<Capa, ResultadoCapa>>;

export function useCapas({ capas: visibles, filtros: f, datos }: Consulta): Lecturas {
  // Una zona filtrada siempre conserva su límite aunque se oculte el pronóstico.
  const capas = useMemo(() => f.zona && !visibles.includes("smn") ?
    [...visibles, "smn" as Capa] : visibles, [visibles, f.zona]);
  const [resultados, guardar] = useState<Partial<Record<Capa, { clave: string; valor: ResultadoCapa }>>>({});
  const p = parametrosDe({
    ...FILTROS_INICIALES, ventana: f.ventana, area: f.area, zona: f.zona, provincia: f.provincia,
  });
  if (datos) p.set("corte", datos.corte);
  const consulta = datos ? p.toString() : "";
  const finalizadas = useRef(new Map<Capa, string>());
  const guardadas = useRef(new Map<Capa, { version: string; filas: DatosDeCapa["datos"] }>());
  const activas = capas.join(",");
  useEffect(() => {
    if (!consulta || !activas) return;
    const faltan = (activas.split(",") as Capa[]).filter((k) => finalizadas.current.get(k) !== consulta);
    if (!faltan.length) return;
    const c = new AbortController();
    const limite = window.setTimeout(() => c.abort("timeout"), 45000);
    // Dejar en caché sólo las lecturas del mismo corte. Cambiar una capa
    // nunca debe exponer lecturas pertenecientes a otra vista.
    const actualizar = (k: Capa, valor: ResultadoCapa) => {
      if (!c.signal.aborted || c.signal.reason === "timeout") {
        finalizadas.current.set(k, consulta);
        guardar((a) => ({ ...a, [k]: { clave: consulta, valor } }));
      }
    };
    void Promise.all(faltan.map(async (k) => {
      try {
        const previa = guardadas.current.get(k);
        const r = await consultarTablero(`/api/nucleo/situacion/capas/${k}?${consulta}`, {
          signal: c.signal, headers: { Accept: formatos(), ...(previa ? { "X-Version-Capa": previa.version } : {}) },
        });
        const version = r.headers.get("X-Version-Capa");
        const capa: DatosDeCapa & { sin_cambios?: boolean } = await contenido(r);
        if (capa.corte !== new URLSearchParams(consulta).get("corte") || capa.capa !== k) throw Error();
        if (capa.sin_cambios && previa && version === previa.version) capa.datos = previa.filas;
        if (!Array.isArray(capa.datos)) throw Error();
        if (version && !c.signal.aborted) guardadas.current.set(k, { version, filas: capa.datos });
        actualizar(k, { estado: "lista", capa });
      } catch {
        actualizar(k, { estado: "fallo" });
      }
    })).finally(() => clearTimeout(limite));
    return () => { c.abort(); clearTimeout(limite); };
  }, [consulta, activas]);

  return useMemo(() => Object.fromEntries(capas.map((k) =>
    [k, consulta && resultados[k]?.clave === consulta ? resultados[k]?.valor : { estado: "cargando" }]
  )), [capas, resultados, consulta]);
}
