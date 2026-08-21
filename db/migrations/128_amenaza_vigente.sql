-- `amenaza_vigente`: la ÚLTIMA amenaza de cada (tramo, ventana), mantenida por trigger.
--
-- EL PROBLEMA
-- `core.probabilidad._ultimas_amenazas` preguntaba "la última amenaza de cada
-- tramo para esta ventana" con `DISTINCT ON (tramo_id) … WHERE ventana_horas = N`.
-- `amenazas` es un REGISTRO DE CAMBIOS (migración 034) y crece ~168 k filas y
-- ~415 MB por día sin purga, así que esa pregunta escaneaba la historia entera:
-- `EXPLAIN (ANALYZE)` el 2026-08-21 daba **Parallel Seq Scan sobre 1.010.604
-- filas + sort a disco, 7,1 s por ventana**. Por cinco ventanas son ~35 s por
-- ciclo contra un `statement_timeout` de 30 s: el cálculo de amenazas falló
-- 5 veces en 29 h, y cada fallo es un ciclo entero sin amenazas.
--
-- POR QUÉ NO SE ARREGLA BORRANDO
-- No se puede: la 034 lo declara explícito — «`amenazas`: NUNCA se borra. Es la
-- serie de predicciones, o sea el insumo mismo del backtest». Lo que sí se
-- purga es `amenaza_evidencia` de los INFO viejos, y eso ya lo automatiza
-- `scheduler.job_purgar_evidencia`; es otra tabla y otro problema.
--
-- LO QUE SE PROBÓ Y NO SIRVE (medido, para no repetirlo)
--   * `to_jsonb(amenazas.*)` parecía la causa por forzar lectura del heap. No lo
--     es: nombrando las columnas el plan sigue siendo seq scan.
--   * Índice `(ventana_horas, tramo_id, calculado_en DESC)`: el planner NO lo
--     elige, y forzado con `enable_seqscan=off` tarda 10,4 s, peor que el scan.
--   * Acotar el scan a las últimas N horas apoyándose en `heartbeat_horas: 12`.
--     **No es seguro**: la última amenaza de un tramo llega a tener 138,3 h de
--     antigüedad (p99 121,6 h), porque el latido no alcanza a los tramos que
--     hace días no se evalúan. Recortar ahí borraría su último estado conocido,
--     y `cambio_significativo(anterior=None)` devuelve True: escribiría una fila
--     por cada tramo perdido, inflando todavía más la tabla.
--
-- LA SOLUCIÓN
-- Separar el REGISTRO (histórico, intacto) del ESTADO VIGENTE (una fila por
-- tramo y ventana). Es el mismo patrón que el repo ya usa para lo mismo:
-- `tramo_vigilancia` (057) y `evento_tramo`/`match_geo_meta` (074) — tabla chica
-- mantenida por trigger, escrita en la MISMA transacción que el dato que la
-- origina, así que no hay ventana en la que se lea un estado viejo como si
-- fuera de ahora.
--
-- `amenazas` es SOLO-INSERCIÓN (no hay un solo UPDATE ni DELETE sobre ella en
-- todo el repo), así que el trigger no necesita más casos que el INSERT.

CREATE TABLE IF NOT EXISTS amenaza_vigente (
    tramo_id            bigint       NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    ventana_horas       integer      NOT NULL,
    -- El `id` de la fila de `amenazas` que la originó: deja auditar de dónde
    -- salió el estado vigente sin tener que adivinar por timestamp.
    amenaza_id          bigint       NOT NULL REFERENCES amenazas(id) ON DELETE CASCADE,
    -- Los SEIS campos que `probabilidad.cambio_significativo` consume, y ningún
    -- otro: esta tabla no es una copia de `amenazas`, es exactamente lo que hace
    -- falta para decidir si un cambio merece una fila nueva.
    estado              estado_amenaza NOT NULL,
    probabilidad        numeric,
    calculado_en        timestamptz  NOT NULL,
    riesgo              numeric,
    composicion         text,
    cobertura_degradada boolean,
    PRIMARY KEY (tramo_id, ventana_horas)
);

COMMENT ON TABLE amenaza_vigente IS
    'Ultima amenaza de cada (tramo, ventana). La mantiene el trigger '
    'tr_amenazas_vigente, NUNCA el codigo Python. Deriva 100% de `amenazas`: se '
    'puede reconstruir entera con el backfill del final de esta migracion.';

-- Leer todas las de una ventana es la consulta caliente (una por ventana y por
-- ciclo del scheduler).
CREATE INDEX IF NOT EXISTS ix_amenaza_vigente_ventana
    ON amenaza_vigente (ventana_horas);

CREATE OR REPLACE FUNCTION amenazas_vigente_trigger() RETURNS trigger AS $$
BEGIN
    INSERT INTO amenaza_vigente (
        tramo_id, ventana_horas, amenaza_id, estado, probabilidad,
        calculado_en, riesgo, composicion, cobertura_degradada
    )
    VALUES (
        NEW.tramo_id, NEW.ventana_horas, NEW.id, NEW.estado, NEW.probabilidad,
        NEW.calculado_en, NEW.riesgo, NEW.composicion, NEW.cobertura_degradada
    )
    ON CONFLICT (tramo_id, ventana_horas) DO UPDATE SET
        amenaza_id          = EXCLUDED.amenaza_id,
        estado              = EXCLUDED.estado,
        probabilidad        = EXCLUDED.probabilidad,
        calculado_en        = EXCLUDED.calculado_en,
        riesgo              = EXCLUDED.riesgo,
        composicion         = EXCLUDED.composicion,
        cobertura_degradada = EXCLUDED.cobertura_degradada
    -- Guarda de orden: una fila que llega con `calculado_en` ANTERIOR al
    -- vigente no lo pisa. Importa para un backfill o una reinserción fuera de
    -- orden; sin esto, cargar historia vieja retrocedería el estado actual.
    WHERE EXCLUDED.calculado_en > amenaza_vigente.calculado_en;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_amenazas_vigente ON amenazas;
CREATE TRIGGER tr_amenazas_vigente
    AFTER INSERT ON amenazas
    FOR EACH ROW
    EXECUTE FUNCTION amenazas_vigente_trigger();

-- Backfill: se paga una vez y es el mismo `DISTINCT ON` que hacía la consulta
-- cara. A partir de acá lo mantiene el trigger.
INSERT INTO amenaza_vigente (
    tramo_id, ventana_horas, amenaza_id, estado, probabilidad,
    calculado_en, riesgo, composicion, cobertura_degradada
)
SELECT DISTINCT ON (tramo_id, ventana_horas)
       tramo_id, ventana_horas, id, estado, probabilidad,
       calculado_en, riesgo, composicion, cobertura_degradada
  FROM amenazas
 ORDER BY tramo_id, ventana_horas, calculado_en DESC, id DESC
ON CONFLICT (tramo_id, ventana_horas) DO NOTHING;
