-- 059: `amenazas_vigentes` devolvia el delta de la ultima corrida, no el estado
-- actual de la red.
--
-- La definicion anterior unia contra `max(calculado_en)` POR VENTANA, o sea que
-- se quedaba con las filas escritas en la ultima corrida. Eso era correcto
-- cuando `amenazas` guardaba una fila por tramo en cada pasada, pero desde la
-- migracion 034 la tabla es un REGISTRO DE CAMBIOS: solo se inserta cuando el
-- estado o la probabilidad se mueven de forma significativa, mas un latido cada
-- 12 h. Con esa semantica, una corrida normal escribe unas pocas decenas de
-- filas y la vista devolvia esas pocas decenas: el tablero se vaciaba solo, y
-- se volvia a llenar cada 12 h cuando el latido reescribia todo.
--
-- No se noto antes porque la ultima corrida al momento de escribir esto habia
-- sido un latido completo (43.796 filas de 46.757 pares posibles). La proxima
-- corrida con pocos cambios lo habria dejado a la vista.
--
-- La correccion es tomar la ultima fila DE CADA (tramo, ventana), que es lo que
-- la vista siempre quiso decir. `DISTINCT ON` con el indice que ya existe.

create or replace view amenazas_vigentes as
select distinct on (a.tramo_id, a.ventana_horas)
    a.id,
    a.tramo_id,
    a.ventana_horas,
    a.calculado_en,
    a.desde,
    a.hasta,
    a.probabilidad,
    a.estado,
    a.forzada_por_cierre,
    a.senales,
    a.version_reglas,
    a.exposicion,
    a.vulnerabilidad,
    a.riesgo,
    a.riesgo_detalle
from amenazas a
order by a.tramo_id, a.ventana_horas, a.calculado_en desc;

comment on view amenazas_vigentes is
    'Estado actual de cada (tramo, ventana): la ultima fila de cada par, no las '
    'filas de la ultima corrida. `amenazas` es un registro de cambios (migracion '
    '034), asi que "lo ultimo que se escribio" y "lo que rige hoy" no son lo '
    'mismo. Ver migracion 059.';
