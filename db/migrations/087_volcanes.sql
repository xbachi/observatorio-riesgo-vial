-- 087_volcanes.sql
--
-- Inventario de volcanes de SEGEMAR: CATÁLOGO ESTÁTICO, no `sources`.
--
-- SPIKE (2026-08-17, ver ingest/sources/segemar/FUENTE.md): la capa WFS
-- `e2.5M.VolcanesInventario` (65 filas) y su hermana `VolcanesRiesgoRelativo`
-- (mismos 65 códigos, misma geometría) son una EVALUACIÓN FECHADA
-- ("fecha": "03-04-2024" en las 65 filas, idéntica), no un boletín de alerta
-- viva. No hay ningún campo de estado operativo actual (verde/amarillo/
-- naranja/rojo, o equivalente): `estado` de VolcanesInventario es una
-- clasificación estructural ("Activo" / "Potencialmente Activo" / "Nd"), y
-- `nivel_de_riesgo` de VolcanesRiesgoRelativo es una evaluación de riesgo
-- relativo comparativo entre volcanes ("Muy alto".."No evaluado"), no una
-- alerta con vigencia. Por eso esto NO entra como fila de `sources`
-- (frecuencia_minutos no tendría sentido: no hay nada que cambie entre
-- corridas) y se carga una sola vez con `cli.py volcanes cargar`, igual que
-- `mojones_km`/`red_vial`/`puentes_limitados`.
--
-- `tramo_volcan` es la misma idea que esas tres tablas estáticas: un catálogo
-- fijo emparejado con `red_vial` fijo, recalculado a demanda (no por
-- trigger: acá no hay una geometría que cambie corrida a corrida como
-- `events`/`observations`, es un catálogo que se recarga a mano).

CREATE TABLE IF NOT EXISTS volcanes (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre           text NOT NULL,
    geom             geography(POINT, 4326) NOT NULL,
    riesgo_relativo  text,
    nivel_alerta     text,
    propiedades      jsonb NOT NULL DEFAULT '{}'::jsonb,
    capa             text NOT NULL,
    cargado_en       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (nombre, geom)
);

CREATE INDEX IF NOT EXISTS ix_volcanes_geom ON volcanes USING GIST (geom);

COMMENT ON TABLE volcanes IS
    'Catálogo ESTÁTICO (no `sources`, no corrida periódica): inventario de '
    'volcanes de SEGEMAR (WFS e2.5M.VolcanesInventario + VolcanesRiesgoRelativo). '
    'Se carga con `cli.py volcanes cargar`. Ver ingest/sources/segemar/FUENTE.md.';

COMMENT ON COLUMN volcanes.nivel_alerta IS
    'SIEMPRE NULL hoy: ninguna de las dos capas trae un campo de alerta VIVA '
    '(las dos son una evaluación fechada de una sola vez, no un boletín). '
    'Queda la columna para el día que SEGEMAR publique una fuente de alerta '
    'real, que ahí sí entraría como fila de `sources`.';

COMMENT ON COLUMN volcanes.riesgo_relativo IS
    '`nivel_de_riesgo` de VolcanesRiesgoRelativo ("Muy alto".."No evaluado"): '
    'evaluación comparativa de riesgo relativo entre volcanes, fechada '
    '2024-04-03, NO una alerta con vigencia.';

COMMENT ON COLUMN volcanes.propiedades IS
    'Resto de los campos de las dos capas (sigla, país, provincia, tipo, '
    'elevación, nivel de peligrosidad/exposición, etc.), sin normalizar: '
    'auditable contra el WFS original sin tener que volver a pedirlo.';

CREATE TABLE IF NOT EXISTS tramo_volcan (
    volcan_id    bigint NOT NULL REFERENCES volcanes (id) ON DELETE CASCADE,
    tramo_id     bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m  double precision NOT NULL,
    PRIMARY KEY (volcan_id, tramo_id)
);

CREATE INDEX IF NOT EXISTS ix_tramo_volcan_tramo ON tramo_volcan (tramo_id);

COMMENT ON TABLE tramo_volcan IS
    'Tramos de `red_vial` a menos de 30 km (RADIO_TRAMO_VOLCAN_M en '
    'sources/segemar/carga.py) de un volcán del catálogo. Poblada por '
    '`cli.py volcanes cargar` con ST_DWithin, no por trigger: es catálogo '
    'estático contra red fija, se recalcula a demanda (p. ej. después de un '
    '`red-vial cargar`), no en cada corrida.';
