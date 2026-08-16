-- 034_retencion_amenazas.sql
--
-- Politica de retencion de `amenazas` / `amenaza_evidencia` (migracion 030).
--
-- EL PROBLEMA
-- A 5 ventanas x ~3.500 tramos son ~17.000 amenazas y ~28.000 filas de
-- evidencia POR CORRIDA, y el scheduler la corre cada 30 min: ~830.000 amenazas
-- y ~1,3 M de filas de evidencia por dia, de las cuales la enorme mayoria son
-- copias identicas de la corrida anterior. El estado de un tramo no cambia 48
-- veces por dia.
--
-- EL CRITERIO (el mismo de la migracion 025 para el pronostico de clima)
-- **Lo que sirve para el backtest no se borra; lo redundante si.**
--
-- Se ataca en dos frentes:
--
--   1. EN ESCRITURA, `core/probabilidad.cambio_significativo`: la amenaza no se
--      inserta si repite estado y probabilidad (+-`delta_minimo`) de la ultima
--      del mismo (tramo, ventana). `amenazas` pasa a ser un REGISTRO DE
--      CAMBIOS, no un muestreo. No se pierde nada: el valor en cualquier
--      instante se reconstruye leyendo el ultimo cambio anterior. Un heartbeat
--      configurable fuerza igual una fila cada N horas para que el silencio no
--      sea ambiguo ("no cambio" vs. "no corrio").
--
--   2. EN LIMPIEZA, esta migracion: `purgar_evidencia_amenazas()`.
--
-- QUE SE BORRA Y QUE NO
--   * `amenazas`: NUNCA se borra. Es la serie de predicciones, o sea el insumo
--     mismo del backtest. Con el registro de cambios ya queda chica.
--   * `amenaza_evidencia` de amenazas en WATCH / WARNING / CRITICAL: NUNCA se
--     borra. Es la que hay que poder auditar: son las veces que el sistema dijo
--     "cuidado", y para revisar un acierto o un falso positivo hace falta saber
--     de que evidencia salio.
--   * `amenaza_evidencia` de amenazas en INFO mas viejas que `dias`: SE BORRA.
--     Es el 94% de las filas y es la explicacion de por que un tramo estaba
--     tranquilo hace un mes, que no la audita nadie. La amenaza INFO en si
--     sobrevive, con su `senales` jsonb: se pierde la FK navegable, no el
--     numero ni el desglose.
--
-- La purga NO esta automatizada a proposito, igual que `purgar_pronosticos_weather`:
-- se corre a mano o desde el scheduler cuando el volumen moleste, y borrar
-- evidencia de INFO viejos nunca toca una prediccion ni una alerta.

-- Sin este indice la purga escanea `amenaza_evidencia` entera para resolver el
-- join contra las amenazas INFO viejas.
CREATE INDEX IF NOT EXISTS ix_amenazas_info_calculado_en
    ON amenazas (calculado_en)
    WHERE estado = 'INFO';

CREATE OR REPLACE FUNCTION purgar_evidencia_amenazas(dias integer DEFAULT 30)
RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE
    borradas bigint;
BEGIN
    DELETE FROM amenaza_evidencia ev
     USING amenazas a
     WHERE a.id = ev.amenaza_id
       AND a.estado = 'INFO'
       AND a.calculado_en < now() - make_interval(days => dias);
    GET DIAGNOSTICS borradas = ROW_COUNT;
    RETURN borradas;
END;
$$;

COMMENT ON FUNCTION purgar_evidencia_amenazas(integer) IS
    'Borra la evidencia de las amenazas INFO emitidas hace mas de `dias` '
    '(default 30). NUNCA toca la evidencia de WATCH/WARNING/CRITICAL ni ninguna '
    'fila de `amenazas`. Ver la politica completa en db/migrations/034 y en '
    'ingest/config/reglas_probabilidad.yaml (seccion `retencion`).';
