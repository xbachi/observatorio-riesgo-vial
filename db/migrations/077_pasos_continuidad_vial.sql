-- 077_pasos_continuidad_vial.sql
--
-- UN PASO TERRESTRE Y UN PUERTO DE BARCAZA NO SON EL MISMO HECHO VIAL.
--
-- La migración 074 dejó el match evento↔tramo persistido con UN radio para todos
-- (`match_geo_meta.radio_m` = 2.000 m, espejo de `matching.radio_geom_m`). Ese
-- número está en 2 km por un motivo medido que sigue vigente y que esta migración
-- NO toca: arriba de 2 km el `ST_DWithin` empieza a agarrar la ruta paralela, y un
-- evento asignado a la ruta de al lado es peor que un evento sin asignar.
--
-- Pero al clasificar los eventos que tienen ubicación y aun así no llegan a ningún
-- tramo (`0127fe2`) apareció un grupo que ese radio deja afuera por la razón
-- equivocada: **pasos y puertos fronterizos a 2,4–13,5 km del tramo más cercano,
-- con geometría correcta**. Y midiéndolos uno por uno resultó que son DOS casos
-- que no se pueden tratar igual:
--
--   * PASO TERRESTRE. Hay ruta hasta el hito. Lo que falla es que la traza cargada
--     termina antes: el evento 63986 (Paso del Agua Negra, `ruta0`) queda a 2.574 m
--     del tramo RN150 km 370–380, que es el último cargado de la ruta que sube al
--     paso. Ahí el radio SÍ es el problema, y hay un solo tramo en 8 km a la
--     redonda — la ruta paralela que justifica el 2 no existe en la cordillera.
--   * CRUCE FLUVIAL. No hay ruta que cruce. "Puerto Candelaria - Campichuelo" es
--     un cruce en lancha sobre el Paraná; "Puerto Concordia - Salto" es de puerto a
--     puerto sobre el río Uruguay (el paso terrestre de esa frontera es la
--     coronación de Salto Grande, que el padrón lista APARTE como "Concordia -
--     Salto", `origen` 2). Medido: con 5 km esos puertos agarrarían 2 y 3 tramos
--     cada uno, sobre RN12 y una provincial. Es decir que agrandar el radio ahí no
--     recupera un hecho: **inventa un corte de la RN12 porque no sale una lancha**.
--
-- De ahí las tres piezas de esta migración:
--
--   1. `paso_continuidad_vial` — el catálogo. Dice, por paso, si el cruce tiene
--      continuidad vial. Es conocimiento NUESTRO: ninguna de las fuentes lo
--      publica (el padrón del Ministerio de Seguridad trae nombre, país,
--      provincia, horario y estado, y nada sobre la modalidad del cruce), así que
--      se clasificó a mano y cada fila lleva su motivo escrito. No está el padrón
--      entero: están los pasos que efectivamente aparecieron en el hueco. Un paso
--      que no está acá **no recibe trato especial**, que es la falla segura.
--   2. `match_geo_meta.radio_frontera_m` — el radio de recupero, sembrado desde
--      `matching.radio_frontera_m` del YAML (la fuente de verdad sigue siendo el
--      YAML; acá se siembra igual que el `radio_m` de la 074).
--   3. El radio de frontera es un **FALLBACK, no un reemplazo**. Se aplica sólo
--      cuando el radio estricto no matcheó NADA y el paso está clasificado
--      `terrestre`. Un evento que ya llegaba a un tramo no cambia de footprint:
--      medido, el evento 10208 ("Pehuenche") pasaría de 1 tramo a 2 y el 2840 de 5
--      a 6 si el radio los alcanzara siempre, y eso sería ensanchar un match que
--      ya funcionaba — un efecto secundario sin ningún hecho nuevo que lo sostenga.
--      `evento_match.radio_aplicado_m` deja por escrito con qué radio se resolvió
--      cada evento, así que el recupero es auditable fila por fila.
--
-- LO QUE ESTA MIGRACIÓN NO HACE (y no es por falta de tiempo)
-- ----------------------------------------------------------------------------
--   * No mueve `radio_geom_m`. El 2 sigue siendo el radio de todo el resto.
--   * No saca del match a un cruce fluvial que HOY cae dentro de los 2 km. Un
--     puerto cerrado sí tiene consecuencia sobre su camino de acceso; lo que no
--     tiene es continuidad para justificar que se lo ARRASTRE hasta una ruta que
--     está a 5 km. La abstención es sobre el recupero, no sobre el match estricto.
--   * No inventa geometría ni km (CLAUDE.md).
--   * No clasifica los 6 avisos del SMN con polígono de zona cordillerana a
--     7,9–13,6 km. Ésos no son un problema de radio ni de continuidad: no hay
--     NINGÚN tramo cargado en esa zona, y eso ya se ve como hueco de red en
--     `cobertura_red`.

-- ---------------------------------------------------------------------------
-- El catálogo
-- ---------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'continuidad_vial') THEN
        -- `desconocida` NO es lo mismo que no tener fila: una fila `desconocida`
        -- dice "lo miramos y no se pudo decidir", la ausencia dice "nadie lo
        -- miró". Las dos terminan en el radio estricto, pero sólo una es una
        -- abstención declarada y hay que poder distinguirlas.
        CREATE TYPE continuidad_vial AS ENUM ('terrestre', 'fluvial', 'desconocida');
    END IF;
END $$;

-- La llave del catálogo es `events.localidad` normalizada con las MISMAS reglas
-- que usa la dedup para unir los reportes de un paso (`dedup._normalizar_texto`
-- y su espejo SQL en `_evento_por_localidad`): minúsculas y espacios colapsados,
-- sin plegar acentos. Se deja en una función para que la expresión no quede
-- copiada en cuatro lugares y para poder exigir por CHECK que lo guardado esté
-- normalizado.
CREATE OR REPLACE FUNCTION paso_localidad_clave(p_localidad text) RETURNS text AS $$
    SELECT nullif(lower(btrim(regexp_replace(p_localidad, '\s+', ' ', 'g'))), '')
$$ LANGUAGE sql IMMUTABLE;

comment on function paso_localidad_clave(text) is
    'events.localidad -> llave del catálogo de continuidad vial. Mismas reglas '
    'que la dedup de pasos: minúsculas y espacios colapsados, sin plegar acentos.';

CREATE TABLE IF NOT EXISTS paso_continuidad_vial (
    -- La grafía publicada, normalizada. Hay VARIAS por paso: `pasos_ar` escribe
    -- "Agua Negra" y `ruta0` escribe "Paso del Agua Negra - Guanta" para el mismo
    -- hito. Una fila por grafía, agrupadas por `paso`.
    localidad    text NOT NULL PRIMARY KEY
                 CHECK (localidad = paso_localidad_clave(localidad)),
    -- Id canónico del paso (el de `comun.normalizar_nombre_paso`). No es la PK a
    -- propósito: la pregunta que se hace en runtime es por la grafía, no por el id.
    paso         text NOT NULL,
    -- Tal cual la publica la fuente, para poder auditar la clasificación sin
    -- deshacer la normalización.
    nombre       text NOT NULL,
    continuidad  continuidad_vial NOT NULL,
    -- Por qué. Obligatorio y no vacío: una clasificación sin motivo no se puede
    -- revisar, y ésta es la pieza que no se recupera después.
    motivo       text NOT NULL CHECK (btrim(motivo) <> ''),
    clasificado_en timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_paso_continuidad_paso ON paso_continuidad_vial (paso);

comment on table paso_continuidad_vial is
    'Si el cruce de un paso fronterizo tiene continuidad VIAL (terrestre) o no '
    '(fluvial). Conocimiento propio clasificado a mano: ninguna fuente lo publica. '
    'Un paso sin fila queda con el radio estricto — la ausencia no habilita nada.';

comment on column paso_continuidad_vial.continuidad is
    'terrestre = hay ruta que cruza (puente, represa, hito cordillerano). '
    'fluvial = el cruce es por agua. desconocida = se miró y no se pudo decidir.';

-- ---------------------------------------------------------------------------
-- El radio de recupero
-- ---------------------------------------------------------------------------
-- CHECK `>= radio_m`: el radio de frontera puede ampliar, nunca angostar. Si
-- alguien lo pusiera más chico que el radio general, un paso clasificado
-- terrestre matchearía MENOS que un evento cualquiera, que es lo contrario de lo
-- que este radio existe para hacer.
ALTER TABLE match_geo_meta
    ADD COLUMN IF NOT EXISTS radio_frontera_m integer NOT NULL DEFAULT 5000;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'match_geo_meta_radio_frontera_check'
    ) THEN
        ALTER TABLE match_geo_meta
            ADD CONSTRAINT match_geo_meta_radio_frontera_check
            CHECK (radio_frontera_m >= radio_m);
    END IF;
END $$;

comment on column match_geo_meta.radio_frontera_m is
    'Radio de RECUPERO para eventos de un paso clasificado con continuidad vial '
    'terrestre que no matchearon nada con radio_m. Espejo de '
    'matching.radio_frontera_m del YAML.';

-- Con qué radio se resolvió cada evento. Sin esto el recupero no se puede contar
-- ni auditar: `tramos > 0` no distingue al que llegó con el radio estricto del
-- que llegó porque se lo amplió.
ALTER TABLE evento_match
    ADD COLUMN IF NOT EXISTS radio_aplicado_m integer;

comment on column evento_match.radio_aplicado_m is
    'Radio con el que se resolvió ESTE evento: match_geo_meta.radio_m salvo que '
    'haya entrado por el recupero de frontera, y entonces radio_frontera_m.';

-- ---------------------------------------------------------------------------
-- Resolución evento -> continuidad vial
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION evento_continuidad_vial(p_event_id bigint)
RETURNS continuidad_vial AS $$
    SELECT c.continuidad
      FROM events e
      JOIN paso_continuidad_vial c
        ON c.localidad = paso_localidad_clave(e.localidad)
     WHERE e.id = p_event_id
$$ LANGUAGE sql STABLE;

comment on function evento_continuidad_vial(bigint) is
    'Continuidad vial declarada del paso de este evento, o NULL si su localidad '
    'no está en el catálogo (y entonces no hay trato especial).';

-- ---------------------------------------------------------------------------
-- Recálculo de UNA fila, con el recupero de frontera como SEGUNDO intento
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION evento_match_recalcular(p_event_id bigint)
RETURNS void AS $$
DECLARE
    v_radio    integer;
    v_frontera integer;
    v_tope     integer;
    v_geom     geography;
    v_n        integer;
    v_dist     double precision;
    v_aplicado integer;
BEGIN
    SELECT radio_m, radio_frontera_m, tope_m
      INTO v_radio, v_frontera, v_tope
      FROM match_geo_meta WHERE unica;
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

    v_aplicado := v_radio;
    INSERT INTO evento_tramo (event_id, tramo_id)
    SELECT p_event_id, r.id
      FROM red_vial r
     WHERE r.geom IS NOT NULL
       AND ST_DWithin(v_geom, r.geom, v_radio);
    GET DIAGNOSTICS v_n = ROW_COUNT;

    -- RECUPERO DE FRONTERA (migración 077). Segundo intento, y sólo si el primero
    -- no encontró nada: un paso terrestre cuya traza termina antes del hito. No es
    -- un radio alternativo para estos eventos sino una última chance, para no
    -- ensanchar el footprint de los que ya llegaban.
    IF v_n = 0 AND v_frontera > v_radio
       AND evento_continuidad_vial(p_event_id) = 'terrestre' THEN
        INSERT INTO evento_tramo (event_id, tramo_id)
        SELECT p_event_id, r.id
          FROM red_vial r
         WHERE r.geom IS NOT NULL
           AND ST_DWithin(v_geom, r.geom, v_frontera);
        GET DIAGNOSTICS v_n = ROW_COUNT;
        IF v_n > 0 THEN
            v_aplicado := v_frontera;
        END IF;
    END IF;

    -- La distancia se mide SÓLO si no matcheó nada: es diagnóstico para separar
    -- "apenas afuera del radio" (un puerto fluvial a 2,4 km, donde la ruta
    -- existe) de "no hay ruta ahí" (una zona cordillerana a 13 km, que es hueco
    -- de la RED). Medirla siempre costaría hasta 1,7 s por evento grande y no la
    -- mira nadie cuando el evento sí llegó a un tramo. Se sigue midiendo para los
    -- cruces fluviales: que la ruta esté a 2,4 km es justamente el dato que
    -- muestra que la abstención es una decisión y no una imposibilidad.
    v_dist := NULL;
    IF v_n = 0 THEN
        SELECT min(ST_Distance(v_geom, r.geom)) INTO v_dist
          FROM red_vial r
         WHERE r.geom IS NOT NULL
           AND ST_DWithin(v_geom, r.geom, v_tope);
    END IF;

    INSERT INTO evento_match (event_id, tramos, distancia_m, calculado_en, radio_aplicado_m)
    VALUES (p_event_id, v_n, v_dist, now(), v_aplicado)
    ON CONFLICT (event_id) DO UPDATE
       SET tramos           = EXCLUDED.tramos,
           distancia_m      = EXCLUDED.distancia_m,
           calculado_en     = EXCLUDED.calculado_en,
           radio_aplicado_m = EXCLUDED.radio_aplicado_m;
END;
$$ LANGUAGE plpgsql;

-- ---------------------------------------------------------------------------
-- Reconstrucción completa
-- ---------------------------------------------------------------------------
-- La firma pasa de dos parámetros a tres, y `CREATE OR REPLACE` con otra
-- aridad SOBRECARGA en vez de reemplazar: quedarían las dos, y
-- `match_geo_reconstruir()` sería ambigua porque las dos aceptan cero argumentos
-- por defecto. Se borra la vieja.
DROP FUNCTION IF EXISTS match_geo_reconstruir(integer, integer);

CREATE OR REPLACE FUNCTION match_geo_reconstruir(
    p_radio    integer DEFAULT NULL,
    p_tope     integer DEFAULT NULL,
    p_frontera integer DEFAULT NULL
) RETURNS integer AS $$
DECLARE
    v_radio       integer;
    v_frontera    integer;
    v_tope        integer;
    v_n           integer;
    v_recuperados bigint[];
BEGIN
    UPDATE match_geo_meta
       SET radio_m            = coalesce(p_radio, radio_m),
           tope_m             = coalesce(p_tope, tope_m),
           radio_frontera_m   = coalesce(p_frontera, radio_frontera_m),
           reconstruido_en    = now(),
           red_vial_tocada_en = NULL
     WHERE unica
    RETURNING radio_m, tope_m, radio_frontera_m
          INTO v_radio, v_tope, v_frontera;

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

    -- Segunda pasada: SOLO los pasos con continuidad vial terrestre que la
    -- primera dejó en cero. El conjunto se guarda en un array ANTES de insertar,
    -- porque después de insertar ya no se puede distinguir quién llegó con el
    -- radio estricto de quién llegó por el recupero — y eso es exactamente lo
    -- que `radio_aplicado_m` tiene que declarar. Son un puñado de eventos.
    IF v_frontera > v_radio THEN
        SELECT coalesce(array_agg(e.id), '{}') INTO v_recuperados
          FROM events e
          JOIN paso_continuidad_vial c
            ON c.localidad = paso_localidad_clave(e.localidad)
         WHERE e.geom IS NOT NULL
           AND c.continuidad = 'terrestre'
           AND NOT EXISTS (SELECT 1 FROM evento_tramo et WHERE et.event_id = e.id);
    ELSE
        v_recuperados := '{}';
    END IF;

    INSERT INTO evento_tramo (event_id, tramo_id)
    SELECT e.id, r.id
      FROM events e
      JOIN red_vial r ON ST_DWithin(e.geom, r.geom, v_frontera)
     WHERE e.id = ANY(v_recuperados)
       AND r.geom IS NOT NULL;

    INSERT INTO evento_match (event_id, tramos, distancia_m, calculado_en, radio_aplicado_m)
    SELECT e.id,
           coalesce(t.n, 0),
           CASE WHEN coalesce(t.n, 0) = 0 THEN (
               SELECT min(ST_Distance(e.geom, r.geom))
                 FROM red_vial r
                WHERE r.geom IS NOT NULL
                  AND ST_DWithin(e.geom, r.geom, v_tope)
           ) END,
           now(),
           -- El radio de frontera se declara APLICADO sólo donde efectivamente
           -- recuperó algo: un paso terrestre que sigue en cero se resolvió con
           -- el radio estricto igual que cualquier otro evento.
           CASE WHEN coalesce(t.n, 0) > 0 AND e.id = ANY(v_recuperados)
                THEN v_frontera ELSE v_radio END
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
-- Triggers nuevos: el match depende ahora de `localidad` y del catálogo
-- ---------------------------------------------------------------------------
-- Antes de la 077 el match era función pura de `events.geom`, así que alcanzaba
-- con vigilar la geometría. Ahora depende también de la localidad del evento (por
-- la que se resuelve el paso) y del catálogo. Las dos cosas se vigilan, porque un
-- match que no corresponde a la configuración actual no es el match.
DROP TRIGGER IF EXISTS tr_events_match_localidad ON events;
CREATE TRIGGER tr_events_match_localidad
    AFTER UPDATE OF localidad ON events
    FOR EACH ROW
    WHEN (NEW.geom IS NOT NULL AND OLD.localidad IS DISTINCT FROM NEW.localidad)
    EXECUTE FUNCTION events_match_trigger();

CREATE OR REPLACE FUNCTION paso_continuidad_toca_match() RETURNS trigger AS $$
DECLARE
    v_localidad text;
    v_id        bigint;
BEGIN
    v_localidad := coalesce(NEW.localidad, OLD.localidad);
    -- Recalcula en el acto y no marca para después (a diferencia de `red_vial`):
    -- el catálogo tiene una docena de filas y los eventos por paso son un puñado,
    -- así que la reconstrucción diferida costaría más de explicar que de hacer.
    FOR v_id IN
        SELECT e.id FROM events e
         WHERE e.geom IS NOT NULL
           AND paso_localidad_clave(e.localidad) = v_localidad
    LOOP
        PERFORM evento_match_recalcular(v_id);
    END LOOP;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_paso_continuidad_match ON paso_continuidad_vial;
CREATE TRIGGER tr_paso_continuidad_match
    AFTER INSERT OR UPDATE OR DELETE ON paso_continuidad_vial
    FOR EACH ROW
    EXECUTE FUNCTION paso_continuidad_toca_match();

-- ---------------------------------------------------------------------------
-- El catálogo, clasificado a mano el 2026-08-17
-- ---------------------------------------------------------------------------
-- CÓMO SE CLASIFICÓ, para que se pueda discutir fila por fila:
--
--   * El padrón del Ministerio de Seguridad (`pasos_ar`, endpoint `listado`)
--     lista SEPARADAS la entrada fluvial y la terrestre de la misma frontera:
--     "Puerto Concordia - Salto" (`origen` 1) y "Concordia - Salto" (`origen` 2);
--     "Puerto Posadas - Puerto Pacu Cua" (`origen` 1) y "Posadas - Encarnación"
--     (`origen` 2); "Puerto Ituzaingó - Puerto Ayolas" (`origen` 1) y
--     "Yaciretá - Yaciretá" (`origen` 0). Que el mismo padrón tenga las dos es la
--     prueba más fuerte de que la entrada "Puerto ..." NO es el cruce vehicular.
--   * `origen = 1` son, según el propio relevamiento de `sources/pasos/FUENTE.md`,
--     los pasos fluviales del Litoral: los 57 del `detalle_consolidado`, ninguno
--     cordillerano. Corrobora la lectura de los nombres, pero NO se usa como
--     criterio: `origen` significa "quién informa", y leerlo como modalidad de
--     cruce sería estirar el campo más allá de lo que dice.
--   * Los tres terrestres son cordilleranos, sobre ruta nacional, y su límite es
--     otro: la traza cargada termina antes del hito.
--
-- Los 9 fluviales se abstienen (causa `sin_continuidad_vial`); de los 3 terrestres
-- el radio de frontera recupera 1 (Agua Negra, a 2.574 m) y los otros 2 quedan
-- afuera porque están a más de 25 km de cualquier tramo: eso es hueco de
-- `red_vial`, y ningún radio razonable lo arregla ni debería taparlo.

INSERT INTO paso_continuidad_vial (localidad, paso, nombre, continuidad, motivo) VALUES
-- ---- cruces por agua: no hay ruta que cruce ----
('puerto concordia salto', 'puerto_concordia_salto',
 'Puerto Concordia - Salto', 'fluvial',
 'Puerto a puerto sobre el río Uruguay; el cruce vehicular de esa frontera es la represa de Salto Grande, que el padrón lista aparte como "Concordia - Salto".'),
('puerto candelaria campichuelo', 'puerto_candelaria_campichuelo',
 'Puerto Candelaria - Campichuelo', 'fluvial',
 'Cruce en lancha sobre el Paraná: la propia fuente informa "opera lancha de pasajeros" y en Candelaria no hay puente ni balsa de vehículos.'),
('puerto san ignacio puerto paraiso', 'puerto_san_ignacio_puerto_paraiso',
 'Puerto San Ignacio - Puerto Paraiso', 'fluvial',
 'Puerto a puerto sobre el Paraná; el único cruce vehicular de la zona es el puente Posadas-Encarnación, 60 km al oeste.'),
('puerto libertad puerto domingo martinez irala', 'puerto_libertad_puerto_domingo_martinez_irala',
 'Puerto Libertad - Puerto Domingo Martínez de Irala', 'fluvial',
 'Puerto a puerto sobre el alto Paraná; no hay obra de cruce entre Iguazú y Posadas en ese tramo del río.'),
('puerto posadas puerto pacu cua', 'puerto_posadas_puerto_pacu_cua',
 'Puerto Posadas - Puerto Pacu Cua', 'fluvial',
 'Cruce fluvial del puerto de Posadas; el paso terrestre de esa ciudad es "Posadas - Encarnación" (puente San Roque González), entrada separada del padrón.'),
('puerto yapeyu puerto san marcos', 'puerto_yapeyu_puerto_san_marcos',
 'Puerto Yapeyú - Puerto San Marcos', 'fluvial',
 'Puerto a puerto sobre el río Uruguay; el cruce vehicular a Brasil de esa zona es Paso de los Libres - Uruguaiana.'),
('puerto luis constitucion', 'puerto_luis_constitucion',
 'Puerto Luis - Constitución', 'fluvial',
 'Puerto a puerto sobre el río Uruguay frente a Constitución (Salto, Uruguay); sin puente ni balsa de vehículos.'),
('puerto ituzaingo puerto ayolas', 'puerto_ituzaingo_puerto_ayolas',
 'Puerto Ituzaingó - Puerto Ayolas', 'fluvial',
 'Puerto a puerto sobre el embalse de Yacyretá; el cruce vehicular es la coronación de la represa, que el padrón lista aparte como "Yaciretá - Yaciretá".'),
('puerto san antonio apipe puerto ayolas', 'puerto_san_antonio_apipe_puerto_ayolas',
 'Puerto San Antonio de Apipe - Puerto Ayolas', 'fluvial',
 'Puerto de la isla Apipé Grande: no tiene continuidad vial ni con el continente argentino, así que menos con Paraguay.'),
-- ---- pasos terrestres: hay ruta, y la traza cargada termina antes ----
('agua negra', 'agua_negra',
 'Agua Negra', 'terrestre',
 'Paso cordillerano de San Juan por la RN150: hay calzada continua hasta el hito.'),
('paso del agua negra - guanta', 'agua_negra',
 'Paso del Agua Negra - Guanta', 'terrestre',
 'Misma frontera, grafía de ruta0. El tramo RN150 km 370-380 es el último cargado y queda a 2.574 m del punto del paso; no hay otro tramo en 8 km.'),
('pehuenche', 'pehuenche',
 'Pehuenche', 'terrestre',
 'Paso cordillerano de Mendoza por la RN145, pavimentado de punta a punta.'),
('paso internacional el pehuenche', 'pehuenche',
 'Paso Internacional El Pehuenche', 'terrestre',
 'Misma frontera, grafía de ruta0.'),
('paso pehuenche o maule - talca', 'pehuenche',
 'Paso Pehuenche o Maule - Talca', 'terrestre',
 'Misma frontera, grafía de ruta0 del lado chileno: la geometría publicada es el camino a Talca y queda a más de 25 km de la red argentina. Terrestre igual, pero eso es hueco de red_vial y ningún radio lo arregla.'),
('san francisco', 'san_francisco',
 'San Francisco', 'terrestre',
 'Paso cordillerano de Catamarca por la RN60. Terrestre, pero la red cargada termina a más de 25 km del hito: hueco de red_vial, no de radio.')
ON CONFLICT (localidad) DO NOTHING;

-- ---------------------------------------------------------------------------
-- Siembra del radio y reconstrucción
-- ---------------------------------------------------------------------------
-- 5000 = `matching.radio_frontera_m`. Por qué 5 km y no 2 ni 15: con 5 km el
-- único terrestre recuperable (Agua Negra, 2.574 m) llega a UN tramo y es el
-- correcto (RN150, el último de la ruta que sube al paso), y no hay ningún otro
-- tramo en 8 km — la ruta paralela que justifica el radio de 2 no existe ahí. Más
-- arriba de 5 km ya no se está corrigiendo "la traza termina antes del hito" sino
-- tapando que faltan los últimos tramos de la ruta, que es hueco de red y tiene
-- que seguir viéndose como tal (los otros dos pasos terrestres están a más de
-- 25 km y quedan afuera a propósito).
UPDATE match_geo_meta SET radio_frontera_m = 5000 WHERE unica;

SELECT match_geo_reconstruir();

-- Recién ahora se puede exigir NOT NULL: la reconstrucción acaba de llenar la
-- columna en todas las filas.
ALTER TABLE evento_match ALTER COLUMN radio_aplicado_m SET NOT NULL;

-- ---------------------------------------------------------------------------
-- Verificación de una sola vez (no una constraint)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_descuadre integer;
    v_radio     integer;
    v_frontera  integer;
BEGIN
    SELECT radio_m, radio_frontera_m INTO v_radio, v_frontera
      FROM match_geo_meta WHERE unica;

    -- (a) el radio aplicado es uno de los dos declarados, y nada más.
    SELECT count(*) INTO v_descuadre
      FROM evento_match
     WHERE radio_aplicado_m NOT IN (v_radio, v_frontera);
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con un radio_aplicado_m que no es ni % ni %',
            v_descuadre, v_radio, v_frontera;
    END IF;

    -- (b) el radio de frontera sólo se declara aplicado donde recuperó algo.
    SELECT count(*) INTO v_descuadre
      FROM evento_match
     WHERE radio_aplicado_m = v_frontera AND v_frontera <> v_radio AND tramos = 0;
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con radio de frontera aplicado y cero tramos', v_descuadre;
    END IF;

    -- (c) y sólo sobre pasos clasificados terrestres: si el recupero se filtrara a
    -- un evento cualquiera, el radio de 2 km habría dejado de valer para el resto.
    SELECT count(*) INTO v_descuadre
      FROM evento_match m
     WHERE m.radio_aplicado_m = v_frontera AND v_frontera <> v_radio
       AND evento_continuidad_vial(m.event_id) IS DISTINCT FROM 'terrestre';
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con radio de frontera y sin continuidad vial terrestre',
            v_descuadre;
    END IF;

    -- (d) las invariantes de la 074 siguen valiendo.
    SELECT count(*) INTO v_descuadre
      FROM evento_match m
      LEFT JOIN (
          SELECT event_id, count(*) AS n FROM evento_tramo GROUP BY event_id
      ) t ON t.event_id = m.event_id
     WHERE m.tramos <> coalesce(t.n, 0);
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con evento_match.tramos distinto de sus pares', v_descuadre;
    END IF;

    SELECT count(*) INTO v_descuadre
      FROM evento_match WHERE tramos > 0 AND distancia_m IS NOT NULL;
    IF v_descuadre > 0 THEN
        RAISE EXCEPTION '% eventos con distancia medida y tramos > 0', v_descuadre;
    END IF;
END $$;
