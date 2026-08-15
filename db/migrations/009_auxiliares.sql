-- Tablas auxiliares

-- Contador mensual de llamadas por fuente (tope TomTom)
CREATE TABLE IF NOT EXISTS api_call_counters (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_clave   text NOT NULL,
    periodo        text NOT NULL,  -- 'YYYY-MM'
    llamadas       int NOT NULL DEFAULT 0,
    tope           int,
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_clave, periodo)
);

-- JSON invalido del LLM u otros fallos de extraccion
CREATE TABLE IF NOT EXISTS extraction_failures (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    raw_document_id  bigint REFERENCES raw_documents(id),
    source_id        bigint REFERENCES sources(id),
    modelo           text,
    paso             text,  -- clasificar | extraer
    texto_crudo      text,
    error            text,
    creado_en        timestamptz NOT NULL DEFAULT now()
);

-- Muestras de clima por punto de muestreo del corredor (no son eventos)
CREATE TABLE IF NOT EXISTS weather_samples (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corredor         text NOT NULL,
    punto_idx        int NOT NULL,
    lat              double precision NOT NULL,
    lon              double precision NOT NULL,
    medido_en        timestamptz NOT NULL,
    precipitacion_mm double precision,
    rafaga_kmh       double precision,
    viento_kmh       double precision,
    visibilidad_m    double precision,
    nieve_cm         double precision,
    temperatura_c    double precision,
    fuente           text NOT NULL DEFAULT 'open-meteo',
    capturado_en     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (corredor, punto_idx, medido_en)
);

-- Control de migraciones aplicadas
CREATE TABLE IF NOT EXISTS schema_migrations (
    nombre      text PRIMARY KEY,
    aplicada_en timestamptz NOT NULL DEFAULT now()
);
