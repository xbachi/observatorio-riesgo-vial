-- 030_amenazas.sql
--
-- `amenazas`: la INFERENCIA nuestra sobre un tramo de `red_vial` y una ventana
-- temporal. La produce `ingest/core/probabilidad.py` con reglas explicitas
-- (`ingest/config/reglas_probabilidad.yaml`), corriendo despues de la ingesta:
--   `uv run cli.py amenazas calcular [--ventana 6|12|24] [--dry-run]`
--
-- ---------------------------------------------------------------------------
-- UNA AMENAZA **NO** ES UN EVENTO
-- ---------------------------------------------------------------------------
-- Tabla aparte, y no un `tipo_evento` mas ni una columna de `events`, porque
-- son cosas de distinta naturaleza:
--   * un `event` es un HECHO REPORTADO por alguien de afuera; su metrica es
--     `primera_vez_visto < ocurrido_desde` (cuanto nos anticipamos a la fuente);
--   * una `amenaza` es una CONCLUSION NUESTRA derivada de esos hechos mas
--     clima, hidrologia y tasa base.
-- Si las amenazas entraran a `events`, la tasa de anticipacion se calcularia
-- sobre filas que inventamos nosotros y daria un numero espectacular y falso.
-- Esa metrica es la que define si esto es un negocio: contaminarla es el peor
-- error posible del modelo de datos. Por eso ni siquiera comparten enum de
-- estado (`estado_evento` vs `estado_amenaza`).
--
-- ---------------------------------------------------------------------------
-- HISTORIAL, NO ESTADO ACTUAL
-- ---------------------------------------------------------------------------
-- Cada corrida INSERTA una fila nueva por (tramo, ventana) con su
-- `calculado_en`. No se pisa la anterior: sin el historial es imposible medir
-- si la amenaza acerto (comparar la amenaza de las 08:00 contra los eventos que
-- efectivamente aparecieron entre las 08:00 y las 14:00 es el unico backtest
-- posible mientras no haya verdad de campo). Para "que hay ahora" esta la vista
-- `amenazas_vigentes`.
--
-- Solo se persisten tramos con AL MENOS UNA senal. `INFO` ya significa "hay
-- algo cerca, sin impacto previsto": un tramo sin ninguna evidencia no genera
-- fila. Si no fuera asi, cada corrida escribiria 20.345 x 3 filas de ruido.

DO $$ BEGIN
    -- Mayusculas y en ingles a proposito: son los cuatro estados operativos del
    -- producto (INFO/WATCH/WARNING/CRITICAL), no texto de UI. La UI los traduce.
    CREATE TYPE estado_amenaza AS ENUM ('INFO', 'WATCH', 'WARNING', 'CRITICAL');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS amenazas (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tramo_id           bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    ventana_horas      integer NOT NULL CHECK (ventana_horas > 0),
    calculado_en       timestamptz NOT NULL DEFAULT now(),
    desde              timestamptz NOT NULL,
    hasta              timestamptz NOT NULL,
    probabilidad       numeric(4, 3) NOT NULL
        CHECK (probabilidad >= 0 AND probabilidad <= 1),
    estado             estado_amenaza NOT NULL,
    forzada_por_cierre boolean NOT NULL DEFAULT false,
    senales            jsonb NOT NULL DEFAULT '{}'::jsonb,
    version_reglas     text NOT NULL,
    CONSTRAINT amenazas_ventana_ordenada CHECK (hasta > desde),
    CONSTRAINT amenazas_unica UNIQUE (tramo_id, ventana_horas, calculado_en)
);

COMMENT ON TABLE amenazas IS
    'Inferencia propia: P(tramo no transitable | evidencia) por tramo de '
    'red_vial y ventana. NO son hechos reportados y NO se mezclan con `events` '
    '(ver la nota de la migracion). Las produce core/probabilidad.py.';
COMMENT ON COLUMN amenazas.ventana_horas IS
    'Horizonte de la inferencia en horas (6/12/24 por defecto, configurable en '
    'reglas_probabilidad.yaml). La misma evidencia da probabilidades distintas '
    'segun la ventana: un evento que termina en 2 h pesa menos a 24 h que a 6 h.';
COMMENT ON COLUMN amenazas.calculado_en IS
    'Instante de la corrida. Parte de la clave: cada corrida agrega historia, '
    'no pisa la anterior. Es lo unico que permite backtestear la regla.';
COMMENT ON COLUMN amenazas.probabilidad IS
    'P(tramo no transitable en [desde, hasta]) segun las reglas. Combinacion '
    'noisy-OR de los aportes de cada senal, con techo `tope_probabilidad`. '
    'NO esta calibrada contra verdad de campo: no hay historico para hacerlo.';
COMMENT ON COLUMN amenazas.forzada_por_cierre IS
    'true cuando una autoridad vial confirmo el cierre: en ese caso el estado '
    'es CRITICAL por BLOQUEO DURO, sin pasar por el calculo. Un hecho reportado '
    'por quien tiene la potestad de cerrar la ruta no se discute con un numero.';
COMMENT ON COLUMN amenazas.senales IS
    'Desglose: {nombre_senal: {aporte, ...detalle}}. Responde "de donde salio '
    'este numero" sin recalcular nada. La cadena hasta la fila de origen esta '
    'en `amenaza_evidencia`.';
COMMENT ON COLUMN amenazas.version_reglas IS
    'Campo `version` de reglas_probabilidad.yaml vigente en la corrida. Sin '
    'esto, comparar amenazas de dos dias distintos compara reglas distintas.';

CREATE INDEX IF NOT EXISTS ix_amenazas_calculado_en
    ON amenazas (calculado_en DESC);
CREATE INDEX IF NOT EXISTS ix_amenazas_tramo_ventana
    ON amenazas (tramo_id, ventana_horas, calculado_en DESC);
-- Para el tablero: "que hay en WARNING o peor", sin escanear los INFO, que son
-- la enorme mayoria de las filas.
CREATE INDEX IF NOT EXISTS ix_amenazas_estado_calculado_en
    ON amenazas (estado, calculado_en DESC)
    WHERE estado <> 'INFO';

-- ---------------------------------------------------------------------------
-- TRAZABILIDAD: la cadena hasta la fila de origen
-- ---------------------------------------------------------------------------
-- Tabla hija y no un array de ids adentro de `amenazas` porque un array no
-- tiene FK: si un evento se borra (los huerfanos de `reprocess`, unica excepcion
-- documentada en CLAUDE.md) el array queda apuntando al vacio y nadie se entera.
-- Aca la FK obliga a que "de donde salio esto" siga siendo respondible.
--
-- Las senales que NO nacen de un reporte (clima, nivel de rio, tasa base) tienen
-- event_id y observation_id en NULL y todo el detalle numerico en `detalle`:
-- weather_samples y niveles_rio son series de medicion, no hechos reportados, y
-- por eso no hay a que apuntar con una FK.
CREATE TABLE IF NOT EXISTS amenaza_evidencia (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    amenaza_id     bigint NOT NULL REFERENCES amenazas(id) ON DELETE CASCADE,
    senal          text NOT NULL,
    event_id       bigint REFERENCES events(id),
    observation_id bigint REFERENCES observations(id),
    aporte         numeric(4, 3),
    detalle        jsonb NOT NULL DEFAULT '{}'::jsonb
);

COMMENT ON TABLE amenaza_evidencia IS
    'Una fila por senal que aporto a una amenaza, con FK al evento y a la '
    'observacion que la originaron. Permite navegar amenaza -> evento -> '
    'observacion -> raw_document sin reconstruir nada.';
COMMENT ON COLUMN amenaza_evidencia.senal IS
    'Nombre de la senal (evento_corte_total, alerta_smn, clima_lluvia, rio, '
    'tasa_base, cierre_confirmado...). Igual a la clave en amenazas.senales.';
COMMENT ON COLUMN amenaza_evidencia.observation_id IS
    'Ultima observacion del evento (la que lo sostiene hoy). El listado completo '
    'de observaciones del evento va en detalle->observation_ids.';
COMMENT ON COLUMN amenaza_evidencia.aporte IS
    'Cuanto sumo ESTA senal a la combinacion, ya con todos los factores '
    'aplicados (frescura, solape con la ventana, atenuacion por puente).';

CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_amenaza
    ON amenaza_evidencia (amenaza_id);
CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_event
    ON amenaza_evidencia (event_id) WHERE event_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_observation
    ON amenaza_evidencia (observation_id) WHERE observation_id IS NOT NULL;

-- Estado actual: la ultima corrida de cada ventana. Se resuelve por
-- `calculado_en` maximo POR VENTANA y no global porque `--ventana` permite
-- recalcular una sola ventana sin tocar las otras.
CREATE OR REPLACE VIEW amenazas_vigentes AS
SELECT a.*
  FROM amenazas a
  JOIN (
        SELECT ventana_horas, max(calculado_en) AS ultima
          FROM amenazas
         GROUP BY ventana_horas
       ) u
    ON u.ventana_horas = a.ventana_horas
   AND u.ultima = a.calculado_en;

COMMENT ON VIEW amenazas_vigentes IS
    'Ultima corrida de cada ventana. Para el tablero; el historico completo '
    'esta en `amenazas` y es lo que permite backtestear.';
