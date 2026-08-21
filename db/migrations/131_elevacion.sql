-- 131_elevacion.sql
--
-- LA ALTURA, QUE ES LO QUE SEPARA EL PASO CORDILLERANO DEL CAMINO DEL VALLE.
--
-- EL PROBLEMA MEDIDO
-- `clima_nieve` se lleva al tramo por `tramo_celda_clima`, con un radio de 30 km
-- sobre una grilla de 0,35 grados. En la cordillera esa celda cubre a la vez un
-- paso a 3.500 m y un camino de valle a 1.200 m, y hoy los dos reciben
-- exactamente el mismo pronostico de nieve. De las 154 amenazas WATCH+ que el
-- motor infiere SOLO de medicion (2026-08-21), 47 son de nieve y son las unicas
-- 11 que llegan a WARNING: o sea que este es el error que mas pesa sobre lo
-- unico que el sistema produce y que no existe en ninguna fuente.
--
-- QUE **NO** SE HACE: inventar un umbral de altura ("arriba de 2.000 m nieva").
-- Seria exactamente lo que este proyecto no hace con umbrales.
--
-- QUE SE HACE: usar el GRADIENTE TERMICO VERTICAL ESTANDAR (6,5 grados C por
-- km), que es fisica de atmosfera y no un numero nuestro, junto con dos datos
-- que la propia fuente publica:
--   * `elevation` de la celda, que Open-Meteo devuelve en CADA respuesta
--     (verificado 2026-08-21: 3.532 m en -32,83/-70,08, Cristo Redentor);
--   * `temperature_2m`, que ya se ingiere en `weather_samples`.
-- Con eso: T_tramo ~= T_celda - 6,5 * (elev_tramo - elev_celda) / 1000.
-- Si a la altura del tramo la temperatura queda claramente sobre cero, lo que la
-- celda llama nieve es lluvia ahi. Ningun numero de esa cuenta lo elegimos.
--
-- POR QUE `celdas_clima.elevacion_m` TAMBIEN, Y NO SOLO LA DEL TRAMO
-- Porque la cuenta es una DIFERENCIA. Sin la elevacion del modelo escrita en
-- algun lado, la correccion depende de un dato que llega en cada respuesta y no
-- queda persistido: manana no se puede reconstruir por que se atenuo una
-- amenaza, que es justo la pregunta que un backtest le hace al motor.
--
-- ESTA MIGRACION SOLO ABRE LAS COLUMNAS. La carga es `cli.py red-vial elevacion`
-- y el uso en el peso de nieve es un paso aparte y posterior, con su propia
-- evidencia escrita: agregar la columna no cambia nada de lo que hoy se publica.

BEGIN;

ALTER TABLE red_vial
    ADD COLUMN IF NOT EXISTS elevacion_m numeric(6,1),
    ADD COLUMN IF NOT EXISTS elevacion_origen text;

COMMENT ON COLUMN red_vial.elevacion_m IS
    'Altura sobre el nivel del mar del PUNTO MEDIO del tramo, en metros. Un '
    'tramo de 10 km en montana no tiene una sola altura: este numero es el del '
    'centro y NO describe el perfil. Alcanza para separar un paso de un valle '
    'dentro de la misma celda de 0,35 grados, que es para lo unico que se usa.';
COMMENT ON COLUMN red_vial.elevacion_origen IS
    'De donde salio la altura (`open-meteo`). NULL = sin cargar. Es una columna '
    'y no una constante porque el dia que se cargue de un DEM propio hay que '
    'poder distinguir las dos, igual que `provincia_origen` distingue `fdc` de '
    '`geom`.';

ALTER TABLE celdas_clima
    ADD COLUMN IF NOT EXISTS elevacion_m numeric(6,1);

COMMENT ON COLUMN celdas_clima.elevacion_m IS
    'Altura que el MODELO le asigna a esta celda, tal como la devuelve '
    'Open-Meteo en el campo `elevation` de cada respuesta. No es la altura real '
    'del terreno: es la del modelo, y es esa la que hay que usar para corregir '
    'su propia temperatura. Se persiste porque la correccion es una DIFERENCIA '
    'contra red_vial.elevacion_m, y sin este numero escrito no se puede '
    'reconstruir despues por que se atenuo una amenaza.';

-- El unico acceso que importa: "traeme los tramos sin altura para cargarlos".
CREATE INDEX IF NOT EXISTS ix_red_vial_sin_elevacion
    ON red_vial (id) WHERE elevacion_m IS NULL;

COMMIT;
