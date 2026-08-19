-- 111_cobertura_red_sin_leer_el_jsonb_de_todas_las_amenazas.sql
--
-- `/cobertura` seguía tardando 23 s después de la 107, y no por lo que la 107
-- arregló.
--
-- ===========================================================================
-- QUÉ SE MIDIÓ (2026-08-19, en caliente, con la 110 aplicada y `ANALYZE`)
-- ===========================================================================
--   SELECT count(*), avg(capas_presentes) FROM cobertura_red;   -> 22,2 s
--
-- El `EXPLAIN (ANALYZE, BUFFERS)` deja el costo en un solo lado: la CTE
-- `con_amenaza` agrega la tabla `amenazas` ENTERA (749.000 filas) agrupada por
-- `tramo_id`, y como uno de sus agregados es `bool_or(senales <> '{}'::jsonb)`,
-- el plan arrastra la columna `senales` por todo el camino: filas de width=606
-- que no entran en `work_mem` y terminan en un `external merge Disk: 142 MB`
-- (tres workers, 430 MB de temporales). 21,2 s de los 22,2 son ese nodo.
--
-- ===========================================================================
-- POR QUÉ NO ALCANZA UN ÍNDICE Y SÍ UN `EXISTS`
-- ===========================================================================
-- El primer intento fue el obvio: índice parcial sobre `tramo_id` para los que
-- tienen señal, y `SELECT DISTINCT tramo_id ... WHERE senales <> '{}'`. Bajó de
-- 13,1 s a 8,5 s y ahí se plantó, porque el planificador NO usa el índice: el
-- predicado descarta 19 filas de 749.000, así que un seq scan es correctamente
-- más barato **en su modelo de costos**. Lo que su modelo no sabe es que cada
-- evaluación de ese predicado detoastea un jsonb; los 8,5 s son eso, no el I/O.
--
-- La forma que sí sirve es preguntar por tramo en vez de por amenaza. Con el
-- índice parcial, `EXISTS (... WHERE a.tramo_id = rv.id AND a.senales <> '{}')`
-- es un semi join por índice que corta en la primera coincidencia y nunca lee
-- el jsonb: **0,03 s** para los mismos 14.615 tramos.
--
-- El resto de `con_amenaza` (count, max, filter por estado) no toca jsonb y se
-- queda como estaba: 2,6 s de HashAggregate sobre filas angostas.
--
--   antes: 22,2 s   después: 2,7 s   (mismo resultado, verificado columna a
--   columna sobre los 20.345 tramos)
--
-- El índice es parcial y angosto: 5,3 MB. Y `senales <> '{}'` es la MISMA
-- expresión que usa la vista, condición para que el índice parcial aplique.
-- Si algún día la vista cambia esa expresión, el índice deja de usarse en
-- silencio y esto vuelve a tardar 20 s: cambiar las dos juntas.

CREATE INDEX IF NOT EXISTS ix_amenazas_tramo_con_senal
    ON amenazas (tramo_id)
    WHERE senales <> '{}'::jsonb;

CREATE OR REPLACE VIEW cobertura_red AS
WITH con_mojon AS (
    SELECT DISTINCT rv_1.id
      FROM red_vial rv_1
      JOIN mojones_km m
        ON m.ruta = rv_1.ruta AND m.km >= rv_1.km_desde AND m.km <= rv_1.km_hasta
), con_amenaza AS (
    -- Sin `senales`: es la columna que hacía que este agregado se fuera a disco.
    SELECT a.tramo_id,
           count(*)                                                   AS amenazas,
           max(a.calculado_en)                                        AS ultima_amenaza,
           count(*) FILTER (WHERE a.estado <> 'INFO'::estado_amenaza) AS amenazas_no_info
      FROM amenazas a
     GROUP BY a.tramo_id
)
SELECT rv.id AS tramo_id,
       rv.ruta,
       rv.km_desde,
       rv.km_hasta,
       rv.jurisdiccion,
       rv.provincia,
       rv.origen,
       rv.geom IS NOT NULL       AS tiene_geom,
       rv.km_oficial,
       cm.id IS NOT NULL         AS tiene_mojones,
       tc.tramo_id IS NOT NULL   AS tiene_clima,
       rv.tmda IS NOT NULL       AS tiene_tmda,
       COALESCE(ce.eventos, 0::bigint)         AS eventos_cerca,
       COALESCE(ca.amenazas, 0::bigint)        AS amenazas_calculadas,
       COALESCE(ca.amenazas_no_info, 0::bigint) AS amenazas_no_info,
       ca.ultima_amenaza,
       cs.tuvo_senal,
       (rv.geom IS NOT NULL)::integer
     + (cm.id IS NOT NULL)::integer
     + (tc.tramo_id IS NOT NULL)::integer
     + (rv.tmda IS NOT NULL)::integer
     + cs.tuvo_senal::integer                  AS capas_presentes
  FROM red_vial rv
  LEFT JOIN tramo_clima tc ON tc.tramo_id = rv.id
  LEFT JOIN con_mojon cm   ON cm.id = rv.id
  LEFT JOIN (
        SELECT et.tramo_id AS id, count(DISTINCT et.event_id) AS eventos
          FROM evento_tramo et
         GROUP BY et.tramo_id
  ) ce ON ce.id = rv.id
  LEFT JOIN con_amenaza ca ON ca.tramo_id = rv.id
  CROSS JOIN LATERAL (
        SELECT EXISTS (
            SELECT 1 FROM amenazas a
             WHERE a.tramo_id = rv.id
               AND a.senales <> '{}'::jsonb
        ) AS tuvo_senal
  ) cs;
