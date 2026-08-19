-- 102 — statement_timeout de 30 s como default de la base.
--
-- El 2026-08-19 una query exploratoria unía 2.916 geometrías GeoJSON inline
-- (un `VALUES` de 8.748 parámetros) contra `red_vial` casteando `r.geom` a
-- `geometry`. Ese cast anula el índice GiST que `red_vial.geom` tiene sobre
-- `geography`, así que el planner salió por producto cartesiano: 20.345 × 2.916
-- ≈ 59,3 M de comparaciones, paralelizadas en 1 líder + 2 workers que
-- materializaban la CTE completa cada uno. ~15 GB por proceso, 761.520 pageouts,
-- swap masivo, Postgres caído y el scheduler arrastrado 44 minutos.
--
-- 30 s es el cinturón, no el arreglo: la regla está en CLAUDE.md y la verifica
-- `ingest/tests/test_join_red_vial_sin_indice.py` sobre el código, antes de que
-- una query así llegue a ejecutarse.
--
-- Por qué 30 s y no más: se midieron las operaciones legítimas más pesadas y
-- todas entran cómodas (`amenazas calcular` 17,9 s sobre 9.944 amenazas). La
-- ÚNICA que no es `core.probabilidad.reconstruir_match` (2 min 43 s con 878
-- eventos y 9.388 observaciones contra 20.345 tramos), y sube su propio límite
-- con `SET LOCAL statement_timeout = '10min'` dentro de su transacción — local
-- a propósito, para que no quede una conexión entera sin tope.
--
-- Va con `format`/`current_database()` en vez del nombre hardcodeado para que
-- sirva igual en Supabase, donde la base no se llama `observatorio`.

DO $$
BEGIN
  EXECUTE format(
    'ALTER DATABASE %I SET statement_timeout = %L',
    current_database(), '30s'
  );
END
$$;
