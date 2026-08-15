-- Hecho consolidado a partir de una o mas observaciones. Nunca se borra.
CREATE TABLE IF NOT EXISTS events (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo                  tipo_evento NOT NULL,
    ruta                  text,
    jurisdiccion          text,
    km_desde              numeric,
    km_hasta              numeric,
    sentido               sentido NOT NULL DEFAULT 'desconocido',
    localidad             text,
    provincia             text,
    causa                 text,
    resumen               text,
    vigencia_desde        timestamptz,
    vigencia_hasta        timestamptz,
    severidad             severidad,
    estado                estado_evento NOT NULL DEFAULT 'activo',
    confianza             numeric(3, 2) NOT NULL DEFAULT 0,
    cantidad_fuentes      int NOT NULL DEFAULT 0,
    corredores            text[] NOT NULL DEFAULT '{}',
    geom                  geography(GEOMETRY, 4326),
    primera_vez_visto     timestamptz NOT NULL DEFAULT now(),
    ultima_actualizacion  timestamptz NOT NULL DEFAULT now(),
    revisado_por_humano   boolean NOT NULL DEFAULT false,
    veredicto_humano      veredicto_humano,
    notas_revision        text,
    revisado_en           timestamptz
);

CREATE INDEX IF NOT EXISTS ix_events_estado_actualizacion ON events (estado, ultima_actualizacion DESC);
CREATE INDEX IF NOT EXISTS ix_events_geom ON events USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_events_corredores ON events USING GIN (corredores);
CREATE INDEX IF NOT EXISTS ix_events_vigencia_desde ON events (vigencia_desde);
CREATE INDEX IF NOT EXISTS ix_events_ruta ON events (ruta);

DO $$ BEGIN
    ALTER TABLE observations
        ADD CONSTRAINT fk_observations_event
        FOREIGN KEY (event_id) REFERENCES events(id);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
