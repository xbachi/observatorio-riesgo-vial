-- weather_samples: el pronostico deja de pisarse con la observacion.
--
-- Problema: Open-Meteo se consulta con `past_hours=3&forecast_hours=6`, o sea
-- que cada corrida trae 3 horas ya observadas y 6 horas pronosticadas. La
-- clave era `(lat_r, lon_r, medido_en)`: cuando la corrida siguiente traia la
-- MISMA hora ya observada, el UPSERT pisaba la prediccion con la observacion.
-- Se perdia lo unico que permite medir si el pronostico acierta, que es la
-- base del backtest: no se podia responder "¿cuanto se habia pronosticado para
-- las 18:00 y cuanto llovio en realidad?".
--
-- ---------------------------------------------------------------------------
-- DECISION: misma tabla, con el INSTANTE DE EMISION en la clave
-- ---------------------------------------------------------------------------
-- La alternativa era una tabla aparte de pronosticos. Se descarto porque:
--   * las dos filas tienen exactamente las mismas columnas (son la misma
--     variable de la misma API en el mismo punto y la misma hora), asi que una
--     segunda tabla seria una copia de la primera y toda consulta de
--     verificacion terminaria en un JOIN entre dos tablas identicas;
--   * la unica pregunta que importa ("pronosticado vs. observado") sale de un
--     self-join sobre `(lat_r, lon_r, medido_en)`, que es un solo indice;
--   * el pipeline escribe las dos cosas en la misma pasada (una corrida trae
--     las 9 horas juntas): partirlas obligaria a dos upserts distintos sobre el
--     mismo JSON.
--
-- `capturado_en` NO sirve como clave: es `now()` fila por fila, o sea que
-- cambia dentro de una misma corrida y reescribir la misma corrida duplicaria
-- filas en vez de actualizarlas. Se agrega `emitido_en`: la hora de la corrida
-- truncada a la hora en punto, igual para todas las filas del mismo documento.
-- Es ademas el instante que SEPARA pasado de futuro, y por eso alcanza para
-- derivar solo `es_pronostico`, sin que el codigo pueda desincronizarlo (misma
-- idea que `lat_r`/`lon_r` en la migracion 015).
--
-- ---------------------------------------------------------------------------
-- RETENCION
-- ---------------------------------------------------------------------------
-- Volumen: 59 puntos x 9 horas x 8 corridas/dia = 4.248 filas/dia (~1,55 M al
-- año), de las cuales 1.416/dia son observacion (24 h x 59 puntos: cada hora se
-- observa una sola vez) y 2.832/dia son pronostico (cada hora se pronostica en
-- 2 o 3 corridas distintas, con distinta antelacion).
--
-- Politica:
--   * OBSERVACION (`es_pronostico = false`): no se borra nunca. Es la serie
--     historica del clima sobre la red y la verdad contra la que se mide todo
--     lo demas. Crece ~517 k filas/año, que es nada.
--   * PRONOSTICO (`es_pronostico = true`): se conserva 180 dias. Alcanza para
--     medir el sesgo del pronostico sobre dos estaciones completas, que es
--     para lo unico que sirve; un pronostico de hace un año no se vuelve a
--     mirar. Se purga con `SELECT purgar_pronosticos_weather();` (default 180
--     dias), que en regimen deja ~510 k filas de pronostico vivas.
-- La purga NO esta automatizada a proposito: se corre a mano o desde el
-- scheduler cuando el volumen moleste, y borrar pronostico viejo nunca pierde
-- observacion.

ALTER TABLE weather_samples ADD COLUMN IF NOT EXISTS emitido_en timestamptz;

-- Backfill de lo ya cargado: la corrida que escribio la fila es lo unico que
-- sabemos de ella, y `capturado_en` la identifica con precision de hora.
UPDATE weather_samples
   SET emitido_en = date_trunc('hour', capturado_en)
 WHERE emitido_en IS NULL;

ALTER TABLE weather_samples ALTER COLUMN emitido_en SET NOT NULL;

-- Derivada, no escrita por el codigo: la hora corriente y las siguientes son
-- prediccion; las anteriores a la emision ya pasaron y son observacion.
ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS es_pronostico boolean
        GENERATED ALWAYS AS (medido_en >= emitido_en) STORED;

ALTER TABLE weather_samples
    DROP CONSTRAINT IF EXISTS weather_samples_posicion_medido_en_key;

ALTER TABLE weather_samples
    ADD CONSTRAINT weather_samples_posicion_hora_emision_key
    UNIQUE (lat_r, lon_r, medido_en, emitido_en);

-- Para el self-join pronostico vs. observacion sobre el mismo punto y hora.
CREATE INDEX IF NOT EXISTS ix_weather_samples_punto_hora
    ON weather_samples (lat_r, lon_r, medido_en);

-- Para que la purga no escanee la tabla entera.
CREATE INDEX IF NOT EXISTS ix_weather_samples_pronostico_emision
    ON weather_samples (emitido_en) WHERE es_pronostico;

COMMENT ON COLUMN weather_samples.emitido_en IS
    'Hora de la corrida que trajo la fila, truncada a la hora en punto. Parte '
    'de la clave: la prediccion de las 15:00 para las 18:00 y la observacion '
    'de las 18:00 conviven como dos filas.';
COMMENT ON COLUMN weather_samples.es_pronostico IS
    'Derivada: medido_en >= emitido_en. true = prediccion (la hora todavia no '
    'habia terminado cuando se pidio), false = observacion.';
COMMENT ON COLUMN weather_samples.capturado_en IS
    'Instante exacto del INSERT/UPDATE de esta fila. Metadato de auditoria: '
    'para identificar la corrida se usa emitido_en.';

CREATE OR REPLACE FUNCTION purgar_pronosticos_weather(dias integer DEFAULT 180)
RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE
    borradas bigint;
BEGIN
    DELETE FROM weather_samples
     WHERE es_pronostico
       AND emitido_en < now() - make_interval(days => dias);
    GET DIAGNOSTICS borradas = ROW_COUNT;
    RETURN borradas;
END;
$$;

COMMENT ON FUNCTION purgar_pronosticos_weather(integer) IS
    'Borra pronosticos emitidos hace mas de `dias` (default 180). Nunca toca '
    'observaciones. Ver la politica de retencion en db/migrations/025.';
