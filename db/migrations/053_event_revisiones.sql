-- 053_event_revisiones.sql
--
-- `event_revisiones`: qué sabía el sistema de UN evento en CADA instante.
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA
-- ---------------------------------------------------------------------------
-- `events` se actualiza EN SU LUGAR. Guarda el primer momento
-- (`primera_vez_visto`), el último (`ultima_actualizacion`) y el estado de hoy.
-- Con eso alcanza para medir anticipación (`primera_vez_visto <
-- ocurrido_desde`) y nada más: **no se puede reconstruir qué decía el sistema
-- hace ocho horas**. Si un tramo entró como `corte_parcial` y tres horas
-- después pasó a `corte_total`, hoy no queda rastro ni de que cambió ni de
-- cuándo. Sin eso no hay precisión por severidad, ni por ventana, ni backtest
-- honesto: la pregunta que define un backtest es "¿qué sabía el sistema en el
-- momento T?" y hasta esta migración la respuesta era "lo que sabe ahora".
--
-- Es exactamente la carencia que del lado de la inferencia ya estaba resuelta:
-- `amenazas` (migración 030) es un REGISTRO DE CAMBIOS con `calculado_en`, y su
-- comentario dice textualmente que sin el historial es imposible medir si la
-- amenaza acertó. Los hechos reportados no tenían su equivalente. Esta tabla lo
-- es, con el mismo criterio de retención de la migración 034: **lo que sirve
-- para el backtest no se borra; lo redundante no se escribe**.
--
-- ---------------------------------------------------------------------------
-- BITEMPORAL: DOS TIEMPOS QUE NO SON EL MISMO
-- ---------------------------------------------------------------------------
-- `events` ya tiene un eje temporal del MUNDO: `vigencia_desde/hasta`,
-- `ocurrido_desde/hasta` (cuándo pasa el hecho). Esta tabla agrega el eje de
-- NUESTRO CONOCIMIENTO: entre `conocido_desde` y `conocido_hasta`, esto era lo
-- que el sistema afirmaba sobre el evento.
--
-- Los nombres son deliberadamente distintos de `vigencia_*` justamente para que
-- no se confundan: en la literatura esto es *transaction time* y aquello es
-- *valid time*. La especificación externa que pide esta tabla los llama
-- `valid_from` / `valid_to` de cada revisión — son estos dos, no los del hecho.
--   * `conocido_desde` = valid_from de la revisión.
--   * `conocido_hasta` = valid_to de la revisión; NULL = revisión vigente hoy.
--
-- ---------------------------------------------------------------------------
-- QUÉ CUENTA COMO CAMBIO SIGNIFICATIVO (y por qué no todo)
-- ---------------------------------------------------------------------------
-- Una fila por corrida serían millones de copias idénticas sin información,
-- exactamente el problema que `core/probabilidad.cambio_significativo` ya
-- resolvió para `amenazas`. Se sigue ese criterio, con las adaptaciones que
-- pide el dominio:
--
--   * Enums y conteos, CUALQUIER cambio: `tipo`, `severidad`, `estado`,
--     `naturaleza_ventana`, `cantidad_fuentes`, y `contradicho` (que otra
--     fuente lo desmienta o deje de desmentirlo).
--   * Números, cambio mayor a `delta_minimo` = 0,05 (el mismo de
--     `reglas_probabilidad.yaml`): `confianza`, `probabilidad_ocurrencia`.
--     Aparecer o desaparecer (NULL ↔ valor) siempre es cambio: NULL no es 0.
--   * Ejes temporales, CUALQUIER cambio: `vigencia_desde/hasta`,
--     `ocurrido_desde/hasta`, `publicado_en`. Si la fuente corre el horario del
--     corte, cambió la predicción y eso es lo que el backtest evalúa.
--   * Posición, CUALQUIER cambio: `ruta`, `km_desde`, `km_hasta`. Va más allá
--     del mínimo pedido a propósito: la unidad de análisis del backtest es el
--     tramo, y un evento que se corre 40 km afecta a otros tramos.
--
-- Quedan AFUERA, deliberadamente:
--   * `ultima_actualizacion` y `primera_vez_visto`: son de NUESTRO reloj, no del
--     hecho. `ultima_actualizacion` se mueve en cada corrida que reconfirma lo
--     mismo; incluirla haría una revisión por ciclo, que es justo lo que esta
--     tabla evita. (Es el mismo criterio con el que la migración 038 los dejó
--     fuera de `clave_estable`.)
--   * `resumen`, `causa`, `localidad`, `provincia`, `jurisdiccion`: texto
--     descriptivo. Cambia cuando entra otra fuente con una descripción más
--     larga, sin que cambie el hecho. Su contenido de cada momento sigue
--     entero e inmutable en `raw_documents`.
--   * `geom`, `corredores`, `clave_estable`, `revisado_*`: geometría derivada,
--     identidad y anotación humana, ninguna es un cambio del hecho.
--
-- LATIDO. Igual que en `amenazas`, un heartbeat de 24 h fuerza una revisión
-- aunque nada cambie, para que el silencio no sea ambiguo ("no cambió" vs. "no
-- se volvió a mirar"). Es más débil que en `amenazas` — acá `ultima_actualizacion`
-- ya dice cuándo alguien lo reportó por última vez — así que va a 24 h y no a
-- 12: unas 250 filas por día para 250 eventos activos.
--
-- ---------------------------------------------------------------------------
-- POR QUÉ UN TRIGGER Y NO CÓDIGO PYTHON
-- ---------------------------------------------------------------------------
-- `events` se escribe desde varios lugares: `dedup.recalcular_evento`,
-- `dedup.marcar_vencidos` (UPDATE masivo), `dedup.eliminar_eventos_huerfanos`,
-- `_evento_por_clave_estable` (reapertura), el veredicto humano de la web y
-- cualquier UPDATE a mano en psql. Un registro de cambios que dependa de que
-- cada llamador se acuerde de llamarlo miente el día que alguien agrega un
-- UPDATE nuevo — y miente en silencio, que es la peor forma. El trigger no se
-- puede saltear.
--
-- COLAPSO POR TRANSACCIÓN. `conocido_desde` usa `now()`, que en Postgres es el
-- inicio de la TRANSACCIÓN, no el instante de la sentencia. Es a propósito:
-- `consolidar_observacion` inserta el evento y enseguida lo recalcula, dos
-- UPDATE en la misma transacción, y los estados intermedios nunca existieron
-- para nadie de afuera. Todos los cambios de una transacción colapsan en UNA
-- revisión, sin intervalos de duración cero.
--
-- ---------------------------------------------------------------------------
-- REPROCESO: LA TRAMPA
-- ---------------------------------------------------------------------------
-- `runner.reprocesar_raw_document` vuelve a leer un documento YA guardado. Eso
-- **no es un cambio del hecho en el mundo**: es que nosotros volvimos a leer lo
-- mismo. Si cada reproceso generara una revisión, el historial mentiría sobre
-- cuántas veces cambió la realidad, y mentiría justo en la dirección peor
-- (inflando la aparente volatilidad de los eventos que más reprocesamos).
--
-- Dos reglas:
--   1. Un reproceso que da los MISMOS valores no genera ninguna revisión. Sale
--      solo del criterio de cambio significativo: si nada de lo mirado se
--      movió, no hay fila. El latido tampoco se dispara en un reproceso — un
--      re-lectura nuestra no es evidencia de que el mundo siga igual.
--   2. Un reproceso que SÍ cambia valores (cambió el extractor, cambió el
--      prompt) genera una revisión, porque nuestro conocimiento efectivamente
--      cambió, pero marcada `motivo = 'reproceso'`. El backtest que quiera
--      contar cambios del mundo filtra `motivo IN ('alta','cambio')`; el que
--      quiera saber qué mostraba el dashboard a las 08:00 las usa todas.
-- La marca la pone `runner.reprocesar_raw_document` con un GUC de transacción
-- (`observatorio.revision_motivo`), que el trigger lee.
--
-- OJO, defecto ya existente que esto deja a la vista: un reproceso BORRA las
-- observaciones y las reinserta con `creado_en = now()`, o sea le resetea la
-- frescura al evento. Un evento viejo con la penalidad de −0,2 por
-- desactualización la pierde al reprocesarlo y su confianza salta. No lo
-- arregla esta migración; ahora al menos queda registrado y con `motivo`
-- distinguible.
--
-- ---------------------------------------------------------------------------
-- RETENCIÓN: NO SE PURGA
-- ---------------------------------------------------------------------------
-- Cuentas sobre lo medido, no estimado: 468 eventos (240 activos, 228
-- vencidos) y 471 revisiones ocupan 160 kB de heap y 424 kB de índices. La
-- fila en sí son 154 bytes (`pg_column_size`); con overhead de página e
-- índices da del orden de **1 kB por revisión** (los índices están inflados
-- por el tamaño mínimo de una tabla chica; a escala baja a ~700 B, y el caro
-- es el GiST de la restricción de exclusión).
--
-- Con ~250 eventos activos, un par de cambios reales por día cada uno más un
-- latido diario, son ~750 filas/día ≈ 275.000 filas/año ≈ **200–300 MB/año**.
-- No es despreciable, pero es el precio de poder responder la pregunta.
--
-- NO se purga. Esta tabla ES el insumo del backtest, igual que `amenazas` (que
-- tampoco se borra nunca, migración 034): borrar una revisión es exactamente
-- perder "qué sabíamos en el momento T". Si algún día el volumen molesta, hay
-- dos palancas antes de tocar la evidencia, en este orden:
--   1. subir el latido (o apagarlo con
--      `observatorio.revision_heartbeat_horas`): es un tercio de las filas y es
--      informativo, no evidencia. Se distingue por `motivo = 'latido'`, así que
--      la purga sería un DELETE de una línea.
--   2. nada más. Las revisiones con `campos_cambiados` no vacío son el dato.
-- Hoy no hace falta ninguna de las dos.

-- Rangos + igualdad en el mismo índice GiST: lo necesita la restricción de
-- exclusión de abajo, que es lo que hace imposible el solape.
CREATE EXTENSION IF NOT EXISTS btree_gist;

DO $$ BEGIN
    CREATE TYPE motivo_revision AS ENUM (
        'alta',       -- primera revisión del evento
        'cambio',     -- cambio significativo durante la ingesta normal
        'reproceso',  -- cambió por releer un documento, NO cambió el mundo
        'latido',     -- nada cambió; se registra para que el silencio no sea ambiguo
        'backfill'    -- reconstruida por esta migración: NO es un estado observado
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS event_revisiones (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id                bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,

    -- El eje de nuestro conocimiento (valid_from / valid_to de la spec).
    conocido_desde          timestamptz NOT NULL,
    conocido_hasta          timestamptz,

    motivo                  motivo_revision NOT NULL,
    campos_cambiados        text[] NOT NULL DEFAULT '{}',
    ingestion_run_id        bigint REFERENCES ingestion_runs(id) ON DELETE SET NULL,

    -- Foto de los campos vigilados. Columnas tipadas y no un jsonb: son los
    -- campos sobre los que el backtest va a agrupar y filtrar (precisión por
    -- severidad, por tipo, por ventana) y un jsonb obligaría a castear en cada
    -- consulta y renunciar a los enums.
    tipo                    tipo_evento NOT NULL,
    severidad               severidad,
    estado                  estado_evento NOT NULL,
    naturaleza_ventana      naturaleza_ventana NOT NULL,
    ruta                    text,
    km_desde                numeric,
    km_hasta                numeric,
    confianza               numeric(3, 2) NOT NULL,
    probabilidad_ocurrencia numeric(3, 2),
    cantidad_fuentes        integer NOT NULL,
    contradicho             boolean NOT NULL DEFAULT false,
    vigencia_desde          timestamptz,
    vigencia_hasta          timestamptz,
    ocurrido_desde          timestamptz,
    ocurrido_hasta          timestamptz,
    publicado_en            timestamptz,

    -- No se vigilan (no disparan revisión), pero se guardan porque responden
    -- "hacía cuánto que nadie lo reportaba cuando el sistema decía esto".
    primera_vez_visto       timestamptz NOT NULL,
    ultima_actualizacion    timestamptz NOT NULL,

    CONSTRAINT event_revisiones_ventana_ordenada
        CHECK (conocido_hasta IS NULL OR conocido_hasta > conocido_desde)
);

-- LA garantía: para un mismo evento, dos revisiones no pueden solaparse. Con
-- `conocido_hasta` NULL el rango es infinito por arriba, así que además impide
-- que haya dos revisiones abiertas a la vez. Es una restricción y no una
-- convención del código a propósito: el pedido era que no dependiera de que el
-- código se porte bien.
DO $$ BEGIN
    ALTER TABLE event_revisiones
        ADD CONSTRAINT event_revisiones_sin_solape
        EXCLUDE USING gist (
            event_id WITH =,
            tstzrange(conocido_desde, conocido_hasta) WITH &&
        );
EXCEPTION WHEN duplicate_table THEN NULL;
          WHEN duplicate_object THEN NULL; END $$;

CREATE INDEX IF NOT EXISTS ix_event_revisiones_evento
    ON event_revisiones (event_id, conocido_desde DESC);
CREATE INDEX IF NOT EXISTS ix_event_revisiones_abierta
    ON event_revisiones (event_id) WHERE conocido_hasta IS NULL;
-- No hay un índice propio para "todo lo que el sistema sabía a las 08:00": el
-- de la restricción de exclusión ya indexa `tstzrange(conocido_desde,
-- conocido_hasta)`, y por eso `eventos_como_se_veian` se escribe con el
-- operador de contención `@>` y no con dos comparaciones sueltas — con `@>` el
-- planificador puede usar ese GiST, con `<=`/`>` no. Un cuarto índice sobre una
-- tabla que crece ~275.000 filas al año se paga en disco todos los días.

COMMENT ON TABLE event_revisiones IS
    'Historial append-only de UN evento: qué afirmaba el sistema entre '
    '`conocido_desde` y `conocido_hasta`. Es el eje de NUESTRO conocimiento '
    '(transaction time), distinto del eje del hecho (`events.vigencia_*`, '
    '`events.ocurrido_*`). Lo escribe el trigger `tr_events_revision`; nadie '
    'lo escribe a mano. Sin esta tabla no se puede responder "qué sabía el '
    'sistema en el momento T", que es la pregunta que define un backtest.';
COMMENT ON COLUMN event_revisiones.conocido_desde IS
    '`valid_from` de la revisión: desde cuándo el sistema afirmaba esto. Usa '
    '`now()` (inicio de transacción), así que todos los cambios de una misma '
    'transacción colapsan en una sola revisión.';
COMMENT ON COLUMN event_revisiones.conocido_hasta IS
    '`valid_to`. NULL = es la revisión vigente. Se cierra exactamente con el '
    '`conocido_desde` de la siguiente: sin huecos ni solapes (ver la '
    'restricción de exclusión `event_revisiones_sin_solape`).';
COMMENT ON COLUMN event_revisiones.motivo IS
    'Por qué se registró. `reproceso` = cambió porque releímos el mismo '
    'documento, NO porque cambiara el mundo; `backfill` = la reconstruyó la '
    'migración 053 con los valores de hoy y NO es un estado observado. Un '
    'backtest de cambios reales filtra `motivo IN (''alta'',''cambio'')`.';
COMMENT ON COLUMN event_revisiones.campos_cambiados IS
    'Qué campos vigilados se movieron respecto de la revisión anterior. Vacío '
    'en `alta`, `latido` y `backfill`.';
COMMENT ON COLUMN event_revisiones.contradicho IS
    'true si en ese momento `events.contradicciones` no estaba vacío: otra '
    'fuente afirmaba algo operacionalmente incompatible.';

-- ---------------------------------------------------------------------------
-- BACKFILL
-- ---------------------------------------------------------------------------
-- Una revisión inicial por evento existente, con lo único que sabemos de él:
-- sus valores de HOY. Se le pone `conocido_desde = primera_vez_visto` porque es
-- el momento en que el evento empezó a existir para el sistema.
--
-- Es una reconstrucción y se dice: `motivo = 'backfill'`. Afirmar que un evento
-- tuvo la severidad de hoy desde el día que apareció es falso para todo el que
-- haya cambiado, y no hay forma de saber cuál — esa información se perdió, es
-- justamente el agujero que esta migración cierra hacia adelante. Marcarlas
-- permite que un backtest honesto las excluya en vez de tratarlas como
-- observadas. `NOT EXISTS` hace la migración re-ejecutable sin duplicar.
INSERT INTO event_revisiones (
    event_id, conocido_desde, conocido_hasta, motivo, campos_cambiados,
    tipo, severidad, estado, naturaleza_ventana, ruta, km_desde, km_hasta,
    confianza, probabilidad_ocurrencia, cantidad_fuentes, contradicho,
    vigencia_desde, vigencia_hasta, ocurrido_desde, ocurrido_hasta,
    publicado_en, primera_vez_visto, ultima_actualizacion
)
SELECT e.id, e.primera_vez_visto, NULL, 'backfill', '{}',
       e.tipo, e.severidad, e.estado, e.naturaleza_ventana, e.ruta,
       e.km_desde, e.km_hasta, e.confianza, e.probabilidad_ocurrencia,
       e.cantidad_fuentes,
       jsonb_array_length(COALESCE(e.contradicciones, '[]'::jsonb)) > 0,
       e.vigencia_desde, e.vigencia_hasta, e.ocurrido_desde, e.ocurrido_hasta,
       e.publicado_en, e.primera_vez_visto, e.ultima_actualizacion
  FROM events e
 WHERE NOT EXISTS (
        SELECT 1 FROM event_revisiones r WHERE r.event_id = e.id
       );

-- ---------------------------------------------------------------------------
-- EL TRIGGER
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION event_revision_registrar()
RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ultima          event_revisiones;
    ahora           timestamptz := now();  -- inicio de transacción, ver la nota de arriba
    ctx_motivo      text := NULLIF(current_setting('observatorio.revision_motivo', true), '');
    ctx_run         bigint := NULLIF(current_setting('observatorio.revision_run_id', true), '')::bigint;
    heartbeat_horas numeric := COALESCE(
        NULLIF(current_setting('observatorio.revision_heartbeat_horas', true), '')::numeric,
        24
    );
    contradicho_new boolean := jsonb_array_length(COALESCE(NEW.contradicciones, '[]'::jsonb)) > 0;
    delta_minimo    constant numeric := 0.05;
    cambios         text[] := '{}';
    motivo_fila     motivo_revision;
BEGIN
    SELECT * INTO ultima
      FROM event_revisiones
     WHERE event_id = NEW.id AND conocido_hasta IS NULL
     FOR UPDATE;

    IF NOT FOUND THEN
        -- Evento nuevo (o evento anterior a esta migración que nunca se tocó y
        -- por alguna razón no entró en el backfill): se abre su historia.
        INSERT INTO event_revisiones (
            event_id, conocido_desde, conocido_hasta, motivo, campos_cambiados,
            ingestion_run_id, tipo, severidad, estado, naturaleza_ventana, ruta,
            km_desde, km_hasta, confianza, probabilidad_ocurrencia,
            cantidad_fuentes, contradicho, vigencia_desde, vigencia_hasta,
            ocurrido_desde, ocurrido_hasta, publicado_en, primera_vez_visto,
            ultima_actualizacion
        ) VALUES (
            NEW.id, ahora, NULL, 'alta', '{}', ctx_run, NEW.tipo, NEW.severidad,
            NEW.estado, NEW.naturaleza_ventana, NEW.ruta, NEW.km_desde,
            NEW.km_hasta, NEW.confianza, NEW.probabilidad_ocurrencia,
            NEW.cantidad_fuentes, contradicho_new, NEW.vigencia_desde,
            NEW.vigencia_hasta, NEW.ocurrido_desde, NEW.ocurrido_hasta,
            NEW.publicado_en, NEW.primera_vez_visto, NEW.ultima_actualizacion
        );
        RETURN NULL;
    END IF;

    -- Dos corridas en paralelo (el scheduler usa hilos) pueden tener `now()`
    -- desordenado respecto del orden en que consiguen el lock de la fila de
    -- `events`. Sin este clamp, la transacción que arrancó antes intentaría
    -- cerrar la revisión de la que arrancó después con un `conocido_hasta`
    -- anterior a su `conocido_desde` y reventaría el CHECK. Con el clamp, el
    -- rezagado cae en la rama de "misma transacción" y reemplaza en el lugar.
    IF ahora < ultima.conocido_desde THEN
        ahora := ultima.conocido_desde;
    END IF;

    -- ------------------------------------------------------ qué se movió
    IF NEW.tipo IS DISTINCT FROM ultima.tipo THEN
        cambios := array_append(cambios, 'tipo');
    END IF;
    IF NEW.severidad IS DISTINCT FROM ultima.severidad THEN
        cambios := array_append(cambios, 'severidad');
    END IF;
    IF NEW.estado IS DISTINCT FROM ultima.estado THEN
        cambios := array_append(cambios, 'estado');
    END IF;
    IF NEW.naturaleza_ventana IS DISTINCT FROM ultima.naturaleza_ventana THEN
        cambios := array_append(cambios, 'naturaleza_ventana');
    END IF;
    IF NEW.ruta IS DISTINCT FROM ultima.ruta THEN
        cambios := array_append(cambios, 'ruta');
    END IF;
    IF NEW.km_desde IS DISTINCT FROM ultima.km_desde THEN
        cambios := array_append(cambios, 'km_desde');
    END IF;
    IF NEW.km_hasta IS DISTINCT FROM ultima.km_hasta THEN
        cambios := array_append(cambios, 'km_hasta');
    END IF;
    IF NEW.cantidad_fuentes IS DISTINCT FROM ultima.cantidad_fuentes THEN
        cambios := array_append(cambios, 'cantidad_fuentes');
    END IF;
    IF contradicho_new IS DISTINCT FROM ultima.contradicho THEN
        cambios := array_append(cambios, 'contradicho');
    END IF;
    -- Números: sólo si se mueven más que `delta_minimo`. Aparecer o desaparecer
    -- siempre cuenta: NULL es ausencia de dato, no es cero.
    IF (NEW.confianza IS NULL) <> (ultima.confianza IS NULL)
       OR abs(COALESCE(NEW.confianza, 0) - COALESCE(ultima.confianza, 0)) >= delta_minimo THEN
        cambios := array_append(cambios, 'confianza');
    END IF;
    IF (NEW.probabilidad_ocurrencia IS NULL) <> (ultima.probabilidad_ocurrencia IS NULL)
       OR abs(COALESCE(NEW.probabilidad_ocurrencia, 0)
              - COALESCE(ultima.probabilidad_ocurrencia, 0)) >= delta_minimo THEN
        cambios := array_append(cambios, 'probabilidad_ocurrencia');
    END IF;
    -- Ejes temporales: cualquier corrimiento es una predicción distinta.
    IF NEW.vigencia_desde IS DISTINCT FROM ultima.vigencia_desde THEN
        cambios := array_append(cambios, 'vigencia_desde');
    END IF;
    IF NEW.vigencia_hasta IS DISTINCT FROM ultima.vigencia_hasta THEN
        cambios := array_append(cambios, 'vigencia_hasta');
    END IF;
    IF NEW.ocurrido_desde IS DISTINCT FROM ultima.ocurrido_desde THEN
        cambios := array_append(cambios, 'ocurrido_desde');
    END IF;
    IF NEW.ocurrido_hasta IS DISTINCT FROM ultima.ocurrido_hasta THEN
        cambios := array_append(cambios, 'ocurrido_hasta');
    END IF;
    IF NEW.publicado_en IS DISTINCT FROM ultima.publicado_en THEN
        cambios := array_append(cambios, 'publicado_en');
    END IF;

    motivo_fila := CASE WHEN ctx_motivo = 'reproceso' THEN 'reproceso'::motivo_revision
                        ELSE 'cambio'::motivo_revision END;

    IF cardinality(cambios) = 0 THEN
        -- Nada significativo. Un reproceso NO late: releer un documento nuestro
        -- no es evidencia de que el mundo siga igual.
        IF ctx_motivo = 'reproceso' THEN
            RETURN NULL;
        END IF;
        IF ahora - ultima.conocido_desde < make_interval(hours => heartbeat_horas::int) THEN
            RETURN NULL;
        END IF;
        motivo_fila := 'latido';
    END IF;

    -- ------------------------------------------------- misma transacción
    -- `now()` no avanza dentro de una transacción, así que un segundo cambio
    -- del mismo evento REEMPLAZA la revisión abierta en vez de abrir otra de
    -- duración cero. Los estados intermedios de una transacción no existieron
    -- para nadie.
    IF ahora <= ultima.conocido_desde THEN
        UPDATE event_revisiones SET
            -- Un `alta` sigue siendo un alta por más que se complete después.
            motivo = CASE WHEN ultima.motivo IN ('alta', 'backfill')
                          THEN ultima.motivo ELSE motivo_fila END,
            campos_cambiados = CASE WHEN ultima.motivo IN ('alta', 'backfill')
                                    THEN '{}'::text[]
                                    ELSE ARRAY(SELECT DISTINCT unnest(ultima.campos_cambiados || cambios) ORDER BY 1) END,
            ingestion_run_id = COALESCE(ctx_run, ultima.ingestion_run_id),
            tipo = NEW.tipo,
            severidad = NEW.severidad,
            estado = NEW.estado,
            naturaleza_ventana = NEW.naturaleza_ventana,
            ruta = NEW.ruta,
            km_desde = NEW.km_desde,
            km_hasta = NEW.km_hasta,
            confianza = NEW.confianza,
            probabilidad_ocurrencia = NEW.probabilidad_ocurrencia,
            cantidad_fuentes = NEW.cantidad_fuentes,
            contradicho = contradicho_new,
            vigencia_desde = NEW.vigencia_desde,
            vigencia_hasta = NEW.vigencia_hasta,
            ocurrido_desde = NEW.ocurrido_desde,
            ocurrido_hasta = NEW.ocurrido_hasta,
            publicado_en = NEW.publicado_en,
            primera_vez_visto = NEW.primera_vez_visto,
            ultima_actualizacion = NEW.ultima_actualizacion
         WHERE id = ultima.id;
        RETURN NULL;
    END IF;

    -- ---------------------------------------- cerrar la anterior y abrir una
    UPDATE event_revisiones SET conocido_hasta = ahora WHERE id = ultima.id;

    INSERT INTO event_revisiones (
        event_id, conocido_desde, conocido_hasta, motivo, campos_cambiados,
        ingestion_run_id, tipo, severidad, estado, naturaleza_ventana, ruta,
        km_desde, km_hasta, confianza, probabilidad_ocurrencia,
        cantidad_fuentes, contradicho, vigencia_desde, vigencia_hasta,
        ocurrido_desde, ocurrido_hasta, publicado_en, primera_vez_visto,
        ultima_actualizacion
    ) VALUES (
        NEW.id, ahora, NULL, motivo_fila,
        CASE WHEN motivo_fila = 'latido' THEN '{}'::text[]
             ELSE ARRAY(SELECT DISTINCT unnest(cambios) ORDER BY 1) END,
        ctx_run, NEW.tipo, NEW.severidad, NEW.estado, NEW.naturaleza_ventana,
        NEW.ruta, NEW.km_desde, NEW.km_hasta, NEW.confianza,
        NEW.probabilidad_ocurrencia, NEW.cantidad_fuentes, contradicho_new,
        NEW.vigencia_desde, NEW.vigencia_hasta, NEW.ocurrido_desde,
        NEW.ocurrido_hasta, NEW.publicado_en, NEW.primera_vez_visto,
        NEW.ultima_actualizacion
    );

    RETURN NULL;
END;
$$;

COMMENT ON FUNCTION event_revision_registrar() IS
    'Trigger de `events`: abre, cierra y reemplaza filas de `event_revisiones`. '
    'Lee los GUC de transacción `observatorio.revision_motivo` (`reproceso`) y '
    '`observatorio.revision_run_id`, que pone `core/revisiones.marcar_contexto`.';

DROP TRIGGER IF EXISTS tr_events_revision ON events;
CREATE TRIGGER tr_events_revision
    AFTER INSERT OR UPDATE ON events
    FOR EACH ROW
    EXECUTE FUNCTION event_revision_registrar();

-- ---------------------------------------------------------------------------
-- LA CONSULTA QUE JUSTIFICA LA TABLA
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION evento_como_se_veia(p_event_id bigint, p_instante timestamptz)
RETURNS event_revisiones
LANGUAGE sql STABLE AS $$
    SELECT r.*
      FROM event_revisiones r
     WHERE r.event_id = p_event_id
       -- `@>` y no dos comparaciones: es el mismo predicado
       -- (`[conocido_desde, conocido_hasta)`, con NULL = sin fin) pero escrito
       -- de forma que pueda usar el índice GiST de la restricción de
       -- exclusión, que ya existe y no cuesta nada extra.
       AND tstzrange(r.conocido_desde, r.conocido_hasta) @> p_instante
     LIMIT 1;
$$;

COMMENT ON FUNCTION evento_como_se_veia(bigint, timestamptz) IS
    'Cómo se veía UN evento en un instante: la revisión cuya ventana de '
    'conocimiento contiene `p_instante`. NULL si en ese momento el evento '
    'todavía no existía para el sistema.';

CREATE OR REPLACE FUNCTION eventos_como_se_veian(p_instante timestamptz)
RETURNS SETOF event_revisiones
LANGUAGE sql STABLE AS $$
    SELECT r.*
      FROM event_revisiones r
     WHERE tstzrange(r.conocido_desde, r.conocido_hasta) @> p_instante;
$$;

COMMENT ON FUNCTION eventos_como_se_veian(timestamptz) IS
    'TODO lo que el sistema sabía en un instante: una fila por evento que ya '
    'existía. Es la primitiva del backtest — se cruza contra las `amenazas` '
    'calculadas en ese mismo momento sin usar nada de lo que se supo después.';
