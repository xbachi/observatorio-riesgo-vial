-- 043_impactos.sql
--
-- `impactos`: el CATALOGO HISTORICO que vincula la MAGNITUD de un fenomeno con
-- la CONSECUENCIA que tuvo sobre un tramo de `red_vial`.
--
-- ---------------------------------------------------------------------------
-- QUE ES
-- ---------------------------------------------------------------------------
-- Una fila responde exactamente una pregunta:
--
--     "sobre el tramo T, entre `desde` y `hasta`, hubo <magnitud> de <fenomeno>
--      y la consecuencia sobre la calzada fue <consecuencia>"
--
-- Nada mas. No es un pronostico, no es una alerta, no es una probabilidad.
--
-- ---------------------------------------------------------------------------
-- QUE **NO** ES (lo importante)
-- ---------------------------------------------------------------------------
-- Ya hay dos tablas parecidas y las tres son cosas distintas:
--
--   * `events`   — un HECHO REPORTADO por alguien de afuera. Alguien dijo que
--                  la ruta esta cortada. Puede ser falso.
--   * `amenazas` — una INFERENCIA NUESTRA. Nosotros calculamos que ese tramo
--                  tiene P(no transitable) = 0,72. Puede estar mal calibrada.
--   * `impactos` — el REGISTRO de que consecuencia tuvo una magnitud. Es la
--                  unica de las tres que mira hacia atras y dice "esto paso".
--
-- Es la tabla CONTRA LA CUAL algun dia se van a calibrar las otras dos. Si se
-- mezclara con `events` se contaminaria la metrica de anticipacion
-- (`primera_vez_visto < vigencia_desde`), que es la que define si esto es un
-- negocio; si se mezclara con `amenazas` se estaria calibrando el modelo contra
-- su propia salida, que es la forma mas rapida de construir un numero
-- espectacular y falso. Por eso tabla propia, enums propios, y ningun campo en
-- comun con las otras dos mas que las FK.
--
-- ---------------------------------------------------------------------------
-- POR QUE EXISTE
-- ---------------------------------------------------------------------------
-- La OMM (WMO-No. 1150, "Guidelines on Multi-hazard Impact-based Forecast and
-- Warning Services") identifica como cuello de botella universal del pronostico
-- basado en impacto la falta de un catalogo historico magnitud->consecuencia.
-- Sin eso los umbrales de aviso no se pueden calibrar y todo queda en percentil
-- climatologico ("llovio mas que el 95% de los dias"), que no dice nada sobre
-- si el camion pasa o no.
--
-- El SMN lo hizo, pero SOLO para la Patagonia (Anaya et al., 2020). Por eso los
-- umbrales patagonicos son los unicos calibrados contra impacto real y el resto
-- del pais es climatologia pura. Ese hueco es lo que esta tabla intenta llenar.
--
-- Y es la unica pieza del sistema cuyo valor depende de CUANDO ARRANCA: con
-- dias de historia no muestra nada, pero seis meses de catalogo no se compran
-- despues. Por eso se crea ahora aunque hoy no luzca.
--
-- ---------------------------------------------------------------------------
-- LA MITAD NEGATIVA (todavia no implementada, el esquema ya la soporta)
-- ---------------------------------------------------------------------------
-- El cuello de botella real NO es "no sabemos cuando se corto la ruta". Es
-- **"no sabemos a que magnitud NO paso nada"**. Un catalogo que solo tiene
-- eventos extremos no calibra ningun umbral: da anecdotas. Para saber que 80
-- km/h de rafaga cortan y 60 no, hacen falta las filas de los 60.
--
-- Esas filas son las de `consecuencia = 'sin_impacto'` y `hecho_id IS NULL`:
-- se cruzo un umbral sobre un tramo y no hubo ningun hecho reportado. Se van a
-- generar cuando esten los umbrales oficiales del SMN (tabla `zonas_smn` /
-- `umbrales_smn`, migracion 041) — hoy no hay contra que comparar.
--
-- El esquema ya las admite sin cambios:
--   * `consecuencia` incluye `sin_impacto` desde el dia uno;
--   * `hecho_id` es NULLABLE (no hubo hecho: ese es el punto);
--   * el indice unico esta partido en dos, uno para cada mitad (ver abajo).
-- Cuando se implemente, el enganche es `core/impactos.py`
-- (`registrar_no_impactos`, hoy documentada y sin cuerpo).

DO $$ BEGIN
    -- Escala ORDINAL de consecuencia sobre la calzada, de menor a mayor. El
    -- orden del enum es el orden operativo a proposito: permite `max()`,
    -- `ORDER BY` y comparaciones sin tabla de traduccion.
    --
    --   sin_impacto   la ruta siguio normal (mitad negativa del catalogo)
    --   precaucion    transitable, hay que bajar la velocidad o mirar
    --   restriccion   transitable solo para parte del transito
    --   corte_parcial una parte de la calzada esta cortada
    --   corte_total   no se pasa
    CREATE TYPE consecuencia_impacto AS ENUM (
        'sin_impacto', 'precaucion', 'restriccion', 'corte_parcial', 'corte_total'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    -- De donde salio la fila, que es lo que decide cuanto vale para calibrar:
    --
    --   automatico   la derivo el job cruzando el hecho cerrado con la medicion.
    --                Nadie fue a mirar. Hereda todos los errores de la fuente.
    --   corroborado  nacio automatica y un humano la miro y la firmo (o la
    --                corrigio). Es la fila cara y la unica que sirve de verdad
    --                de campo.
    --   manual       la cargo un humano sin hecho automatico detras.
    CREATE TYPE origen_impacto AS ENUM ('automatico', 'corroborado', 'manual');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS impactos (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tramo_id        bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    -- ON DELETE CASCADE y NO `SET NULL`, al reves que `amenaza_evidencia`.
    -- Es deliberado: aca `hecho_id IS NULL` SIGNIFICA ALGO — "no hubo ningun
    -- hecho reportado", o sea la mitad negativa del catalogo. Si el borrado de
    -- un evento huerfano (unica excepcion documentada en CLAUDE.md) pusiera la
    -- FK en NULL, la fila pasaria a afirmar "con esta magnitud no paso nada"
    -- cuando en realidad si paso algo y lo que se borro fue el registro. Seria
    -- fabricar un negativo falso, justo en la direccion que arruina la
    -- calibracion. Mejor que la fila derivada desaparezca con su hecho: la
    -- evidencia sigue intacta en `raw_documents`.
    hecho_id        bigint REFERENCES events(id) ON DELETE CASCADE,
    -- Texto y no enum: el catalogo de fenomenos va a crecer con los umbrales
    -- del SMN (zonda, granizo, tormenta, niebla...) y cada alta no puede
    -- costar una migracion. Mismo criterio que `amenaza_evidencia.senal`.
    -- Valores en uso hoy (los produce core/impactos.py, ver FENOMENOS):
    --   lluvia | rafaga | nieve | visibilidad | temperatura_min | sin_medicion
    -- `sin_medicion` NO es un fenomeno: es el marcador explicito de que sobre
    -- ese tramo, en esa ventana, no habia NINGUNA medicion. Se guarda igual
    -- para que el hueco de cobertura sea contable en vez de invisible (mismo
    -- criterio que la vista `cobertura_red`).
    fenomeno        text NOT NULL,
    desde           timestamptz NOT NULL,
    hasta           timestamptz NOT NULL,
    magnitud        numeric,
    magnitud_unidad text,
    magnitud_fuente text,
    consecuencia    consecuencia_impacto NOT NULL,
    origen          origen_impacto NOT NULL DEFAULT 'automatico',
    verificado_por  text,
    verificado_en   timestamptz,
    nota            text,
    -- De donde salio la magnitud, sin tener que recalcularla: celda de clima,
    -- distancia al tramo, cuantas muestras entraron y con que agregacion
    -- (suma para lluvia, maximo para rafaga, minimo para visibilidad). Sin
    -- esto, dentro de seis meses no hay forma de saber si un 42 mm salio de
    -- una celda a 3 km o de una a 28 km, y esa diferencia decide si la fila
    -- sirve para calibrar.
    detalle         jsonb NOT NULL DEFAULT '{}'::jsonb,
    registrado_en   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT impactos_ventana_ordenada CHECK (hasta >= desde),
    CONSTRAINT impactos_magnitud_con_unidad
        CHECK (magnitud IS NULL OR magnitud_unidad IS NOT NULL),
    -- Una verificacion a medias (quien sin cuando, o cuando sin quien) no es
    -- una verificacion: la fila no se podria auditar.
    CONSTRAINT impactos_verificacion_completa
        CHECK ((verificado_por IS NULL) = (verificado_en IS NULL)),
    -- Una fila corroborada por definicion la firmo alguien.
    CONSTRAINT impactos_corroborado_firmado
        CHECK (origen <> 'corroborado' OR verificado_en IS NOT NULL)
);

COMMENT ON TABLE impactos IS
    'Catalogo historico magnitud -> consecuencia por tramo de red_vial. NO es '
    'un evento (hecho reportado) ni una amenaza (inferencia nuestra): es el '
    'registro de que consecuencia tuvo una magnitud. Es la tabla contra la '
    'cual algun dia se calibran las otras dos. La produce core/impactos.py.';
COMMENT ON COLUMN impactos.tramo_id IS
    'Tramo de red_vial sobre el que se observo la consecuencia. NOT NULL: un '
    'impacto sin tramo no se puede usar para calibrar nada, asi que un hecho '
    'que no matchea ningun tramo NO entra al catalogo (y el job lo reporta).';
COMMENT ON COLUMN impactos.hecho_id IS
    'Evento de `events` del que se derivo la consecuencia. NULL SIGNIFICA ALGO: '
    'no hubo ningun hecho reportado, o sea la mitad negativa del catalogo '
    '(consecuencia = sin_impacto). No usar NULL para "no se sabe".';
COMMENT ON COLUMN impactos.fenomeno IS
    'lluvia | rafaga | nieve | visibilidad | temperatura_min | sin_medicion. '
    'El ultimo NO es un fenomeno sino el marcador de que no habia medicion '
    'sobre ese tramo en esa ventana (hueco de cobertura, contable).';
COMMENT ON COLUMN impactos.desde IS
    'Inicio de la ventana del hecho: `ocurrido_desde` si la fuente lo informo, '
    'si no `primera_vez_visto`. Nunca se infiere un horario (regla de CLAUDE.md).';
COMMENT ON COLUMN impactos.hasta IS
    'Fin de la ventana del hecho: `ocurrido_hasta` si la fuente lo informo, si '
    'no `ultima_actualizacion` (el instante en que se lo cerro).';
COMMENT ON COLUMN impactos.magnitud IS
    'Magnitud del fenomeno EN ESA VENTANA Y SOBRE ESE TRAMO, agregada segun el '
    'fenomeno (lluvia: acumulada; rafaga/nieve: maxima; visibilidad y '
    'temperatura: minima). NULL = no habia medicion (fenomeno = sin_medicion).';
COMMENT ON COLUMN impactos.magnitud_unidad IS
    'mm | km/h | cm | m | C. Obligatoria si hay magnitud: un numero sin unidad '
    'no es calibrable.';
COMMENT ON COLUMN impactos.magnitud_fuente IS
    'De donde salio la medicion (hoy siempre `open-meteo`, via weather_samples). '
    'Va a haber mas de una y no son intercambiables para calibrar.';
COMMENT ON COLUMN impactos.consecuencia IS
    'Que paso en la calzada, en escala ordinal creciente. Cuando origen = '
    'automatico esta DERIVADA del `tipo` del evento y por lo tanto vale lo que '
    'valga la fuente; solo la verificada por un humano es verdad de campo.';
COMMENT ON COLUMN impactos.origen IS
    'automatico (derivada por el job) | corroborado (automatica que un humano '
    'firmo o corrigio) | manual (la cargo un humano de cero). Para calibrar '
    'solo cuentan de verdad las dos ultimas.';
COMMENT ON COLUMN impactos.verificado_por IS
    'Quien miro esta fila. NULL = nadie la miro todavia: la fila sigue siendo '
    'una derivacion automatica, no verdad de campo.';
COMMENT ON COLUMN impactos.detalle IS
    'De donde salio la magnitud: {celda, distancia_km, muestras, agregacion, '
    'tipo_evento...}. Responde "como se calculo esto" sin recalcular nada.';

-- Indices pedidos: la consulta natural es "que le paso a este tramo" y "a que
-- magnitud de este fenomeno pasan cosas".
CREATE INDEX IF NOT EXISTS ix_impactos_tramo_desde
    ON impactos (tramo_id, desde DESC);
CREATE INDEX IF NOT EXISTS ix_impactos_fenomeno
    ON impactos (fenomeno);
CREATE INDEX IF NOT EXISTS ix_impactos_hecho
    ON impactos (hecho_id) WHERE hecho_id IS NOT NULL;
-- La cola de verificacion humana: media hora por dia sobre lo que falta firmar.
CREATE INDEX IF NOT EXISTS ix_impactos_sin_verificar
    ON impactos (desde DESC) WHERE verificado_en IS NULL;
-- La consulta de calibracion: "todas las filas de rafaga con su consecuencia",
-- ordenadas por magnitud. Es literalmente el scatter plot que hay que mirar.
CREATE INDEX IF NOT EXISTS ix_impactos_fenomeno_magnitud
    ON impactos (fenomeno, magnitud) WHERE magnitud IS NOT NULL;

-- ---------------------------------------------------------------------------
-- UNICIDAD, PARTIDA EN DOS MITADES
-- ---------------------------------------------------------------------------
-- Mitad positiva (hay hecho): la clave natural es (hecho, tramo, fenomeno). Un
-- hecho puede tocar varios tramos y sobre cada uno hubo varios fenomenos; lo
-- que no puede haber es dos filas del mismo fenomeno para el mismo hecho y
-- tramo. Es lo que hace idempotente a `impactos registrar`.
CREATE UNIQUE INDEX IF NOT EXISTS impactos_unico_por_hecho
    ON impactos (hecho_id, tramo_id, fenomeno) WHERE hecho_id IS NOT NULL;

-- Mitad negativa (no hay hecho, todavia sin implementar): ahi la clave no puede
-- incluir el hecho, asi que es (tramo, fenomeno, desde). Indice aparte y no una
-- sola clave con NULL porque en Postgres los NULL son distintos entre si y una
-- unica clave permitiria duplicar sin limite justo las filas que mas van a ser.
CREATE UNIQUE INDEX IF NOT EXISTS impactos_unico_sin_hecho
    ON impactos (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL;

-- ---------------------------------------------------------------------------
-- El estado del catalogo, en una consulta
-- ---------------------------------------------------------------------------
-- No es cosmetica: lo primero que hay que poder contestar de esta tabla es
-- "cuantas filas SIRVEN", y esa cuenta no es `count(*)`. Una fila automatica
-- sin verificar y sin magnitud no aporta nada a la calibracion.
CREATE OR REPLACE VIEW catalogo_impactos AS
SELECT
    i.fenomeno,
    i.consecuencia::text                                            AS consecuencia,
    count(*)                                                        AS filas,
    count(*) FILTER (WHERE i.magnitud IS NOT NULL)                  AS con_magnitud,
    count(*) FILTER (WHERE i.verificado_en IS NOT NULL)             AS verificadas,
    count(*) FILTER (WHERE i.hecho_id IS NULL)                      AS sin_hecho,
    min(i.magnitud)                                                 AS magnitud_min,
    max(i.magnitud)                                                 AS magnitud_max,
    min(i.desde)                                                    AS primera,
    max(i.hasta)                                                    AS ultima
  FROM impactos i
 GROUP BY i.fenomeno, i.consecuencia;

COMMENT ON VIEW catalogo_impactos IS
    'Estado del catalogo por fenomeno y consecuencia: cuantas filas hay, '
    'cuantas tienen magnitud y cuantas firmo un humano. `verificadas` es la '
    'unica columna que mide verdad de campo; el resto es derivacion automatica.';
