-- Corredores monitoreados. La fuente de verdad editable es ingest/config/corredores.yaml
-- y se sincroniza con `uv run cli.py corredores sync`.
CREATE TABLE IF NOT EXISTS corredores (
    id          text PRIMARY KEY,
    nombre      text NOT NULL,
    rutas       text[] NOT NULL DEFAULT '{}',
    -- lista de {lat_min, lat_max, lon_min, lon_max}
    bboxes      jsonb NOT NULL DEFAULT '[]',
    traza       geography(MULTILINESTRING, 4326),
    activo      boolean NOT NULL DEFAULT true,
    creado_en   timestamptz NOT NULL DEFAULT now()
);
