import {
  CLASES, FENOMENOS, HORIZONTES, NIVELES, type Area, type FiltrosTerritoriales, type Horizonte,
} from "@/data/territorio";

export class FiltroInvalido extends Error {}

function opcion<T extends string>(valor: string | null, opciones: readonly T[], clave: string) {
  if (valor === null) return undefined;
  if (!opciones.includes(valor as T)) throw new FiltroInvalido(`Filtro inválido en ${clave}.`);
  return valor as T;
}

function entero(texto: string, campo: string) {
  if (!/^[1-9]\d{0,8}$/.test(texto)) throw new FiltroInvalido(`Valor inválido en ${campo}.`);
  return Number(texto);
}

export function leerArea(texto: string | null): Area | undefined {
  if (!texto) return undefined;
  const partes = texto.split(",");
  const area = partes.map(Number) as Area;
  if (partes.length !== 4 || partes.some((p) => !/^-?\d{1,3}(\.\d{1,12})?$/.test(p))
    || area[0] < -180 || area[2] > 180 || area[1] < -90 || area[3] > 90
    || area[0] >= area[2] || area[1] >= area[3]) {
    throw new FiltroInvalido("El área debe indicar oeste, sur, este y norte.");
  }
  return area;
}

export function leerFiltros(p: URLSearchParams): FiltrosTerritoriales {
  const ventana = p.get("ventana") ?? "24";
  if (!HORIZONTES.some((h) => String(h) === ventana)) {
    throw new FiltroInvalido("El horizonte debe ser 0, 6, 12, 24, 72 o 168 horas.");
  }
  const provincia = p.get("provincia")?.trim() || undefined;
  const buscar = p.get("buscar")?.trim() || undefined;
  const caso = p.get("caso") || undefined;
  if (provincia && (provincia.length > 100 || !/^[\p{L}\d\s.,'’-]+$/u.test(provincia))) {
    throw new FiltroInvalido("Revisá el nombre de la provincia.");
  }
  if (buscar && (buscar.length > 100 || !/[a-záéíóúüñ0-9]/i.test(buscar))) {
    throw new FiltroInvalido("Buscá por ruta, kilómetro, localidad o tipo de caso.");
  }
  if (caso && !/^(?:e|t-(?:6|12|24|72|168))-[1-9]\d{0,17}$/.test(caso)) {
    throw new FiltroInvalido("El identificador del caso no es válido.");
  }
  return {
    ventana: Number(ventana) as Horizonte, provincia, buscar, caso,
    area: leerArea(p.get("area")),
    zona: p.has("zona") ? entero(p.get("zona")!, "zona") : undefined,
    pagina: entero(p.get("pagina") ?? "1", "página"),
    clase: opcion(p.get("clase"), [...CLASES, "pendientes", "partes"] as const, "clase"),
    nivel: opcion(p.get("nivel"), NIVELES, "nivel"),
    fenomeno: opcion(p.get("fenomeno"), FENOMENOS, "fenómeno"),
    orden: opcion(p.get("orden"), ["prioridad", "reciente"] as const, "orden") ?? "prioridad",
  };
}

export function parametrosDe(f: FiltrosTerritoriales) {
  const p = new URLSearchParams();
  for (const [clave, valor] of Object.entries(f)) {
    if (valor == null || valor === "" || (clave === "orden" && valor === "prioridad")
        || (clave === "pagina" && valor === 1)) continue;
    p.set(clave, String(valor));
  }
  return p;
}
