-- 126_ensemble_clima_celda_pedida.sql
--
-- LA COORDENADA QUE VUELVE NO ES LA QUE SE PIDIO, Y ESO ROMPIA DOS COSAS.
--
-- Medido apenas se corrio la 123 por primera vez (2026-08-21): se pidieron 82
-- celdas de `celdas_clima` (grilla nuestra, 0,35 grados) y volvieron 81 puntos
-- distintos. La API de Open-Meteo NO devuelve la coordenada pedida: devuelve el
-- punto de la grilla DEL MODELO (ECMWF IFS025, 0,25 grados) que la contiene.
-- Se pidio -54.775,-68.075 y respondio -54.75,-68.0.
--
-- Eso es correcto de parte de la API -- el dato es de ese punto de grilla y no
-- de nuestro centroide -- pero rompia dos cosas nuestras:
--
--   1. `umbral_disparo_mm` quedaba SIEMPRE en NULL. El codigo buscaba el
--      disparo por la coordenada de la respuesta y ninguna coincidia con las
--      pedidas. Justo la columna que existe para que la AUSENCIA sea legible
--      ("no se le pregunto" contra "dijo que no llueve") era la que no se
--      llenaba nunca.
--   2. No habia forma de volver de una fila a la celda que la origino. Unir por
--      coordenada no funciona, y dos celdas nuestras pueden caer en el MISMO
--      punto del modelo (por eso 82 -> 81): la relacion es N a 1, no 1 a 1.
--
-- La solucion no es reescribir la coordenada del modelo con la nuestra: eso
-- seria mentir sobre de donde sale el numero. Se guardan LAS DOS.

BEGIN;

ALTER TABLE ensemble_clima
    ADD COLUMN IF NOT EXISTS lat_pedida double precision,
    ADD COLUMN IF NOT EXISTS lon_pedida double precision;

CREATE INDEX IF NOT EXISTS ix_ensemble_clima_celda_pedida
    ON ensemble_clima (round(lat_pedida::numeric, 4), round(lon_pedida::numeric, 4));

COMMENT ON COLUMN ensemble_clima.lat IS
    'Latitud del punto de grilla DEL MODELO (ECMWF IFS025, 0,25 grados), tal '
    'como la devuelve la API. NO es la celda que se pidio: ver lat_pedida.';
COMMENT ON COLUMN ensemble_clima.lat_pedida IS
    'Latitud de la celda de `celdas_clima` por la que se hizo el pedido. La '
    'relacion con (lat, lon) es N a 1: dos celdas nuestras de 0,35 grados '
    'pueden caer en el mismo punto de 0,25 del modelo (medido 2026-08-21: 82 '
    'celdas pedidas -> 81 puntos distintos). Es la unica forma de volver de una '
    'fila a la celda que la origino; unir por (lat, lon) NO funciona. NULL en '
    'las filas escritas antes de esta migracion.';
COMMENT ON COLUMN ensemble_clima.lon_pedida IS
    'Longitud de la celda pedida. Ver lat_pedida.';

-- La clave sigue siendo por punto DEL MODELO y no por celda pedida, a
-- proposito: dos celdas que caen en el mismo punto reciben exactamente los
-- mismos 50 miembros, y guardar dos filas identicas con distinta `lat_pedida`
-- seria duplicar el dato para conservar de cual de los dos pedidos vino, que no
-- le importa a nadie. Gana la ultima que se escribe, que es lo que ya hacia el
-- upsert.

COMMIT;
