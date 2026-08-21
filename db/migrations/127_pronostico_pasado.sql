-- 127_pronostico_pasado.sql
--
-- QUE DECIA EL PRONOSTICO ANTES. Es la pieza que le falta al backtest.
--
-- EL PROBLEMA
-- `core/backtest.py` puede preguntar si el motor acerto, pero sobre el pasado
-- solo puede mirar lo que capturamos EN VIVO. `weather_samples` guarda el
-- pronostico con su `emitido_en`, si -- pero solo desde que la fuente `clima`
-- existe y solo en las horas en que el scheduler corrio. Para todo lo anterior,
-- y para cada hueco, la pregunta "cuando el motor dijo WATCH a 24 h, que decia
-- el pronostico en ese momento" NO TIENE RESPUESTA. Y sin esa respuesta no se
-- puede separar un error del MOTOR de un error del PRONOSTICO, que son dos
-- cosas distintas y se arreglan distinto.
--
-- Es exactamente el mismo agujero que `event_revisiones` (053) tapo para los
-- eventos: sin historial de lo que sabiamos, no se puede responder "que sabia
-- el sistema en el momento T", que es la pregunta que define un backtest.
--
-- LA FUENTE
-- `previous-runs-api.open-meteo.com`: para cada hora devuelve el valor del mejor
-- pronostico y, ademas, lo que decia la corrida de hace 1, 2, ... 8 dias.
-- Medido 2026-08-21: `past_days=180` responde 4.344 horas, y los ocho niveles de
-- anticipo existen.
--
-- Ejemplo real del mismo pedido, punto de Santa Fe, 2026-08-18 12:00:
--   mejor estimacion  1,9 mm
--   corrida de 1 dia antes  0,1 mm
--   corrida de 2 dias antes 0,0 mm
--   corrida de 3 dias antes 0,7 mm
-- O sea: a 24 h de anticipo el pronostico se perdio esa lluvia. Eso es
-- exactamente lo que hay que poder medir antes de vender una anticipacion.
--
-- POR QUE `dias_de_anticipo` Y NO UN `emitido_en`
-- Seria natural convertirlo a timestamp y meterlo en `weather_samples`, que ya
-- tiene `emitido_en` y convive prediccion con observacion. NO se hace, y la
-- razon no es de comodidad:
--
--   La API publica el anticipo en DIAS, no la hora de inicializacion de la
--   corrida. Convertirlo a un `emitido_en` exige inventar esa hora. Y
--   `emitido_en` no es un campo cualquiera en este proyecto: es la mitad de la
--   clave de `weather_samples`, el eje que separa "cuando pasa" de "cuando lo
--   supimos" y el que decide `es_pronostico`. Meterle una precision fabricada
--   contamina la tabla que el motor lee todos los dias.
--
-- Se guarda la unidad que la fuente publica. Si algun dia publica la hora de
-- inicializacion, se agrega una columna; lo que no se puede es deshacer un
-- numero inventado una vez que quedo escrito.
--
-- `dias_de_anticipo = 0` es la MEJOR estimacion de esa hora, que para una hora
-- ya pasada es practicamente el analisis. Es la vara contra la que se comparan
-- los otros ocho, y por eso entra a la misma tabla y no a otra.
--
-- ESTO NO ES UNA FUENTE DEL SCHEDULER
-- Es un BACKFILL a demanda (`cli.py pronostico-pasado cargar`), como
-- `reanalisis`. Correrlo en cada ciclo seria reescribir lo mismo: el pasado no
-- cambia. Y el volumen obliga a acotarlo -- 2.163 celdas x 180 dias x 24 h x 9
-- anticipos son 84.000 millones de filas, que es absurdo. Por eso el cargador
-- pide SIEMPRE un rango de fechas y un conjunto de celdas, y por defecto usa
-- las celdas donde de verdad paso algo en ese rango: comparar un pronostico con
-- la realidad solo tiene sentido donde hay realidad registrada.

BEGIN;

CREATE TABLE IF NOT EXISTS pronostico_pasado (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente        text NOT NULL,
    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    lat_r         numeric(7,4) GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    lon_r         numeric(7,4) GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED,
    variable      text NOT NULL,
    -- La hora PRONOSTICADA (valid time), no la de emision.
    medido_en     timestamptz NOT NULL,
    dias_de_anticipo smallint NOT NULL,
    valor         numeric(10, 2) NOT NULL,
    capturado_en  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fuente, lat_r, lon_r, variable, medido_en, dias_de_anticipo),
    CONSTRAINT pronostico_pasado_anticipo_valido
        CHECK (dias_de_anticipo BETWEEN 0 AND 15)
);

-- El acceso natural del backtest: "esta celda, esta hora, todos los anticipos".
CREATE INDEX IF NOT EXISTS ix_pronostico_pasado_punto_hora
    ON pronostico_pasado (lat_r, lon_r, variable, medido_en, dias_de_anticipo);
-- Y el barrido por ventana de fechas al armar una corrida de backtest.
CREATE INDEX IF NOT EXISTS ix_pronostico_pasado_medido
    ON pronostico_pasado (medido_en);

COMMENT ON TABLE pronostico_pasado IS
    'Que decia el pronostico N dias antes, por celda y por hora. MEDICION: no '
    'produce observations ni events y no entra al motor. Existe para el '
    'backtest: sin esto no se puede separar un error del motor de un error del '
    'pronostico. Se llena con `cli.py pronostico-pasado cargar`, no con el '
    'scheduler. Ver el encabezado de la migracion 127.';
COMMENT ON COLUMN pronostico_pasado.dias_de_anticipo IS
    'Cuantos dias ANTES de la hora pronosticada se emitio la corrida que dio '
    'este valor. 0 = la mejor estimacion disponible para esa hora (para una '
    'hora pasada, practicamente el analisis): es la vara contra la que se '
    'comparan los demas. Se guarda en DIAS y no como un `emitido_en` porque la '
    'API publica dias, no la hora de inicializacion de la corrida: convertirlo '
    'exigiria inventar esa hora, y `emitido_en` es un eje load-bearing de este '
    'proyecto. Ver el encabezado de la migracion.';
COMMENT ON COLUMN pronostico_pasado.medido_en IS
    'La hora PRONOSTICADA (valid time). No es cuando se emitio el pronostico ni '
    'cuando lo bajamos nosotros.';
COMMENT ON COLUMN pronostico_pasado.valor IS
    'En la unidad nativa de la variable de Open-Meteo (mm para precipitation, '
    'km/h para wind_gusts_10m...). No se normaliza a las columnas de '
    'weather_samples a proposito: esta tabla no la lee el motor.';

COMMIT;
