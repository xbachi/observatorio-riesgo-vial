-- 061_procedencia_y_completitud.sql
--
-- DOS COSAS QUE SON LA MISMA COSA: que el dato diga de qué está hecho.
--
--   A. PROCEDENCIA de cada señal y COMPOSICIÓN de cada amenaza.
--   B. COMPLETITUD del corpus de verdad como AFIRMACIÓN HUMANA EXPLÍCITA.
--
-- ===========================================================================
-- A. PROCEDENCIA: el estado de calibración viaja DENTRO del resultado
-- ===========================================================================
-- El motor emitía un 0,42 y no decía de qué estaba hecho. Ese 0,42 puede venir
-- de un umbral oficial del SMN calibrado contra impacto real (sólo Patagonia),
-- de un umbral oficial que es percentil climatológico (todo el resto del país),
-- del nivel de alerta oficial de una estación del INA, o de un peso que
-- elegimos nosotros a ojo y que `reglas_probabilidad.yaml` declara sin
-- calibrar. Los cuatro salían iguales.
--
-- `amenazas.version_reglas` ya decía QUÉ reglas corrieron. No decía si esas
-- reglas están calibradas, y no lo están de forma dispareja. Un naranja del NEA
-- y uno de Chubut no son la misma afirmación: el primero dice "llovió más que
-- casi nunca", el segundo dice "hubo consecuencias". Esa distinción vivía en
-- prosa en CLAUDE.md y en los comentarios de los YAML, o sea donde nadie que
-- consuma una amenaza la va a leer.
--
-- ⚠️ SON DOS EJES Y ESTE VOCABULARIO DESCRIBE UNO SOLO: **el umbral**, o sea
-- quién puso el corte que decide el nivel. El otro eje —quién puso la
-- traducción de ese nivel a P(tramo no transitable)— hoy es SIEMPRE nuestro y
-- SIEMPRE sin calibrar (`peso_por_nivel`, `peso_por_tipo`, `peso_por_clase`,
-- `peso_max`). Por eso `amenazas.procedencia` guarda además `peso`, igual para
-- todas: **ninguna señal del motor está calibrada de punta a punta**, ni
-- siquiera la lluvia patagónica, que arranca con el único umbral del SMN
-- calibrado contra impacto y después pasa por un 0,30 nuestro. Leer
-- `umbral_oficial_calibrado_impacto` como "número calibrado" sería exactamente
-- el error que esta migración viene a evitar.
--
-- POR QUÉ COLUMNA CON CHECK Y NO TEXTO LIBRE EN EL jsonb: si cada señal
-- llenara este campo con su propia descripción, contar "cuántas amenazas se
-- apoyan sólo en umbrales oficiales" sería imposible y el campo se volvería
-- decorativo en dos meses. El CHECK es el vocabulario cerrado, y es el mismo
-- que `core.probabilidad.CALIBRACIONES` y que `procedencia.vocabulario` del
-- YAML; `tests/test_procedencia.py` compara los tres y se cae si divergen.

ALTER TABLE amenaza_evidencia
    ADD COLUMN IF NOT EXISTS calibracion text;

DO $$ BEGIN
    ALTER TABLE amenaza_evidencia
        ADD CONSTRAINT amenaza_evidencia_calibracion_vocabulario
        CHECK (calibracion IS NULL OR calibracion IN (
            'umbral_oficial_calibrado_impacto',
            'umbral_oficial_climatologico',
            'umbral_oficial_operativo',
            'umbral_oficial_sin_base_declarada',
            'afirmacion_de_autoridad',
            'juicio_propio_sin_calibrar',
            'no_declarada'
        ));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN amenaza_evidencia.calibracion IS
    'De qué está hecho el CORTE que produjo esta señal: umbral de un organismo '
    '(calibrado contra impacto / percentil climatológico / operativo / sin base '
    'declarada), afirmación de una autoridad, o juicio propio sin calibrar. '
    '`no_declarada` = la señal no lo dijo, y NO significa calibrada: es el '
    'default para que olvidarse sea visible. NULL sólo en filas anteriores a la '
    'migración 061. El peso que convierte el nivel en probabilidad es SIEMPRE '
    'nuestro y sin calibrar; eso viaja en detalle->procedencia->peso.';

CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_calibracion
    ON amenaza_evidencia (calibracion);

-- --- La amenaza entera: de qué está hecha -----------------------------------
ALTER TABLE amenazas
    ADD COLUMN IF NOT EXISTS composicion text,
    ADD COLUMN IF NOT EXISTS procedencia jsonb NOT NULL DEFAULT '{}'::jsonb;

DO $$ BEGIN
    ALTER TABLE amenazas
        ADD CONSTRAINT amenazas_composicion_vocabulario
        CHECK (composicion IS NULL OR composicion IN (
            'con_senal_sin_declarar',
            'solo_origen_oficial',
            'mixta',
            'solo_juicio_propio'
        ));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN amenazas.composicion IS
    'De qué está hecha la amenaza mirando TODAS sus señales: '
    '`solo_origen_oficial` (todos los cortes los puso un organismo), `mixta` '
    '(conviven un umbral oficial y un peso propio), `solo_juicio_propio` '
    '(ningún organismo puso ningún corte), `con_senal_sin_declarar` (alguna '
    'señal no declaró su origen — gana sobre todo lo demás, porque una amenaza '
    'con un hueco no se puede describir por lo que sí declaró). NULL en filas '
    'anteriores a la 061. Es el número que dice qué tan lejos estamos de poder '
    'afirmar algo, y no es el mismo que `version_reglas`.';
COMMENT ON COLUMN amenazas.procedencia IS
    'Detalle de la composición: {composicion, clases: {clase: n}, '
    'senales_sin_declarar: [...], peso, version_vocabulario}. `peso` está en '
    'todas y es siempre `juicio_propio_sin_calibrar`: aunque la composición diga '
    '`solo_origen_oficial`, el número final pasó por un peso nuestro sin '
    'calibrar. Sin ese campo, `solo_origen_oficial` se leería como "amenaza '
    'calibrada", que hoy es falso para todas.';

-- Cuántas amenazas VIGENTES se apoyan sólo en umbrales oficiales, cuántas
-- mezclan y cuántas son enteramente criterio nuestro. Vista y no consulta
-- suelta porque es la métrica de madurez del observatorio y tiene que poder
-- mirarse siempre igual.
--
-- Se hace JOIN contra `amenazas` en vez de agregar las columnas nuevas a
-- `amenazas_vigentes`: esa vista enumera sus columnas una por una y ya la
-- reescribieron dos migraciones (030 y 056). Meterle mano acá obligaría a
-- reproducir su definición exacta y a pelearla con cualquier otra migración que
-- la toque; el JOIN por `id` da lo mismo y no la toca.
CREATE OR REPLACE VIEW amenazas_por_composicion AS
SELECT v.ventana_horas,
       coalesce(a.composicion, 'sin_registrar')            AS composicion,
       count(*)                                            AS amenazas,
       count(*) FILTER (WHERE v.estado <> 'INFO')          AS watch_o_peor,
       round(avg(v.probabilidad), 3)                       AS probabilidad_media,
       max(v.probabilidad)                                 AS probabilidad_maxima
  FROM amenazas_vigentes v
  JOIN amenazas a ON a.id = v.id
 GROUP BY 1, 2;

COMMENT ON VIEW amenazas_por_composicion IS
    'De qué están hechas las amenazas vigentes, por ventana. `sin_registrar` '
    'son las anteriores a la migración 061.';


-- ===========================================================================
-- B. COMPLETITUD DEL CORPUS DE VERDAD: una AFIRMACIÓN, nunca una inferencia
-- ===========================================================================
-- El recall pregunta "de lo que pasó, cuánto habíamos avisado". El denominador
-- es "lo que pasó", y lo único que tenemos es "lo que REGISTRAMOS que pasó". Si
-- nadie firmó que el catálogo está completo para un período, **no se puede
-- distinguir "no pasó" de "no lo registramos"**, y entonces no hay recall: hay
-- una cota superior optimista que se va a leer como recall.
--
-- Esto NO se puede inferir de los datos. "Hay muchas filas" no es completitud;
-- "hay filas todos los días" tampoco. La completitud es una afirmación sobre el
-- MUNDO, no sobre la tabla, y sólo la puede hacer alguien que salió a mirar.
-- Por eso es una tabla con `afirmado_por` NOT NULL y no un flag calculado.
--
-- ⚠️ ESTA TABLA NACE VACÍA Y ESO ES CORRECTO. Vacía significa: hoy el backtest
-- devuelve `recall = None` con motivo `completitud_del_corpus_no_afirmada`.
-- Nadie salió a verificar ningún tramo todavía. No hay seed, no hay fila por
-- defecto y no hay `completo = true` implícito: cualquiera de las tres cosas
-- convertiría una métrica bloqueada en una métrica inventada.
CREATE TABLE IF NOT EXISTS afirmaciones_completitud (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    desde        timestamptz NOT NULL,
    hasta        timestamptz NOT NULL,
    -- 'global' | 'corredor:<clave>' | 'tramo:<id>'. Texto y no FK: el alcance
    -- de una afirmación humana no siempre es una fila de una tabla nuestra.
    alcance      text NOT NULL DEFAULT 'global',
    -- `false` también se afirma, y sirve: "miré este período y el catálogo NO
    -- está completo" es información distinta de "nadie miró".
    completo     boolean NOT NULL,
    -- Quién firma. NOT NULL y no vacío: sin nombre no hay aserción, hay un
    -- valor por defecto disfrazado.
    afirmado_por text NOT NULL,
    afirmado_en  timestamptz NOT NULL DEFAULT now(),
    -- Cómo lo verificó. Es lo que hace auditable la afirmación.
    metodo       text,
    nota         text,
    CONSTRAINT afirmaciones_ventana_ordenada CHECK (hasta > desde),
    CONSTRAINT afirmaciones_firmante_no_vacio
        CHECK (length(btrim(afirmado_por)) > 0),
    -- EL SISTEMA NO PUEDE FIRMAR POR SÍ MISMO. Sin esto, el primer script que
    -- necesite un backtest verde inserta `afirmado_por = 'automatico'` y toda
    -- la garantía se evapora sin que nadie lo note en un diff.
    CONSTRAINT afirmaciones_firmante_humano
        CHECK (lower(btrim(afirmado_por)) NOT IN
               ('sistema', 'automatico', 'automático', 'motor', 'backtest',
                'cron', 'scheduler', 'n/a', 'na', '-', 'null', 'none'))
);

COMMENT ON TABLE afirmaciones_completitud IS
    'Aserción HUMANA de que el catálogo `impactos` está (o no está) completo '
    'para un período y un alcance. Sin una fila que cubra la ventana, el '
    'backtest devuelve recall = NULL con motivo '
    '`completitud_del_corpus_no_afirmada`: no se puede distinguir "no pasó" de '
    '"no lo registramos". La tabla vacía es el estado correcto hoy.';
COMMENT ON COLUMN afirmaciones_completitud.completo IS
    'true = "salí a mirar y el catálogo cubre todo lo que pasó en este período". '
    'false = "salí a mirar y NO lo cubre", que es distinto de que nadie mire.';
COMMENT ON COLUMN afirmaciones_completitud.afirmado_por IS
    'Persona que firma. Un CHECK impide los nombres genéricos con los que el '
    'propio sistema podría firmar por sí mismo.';

CREATE INDEX IF NOT EXISTS ix_afirmaciones_completitud_ventana
    ON afirmaciones_completitud (desde, hasta);
