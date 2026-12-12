import "server-only";
import { sql } from "@/lib/db";
import type { Area, CatalogoTerritorial, FiltrosTerritoriales, Situacion } from "@/data/territorio";

export function recuadro(area?: Area) {
  if (!area) return sql`NULL::geometry`;
  const [oeste, sur, este, norte] = area;
  return sql`ST_MakeEnvelope(${oeste}, ${sur}, ${este}, ${norte}, 4326)`;
}

export async function situacionTerritorial(f: FiltrosTerritoriales) {
  const [fila] = await sql<{ datos: Situacion }[]>`
    SELECT accesos_territoriales(situacion_territorial(
        ${f.ventana}, ${f.provincia ?? null}, ${f.zona ?? null}, ${recuadro(f.area)},
        ${f.buscar ?? null}, ${f.clase ?? null}, ${f.nivel ?? null}, ${f.fenomeno ?? null},
        ${f.orden}, ${f.pagina}, ${f.caso ?? null}
    )) AS datos
  `;
  return fila.datos;
}

export async function catalogoTerritorial(): Promise<CatalogoTerritorial> {
  const [fila] = await sql<{ datos: CatalogoTerritorial }[]>`
    WITH nombres AS (
      SELECT nombre FROM provincias
      UNION SELECT provincia FROM red_vial WHERE provincia IS NOT NULL
      UNION SELECT provincia FROM partes_en_seguimiento WHERE provincia IS NOT NULL
    ), por_red AS (
      SELECT provincia AS nombre, ST_Extent(geom::geometry) AS caja FROM red_vial
       WHERE geom IS NOT NULL AND provincia IS NOT NULL GROUP BY provincia
    ), limites AS (
      SELECT n.nombre, coalesce(ST_Envelope(p.geom::geometry)::box2d, r.caja) AS caja
        FROM nombres n LEFT JOIN por_red r USING(nombre) LEFT JOIN provincias p USING(nombre)
       WHERE btrim(n.nombre) <> ''
    ), lugares AS (
      SELECT nombre, CASE WHEN caja IS NULL THEN NULL ELSE jsonb_build_array(
             ST_XMin(caja), greatest(ST_YMin(caja), -56.2), least(ST_XMax(caja), -51.0), ST_YMax(caja))
             END AS limites FROM limites
    ), zonas AS (
      SELECT id_smn AS id, nombre, region, CASE WHEN geom IS NULL THEN NULL ELSE
             jsonb_build_array(ST_XMin(geom::geometry),ST_YMin(geom::geometry),
                               ST_XMax(geom::geometry),ST_YMax(geom::geometry)) END AS limites
        FROM zonas_smn
    )
    SELECT jsonb_build_object(
      'provincias', coalesce((SELECT jsonb_agg(l ORDER BY nombre) FROM lugares l),'[]'),
      'zonas', coalesce((SELECT jsonb_agg(z ORDER BY nombre) FROM zonas z),'[]')
    ) AS datos
  `;
  return fila.datos;
}
