/**
 * Parseo de KML/KMZ a GeoJSON, del lado del navegador y del servidor.
 *
 * Cesium sabe cargar KML nativamente con `KmlDataSource`, así que este módulo
 * NO existe para dibujar: existe para poder *mirar* el archivo antes de
 * dibujarlo —cuántos rasgos trae, qué propiedades, qué bbox, cuántas
 * geometrías vienen nulas— y para que el endpoint de servicios pueda leer los
 * KMZ del CIPET en Node, donde no hay un visor al que delegarle nada.
 *
 * Los tres archivos del CIPET traen tres formas distintas de anidar
 * (`sources/cipet/FUENTE.md` §5) y algunos textos llegan con el UTF-8 leído
 * como latin-1 (§4), así que acá los `Placemark` se buscan a cualquier
 * profundidad y el texto se repara antes de exponerlo.
 */
import JSZip from 'jszip';
import { parseStringPromise } from 'xml2js';

export type GeometriaGeoJSON =
  | { type: 'Point'; coordinates: number[] }
  | { type: 'LineString'; coordinates: number[][] }
  | { type: 'Polygon'; coordinates: number[][][] }
  | { type: 'GeometryCollection'; geometries: GeometriaGeoJSON[] };

export type RasgoGeoJSON = {
  type: 'Feature';
  geometry: GeometriaGeoJSON;
  properties: Record<string, string>;
};

export type ColeccionGeoJSON = {
  type: 'FeatureCollection';
  features: RasgoGeoJSON[];
};

/** `[oeste, sur, este, norte]`, o `null` si no quedó ninguna coordenada. */
export type Bbox = [number, number, number, number] | null;

export type ResultadoProcesamiento = {
  geojson: ColeccionGeoJSON;
  bbox: Bbox;
  /** Rasgos con geometría utilizable. */
  cantidad: number;
  /** `Placemark` que existían pero quedaron afuera por no tener geometría válida. */
  descartados: number;
  /** `name`/`id` del `<Schema>`, cuando el KML declara uno. En CIPET es la categoría. */
  esquema: string | null;
  formato: 'kml' | 'kmz';
};

/** Coordenadas fuera del planeta: un KML puede traer `0,0` o basura de un editor. */
function coordenadaValida(lon: number, lat: number): boolean {
  return (
    Number.isFinite(lon) &&
    Number.isFinite(lat) &&
    lon >= -180 &&
    lon <= 180 &&
    lat >= -90 &&
    lat <= 90 &&
    !(lon === 0 && lat === 0)
  );
}

/**
 * Repara el mojibake de un UTF-8 que alguien leyó como latin-1 (`BÃ¡sicas`).
 * Sólo actúa si el texto tiene la marca; reinterpretar un texto sano rompería
 * los acentos que sí están bien.
 */
function repararTexto(texto: string): string {
  if (!/[ÃÂ][-¿]/.test(texto)) return texto;
  try {
    const bytes = Uint8Array.from(texto, (c) => c.charCodeAt(0) & 0xff);
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    return texto;
  }
}

/** `-58.4,-34.6,0 -58.5,-34.7,0` -> `[[-58.4, -34.6], [-58.5, -34.7]]`. */
function parsearCoordenadas(crudo: string): number[][] {
  const puntos: number[][] = [];
  for (const token of crudo.trim().split(/\s+/)) {
    if (!token) continue;
    const partes = token.split(',');
    if (!partes[0] || !partes[1]) continue;
    const lon = Number(partes[0]);
    const lat = Number(partes[1]);
    if (!coordenadaValida(lon, lat)) continue;
    const alt = Number(partes[2]);
    puntos.push(Number.isFinite(alt) && alt !== 0 ? [lon, lat, alt] : [lon, lat]);
  }
  return puntos;
}

type NodoXml = Record<string, unknown>;

/** Lee un tag tolerando prefijo de namespace (`kml:Point`) y arrays de xml2js. */
function leerTag(nodo: NodoXml, tag: string): unknown {
  for (const clave of Object.keys(nodo)) {
    const sinPrefijo = clave.includes(':') ? clave.slice(clave.indexOf(':') + 1) : clave;
    if (sinPrefijo !== tag) continue;
    const valor = nodo[clave];
    return Array.isArray(valor) ? (valor.length > 0 ? valor[0] : null) : valor;
  }
  return null;
}

/** El primer valor de texto de un tag, ignorando el prefijo de namespace. */
function texto(nodo: NodoXml, tag: string): string | null {
  const valor = leerTag(nodo, tag);
  if (valor === null) return null;
  if (typeof valor === 'string') return repararTexto(valor);
  if (typeof valor === 'object' && valor !== null && '_' in valor) {
    const interno = (valor as { _: unknown })._;
    return typeof interno === 'string' ? repararTexto(interno) : null;
  }
  return null;
}

/** Todas las apariciones de un tag en un nodo (xml2js las agrupa en array). */
function leerTodos(nodo: NodoXml, tag: string): NodoXml[] {
  const salida: NodoXml[] = [];
  for (const clave of Object.keys(nodo)) {
    const sinPrefijo = clave.includes(':') ? clave.slice(clave.indexOf(':') + 1) : clave;
    if (sinPrefijo !== tag) continue;
    const valor = nodo[clave];
    if (Array.isArray(valor)) {
      for (const item of valor) if (item && typeof item === 'object') salida.push(item as NodoXml);
    } else if (valor && typeof valor === 'object') {
      salida.push(valor as NodoXml);
    }
  }
  return salida;
}

/**
 * Recorre el árbol completo juntando los `Placemark`. La ruta no se puede
 * fijar: hospitales y comisarías los cuelgan de `<Document>` y bomberos los
 * mete dos niveles más abajo, dentro de un `<Folder>` anidado.
 */
function recolectarPlacemarks(nodo: unknown, salida: NodoXml[]): void {
  if (Array.isArray(nodo)) {
    for (const item of nodo) recolectarPlacemarks(item, salida);
    return;
  }
  if (!nodo || typeof nodo !== 'object') return;
  const objeto = nodo as NodoXml;
  for (const clave of Object.keys(objeto)) {
    const sinPrefijo = clave.includes(':') ? clave.slice(clave.indexOf(':') + 1) : clave;
    const valor = objeto[clave];
    if (sinPrefijo === 'Placemark') {
      if (Array.isArray(valor)) {
        for (const item of valor) if (item && typeof item === 'object') salida.push(item as NodoXml);
      } else if (valor && typeof valor === 'object') {
        salida.push(valor as NodoXml);
      }
      continue;
    }
    recolectarPlacemarks(valor, salida);
  }
}

/** El `name`/`id` del primer `<Schema>`; en CIPET es lo que nombra la categoría. */
function buscarEsquema(nodo: unknown): string | null {
  if (Array.isArray(nodo)) {
    for (const item of nodo) {
      const hallado = buscarEsquema(item);
      if (hallado) return hallado;
    }
    return null;
  }
  if (!nodo || typeof nodo !== 'object') return null;
  const objeto = nodo as NodoXml;
  for (const clave of Object.keys(objeto)) {
    const sinPrefijo = clave.includes(':') ? clave.slice(clave.indexOf(':') + 1) : clave;
    const valor = objeto[clave];
    if (sinPrefijo === 'Schema') {
      const esquemas = Array.isArray(valor) ? valor : [valor];
      for (const esquema of esquemas) {
        const atributos = (esquema as NodoXml)?.$ as Record<string, string> | undefined;
        const nombre = atributos?.name ?? atributos?.id;
        if (nombre) return nombre;
      }
      continue;
    }
    const hallado = buscarEsquema(valor);
    if (hallado) return hallado;
  }
  return null;
}

/** Geometría de un `Placemark`; `null` si no trae ninguna utilizable. */
function geometriaDePlacemark(placemark: NodoXml): GeometriaGeoJSON | null {
  const punto = leerTag(placemark, 'Point') as NodoXml | null;
  if (punto) {
    const coords = parsearCoordenadas(texto(punto, 'coordinates') ?? '');
    if (coords.length > 0) return { type: 'Point', coordinates: coords[0] };
  }

  const linea = leerTag(placemark, 'LineString') as NodoXml | null;
  if (linea) {
    const coords = parsearCoordenadas(texto(linea, 'coordinates') ?? '');
    if (new Set(coords.map(([x, y]) => `${x},${y}`)).size >= 2) return { type: 'LineString', coordinates: coords };
  }

  const poligono = leerTag(placemark, 'Polygon') as NodoXml | null;
  if (poligono) {
    const anillos: number[][][] = [];
    function anilloValido(coords: number[][]) {
      const ultimo = coords.at(-1);
      return coords.length >= 4 && coords[0][0] === ultimo?.[0] && coords[0][1] === ultimo?.[1]
        && new Set(coords.map(([x, y]) => `${x},${y}`)).size >= 3;
    }
    const externo = leerTag(poligono, 'outerBoundaryIs') as NodoXml | null;
    const anilloExterno = externo ? (leerTag(externo, 'LinearRing') as NodoXml | null) : null;
    if (anilloExterno) {
      const coords = parsearCoordenadas(texto(anilloExterno, 'coordinates') ?? '');
      if (anilloValido(coords)) anillos.push(coords);
    }
    // Un hueco por sí solo no representa el área de un polígono.
    if (!anillos.length) return null;
    for (const interno of leerTodos(poligono, 'innerBoundaryIs')) {
      const anilloInterno = leerTag(interno, 'LinearRing') as NodoXml | null;
      if (!anilloInterno) continue;
      const coords = parsearCoordenadas(texto(anilloInterno, 'coordinates') ?? '');
      if (anilloValido(coords)) anillos.push(coords);
    }
    if (anillos.length > 0) return { type: 'Polygon', coordinates: anillos };
  }

  const multi = leerTag(placemark, 'MultiGeometry') as NodoXml | null;
  if (multi) {
    const geometrias: GeometriaGeoJSON[] = [];
    for (const tag of ['Point', 'LineString', 'Polygon'] as const) {
      for (const hijo of leerTodos(multi, tag)) {
        const geometria = geometriaDePlacemark({ [tag]: [hijo] });
        if (geometria) geometrias.push(geometria);
      }
    }
    if (geometrias.length === 1) return geometrias[0];
    if (geometrias.length > 1) return { type: 'GeometryCollection', geometries: geometrias };
  }

  return null;
}

/** `SimpleData`, `Data` y los tags planos del KML, todo aplanado a strings. */
function propiedadesDePlacemark(placemark: NodoXml): Record<string, string> {
  const props: Record<string, string> = {};

  for (const tag of ['name', 'description', 'address', 'phoneNumber'] as const) {
    const valor = texto(placemark, tag);
    if (valor !== null && valor !== '') props[tag] = valor;
  }

  const extendida = leerTag(placemark, 'ExtendedData') as NodoXml | null;
  if (extendida) {
    for (const schemaData of leerTodos(extendida, 'SchemaData')) {
      for (const simple of leerTodos(schemaData, 'SimpleData')) {
        const nombre = (simple.$ as Record<string, string> | undefined)?.name;
        if (!nombre) continue;
        const valor = typeof simple._ === 'string' ? repararTexto(simple._) : '';
        if (valor !== '') props[nombre] = valor;
      }
    }
    for (const dato of leerTodos(extendida, 'Data')) {
      const nombre = (dato.$ as Record<string, string> | undefined)?.name;
      if (!nombre) continue;
      const valor = texto(dato, 'value');
      if (valor !== null && valor !== '') props[nombre] = valor;
    }
  }

  return props;
}

/** Extiende `caja` con cada coordenada de la geometría. */
function acumularBbox(geometria: GeometriaGeoJSON, caja: number[]): void {
  const visitar = (coords: unknown): void => {
    if (Array.isArray(coords) && typeof coords[0] === 'number') {
      const [lon, lat] = coords as number[];
      if (lon < caja[0]) caja[0] = lon;
      if (lat < caja[1]) caja[1] = lat;
      if (lon > caja[2]) caja[2] = lon;
      if (lat > caja[3]) caja[3] = lat;
      return;
    }
    if (Array.isArray(coords)) for (const item of coords) visitar(item);
  };

  if (geometria.type === 'GeometryCollection') {
    for (const hija of geometria.geometries) acumularBbox(hija, caja);
    return;
  }
  visitar(geometria.coordinates);
}

/** Parsea el XML de un KML ya descomprimido. */
export async function procesarTextoKML(
  xml: string,
  formato: 'kml' | 'kmz' = 'kml',
): Promise<ResultadoProcesamiento> {
  const arbol = await parseStringPromise(xml, {
    explicitArray: true,
    explicitCharkey: false,
    trim: true,
  });

  const placemarks: NodoXml[] = [];
  recolectarPlacemarks(arbol, placemarks);

  const features: RasgoGeoJSON[] = [];
  const caja = [Infinity, Infinity, -Infinity, -Infinity];
  let descartados = 0;

  for (const placemark of placemarks) {
    const geometria = geometriaDePlacemark(placemark);
    if (!geometria) {
      descartados += 1;
      continue;
    }
    acumularBbox(geometria, caja);
    features.push({
      type: 'Feature',
      geometry: geometria,
      properties: propiedadesDePlacemark(placemark),
    });
  }

  const bbox: Bbox = Number.isFinite(caja[0]) ? [caja[0], caja[1], caja[2], caja[3]] : null;

  return {
    geojson: { type: 'FeatureCollection', features },
    bbox,
    cantidad: features.length,
    descartados,
    esquema: buscarEsquema(arbol),
    formato,
  };
}

/** Los primeros bytes de un ZIP. Un KMZ es un ZIP; un KML es texto. */
function pareceZip(bytes: Uint8Array): boolean {
  return (
    bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && (bytes[2] === 0x03 || bytes[2] === 0x05)
  );
}

/**
 * Punto de entrada agnóstico del entorno: acepta los bytes crudos y decide
 * solo si son KML o KMZ. El nombre del archivo no alcanza para decidirlo —el
 * KMZ de hospitales se llama `cipet_hospitales.shp.kmz`— así que se mira el
 * contenido.
 */
export async function procesarBytesKML(
  datos: ArrayBuffer | Uint8Array,
): Promise<ResultadoProcesamiento> {
  const bytes = datos instanceof Uint8Array ? datos : new Uint8Array(datos);

  if (!pareceZip(bytes)) {
    return procesarTextoKML(new TextDecoder('utf-8').decode(bytes), 'kml');
  }

  const zip = await JSZip.loadAsync(bytes);
  const entrada =
    zip.file(/^doc\.kml$/i)[0] ??
    zip.file(/\.kml$/i).sort((a, b) => a.name.length - b.name.length)[0];

  if (!entrada) throw new Error('El KMZ no contiene ningún archivo .kml');

  return procesarTextoKML(await entrada.async('string'), 'kmz');
}

/** Envoltorio para el navegador: lo que devuelve un `<input type="file">`. */
export async function procesarKML(archivo: File): Promise<ResultadoProcesamiento> {
  return procesarBytesKML(await archivo.arrayBuffer());
}
