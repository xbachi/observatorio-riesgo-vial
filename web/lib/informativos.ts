import { createHash } from "node:crypto";
import { resumirPorRuta } from "@/lib/amenazas";
import type { FilaAmenaza } from "@/lib/consultas";
import { idPositivo, normalizarTexto, rutaCanonica } from "@/lib/nucleo/normalizar";

export type ParametrosAmenazas = Record<string, string | string[] | undefined>;
const TAMANO = 20;
const parametro = (p: ParametrosAmenazas, clave: string) => {
  const x = p[clave];
  return typeof x === "string" ? x.trim() : "";
};
const numero = (p: ParametrosAmenazas, clave: string) => idPositivo(parametro(p, clave)) ?? 1;

export function contextoAlertas(p: ParametrosAmenazas) {
  const contexto = new URLSearchParams();
  if (p.alertas === "pendientes" || p.alertas === "historico") contexto.set("alertas", p.alertas);
  if (numero(p, "pagina") > 1) contexto.set("pagina", String(numero(p, "pagina")));
  const aviso = idPositivo(parametro(p, "aviso"));
  if (aviso) contexto.set("aviso", String(aviso));
  return contexto;
}

export function filtrosInfo(p: ParametrosAmenazas) {
  const filtros = new URLSearchParams({ informativas: "1" });
  for (const k of ["rutaInfo", "provinciaInfo", "kmInfo"]) {
    const v = parametro(p, k);
    if (v && v.length <= 120) filtros.set(k, v);
  }
  if (filtros.has("kmInfo") && p.aproxInfo === "1") filtros.set("aproxInfo","1");
  return filtros;
}

function correspondeRuta(nombre: string, buscada: string) {
  if (!buscada) return true;
  const codigo = normalizarTexto(rutaCanonica(nombre));
  if (/^r[np]\d+[a-z]?$/.test(buscada)) return codigo === buscada;
  if (/^\d+$/.test(buscada)) return codigo === "rn" + buscada || codigo === "rp" + buscada;
  return codigo.includes(buscada);
}

/** Paginación sobre el mismo conjunto vigente que alimenta los contadores.
 * Al cambiar el conjunto hay que volver al inicio para no saltar resultados. */
export function consultarInformativos(filas: FilaAmenaza[], ventana: number, p: ParametrosAmenazas) {
  const base = contextoAlertas(p);
  base.set("ventana", String(ventana));
  const filtros = filtrosInfo(p);
  const solicitada = parametro(p, "provinciaInfo");
  const ruta = parametro(p, "rutaInfo");
  const km = parametro(p, "kmInfo");
  const buscada = normalizarTexto(rutaCanonica(ruta));
  const punto = km ? Number(km.replace(",", ".")) : null;
  const provincias = [...new Set(filas.map(f => f.provincia).filter((x): x is string => !!x))]
    .sort((a,b) => a.localeCompare(b, "es-AR"));
  const provincia = provincias.find(v => normalizarTexto(v) === normalizarTexto(solicitada)) ?? solicitada;
  const error = [solicitada, ruta, km].some(v => v.length > 120) ? "El filtro es demasiado largo." :
    km && !/^\d{1,6}([.,]\d{1,3})?$/.test(km) ? "Ingresá un kilómetro válido, por ejemplo 175,5." : null;
  const coinciden = error ? [] : filas.filter((f) =>
    (!provincia || f.provincia === provincia) && correspondeRuta(f.ruta, buscada) &&
    (punto == null || (punto >= f.km_desde && punto <= f.km_hasta)));
  const aproximados = coinciden.filter(f => !f.km_oficial).length;
  const incluirAprox = filtros.has("aproxInfo");
  const seleccion = !km || incluirAprox ? coinciden : coinciden.filter(f => f.km_oficial);
  const grupos = resumirPorRuta(seleccion);
  const huella = createHash("sha256");
  for (const g of grupos) {
    huella.update(JSON.stringify([g.clave, g.tramos.map(t => [t.id, t.km_desde, t.km_hasta])]));
  }
  const corte = huella.digest("hex").slice(0,16);
  const anterior = parametro(p, "corteInfo");
  const ancla = parametro(p, "grupoInfo");
  const grupo = ancla ? grupos.find(g => g.tramos[0].tramo_id === idPositivo(ancla)) : undefined;
  const cambio = !!((anterior && anterior !== corte) || (ancla && !grupo));
  const paginaGrupos = Math.min(numero(p, "pagInfo"), Math.max(1, Math.ceil(grupos.length / TAMANO)));
  const total = grupo ? grupo.tramos.length : grupos.length;
  const paginas = Math.max(1, Math.ceil(total / TAMANO));
  const pagina = grupo ? Math.min(numero(p, "pagTramos"), paginas) : paginaGrupos;
  const desde = (pagina - 1) * TAMANO;
  const hasta = Math.min(desde + TAMANO, total);

  function parametros(pag: number, tramo?: number, subpagina = 1) {
    const q = new URLSearchParams(base);
    filtros.forEach((v,k) => q.set(k,v));
    if (pag > 1) q.set("pagInfo", String(pag));
    if (tramo) q.set("grupoInfo", String(tramo));
    if (subpagina > 1) q.set("pagTramos", String(subpagina));
    if (pag > 1 || tramo) q.set("corteInfo", corte);
    return q;
  }
  const url = (q: URLSearchParams) => `/amenazas?${q}#informativas`;
  const cambiar = parametros(1);
  if (!incluirAprox) cambiar.set("aproxInfo","1");
  else cambiar.delete("aproxInfo");
  const actual = parametros(paginaGrupos, grupo?.tramos[0].tramo_id, grupo ? pagina : 1);
  actual.set("corteInfo", corte);
  return {
    ruta, provincia, provincias, km, base, grupo, cambio, error, pagina, paginas, total, desde, hasta,
    grupos: grupo ? [] : grupos.slice(desde, hasta), tramos: grupo?.tramos.slice(desde, hasta),
    coincidencias: seleccion.length, aproximados, incluirAprox, alternar: url(cambiar),
    inicio: url(parametros(1)), limpiar: url(new URLSearchParams([...base, ["informativas", "1"]])),
    volver: url(parametros(paginaGrupos)),
    abrir: (tramo: number) => url(parametros(paginaGrupos, tramo)),
    ir: (n: number) => url(grupo ? parametros(paginaGrupos, grupo.tramos[0].tramo_id, n) : parametros(n)),
    calculo: (id: number) => `/amenazas/${id}?lista=${encodeURIComponent(actual.toString())}`,
  };
}
