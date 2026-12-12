import type { GeometriaGeoJSON as Geometria, Posicion } from "@/data/tipos";
import type { Area, DatoDeCapa, PuntoCaso } from "@/data/territorio";

export interface Base {
  paises: Record<string, string>;
  provincias: Record<string, string>;
  rutas: string;
  secundarias: string;
  vecinos: string;
  rios: string;
  afluentes: string;
  lagos: string;
  hielos: string;
  plataforma: string;
  profundo: string;
  ciudades: [nombre: string, lon: number, lat: number, zoom: number, poblacion: number, pais: string][];
}

export type Tamano = { ancho: number; alto: number };
export type XY = { x: number; y: number };
export type Vista = { lon: number; lat: number; alto: number; paralelo: number };
export const PAIS: Area = [-73.7, -55.4, -53.1, -21.6];
export const MIN_ALTO = 0.045;
export const MAX_ALTO = 43;
const limitar = (a: number, min: number, max: number) => Math.min(max, Math.max(min, a));
export const coseno = (lat: number) => Math.cos(lat * Math.PI / 180);

export function acotar(v: Vista): Vista {
  return {
    ...v, lon: limitar(v.lon, -82, -45), lat: limitar(v.lat, -58, -18),
    alto: limitar(v.alto, MIN_ALTO, MAX_ALTO),
  };
}

export function encuadrar(area: Area, t: Tamano): Vista {
  const [o, s, e, n] = area;
  const lat = (s + n) / 2;
  const margen = Math.min(42, t.alto * 0.095);
  const alto = Math.max(
    (n - s) * t.alto / (t.alto - margen * 2),
    (e - o) * coseno(lat) * t.alto / Math.max(1, t.ancho - margen * 2),
  );
  return acotar({ lon: (o + e) / 2, lat, alto: Math.max(alto, 0.25), paralelo: lat });
}

export function proyectar(vista: Vista, { ancho, alto }: Tamano) {
  // Cilíndrica equidistante. Conservar el paralelo al arrastrar evita una
  // variación de escala durante el gesto. La regla es aproximada en el centro.
  const sy = alto / vista.alto;
  const sx = sy * coseno(vista.paralelo);
  const aPantalla = (lon: number, lat: number) => ({
    x: ancho / 2 + (lon - vista.lon) * sx, y: alto / 2 - (lat - vista.lat) * sy,
  });
  const aTierra = (x: number, y: number) => ({
    lon: vista.lon + (x - ancho / 2) / sx, lat: vista.lat - (y - alto / 2) / sy,
  });
  const desplazar = (dx: number, dy: number) => acotar({
    ...vista, lon: vista.lon - dx / sx, lat: vista.lat + dy / sy,
  });
  const acercar = (factor: number, x = ancho / 2, y = alto / 2) => {
    const nuevo = limitar(vista.alto / factor, MIN_ALTO, MAX_ALTO);
    const fijo = aTierra(x, y);
    const ratio = nuevo / vista.alto;
    return acotar({ ...vista, alto: nuevo, lon: fijo.lon + (vista.lon - fijo.lon) * ratio,
      lat: fijo.lat + (vista.lat - fijo.lat) * ratio });
  };
  const origen = aPantalla(-80, -20);
  const sw = aTierra(0, alto);
  const ne = aTierra(ancho, 0);
  const limites = [
    Math.max(-180, sw.lon), Math.max(-90, sw.lat), Math.min(180, ne.lon), Math.min(90, ne.lat),
  ].map((x) => Number(x.toFixed(6))) as Area;
  const pxKm = sx / (111.32 * coseno(vista.lat));
  const km = [1000, 500, 300, 200, 100, 50, 20, 10, 5, 2, 1, .5, .2, .1].find((k) => k * pxKm <= 96) ?? .1;
  return { aPantalla, aTierra, desplazar, acercar, limites, ancho, alto, vista, sx, sy,
    escala: { px: pxKm * km, texto: km < 1 ? `${Math.round(1000 * km)} m` : `${km} km` },
    transformar: `translate(${origen.x} ${origen.y}) scale(${sx / 1000} ${sy / 1000})`,
  };
}
export type Proyeccion = ReturnType<typeof proyectar>;

export function posicionDato(dato: DatoDeCapa): Posicion | null {
  const g = dato.geom;
  if (!g) return null;
  if (g.type === "Point") return g.coordinates;
  if (g.type === "LineString") return g.coordinates[Math.floor(g.coordinates.length / 2)] ?? null;
  const puntos = g.type === "MultiPolygon" ? g.coordinates.flat(2) : g.coordinates.flat();
  if (!puntos.length) return null;
  let o = 180, s = 90, e = -180, n = -90;
  for (const [x, y] of puntos) {
    o = Math.min(x, o); e = Math.max(x, e); s = Math.min(y, s); n = Math.max(y, n);
  }
  return [(o + e) / 2, (s + n) / 2];
}

export function traza(g: Geometria | null) {
  const linea = (p: Posicion[]) => p.length ? "M" + p.map(([lon, lat]) =>
    `${Math.round((lon + 80) * 1000)} ${Math.round((-lat - 20) * 1000)}`
  ).join(" ") : "";
  const poligono = (p: Posicion[][]) => p.map((a) => linea(a) + "Z").join("");
  if (!g || g.type === "Point") return "";
  if (g.type === "LineString") return linea(g.coordinates);
  if (g.type === "MultiLineString") return g.coordinates.map(linea).join("");
  if (g.type === "Polygon") return poligono(g.coordinates);
  return g.coordinates.map(poligono).join("");
}

export interface Grupo<T> extends XY { miembros: T[] }
type Ubicado = Pick<PuntoCaso, "lat" | "lon">;

/** Cuadrícula de vecinos en píxeles. La posición del primer miembro se
 * conserva para que dos grupos no se superpongan al cambiar sus integrantes. */
export function agrupar<T extends Ubicado>(lista: T[], p: Proyeccion, radio: number) {
  const celdas = new Map<number, Grupo<T>>();
  const grupos: Grupo<T>[] = [];
  const paso = radio / Math.SQRT2;
  const clave = (a: number, b: number) => a * 100000 + b;
  for (const item of lista) {
    const { x, y } = p.aPantalla(item.lon, item.lat);
    if (x < 0 || y < 0 || x > p.ancho || y > p.alto) continue;
    const a = Math.floor(x / paso), b = Math.floor(y / paso);
    let cercano: Grupo<T> | undefined;
    for (let i = a - 2; i <= a + 2 && !cercano; i++) {
      for (let j = b - 2; j <= b + 2; j++) {
        const g = celdas.get(clave(i, j));
        if (g && (x - g.x) ** 2 + (y - g.y) ** 2 < radio ** 2) { cercano = g; break; }
      }
    }
    if (cercano) cercano.miembros.push(item);
    else {
      const grupo = { x, y, miembros: [item] };
      grupos.push(grupo);
      celdas.set(clave(a, b), grupo);
    }
  }
  return grupos;
}

export function limitesDe(items: Ubicado[]): Area {
  return items.reduce(([o, s, e, n], { lon, lat }) =>
    [Math.min(lon, o), Math.min(lat, s), Math.max(lon, e), Math.max(lat, n)] as Area,
  [180, 90, -180, -90] as Area);
}
