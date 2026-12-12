import { createHash } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";
import { sql } from "@/lib/db";
import { procesarBytesKML } from "@/lib/procesamiento/procesador-kml";

export const dynamic = "force-dynamic";

/**
 * Tope de subida. No es una regla de negocio, es una guarda: el archivo entra
 * entero en memoria para parsearlo y después vive en una columna `bytea`. Los
 * tres KMZ del CIPET —los más grandes que el equipo recibe hoy— pesan 300 kB,
 * 500 kB y 1,1 MB, así que 25 MB deja muchísimo margen sin permitir que
 * alguien cargue un raster por accidente.
 */
const TOPE_BYTES = 25 * 1024 * 1024;

/** Cuántas capas se listan. Más que esto es un problema de curaduría, no de UI. */
const TOPE_CAPAS = 200;

type FilaCapa = {
  id: number;
  nombre: string;
  formato: "kml" | "kmz";
  bytes: number;
  cantidad: number;
  descartados: number;
  bbox: number[] | null;
  esquema: string | null;
  indice_color: number;
  visible: boolean;
  subido_en: Date;
};

/**
 * Las capas guardadas, SIN el GeoJSON.
 *
 * El GeoJSON de un archivo de 4.893 puntos son megabytes; mandarlo en el
 * listado obligaría a bajar todas las capas para dibujar el panel. Cada capa se
 * pide por separado (`/capas/[id]`) y sólo si está visible.
 */
export async function GET() {
  try {
    const filas = await sql<FilaCapa[]>`
      SELECT id, nombre, formato, bytes, cantidad, descartados, bbox, esquema,
             indice_color, visible, subido_en
        FROM capas_usuario
       ORDER BY subido_en DESC
       LIMIT ${TOPE_CAPAS}
    `;
    return NextResponse.json({ capas: filas });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}

/**
 * Sube un KML/KMZ y lo deja guardado.
 *
 * Se parsea EN EL SERVIDOR y no se confía en lo que mande el cliente: el
 * navegador podría mandar cualquier GeoJSON diciendo que salió de ese archivo.
 * El mismo `procesarBytesKML` corre en los dos lados justamente para esto.
 */
export async function POST(peticion: NextRequest) {
  try {
    const formulario = await peticion.formData();
    const archivo = formulario.get("archivo");

    if (!(archivo instanceof File)) {
      return NextResponse.json({ error: "falta el campo `archivo`" }, { status: 400 });
    }
    if (archivo.size > TOPE_BYTES) {
      return NextResponse.json(
        {
          error: `el archivo pesa ${(archivo.size / 1024 / 1024).toFixed(1)} MB y el tope es ${
            TOPE_BYTES / 1024 / 1024
          } MB`,
        },
        { status: 413 },
      );
    }

    const bytes = Buffer.from(await archivo.arrayBuffer());
    const resultado = await procesarBytesKML(bytes).catch(() => null);
    if (!resultado) {
      return NextResponse.json({ error: "No se pudo leer el archivo. Revisá el formato KML o KMZ." },
        { status: 422 });
    }

    if (resultado.cantidad === 0) {
      // Lo mismo que decidía el importador del navegador: una capa sin ningún
      // rasgo dibujable dejaría una fila encendida en el panel que no dibuja
      // nada. El CHECK de la migración lo impide igual; acá el mensaje es útil.
      return NextResponse.json(
        {
          error:
            `"${archivo.name}" no trajo ninguna geometría utilizable` +
            (resultado.descartados > 0
              ? ` (${resultado.descartados} rasgos sin coordenadas válidas)`
              : ""),
        },
        { status: 422 },
      );
    }

    const hash = createHash("sha256").update(bytes).digest("hex");

    // El color se asigna por orden de llegada y no se recicla: si se borra la
    // capa 3, la próxima no hereda su color. `indice_color` sigue creciendo.
    const [{ proximo }] = await sql<{ proximo: number }[]>`
      SELECT COALESCE(MAX(indice_color) + 1, 0) AS proximo FROM capas_usuario
    `;

    // `sql.json` y NO `JSON.stringify`: con el string, postgres.js escribe un
    // jsonb de tipo *string* (`jsonb_typeof` -> 'string') en vez del objeto, y
    // el GET devuelve texto donde el mapa espera un FeatureCollection.
    const filas = await sql<(FilaCapa & { ya_existia: boolean })[]>`
      INSERT INTO capas_usuario (
        nombre, formato, contenido, contenido_hash, bytes,
        geojson, cantidad, descartados, bbox, esquema, indice_color
      ) VALUES (
        ${archivo.name}, ${resultado.formato}, ${bytes}, ${hash}, ${bytes.length},
        ${sql.json(resultado.geojson as never)}, ${resultado.cantidad}, ${resultado.descartados},
        ${resultado.bbox as number[] | null}, ${resultado.esquema}, ${proximo}
      )
      -- Mismos bytes = mismo archivo, aunque el nombre difiera. No se duplica y
      -- tampoco es un error: se devuelve la capa que ya estaba.
      ON CONFLICT (contenido_hash) DO UPDATE SET nombre = capas_usuario.nombre
      RETURNING id, nombre, formato, bytes, cantidad, descartados, bbox, esquema,
                indice_color, visible, subido_en,
                (xmax <> 0) AS ya_existia
    `;

    const capa = filas[0];
    return NextResponse.json({ capa, ya_existia: capa.ya_existia }, { status: capa.ya_existia ? 200 : 201 });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
