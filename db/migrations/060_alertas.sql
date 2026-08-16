-- 060_alertas.sql
--
-- `alertas`: cuando el sistema decide MOLESTAR A UNA PERSONA, y que hizo esa
-- persona con el aviso.
--
-- ---------------------------------------------------------------------------
-- POR QUE ESTA TABLA NO ES "NOTIFICACIONES"
-- ---------------------------------------------------------------------------
-- El problema real de este proyecto no es avisar: es que el catalogo de
-- `impactos` tiene 9.552 filas y CERO firmadas por un humano, y sin esas firmas
-- el backtest devuelve "no calculable" por mas semanas que pasen. El recurso
-- que falta no es tiempo de calendario, es media hora por dia de alguien
-- diciendo "esto paso" / "esto no paso".
--
-- Nadie sostiene media hora diaria de revisar una cola. Casi todo el mundo
-- responde un aviso que le llego. Entonces la apuesta de estas tablas es que
-- **registrar la verdad de campo sea un SUBPRODUCTO de responder una alerta**,
-- y no una tarea aparte:
--
--     alerta emitida -> el operador responde "que decidi / que paso"
--                    -> se escribe una fila en `impactos` con origen = 'manual'
--
-- Esa fila es el unico numero que hoy esta en cero y que tiene que moverse.
-- Por eso `alerta_respuestas` guarda el `impacto_id` que produjo: si algun dia
-- alguien pregunta de donde salio una verdad de campo, la cadena es
-- impacto -> respuesta -> alerta -> amenaza -> evidencia -> observacion -> raw.
--
-- ---------------------------------------------------------------------------
-- LA ALERTA ES UN CAMBIO DE ESTADO, NO UN ESTADO
-- ---------------------------------------------------------------------------
-- Y esa semantica ya existia: desde la migracion 034 `amenazas` es un REGISTRO
-- DE CAMBIOS (`core/probabilidad.cambio_significativo` no inserta si el tramo
-- repite estado y probabilidad). O sea que un tramo que se queda quieto NO
-- genera fila nueva, y por lo tanto no puede generar alerta. **El antispam sale
-- de ahi y no hubo que inventarlo.**
--
-- Lo unico que este modulo agrega encima es la comparacion contra el estado
-- ANTERIOR del mismo (tramo, ventana): una fila nueva puede ser un movimiento
-- de probabilidad dentro del mismo estado, o el latido de 12 h, y ninguna de
-- esas dos cosas merece un aviso. Solo se alerta cuando el estado ASCIENDE.
--
-- ---------------------------------------------------------------------------
-- UNA ALERTA NO ES UN TRAMO
-- ---------------------------------------------------------------------------
-- Los tramos de `red_vial` son de 10 km. Una nevada sobre 200 km de la RN40 son
-- 20 tramos cruzando a la vez: eso es UN problema para una persona, no veinte
-- avisos. Por eso `alertas` guarda el GRUPO (ruta + rango de km contiguo +
-- fenomeno + estado) y la tabla hija `alerta_amenaza` guarda que amenazas lo
-- componen, con FK, para que "de donde salio esto" siga siendo respondible.
--
-- ---------------------------------------------------------------------------
-- LO QUE SE MOSTRO SE CONGELA
-- ---------------------------------------------------------------------------
-- `alertas.cuerpo` es el mensaje exacto que se emitio, jsonb e inmutable. No es
-- cache: es la unica forma de auditar despues "el operador decidio despachar
-- con QUE informacion delante". Recalcularlo desde `amenazas` seis meses
-- despues daria otro texto (otras reglas, otra evidencia viva) y la respuesta
-- dejaria de ser interpretable.

-- ---------------------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------------------

DO $$ BEGIN
    -- Por que se emitio. `primera_vez` no es un ascenso: es un tramo que nunca
    -- habia tenido una fila en `amenazas` y aparece ya por encima del umbral.
    -- Se distingue porque no se puede afirmar que "empeoro": no habia contra
    -- que comparar, y eso cambia como se lee la alerta.
    CREATE TYPE motivo_alerta AS ENUM ('primera_vez', 'ascenso');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    -- Estado del CANAL, no de la alerta. `sin_canal` es el estado normal
    -- cuando no hay webhook configurado, y no es un error: la alerta se
    -- registra igual y se ve en el dashboard. El registro NO depende del canal.
    CREATE TYPE entrega_alerta AS ENUM ('sin_canal', 'entregada', 'fallida');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    -- Que hizo el operador con el aviso. Es la mitad "decision" del registro;
    -- la mitad "que paso realmente" es `que_paso`, que va a `impactos`.
    --
    -- Son las cinco respuestas posibles de quien despacha, en orden de
    -- intervencion creciente. `sin_accion` esta a proposito: "lo lei y no hice
    -- nada" es una respuesta, y si no existiera el operador cerraria la alerta
    -- sin contestar y perderiamos el dato.
    CREATE TYPE decision_operador AS ENUM (
        'sin_accion', 'despacho', 'demora', 'desvia', 'cancela'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ---------------------------------------------------------------------------
-- alertas
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS alertas (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Identidad ESTABLE del episodio a traves de las corridas: ventana + ruta +
    -- fenomenos. NO incluye los km porque el rango se corre solo (una nevada
    -- avanza) y si entrara en la clave la ventana de silencio no serviria para
    -- nada: cada corrida inventaria un episodio nuevo.
    clave              text NOT NULL,
    emitida_en         timestamptz NOT NULL DEFAULT now(),
    -- Corrida de `amenazas` que la disparo. Es lo que hace idempotente al job:
    -- reprocesar la misma corrida no puede emitir dos veces.
    calculado_en       timestamptz NOT NULL,
    ventana_horas      integer NOT NULL CHECK (ventana_horas > 0),
    estado             estado_amenaza NOT NULL,
    -- NULL = el tramo lider no tenia fila previa (motivo `primera_vez`).
    estado_previo      estado_amenaza,
    motivo             motivo_alerta NOT NULL,
    ruta               text NOT NULL,
    km_desde           numeric NOT NULL,
    km_hasta           numeric NOT NULL,
    provincias         text[] NOT NULL DEFAULT '{}',
    -- Fenomenos del grupo (`amenaza_evidencia.fenomeno`, con la señal como
    -- respaldo cuando el aporte no describe ningun fenomeno: `cierre_confirmado`
    -- y `tasa_base` no tienen fenomeno y eso NO es un hueco, ver migracion 030).
    fenomenos          text[] NOT NULL DEFAULT '{}',
    -- Roles independientes que sostienen el grupo (pronostico/observacion/
    -- reporte). Mas de uno = corroborada.
    roles              text[] NOT NULL DEFAULT '{}',
    corroborada        boolean NOT NULL DEFAULT false,
    forzada_por_cierre boolean NOT NULL DEFAULT false,
    tramos             integer NOT NULL CHECK (tramos > 0),
    -- Tramo y amenaza LIDER: el de mayor riesgo (o probabilidad si no hay
    -- aforo). Es sobre este tramo que se escribe la fila de `impactos` cuando
    -- el operador responde. Ver la nota en `alerta_respuestas`.
    tramo_id           bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    amenaza_id         bigint NOT NULL REFERENCES amenazas(id) ON DELETE CASCADE,
    probabilidad_max   numeric(4, 3) NOT NULL
        CHECK (probabilidad_max >= 0 AND probabilidad_max <= 1),
    riesgo_max         numeric(5, 4),
    -- Ventana de la inferencia: sobre que periodo la alerta afirma algo. Es lo
    -- que despues acota la fila de `impactos`.
    desde              timestamptz NOT NULL,
    hasta              timestamptz NOT NULL,
    version_reglas     text NOT NULL,
    -- EL MENSAJE, congelado. Ver la nota de arriba.
    cuerpo             jsonb NOT NULL,
    entrega            entrega_alerta NOT NULL DEFAULT 'sin_canal',
    entregada_en       timestamptz,
    -- {status, host, error, intentos...}. NUNCA el token ni la URL completa.
    entrega_detalle    jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT alertas_km_ordenados CHECK (km_hasta > km_desde),
    CONSTRAINT alertas_ventana_ordenada CHECK (hasta > desde),
    -- `km_desde` entra en la clave unica aunque NO este en `clave`: la clave es
    -- la identidad del EPISODIO (para la ventana de silencio) y a proposito no
    -- lleva los km, pero una misma ruta puede tener dos tramos cortados
    -- separados por 200 km en la misma corrida y eso son dos avisos, no uno.
    -- Sin el km, el segundo se perdia en silencio contra el ON CONFLICT.
    CONSTRAINT alertas_unica UNIQUE (clave, calculado_en, km_desde)
);

COMMENT ON TABLE alertas IS
    'Cuando el sistema decidio molestar a una persona. Una fila = un grupo de '
    'tramos contiguos de la misma ruta que ASCENDIERON de estado en la misma '
    'corrida por el mismo fenomeno. La produce ingest/core/alertas.py.';
COMMENT ON COLUMN alertas.clave IS
    'Identidad estable del episodio (ventana|ruta|fenomenos). Sin los km a '
    'proposito: el rango se corre y la ventana de silencio tiene que seguir '
    'reconociendo el mismo episodio.';
COMMENT ON COLUMN alertas.calculado_en IS
    'Corrida de `amenazas` que la disparo. Parte de la clave unica: reprocesar '
    'la misma corrida no emite dos veces.';
COMMENT ON COLUMN alertas.estado_previo IS
    'Estado del tramo lider ANTES de esta corrida. NULL = no habia fila previa '
    '(motivo `primera_vez`): no se puede afirmar que empeoro, solo que apareció.';
COMMENT ON COLUMN alertas.cuerpo IS
    'El mensaje exacto que se emitio, congelado. No es cache: es la unica forma '
    'de auditar con QUE informacion delante decidio el operador.';
COMMENT ON COLUMN alertas.entrega IS
    'Estado del CANAL. `sin_canal` es normal y no es un error: sin webhook '
    'configurado la alerta se registra igual y se responde desde el dashboard.';
COMMENT ON COLUMN alertas.entrega_detalle IS
    'Diagnostico del envio (status, host, error). Nunca el token ni la URL con '
    'query: un secreto en una tabla que se lee desde el dashboard es una fuga.';

CREATE INDEX IF NOT EXISTS ix_alertas_emitida_en ON alertas (emitida_en DESC);
CREATE INDEX IF NOT EXISTS ix_alertas_clave ON alertas (clave, calculado_en DESC);
CREATE INDEX IF NOT EXISTS ix_alertas_ventana ON alertas (ventana_horas, emitida_en DESC);

-- ---------------------------------------------------------------------------
-- alerta_amenaza: que amenazas componen el grupo
-- ---------------------------------------------------------------------------
-- Tabla hija y no un array de ids adentro de `alertas`, por el mismo motivo que
-- `amenaza_evidencia` (migracion 030): un array no tiene FK, y sin FK la
-- pregunta "de donde salio este aviso" deja de ser respondible en silencio.
CREATE TABLE IF NOT EXISTS alerta_amenaza (
    alerta_id  bigint NOT NULL REFERENCES alertas(id) ON DELETE CASCADE,
    amenaza_id bigint NOT NULL REFERENCES amenazas(id) ON DELETE CASCADE,
    tramo_id   bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    PRIMARY KEY (alerta_id, amenaza_id)
);

COMMENT ON TABLE alerta_amenaza IS
    'Los tramos que componen una alerta agrupada, con FK a la amenaza de cada '
    'uno. Permite navegar alerta -> amenaza -> evidencia -> observacion -> raw.';

CREATE INDEX IF NOT EXISTS ix_alerta_amenaza_tramo ON alerta_amenaza (tramo_id);

-- ---------------------------------------------------------------------------
-- alerta_respuestas: EL CIERRE DEL CIRCULO
-- ---------------------------------------------------------------------------
-- Dos preguntas distintas y las dos hacen falta:
--
--   `decision` — QUE HIZO el operador con el aviso. Mide si la alerta sirvio.
--                Una alerta que nadie usa para decidir nada es ruido caro,
--                aunque haya acertado.
--   `que_paso` — QUE PASO EN LA CALZADA. Es la verdad de campo, y es lo que se
--                escribe en `impactos` con origen = 'manual'.
--
-- Y VAN SEPARADAS. Que el operador haya cancelado el despacho no dice que la
-- ruta estuviera cortada: dice que decidio no arriesgarse. Fundir las dos
-- columnas convertiria la prudencia del operador en evidencia de que el modelo
-- acerto, que es la forma mas rapida de construir una tasa de acierto falsa.
--
-- `que_paso` es NULLABLE porque las dos respuestas llegan en momentos
-- distintos: la decision se toma ahora, el resultado se sabe despues. Una
-- respuesta con decision y sin resultado es una fila valida y util.
--
-- POR QUE LA FILA DE `impactos` ES UNA SOLA, Y SOBRE EL TRAMO LIDER
-- Una alerta puede agrupar 20 tramos. Una persona que contesta "estaba
-- cortada" hizo UNA observacion, no veinte. Escribir 20 filas de `impactos`
-- multiplicaria por veinte la evidencia de campo a partir de un solo testimonio
-- y arruinaria justo la tabla que existe para calibrar. Se escribe una fila,
-- sobre el tramo lider, y el alcance completo del grupo queda en
-- `impactos.detalle` para que nadie tenga que adivinarlo despues.
CREATE TABLE IF NOT EXISTS alerta_respuestas (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alerta_id      bigint NOT NULL REFERENCES alertas(id) ON DELETE CASCADE,
    respondida_en  timestamptz NOT NULL DEFAULT now(),
    respondido_por text NOT NULL,
    decision       decision_operador NOT NULL,
    -- Que paso REALMENTE. NULL = todavia no se sabe (la decision se tomo, el
    -- resultado no llego). Mismo enum que `impactos.consecuencia`: es la misma
    -- escala ordinal y traducirla seria inventar una segunda.
    que_paso       consecuencia_impacto,
    -- La fila de `impactos` que produjo esta respuesta. `ON DELETE SET NULL`
    -- y no CASCADE: si el impacto se borra, la respuesta del operador sigue
    -- siendo un hecho que ocurrio y no se puede desaparecer.
    impacto_id     bigint REFERENCES impactos(id) ON DELETE SET NULL,
    nota           text,
    -- Una respuesta por alerta, actualizable: el operador contesta la decision
    -- ahora y vuelve a decir que paso cuando lo sabe.
    CONSTRAINT alerta_respuestas_una_por_alerta UNIQUE (alerta_id),
    -- Un impacto solo puede existir si alguien dijo que paso.
    CONSTRAINT alerta_respuestas_impacto_con_resultado
        CHECK (impacto_id IS NULL OR que_paso IS NOT NULL)
);

COMMENT ON TABLE alerta_respuestas IS
    'Que se le mostro al operador (en alertas.cuerpo), que decidio (`decision`) '
    'y que paso realmente (`que_paso`). Esta ultima se escribe ademas en '
    '`impactos` con origen = manual: es la unica verdad de campo del sistema.';
COMMENT ON COLUMN alerta_respuestas.decision IS
    'Que hizo el operador. Mide si la alerta SIRVIO. No es evidencia de que el '
    'modelo haya acertado: para eso esta `que_paso`, que es otra columna.';
COMMENT ON COLUMN alerta_respuestas.que_paso IS
    'Que paso en la calzada, en la escala de `consecuencia_impacto`. NULL = '
    'todavia no se sabe. Es el dato que desbloquea la calibracion.';
COMMENT ON COLUMN alerta_respuestas.impacto_id IS
    'Fila de `impactos` (origen = manual) escrita a partir de `que_paso`. Una '
    'sola por respuesta y sobre el tramo lider: un testimonio no son 20.';

CREATE INDEX IF NOT EXISTS ix_alerta_respuestas_alerta
    ON alerta_respuestas (alerta_id);
-- La cola real de trabajo: alertas emitidas todavia sin decision.
CREATE INDEX IF NOT EXISTS ix_alerta_respuestas_impacto
    ON alerta_respuestas (impacto_id) WHERE impacto_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- alertas_corridas: que corridas de `amenazas` ya se evaluaron
-- ---------------------------------------------------------------------------
-- Sin esto el job no puede distinguir "esta corrida no genero ninguna alerta"
-- de "esta corrida todavia no se miro", y en el arranque reprocesaria toda la
-- historia emitiendo avisos de cambios de hace dos dias. Es tambien el registro
-- que permite contestar cuantos candidatos hubo y cuantos se suprimieron y por
-- que, que es la unica forma de saber si el umbral esta bien puesto.
CREATE TABLE IF NOT EXISTS alertas_corridas (
    ventana_horas integer NOT NULL,
    calculado_en  timestamptz NOT NULL,
    evaluada_en   timestamptz NOT NULL DEFAULT now(),
    candidatos    integer NOT NULL DEFAULT 0,
    grupos        integer NOT NULL DEFAULT 0,
    emitidas      integer NOT NULL DEFAULT 0,
    -- {silencio: n, tope: n, antiguedad: n}: por que NO se emitio el resto.
    suprimidas    jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (ventana_horas, calculado_en)
);

COMMENT ON TABLE alertas_corridas IS
    'Corridas de `amenazas` ya evaluadas por el productor de alertas, con el '
    'desglose de por que se suprimio cada candidato. Es el cursor del job y '
    'ademas el unico registro que permite auditar el umbral elegido.';

-- ---------------------------------------------------------------------------
-- Vistas para el tablero
-- ---------------------------------------------------------------------------

-- Alertas con su respuesta (si la hay). `respondida` y `con_verdad_de_campo`
-- son dos cosas distintas: se puede haber decidido sin saber todavia que paso.
CREATE OR REPLACE VIEW alertas_con_respuesta AS
SELECT
    a.*,
    r.id                                  AS respuesta_id,
    r.respondida_en,
    r.respondido_por,
    r.decision,
    r.que_paso,
    r.impacto_id,
    r.nota                                AS respuesta_nota,
    (r.id IS NOT NULL)                    AS respondida,
    (r.que_paso IS NOT NULL)              AS con_verdad_de_campo
  FROM alertas a
  LEFT JOIN alerta_respuestas r ON r.alerta_id = a.id;

COMMENT ON VIEW alertas_con_respuesta IS
    'Alertas con su respuesta. `respondida` (hubo decision) y '
    '`con_verdad_de_campo` (se sabe que paso) son distintas a proposito.';

-- El numero que mide si esta pieza funciona. No es "cuantas alertas mandamos":
-- es que porcentaje de ellas termino produciendo una fila de verdad de campo.
CREATE OR REPLACE VIEW alertas_rendimiento AS
SELECT
    count(*)                                                  AS emitidas,
    count(*) FILTER (WHERE r.id IS NOT NULL)                  AS respondidas,
    count(*) FILTER (WHERE r.que_paso IS NOT NULL)            AS con_verdad_de_campo,
    count(*) FILTER (WHERE r.impacto_id IS NOT NULL)          AS impactos_manuales,
    count(*) FILTER (WHERE a.entrega = 'entregada')           AS entregadas,
    count(*) FILTER (WHERE a.entrega = 'fallida')             AS fallidas,
    count(*) FILTER (WHERE a.entrega = 'sin_canal')           AS sin_canal,
    min(a.emitida_en)                                         AS primera,
    max(a.emitida_en)                                         AS ultima
  FROM alertas a
  LEFT JOIN alerta_respuestas r ON r.alerta_id = a.id;

COMMENT ON VIEW alertas_rendimiento IS
    'Si esta pieza sirve o no. La columna que importa es `impactos_manuales`: '
    'las filas de verdad de campo que existen SOLO porque alguien contesto un '
    'aviso. Si se queda en cero, alertar no desbloqueo la calibracion.';
