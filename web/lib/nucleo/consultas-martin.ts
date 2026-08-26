import { sql } from "@/lib/db";

export interface TramoMartin {
  id: number;
  nombre: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  tramos_vinculados: number;
}

export interface RespuestaMarcar {
  id: number;
  nombre: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  tramos_vinculados: number;
}

/**
 * Marca un lugar sobre el mapa. Realiza snap a red_vial usando ST_ClosestPoint,
 * calcula km con ST_LineLocatePoint, y el trigger se encarga del vínculo.
 */
export async function marcarLugarMartín(
  nombre: string,
  lat: number,
  lng: number,
): Promise<RespuestaMarcar> {
  // Crea un punto a partir del click del usuario
  const punto = `ST_GeogFromText('SRID=4326;POINT(${lng} ${lat})')`;

  // Snap a la geometría de red_vial más cercana dentro de 2 km (radio_geom_m)
  const snap = `
    ST_ClosestPoint(
      r.geom,
      ${punto}
    )
  `;

  // Calcula km desde el inicio de la ruta: línea del tramo, fracción 0-1 × largo del tramo
  const km_calc = `
    r.km_desde + (
      COALESCE(ST_LineLocatePoint(r.geom::geometry, ${snap}::geometry), 0)
      * (r.km_hasta - r.km_desde)
    )
  `;

  const insertado = await sql`
    WITH snapped AS (
      SELECT
        ${snap} as geom,
        r.ruta,
        r.km_desde,
        r.km_hasta,
        ROUND((${km_calc})::numeric, 2) as km_calculado
      FROM red_vial r
      WHERE r.geom IS NOT NULL
        AND ST_DWithin(r.geom, ${punto}, 2000)
      ORDER BY ST_Distance(r.geom, ${punto})
      LIMIT 1
    )
    INSERT INTO tramo_martin (nombre, ruta, km_desde, km_hasta, geom)
    SELECT
      ${nombre},
      ruta,
      km_calculado,
      LEAST(km_calculado + 1, km_hasta),
      ST_GeogFromGeom(geom)
    FROM snapped
    RETURNING
      id,
      nombre,
      ruta,
      km_desde,
      km_hasta
  `;

  if (!insertado || insertado.length === 0) {
    throw new Error("No se encontró ningún tramo de red_vial cerca del punto");
  }

  const tramoid = (insertado[0] as { id: number }).id;

  // El trigger ya corrió, así que ahora podemos contar los vínculos
  const conConteo = await sql`
    SELECT
      id,
      nombre,
      ruta,
      ROUND(km_desde::numeric, 2) as km_desde,
      ROUND(km_hasta::numeric, 2) as km_hasta,
      (SELECT COUNT(*) FROM tramo_martin_red_vial WHERE tramo_martin_id = ${tramoid})::int as tramos_vinculados
    FROM tramo_martin
    WHERE id = ${tramoid}
  `;

  if (!conConteo || conConteo.length === 0) {
    throw new Error("Error recuperando el lugar marcado");
  }

  return conConteo[0] as RespuestaMarcar;
}

/**
 * Lista todos los lugares marcados por Martín con sus vínculos.
 */
export async function listarLugaresMartín(): Promise<TramoMartin[]> {
  const rows = await sql`
    SELECT
      tm.id,
      tm.nombre,
      tm.ruta,
      ROUND(tm.km_desde::numeric, 2) as km_desde,
      ROUND(tm.km_hasta::numeric, 2) as km_hasta,
      (SELECT COUNT(*) FROM tramo_martin_red_vial WHERE tramo_martin_id = tm.id)::int as tramos_vinculados
    FROM tramo_martin tm
    WHERE tm.activo = true
    ORDER BY tm.creado_en DESC
  `;
  return (rows || []) as unknown as TramoMartin[];
}

/**
 * Obtiene un lugar específico con sus vínculos.
 */
export async function obtenerLugarMartín(id: number): Promise<TramoMartin | null> {
  const [resultado] = await sql`
    SELECT
      tm.id,
      tm.nombre,
      tm.ruta,
      ROUND(tm.km_desde::numeric, 2) as km_desde,
      ROUND(tm.km_hasta::numeric, 2) as km_hasta,
      (SELECT COUNT(*) FROM tramo_martin_red_vial WHERE tramo_martin_id = tm.id)::int as tramos_vinculados
    FROM tramo_martin tm
    WHERE tm.id = ${id} AND tm.activo = true
  `;

  return resultado as TramoMartin | undefined || null;
}
