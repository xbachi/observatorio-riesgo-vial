-- 139_rumbo_tramo.sql
--
-- HACIA DONDE APUNTA CADA TRAMO. LA OTRA MITAD DEL VIENTO TRANSVERSAL.
--
-- `red_vial` son 20.345 tramos FIJOS de 10 km, y su geometria no cambia --- por
-- eso el rumbo se calcula una sola vez y se guarda, en vez de resolverlo en cada
-- lectura. Mismo criterio que `evento_tramo` o `tramo_celda_clima`: lo que es
-- funcion pura de la geometria se materializa.
--
-- COMO SE CALCULA
-- `ST_Azimuth(inicio, fin)` sobre la geometria del tramo, en grados. Se usa el
-- punto inicial y el final y no el promedio de los vertices: un tramo de 10 km
-- puede curvarse, pero lo que importa para el viento es la orientacion general
-- del corredor, no el detalle de cada curva.
--
-- ⚠️ EL RUMBO NO ES UN SENTIDO, ES UNA ORIENTACION
-- Un tramo no "va" hacia el norte: esta ORIENTADO norte-sur. Da lo mismo si la
-- geometria se cargo de sur a norte o al reves. Por eso el rumbo se normaliza a
-- [0, 180) --- 331,6 grados y 151,6 describen la misma calzada --- y por eso la
-- formula del crosswind lleva valor absoluto:
--
--     crosswind = rafaga x |sin(theta_viento - theta_tramo)|
--
-- Sin el valor absoluto, el mismo viento daria "peligroso" viniendo del oeste y
-- "nada" viniendo del este sobre la MISMA ruta, que es fisicamente absurdo.
--
-- QUE **NO** HACE: no toca los tramos sin geometria (63 de 20.345 al 2026-08-23).
-- Quedan en NULL y no reciben senial de viento transversal, que es lo correcto:
-- sin saber como esta orientada la calzada no hay componente que calcular.

ALTER TABLE red_vial
    ADD COLUMN IF NOT EXISTS rumbo_grados smallint;

ALTER TABLE red_vial
    ADD CONSTRAINT red_vial_rumbo_es_orientacion
    CHECK (rumbo_grados IS NULL OR rumbo_grados BETWEEN 0 AND 179);

-- Se calcula aca y no en un comando aparte: la geometria ya esta cargada, son
-- 20.345 filas y el calculo es local. Un `red-vial cargar` posterior lo vuelve a
-- dejar en NULL para los tramos que reescriba, y ahi si hace falta recalcular.
UPDATE red_vial
   SET rumbo_grados = (
           (degrees(ST_Azimuth(
                ST_StartPoint(geom::geometry),
                ST_EndPoint(geom::geometry)
            ))::int % 180) + 180
       ) % 180
 WHERE geom IS NOT NULL
   AND ST_StartPoint(geom::geometry) IS DISTINCT FROM ST_EndPoint(geom::geometry);

COMMENT ON COLUMN red_vial.rumbo_grados IS
    'Orientacion del tramo en grados, normalizada a [0,180): un tramo no tiene '
    'sentido, tiene orientacion, y 331 grados describe la misma calzada que 151. '
    'Con la direccion del viento da la componente transversal, que es lo que '
    'voltea un camion. NULL sin geometria: sin orientacion no hay nada que calcular.';
