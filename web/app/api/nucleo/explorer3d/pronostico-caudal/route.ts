import { NextResponse } from "next/server";
import { sql } from "@/lib/db";

export const dynamic = "force-dynamic";

/**
 * Pronóstico de caudal (GloFAS) por punto, como GeoJSON.
 *
 * Dos reglas del proyecto que no se aflojan:
 *
 * 1. `WHERE NOT sospechoso` SIEMPRE. Es la marca de la corrida que el
 *    ingestor consideró no confiable; dibujarla sería publicar un caudal que
 *    nosotros mismos no creemos.
 * 2. De cada punto se toma la ÚLTIMA EMISIÓN. `pronostico_caudal` es una serie
 *    bitemporal: para la misma `fecha` conviven la corrida de hoy y las de los
 *    días anteriores. Mezclarlas mostraría el mismo día pronosticado varias
 *    veces con valores distintos.
 *
 * Cada punto sale con el caudal del horizonte más cercano —lo que se pinta en
 * el mapa— y la serie completa hasta 15 días en `serie`, para el popup.
 */
export async function GET() {
  try {
    const filas = await sql<
      {
        punto: string;
        nombre_punto: string | null;
        rio: string | null;
        lat: number;
        lon: number;
        emitido_en: Date;
        serie: { fecha: string; caudal_m3s: number | null; dias_antelacion: number }[];
      }[]
    >`
      WITH ultima_emision AS (
        SELECT punto, MAX(emitido_en) AS emitido_en
        FROM pronostico_caudal
        WHERE NOT sospechoso
        GROUP BY punto
      )
      SELECT
        p.punto,
        MIN(p.nombre_punto)     AS nombre_punto,
        MIN(p.rio)              AS rio,
        MIN(p.lat)              AS lat,
        MIN(p.lon)              AS lon,
        u.emitido_en,
        jsonb_agg(
          jsonb_build_object(
            'fecha', p.fecha,
            'caudal_m3s', p.caudal_m3s::float8,
            'dias_antelacion', p.dias_antelacion
          )
          ORDER BY p.fecha
        ) AS serie
      FROM pronostico_caudal p
      JOIN ultima_emision u
        ON u.punto = p.punto AND u.emitido_en = p.emitido_en
      WHERE NOT p.sospechoso
        AND p.fecha >= CURRENT_DATE
        AND p.fecha <= CURRENT_DATE + 15
      GROUP BY p.punto, u.emitido_en
      ORDER BY p.punto
    `;

    return NextResponse.json({
      type: "FeatureCollection",
      features: filas.map((fila) => {
        // El horizonte más cercano es el que representa al punto en el mapa.
        const primero = fila.serie[0] ?? null;
        return {
          type: "Feature",
          geometry: { type: "Point", coordinates: [fila.lon, fila.lat] },
          properties: {
            id: fila.punto,
            nombre: fila.nombre_punto ?? fila.punto,
            rio: fila.rio,
            emitido_en: fila.emitido_en,
            fecha: primero?.fecha ?? null,
            caudal_m3s: primero?.caudal_m3s ?? null,
            dias: fila.serie.length,
            serie: fila.serie,
          },
        };
      }),
    });
  } catch (error) {
    const mensaje = error instanceof Error ? error.message : "error desconocido";
    return NextResponse.json({ error: mensaje }, { status: 500 });
  }
}
