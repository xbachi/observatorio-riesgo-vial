-- 074_match_geografico.sql
--
-- EL MATCH CONTRA `red_vial` SE RECALCULABA DE CERO EN CADA PANTALLAZO.
--
-- `ST_DWithin` sobre `geography` cuesta ~0,43 ms por par cuando la geometría del
-- otro lado tiene miles de vértices (las de evento llegan a 11.060). Medido: el
-- prefiltro por bounding box del índice GiST devuelve 28.531 pares en 76 ms y el
-- recheck exacto de esos MISMOS pares tarda 12,2 s. El recheck era todo el costo.
--
-- Ese join aparecía cinco veces en cada carga de `/cobertura`:
--
--   * `cobertura_fuentes.observaciones_en_tramo` — un `EXISTS` contra `red_vial`
--     por cada una de las 4.609 observaciones con geometría: **35 s**. Es el
--     costo más grande de la pantalla y estaba sin diagnosticar. La migración 073
--     lo midió en 0,1 s cuando había 362 observaciones; el costo es lineal en
--     observaciones y la tabla sólo crece.
--   * `cobertura_red.eventos_cerca` — 20.282 tramos × 468 eventos: 12,2 s.
--   * la existencia del match en `coberturaEventosSinTramo`: ~8 s.
--   * la distancia al tramo más cercano de los que no matchean: ~2 s.
--   * y una quinta vez en cada `amenazas calcular`.
--
-- Y no hacía falta recalcularlo NUNCA: `red_vial` son 20.345 tramos FIJOS
-- (CLAUDE.md: "no cambiar `LARGO_TRAMO_KM`: destruye todo el histórico por
-- tramo"), así que el match es función pura de la geometría del evento o de la
-- observación y de la traza de la red. Cambia cuando cambia esa geometría, no
-- cuando alguien abre una pantalla.
--
-- POR QUÉ TRIGGER Y NO "QUE LO ESCRIBA EL MOTOR"
-- ----------------------------------------------------------------------------
-- La alternativa obvia era que `amenazas calcular` —que ya calcula el match de
-- los eventos y lo tira— lo dejara escrito. Se descartó por dos razones:
--
--   1. QUEDARÍA VIEJO ENTRE CORRIDAS. `/cobertura` mostraría "206 matchean" con
--      el estado de hace hasta 30 minutos mientras exhibe la identidad
--      `matcheados + sin ubicación + con ubicación sin tramo = vivos`, que se
--      rompe si un lado es de ahora y el otro de la corrida pasada. CLAUDE.md es
--      explícito: un dato derivado mostrado como si fuera de ahora sin serlo es
--      peor que la espera. Con trigger no hay ventana de desfasaje — se escribe
--      en la MISMA transacción que cambia la geometría— y encima los tests que
--      insertan un evento y verifican dónde cae siguen valiendo sin tocarlos.
--   2. Es el mismo argumento de `tr_events_revision`: `events` se toca desde
--      seis lugares (dedup, reproceso, `completar_geom_derivada`, veredicto
--      humano…) y ninguno tiene por qué acordarse de mantener un índice
--      derivado. Y el motor ni siquiera mira `observations` contra la red.
--
-- QUÉ SE PERSISTE Y QUÉ SIGNIFICA CADA NULL
-- ----------------------------------------------------------------------------
--   * `evento_tramo`      — un par por (evento, tramo) a menos de `radio_m`. Es
--     el match GEOMÉTRICO nada más: el refuerzo por progresiva (ruta + km) NO se
--     persiste, porque va por `ix_red_vial_ruta_km` y cuesta milisegundos.
--   * `evento_match`      — una fila por evento CON geometría. `tramos` es
--     cuántos matcheó (0 = tiene geometría y no llega a ninguno) y `distancia_m`
--     es la distancia al tramo más cercano DENTRO de `tope_m`, medida sólo
--     cuando `tramos = 0`. `distancia_m IS NULL` con la fila presente significa
--     **más lejos que el tope**, no "sin medir" — exactamente la semántica que ya
--     tenía `TOPE_DISTANCIA_DIAGNOSTICO_M`. Que la FILA exista es lo que
--     distingue "medido" de "no calculado": un evento sin `geom` no tiene fila.
--   * `observacion_match` — lo mismo para `observations`, pero SIN la lista de
--     pares y sin distancia: el único consumidor (`cobertura_fuentes`) pregunta
--     un booleano ("¿esta observación cae en algún tramo?") y guardar 150.000
--     pares para responder eso sería guardar de más.
--   * `match_geo_meta`    — una sola fila: con qué radio y tope está construido
--     todo, cuándo fue la última reconstrucción completa, y si alguien tocó
--     `red_vial` después. Es la respuesta a "¿cuándo se calculó esto?" para el
--     conjunto; `calculado_en` la responde por fila.
--
-- DE DÓNDE SALEN EL RADIO Y EL TOPE
-- ----------------------------------------------------------------------------
-- La fuente de verdad sigue siendo `ingest/config/reglas_probabilidad.yaml`
-- (`matching.radio_geom_m`) y `probabilidad.TOPE_DISTANCIA_DIAGNOSTICO_M`. Esta
-- migración SIEMBRA esos valores en `match_geo_meta` y de ahí en adelante las
-- funciones SQL los leen de la tabla, no de una constante cableada: así el YAML
-- no queda duplicado en el esquema. Si el YAML cambia,
-- `probabilidad.matchear_eventos_tramos` lo detecta contra la meta y reconstruye,
-- que es lo único correcto — un match calculado con otro radio no es el match.

CREATE TABLE IF NOT EXISTS match_geo_meta (
    -- Una sola fila. El CHECK sobre la PK es el candado.
    unica              boolean     PRIMARY KEY DEFAULT true CHECK (unica),
    radio_m            integer     NOT NULL CHECK (radio_m > 0),
    tope_m             integer     NOT NULL CHECK (tope_m >= radio_m),
    reconstruido_en    timestamptz NOT NULL DEFAULT now(),
    -- NULL = nadie tocó la traza de la red desde la última reconstrucción.
    red_vial_tocada_en timestamptz
);

comment on table match_geo_meta is
    'Con qué radio y tope está construido el match geográfico contra red_vial, '
    'cuándo, y si red_vial cambió después. Responde "¿cuándo se calculó esto?" '
    'para el conjunto entero.';

CREATE TABLE IF NOT EXISTS evento_match (
    event_id     bigint      PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    -- Cuántos tramos matcheó por geometría. 0 = tiene geom y no llega a ninguno.
    tramos       integer     NOT NULL CHECK (tramos >= 0),
    -- Distancia al tramo más cercano dentro de `tope_m`. NULL = más lejos que el
    -- tope (no "sin dato"), y sólo se mide cuando `tramos = 0`.
    distancia_m  double precision CHECK (distancia_m IS NULL OR distancia_m >= 0),
    -- Cuándo calculamos ESTE match. Es tiempo nuestro (transaction time) y no del
    -- hecho: un reproceso que cambia la geometría lo mueve a `now()`, porque la
    -- derivación es de ahora aunque el documento sea viejo.
    calculado_en timestamptz NOT NULL DEFAULT now()
);

comment on table evento_match is
    'Una fila por evento CON geometría: cuántos tramos matcheó y, si no matcheó '
    'ninguno, a qué distancia quedó el más cercano dentro del tope.';

CREATE TABLE IF NOT EXISTS evento_tramo (
    event_id bigint NOT NULL REFERENCES events(id)   ON DELETE CASCADE,
    tramo_id bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    PRIMARY KEY (event_id, tramo_id)
);

-- El índice por tramo es el que hace que `cobertura_red.eventos_cerca` sea una
-- lectura: sin él el GROUP BY por tramo recorrería la tabla entera.
CREATE INDEX IF NOT EXISTS ix_evento_tramo_tramo ON evento_tramo (tramo_id);

comment on table evento_tramo is
    'Match GEOMÉTRICO evento↔tramo (ST_DWithin a match_geo_meta.radio_m), '
    'mantenido por trigger sobre events.geom. El refuerzo por progresiva no se '
    'persiste: va por índice btree y es barato.';

CREATE TABLE IF NOT EXISTS observacion_match (
    observation_id bigint      PRIMARY KEY REFERENCES observations(id) ON DELETE CASCADE,
    tramos         integer     NOT NULL CHECK (tramos >= 0),
    calculado_en   timestamptz NOT NULL DEFAULT now()
);

comment on table observacion_match is
    'Cuántos tramos matchea la geometría de cada observación. Sólo el conteo: el '
    'único consumidor (cobertura_fuentes) pregunta si es > 0.';

-- ---------------------------------------------------------------------------
-- Recálculo de UNA fila: lo que corren los triggers
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION evento_match_recalcular(p_event_id bigint)
RETURNS void AS $$
DECLARE
    v_radio integer;
    v_tope  integer;
    v_geom  geography;
    v_n     integer;
    v_dist  double precision;
BEGIN
    SELECT radio_m, tope_m INTO v_radio, v_tope FROM match_geo_meta WHERE unica;
    IF v_radio IS NULL THEN
        RAISE EXCEPTION 'match_geo_meta sin fila: falta sembrar el radio del match';
    END IF;

    SELECT geom INTO v_geom FROM events WHERE id = p_event_id;

    DELETE FROM evento_tramo WHERE event_id = p_event_id;

    -- Sin geometría no hay match geométrico y tampoco hay distancia que medir.
    -- No se le inventa ubicación (CLAUDE.md: nunca inferir km): se borra la fila,
    -- y su ausencia es lo que lo cuenta como "sin ubicación utilizable".
    IF v_geom IS NULL THEN
        DELETE FROM evento_match WHERE event_id = p_event_id;
        RETURN;
    END IF;

    INSERT INTO evento_tramo (event_id, tramo_id)
    SELECT p_event_id, r.id
      FROM red_vial r
     WHERE r.geom IS NOT NULL
       AND ST_DWithin(v_geom, r.geom, v_radio);
    GET DIAGNOSTICS v_n = ROW_COUNT;

    -- La distancia se mide SÓLO si no matcheó nada: es diagnóstico para separar
    -- "apenas afuera del radio" (un puerto fluvial a 2,4 km, donde la ruta
    -- existe) de "no hay ruta ahí" (una zona cordillerana a 13 km, que es hueco
    -- de la RED). Medirla siempre costaría hasta 1,7 s por evento grande y no la
    -- mira nadie cuando el evento sí llegó a un tramo.
    v_dist := NULL;
    IF v_n = 0 THEN
        SELECT min(ST_Distance(v_geom, r.geom)) INTO v_dist
          FROM red_vial r
         WHERE r.geom IS NOT NULL
           AND ST_DWithin(v_geom, r.geom, v_tope);
    END IF;

    INSERT INTO evento_match (event_id, tramos, distancia_m, calculado_en)
    VALUES (p_event_id, v_n, v_dist, now())
    ON CONFLICT (event_id) DO UPDATE
       SET tramos       = EXCLUDED.tramos,
           distancia_m  = EXCLUDED.distancia_m,
           calculado_en = EXCLUDED.calculado_en;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION observacion_match_recalcular(p_observation_id bigint)
RETURNS void AS $$
DECLARE
    v_radio integer;
    v_geom  geography;
    v_n     integer;
BEGIN
    SELECT radio_m INTO v_radio FROM match_geo_meta WHERE unica;
    IF v_radio IS NULL THEN
        RAISE EXCEPTION 'match_geo_meta sin fila: falta sembrar el radio del match';
    END IF;

    SELECT geom INTO v_geom FROM observations WHERE id = p_observation_id;

    IF v_geom IS NULL THEN
        DELETE FROM observacion_match WHERE observation_id = p_observation_id;
        RETURN;
    END IF;

    SELECT count(*) INTO v_n
      FROM red_vial r
     WHERE r.geom IS NOT NULL
       AND ST_DWithin(v_geom, r.geom, v_radio);

    INSERT INTO observacion_match (observation_id, tramos, calculado_en)
    VALUES (p_observation_id, v_n, now())
    ON CONFLICT (observation_id) DO UPDATE
       SET tramos = EXCLUDED.tramos, calculado_en = EXCLUDED.calculado_en;
END;
$$ LANGUAGE plpgsql;

-- ---------------------------------------------------------------------------
-- Reconstrucción completa: la usa la migración, `red-vial cargar` y el motor
-- cuando detecta que el radio del YAML cambió
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION match_geo_reconstruir(
    p_radio integer DEFAULT NULL,
    p_tope  integer DEFAULT NULL
) RETURNS integer AS $$
DECLARE
    v_radio integer;
    v_tope  integer;
    v_n     integer;
BEGIN
    UPDATE match_geo_meta
       SET radio_m            = coalesce(p_radio, radio_m),
           tope_m             = coalesce(p_tope, tope_m),
           reconstruido_en    = now(),
           red_vial_tocada_en = NULL
     WHERE unica
    RETURNING radio_m, tope_m INTO v_radio, v_tope;

    IF v_radio IS NULL THEN
        RAISE EXCEPTION 'match_geo_meta sin fila: falta sembrar el radio del match';
    END IF;

    DELETE FROM evento_tramo;
    DELETE FROM evento_match;
    DELETE FROM observacion_match;

    INSERT INTO evento_tramo (event_id, tramo_id)
    SELECT e.id, r.id
      FROM events e
      JOIN red_vial r ON ST_DWithin(e.geom, r.geom, v_radio)
     WHERE e.geom IS NOT NULL
       AND r.geom IS NOT NULL;

    INSERT INTO evento_match (event_id, tramos, distancia_m, calculado_en)
    SELECT e.id,
           coalesce(t.n, 0),
           CASE WHEN coalesce(t.n, 0) = 0 THEN (
               SELECT min(ST_Distance(e.geom, r.geom))
                 FROM red_vial r
                WHERE r.geom IS NOT NULL
                  AND ST_DWithin(e.geom, r.geom, v_tope)
           ) END,
           now()
      FROM events e
      LEFT JOIN (
          SELECT event_id, count(*) AS n FROM evento_tramo GROUP BY event_id
      ) t ON t.event_id = e.id
     WHERE e.geom IS NOT NULL;
    GET DIAGNOSTICS v_n = ROW_COUNT;

    INSERT INTO observacion_match (observation_id, tramos, calculado_en)
    SELECT o.id,
           (SELECT count(*) FROM red_vial r
             WHERE r.geom IS NOT NULL AND ST_DWithin(o.geom, r.geom, v_radio)),
           now()
      FROM observations o
     WHERE o.geom IS NOT NULL;

    RETURN v_n;
END;
$$ LANGUAGE plpgsql;

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION events_match_trigger() RETURNS trigger AS $$
BEGIN
    PERFORM evento_match_recalcular(NEW.id);
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_events_match_alta ON events;
CREATE TRIGGER tr_events_match_alta
    AFTER INSERT ON events
    FOR EACH ROW
    WHEN (NEW.geom IS NOT NULL)
    EXECUTE FUNCTION events_match_trigger();

-- `ST_AsBinary` y no el operador `=` de `geography`: se compara la
-- representación exacta, así que en la duda se recalcula (barato) en vez de
-- saltearse un cambio real (caro y silencioso). La dedup reescribe `geom` con
-- `ST_Union` de las mismas observaciones en cada recálculo del evento; ese caso
-- da bytes idénticos y el trigger no hace nada.
DROP TRIGGER IF EXISTS tr_events_match_geom ON events;
CREATE TRIGGER tr_events_match_geom
    AFTER UPDATE OF geom ON events
    FOR EACH ROW
    WHEN (ST_AsBinary(OLD.geom) IS DISTINCT FROM ST_AsBinary(NEW.geom))
    EXECUTE FUNCTION events_match_trigger();

CREATE OR REPLACE FUNCTION observations_match_trigger() RETURNS trigger AS $$
BEGIN
    PERFORM observacion_match_recalcular(NEW.id);
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_observations_match_alta ON observations;
CREATE TRIGGER tr_observations_match_alta
    AFTER INSERT ON observations
    FOR EACH ROW
    WHEN (NEW.geom IS NOT NULL)
    EXECUTE FUNCTION observations_match_trigger();

DROP TRIGGER IF EXISTS tr_observations_match_geom ON observations;
CREATE TRIGGER tr_observations_match_geom
    AFTER UPDATE OF geom ON observations
    FOR EACH ROW
    WHEN (ST_AsBinary(OLD.geom) IS DISTINCT FROM ST_AsBinary(NEW.geom))
    EXECUTE FUNCTION observations_match_trigger();

-- `red_vial` es fija por diseño, pero si alguien la recarga (`red-vial cargar`,
-- la traza del IGN) el match deja de ser el match. El trigger no reconstruye
-- —serían 20.345 reconstrucciones en una sola carga— sino que MARCA, y quien lee
-- decide: `probabilidad.matchear_eventos_tramos` reconstruye en la próxima
-- corrida del motor, `red-vial cargar` reconstruye en el acto, y `/cobertura`
-- avisa en pantalla mientras tanto.
CREATE OR REPLACE FUNCTION red_vial_toca_match() RETURNS trigger AS $$
BEGIN
    UPDATE match_geo_meta SET red_vial_tocada_en = now() WHERE unica;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_red_vial_toca_match ON red_vial;
CREATE TRIGGER tr_red_vial_toca_match
    AFTER INSERT OR DELETE OR UPDATE OF geom ON red_vial
    FOR EACH STATEMENT
    EXECUTE FUNCTION red_vial_toca_match();

-- ---------------------------------------------------------------------------
-- Siembra y construcción inicial
-- ---------------------------------------------------------------------------
-- 2000 = `matching.radio_geom_m`; 25000 = `TOPE_DISTANCIA_DIAGNOSTICO_M`. Desde
-- acá la tabla es la que manda en runtime, y el motor la sincroniza con el YAML
-- si alguien lo cambia.
INSERT INTO match_geo_meta (unica, radio_m, tope_m)
VALUES (true, 2000, 25000)
ON CONFLICT (unica) DO NOTHING;

SELECT match_geo_reconstruir();

-- Verificación de una sola vez (no una constraint): que la construcción inicial
-- haya quedado consistente consigo misma. La igualdad contra el join en vivo la
-- verifica la suite (`test_match_geografico.py`), que es donde tiene que seguir
-- verificándose en cada cambio y no una sola vez acá.
DO $$
DECLARE
    v_esperado  integer;
    v_filas     integer;
    v_descuadre integer;
BEGIN
    SELECT count(*) INTO v_esperado FROM events WHERE geom IS NOT NULL;
    SELECT count(*) INTO v_filas    FROM evento_match;
    IF v_esperado <> v_filas THEN
        RAISE EXCEPTION 'evento_match tiene % filas y hay % eventos con geom',
            v_filas, v_esperado;
    END IF;

    SELECT count(*) INTO v_esperado FROM observations WHERE geom IS NOT NULL;
    SELECT count(*) INTO v_filas    FROM observacion_match;
    IF v_esperado <> v_filas THEN
        RAISE EXCEPTION 'observacion_match tiene % filas y hay % observaciones con geom',
            v_filas, v_esperado;
    END IF;

    SELECT count(*) INTO v_descuadre
      FROM evento_match m
      LEFT JOIN (
          SELECT event_id, count(*) AS n FROM evento_tramo GROUP BY event_id
      ) t ON t.event_id = m.event_id
     WHERE m.tramos <> coalesce(t.n, 0);
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con evento_match.tramos distinto de sus pares', v_descuadre;
    END IF;

    -- Un `distancia_m` no nulo con `tramos > 0` sería una contradicción: la
    -- distancia sólo se mide cuando no matcheó nada.
    SELECT count(*) INTO v_descuadre
      FROM evento_match WHERE tramos > 0 AND distancia_m IS NOT NULL;
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con distancia medida y tramos > 0', v_descuadre;
    END IF;
END $$;
