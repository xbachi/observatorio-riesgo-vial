-- Módulo Martín: los lugares que él marca, las reglas que él sabe, y el log de
-- lo que consulta.
--
-- Ver docs/modulo_martin_arquitectura.md. Tres decisiones que esta migración
-- materializa y conviene no re-discutir después:
--
-- 1. `tramo_martin` es una VISTA CON NOMBRE sobre `red_vial`, no una grilla
--    paralela. `red_vial` son 20.345 tramos fijos de 10 km anclados al km 0 de
--    cada ruta, y CLAUDE.md prohíbe cambiar ese largo porque destruye todo el
--    histórico por tramo. Si las reglas de Martín vivieran en otra geometría
--    NUNCA se podrían comparar con lo que el motor emitió sobre ese lugar, y el
--    backtest de reglas sería imposible POR CONSTRUCCIÓN. La UI le muestra "el
--    paso de la 70"; el motor sigue viendo sus tramos de 10 km.
--
-- 2. El puente lo mantiene un TRIGGER, no el código de la app. Mismo criterio
--    que `tr_events_match_*` (migración 074): se escribe en la MISMA transacción
--    que cambia la geometría, así que no hay ventana en la que la pantalla
--    muestre un vínculo viejo como si fuera de ahora.
--
-- 3. Una condición que Martín menciona y no sabemos medir NO se descarta ni se
--    traduce a algo que sí medimos: se guarda con `fuente_tipo='sin_fuente'` y su
--    frase textual. Esa lista es el backlog de qué datos salir a buscar, y es
--    información que no se consigue de ninguna otra forma.

BEGIN;

-- ---------------------------------------------------------------------------
-- Vocabulario: cómo llama Martín a las cosas
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alias_martin (
    id           bigserial PRIMARY KEY,
    termino      text NOT NULL,
    -- A qué apunta. `tabla_destino` es texto y no un enum a propósito: las
    -- tablas destino van a crecer (estaciones_hidro, celdas_clima, red_vial,
    -- tramo_martin, subcuencas_pma) y un enum obligaría a una migración por cada
    -- una, para un campo que nadie consume como enum.
    tabla_destino text NOT NULL,
    id_destino    bigint NOT NULL,
    autor        text NOT NULL DEFAULT 'martin',
    creado_en    timestamptz NOT NULL DEFAULT now(),
    activo       boolean NOT NULL DEFAULT true,
    UNIQUE (termino, tabla_destino, id_destino)
);
COMMENT ON TABLE alias_martin IS
    'Términos coloquiales -> entidad concreta. "el paso de la 70" -> estación 412. '
    'Se llena solo con las correcciones del chat (tipo 1): son ~80 % de lo que va '
    'a decir el primer mes y se aplican sin pedir confirmación.';

-- ---------------------------------------------------------------------------
-- Los lugares que Martín marca
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tramo_martin (
    id         bigserial PRIMARY KEY,
    nombre     text NOT NULL,
    ruta       text,
    km_desde   numeric,
    km_hasta   numeric,
    -- LineString sobre la traza real. Sale del snap contra `red_vial`, NO de que
    -- alguien tipee kilómetros: Martín no se sabe las progresivas y no tiene por
    -- qué. Los km se calculan del snap y quedan como referencia legible.
    geom       geography(Geometry, 4326),
    autor      text NOT NULL DEFAULT 'martin',
    creado_en  timestamptz NOT NULL DEFAULT now(),
    activo     boolean NOT NULL DEFAULT true
);
CREATE INDEX IF NOT EXISTS ix_tramo_martin_geom ON tramo_martin USING gist (geom);
COMMENT ON TABLE tramo_martin IS
    'Un lugar con NOMBRE, como lo piensa Martín. No es una unidad de inferencia: '
    'para eso está red_vial. Se traduce por tramo_martin_red_vial.';

-- El puente. Es lo que hace que el motor y Martín hablen del mismo lugar.
CREATE TABLE IF NOT EXISTS tramo_martin_red_vial (
    tramo_martin_id bigint NOT NULL REFERENCES tramo_martin(id) ON DELETE CASCADE,
    tramo_id        bigint NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    distancia_m     numeric,
    calculado_en    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tramo_martin_id, tramo_id)
);
CREATE INDEX IF NOT EXISTS ix_tmrv_tramo ON tramo_martin_red_vial (tramo_id);

-- Radio del puente. 2.000 m es el mismo `matching.radio_geom_m` que usa el match
-- de eventos (074): arriba de eso `ST_DWithin` agarra la ruta paralela.
CREATE OR REPLACE FUNCTION tramo_martin_match_recalcular(p_id bigint)
RETURNS void AS $$
DECLARE
    v_geom  geography;
    v_radio numeric := 2000;
BEGIN
    SELECT geom INTO v_geom FROM tramo_martin WHERE id = p_id;
    DELETE FROM tramo_martin_red_vial WHERE tramo_martin_id = p_id;
    IF v_geom IS NULL THEN
        RETURN;
    END IF;
    INSERT INTO tramo_martin_red_vial (tramo_martin_id, tramo_id, distancia_m)
    SELECT p_id, r.id, round(ST_Distance(v_geom, r.geom)::numeric, 1)
      FROM red_vial r
     WHERE r.geom IS NOT NULL
       AND ST_DWithin(v_geom, r.geom, v_radio);
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION tramo_martin_match_trigger() RETURNS trigger AS $$
BEGIN
    PERFORM tramo_martin_match_recalcular(NEW.id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_tramo_martin_match ON tramo_martin;
CREATE TRIGGER tr_tramo_martin_match
    AFTER INSERT OR UPDATE OF geom ON tramo_martin
    FOR EACH ROW EXECUTE FUNCTION tramo_martin_match_trigger();

-- ---------------------------------------------------------------------------
-- Las reglas
-- ---------------------------------------------------------------------------
DO $$ BEGIN
    CREATE TYPE estado_regla_martin AS ENUM ('criterio_martin', 'verificado', 'jubilada');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE fuente_condicion_martin AS ENUM
        ('estacion_hidro', 'celda_clima', 'subcuenca', 'sin_fuente');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS regla_martin (
    id              bigserial PRIMARY KEY,
    tramo_martin_id bigint NOT NULL REFERENCES tramo_martin(id),
    -- `causa` y `tramo_martin_id` son los ÚNICOS campos obligatorios. Todo lo
    -- demás admite NULL a propósito: si un campo es required, Martín inventa un
    -- número para pasar de pantalla y después no sabemos cuál era inventado.
    causa           text NOT NULL,
    efecto          text,
    -- Todo en RANGOS, nunca valor único. Forzar precisión genera precisión falsa.
    lead_time_min_h numeric,
    lead_time_max_h numeric,
    duracion_min_h  numeric,
    duracion_max_h  numeric,
    -- "7 de cada 10". Es el PRIOR de Martín y NO es lo mismo que la señal
    -- `tasa_base` del motor, que son eventos históricos ya cerrados por tramo.
    -- Una es estimación y la otra medición: se guardan aparte y no se promedian.
    base_rate_num   integer,
    base_rate_den   integer,
    estado          estado_regla_martin NOT NULL DEFAULT 'criterio_martin',
    autor           text NOT NULL DEFAULT 'martin',
    version         integer NOT NULL DEFAULT 1,
    creado_en       timestamptz NOT NULL DEFAULT now(),
    -- Versionado: cada edición inserta una fila nueva con version+1 y le pone
    -- `vigente_hasta` a la anterior. En seis meses va a cambiar de opinión y
    -- hacen falta las dos para saber cuál andaba mejor. Mismo criterio que
    -- `event_revisiones`.
    vigente_hasta   timestamptz
);
CREATE INDEX IF NOT EXISTS ix_regla_martin_tramo  ON regla_martin (tramo_martin_id);
CREATE INDEX IF NOT EXISTS ix_regla_martin_vigente ON regla_martin (estado)
    WHERE vigente_hasta IS NULL;

COMMENT ON COLUMN regla_martin.estado IS
    'criterio_martin DISPARA ALERTA y se muestra marcado como tal: es un estado '
    'respetable, no una sala de espera. `verificado` es el que pasó backtest con '
    'N casos, y hoy eso no es alcanzable para casi ningún tramo (el backtest da '
    'NO CALCULABLE por historia_insuficiente y por corpus de impactos sin afirmar '
    'completitud). Dos fallos seguidos devuelven una regla a criterio_martin.';

CREATE TABLE IF NOT EXISTS regla_martin_condicion (
    id           bigserial PRIMARY KEY,
    regla_id     bigint NOT NULL REFERENCES regla_martin(id) ON DELETE CASCADE,
    fuente_tipo  fuente_condicion_martin NOT NULL,
    -- FK lógica a estaciones_hidro / celdas_clima / subcuencas_pma según
    -- `fuente_tipo`. No es una FK declarada porque apunta a tres tablas; la
    -- integridad la garantiza el CHECK de abajo más la capa que escribe.
    fuente_id    bigint,
    variable     text,
    operador     text,
    umbral       numeric,
    unidad       text,
    ventana_h    integer,
    -- Sólo para `sin_fuente`: la frase TEXTUAL de Martín, sin traducir.
    descripcion_libre text,
    CONSTRAINT ck_condicion_fuente CHECK (
        (fuente_tipo = 'sin_fuente' AND fuente_id IS NULL AND descripcion_libre IS NOT NULL)
        OR (fuente_tipo <> 'sin_fuente' AND fuente_id IS NOT NULL)
    )
);
CREATE INDEX IF NOT EXISTS ix_condicion_regla ON regla_martin_condicion (regla_id);

COMMENT ON TABLE regla_martin_condicion IS
    'El CHECK obliga a que `sin_fuente` traiga la frase textual: es lo que la '
    'convierte en backlog de datos a conseguir en vez de en un campo vacío. '
    'Medido: de 458 estaciones hidrométricas activas, 366 NO tienen umbral '
    'oficial publicado y 307 de ésas están a <=15 km de una ruta. El umbral que '
    'da Martín es justamente el que ningún organismo publica.';

-- ---------------------------------------------------------------------------
-- Logging: cada consulta es elicitación gratis
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS consulta_log (
    id            bigserial PRIMARY KEY,
    usuario       text NOT NULL DEFAULT 'martin',
    ocurrido_en   timestamptz NOT NULL DEFAULT now(),
    texto_original text,
    audio_url     text,
    herramientas_llamadas jsonb,
    capas_resultantes     jsonb,
    -- NULL = consultó el ahora. Con valor = usó la máquina del tiempo.
    instante_consultado   timestamptz,
    latencia_ms   integer,
    -- La señal más tentadora y la más sucia: se queda mirando porque le
    -- interesa, o porque lo llamaron por teléfono. Ordena candidatos, NUNCA
    -- decide sola.
    segundos_en_pantalla  integer
);
CREATE INDEX IF NOT EXISTS ix_consulta_log_ts ON consulta_log (ocurrido_en DESC);

CREATE TABLE IF NOT EXISTS correccion_log (
    id            bigserial PRIMARY KEY,
    usuario       text NOT NULL DEFAULT 'martin',
    ocurrido_en   timestamptz NOT NULL DEFAULT now(),
    -- 1_resolucion | 2_fuente | 3_dato | 4_regla. Los tipos 1-3 se aplican en el
    -- acto y sin confirmar; el 4 SIEMPRE exige confirmación explícita.
    tipo          text NOT NULL,
    contexto      jsonb,
    texto_correccion text,
    audio_url     text,
    accion_aplicada  jsonb,
    entidad_afectada text,
    entidad_id       bigint
);
CREATE INDEX IF NOT EXISTS ix_correccion_log_ts ON correccion_log (ocurrido_en DESC);

COMMIT;
