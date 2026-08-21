-- 128_pronostico_pasado_punto_pedido.sql
--
-- LA MISMA TRAMPA QUE LA 126, EN OTRO ENDPOINT. Y ahora ya es un patron.
--
-- La 126 documento que la API de ensemble no devuelve la coordenada pedida sino
-- el punto de la grilla DEL MODELO. Se asumio que era una particularidad de esa
-- capa. No lo es: medido 2026-08-21 contra `previous-runs-api`, se pidio
-- -51.6808,-72.0783 (un pluviometro del INA) y respondio -51.704746,-72.131165.
--
-- O sea: **todo endpoint de Open-Meteo snapea a la grilla de su modelo**, y
-- cualquier tabla nuestra que guarde solo la coordenada de la respuesta pierde
-- para siempre la relacion con el punto por el que se pregunto.
--
-- CONSECUENCIA MEDIDA
-- La verificacion del pronostico contra pluviometros
-- (`sources/pronostico_pasado/verificacion.py`) une por `(lat_r, lon_r)` con
-- `weather_samples`. Con la coordenada snapeada ese join da **cero pares**: no
-- "el pronostico no acierta", sino que no hay con que compararlo. Un cero por
-- join fallido y un cero por falta de destreza se ven exactamente igual en una
-- planilla, y esa es la peor clase de error que puede tener una verificacion.
--
-- LA SOLUCION ES LA MISMA QUE LA 126, a proposito: se guardan LAS DOS
-- coordenadas. Reescribir la del modelo con la nuestra seria mentir sobre de
-- donde sale el numero; tirar la nuestra es lo que rompio el join.
--
-- Y la correspondencia se hace POR POSICION en la respuesta, nunca por
-- cercania: aparear por distancia es adivinar, y con estaciones a pocos km
-- adivinaria mal justo donde mas importa.

BEGIN;

ALTER TABLE pronostico_pasado
    ADD COLUMN IF NOT EXISTS lat_pedida double precision,
    ADD COLUMN IF NOT EXISTS lon_pedida double precision;

CREATE INDEX IF NOT EXISTS ix_pronostico_pasado_punto_pedido
    ON pronostico_pasado (round(lat_pedida::numeric, 4),
                          round(lon_pedida::numeric, 4),
                          variable, medido_en, dias_de_anticipo);

COMMENT ON COLUMN pronostico_pasado.lat IS
    'Latitud del punto de grilla DEL MODELO, tal como la devuelve la API. NO es '
    'la coordenada por la que se pregunto: ver lat_pedida.';
COMMENT ON COLUMN pronostico_pasado.lat_pedida IS
    'Latitud por la que se pidio: la celda de `celdas_clima` o, con '
    '`--en-estaciones`, la estacion que mide de verdad. Es la unica forma de '
    'unir esta tabla con `weather_samples` para verificar el pronostico contra '
    'un instrumento: unir por (lat, lon) da CERO pares, que se ve igual que un '
    'pronostico sin destreza. NULL en las filas escritas antes de esta '
    'migracion.';
COMMENT ON COLUMN pronostico_pasado.lon_pedida IS
    'Longitud por la que se pidio. Ver lat_pedida.';

-- La clave sigue siendo por punto DEL MODELO, igual que en la 126: dos puntos
-- pedidos que caen en la misma celda del modelo reciben exactamente el mismo
-- valor, y duplicar la fila para conservar de cual de los dos pedidos vino
-- seria guardar el mismo numero dos veces. Gana el ultimo escrito.
--
-- ESO TIENE UN COSTO QUE HAY QUE DECIR: dos estaciones cercanas que caen en la
-- misma celda comparten fila, asi que la verificacion las cuenta UNA vez y no
-- dos. Es lo correcto -- el pronostico es el mismo para las dos y contarlo dos
-- veces inflaria la muestra sin agregar informacion -- pero significa que
-- `pares comparables` puede ser menor que la cantidad de estaciones.

COMMIT;
