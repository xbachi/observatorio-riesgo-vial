import "server-only";
import { sql } from "@/lib/db";
import type { Historial, Seguimiento } from "@/data/seguimiento";

export async function leerHistorial(clave: string, antes: number | null): Promise<Historial> {
  const [h] = await sql<Historial[]>`
    WITH cambios AS (
      SELECT * FROM seguimiento_cambios WHERE clave=${clave} AND (${antes}::bigint IS NULL OR id<${antes})
       ORDER BY id DESC LIMIT 20
    )
    SELECT coalesce(jsonb_agg(c ORDER BY c.id DESC),'[]') AS cambios,
           coalesce(bool_and(c.anterior IS NOT NULL),false) AS anteriores
      FROM cambios c
  `;
  return h;
}

export type FiltroSeguimiento = "abiertos" | "vencidos" | "cambios" | "cerrados";

export async function listarSeguimientos(filtro: FiltroSeguimiento, buscar: string, pagina: number) {
  interface Resultado {
    abiertos: number;
    vencidos: number;
    cambios: number;
    cerrados: number;
    casos: Seguimiento[];
    pagina: number;
    paginas: number;
  }
  const [fila] = await sql<Resultado[]>`
    WITH base AS MATERIALIZED (
      SELECT * FROM seguimiento_actual
       WHERE (${buscar}='' OR strpos(sin_acentos(concat_ws(' ', clave,responsable,nota,referencia->>'ruta',
                  referencia->>'localidad',referencia->>'provincia')),sin_acentos(${buscar})) > 0)
    ), cuenta AS (
      SELECT count(*) FILTER(WHERE abierto) AS abiertos, count(*) FILTER(WHERE vencido) AS vencidos,
             count(*) FILTER(WHERE NOT abierto) AS cerrados, count(*) FILTER(WHERE abierto AND cambio) AS cambios
        FROM base
    ), filtrados AS (
      SELECT *, row_number() OVER (ORDER BY vencido DESC, cambio DESC, revisar_en NULLS LAST, id DESC) AS lugar
        FROM base WHERE CASE ${filtro}::text
             WHEN 'vencidos' THEN vencido WHEN 'cambios' THEN abierto AND cambio
             WHEN 'cerrados' THEN NOT abierto ELSE abierto END
    ), paginas AS (
      SELECT greatest(ceil(count(*)/20.0),1)::int AS total FROM filtrados
    ), seleccion AS (
      SELECT least(${pagina},total)::int AS actual, total FROM paginas
    )
    SELECT abiertos::int, vencidos::int, cambios::int, cerrados::int, actual AS pagina, total AS paginas,
           coalesce((SELECT jsonb_agg(f ORDER BY lugar) FROM filtrados f
                      WHERE lugar>(actual-1)*20 AND lugar<=actual*20),'[]') AS casos
      FROM cuenta CROSS JOIN seleccion
  `;
  return fila;
}
