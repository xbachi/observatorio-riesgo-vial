-- 104 — dos índices sobre `amenazas` para las lecturas del dashboard.
--
-- `amenazas` pasó de 18.960 filas (15/08) a 716.761 (19/08): crece 110–215 k
-- por día, y dos consultas de `/amenazas` y `/amenazas/[id]` la recorrían
-- entera en cada carga:
--
--   * `metaAmenazas` (web/lib/consultas.ts): `count(DISTINCT calculado_en) …
--     WHERE ventana_horas = N`. No había índice que empezara por
--     `ventana_horas` (sólo `ix_amenazas_riesgo`, parcial por `riesgo IS NOT
--     NULL`), así que el planner iba por `ix_amenazas_calculado_en` al revés
--     descartando 570.158 filas por filtro: 7,0–9,0 s por llamada, medido el
--     2026-08-19, y creciendo linealmente. Con el `statement_timeout` de 30 s
--     (migración 102) eso cruzaba el tope en ~2 semanas y las dos pantallas
--     pasaban a 500.
--
--   * `geojsonAmenazas` (`/api/mapa/amenazas`): las vigentes de TODAS las
--     ventanas con estado ≥ WATCH. Salía de la vista `amenazas_vigentes`
--     (DISTINCT ON sobre la tabla entera, 3,5–5,5 s) para quedarse con ~960
--     filas.
--
-- 1. `ix_amenazas_ventana_calculado_en (ventana_horas, calculado_en)`
--    Para recorrer las CORRIDAS de una ventana y no sus filas: `metaAmenazas`
--    hace ahora un "loose index scan" recursivo (un salto por `calculado_en`
--    distinto, ~150 hoy) y `min`/`max` por los extremos. El costo pasa a ser
--    función del número de corridas (~40 por día), no del de filas.
--
-- 2. `ix_amenazas_no_info_par (tramo_id, ventana_horas) WHERE estado <> 'INFO'`
--    Parcial y chico (12.920 filas, el 1,8 % de la tabla). Una vigente ≥ WATCH
--    es por fuerza una fila no-INFO, así que alcanza con enumerar los pares
--    (tramo, ventana) que tienen ALGUNA fila no-INFO —3.309 hoy— y, por cada
--    uno, mirar la fila más nueva en `ix_amenazas_tramo_ventana`. Sin este
--    índice la enumeración pasaba por `ix_amenazas_estado_calculado_en`, que no
--    trae `tramo_id`/`ventana_horas` y obliga a ir al heap por las 12.920 filas
--    dispersas en 865 MB (1,8–4,1 s en frío); con él es un Index Only Scan
--    ordenado (Unique, sin hash) de unas decenas de páginas.
--
-- `CREATE INDEX` a secas y no `CONCURRENTLY`: `cli.py db migrate` aplica cada
-- archivo dentro de una transacción y `CONCURRENTLY` no puede correr ahí. El
-- lock SHARE que toma bloquea los INSERT del scheduler mientras construye (el
-- primero, sobre 716 k filas de int4 + timestamptz, tarda pocos segundos;
-- el segundo, una fracción) y antes espera a que termine una corrida de
-- `amenazas calcular` en curso (≤ 18 s medidos). El `statement_timeout` de
-- 30 s (migración 102) cuenta la espera del lock, así que se sube LOCAL a la
-- transacción de la migración —el mismo patrón que `reconstruir_match`—: no
-- queda ninguna conexión sin tope después del COMMIT.

SET LOCAL statement_timeout = '5min';

CREATE INDEX IF NOT EXISTS ix_amenazas_ventana_calculado_en
  ON amenazas (ventana_horas, calculado_en);

CREATE INDEX IF NOT EXISTS ix_amenazas_no_info_par
  ON amenazas (tramo_id, ventana_horas)
  WHERE estado <> 'INFO';
