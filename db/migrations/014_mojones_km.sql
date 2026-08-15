-- Mojones kilometricos de la red vial NACIONAL.
--
-- Origen: capa publica `Hosted/kmRutaNacionales/FeatureServer/0` del portal
-- ArcGIS del Ministerio de Seguridad (gis.minseg.gob.ar). 27.143 puntos, sin
-- token. Ver docs/siname.md (apendice 1) y ingest/sources/siname/MOJONES.md.
--
-- Es dato ESTATICO: los mojones no se mueven. Por eso no es una `source` ni
-- tiene corrida periodica: se carga una sola vez con `uv run cli.py mojones
-- cargar` y se vuelve a correr solo si el organismo publica una version nueva.
--
-- Para que sirve: Vialidad Nacional y la Policia Caminera de Cordoba informan
-- "corte parcial en el km 692 de la RN3" sin coordenadas. Esta tabla convierte
-- ruta + km en una posicion real, sin geocodificar ni inventar nada.
CREATE TABLE IF NOT EXISTS mojones_km (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ruta        text NOT NULL,
    km          numeric NOT NULL,
    geom        geography(POINT, 4326) NOT NULL,
    distrito    text,
    id_externo  text,
    cargado_en  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (ruta, km, id_externo)
);

COMMENT ON TABLE mojones_km IS
    'Mojones km de rutas nacionales (capa publica kmRutaNacionales del portal '
    'gis.minseg.gob.ar). Dato estatico: se carga con `cli.py mojones cargar`.';
COMMENT ON COLUMN mojones_km.ruta IS
    'Ruta en nuestra convencion (RN3, RN9...). Los codigos no numericos de DNV '
    '(A002, 1S40, V143, 24CA: accesos y variantes) se guardan tal cual en '
    'mayusculas y no matchean con lo que reportan las fuentes.';
COMMENT ON COLUMN mojones_km.km IS 'Campo `progresiva` de la capa, en kilometros.';
COMMENT ON COLUMN mojones_km.id_externo IS 'Campo `id_mojon` de la capa.';

CREATE INDEX IF NOT EXISTS ix_mojones_km_ruta_km ON mojones_km (ruta, km);
CREATE INDEX IF NOT EXISTS ix_mojones_km_geom ON mojones_km USING GIST (geom);

-- Marca que la geometria del evento NO vino de la fuente: la derivamos nosotros
-- de `mojones_km` a partir de ruta + km (ver core/dedup.py). Sirve para no
-- confundir en el mapa una posicion informada con una posicion deducida.
ALTER TABLE events ADD COLUMN IF NOT EXISTS geom_derivada boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN events.geom_derivada IS
    'true si `geom` se completo con mojones_km (ruta + km) y no la informo la fuente.';
