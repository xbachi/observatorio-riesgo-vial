-- Aparcaderos de camiones: playas y retenes con capacidad y ocupacion.
--
-- Un aparcamiento NO es un evento: no es un corte, es *capacidad de
-- absorcion*. Va en tabla propia, como `weather_samples`, y no genera
-- `observations` ni `events`. Cuando el paso de Cristo Redentor cierra, la
-- fila de camiones se acumula en estas playas de la RN7: una playa al 100 %
-- es la senal de que la cola crecio.
--
-- Historico por (capa, id_externo, actualizado): cada vez que la fuente
-- publica una marca nueva queda una fila mas, para poder ver la evolucion de
-- la ocupacion. Si la fuente no movio el dato, no se inserta nada.
--
-- Detalle en ingest/sources/aparcaderos/FUENTE.md y docs/aparcamientos_camiones.md.

CREATE TABLE IF NOT EXISTS aparcaderos (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    capa            text NOT NULL,   -- 'mendoza' | 'neuquen'
    id_externo      text NOT NULL,   -- `fid` de la capa
    nombre          text NOT NULL,
    ubicacion_texto text,            -- crudo: `layer` (MZA) / `ubicación` (NQN)
    ruta            text,            -- parseada del texto, nunca inferida
    km              double precision,
    provincia       text,
    capacidad       int,
    aparcados       int,
    libre           int,
    ocupacion_pct   numeric(5, 1) GENERATED ALWAYS AS (
                        CASE WHEN capacidad > 0
                             THEN round(aparcados::numeric * 100 / capacidad, 1)
                        END
                    ) STORED,
    actualizado     timestamptz,
    capturado_en    timestamptz NOT NULL DEFAULT now(),
    geom            geography(Point, 4326),
    geom_derivada   boolean NOT NULL DEFAULT false,

    -- NULLS NOT DISTINCT porque la capa de Neuquen no publica `actualizado`:
    -- sin esto, cada corrida insertaria los 9 retenes de nuevo (en Postgres
    -- dos NULL no chocan por defecto).
    CONSTRAINT aparcaderos_capa_id_externo_actualizado_key
        UNIQUE NULLS NOT DISTINCT (capa, id_externo, actualizado)
);

CREATE INDEX IF NOT EXISTS ix_aparcaderos_capa_actualizado
    ON aparcaderos (capa, id_externo, actualizado DESC);

CREATE INDEX IF NOT EXISTS ix_aparcaderos_ruta_km
    ON aparcaderos (ruta, km);

COMMENT ON COLUMN aparcaderos.actualizado IS
    'Marca de actualizacion que publica LA FUENTE. NO confundir con '
    'capturado_en: el 2026-08-15 el dato mas fresco era de junio 2025 y varios '
    'de agosto 2024, porque la capa se alimenta durante los operativos '
    'invernales y no de forma continua. El dashboard tiene que mostrar esta '
    'fecha junto al porcentaje de ocupacion: un 0 % de hace catorce meses no '
    'es "hay lugar", es "no sabemos".';
COMMENT ON COLUMN aparcaderos.capturado_en IS
    'Cuando lo bajamos nosotros. Ver el comentario de `actualizado`.';
COMMENT ON COLUMN aparcaderos.libre IS
    'Tal cual lo publica la fuente, aunque no cierre con capacidad - aparcados '
    '(hay filas con capacidad 250, aparcados 250 y libre 95). No se corrige: '
    'para ocupacion usar aparcados/capacidad (columna ocupacion_pct).';
COMMENT ON COLUMN aparcaderos.geom_derivada IS
    'true si la posicion se dedujo de `mojones_km` con ruta + km en vez de '
    'venir en la capa. Hoy las dos capas traen punto propio.';

-- Frecuencia baja (60 min): la capa casi no se mueve, pero cuando hay
-- operativo -que es justo cuando el dato importa- si se mueve.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    ('aparcaderos', 'Aparcamientos de camiones (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Aparcamiento_Mendoza/FeatureServer/0',
     ARRAY[]::text[], 60, true,
     'Dos capas autenticadas (ClienteSiname): Aparcamiento_Mendoza (12 playas '
     'sobre la RN7, con capacidad y ocupacion) y Aparcamiento_Plan_Invierno_'
     'Neuquén (9 retenes, hoy con capacidad 0). El nombre del servicio de '
     'Neuquén lleva é y debe ir percent-encoded o el portal da 404. No genera '
     'eventos: escribe en la tabla `aparcaderos`. Los datos vienen viejos '
     '(junio 2025 el mas fresco): ver `actualizado`. Sin LLM.')
ON CONFLICT (clave) DO NOTHING;
