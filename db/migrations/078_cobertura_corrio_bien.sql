-- 078_cobertura_corrio_bien.sql
--
-- "CORRIÓ" Y "CORRIÓ BIEN" NO SON LO MISMO, Y EL MOTOR LEÍA EL PRIMERO.
--
-- `cobertura_fuentes.ultima_corrida` es, desde la migración 039,
-- `max(iniciada_en) FILTER (WHERE NOT dry_run)` — **sin filtrar por `estado`**. O
-- sea que una corrida que terminó en `error` refresca ese número exactamente igual
-- que una que trajo datos. Y `probabilidad.fuentes_degradadas` decide sobre
-- `atraso_ciclos`, que se calcula a partir de ahí.
--
-- Medido el 2026-08-17, y es el caso que motiva esta migración:
--
--     tomtom: ok 4 (último 15/08 15:26) · parcial 1 · error 12 (último 17/08 05:43)
--     los 12 errores son el MISMO: `TomTom respondio 401 ... "You are missing
--     valid authentication credentials"` — es la API key, no el horario.
--
--     cobertura_fuentes decía: ultima_corrida = 17/08 05:43, atraso_ciclos = 1,93
--     contra un tope de 3. O sea **"sana"**, con 46 h sin un solo dato.
--
-- La migración 073 (`minutos_habiles`) no tiene nada que ver con esto y conviene
-- decirlo para que nadie la culpe: esa arregló que el atraso contara horas fuera
-- de la ventana 05–21, y bajó a tomtom de 3,51 a 0,86 ciclos porque estaba
-- prendiendo `cobertura_degradada` sobre una fuente que en ese momento estaba
-- sana. Este agujero es anterior e independiente: no es que el atraso esté mal
-- medido, es que se mide sobre el evento equivocado.
--
-- QUÉ SE HACE, Y POR QUÉ NO SE CAMBIA LA COLUMNA VIEJA
-- ----------------------------------------------------------------------------
-- `ultima_corrida` **no se toca**. "Hace 631 minutos que el proceso no corre" es
-- una afirmación cierta y útil: es con la que se diagnostica un scheduler muerto,
-- y es distinta de "hace 46 h que no entra un dato". Cambiarle el significado a
-- una columna que ya leen dos pantallas rompería el diagnóstico que hoy funciona.
--
-- Se agregan tres columnas al lado, y cada una contesta una pregunta distinta:
--
--   * `ultima_corrida_ok`  — cuándo entró un dato por última vez.
--   * `atraso_ciclos_ok`   — ese mismo atraso en unidades de ciclo declarado, que
--                            es el número comparable entre una fuente de 30 min y
--                            una de 720. Mismos minutos HÁBILES que la 073.
--   * `corridas_ok`        — cuántas veces trajo datos en toda su historia. Sirve
--                            para separar "nunca corrió" de "corrió y nunca
--                            funcionó", que para un operador son dos problemas
--                            distintos: uno es un scheduler o un registro, el otro
--                            es una credencial o un formato.
--
-- QUÉ CUENTA COMO "OK", Y POR QUÉ `parcial` NO
-- ----------------------------------------------------------------------------
-- Se usa exactamente el complemento de `corridas_fallidas`, que la 039 ya definió
-- como `estado IN ('parcial','error') OR error_mensaje IS NOT NULL`. Así que `ok`
-- es `estado = 'ok' AND error_mensaje IS NULL`, y una `parcial` **no** cuenta.
--
-- Es discutible y por eso está escrito: una corrida parcial trajo algo. La razón
-- de dejarla afuera es la coherencia — si `parcial` contara como OK acá y como
-- fallida en `corridas_fallidas`, la misma fila estaría en los dos lados y
-- cualquiera que sume las columnas obtendría un número que no cierra. Si algún día
-- se decide que `parcial` alimenta, hay que moverla en los DOS lugares a la vez.
-- Hoy hay 1 sola corrida `parcial` en toda la base (tomtom, 15/08 09:27), así que
-- la decisión no cambia ningún número actual.

-- ---------------------------------------------------------------------------
-- La vista, idéntica a la de la 075 salvo el CTE `corridas` y tres columnas
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW cobertura_fuentes AS
with corridas as (
    select r.source_id,
           max(r.iniciada_en) filter (where not r.dry_run)          as ultima_corrida,
           -- Lo nuevo: la última que efectivamente trajo datos. El filtro es el
           -- complemento exacto de `corridas_fallidas`, no una definición nueva.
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
           -- El tercer balde, que hasta hoy no existía y por eso las cuentas no
           -- cerraban. Una corrida con `estado IS NULL` es una corrida que
           -- ARRANCÓ Y NUNCA CERRÓ: el proceso se murió entre el INSERT inicial
           -- y el UPDATE final. La 039 la excluye de `corridas_fallidas` (su
           -- filtro es `estado IN ('parcial','error') OR error_mensaje IS NOT
           -- NULL`, y `NULL IN (...)` es NULL, no true), así que quedaba fuera de
           -- los dos lados y era invisible. Es exactamente la misma clase de
           -- agujero que esta migración arregla —algo que no salió bien y no se
           -- ve— así que se cuenta en vez de absorberla en cualquiera de los dos.
           -- Medido al aplicar: 1 corrida, de `conae`.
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
    end                                     as atraso_habil_min,
    -- ------------------------------------------------------------------
    -- LO NUEVO DE LA 078, y va al final por una razón mecánica: `CREATE OR
    -- REPLACE VIEW` sólo permite AGREGAR columnas al final. Intercalarlas al
    -- lado de sus hermanas sería más legible pero exige `DROP VIEW`, y eso
    -- rompe cualquier dependiente por un tema cosmético. El orden de las
    -- columnas de una vista no es documentación: el comentario sí.
    -- ------------------------------------------------------------------
    c.ultima_corrida_ok,
    coalesce(c.corridas_ok, 0)              as corridas_ok,
    coalesce(c.corridas_sin_cerrar, 0)      as corridas_sin_cerrar,
    -- El mismo atraso que `atraso_ciclos`, pero desde la última corrida que
    -- TRAJO DATOS. Es el que tiene que leer el motor: a una amenaza no le
    -- importa que el proceso se haya ejecutado, le importa que haya entrado una
    -- observación.
    case when c.ultima_corrida_ok is null or s.frecuencia_minutos is null
              or s.frecuencia_minutos = 0 then null
         else round(
             minutos_habiles(c.ultima_corrida_ok, now(), s.ventana_desde, s.ventana_hasta)
             / s.frecuencia_minutos, 2)
    end                                     as atraso_ciclos_ok
from sources s
left join corridas     c on c.source_id = s.id
left join obs          o on o.source_id = s.id
left join obs_en_tramo t on t.source_id = s.id;

comment on view cobertura_fuentes is
    'Estado de cada fuente: cuándo corrió, cuándo corrió BIEN, cuánto se atrasó y '
    'cuántas observaciones aportó. `ultima_corrida` / `atraso_ciclos` miden que el '
    'PROCESO se ejecutó (diagnóstico de scheduler muerto); `ultima_corrida_ok` / '
    '`atraso_ciclos_ok` miden que entró un DATO, y son los que lee el motor '
    '(migración 078): un 401 refrescaba el primero igual que un éxito.';

-- ---------------------------------------------------------------------------
-- Verificación de una sola vez (no una constraint)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_descuadre integer;
    v_tomtom    record;
BEGIN
    -- (a) las cuentas cierran, y con los TRES baldes. Es la invariante que
    -- justifica dejar `parcial` del lado de las fallidas y no de los dos lados, y
    -- la que destapó que existía un tercer caso (`estado IS NULL`) que nadie
    -- contaba. Si mañana aparece un cuarto, esto lo va a frenar en `db migrate`,
    -- que es donde se quiere que aparezca.
    SELECT count(*) INTO v_descuadre
      FROM cobertura_fuentes
     WHERE corridas <> corridas_ok + corridas_fallidas + corridas_sin_cerrar;
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% fuentes donde corridas <> ok + fallidas + sin_cerrar '
            '(apareció un estado de corrida que la vista no clasifica)', v_descuadre;
    END IF;

    -- (b) una corrida OK es también una corrida: el atraso de datos nunca puede
    -- ser MENOR que el atraso de proceso.
    SELECT count(*) INTO v_descuadre
      FROM cobertura_fuentes
     WHERE ultima_corrida_ok > ultima_corrida;
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% fuentes con ultima_corrida_ok posterior a ultima_corrida',
            v_descuadre;
    END IF;

    -- (c) el caso que motivó la migración, dejado por escrito. No se exige nada
    -- sobre él —el día que se arregle la credencial esto tiene que seguir
    -- aplicándose sin fallar—: se informa, para que quede en el log de `db migrate`
    -- qué se veía cuando se escribió.
    SELECT clave, atraso_ciclos, atraso_ciclos_ok, corridas_ok, corridas_fallidas
      INTO v_tomtom
      FROM cobertura_fuentes WHERE clave = 'tomtom';
    IF v_tomtom.clave IS NOT NULL THEN
        RAISE NOTICE 'tomtom al aplicar la 078: atraso_ciclos=% atraso_ciclos_ok=% ok=% fallidas=%',
            v_tomtom.atraso_ciclos, v_tomtom.atraso_ciclos_ok,
            v_tomtom.corridas_ok, v_tomtom.corridas_fallidas;
    END IF;
END $$;
