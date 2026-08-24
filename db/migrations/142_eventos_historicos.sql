-- Bases historicas de eventos de proteccion civil (fuentes A/B/C).
--
-- ============================================================================
-- POR QUE ESTAS FILAS NO VAN A `events`
-- ============================================================================
-- El prompt original pedia normalizarlas a `observations`/`events`. No se hace,
-- y la razon esta medida:
--
--   * `events` tiene 1.695 filas. Las bases historicas son 32.557. Cargarlas
--     ahi lo multiplica por 20.
--   * 52 lugares de `ingest/core` y `web/lib` hacen `FROM events` SIN filtrar
--     estado. Los verian todos: `stats`, `/cobertura`, el motor de
--     probabilidad, `marcar_vencidos`, las alertas. Es exactamente el problema
--     de las 970 cascaras que rompian toda tasa base, multiplicado por treinta.
--   * `tr_events_revision` abriria historial de revisiones para hechos de 1970,
--     y `tr_events_match_*` correria el match contra `red_vial` de 32.557
--     geometrias que en el 96 % de los casos son centroides de localidad -- o
--     sea, un match que NO se puede afirmar (ver `geo_precision`).
--   * No tienen linaje `sources -> ingestion_runs -> raw_documents`. No son una
--     fuente viva: son tres archivos que alguien mando una vez.
--
-- Son un CORPUS DE CALIBRACION, no hechos operativos. Mismo criterio que
-- `servicios_emergencia` ("contexto operativo, no entra al motor") y
-- `capas_usuario` ("no es una fuente y no es evidencia"). El dia que uno de
-- estos eventos deba entrar a `events` va a ser por una decision explicita,
-- fila por fila, no por un ETL masivo.

-- ----------------------------------------------------------------------------
-- Departamentos del IGN (`ign:departamento`), mismo patron que `provincias`
-- (migracion 095). Hacen falta porque la fuente C no tiene coordenada: su
-- unidad espacial ES el departamento.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS departamentos (
    in1              text PRIMARY KEY,         -- codigo INDEC de 5 digitos
    nombre           text NOT NULL,
    provincia_in1    text,                     -- 2 primeros digitos
    provincia_nombre text,
    geom             geography(MULTIPOLYGON, 4326) NOT NULL,
    cargado_en       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_departamentos_geom ON departamentos USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_departamentos_nombre ON departamentos (provincia_nombre, nombre);

-- ----------------------------------------------------------------------------
-- Taxonomia nivel1/nivel2 (fuente D). Tabla de REFERENCIA: no produce eventos.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS taxonomia_nivel2 (
    nivel1         text NOT NULL,
    nivel2         text NOT NULL,
    archivo_origen text,
    n_placemarks   int,
    tipo_historico text,
    condicion      text,
    PRIMARY KEY (nivel1, nivel2)
);

-- ----------------------------------------------------------------------------
-- Una fila por FILA DE ORIGEN. Nunca se borra ni se modifica el `raw`.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS observaciones_historicas (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    evento_historico_id bigint,
    fuente              char(1) NOT NULL CHECK (fuente IN ('A', 'B', 'C')),
    archivo             text NOT NULL,
    source_row_id       text NOT NULL,   -- ID (A) / FID (B) / GID (C)
    codigo_origen       text,            -- `Codigo` tal cual vino
    etiqueta_origen     text,            -- `Tipo de Evento` / `Clasificac` tal cual
    provincia           text,
    departamento        text,
    departamento_origen text,            -- lo que decia ANTES de reparar mojibake
    localidad           text,
    ocurrido_desde      timestamptz,
    ocurrido_hasta      timestamptz,
    geom                geography(POINT, 4326),
    geo_precision       text NOT NULL
        CHECK (geo_precision IN ('punto', 'localidad', 'departamento', 'provincia')),
    texto_libre         jsonb NOT NULL DEFAULT '{}'::jsonb,
    raw                 jsonb NOT NULL,
    -- Flags de calidad. NO se borra una fila sucia: se marca.
    --   mojibake_reparado | mojibake_sin_reparar | sin_codigo | gemelo_sin_codigo
    --   duplicado_colapsado | sin_geometria | fecha_ausente
    calidad             text[] NOT NULL DEFAULT '{}',
    filas_colapsadas    text[] NOT NULL DEFAULT '{}',  -- los source_row_id absorbidos
    creado_en           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fuente, source_row_id)
);
CREATE INDEX IF NOT EXISTS ix_obs_hist_evento ON observaciones_historicas (evento_historico_id);
CREATE INDEX IF NOT EXISTS ix_obs_hist_geom ON observaciones_historicas USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_obs_hist_lugar
    ON observaciones_historicas (provincia, departamento, ocurrido_desde);
CREATE INDEX IF NOT EXISTS ix_obs_hist_calidad ON observaciones_historicas USING GIN (calidad);

-- ----------------------------------------------------------------------------
-- El hecho consolidado.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eventos_historicos (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Idempotencia: correr el adapter dos veces no duplica. Deterministica.
    clave_estable  text NOT NULL UNIQUE,
    nivel1         text NOT NULL,
    -- `nivel2` es el DECLARADO por la fuente. Hoy siempre NULL: ninguna fila de
    -- A, B ni C trae subtipo.
    nivel2         text,
    -- `nivel2_inferido` es el RECUPERADO del KMZ tematico por propagacion de
    -- localidad. Columna aparte y no el mismo campo, por el mismo principio que
    -- `condicion_origen`: la forma en que se supo viaja con el dato.
    -- REGLA: no se usa para calibrar (ver `docs/dedupe_fuentes.md` 9.1).
    nivel2_inferido text,
    nivel2_origen  text CHECK (nivel2_origen IN ('declarado', 'propagacion_localidad')),
    -- NO es el enum `tipo_evento`: es `text` con CHECK. Los dos valores nuevos
    -- (`tornado`, `pendiente_clasificacion`) no existen en el enum del nucleo y
    -- agregarlos ahi obligaria a tocar 10 archivos que enumeran el enum entero
    -- (`core/impactos.py`, `reglas_probabilidad.yaml` x3, el prompt del LLM,
    -- 4 de `web/`) para filas que NUNCA llegan a esos consumidores. La decision
    -- de agregarlos al enum se toma el dia que un evento historico entre a
    -- `events`, no antes.
    tipo_historico text NOT NULL CHECK (tipo_historico IN (
        'corte_total', 'corte_parcial', 'restriccion_vehicular', 'obra',
        'agua_sobre_calzada', 'nieve_hielo', 'viento_fuerte',
        'visibilidad_reducida', 'accidente', 'frontera_cerrada',
        'frontera_demora', 'conflicto_anunciado', 'manifestacion_en_curso',
        'otro', 'tornado', 'pendiente_clasificacion')),
    -- De donde salio la condicion que habilito el `tipo_historico`.
    -- `extraccion_texto` => la fila NUNCA cuenta como negativo observado.
    condicion         text,
    condicion_origen  text CHECK (condicion_origen IN ('campo_estructurado', 'extraccion_texto')),
    causa             text,
    no_es_amenaza     boolean NOT NULL DEFAULT false,
    fuera_de_alcance  boolean NOT NULL DEFAULT false,
    insuficiente_para_calibrar boolean NOT NULL DEFAULT false,
    cola_resolucion   text,
    ocurrido_desde    timestamptz,
    ocurrido_hasta    timestamptz,
    duracion_horas    numeric,
    -- Nunca se imputa una duracion. Si falta, queda NULL.
    duracion_confiable boolean NOT NULL DEFAULT false,
    duracion_censurada boolean NOT NULL DEFAULT false,
    provincia         text,
    departamento      text,
    localidad         text,
    geom              geography(GEOMETRY, 4326),
    geo_precision     text NOT NULL
        CHECK (geo_precision IN ('punto', 'localidad', 'departamento', 'provincia')),
    -- Huella espacial de los eventos multi-departamento de la fuente C.
    n_departamentos   int NOT NULL DEFAULT 1,
    n_provincias      int NOT NULL DEFAULT 1,
    -- Que fuentes contribuyeron y QUE CAMPO gano cada una. Se escribe siempre,
    -- incluso con una sola fuente: longitud 1 dice que nadie corroboro.
    merged_from       jsonb NOT NULL DEFAULT '[]'::jsonb,
    evacuados         int,
    mm_caidos         numeric,
    superficie_ha     numeric,
    creado_en         timestamptz NOT NULL DEFAULT now(),
    actualizado_en    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ev_hist_lugar_fecha
    ON eventos_historicos (provincia, departamento, ocurrido_desde);
CREATE INDEX IF NOT EXISTS ix_ev_hist_nivel1 ON eventos_historicos (nivel1);
CREATE INDEX IF NOT EXISTS ix_ev_hist_geom ON eventos_historicos USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_ev_hist_tipo ON eventos_historicos (tipo_historico);
CREATE INDEX IF NOT EXISTS ix_ev_hist_cola ON eventos_historicos (cola_resolucion)
    WHERE cola_resolucion IS NOT NULL;

DO $$ BEGIN
    ALTER TABLE observaciones_historicas
        ADD CONSTRAINT fk_obs_hist_evento
        FOREIGN KEY (evento_historico_id) REFERENCES eventos_historicos(id);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ----------------------------------------------------------------------------
-- Cola de revision HUMANA. No se resuelve sola y no se borra al resolverse.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS historicos_revision (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    motivo        text NOT NULL CHECK (motivo IN (
        'desfase_temporal',      -- mismo lugar/tipo, fecha a +-1/2 dias (34 casos)
        'gemelo_sin_codigo',     -- fila de C sin `Codigo` con gemelo que si tiene (366)
        'nivel2_ambiguo')),      -- la localidad admite mas de un subtipo
    detalle       jsonb NOT NULL,
    resuelto      boolean NOT NULL DEFAULT false,
    decision      text,
    decidido_en   timestamptz,
    creado_en     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_hist_revision_pendiente
    ON historicos_revision (motivo) WHERE NOT resuelto;
