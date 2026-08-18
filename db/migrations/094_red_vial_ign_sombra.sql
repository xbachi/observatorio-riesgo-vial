-- 094_red_vial_ign_sombra.sql
--
-- LA TRAZA PROVINCIAL DEL IGN, AL LADO DE LA NUESTRA. SOMBRA, NO REEMPLAZO.
--
-- ===========================================================================
-- QUÉ PROBLEMA RESUELVE
-- ===========================================================================
-- 16.727 de los 20.345 tramos de `red_vial` (82,2 %) tienen su geometría de
-- `Rutas_RA`, la capa del portal del MinSeg, que necesita la credencial SINAME.
-- El IGN publica su propia compilación provincial en un WFS abierto
-- (`ign:vial_provincial`, 12.928 features, verificado 200 sin credencial el
-- 2026-08-17), así que existe un camino público para dejar de depender.
--
-- **Pero no es la misma compilación.** El campo `fdc` del IGN nombra 21
-- vialidades provinciales de origen; el `origen` de nuestra `red_vial` (que
-- viene del `sag` de `Rutas_RA`) nombra 20, y las listas NO coinciden: el IGN
-- trae "Dirección de Vialidad Rionegrina" que nosotros no tenemos, y nosotros
-- tenemos IDELP (La Pampa, 837 tramos) que el IGN no nombra.
--
-- ===========================================================================
-- POR QUÉ UNA TABLA APARTE Y NO UN `red-vial cargar` NUEVO
-- ===========================================================================
-- Recargar `red_vial` reasigna `evento_tramo`, `tramo_zona_smn`,
-- `tramo_celda_clima`, `tramo_vigilancia` y `amenazas` — el mismo daño que
-- CLAUDE.md advierte para `LARGO_TRAMO_KM`. Hacer eso a ciegas, para descubrir
-- después cuánto se movió, es exactamente el orden equivocado.
--
-- Esta tabla permite contestar ANTES las tres preguntas que deciden:
--   1. ¿Cuánto de nuestra traza reproduce el IGN, y con qué error espacial?
--   2. ¿Qué provincias cubre una y no la otra?
--   3. ¿Cuántos tramos conservarían su `id` (misma ruta, misma provincia,
--      mismo km) y cuántos serían altas o bajas?
--
-- No la consume el motor. No tiene fila en `sources`: es material de análisis,
-- se carga a mano con `cli.py red-vial ign-sombra cargar` y se puede vaciar sin
-- consecuencias.
--
-- ===========================================================================
-- LO QUE SE GUARDA TAL CUAL VIENE
-- ===========================================================================
-- `rtn` (número de ruta), `fdc` (la vialidad provincial que produjo el dato) y
-- `sag` (quién compiló: el IGN). NO se normaliza el número de ruta acá: la
-- normalización es una decisión de modelado —y justo la que hay que revisar,
-- porque hoy `red_vial.ruta` no incluye la provincia y 11.235 tramos comparten
-- clave `(ruta, km_desde)` con otro— y meterla en la carga la escondería.

CREATE TABLE IF NOT EXISTS red_vial_ign_sombra (
    gid          integer PRIMARY KEY,
    rtn          text,
    fdc          text,
    sag          text,
    typ          integer,
    rst          integer,
    hct          integer,
    geom         geography(MultiLineString, 4326) NOT NULL,
    largo_km     numeric GENERATED ALWAYS AS (ST_Length(geom) / 1000.0) STORED,
    cargado_en   timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE red_vial_ign_sombra IS
    'ign:vial_provincial del WFS publico del IGN, tal cual viene. MATERIAL DE '
    'ANALISIS para decidir si se puede reemplazar la traza provincial que hoy '
    'entra por la credencial SINAME. No la consume el motor ni tiene fila en '
    '`sources`. Ver db/migrations/094 y docs/independencia_siname.md.';

COMMENT ON COLUMN red_vial_ign_sombra.fdc IS
    'Vialidad provincial que produjo el dato, segun el IGN. Es el puente hacia '
    'la provincia, que `red_vial.ruta` hoy no tiene.';

COMMENT ON COLUMN red_vial_ign_sombra.rtn IS
    'Numero de ruta TAL CUAL lo publica el IGN, sin normalizar. Normalizarlo '
    'aca escondería la decision de modelado que hay que revisar.';

CREATE INDEX IF NOT EXISTS ix_red_vial_ign_sombra_geom
    ON red_vial_ign_sombra USING gist (geom);
CREATE INDEX IF NOT EXISTS ix_red_vial_ign_sombra_fdc
    ON red_vial_ign_sombra (fdc);

-- ---------------------------------------------------------------------------
-- Comparación tramo a tramo, materializada.
-- ---------------------------------------------------------------------------
-- `ST_DWithin` sobre `geography` entre 16.727 tramos y 12.928 líneas es caro
-- (es el mismo motivo por el que existe `evento_tramo`, migración 074). Se
-- calcula una vez con `cli.py red-vial ign-sombra comparar` y se lee muchas.
--
-- `distancia_m` en NULL con la fila presente significa **más lejos que el tope
-- de búsqueda**, no "sin medir" — misma convención que `evento_match`.
CREATE TABLE IF NOT EXISTS red_vial_ign_cobertura (
    tramo_id      bigint PRIMARY KEY REFERENCES red_vial(id) ON DELETE CASCADE,
    gid_mas_cerca integer REFERENCES red_vial_ign_sombra(gid) ON DELETE SET NULL,
    distancia_m   numeric,
    fdc           text,
    rtn           text,
    calculado_en  timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE red_vial_ign_cobertura IS
    'Para cada tramo de red_vial, la linea del IGN mas cercana y a que '
    'distancia. `distancia_m` NULL con la fila presente = mas lejos que el tope '
    'de busqueda, no "sin medir" (misma convencion que evento_match).';

CREATE INDEX IF NOT EXISTS ix_red_vial_ign_cobertura_dist
    ON red_vial_ign_cobertura (distancia_m);
