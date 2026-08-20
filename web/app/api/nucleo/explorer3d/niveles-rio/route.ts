import { NextResponse } from "next/server";
import { sql } from "@/lib/db";

export const dynamic = "force-dynamic";

/**
 * Última medición de cada estación hidrométrica, como GeoJSON de puntos.
 *
 * `niveles_rio` guarda una fila por estación y momento, no un estado: en 24 h
 * hay miles. Acá interesa el estado actual, así que se toma la más reciente
 * POR ESTACIÓN con `DISTINCT ON`, dentro de la ventana de 24 h que pide el
 * plan. Las dos condiciones hacen falta: sin `DISTINCT ON` la capa serían
 * miles de puntos apilados en 363 posiciones, y sin la ventana entrarían 26
 * estaciones cuya última medición es de hasta 10 días atrás — una capa que se
 * llama "niveles actuales" no puede pintarlas como si fueran de hoy.
 *
 * Se excluye además la carga histórica (`es_historico`): un backfill no es
 * "el nivel de ahora".
 *
 * La posición sale de `geom` con `ST_X`/`ST_Y` —la tabla no tiene columnas
 * `lat`/`lon`—, y las estaciones sin geometría no pueden dibujarse.
 */
export async function GET() {
  try {
    const filas = await sql<
      {
        codigo_estacion: string;
        nombre_estacion: string | null;
        rio: string | null;
        pais: string;
        nivel_cm: number | null;
        caudal_m3s: number | null;
        lluvia_mm: number | null;
        medido_en: Date;
        lon: number;
        lat: number;
      }[]
    >`
      SELECT DISTINCT ON (codigo_estacion)
        codigo_estacion,
        nombre_estacion,
        rio,
        pais,
        nivel_cm::float8   AS nivel_cm,
        caudal_m3s::float8 AS caudal_m3s,
        lluvia_mm::float8  AS lluvia_mm,
        medido_en,
        ST_X(geom::geometry) AS lon,
        ST_Y(geom::geometry) AS lat
      FROM niveles_rio
      WHERE NOT es_historico
        AND geom IS NOT NULL
        AND medido_en >= NOW() - INTERVAL '24 hours'
      ORDER BY codigo_estacion, medido_en DESC
    `;

    return NextResponse.json({
      type: "FeatureCollection",
      features: filas.map((fila) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [fila.lon, fila.lat] },
        properties: {
          id: fila.codigo_estacion,
          nombre: fila.nombre_estacion ?? fila.codigo_estacion,
          rio: fila.rio,
          pais: fila.pais,
          nivel_cm: fila.nivel_cm,
          caudal_m3s: fila.caudal_m3s,
          lluvia_mm: fila.lluvia_mm,
          medido_en: fila.medido_en,
        },
      })),
    });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
