-- Una fila por corrida de una fuente. Nunca se borra.
CREATE TABLE IF NOT EXISTS ingestion_runs (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id         bigint NOT NULL REFERENCES sources(id),
    iniciada_en       timestamptz NOT NULL DEFAULT now(),
    terminada_en      timestamptz,
    estado            estado_run,
    items_encontrados int NOT NULL DEFAULT 0,
    items_nuevos      int NOT NULL DEFAULT 0,
    items_repetidos   int NOT NULL DEFAULT 0,
    error_mensaje     text,
    duracion_ms       int,
    costo_llm_usd     numeric(10, 6) NOT NULL DEFAULT 0,
    corredor          text,
    dry_run           boolean NOT NULL DEFAULT false
);

CREATE INDEX IF NOT EXISTS ix_ingestion_runs_source_fecha
    ON ingestion_runs (source_id, iniciada_en DESC);
