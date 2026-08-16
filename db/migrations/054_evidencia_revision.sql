-- 054_evidencia_revision.sql
--
-- `amenaza_evidencia.event_revision_id`: QUÉ VERSIÓN del evento usó el motor.
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA
-- ---------------------------------------------------------------------------
-- `amenaza_evidencia` (migración 030) apunta al evento por id. Pero un evento
-- **cambia en su lugar**: entra como `corte_parcial` severidad media, tres
-- horas después pasa a `corte_total` severidad alta, y el `event_id` sigue
-- siendo el mismo. Cuando el backtest abre una amenaza del 12 de agosto y
-- pregunta "¿sobre qué la calculamos?", el JOIN por `event_id` le devuelve el
-- evento de HOY. Eso no es una imprecisión menor: es exactamente la fuga de
-- información futura que invalida una medición de precisión — se juzga una
-- inferencia con datos que en el momento de inferir no existían.
--
-- Desde la migración 053 la versión existe (`event_revisiones`), y se podía
-- cruzar por timestamp: `evento_como_se_veia(event_id, amenazas.calculado_en)`.
-- Eso es una APROXIMACIÓN por dos motivos, y el segundo es fatal:
--
--   1. `calculado_en` es el instante en que se cerró la corrida del motor, no
--      el instante exacto en que leyó ese evento. Si una revisión se abrió
--      entre medio, el cruce elige la equivocada. Es raro, pero es silencioso.
--   2. **Se rompe del todo cuando `event_id` quedó en NULL.** Hoy son 47.845
--      de 135.222 filas (medido, ver abajo): sin `event_id` no hay nada que
--      cruzar, ni por timestamp ni de ninguna otra forma. El daño ya está hecho
--      —lo hizo el reproceso que quemaba ids antes de la migración 038— y esta
--      columna no lo repara. Lo que hace es que **no vuelva a pasar**: el
--      enlace a la revisión sobrevive a que `event_id` se ponga en NULL, porque
--      son dos FK distintas y la revisión no se borra cuando se borra el evento
--      salvo por el CASCADE de `event_revisiones` (ver más abajo).
--
-- La columna guarda el dato en vez de deducirlo. Es el mismo criterio con el
-- que la 030 eligió una tabla hija con FK en lugar de un array de ids: "de
-- dónde salió esto" tiene que seguir siendo respondible, no reconstruible.
--
-- ---------------------------------------------------------------------------
-- POR QUÉ LO LLENA UN TRIGGER Y NO `core/probabilidad.py`
-- ---------------------------------------------------------------------------
-- El INSERT de la evidencia vive en `core/probabilidad._persistir`, que arma
-- las filas desde `Aporte` (que tiene `event_id` y `observation_id`, no una
-- revisión). Llenar la columna desde ahí obligaría a que cada `Aporte` nuevo se
-- acuerde de resolver la revisión, y el día que alguien agregue una señal y se
-- olvide, la fila entra con NULL y nadie se entera hasta el backtest siguiente.
-- Es la misma discusión que resolvió la migración 053 a favor del trigger, y
-- con el mismo argumento: un registro que depende de la disciplina del llamador
-- miente en silencio.
--
-- El trigger resuelve la revisión con la MISMA pregunta que hace el backtest —
-- `tstzrange(conocido_desde, conocido_hasta) @> amenazas.calculado_en` — así
-- que la columna y el cruce por timestamp coinciden siempre que el cruce sea
-- válido. La columna gana en los dos casos en que el cruce falla: cuando
-- `event_id` se pierde y cuando la revisión cambia después.
--
-- Costo: un SELECT por índice por fila de evidencia con `event_id`. La corrida
-- del motor escribe sólo los cambios (`cambio_significativo`), así que son
-- decenas de filas por ciclo, no decenas de miles.
--
-- ---------------------------------------------------------------------------
-- BACKFILL: HONESTO SOBRE LO QUE PUEDE Y LO QUE NO
-- ---------------------------------------------------------------------------
-- Se llena lo que se puede y se dice qué no:
--
--   * filas con `event_id`: se resuelve por `calculado_en`. Como
--     `event_revisiones` nació con la migración 053 y su backfill le puso a
--     cada evento UNA revisión que arranca en `primera_vez_visto`, casi todas
--     van a caer en una revisión `motivo = 'backfill'`, que **no es un estado
--     observado** sino los valores de hoy proyectados hacia atrás. O sea: el
--     enlace es correcto, el contenido de la revisión apuntada es una
--     reconstrucción. Un backtest serio filtra por `motivo` y lo sabe.
--   * filas con `event_id` en NULL: quedan en NULL y no hay forma de
--     recuperarlas. Su evento ya no existe y su revisión nunca existió.
--   * filas de señales que no nacen de un reporte (clima, nivel de río, tasa
--     base): `event_id` es NULL **por diseño** (ver la 030) y `event_revision_id`
--     también. No es una pérdida.
--
-- Idempotente: sólo toca filas con `event_revision_id IS NULL`.

ALTER TABLE amenaza_evidencia
    -- ON DELETE SET NULL, igual que `event_id` (migración 035): borrar un
    -- evento no puede hacer fallar un DELETE. En la práctica no se dispara —
    -- `dedup.eliminar_eventos_huerfanos` no borra ningún evento que tenga
    -- evidencia apuntándolo, justamente para no romper esta cadena.
    ADD COLUMN IF NOT EXISTS event_revision_id bigint
        REFERENCES event_revisiones(id) ON DELETE SET NULL;

COMMENT ON COLUMN amenaza_evidencia.event_revision_id IS
    'QUÉ VERSIÓN del evento usó el motor: la revisión de `event_revisiones` '
    'cuya ventana de conocimiento contiene `amenazas.calculado_en`. El evento '
    'cambia en su lugar, así que sin esto un backtest que hace JOIN por '
    '`event_id` juzga la inferencia con el evento de HOY (información que en '
    'el momento de inferir no existía). Lo llena el trigger '
    '`tr_amenaza_evidencia_revision`; nadie lo escribe a mano. NULL cuando la '
    'señal no nace de un reporte (clima, río, tasa base) o cuando el enlace al '
    'evento ya se había perdido.';

CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_revision
    ON amenaza_evidencia (event_revision_id) WHERE event_revision_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- EL TRIGGER
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION amenaza_evidencia_revision()
RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    momento timestamptz;
BEGIN
    IF NEW.event_id IS NULL OR NEW.event_revision_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    -- El instante que define la versión es el de la INFERENCIA, no el del
    -- INSERT: `_persistir` escribe todas las amenazas de una corrida al final,
    -- y `calculado_en` es el momento con el que el motor las fechó.
    SELECT a.calculado_en INTO momento FROM amenazas a WHERE a.id = NEW.amenaza_id;

    SELECT r.id INTO NEW.event_revision_id
      FROM event_revisiones r
     WHERE r.event_id = NEW.event_id
       AND tstzrange(r.conocido_desde, r.conocido_hasta) @> momento
     LIMIT 1;

    -- Sin revisión que contenga `calculado_en`, el evento todavía no existía
    -- para el sistema en ese instante (pasa cuando la amenaza se fecha con un
    -- `calculado_en` anterior al alta del evento). Se cae a la revisión
    -- vigente, que es la que el motor efectivamente tenía delante al leer la
    -- fila de `events`.
    IF NEW.event_revision_id IS NULL THEN
        SELECT r.id INTO NEW.event_revision_id
          FROM event_revisiones r
         WHERE r.event_id = NEW.event_id AND r.conocido_hasta IS NULL
         LIMIT 1;
    END IF;

    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION amenaza_evidencia_revision() IS
    'Trigger de `amenaza_evidencia`: resuelve `event_revision_id` con la misma '
    'pregunta que hace el backtest (`tstzrange(...) @> amenazas.calculado_en`). '
    'Va en la base y no en `core/probabilidad._persistir` para que ninguna '
    'señal nueva pueda olvidarse de llenarlo.';

DROP TRIGGER IF EXISTS tr_amenaza_evidencia_revision ON amenaza_evidencia;
CREATE TRIGGER tr_amenaza_evidencia_revision
    BEFORE INSERT ON amenaza_evidencia
    FOR EACH ROW
    EXECUTE FUNCTION amenaza_evidencia_revision();

-- ---------------------------------------------------------------------------
-- BACKFILL
-- ---------------------------------------------------------------------------

UPDATE amenaza_evidencia ev
   SET event_revision_id = r.id
  FROM amenazas a, event_revisiones r
 WHERE ev.amenaza_id = a.id
   AND ev.event_id IS NOT NULL
   AND ev.event_revision_id IS NULL
   AND r.event_id = ev.event_id
   AND tstzrange(r.conocido_desde, r.conocido_hasta) @> a.calculado_en;

-- Las que quedaron afuera porque la amenaza es anterior a que el evento
-- existiera para el sistema: se les da la revisión más antigua del evento, que
-- es la única que puede describir ese momento. Se hace aparte y no en el UPDATE
-- de arriba para que la consulta de arriba siga siendo exactamente la pregunta
-- del backtest.
UPDATE amenaza_evidencia ev
   SET event_revision_id = (
        SELECT r.id FROM event_revisiones r
         WHERE r.event_id = ev.event_id
         ORDER BY r.conocido_desde
         LIMIT 1
       )
 WHERE ev.event_id IS NOT NULL
   AND ev.event_revision_id IS NULL;

-- ---------------------------------------------------------------------------
-- LA CONSULTA QUE JUSTIFICA LA COLUMNA
-- ---------------------------------------------------------------------------
-- "Recuperá el evento como se veía cuando el motor lo usó", sin tocar `events`
-- (que es el estado de HOY) y sin depender de que `event_id` siga vivo.
CREATE OR REPLACE VIEW amenaza_evidencia_como_se_veia AS
SELECT ev.id            AS evidencia_id,
       ev.amenaza_id,
       ev.senal,
       ev.aporte,
       a.calculado_en,
       a.tramo_id,
       a.ventana_horas,
       ev.event_id      AS event_id_hoy,
       r.event_id       AS event_id_usado,
       r.id             AS event_revision_id,
       r.motivo         AS revision_motivo,
       r.tipo,
       r.severidad,
       r.estado,
       r.ruta,
       r.km_desde,
       r.km_hasta,
       r.confianza,
       r.probabilidad_ocurrencia,
       r.vigencia_desde,
       r.vigencia_hasta,
       r.ocurrido_desde,
       r.ocurrido_hasta,
       r.conocido_desde,
       r.conocido_hasta
  FROM amenaza_evidencia ev
  JOIN amenazas a ON a.id = ev.amenaza_id
  LEFT JOIN event_revisiones r ON r.id = ev.event_revision_id;

COMMENT ON VIEW amenaza_evidencia_como_se_veia IS
    'Cada fila de evidencia junto al evento TAL COMO SE VEÍA cuando el motor lo '
    'usó, leído de `event_revisiones` y no de `events`. `event_id_hoy` puede '
    'ser NULL (enlace perdido) mientras `event_id_usado` sigue respondiendo: '
    'esa es toda la diferencia que introduce la migración 054.';
