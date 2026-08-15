-- weather_samples: la clave pasa de la posicion EN LA LISTA a la posicion REAL.
--
-- Problema: `UNIQUE (corredor, punto_idx, medido_en)` usaba `punto_idx`, que es
-- el indice del punto dentro de la traza del corredor. Si se edita la traza (y
-- en la Etapa 6 se reemplazan todas por las del IGN) los puntos se reindexan:
-- la muestra del punto 5 de ayer pasa a compararse con otro lugar y la serie
-- historica se corrompe en silencio, sin error ni conflicto.
--
-- Solucion: clavar la serie a la coordenada. `lat_r`/`lon_r` son `lat`/`lon`
-- redondeadas a 4 decimales (~11 m), que es la misma precision con la que se
-- le piden los puntos a Open-Meteo (`sources/clima/fuente.py`, `_parametros`),
-- asi que dos pedidos del mismo punto caen siempre en la misma clave. Son
-- columnas GENERATED: no se pueden desincronizar de `lat`/`lon` ni hay que
-- acordarse de escribirlas desde el codigo.
--
-- `corredor` y `punto_idx` quedan como metadato (para filtrar y para el
-- dashboard), no como clave.

ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS lat_r numeric(7, 4)
        GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    ADD COLUMN IF NOT EXISTS lon_r numeric(7, 4)
        GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED;

-- Filas que la clave vieja dejaba repetidas: el mismo punto geografico
-- compartido por varias lineas de traza (p.ej. el arranque de los 3 accesos de
-- c3 en el Obelisco) se guardaba una vez por `punto_idx`. No se pierde
-- informacion: son la misma medicion de Open-Meteo, mismo lugar y misma hora,
-- con valores identicos. Nos quedamos con la de menor `id` (la primera vista).
DELETE FROM weather_samples w
 WHERE EXISTS (
       SELECT 1 FROM weather_samples o
        WHERE o.lat_r = w.lat_r
          AND o.lon_r = w.lon_r
          AND o.medido_en = w.medido_en
          AND o.id < w.id
 );

ALTER TABLE weather_samples
    DROP CONSTRAINT IF EXISTS weather_samples_corredor_punto_idx_medido_en_key;

ALTER TABLE weather_samples
    ADD CONSTRAINT weather_samples_posicion_medido_en_key
    UNIQUE (lat_r, lon_r, medido_en);

CREATE INDEX IF NOT EXISTS ix_weather_samples_corredor_medido_en
    ON weather_samples (corredor, medido_en DESC);

COMMENT ON COLUMN weather_samples.lat_r IS
    'lat redondeada a 4 decimales (~11 m). Parte de la clave: identifica el '
    'punto por su posicion real y no por su indice en la traza.';
COMMENT ON COLUMN weather_samples.lon_r IS
    'lon redondeada a 4 decimales (~11 m). Ver lat_r.';
COMMENT ON COLUMN weather_samples.punto_idx IS
    'Indice del punto en la traza del corredor al momento de la captura. Solo '
    'metadato: cambia si se edita la traza, por eso no es parte de la clave.';
