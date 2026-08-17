-- 082_salud_fuentes.sql
--
-- UN CORTACIRCUITO POR DATOS: PAUSAR SOLO LO QUE PUEDE PAUSARSE.
--
-- ===========================================================================
-- EL PROBLEMA MEDIDO
-- ===========================================================================
-- `tomtom` acumuló 12-13 corridas `error` seguidas por un 401 (credencial
-- inválida, ver migración 078) y nada la pausó: el scheduler siguió
-- reintentando cada ciclo, cada intento gastó cuota mensual de la API (ver
-- `sources/tomtom/MAPEO.md`) y `cobertura_fuentes` seguía contando esas
-- corridas como "el proceso corrió", aunque ninguna trajera un dato.
--
-- `sources.activa` no sirve para esto: es un apagado HUMANO y PERMANENTE (lo
-- escribe `sources/tomtom/contador.py` cuando se agota el tope mensual, o un
-- operador con `cli.py sources desactivar`). Lo que falta es una pausa
-- AUTOMÁTICA y TEMPORAL que el propio sistema levante sola cuando la fuente
-- vuelve a responder, sin que nadie tenga que acordarse de reactivarla.
--
-- ===========================================================================
-- QUÉ SE AGREGA
-- ===========================================================================
-- `sources.pausada_hasta` / `pausada_motivo`: la pausa automática. Vive al
-- lado de `activa` y nunca la toca — un operador puede reactivar una fuente
-- pausada por error 401 y seguirá pausada hasta que venza (o hasta
-- `cli.py sources reanudar`), y viceversa, desactivar a mano una fuente
-- pausada no le borra la pausa: son dos ejes independientes.
--
-- `ingestion_runs.clase_fallo`: en qué categoría cayó el fallo de ESA corrida
-- (`core.http.ClaseFallo`, ya usada en el cliente HTTP para decidir qué vale
-- la pena reintentar). Es la evidencia sobre la que decide el cortacircuito
-- (`core/salud_fuentes.py`): lee esta columna, no vuelve a capturar la
-- excepción. `NULL` en una corrida `ok`, o en cualquier corrida anterior a
-- esta migración.
--
-- `cobertura_fuentes` expone la pausa al final (agregar columnas al medio
-- exige `DROP VIEW` y romper a cualquier dependiente por algo cosmético, ver
-- migración 078): así el tablero de fuentes puede mostrar "pausada hasta
-- HH:MM · motivo" sin otra consulta.

-- ---------------------------------------------------------------------------
-- 1. La pausa automática, en `sources`
-- ---------------------------------------------------------------------------
ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS pausada_hasta timestamptz,
    ADD COLUMN IF NOT EXISTS pausada_motivo text;

COMMENT ON COLUMN sources.pausada_hasta IS
    'Pausa AUTOMÁTICA y TEMPORAL del cortacircuito (core/salud_fuentes.py), '
    'distinta de `activa` (apagado humano/permanente). NULL = sin pausa. '
    'Vencida (pausada_hasta <= now()) y todavía seteada = "half-open": se '
    'deja correr una vez más antes de limpiarla.';
COMMENT ON COLUMN sources.pausada_motivo IS
    'Por qué se pausó: motivo humano-legible (p. ej. "AUTH: credencial '
    'rechazada; revisar .env" o "3 errores seguidos (PROVIDER); pausa #2 '
    'hasta …"). Se limpia junto con `pausada_hasta` en el primer resultado '
    '"ok".';

-- Sólo interesan las filas efectivamente pausadas: es un puñado sobre 31
-- fuentes, y el índice completo no aportaría nada que este parcial no dé.
CREATE INDEX IF NOT EXISTS ix_sources_pausada
    ON sources (pausada_hasta) WHERE pausada_hasta IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 2. La clase de fallo de CADA corrida, en `ingestion_runs`
-- ---------------------------------------------------------------------------
ALTER TABLE ingestion_runs
    ADD COLUMN IF NOT EXISTS clase_fallo text;

DO $$ BEGIN
    ALTER TABLE ingestion_runs
        ADD CONSTRAINT ck_ingestion_runs_clase_fallo
        CHECK (clase_fallo IS NULL OR clase_fallo IN (
            'AUTH', 'RATE_LIMIT', 'TIMEOUT', 'SCHEMA', 'NETWORK',
            'CIRCUIT_OPEN', 'PROVIDER', 'UNKNOWN'
        ));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN ingestion_runs.clase_fallo IS
    'Categoría del fallo de ESTA corrida (`core.http.ClaseFallo`), calculada '
    'por `core/runner.py` con `clasificar_fallo(exc)` sobre la última '
    'excepción vista. NULL en una corrida `ok` o en cualquiera anterior a la '
    'migración 082. La lee `core/salud_fuentes.py` para decidir la pausa: '
    'AUTH pausa largo sin reintentar (la key no se arregla sola), '
    'RATE_LIMIT/TIMEOUT/NETWORK/PROVIDER/UNKNOWN son transitorios y sólo '
    'pausan tras varios seguidos, SCHEMA no pausa nada (eso es del DLQ, '
    'ver `core/dlq.py`).';

-- ---------------------------------------------------------------------------
-- 3. `cobertura_fuentes`: la vista de la 078, íntegra, más la pausa al final
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW cobertura_fuentes AS
with corridas as (
    select r.source_id,
           max(r.iniciada_en) filter (where not r.dry_run)          as ultima_corrida,
           max(r.iniciada_en) filter (
               where not r.dry_run
                 and r.estado = 'ok'
                 and r.error_mensaje is null
           )                                                        as ultima_corrida_ok,
           count(*) filter (where not r.dry_run)                    as corridas,
           count(*) filter (
               where not r.dry_run
                 and r.estado = 'ok'
                 and r.error_mensaje is null
           )                                                        as corridas_ok,
           count(*) filter (
               where not r.dry_run
                 and r.estado is null
                 and r.error_mensaje is null
           )                                                        as corridas_sin_cerrar,
           count(*) filter (
               where not r.dry_run
                 and (r.estado in ('parcial', 'error') or r.error_mensaje is not null)
           )                                                        as corridas_fallidas,
           count(*) filter (
               where not r.dry_run
                 and r.iniciada_en >= now() - interval '24 hours'
           )                                                        as corridas_24h,
           count(*) filter (
               where not r.dry_run
                 and r.iniciada_en >= now() - interval '24 hours'
                 and (r.estado in ('parcial', 'error') or r.error_mensaje is not null)
           )                                                        as fallidas_24h
      from ingestion_runs r
     group by r.source_id
),
obs as (
    select o.source_id,
           count(*)                                     as observaciones,
           count(*) filter (where o.geom is not null)    as observaciones_con_geom
      from observations o
     group by o.source_id
),
obs_en_tramo as (
    select o.source_id, count(*) as observaciones_en_tramo
      from observations o
      join observacion_match om on om.observation_id = o.id
     where o.geom is not null
       and om.tramos > 0
     group by o.source_id
)
select
    s.id                                    as source_id,
    s.clave,
    s.nombre,
    s.activa,
    s.categoria_confianza::text             as categoria_confianza,
    s.frecuencia_minutos,
    c.ultima_corrida,
    coalesce(c.corridas, 0)                 as corridas,
    coalesce(c.corridas_fallidas, 0)        as corridas_fallidas,
    coalesce(c.corridas_24h, 0)             as corridas_24h,
    coalesce(c.fallidas_24h, 0)             as fallidas_24h,
    case when c.ultima_corrida is null then null
         else round(extract(epoch from (now() - c.ultima_corrida)) / 60)::int
    end                                     as atraso_min,
    case when c.ultima_corrida is null or s.frecuencia_minutos is null
              or s.frecuencia_minutos = 0 then null
         else round(
             minutos_habiles(c.ultima_corrida, now(), s.ventana_desde, s.ventana_hasta)
             / s.frecuencia_minutos, 2)
    end                                     as atraso_ciclos,
    coalesce(o.observaciones, 0)            as observaciones,
    coalesce(o.observaciones_con_geom, 0)   as observaciones_con_geom,
    coalesce(t.observaciones_en_tramo, 0)   as observaciones_en_tramo,
    s.ventana_desde,
    s.ventana_hasta,
    dentro_de_ventana(now(), s.ventana_desde, s.ventana_hasta) as en_ventana,
    case when c.ultima_corrida is null then null
         else round(minutos_habiles(
             c.ultima_corrida, now(), s.ventana_desde, s.ventana_hasta))::int
    end                                     as atraso_habil_min,
    c.ultima_corrida_ok,
    coalesce(c.corridas_ok, 0)              as corridas_ok,
    coalesce(c.corridas_sin_cerrar, 0)      as corridas_sin_cerrar,
    case when c.ultima_corrida_ok is null or s.frecuencia_minutos is null
              or s.frecuencia_minutos = 0 then null
         else round(
             minutos_habiles(c.ultima_corrida_ok, now(), s.ventana_desde, s.ventana_hasta)
             / s.frecuencia_minutos, 2)
    end                                     as atraso_ciclos_ok,
    -- ------------------------------------------------------------------
    -- LO NUEVO DE LA 082, al final por la misma razón mecánica que la 078:
    -- `CREATE OR REPLACE VIEW` sólo permite agregar columnas al final.
    -- ------------------------------------------------------------------
    s.pausada_hasta,
    s.pausada_motivo,
    (s.pausada_hasta is not null and s.pausada_hasta > now())  as pausada
from sources s
left join corridas     c on c.source_id = s.id
left join obs          o on o.source_id = s.id
left join obs_en_tramo t on t.source_id = s.id;

comment on view cobertura_fuentes is
    'Estado de cada fuente: cuándo corrió, cuándo corrió BIEN, cuánto se atrasó, '
    'cuántas observaciones aportó y si el cortacircuito la tiene pausada. '
    '`ultima_corrida` / `atraso_ciclos` miden que el PROCESO se ejecutó '
    '(diagnóstico de scheduler muerto); `ultima_corrida_ok` / `atraso_ciclos_ok` '
    'miden que entró un DATO, y son los que lee el motor (migración 078). '
    '`pausada` / `pausada_hasta` / `pausada_motivo` (migración 082) son la pausa '
    'AUTOMÁTICA y TEMPORAL del cortacircuito, distinta de `activa`.';
