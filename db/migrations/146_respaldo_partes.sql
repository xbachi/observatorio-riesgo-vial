-- El cuerpo del documento se conserva una vez. Cada recepción posterior de
-- un parte idéntico acredita su propia hora, salvo para eventos discrepantes.
CREATE TABLE IF NOT EXISTS recepciones_parte (
    raw_document_id bigint NOT NULL REFERENCES raw_documents(id) ON DELETE CASCADE,
    corrida_id bigint NOT NULL REFERENCES ingestion_runs(id) ON DELETE CASCADE,
    recibido_en timestamptz NOT NULL DEFAULT now(),
    eventos_ambiguos bigint[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (raw_document_id, corrida_id)
);
CREATE INDEX IF NOT EXISTS ix_recepcion_parte_fecha
    ON recepciones_parte(raw_document_id, recibido_en DESC);

-- La identidad del evento permanece estable cuando se revisa. El veredicto
-- anterior no desaparece ni se convierte en confirmación de otro documento.
CREATE TABLE IF NOT EXISTS revision_partes (
    id bigserial PRIMARY KEY,
    event_id bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    motivo text NOT NULL CHECK (motivo IN ('reaparicion', 'nuevo_tras_desmentido', 'edicion')),
    raw_document_id bigint REFERENCES raw_documents(id) ON DELETE SET NULL,
    abierta_en timestamptz NOT NULL DEFAULT now(),
    resuelta_en timestamptz,
    resolucion text,
    CHECK ((resuelta_en IS NULL) = (resolucion IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_revision_partes_abierta
    ON revision_partes(event_id, motivo) WHERE resuelta_en IS NULL;

CREATE TABLE IF NOT EXISTS intervenciones_evento (
    id bigserial PRIMARY KEY,
    event_id bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    creada_en timestamptz NOT NULL DEFAULT now(),
    accion text NOT NULL CHECK (accion IN ('editar','confirmar','descartar','reabrir','combinar')),
    actor text NOT NULL,
    anterior jsonb NOT NULL,
    posterior jsonb NOT NULL,
    nota text
);
CREATE INDEX IF NOT EXISTS ix_intervencion_evento ON intervenciones_evento(event_id, creada_en DESC);

-- Si un operador unifica dos casos, el id externo del origen debe seguir la
-- decisión al entrar el próximo parte o al reprocesar un documento anterior.
CREATE TABLE IF NOT EXISTS eventos_unificados (
    origen_id bigint PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    destino_id bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    CHECK (origen_id <> destino_id)
);
CREATE INDEX IF NOT EXISTS ix_unificacion_destino ON eventos_unificados(destino_id);
