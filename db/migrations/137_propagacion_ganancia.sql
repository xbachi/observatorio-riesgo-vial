-- 137_propagacion_ganancia.sql
--
-- EL CRITERIO DE "PICO CLARO" ESTABA MAL PLANTEADO, Y RECHAZABA LOS BUENOS.
--
-- La 136 guardaba `margen`: cuanto le gana la correlacion del maximo a la del
-- desfase VECINO. La idea era descartar curvas planas donde el maximo es ruido.
-- Medido, hace lo contrario de lo que se queria.
--
-- El par Puerto Iguazu -> Corrientes, verificado a mano, tiene esta curva:
--
--     desfase 0   r = 0,8401
--     desfase 3   r = 0,8898
--     desfase 4   r = 0,8950   <- maximo
--     desfase 5   r = 0,8942
--
-- Sube monotona desde el dia 0, hace pico a los 4 dias y baja: es propagacion
-- de manual. Pero le gana a su vecino por 0,0008 y quedaba descartado como
-- "curva plana". El criterio castigaba justamente lo que un rio grande tiene
-- que hacer --- una onda de crecida es ANCHA, y su correlacion cambia despacio
-- entre un dia y el siguiente. Un pico angosto seria el sospechoso, no este.
--
-- EL CRITERIO CORRECTO ES CONTRA EL DESFASE 0, y es ademas la pregunta que el
-- catalogo existe para contestar: **mirar aguas arriba, ¿sirve mas que mirar el
-- mismo dia?** Para Iguazu->Corrientes la ganancia es 0,8950 - 0,8401 = 0,055,
-- inequivoca. Para una curva de verdad plana, esa diferencia es ~0 sin importar
-- que tan ruidoso sea el vecino.
--
-- Se renombra en vez de agregar una columna: `margen` guardaria un numero cuyo
-- nombre miente, y la tabla se reconstruye entera en cada corrida, asi que no
-- hay dato historico que preservar.

-- Se vacia primero: es un catalogo DERIVADO que `cli.py rios propagacion`
-- reconstruye entero, y las filas que hay se calcularon con el criterio viejo
-- --- incluidas las que tienen 2 dias en comun y violarian el CHECK de abajo.
-- Recalcular es una corrida de dos minutos; conservar filas medidas con un
-- criterio que se acaba de declarar mal seria peor que no tener ninguna.
DELETE FROM propagacion_rio;

ALTER TABLE propagacion_rio RENAME COLUMN margen TO ganancia_vs_0;

COMMENT ON COLUMN propagacion_rio.ganancia_vs_0 IS
    'Cuanto le gana la correlacion del mejor desfase a la del desfase 0. Es la '
    'pregunta que el catalogo contesta: mirar aguas arriba, cuanto agrega sobre '
    'mirar el mismo dia. Por debajo del minimo el par no se guarda: sin ganancia '
    'no hay anticipacion que ofrecer.';

-- El otro agujero de la 136: `n_dias` no tenia piso, y el minimo de 365 dias se
-- aplicaba al total de cada estacion, NO al solapamiento entre las dos. Con eso
-- entraban pares con **2 dias en comun** y correlacion 1,0000 --- dos puntos
-- cualesquiera correlacionan perfecto. Ahora el piso esta en el esquema.
ALTER TABLE propagacion_rio
    ADD CONSTRAINT propagacion_rio_muestra_suficiente CHECK (n_dias >= 365);
