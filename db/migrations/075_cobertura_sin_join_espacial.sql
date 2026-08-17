-- 075_cobertura_sin_join_espacial.sql
--
-- LAS DOS VISTAS DE COBERTURA PAGABAN CUATRO JOINS ESPACIALES POR LECTURA.
--
-- Las vistas de la 039 (más 056 y 073) son correctas y caras: cada
-- `SELECT ... FROM cobertura_red` / `cobertura_fuentes` recalculaba de cero
--
--   * `obs_en_tramo` — un `EXISTS` contra `red_vial` por cada una de las 4.609
--                      observaciones con geometría: **35 s**;
--   * `con_evento`   — 20.282 tramos × 468 eventos con `ST_DWithin` sobre
--                      `geography`: 12,2 s;
--   * `con_clima`    — 2.718 puntos distintos de `weather_samples` (sacados con un
--                      `DISTINCT` sobre 146.000 filas, sin índice posible sobre el
--                      resultado) × red_vial a 30 km: 4,2 s;
--   * `con_senal`    — un `DISTINCT tramo_id` sobre el join de 249.183 amenazas
--                      con 437.936 filas de evidencia: 1,4 s;
--
-- y `/cobertura` lee `cobertura_red` TRES veces (el resumen, las peores rutas y
-- el corte por provincia), en paralelo, compitiendo entre sí por la misma CPU y
-- los mismos 128 MB de `shared_buffers`.
--
-- QUÉ CAMBIA Y QUÉ NO
-- ----------------------------------------------------------------------------
-- **Ninguna columna cambia de valor.** Se verificó fila por fila y columna por
-- columna sobre los 20.345 tramos y las 31 fuentes (`EXCEPT` en los dos
-- sentidos, dentro de una transacción `REPEATABLE READ` para que las dos
-- definiciones vean el mismo snapshot): 0 diferencias. Lo único que cambia es de
-- dónde sale cada dato:
--
--   * `observaciones_en_tramo` y `eventos_cerca` salen de `observacion_match` y
--     `evento_tramo` (migración 074), que son el MISMO `ST_DWithin` con el mismo
--     radio, ya calculado y mantenido por trigger. `eventos_cerca` sigue contando
--     TODOS los eventos con geometría, sin filtrar estado, como en la 039.
--   * `tiene_clima` pasa de un join que produce 73.297 filas y después las
--     colapsa con `DISTINCT`, a un semi-join `EXISTS` contra `puntos_clima`, que
--     corta en el primer punto que cumple. Mismo predicado, mismos 30 km: 0,62 s
--     en vez de 4,2 s.
--   * `tuvo_senal` se fusiona con `con_amenaza` en una sola pasada sobre
--     `amenazas`: antes se recorrían dos veces las mismas 249.183 filas para
--     agrupar por el mismo `tramo_id`.
--
-- POR QUÉ `puntos_clima` ES UNA TABLA Y NO UN CTE
-- ----------------------------------------------------------------------------
-- Porque el costo no era el `DISTINCT` (0,6 s de los 4,2) sino que sobre el
-- resultado de un CTE no hay índice GiST, y sin índice del lado de los puntos el
-- único plan posible es recorrerlos todos por cada tramo. Con la tabla indexada
-- cada tramo hace una búsqueda y para en el primer punto que encuentra.
--
-- El catálogo de puntos es de lo que menos cambia en todo el sistema: es la
-- grilla nacional de 0,35° muestreada sobre `red_vial` más las estaciones de
-- `tiepre`, 2.718 posiciones. Lo mantiene un trigger sobre `weather_samples`, así
-- que no queda desactualizado: la posición entra al catálogo en la MISMA
-- transacción que inserta la primera medición de esa posición. `lat_r`/`lon_r`
-- son columnas generadas y parte de la clave única de `weather_samples`, así que
-- una posición nueva siempre llega por un INSERT (nunca por el `DO UPDATE` de un
-- upsert, que no puede mover la clave).

CREATE TABLE IF NOT EXISTS puntos_clima (
    -- Misma precisión que las columnas generadas de `weather_samples`, que es lo
    -- que define qué es "el mismo punto" para la clave única de las muestras.
    lat_r    numeric(7,4) NOT NULL,
    lon_r    numeric(7,4) NOT NULL,
    geom     geography(Point, 4326) NOT NULL,
    visto_en timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (lat_r, lon_r)
);

CREATE INDEX IF NOT EXISTS ix_puntos_clima_geom ON puntos_clima USING gist (geom);

comment on table puntos_clima is
    'Catálogo de posiciones distintas presentes en weather_samples, con índice '
    'GiST. Existe para que "¿este tramo tiene algún punto de clima a menos de 30 '
    'km?" sea un semi-join indexado y no un DISTINCT sobre 146.000 filas.';

CREATE OR REPLACE FUNCTION puntos_clima_registrar() RETURNS trigger AS $$
BEGIN
    INSERT INTO puntos_clima (lat_r, lon_r, geom)
    VALUES (
        NEW.lat_r,
        NEW.lon_r,
        ST_SetSRID(ST_MakePoint(NEW.lon_r::float8, NEW.lat_r::float8), 4326)::geography
    )
    ON CONFLICT (lat_r, lon_r) DO NOTHING;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_weather_samples_punto ON weather_samples;
CREATE TRIGGER tr_weather_samples_punto
    AFTER INSERT ON weather_samples
    FOR EACH ROW
    WHEN (NEW.lat_r IS NOT NULL AND NEW.lon_r IS NOT NULL)
    EXECUTE FUNCTION puntos_clima_registrar();

-- Carga inicial del catálogo: exactamente el `DISTINCT` que hacía la vista.
INSERT INTO puntos_clima (lat_r, lon_r, geom)
SELECT DISTINCT
       lat_r,
       lon_r,
       ST_SetSRID(ST_MakePoint(lon_r::float8, lat_r::float8), 4326)::geography
  FROM weather_samples
 WHERE lat_r IS NOT NULL AND lon_r IS NOT NULL
ON CONFLICT (lat_r, lon_r) DO NOTHING;

-- ---------------------------------------------------------------------------
-- `cobertura_red`, con las mismas columnas y los mismos valores
-- ---------------------------------------------------------------------------
-- Se reescribe entera y no por partes porque `CREATE OR REPLACE VIEW` no admite
-- reemplazar un CTE suelto. El orden y el tipo de las columnas son los de la 056
-- (`CREATE OR REPLACE` lo exige) y `tiene_tmda` sigue saliendo de `red_vial.tmda`
-- como la dejó esa migración.
CREATE OR REPLACE VIEW cobertura_red AS
with con_mojon as (
    select distinct rv.id
      from red_vial rv
      join mojones_km m
        on m.ruta = rv.ruta
       and m.km >= rv.km_desde
       and m.km <= rv.km_hasta
),
-- Antes: `join puntos_clima on st_dwithin(...)` produciendo 73.297 filas y un
-- `DISTINCT` para colapsarlas. Ahora un semi-join `EXISTS`, que corta en el
-- primer punto que cumple. Mismo predicado, mismos 30 km.
--
-- Y sigue siendo un CTE en vez del `EXISTS` escrito en el SELECT de abajo, que
-- fue el primer intento: `tiene_clima` aparece DOS veces (la columna y el sumando
-- de `capas_presentes`) y Postgres evalúa el subplan las dos veces. Medido sobre
-- los tres cortes que lee `/cobertura`: 2,1 s con el EXISTS duplicado, 0,92 s con
-- el CTE. Un CTE lo calcula una vez y el LEFT JOIN lo reparte.
con_clima as (
    select rv.id
      from red_vial rv
     where rv.geom is not null
       and exists (
           select 1 from puntos_clima p
            where st_dwithin(rv.geom, p.geom, 30000)
       )
),
-- Antes: `red_vial JOIN events ON ST_DWithin(...)`. Ahora la lectura del match ya
-- calculado (migración 074). Mismo radio, mismos eventos —todos los que tienen
-- geometría, sin filtrar estado— y misma cuenta.
con_evento as (
    select et.tramo_id as id, count(distinct et.event_id) as eventos
      from evento_tramo et
     group by et.tramo_id
),
-- `con_amenaza` y `con_senal` fusionados: eran dos agrupaciones por `tramo_id`
-- sobre la misma tabla de 249.183 filas. `bool_or` sobre el semi-join con la
-- evidencia da exactamente lo que daba `con_senal.tramo_id is not null`.
con_amenaza as (
    select a.tramo_id,
           count(*)                                   as amenazas,
           max(a.calculado_en)                        as ultima_amenaza,
           count(*) filter (where a.estado <> 'INFO') as amenazas_no_info,
           bool_or(ev.amenaza_id is not null)         as tuvo_senal
      from amenazas a
      left join (
          select distinct amenaza_id from amenaza_evidencia
      ) ev on ev.amenaza_id = a.id
     group by a.tramo_id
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
    rv.tmda is not null                     as tiene_tmda,
    coalesce(ce.eventos, 0)                 as eventos_cerca,
    coalesce(ca.amenazas, 0)                as amenazas_calculadas,
    coalesce(ca.amenazas_no_info, 0)        as amenazas_no_info,
    ca.ultima_amenaza,
    coalesce(ca.tuvo_senal, false)          as tuvo_senal,
    (
        (rv.geom is not null)::int
      + (cm.id is not null)::int
      + (cc.id is not null)::int
      + (rv.tmda is not null)::int
      + coalesce(ca.tuvo_senal, false)::int
    )                                       as capas_presentes
from red_vial rv
left join con_clima   cc on cc.id = rv.id
left join con_mojon   cm on cm.id = rv.id
left join con_evento  ce on ce.id = rv.id
left join con_amenaza ca on ca.tramo_id = rv.id;

comment on view cobertura_red is
    'Una fila por tramo de red_vial con que capas de datos lo cubren '
    '(geometria, mojones, clima a <30 km, TMDA, senal historica). Responde '
    '"sobre que parte de la red no sabemos nada". Los joins espaciales caros '
    'salen de evento_tramo (074) y puntos_clima (075): no se recalculan.';

-- ---------------------------------------------------------------------------
-- `cobertura_fuentes`: idéntica a la de la 073 salvo `obs_en_tramo`
-- ---------------------------------------------------------------------------
-- Es la definición de la 073 palabra por palabra —incluidas las columnas de
-- ventana horaria y `minutos_habiles`— con UN cambio: el `EXISTS` contra
-- `red_vial` por observación pasa a ser una lectura de `observacion_match`. El
-- comentario original decía "medido: 3,8 s -> 0,1 s" cuando había 362
-- observaciones; con 4.609 son 35 s, porque el costo es lineal en observaciones
-- y esa tabla sólo crece. Un `EXISTS` bien escrito no alcanza cuando lo que sobra
-- es repetirlo.
CREATE OR REPLACE VIEW cobertura_fuentes AS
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
    -- Lectura del match persistido (074). El predicado es el mismo `ST_DWithin`
    -- con el mismo radio; lo que desaparece es recalcularlo por lectura.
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
    -- Tiempo de RELOJ desde la ultima corrida. No se toca: "hace 631 min que no
    -- corre" es cierto para tomtom a las 05 h aunque no este atrasada, y es el
    -- numero con el que se diagnostica un proceso muerto.
    case when c.ultima_corrida is null then null
         else round(extract(epoch from (now() - c.ultima_corrida)) / 60)::int
    end                                     as atraso_min,
    -- Atraso relativo a la frecuencia declarada: 1.0 = justo a tiempo, 12.0 = la
    -- fuente lleva doce ciclos sin correr. Es el numero comparable entre una
    -- fuente de 30 min y una de 720. Desde la migracion 073 el numerador son los
    -- minutos HABILES (los que caen dentro de `sources.ventana_desde/hasta`).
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
    -- `false` solo para una fuente con ventana consultada fuera de ella: es la
    -- explicacion de por que `atraso_habil_min` < `atraso_min`.
    dentro_de_ventana(now(), s.ventana_desde, s.ventana_hasta) as en_ventana,
    case when c.ultima_corrida is null then null
         else round(minutos_habiles(
             c.ultima_corrida, now(), s.ventana_desde, s.ventana_hasta))::int
    end                                     as atraso_habil_min
from sources s
left join corridas     c on c.source_id = s.id
left join obs          o on o.source_id = s.id
left join obs_en_tramo t on t.source_id = s.id;

comment on view cobertura_fuentes is
    'Estado de cada fuente contra su propia frecuencia declarada: atraso de '
    'reloj, atraso habil, corridas, fallas y que fraccion de sus observaciones '
    'cae sobre un tramo. Lo espacial sale de observacion_match (074).';

-- Verificación de una sola vez: el catálogo de clima tiene que estar completo
-- respecto de `weather_samples`, o `tiene_clima` empezaría a mentir por defecto.
DO $$
DECLARE
    v_muestras integer;
    v_catalogo integer;
BEGIN
    SELECT count(DISTINCT (lat_r, lon_r)) INTO v_muestras
      FROM weather_samples WHERE lat_r IS NOT NULL AND lon_r IS NOT NULL;
    SELECT count(*) INTO v_catalogo FROM puntos_clima;
    IF v_muestras <> v_catalogo THEN
        RAISE EXCEPTION 'puntos_clima tiene % posiciones y weather_samples %',
            v_catalogo, v_muestras;
    END IF;
END $$;
