import { readdir, readFile, stat } from "node:fs/promises";
import { join } from "node:path";
import { NextResponse } from "next/server";
import { procesarBytesKML } from "@/lib/procesamiento/procesador-kml";

export const dynamic = "force-dynamic";

type Categoria = "hospital" | "bomberos" | "comisaria";

/**
 * El nombre del archivo NO sirve para saber qué trae: el KMZ de bomberos llegó
 * como `bomberos(fuente CIPET) (1).kmz` y su `<Document>` interno se llama
 * "bomberos santa fe.kml" aunque tenga los 1.203 puntos del país. La categoría
 * se detecta por el `<Schema>` (`sources/cipet/FUENTE.md` §6).
 */
const CATEGORIA_POR_ESQUEMA: Record<string, Categoria> = {
  cipet_hospitales: "hospital",
  cipet_policia: "comisaria",
  cipet_bomberos: "bomberos",
};

/** Raíz de los KMZ. Misma variable que usa el vigilante de carpeta del ingestor. */
function directorioCipet(): string {
  return process.env.CIPET_ENTRADA_DIR ?? join(process.cwd(), "..", "ingest", "data", "entradas", "cipet");
}

/**
 * El lote más reciente. `procesados/` acumula una carpeta por día —el archivo
 * llega por mail todos los días— así que fijar una fecha en el código dejaría
 * la pantalla congelada en el lote del día que se escribió.
 */
async function carpetaMasReciente(base: string): Promise<string | null> {
  const procesados = join(base, "procesados");
  let entradas: string[];
  try {
    entradas = await readdir(procesados);
  } catch {
    return null;
  }

  const carpetas: string[] = [];
  for (const entrada of entradas) {
    const ruta = join(procesados, entrada);
    if ((await stat(ruta)).isDirectory()) carpetas.push(entrada);
  }
  if (carpetas.length === 0) return null;

  // Los nombres son fechas ISO (`2026-08-19`), así que el orden lexicográfico
  // es el cronológico.
  carpetas.sort();
  return join(procesados, carpetas[carpetas.length - 1]);
}

/**
 * Los tres KMZ del CIPET combinados en un GeoJSON, con `categoria` por rasgo.
 *
 * Lee los archivos crudos del disco, como pide el plan. Vale dejar dicho el
 * costo: `servicios_emergencia` en Postgres tiene los mismos 4.893 puntos con
 * la provincia ya resuelta contra el polígono del IGN y con `visto_hasta` para
 * los registros dados de baja. Acá la provincia es la DECLARADA en el KMZ y un
 * servicio que dejó de venir simplemente no aparece.
 */
export async function GET() {
  try {
    const base = directorioCipet();
    const carpeta = await carpetaMasReciente(base);
    if (!carpeta) {
      return NextResponse.json(
        { error: "No hay un lote de servicios de emergencia disponible." },
        { status: 404 },
      );
    }

    const archivos = (await readdir(carpeta)).filter((n) => n.toLowerCase().endsWith(".kmz"));

    const features: unknown[] = [];
    const porCategoria: Record<string, number> = {};
    const sinCategoria: string[] = [];
    let descartados = 0;

    for (const archivo of archivos) {
      const bytes = await readFile(join(carpeta, archivo));
      const resultado = await procesarBytesKML(bytes);
      descartados += resultado.descartados;

      const esquema = resultado.esquema ?? "";
      const categoria = CATEGORIA_POR_ESQUEMA[esquema];
      if (!categoria) {
        // Un KMZ que no declara ninguno de los tres esquemas conocidos no se
        // adivina por nombre de archivo: se informa y no se dibuja.
        sinCategoria.push(archivo);
        continue;
      }

      for (const rasgo of resultado.geojson.features) {
        const props = rasgo.properties;
        features.push({
          type: "Feature",
          geometry: rasgo.geometry,
          properties: {
            ...props,
            categoria,
            nombre: props.descripcio ?? props.nombre ?? props.name ?? "(sin nombre)",
            provincia_declarada: props.provincia ?? null,
            archivo,
          },
        });
      }
      porCategoria[categoria] = (porCategoria[categoria] ?? 0) + resultado.cantidad;
    }

    return NextResponse.json({
      type: "FeatureCollection",
      features,
      // Metadatos fuera del contrato GeoJSON, para que el panel pueda decir de
      // qué lote está mirando y cuánto quedó afuera.
      meta: { lote: carpeta, archivos, porCategoria, descartados, sinCategoria },
    });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
