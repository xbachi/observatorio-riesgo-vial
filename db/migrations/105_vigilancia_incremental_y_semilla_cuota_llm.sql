-- 105_vigilancia_incremental_y_semilla_cuota_llm.sql
--
-- Dos piezas de fiabilidad OPERATIVA que no tienen nada que ver entre sí salvo
-- que las dos son "un número que el sistema creía saber y no sabía". Van juntas
-- porque cada una es media docena de líneas de DDL y partir la secuencia de
-- migraciones en dos por eso cuesta más que leerlas juntas.
--
-- ===========================================================================
-- 1. `vigilancia_meta` — para que `refrescar_vigilancia` deje de recalcularse
--    entera cada 30 min
-- ===========================================================================
-- `core/impactos.refrescar_vigilancia` hacía `DELETE FROM tramo_vigilancia` +
-- un `INSERT ... SELECT` que cruza TODAS las observaciones de las fuentes
-- viales contra `red_vial` con `ST_DWithin(..., 25 km)` y encima calcula
-- `min(ST_Distance(...))` por par. Medido el 2026-08-19: **más de 10 minutos**
-- (se canceló a los 10; el log del scheduler tiene corridas de 7 a 10 min).
--
-- Desde que la migración 102 puso `statement_timeout = 30s` por default, esa
-- consulta **falla en todas las corridas** (09:37, 10:04, 10:34, 11:04, 11:34,
-- 12:04 del 19/08 → `QueryCanceled`). Y como `job_impactos` corría
-- `registrar_no_impactos` DESPUÉS y dentro del MISMO `try`, el fallo se llevaba
-- puesta **la mitad negativa del catálogo de impactos** —los ceros del Brier,
-- lo único del sistema que no se puede reconstruir después— sin que APScheduler
-- dijera otra cosa que "executed successfully".
--
-- El arreglo tiene dos mitades y ésta es la que necesita esquema: para poder
-- hacer el refresh INCREMENTAL hay que recordar hasta dónde se procesó.
--
--   * `ultima_observacion_id` — marca de agua sobre `observations.id` (y no
--     sobre `creado_en`: un `reprocess` reinserta la observación con el
--     `creado_en` del crudo, o sea HACIA ATRÁS, así que una marca de agua
--     temporal se saltearía filas nuevas. El id siempre avanza).
--   * `declarada_huella` — huella de las entradas de la vía `declarada`
--     (qué fuentes son viales, qué corredores declara cada una, la traza de
--     cada corredor, el radio). Esa mitad no depende de las observaciones:
--     recalcularla cuesta 4,7 s y sólo hace falta cuando alguna de esas cosas
--     cambia.
--   * `recalculado_en` — cuándo fue el último rebuild COMPLETO. El código
--     fuerza uno cada `horas_rebuild_completo` para que la deriva del camino
--     incremental (una observación borrada por la dedup sigue contada en
--     `observaciones`) tenga cota conocida.
--   * `radio_obs_m` / `radio_cor_m` / `fuentes` — la config con la que se
--     calculó lo que hay. Si el YAML cambia, el rebuild es completo: es el
--     mismo criterio que `match_geo_meta.radio_m` (migración 074).
--
-- Igual que `match_geo_meta`, es una tabla de UNA fila (`unica` con CHECK y
-- PRIMARY KEY), no un jsonb de configuración: cada columna es una pregunta
-- distinta y se consulta por separado.

CREATE TABLE IF NOT EXISTS vigilancia_meta (
    unica                 boolean     PRIMARY KEY DEFAULT true CHECK (unica),
    recalculado_en        timestamptz NOT NULL DEFAULT now(),
    actualizado_en        timestamptz NOT NULL DEFAULT now(),
    ultima_observacion_id bigint      NOT NULL DEFAULT 0,
    radio_obs_m           integer     NOT NULL,
    radio_cor_m           integer     NOT NULL,
    fuentes               text[]      NOT NULL DEFAULT '{}',
    declarada_huella      text,
    CHECK (radio_obs_m > 0),
    CHECK (radio_cor_m > 0)
);

COMMENT ON TABLE vigilancia_meta IS
    'Estado del último cálculo de `tramo_vigilancia`: hasta qué observación se '
    'procesó, con qué config y cuándo fue el último rebuild completo. Sin esto '
    '`core/impactos.refrescar_vigilancia` sólo puede recalcular todo (>10 min, '
    'imposible bajo el statement_timeout de 30 s de la migración 102).';

COMMENT ON COLUMN vigilancia_meta.ultima_observacion_id IS
    'Marca de agua sobre observations.id, NO sobre creado_en: un reprocess '
    'reinserta con el creado_en del crudo (hacia atrás) y una marca temporal se '
    'saltearía filas.';

COMMENT ON COLUMN vigilancia_meta.recalculado_en IS
    'Último rebuild COMPLETO. El camino incremental no puede descontar una '
    'observación borrada, así que el completo periódico es la cota de esa deriva.';

-- El índice que hace barata la marca de agua: sin él, "las observaciones con
-- geometría posteriores a la última procesada" es un scan de `observations`.
CREATE INDEX IF NOT EXISTS ix_observations_id_con_geom
    ON observations (id)
    WHERE geom IS NOT NULL;


-- ===========================================================================
-- 2. La semilla del contador de gasto de LLM
-- ===========================================================================
-- `api_call_counters('llm', '2026-08')` marcaba US$1,31 y el tope
-- (`TOPE_USD_MENSUAL_LLM`, US$15) se comparaba contra eso. Pero
-- `sum(ingestion_runs.costo_llm_usd)` de agosto es **US$6,98**: el tope estaba
-- ignorando el 81 % del gasto real del mes.
--
-- La causa NO es que haya un camino de gasto que no pase por el contador — se
-- verificó: `core/llm.py:llamar_json` es el ÚNICO lugar del árbol que llama a
-- `messages.create`, y registra SIEMPRE (por eso el contador tiene US$1,31 y
-- las corridas posteriores a la migración 100 suman US$1,22: la diferencia es
-- el gasto de `--dry-run` y del CLI, que no escribe `ingestion_runs`). La causa
-- es que **el contador nació tarde**: la migración 100 se aplicó el 2026-08-18
-- 19:28 y todo lo gastado antes no existe para él.
--
-- Un contador que arranca de cero a mitad de mes no es un contador: es un tope
-- que se corre solo. Y no alcanza con sumarle la diferencia a `gasto_usd`,
-- porque entonces la operación no es idempotente (correrla dos veces cuenta el
-- pasado dos veces) y encima se pierde la distinción entre lo que el contador
-- MIDIÓ en vivo y lo que se RECONSTRUYÓ después — que es exactamente la clase
-- de mezcla que este proyecto no hace en ninguna otra tabla.
--
-- Por eso la semilla va en columnas propias:
--   * `gasto_semilla_usd` — reconstruido desde `ingestion_runs`, se SETEA (no
--     se acumula), así que sembrar dos veces da lo mismo que sembrar una.
--   * `semilla_hasta` — el corte: hasta qué `iniciada_en` cubre la semilla.
--     Fuera de él manda el contador en vivo, y por eso no hay doble conteo.
--   * `semilla_motivo` — por qué hubo que reconstruir.
--
-- El gasto EFECTIVO contra el tope es `gasto_usd + gasto_semilla_usd`, y eso lo
-- resuelve `core/cuotas.gasto_del_periodo`.

ALTER TABLE api_call_counters
    ADD COLUMN IF NOT EXISTS gasto_semilla_usd numeric(12,6) NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS semilla_hasta     timestamptz,
    ADD COLUMN IF NOT EXISTS semilla_motivo    text;

COMMENT ON COLUMN api_call_counters.gasto_semilla_usd IS
    'Gasto del período RECONSTRUIDO desde ingestion_runs (no medido en vivo por '
    'el contador). Se setea, no se acumula: sembrar es idempotente. El gasto '
    'efectivo contra el tope es gasto_usd + gasto_semilla_usd.';

COMMENT ON COLUMN api_call_counters.semilla_hasta IS
    'Corte de la semilla: cubre las corridas con iniciada_en < este instante. '
    'De ahí en adelante manda gasto_usd (lo que el contador midió en vivo), así '
    'que las dos mitades no se solapan.';

-- La semilla del mes en curso (y de cualquier mes anterior con gasto): todo lo
-- que `ingestion_runs` registró ANTES de que existiera el contador.
INSERT INTO api_call_counters (source_clave, periodo, gasto_semilla_usd, semilla_hasta, semilla_motivo)
SELECT 'llm',
       to_char(r.iniciada_en AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM'),
       round(sum(r.costo_llm_usd)::numeric, 6),
       c.corte,
       'migración 105: el contador de gasto (migración 100) nació el ' ||
           to_char(c.corte AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD HH24:MI') ||
           ' y no vio el gasto anterior'
  FROM ingestion_runs r
 CROSS JOIN (
    SELECT coalesce(
             (SELECT aplicada_en FROM schema_migrations WHERE nombre = '100_cache_extraccion_llm.sql'),
             now()
           ) AS corte
 ) c
 WHERE r.costo_llm_usd IS NOT NULL
   AND r.costo_llm_usd > 0
   AND r.iniciada_en < c.corte
 GROUP BY 2, c.corte
    ON CONFLICT (source_clave, periodo) DO UPDATE
   SET gasto_semilla_usd = EXCLUDED.gasto_semilla_usd,
       semilla_hasta     = EXCLUDED.semilla_hasta,
       semilla_motivo    = EXCLUDED.semilla_motivo,
       actualizado_en    = now();
