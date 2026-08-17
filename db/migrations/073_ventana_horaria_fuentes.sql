-- 073_ventana_horaria_fuentes.sql
--
-- `atraso_ciclos` DEJA DE CASTIGAR A UNA FUENTE POR NO CORRER CUANDO NO LE TOCA.
--
-- ===========================================================================
-- EL PROBLEMA
-- ===========================================================================
-- `cobertura_fuentes.atraso_ciclos` (migración 039) divide el tiempo de reloj
-- transcurrido desde la última corrida por la frecuencia declarada de la
-- fuente. Esa cuenta asume, sin decirlo, que **toda fuente corre 24×7**.
--
-- `tomtom` no. Corre de 05:00 a 21:00 ART y nada más, porque cada llamada
-- cuesta cuota contra el tope mensual de la API y de madrugada no hay tránsito
-- que medir (ver `ingest/sources/tomtom/MAPEO.md`). A las 03 h de un martes su
-- `atraso_ciclos` daba ~2,9 y a las 05 h ~3,5 sin que la fuente estuviera
-- atrasada en absoluto: simplemente no le tocaba correr. La métrica medía el
-- paso del tiempo, no el incumplimiento.
--
-- Esto dejó de ser cosmético con la migración 072: `amenazas.cobertura_degradada`
-- marca una amenaza cuando alguna de las fuentes que la alimentan supera
-- `cobertura.atraso_maximo_ciclos` (hoy 3). El tope de 3 absorbía el 2,90 de
-- `tomtom` por casualidad, no por diseño — y con la medición de esta migración
-- (05:07 ART, última corrida 18:36 del día anterior) `tomtom` ya daba **3,51**,
-- o sea que la marca de cobertura degradada YA se estaba prendiendo sobre una
-- fuente perfectamente sana. Un falso positivo en una marca que existe para
-- decir "no estamos mirando" es peor que no tenerla: enseña a ignorarla.
--
-- ===========================================================================
-- QUÉ HACE
-- ===========================================================================
-- `atraso_ciclos` pasa a contar **sólo los minutos en que a la fuente le tocaba
-- correr**. Una fuente con ventana 05–21 que no corre entre las 21 y las 05 no
-- acumula atraso en ese hueco; a las 05:07, con última corrida a las 18:36, su
-- atraso son los 144 min que quedaban de ventana ayer más los 7 de hoy.
--
-- POR QUÉ LA VENTANA VA EN LA BASE Y NO EN PYTHON: hoy el único lugar que sabe
-- que `tomtom` corre 05–21 es `sources/tomtom/fuente.py` (la constante
-- `VENTANA_HORARIA`) más un `if clave == "tomtom"` cableado en `scheduler.py`.
-- La vista es SQL y no puede leer eso; corregir la métrica con un `CASE WHEN
-- s.clave = 'tomtom'` sería mover el cableado de lugar, no sacarlo. Si `tomtom`
-- cambia de horario, o si mañana aparece otra fuente con ventana (una que
-- publique sólo en horario de oficina, o un scraper que sólo tenga sentido de
-- día), tiene que alcanzar con un UPDATE.
--
-- POR QUÉ DOS COLUMNAS `time` Y NO UN `int` DE HORA: `time` admite 05:30 sin
-- ningún cambio de esquema, se compara y se suma a una `date` sin castear, y
-- deja documentado que el borde es un instante del día y no un número.
--
-- POR QUÉ NULL Y NO 00:00–24:00 PARA "SIN VENTANA": son 30 fuentes sin ventana
-- y una con ventana. `NULL` dice "esta fuente no tiene restricción horaria" sin
-- afirmar nada más; llenar las 30 con 00:00–24:00 metería a todas dentro de la
-- rama de cálculo por ventana para que dé exactamente lo mismo que la resta
-- directa, y cualquier error de borde en esa rama contaminaría a toda la tabla
-- en vez de a la única fuente que de verdad tiene ventana. La rama sin ventana
-- es literalmente la fórmula de la 039, sin tocar.
--
-- QUÉ **NO** CAMBIA: `atraso_min` sigue siendo tiempo de reloj —"hace cuánto no
-- corre" es un dato honesto y sirve para diagnosticar un proceso muerto—. El
-- minuto hábil se expone aparte en `atraso_habil_min`. Y el tope de la 072
-- queda en 3: esta migración no lo mueve, arregla el número que se compara
-- contra él.

-- ---------------------------------------------------------------------------
-- 1. LA VENTANA, COMO DATO
-- ---------------------------------------------------------------------------
ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS ventana_desde time,
    ADD COLUMN IF NOT EXISTS ventana_hasta time;

COMMENT ON COLUMN sources.ventana_desde IS
    'Hora ART (inclusive) a partir de la cual la fuente corre. NULL = sin '
    'restricción horaria, corre 24×7 (es el caso de 30 de las 31 fuentes). '
    'Va junto con `ventana_hasta`: o las dos son NULL o ninguna.';
COMMENT ON COLUMN sources.ventana_hasta IS
    'Hora ART (exclusive) hasta la cual la fuente corre. Si es MENOR que '
    '`ventana_desde` la ventana cruza la medianoche (22:00–06:00 se lee como '
    '"de las 22 de un día a las 6 del siguiente"). `24:00` es válido y '
    'significa hasta el final del día.';

-- Las dos juntas o ninguna, y nunca iguales: `05:00–05:00` no se puede leer
-- como "cero minutos" ni como "todo el día" sin adivinar cuál de las dos.
ALTER TABLE sources DROP CONSTRAINT IF EXISTS ck_sources_ventana_horaria;
ALTER TABLE sources ADD CONSTRAINT ck_sources_ventana_horaria CHECK (
    (ventana_desde IS NULL) = (ventana_hasta IS NULL)
    AND (ventana_desde IS NULL OR ventana_desde <> ventana_hasta)
);

-- La única fuente con ventana hoy. 05:00 inclusive – 21:00 exclusive, ART:
-- mismo par que `sources/tomtom/fuente.py:VENTANA_HORARIA`, que a partir de
-- ahora es la copia y no el original (hay un test que verifica que no se
-- separen).
UPDATE sources
   SET ventana_desde = time '05:00',
       ventana_hasta = time '21:00'
 WHERE clave = 'tomtom'
   AND ventana_desde IS NULL;

-- ---------------------------------------------------------------------------
-- 2. ¿ESTAMOS DENTRO DE LA VENTANA?
-- ---------------------------------------------------------------------------
-- Se compara la hora LOCAL ART, no la UTC: la ventana es de negocio ("cuando
-- hay tránsito"), no de infraestructura, y el proyecto entero razona en
-- `America/Argentina/Buenos_Aires`. La zona es un parámetro con default para
-- que el test pueda ejercitar bordes sin depender de la TZ de la sesión.
CREATE OR REPLACE FUNCTION dentro_de_ventana(
    momento       timestamptz,
    ventana_desde time,
    ventana_hasta time,
    zona          text DEFAULT 'America/Argentina/Buenos_Aires'
) RETURNS boolean
LANGUAGE sql
STABLE
AS $$
    SELECT CASE
        -- Sin ventana declarada: siempre le toca.
        WHEN ventana_desde IS NULL OR ventana_hasta IS NULL THEN true
        -- Ventana normal dentro del día: [desde, hasta).
        WHEN ventana_hasta > ventana_desde
            THEN (momento AT TIME ZONE zona)::time >= ventana_desde
             AND (momento AT TIME ZONE zona)::time <  ventana_hasta
        -- Ventana que cruza la medianoche: [desde, 24:00) ∪ [00:00, hasta).
        ELSE (momento AT TIME ZONE zona)::time >= ventana_desde
          OR  (momento AT TIME ZONE zona)::time <  ventana_hasta
    END;
$$;

COMMENT ON FUNCTION dentro_de_ventana(timestamptz, time, time, text) IS
    'true si `momento` cae dentro de la ventana horaria diaria [desde, hasta) '
    'evaluada en hora local de `zona`. Sin ventana (NULL) siempre es true. Si '
    '`hasta` < `desde` la ventana cruza la medianoche.';

-- ---------------------------------------------------------------------------
-- 3. MINUTOS EN QUE LE TOCABA CORRER
-- ---------------------------------------------------------------------------
-- Cuánto del intervalo [desde, hasta] cae dentro de la ventana diaria. Es la
-- pieza que arregla `atraso_ciclos`.
--
-- Se recorre día por día en vez de resolverlo con aritmética modular a
-- propósito: el intervalo que se mide es el hueco entre dos corridas —horas,
-- rara vez más de un día— así que el bucle da dos o tres vueltas, y a cambio
-- cada borde se lee en el código en vez de deducirse. El día anterior al
-- primero también se visita porque una ventana que cruza la medianoche puede
-- haber arrancado ayer y seguir abierta hoy a la hora de `desde`.
--
-- Construir el borde como `(dia + ventana) AT TIME ZONE zona` —timestamp local
-- a timestamptz— y no al revés es lo que hace que la cuenta sea correcta si
-- alguna vez vuelve el horario de verano: la ventana es "de 5 a 21 hora de la
-- gente", y esos instantes se corren solos con el huso.
CREATE OR REPLACE FUNCTION minutos_habiles(
    desde         timestamptz,
    hasta         timestamptz,
    ventana_desde time,
    ventana_hasta time,
    zona          text DEFAULT 'America/Argentina/Buenos_Aires'
) RETURNS numeric
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    dia       date;
    ultimo    date;
    ini       timestamptz;
    fin       timestamptz;
    total_seg numeric := 0;
BEGIN
    IF desde IS NULL OR hasta IS NULL OR hasta <= desde THEN
        RETURN 0;
    END IF;

    -- Sin ventana: exactamente la fórmula de la migración 039, intacta. Que
    -- este camino sea una resta y nada más es lo que garantiza que las 30
    -- fuentes sin ventana no cambien ni un decimal.
    IF ventana_desde IS NULL OR ventana_hasta IS NULL THEN
        RETURN extract(epoch FROM (hasta - desde)) / 60.0;
    END IF;

    dia    := (desde AT TIME ZONE zona)::date - 1;
    ultimo := (hasta AT TIME ZONE zona)::date;

    WHILE dia <= ultimo LOOP
        ini := (dia + ventana_desde) AT TIME ZONE zona;
        IF ventana_hasta > ventana_desde THEN
            fin := (dia + ventana_hasta) AT TIME ZONE zona;
        ELSE
            fin := ((dia + 1) + ventana_hasta) AT TIME ZONE zona;
        END IF;

        total_seg := total_seg + greatest(
            0,
            extract(epoch FROM (least(hasta, fin) - greatest(desde, ini)))
        );
        dia := dia + 1;
    END LOOP;

    RETURN total_seg / 60.0;
END;
$$;

COMMENT ON FUNCTION minutos_habiles(timestamptz, timestamptz, time, time, text) IS
    'Minutos del intervalo [desde, hasta] que caen dentro de la ventana horaria '
    'diaria [ventana_desde, ventana_hasta), en hora local de `zona`. Sin ventana '
    '(NULL) devuelve el intervalo entero. Es "cuánto tiempo le tocaba correr a '
    'la fuente", que es lo que `cobertura_fuentes.atraso_ciclos` divide por la '
    'frecuencia declarada.';

-- ---------------------------------------------------------------------------
-- 4. LA VISTA
-- ---------------------------------------------------------------------------
-- Se reescribe entera (CREATE OR REPLACE no deja reordenar ni sacar columnas;
-- las tres nuevas van al final, así `cli.py cobertura`, `/cobertura` y
-- `core/probabilidad.py` siguen leyendo lo mismo que antes).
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
    -- Tiempo de RELOJ desde la ultima corrida. No se toca: "hace 631 min que no
    -- corre" es cierto para tomtom a las 05 h aunque no este atrasada, y es el
    -- numero con el que se diagnostica un proceso muerto.
    case when c.ultima_corrida is null then null
         else round(extract(epoch from (now() - c.ultima_corrida)) / 60)::int
    end                                     as atraso_min,
    -- Atraso relativo a la frecuencia declarada: 1.0 = justo a tiempo, 12.0 = la
    -- fuente lleva doce ciclos sin correr. Es el numero comparable entre una
    -- fuente de 30 min y una de 720.
    --
    -- Desde la migracion 073 el numerador son los minutos HABILES (los que
    -- caen dentro de `sources.ventana_desde/hasta`), no los de reloj: una
    -- fuente que no corre porque no le toca no esta atrasada. Para las fuentes
    -- sin ventana —30 de 31— `minutos_habiles` es la misma resta de antes y el
    -- valor no cambia.
    case when c.ultima_corrida is null or s.frecuencia_minutos is null
              or s.frecuencia_minutos = 0 then null
         else round(
             minutos_habiles(c.ultima_corrida, now(), s.ventana_desde, s.ventana_hasta)
             / s.frecuencia_minutos, 2)
    end                                     as atraso_ciclos,
    coalesce(o.observaciones, 0)            as observaciones,
    coalesce(o.observaciones_con_geom, 0)   as observaciones_con_geom,
    coalesce(t.observaciones_en_tramo, 0)   as observaciones_en_tramo,
    -- Columnas nuevas (073), al final para no romper el orden de la vista.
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
    'Una fila por fuente: ultima corrida real (sin dry-run), atraso contra su '
    'frecuencia declarada, corridas fallidas (parcial y error cuentan) y que '
    'porcentaje de sus observaciones tiene geometria y cae sobre un tramo. '
    '`atraso_min` es tiempo de reloj; `atraso_habil_min` y `atraso_ciclos` '
    'cuentan solo el tiempo dentro de la ventana horaria de la fuente '
    '(migracion 073), asi que una fuente que no corre porque no le toca no '
    'figura atrasada.';
