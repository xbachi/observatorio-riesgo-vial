-- 070_alertas_expira_en.sql
--
-- Una alerta no tenia CUANDO DEJA DE IMPORTAR.
--
-- ---------------------------------------------------------------------------
-- QUE HUECO TAPA (y cual NO)
-- ---------------------------------------------------------------------------
-- Que el sistema avise SOLO EL ASCENSO (un cambio de estado hacia arriba, no
-- "hay una amenaza alta") es deliberado y sigue igual: la alerta es un cambio
-- de estado, y eso vive en `core/alertas.py` + `config/alertas.yaml`. Esta
-- migracion no toca nada de eso.
--
-- El hueco es otro. Mirando la tabla `alertas` no habia forma de contestar
-- "¿esto sigue siendo relevante?". Una alerta emitida el martes por una nevada
-- que termino el miercoles a las 06:00 seguia figurando igual el viernes, con
-- el mismo aspecto que una emitida hace veinte minutos. Y responderla tampoco
-- la cerraba: `alerta_respuestas` la sacaba de "sin responder", nada mas.
--
-- El resultado practico es una cola que solo crece. Una cola que solo crece se
-- deja de mirar, y si se deja de mirar no llegan respuestas — que es LA UNICA
-- fuente de verdad de campo del sistema (`impactos` con origen = 'manual').
-- O sea que la falta de vencimiento no era un detalle cosmetico del listado:
-- atacaba justo el mecanismo que la migracion 060 existe para sostener.
--
-- ---------------------------------------------------------------------------
-- POR QUE `expira_en` Y NO `cerrada_en`
-- ---------------------------------------------------------------------------
-- "Cerrar" sugiere un acto: alguien la cierra, o un job la cierra cuando el
-- tramo vuelve a la normalidad. Las dos cosas son peores:
--
--   * un cierre por accion humana agrega una tarea mas a la persona a la que
--     ya le cuesta contestar la alerta;
--   * un cierre automatico "cuando el tramo baja de estado" haria que el
--     descenso —que a proposito NO alerta— modifique una fila ya emitida, y
--     ademas no existe para el caso que mas importa: un tramo que deja de tener
--     filas nuevas en `amenazas` no "baja", simplemente se queda quieto.
--
-- `expira_en` es un instante CALCULADO EN LA EMISION y congelado, igual que
-- `cuerpo`: la alerta afirma algo sobre la ventana [desde, hasta] de la
-- amenaza, y pasada esa ventana mas un margen de gracia ya no le pide nada a
-- nadie. No requiere ningun job que la cierre, no depende de que el mundo
-- coopere, y es reconstruible y auditable: se puede contestar "¿por que esta
-- expirada?" mirando la propia fila.
--
-- IMPORTANTE: expirar NO es borrar ni ocultar. La fila queda, el historico
-- sigue accesible (`cli.py alertas listar --incluir-expiradas`, y el enlace
-- "ver historico" del tablero), y una alerta expirada SE PUEDE SEGUIR
-- RESPONDIENDO: la verdad de campo llega tarde muchas veces y rechazarla seria
-- tirar justo el dato que falta.
--
-- ---------------------------------------------------------------------------
-- EL BACKFILL, Y POR QUE ES EXACTO
-- ---------------------------------------------------------------------------
-- `alertas.hasta` es NOT NULL desde la migracion 060: toda alerta ya emitida
-- tiene la ventana de la amenaza que la origino. Asi que el backfill NO es una
-- reconstruccion aproximada, es el MISMO criterio que va a usar el calculo de
-- ahora en adelante, aplicado a los datos que ya estaban:
--
--     expira_en = greatest(hasta, emitida_en) + gracia
--
-- `greatest(hasta, emitida_en)` y no `hasta` a secas porque una corrida de
-- `amenazas` puede evaluarse hasta `frescura_maxima_horas` despues (hoy 3 h) y
-- una ventana corta ya podria haber terminado en el momento de emitir. Sin el
-- `greatest`, esa alerta nacia expirada y no la veia nadie nunca — que es
-- exactamente el silencio que esta migracion viene a eliminar. Con el, toda
-- alerta es visible al menos durante el margen de gracia.
--
-- La gracia se clava aca en 12 h porque es el default de
-- `config/alertas.yaml: gracia_expiracion_horas` al momento de escribir esto.
-- Cambiar el YAML despues NO reescribe estas filas, y esta bien: `expira_en` es
-- una decision tomada en la emision y congelada, no una formula que se
-- reevalua. Si algun dia hiciera falta recalcular el historico, el criterio
-- esta escrito arriba y es reproducible con una sola UPDATE.
--
-- NULL queda permitido y significa UNA sola cosa: no se pudo calcular. No es
-- "vigente para siempre" ni "expirada", y ni el CLI ni el tablero lo tratan
-- como ninguna de las dos: se lista aparte, marcado. Hoy no hay ninguna fila
-- asi (todas tienen `hasta`), y el calculo tiene un fallback justamente para
-- que siga sin haberlas.

ALTER TABLE alertas ADD COLUMN IF NOT EXISTS expira_en timestamptz;

COMMENT ON COLUMN alertas.expira_en IS
    'Cuando la alerta deja de pedir algo: fin de la ventana de la amenaza mas '
    'el margen de gracia (config/alertas.yaml: gracia_expiracion_horas), '
    'calculado en la emision y congelado. Expirada NO es borrada ni cerrada: '
    'sigue en el historico y se puede seguir respondiendo. NULL = no calculable '
    '(ni vigente ni expirada), y se muestra aparte.';

-- Mismo criterio que el calculo, sobre lo que ya estaba. Sin WHERE sobre
-- `expira_en IS NULL` no hace falta: la columna acaba de nacer vacia, pero la
-- condicion la hace idempotente si la migracion se corre dos veces.
UPDATE alertas
   SET expira_en = greatest(hasta, emitida_en) + interval '12 hours'
 WHERE expira_en IS NULL;

-- La consulta del listado por defecto es "no expiradas, las mas nuevas
-- primero". La tabla es chica hoy, pero el indice es de una linea y evita el
-- seq scan cuando deje de serlo.
CREATE INDEX IF NOT EXISTS ix_alertas_expira_en ON alertas (expira_en DESC NULLS FIRST);

-- ---------------------------------------------------------------------------
-- La vista, con la vigencia resuelta en un solo lugar
-- ---------------------------------------------------------------------------
-- DROP + CREATE y no CREATE OR REPLACE: la vista se definio con `a.*`, y como
-- `expira_en` se agrega al final de `alertas` la expansion mete una columna
-- nueva EN EL MEDIO de la lista de la vista (antes de `respuesta_id`). Postgres
-- rechaza eso en un REPLACE. Nadie mas depende de esta vista.
DROP VIEW IF EXISTS alertas_con_respuesta;

CREATE VIEW alertas_con_respuesta AS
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
    (r.que_paso IS NOT NULL)              AS con_verdad_de_campo,
    -- TRES estados y no un booleano. Un booleano obligaria a meter el NULL en
    -- alguno de los dos lados, y las dos opciones mienten: "vigente" convierte
    -- un dato faltante en una alerta viva para siempre, y "expirada" esconde en
    -- el historico algo que nunca se pudo evaluar.
    CASE
        WHEN a.expira_en IS NULL   THEN 'sin_vencimiento'
        WHEN a.expira_en > now()   THEN 'vigente'
        ELSE                            'expirada'
    END                                   AS vigencia
  FROM alertas a
  LEFT JOIN alerta_respuestas r ON r.alerta_id = a.id;

COMMENT ON VIEW alertas_con_respuesta IS
    'Alertas con su respuesta y su vigencia. `respondida` (hubo decision) y '
    '`con_verdad_de_campo` (se sabe que paso) son distintas a proposito, y '
    '`vigencia` tiene TRES valores porque `sin_vencimiento` no es ni vigente ni '
    'expirada.';

-- El numero que hay que mirar cuando se empieza a filtrar por vigencia: una
-- alerta que expiro SIN respuesta es verdad de campo que se perdio. Si esto
-- crece, el problema no es el vencimiento: es que la cola no se contesta.
CREATE OR REPLACE VIEW alertas_expiradas_sin_responder AS
SELECT count(*)         AS alertas,
       min(a.emitida_en) AS primera,
       max(a.emitida_en) AS ultima
  FROM alertas a
  LEFT JOIN alerta_respuestas r ON r.alerta_id = a.id
 WHERE r.id IS NULL
   AND a.expira_en IS NOT NULL
   AND a.expira_en <= now();

COMMENT ON VIEW alertas_expiradas_sin_responder IS
    'Alertas que vencieron sin que nadie las contestara: verdad de campo que se '
    'perdio. Es el costo de filtrar por vigencia y por eso se muestra al pie '
    'del listado en vez de quedar escondido.';
