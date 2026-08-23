-- 138_direccion_viento.sql
--
-- DE DONDE VIENE EL VIENTO. SIN ESTO, NO HAY VIENTO TRANSVERSAL.
--
-- EL PROBLEMA
-- Para un semirremolque con lona, lo que lo vuelca no es la velocidad de la
-- rafaga: es la componente TRANSVERSAL a la calzada. Un tramo norte-sur con
-- zonda del oeste a 100 km/h es un problema serio; el mismo viento sobre un
-- tramo este-oeste es casi nada. Hoy el motor los trata igual, porque
-- `weather_samples` guarda `rafaga_kmh` y `viento_kmh` y NINGUNA columna de
-- direccion.
--
--     crosswind = rafaga x |sin(theta_viento - theta_tramo)|
--
-- La otra mitad de esa formula ya existe: `red_vial.geom` es `ST_LineString` y
-- `ST_Azimuth` devuelve el rumbo del tramo (verificado: RN60 -> 331,6 grados,
-- RN64 -> 235,6). Falta el angulo del viento, y esta columna lo trae.
--
-- POR QUE NO HIZO FALTA CAMBIAR DE PROVEEDOR
-- Se evaluo consumir los datos abiertos de ECMWF directo (IFS/AIFS 0,25 grados,
-- GRIB2, gratis y redistribuible), que traen `10u`/`10v`. Existen y funcionan
-- --- se verifico que el rango de bytes deja bajar un solo campo: HTTP 206,
-- 647.627 bytes exactos de un archivo de 129 MB. Pero exigiria `cfgrib` +
-- `eccodes` (libreria C) en una maquina de 8 GB, y el MISMO modelo llega por
-- Open-Meteo con `models=ecmwf_ifs025`, que ya devuelve `wind_direction_10m`.
-- Verificado el 2026-08-23. Ninguna dependencia nueva.
--
-- QUE **NO** HACE: no rellena hacia atras. Las filas ya cargadas quedan con la
-- direccion en NULL, y sin direccion el crosswind NO se calcula --- la
-- abstencion es la falla segura, el mismo criterio que `factor_nieve_por_altura`
-- usa cuando falta la elevacion. Inventar un angulo seria inventar el riesgo.

ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS direccion_viento_grados smallint;

-- Grados meteorologicos: 0 = viento DEL norte, 90 = del este. Es la convencion
-- de Open-Meteo y de ECMWF, y la misma que espera `ST_Azimuth` para comparar.
ALTER TABLE weather_samples
    ADD CONSTRAINT weather_samples_direccion_valida
    CHECK (direccion_viento_grados IS NULL
           OR direccion_viento_grados BETWEEN 0 AND 359);

COMMENT ON COLUMN weather_samples.direccion_viento_grados IS
    'De donde VIENE el viento, en grados meteorologicos (0 = del norte, 90 = del '
    'este). Habilita la componente transversal a la calzada, que es lo que voltea '
    'un camion --- no la velocidad. NULL cuando la fuente no la informa, y con '
    'NULL el crosswind no se calcula en vez de suponerse.';
