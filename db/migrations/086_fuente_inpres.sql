-- 086_fuente_inpres.sql
--
-- Alta de `inpres`: últimos sismos determinados por el Instituto Nacional de
-- Prevención Sísmica. Es MEDICIÓN, no hecho reportado: no genera
-- `observations` ni `events` (igual que `ana`/`clima`/`ina_pluviometros`). La
-- señal "sismo cerca de un tramo de red_vial" para el motor de probabilidad
-- es trabajo posterior, no de esta migración.
--
-- El endpoint supuesto en la tarea original (RSS `ultimos50.xml`) no existe:
-- la investigación real está en `ingest/sources/inpres/FUENTE.md`. El feed
-- real es un XML propio del INPRES, `https://www.inpres.gob.ar/mapa/sismos.xml`,
-- con campos estructurados (lat/lon/magnitud/profundidad numéricos) — mejor
-- de lo previsto, no hizo falta ningún regex sobre texto libre.
--
-- Identidad: `idSismo` (AAAAMMDDHHMMSS en UTC, PK natural del feed) es tanto
-- el `id_externo` como la fuente de `ocurrido_en`; ver el FUENTE.md para por
-- qué NO se usan los campos `fecha`/`hora` (locales, sin año) para la fecha.

CREATE TABLE IF NOT EXISTS sismos (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente          text NOT NULL,
    id_externo      text NOT NULL,
    ocurrido_en     timestamptz NOT NULL,
    lat             double precision,
    lon             double precision,
    geom            geography(POINT, 4326),
    magnitud        numeric(3, 1),
    profundidad_km  numeric(6, 1),
    lugar           text,
    sentido         boolean,
    capturado_en    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fuente, id_externo)
);

CREATE INDEX IF NOT EXISTS ix_sismos_geom ON sismos USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_sismos_ocurrido_en ON sismos (ocurrido_en);

COMMENT ON TABLE sismos IS
    'MEDICIÓN (no hecho reportado ni inferencia): últimos sismos determinados '
    'por el INPRES. No genera observations/events. La señal "sismo cerca de un '
    'tramo" para el motor de probabilidad es trabajo posterior. Ver '
    'ingest/sources/inpres/FUENTE.md.';

COMMENT ON COLUMN sismos.fuente IS
    'Organismo que informa (hoy siempre ''inpres''); junto con id_externo forma '
    'la identidad natural, por si algún día se suma otra red sismológica.';

COMMENT ON COLUMN sismos.id_externo IS
    '`idSismo` del feed de INPRES tal cual (AAAAMMDDHHMMSS, PK natural).';

COMMENT ON COLUMN sismos.ocurrido_en IS
    'Parseado de idSismo (UTC), NO de los campos fecha/hora del feed (locales '
    'ART y sin año). Ver ingest/sources/inpres/FUENTE.md.';

COMMENT ON COLUMN sismos.sentido IS
    '`color_link` del feed == f00/#FF0000 ("sismo sentido en territorio '
    'argentino" según la leyenda de la página xultimos). NULL si el feed no '
    'trajo el campo.';

-- `reuso_comercial`/`redistribucion` (migración 085, aplicada por otra sesión
-- en paralelo mientras se escribía ésta) tienen DEFAULT 'desconocido' NOT
-- NULL: no hace falta columna aparte para que la fila quede en 'desconocido',
-- pero se deja explícito acá para que el motivo quede escrito junto al resto
-- de la licencia y no dependa de que el lector conozca el default.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                      corredores, frecuencia_minutos, activa, notas,
                      licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('inpres',
     'INPRES - Últimos sismos determinados (XML)',
     'rss', 'oficial',
     'https://www.inpres.gob.ar/mapa/sismos.xml',
     '{}', 15, true,
     'Feed XML propio del INPRES (no es el RSS supuesto originalmente, que da '
     '404; ver FUENTE.md). MEDICIÓN pura: extraer() siempre [], las filas van '
     'a `sismos` vía persistir_extra, upsert por (fuente, id_externo) que sólo '
     'reescribe si cambió magnitud/profundidad. No genera observations ni '
     'events. Ver ingest/sources/inpres/FUENTE.md.',
     NULL, true, 'desconocido', 'desconocido')
ON CONFLICT (clave) DO NOTHING;
