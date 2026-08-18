-- 095_provincias.sql
--
-- LAS 24 PROVINCIAS, DEL WFS PÚBLICO DEL IGN. SIN CREDENCIAL.
--
-- ===========================================================================
-- QUÉ PROBLEMA RESUELVE, Y SON DOS
-- ===========================================================================
-- 1. **`red_vial.provincia` es NULL en 13.886 de 20.345 tramos** (y en 10.268
--    de los 16.727 provinciales). CLAUDE.md lo enuncia como el motivo de que la
--    regionalización de umbrales tenga que pasar por las zonas del SMN.
--
--    Hasta hoy la provincia salía de `PROVINCIA_POR_FDC`, un diccionario a mano
--    en `sources/red_vial/carga.py` que traduce el acrónimo del organismo que
--    publicó la traza ("IDECOR" -> Córdoba). Cubre 10 de los 20 acrónimos, y
--    los que faltan son justo los ilegibles: "AVP", "UNIDE", "DPV". Adivinarlos
--    sería inventar.
--
--    Con esta capa la provincia sale de la GEOMETRÍA, que es un hecho y no una
--    interpretación de una sigla.
--
-- 2. **La identidad de las rutas provinciales.** "RP2" nombra la RP2 de cada
--    provincia: 11.235 de 20.345 tramos comparten clave `(ruta, km_desde)` con
--    otro, peor caso 17. La guarda de `dedup.son_mismo_evento` exige la
--    provincia de las DOS partes para separar, así que sin provincia no separa
--    nada. Ver `docs/independencia_siname.md` §4.
--
-- ===========================================================================
-- POR QUÉ EL IGN Y NO EL PORTAL
-- ===========================================================================
-- `gis.minseg.gob.ar/.../Provincias_Regiones` existe y pide token. El WFS del
-- IGN (`wms.ign.gob.ar/geoserver/ows`, capa `ign:provincia`) devuelve las
-- mismas 24 entidades **sin credencial** — verificado el 2026-08-18: 200,
-- `numberMatched="24"`, con `nam` (nombre corto), `fna` (nombre completo) e
-- `in1` (código INDEC). Es el mismo criterio que se aplicó a la traza
-- provincial y a los pasos fronterizos: si hay puerta pública, se usa la
-- pública.
--
-- ===========================================================================
-- LO QUE NO HACE
-- ===========================================================================
-- No reemplaza a `zonas_smn`. Una provincia NO es una región de umbrales: el
-- SMN distingue cordillera de llanura DENTRO de la misma provincia, que es
-- exactamente por qué existen las 168 zonas. Esta tabla contesta "¿en qué
-- provincia está este tramo?", no "¿qué umbral le aplica?".

CREATE TABLE IF NOT EXISTS provincias (
    in1         text PRIMARY KEY,
    nombre      text NOT NULL,
    nombre_completo text,
    geom        geography(MultiPolygon, 4326) NOT NULL,
    cargada_en  timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE provincias IS
    'Las 24 provincias (23 + CABA) del WFS publico del IGN (ign:provincia). '
    'SIN credencial. Sirve para resolver `red_vial.provincia` por geometria en '
    'vez de por el acronimo del organismo que publico la traza. NO reemplaza a '
    '`zonas_smn`: una provincia no es una region de umbrales.';

COMMENT ON COLUMN provincias.in1 IS
    'Codigo INDEC de la provincia, tal cual lo publica el IGN. Es la clave '
    'porque el nombre cambia de forma segun la fuente ("Chaco" / "Provincia '
    'del Chaco") y el codigo no.';

CREATE INDEX IF NOT EXISTS ix_provincias_geom ON provincias USING gist (geom);
CREATE INDEX IF NOT EXISTS ix_provincias_nombre ON provincias (nombre);

-- ---------------------------------------------------------------------------
-- De dónde salió la provincia de cada tramo
-- ---------------------------------------------------------------------------
-- `red_vial.provincia` ya existía y se llenaba (a medias) desde el acrónimo.
-- Esta columna dice CÓMO se resolvió cada fila, para que no se confunda una
-- provincia deducida de una sigla con una calculada contra el polígono:
--   `fdc`      - del diccionario `PROVINCIA_POR_FDC` (lo que había)
--   `geom`     - `ST_Intersects` contra `provincias` (lo que se agrega)
--   NULL       - sin resolver
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS provincia_origen text;

COMMENT ON COLUMN red_vial.provincia_origen IS
    'Como se resolvio `provincia`: `fdc` (diccionario de acronimos), `geom` '
    '(interseccion con `provincias`, migracion 095) o NULL si no se resolvio. '
    'Una provincia deducida de una sigla y una calculada contra el poligono no '
    'son la misma afirmacion.';

-- Lo que ya estaba resuelto vino del acrónimo: se rotula antes de tocar nada,
-- para no atribuirle a la geometría un trabajo que no hizo.
UPDATE red_vial
   SET provincia_origen = 'fdc'
 WHERE provincia IS NOT NULL AND provincia_origen IS NULL;
