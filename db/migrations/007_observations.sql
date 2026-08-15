-- Lo que UNA fuente dice de UN hecho, ya normalizado.
CREATE TABLE IF NOT EXISTS observations (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_document_id       bigint REFERENCES raw_documents(id),
    source_id             bigint NOT NULL REFERENCES sources(id),
    -- la FK a events se agrega en 008 (events se crea despues)
    event_id              bigint,
    tipo                  tipo_evento NOT NULL,
    ruta                  text,
    jurisdiccion          text,
    km_desde              numeric,
    km_hasta              numeric,
    sentido               sentido NOT NULL DEFAULT 'desconocido',
    localidad             text,
    provincia             text,
    causa                 text,
    descripcion_original  text NOT NULL,
    vigencia_desde        timestamptz,
    vigencia_hasta        timestamptz,
    severidad             severidad,
    extraido_por          extraido_por NOT NULL DEFAULT 'regla',
    modelo_llm            text,
    confianza_extraccion  numeric(3, 2),
    geom                  geography(GEOMETRY, 4326),
    -- id del incidente en la fuente (ej. TomTom) para reconocer actualizaciones
    id_externo            text,
    creado_en             timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_observations_event ON observations (event_id);
CREATE INDEX IF NOT EXISTS ix_observations_source_fecha ON observations (source_id, creado_en DESC);
CREATE INDEX IF NOT EXISTS ix_observations_geom ON observations USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_observations_ruta ON observations (ruta);
CREATE INDEX IF NOT EXISTS ix_observations_id_externo ON observations (source_id, id_externo);
