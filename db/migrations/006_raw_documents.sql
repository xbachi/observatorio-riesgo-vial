-- Documento crudo tal como lo devolvio la fuente. Inmutable: no se modifica ni se borra.
CREATE TABLE IF NOT EXISTS raw_documents (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id               bigint NOT NULL REFERENCES sources(id),
    ingestion_run_id        bigint REFERENCES ingestion_runs(id),
    url                     text,
    contenido_hash          text NOT NULL UNIQUE,
    contenido_texto         text,
    contenido_binario_path  text,
    capturado_en            timestamptz NOT NULL DEFAULT now(),
    content_type            text,
    metadatos               jsonb NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS ix_raw_documents_source_fecha
    ON raw_documents (source_id, capturado_en DESC);

-- Guarda de inmutabilidad: cualquier UPDATE/DELETE aborta.
CREATE OR REPLACE FUNCTION impedir_modificacion_raw_documents()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'raw_documents es inmutable: no se permite % sobre la fila %',
        TG_OP, COALESCE(OLD.id, NEW.id);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_raw_documents_inmutable ON raw_documents;
CREATE TRIGGER trg_raw_documents_inmutable
    BEFORE UPDATE OR DELETE ON raw_documents
    FOR EACH ROW EXECUTE FUNCTION impedir_modificacion_raw_documents();
