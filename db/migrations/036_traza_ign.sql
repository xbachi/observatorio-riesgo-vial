-- traza_ign: la traza de la red vial NACIONAL publicada por el IGN, y el
-- campo que dice DE DONDE salio la geometria de cada tramo de `red_vial`.
--
-- ---------------------------------------------------------------------------
-- QUE PROBLEMA RESUELVE (y cual NO)
-- ---------------------------------------------------------------------------
-- `red_vial` arma la red nacional cortando la capa `mojones_km` de DNV cada
-- 10 km (ver 024). Esa capa tiene huecos: 511 de los 3.618 tramos nacionales
-- (14 %) quedaron con `geom` en NULL porque en su rango no hay 2 mojones. Un
-- tramo sin geometria es un punto ciego: el matching evento->tramo es
-- mayoritariamente por `ST_DWithin` sobre `geom`, asi que a ese tramo no se le
-- puede colgar ningun evento y el motor de probabilidad nunca va a decir nada
-- sobre el.
--
-- El IGN publica la traza de la red nacional en un WFS abierto
-- (`ign:vial_nacional`, 2.738 MultiLineString, EPSG:4326, sin credenciales).
-- Esa capa tiene la POLILINEA pero NO tiene progresiva: su esquema real es
-- `gid, geom, rtn, typ, rst, hct, fdc, sag` y ninguno de esos campos es un
-- kilometraje (ver ingest/sources/red_vial/FUENTE_IGN.md).
--
-- Por eso esta migracion hace DOS cosas distintas, y conviene no confundirlas:
--
--   1. `traza_ign` guarda la capa tal cual viene, por ruta. Es la traza de la
--      RUTA COMPLETA, sin kilometraje. Sirve para dibujar y para cortar, no
--      para ubicar un km por si sola.
--
--   2. `red_vial.origen_geom` dice de que capa salio la geometria de cada
--      tramo. Antes esa informacion estaba implicita en `origen`, pero
--      `origen` es parte de la clave unica del tramo: cambiarlo crearia una
--      fila nueva con otro `id` y hay FK desde `amenazas`. La geometria se
--      completa con UPDATE sobre el mismo `id`; el que cambia es `origen_geom`.
--
-- ---------------------------------------------------------------------------
-- LO QUE NO SE HACE: inventar la progresiva sobre la traza
-- ---------------------------------------------------------------------------
-- La tentacion obvia es medir la traza completa del IGN de punta a punta y
-- decir "el km 680 esta al 680/L de la linea". Eso es INVENTAR la progresiva y
-- va en contra de la regla del proyecto (nunca inferir km):
--   * el largo de la traza del IGN no es la progresiva de DNV (repavimentacio-
--     nes, variantes y "km ficticios" corren la progresiva sin corregir la
--     geometria);
--   * la capa viene fragmentada (la RN3 son 151 features) y el orden de los
--     pedazos no es el orden de la progresiva;
--   * hay rutas en dos provincias con progresivas que no arrancan en 0.
--
-- Lo que SI se hace es cortar la traza ENTRE DOS MOJONES REALES: un tramo sin
-- geometria se rellena solo si existe un mojon oficial antes y otro despues, y
-- si el largo de la traza del IGN entre esos dos mojones COINCIDE con la
-- diferencia de progresivas. Esa coincidencia es la evidencia de que la traza y
-- las progresivas hablan de la misma ruta y de la misma distancia; sin ella no
-- se rellena nada. Es el mismo principio que `core.geo.posicion_interpolada`
-- (interpolar entre dos mojones que encierran el km, ver el comentario de
-- `UMBRAL_MOJON_KM`), pero siguiendo la traza real en vez de la recta entre
-- mojones, con lo cual el resultado es MAS preciso, no menos.
--
-- El detalle de los umbrales esta en `ingest/sources/red_vial/ign.py`.
-- Consecuencia medida: la mayoria de los 511 huecos NO se puede cerrar, porque
-- no son huecos chicos sino vacios enormes de la capa de mojones (la RN40 no
-- tiene mojones entre el km 386 y el 935). Esos quedan documentados como
-- huecos, con la traza de la ruta disponible en `traza_ign`.

CREATE TABLE IF NOT EXISTS traza_ign (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    capa         text NOT NULL,
    gid          integer NOT NULL,
    ruta         text NOT NULL,
    rtn_original text,
    fdc          text,
    geom         geography(MULTILINESTRING, 4326) NOT NULL,
    largo_km     numeric,
    cargado_en   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT traza_ign_feature_unico UNIQUE (capa, gid, ruta)
);

COMMENT ON TABLE traza_ign IS
    'Traza de la red vial publicada por el WFS abierto del IGN '
    '(https://wms.ign.gob.ar/geoserver/ows). Es geometria SIN progresiva: la '
    'capa no publica kilometraje. Se carga con `cli.py red-vial ign`.';
COMMENT ON COLUMN traza_ign.capa IS
    'Capa del WFS de la que salio el feature (`ign:vial_nacional`).';
COMMENT ON COLUMN traza_ign.gid IS
    'Identificador del feature en la capa del IGN. Junto con `capa` y `ruta` '
    'forma la clave: un feature de una concurrencia ("9-34") se guarda una vez '
    'por cada ruta que comparte esa calzada.';
COMMENT ON COLUMN traza_ign.ruta IS
    'Ruta en nuestra convencion, normalizada con core.geo.normalizar_ruta. '
    'El campo `rtn` del IGN viene como numero pelado ("9") o como codigo de '
    'DNV ("A008", "1V09"), y a veces como concurrencia ("9-34").';
COMMENT ON COLUMN traza_ign.rtn_original IS
    'El valor crudo de `rtn` tal como lo publica el IGN, para poder auditar la '
    'normalizacion sin volver a bajar la capa.';
COMMENT ON COLUMN traza_ign.geom IS
    'MultiLineString en EPSG:4326 tal como la publica el IGN. NO tiene '
    'progresiva asociada: no se puede ubicar un km sobre ella sin anclarla a '
    'mojones reales.';

CREATE INDEX IF NOT EXISTS ix_traza_ign_ruta ON traza_ign (ruta);
CREATE INDEX IF NOT EXISTS ix_traza_ign_geom ON traza_ign USING GIST (geom);

-- Origen de la GEOMETRIA del tramo, que no es lo mismo que el origen del
-- TRAMO (`red_vial.origen`, parte de la clave unica y por lo tanto inmutable).
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS origen_geom text;

COMMENT ON COLUMN red_vial.origen_geom IS
    'De que capa salio la `geom` del tramo: `mojones_km` / `rutas_ra:<fdc>` '
    '(la misma capa que definio el tramo) o `ign:vial_nacional` (relleno de un '
    'hueco de mojones, cortando la traza del IGN entre dos mojones reales). '
    'NULL cuando el tramo no tiene geometria. Se separa de `origen` porque '
    '`origen` es parte de la clave del tramo y los `id` no se pueden mover '
    '(hay FK desde `amenazas`): la geometria se completa con UPDATE.';

-- Backfill: los tramos que ya tienen geometria la sacaron de su propia capa.
UPDATE red_vial SET origen_geom = origen WHERE geom IS NOT NULL AND origen_geom IS NULL;

CREATE INDEX IF NOT EXISTS ix_red_vial_origen_geom ON red_vial (origen_geom);
