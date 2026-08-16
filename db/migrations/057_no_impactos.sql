-- 057_no_impactos.sql
--
-- LA MITAD NEGATIVA DEL CATALOGO DE IMPACTOS, y la unica pieza que faltaba
-- para poder escribirla sin mentir: **quien miraba**.
--
-- ---------------------------------------------------------------------------
-- POR QUE HACE FALTA UNA TABLA NUEVA PARA ESCRIBIR EN OTRA
-- ---------------------------------------------------------------------------
-- La migracion 043 ya dejo lugar para las filas `consecuencia = 'sin_impacto'`
-- (`hecho_id` nullable, indice unico `impactos_unico_sin_hecho`). Lo que no
-- existia es la PRECONDICION de esas filas.
--
-- Una fila negativa afirma: "sobre el tramo T se cruzo el umbral oficial del
-- SMN y NO paso nada en la calzada". Esa afirmacion es verdadera solo si
-- alguien estaba mirando el tramo T en ese momento. Si no habia ninguna fuente
-- vial cubriendolo, la fila no dice "no paso nada": dice "no nos enteramos", y
-- las dos cosas son opuestas para calibrar. Un umbral entrenado con puntos
-- ciegos aprende que con 80 mm de lluvia no pasa nada, que es exactamente el
-- error que arruina un sistema de aviso.
--
-- Hoy la mitad de la red (10.145 de 20.345 tramos) nunca tuvo una sola senal, y
-- de esa mitad que si tuvo, casi toda la tuvo por `alerta_smn` -- o sea por el
-- CLIMA, no por la ruta. Registrar negativos ahi seria peor que no registrarlos.
--
-- ---------------------------------------------------------------------------
-- `tramo_vigilancia`: quien mira cada tramo, y por que lo sabemos
-- ---------------------------------------------------------------------------
-- Materializada y cuasi-estatica, con el mismo criterio que `tramo_celda_clima`
-- (040) y `tramo_zona_smn` (041): el mapeo cambia cuando cambia el catalogo de
-- fuentes o cuando una fuente empieza a reportar en una zona nueva, no en cada
-- corrida.
--
-- Dos vias, y la diferencia entre ellas importa:
--
--   * `declarada`  — la fuente consulta un area DEFINIDA POR CONSTRUCCION y por
--                    lo tanto la cubre entera, reporte o no reporte. Es el caso
--                    de las fuentes con `sources.corredores` no vacio: si
--                    TomTom barre las bboxes del corredor c1, un silencio suyo
--                    sobre un tramo de c1 es informacion. Es la via FUERTE: no
--                    depende de que haya pasado algo.
--   * `demostrada` — la fuente reporto algo a menos de `radio_vigilancia_m` de
--                    ese tramo alguna vez. Prueba que la fuente llega hasta
--                    ahi, pero SUBESTIMA la cobertura (solo aparecen los
--                    lugares donde ademas hubo un hecho). El sesgo va en la
--                    direccion segura: deja negativos afuera, no inventa.
--
-- Lo que NO entra por ninguna de las dos vias: las fuentes que miran el CLIMA o
-- el fuego (`smn_alertas`, `snmf`, `clima`, `tiepre`, `ina`, ...). Contarlas
-- seria circular hasta el absurdo: el alerta del SMN se emite JUSTO cuando se
-- cruza el umbral, asi que todo cruce quedaria "observado" por la propia
-- medicion que lo define, sin que nadie hubiera mirado la calzada. La lista de
-- fuentes viales vive en `ingest/config/no_impactos.yaml`.
--
-- ---------------------------------------------------------------------------
-- LA SEGUNDA MITAD DE LA OBSERVABILIDAD ES TEMPORAL, Y NO SE MATERIALIZA
-- ---------------------------------------------------------------------------
-- Que una fuente cubra un tramo no alcanza: tiene que haber estado ANDANDO
-- durante la ventana. Eso ya esta en `ingestion_runs` (una fila por corrida,
-- con estado) y se consulta en el momento; materializarlo seria duplicar.
--
-- Consecuencia directa, y es la respuesta al sesgo del reanalisis: las filas
-- historicas de `weather_samples` con `fuente = 'era5'` cubren meses hacia
-- atras, pero `ingestion_runs` NO existe antes de que las fuentes viales
-- empezaran a correr. Donde no hay corrida no hay observabilidad, asi que el
-- reanalisis NO genera negativos historicos por mas que haya magnitud. El
-- limite lo pone el registro de corridas, solo.
--
-- ---------------------------------------------------------------------------
-- `backtest_corridas`: el resultado de cada backtest, con sus parametros
-- ---------------------------------------------------------------------------
-- Un backtest cuyo resultado no queda escrito no se puede comparar contra el
-- de la semana que viene, que es lo unico que va a hacer que sirva. Se guarda
-- entero (parametros + resultados en jsonb) porque las metricas van a cambiar
-- de forma y una tabla con columnas fijas obligaria a migrar cada vez.
--
-- `calculable` es una columna de primera clase y no un campo del jsonb: con
-- 20 h de historia el resultado esperado es "no calculable", y esa respuesta
-- tiene que poder filtrarse sin abrir el jsonb.

-- ---------------------------------------------------------------------------
-- Vigilancia vial por tramo
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tramo_vigilancia (
    tramo_id      bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    source_id     bigint NOT NULL REFERENCES sources(id)  ON DELETE CASCADE,
    via           text   NOT NULL,
    -- 0 en la via declarada (el tramo cae dentro del area barrida). En la
    -- demostrada, la distancia al reporte mas cercano de esa fuente.
    metros        double precision NOT NULL DEFAULT 0,
    -- Primera y ultima evidencia de que esta fuente llega a este tramo. NULL en
    -- la via declarada: ahi la cobertura no depende de haber reportado.
    desde         timestamptz,
    hasta         timestamptz,
    observaciones integer NOT NULL DEFAULT 0,
    calculado_en  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tramo_id, source_id),
    CONSTRAINT tramo_vigilancia_via_valida
        CHECK (via IN ('declarada', 'demostrada'))
);

COMMENT ON TABLE tramo_vigilancia IS
    'Que fuentes VIALES cubren cada tramo de red_vial. Es la precondicion de la '
    'mitad negativa del catalogo de impactos: sin una fuente vial mirando, un '
    '"no paso nada" es en realidad un "no nos enteramos". Las fuentes de clima '
    'NO entran (seria circular). La calcula core/impactos.refrescar_vigilancia.';
COMMENT ON COLUMN tramo_vigilancia.via IS
    'declarada = la fuente barre un area definida por construccion (sources.'
    'corredores) y su silencio es informacion. demostrada = reporto algo cerca '
    'alguna vez; prueba alcance pero SUBESTIMA la cobertura.';
COMMENT ON COLUMN tramo_vigilancia.desde IS
    'Primera evidencia de alcance (via demostrada). NULL en la declarada. NO es '
    'observabilidad temporal: esa se resuelve contra ingestion_runs, que dice '
    'si la fuente estaba andando en la ventana concreta.';

CREATE INDEX IF NOT EXISTS ix_tramo_vigilancia_source
    ON tramo_vigilancia (source_id);

-- ---------------------------------------------------------------------------
-- La contracara de `cobertura_red` (039): cuanta red es observable de verdad
-- ---------------------------------------------------------------------------
-- `cobertura_red.tuvo_senal` responde "el motor le colgo evidencia a este
-- tramo", y esa evidencia es casi toda meteorologica. Esta vista responde la
-- pregunta distinta y mas dura: "hay alguien mirando la CALZADA de este tramo".
-- El numero que sale de aca es el techo de la mitad negativa del catalogo.
CREATE OR REPLACE VIEW vigilancia_red AS
SELECT
    rv.id                                                        AS tramo_id,
    rv.ruta,
    rv.km_desde,
    rv.km_hasta,
    rv.jurisdiccion,
    count(v.source_id)                                           AS fuentes,
    count(v.source_id) FILTER (WHERE v.via = 'declarada')        AS fuentes_declaradas,
    count(v.source_id) FILTER (WHERE v.via = 'demostrada')       AS fuentes_demostradas,
    min(v.metros)                                                AS metros_min,
    max(v.hasta)                                                 AS ultima_evidencia,
    count(v.source_id) > 0                                       AS observable
  FROM red_vial rv
  LEFT JOIN tramo_vigilancia v ON v.tramo_id = rv.id
 GROUP BY rv.id, rv.ruta, rv.km_desde, rv.km_hasta, rv.jurisdiccion;

COMMENT ON VIEW vigilancia_red IS
    'Un renglon por tramo: cuantas fuentes VIALES lo cubren. `observable` = '
    'false es un punto ciego, donde un "sin_impacto" seria falso. Es el techo '
    'de la mitad negativa del catalogo de impactos.';

-- La consulta de la mitad negativa: "todas las filas de sin_impacto de este
-- fenomeno, por magnitud". Es el scatter que se junta con
-- `ix_impactos_fenomeno_magnitud` para calibrar un umbral de verdad.
CREATE INDEX IF NOT EXISTS ix_impactos_sin_hecho_fenomeno
    ON impactos (fenomeno, magnitud) WHERE hecho_id IS NULL;

-- ---------------------------------------------------------------------------
-- Resultados de backtest
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS backtest_corridas (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corrido_en           timestamptz NOT NULL DEFAULT now(),
    desde                timestamptz NOT NULL,
    hasta                timestamptz NOT NULL,
    -- Que se le pidio: ventanas, gracias, nivel minimo, si se excluyo backfill.
    parametros           jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- Precision/recall por ventana, por fenomeno y por region, y los tres
    -- resultados separados (deteccion / prediccion / acierto).
    resultados           jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- false = no hay suficiente historia o suficiente verdad de campo para que
    -- los numeros signifiquen algo. Un backtest honesto tiene que poder decir
    -- esto sin esconderlo en un jsonb.
    calculable           boolean NOT NULL,
    motivo_no_calculable text,
    CONSTRAINT backtest_ventana_ordenada CHECK (hasta > desde)
);

COMMENT ON TABLE backtest_corridas IS
    'Una fila por corrida de `cli.py backtest correr`. Guarda parametros y '
    'resultados enteros en jsonb porque las metricas van a cambiar de forma. '
    '`calculable = false` es un resultado valido y frecuente al principio.';
COMMENT ON COLUMN backtest_corridas.calculable IS
    'false cuando no hay historia suficiente (o no hay ningun impacto de '
    'verdad de campo en la ventana). Los numeros del jsonb siguen estando, '
    'pero no significan nada: `motivo_no_calculable` dice por que.';

CREATE INDEX IF NOT EXISTS ix_backtest_corridas_fecha
    ON backtest_corridas (corrido_en DESC);
