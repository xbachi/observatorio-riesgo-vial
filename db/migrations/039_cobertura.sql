-- 039_cobertura.sql
--
-- `cobertura_red` y `cobertura_fuentes`: que datos FALTAN.
--
-- ---------------------------------------------------------------------------
-- POR QUE ES UNA VISTA Y NO UN INFORME SUELTO
-- ---------------------------------------------------------------------------
-- La mitad del objetivo del observatorio es saber que NO sabemos, y hasta hoy
-- eso no existia como numero: se podia ver que devolvio cada fuente, pero no
-- sobre que parte de la red no devolvio nada nadie. Un tramo sin geometria, sin
-- mojones y sin ningun punto de clima cerca es un tramo sobre el que el motor de
-- probabilidad no puede decir nada, y hoy eso se veia igual que un tramo
-- tranquilo.
--
-- Vista y no tabla materializada: se lee de a una pagina por vez y sobre datos
-- que cambian con cada corrida. Una materializada agregaria un refresco que
-- alguien tiene que acordarse de correr, y el dato viejo aca miente sobre
-- justamente lo que se quiere medir.
--
-- Los radios (2 km para geometria, 30 km para clima) son los mismos que usa
-- `ingest/config/reglas_probabilidad.yaml` (`matching.radio_geom_m` y
-- `matching.radio_weather_m`). Estan duplicados aca a proposito: la vista tiene
-- que responder "el motor puede ver este tramo?" con el MISMO criterio con el
-- que el motor mira. Si el YAML cambia, esta migracion queda desalineada y hay
-- que hacer una nueva; se prefiere eso a que la pagina de cobertura invente un
-- umbral propio y diga que hay cobertura donde el motor no la usa.

-- ---------------------------------------------------------------------------
-- COBERTURA POR TRAMO
-- ---------------------------------------------------------------------------
create or replace view cobertura_red as
with puntos_clima as (
    -- Un punto por posicion muestreada (no una fila por muestra horaria).
    select distinct
           st_setsrid(st_makepoint(lon_r::float8, lat_r::float8), 4326)::geography as geom
      from weather_samples
     where lat_r is not null and lon_r is not null
),
con_clima as (
    select distinct rv.id
      from red_vial rv
      join puntos_clima p on st_dwithin(rv.geom, p.geom, 30000)
     where rv.geom is not null
),
con_mojon as (
    select distinct rv.id
      from red_vial rv
      join mojones_km m
        on m.ruta = rv.ruta
       and m.km >= rv.km_desde
       and m.km <= rv.km_hasta
),
con_evento as (
    select rv.id, count(distinct e.id) as eventos
      from red_vial rv
      join events e
        on e.geom is not null
       and st_dwithin(rv.geom, e.geom, 2000)
     where rv.geom is not null
     group by rv.id
),
con_amenaza as (
    select a.tramo_id,
           count(*)                                          as amenazas,
           max(a.calculado_en)                               as ultima_amenaza,
           count(*) filter (where a.estado <> 'INFO')        as amenazas_no_info
      from amenazas a
     group by a.tramo_id
),
con_senal as (
    -- "Tuvo alguna senal alguna vez": el motor le colgo evidencia concreta a
    -- este tramo. Es mas exigente que "se le calculo una amenaza", porque la
    -- tasa base sola ya genera una amenaza INFO en cualquier tramo.
    select distinct a.tramo_id
      from amenazas a
      join amenaza_evidencia ae on ae.amenaza_id = a.id
)
select
    rv.id                                   as tramo_id,
    rv.ruta,
    rv.km_desde,
    rv.km_hasta,
    rv.jurisdiccion,
    rv.provincia,
    rv.origen,
    rv.geom is not null                     as tiene_geom,
    rv.km_oficial,
    cm.id is not null                       as tiene_mojones,
    cc.id is not null                       as tiene_clima,
    -- TMDA (transito medio diario anual) NO esta ingerido todavia: no hay fuente
    -- ni tabla. Se expone como columna en false a proposito, para que el hueco
    -- aparezca como 0% en la pagina en vez de no aparecer. Cuando entre la
    -- fuente, esta columna deja de ser constante y la celda cambia sola.
    false                                   as tiene_tmda,
    coalesce(ce.eventos, 0)                 as eventos_cerca,
    coalesce(ca.amenazas, 0)                as amenazas_calculadas,
    coalesce(ca.amenazas_no_info, 0)        as amenazas_no_info,
    ca.ultima_amenaza,
    cs.tramo_id is not null                 as tuvo_senal,
    -- Cuantas de las cinco capas base tiene. Sirve para ordenar la pagina por
    -- "lo peor cubierto primero" sin tener que decidir pesos en el frontend.
    (
        (rv.geom is not null)::int
      + (cm.id is not null)::int
      + (cc.id is not null)::int
      + false::int
      + (cs.tramo_id is not null)::int
    )                                       as capas_presentes
from red_vial rv
left join con_clima   cc on cc.id = rv.id
left join con_mojon   cm on cm.id = rv.id
left join con_evento  ce on ce.id = rv.id
left join con_amenaza ca on ca.tramo_id = rv.id
left join con_senal   cs on cs.tramo_id = rv.id;

comment on view cobertura_red is
    'Una fila por tramo de red_vial con que capas de datos lo cubren '
    '(geometria, mojones, clima a <30 km, TMDA, senal historica). Responde '
    '"sobre que parte de la red no sabemos nada".';

-- ---------------------------------------------------------------------------
-- COBERTURA POR FUENTE
-- ---------------------------------------------------------------------------
-- Complemento del anterior: la red puede estar bien cubierta en el papel y
-- estar ciega igual si la fuente que la cubre lleva seis horas sin correr.
--
-- `dry_run` queda EXCLUIDO de "ultima corrida" y del atraso: una prueba en seco
-- no es ingesta y contarla haria parecer viva a una fuente que hace dias no
-- trae nada (mismo criterio que `cli.py stats`).
--
-- Una corrida `parcial` o con `error_mensaje` cuenta como FALLA. Ver el
-- comentario largo en `cmd_stats`: una corrida que perdio documentos figuraba
-- como sana en todas las metricas, y ese es el modo de falla que despues haria
-- que `tiepre` pierda dias sin que nadie se entere.
create or replace view cobertura_fuentes as
with corridas as (
    select r.source_id,
           max(r.iniciada_en) filter (where not r.dry_run)          as ultima_corrida,
           count(*) filter (where not r.dry_run)                    as corridas,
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
    -- EXISTS y no JOIN + count(distinct): asi el planificador maneja cada
    -- observacion como una sonda contra `ix_red_vial_geom` (362 sondas) en vez
    -- de cruzar 362 x 20.345 y deduplicar despues. Medido: 3,8 s -> 0,1 s.
    select o.source_id, count(*) as observaciones_en_tramo
      from observations o
     where o.geom is not null
       and exists (
           select 1 from red_vial rv
            where rv.geom is not null
              and st_dwithin(rv.geom, o.geom, 2000)
       )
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
    -- Atraso relativo a la frecuencia declarada: 1.0 = justo a tiempo, 12.0 = la
    -- fuente lleva doce ciclos sin correr. Es el numero comparable entre una
    -- fuente de 30 min y una de 720.
    case when c.ultima_corrida is null or s.frecuencia_minutos is null
              or s.frecuencia_minutos = 0 then null
         else round(
             (extract(epoch from (now() - c.ultima_corrida)) / 60)::numeric
             / s.frecuencia_minutos, 2)
    end                                     as atraso_ciclos,
    coalesce(o.observaciones, 0)            as observaciones,
    coalesce(o.observaciones_con_geom, 0)   as observaciones_con_geom,
    coalesce(t.observaciones_en_tramo, 0)   as observaciones_en_tramo
from sources s
left join corridas     c on c.source_id = s.id
left join obs          o on o.source_id = s.id
left join obs_en_tramo t on t.source_id = s.id;

comment on view cobertura_fuentes is
    'Una fila por fuente: ultima corrida real (sin dry-run), atraso contra su '
    'frecuencia declarada, corridas fallidas (parcial y error cuentan) y que '
    'porcentaje de sus observaciones tiene geometria y cae sobre un tramo.';
