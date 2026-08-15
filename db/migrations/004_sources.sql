-- Fuentes de datos
CREATE TABLE IF NOT EXISTS sources (
    id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clave                  text NOT NULL UNIQUE,
    nombre                 text NOT NULL,
    tipo                   tipo_fuente NOT NULL,
    categoria_confianza    categoria_confianza NOT NULL,
    url_base               text,
    corredores             text[] NOT NULL DEFAULT '{}',
    frecuencia_minutos     int NOT NULL DEFAULT 60,
    activa                 boolean NOT NULL DEFAULT true,
    config                 jsonb NOT NULL DEFAULT '{}',
    notas                  text,
    motivo_desactivacion   text,
    creado_en              timestamptz NOT NULL DEFAULT now()
);
