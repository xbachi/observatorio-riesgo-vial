-- Grilla de clima: dejar de muestrear la traza de 3 corredores y muestrear LA RED.
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA MEDIDO
-- ---------------------------------------------------------------------------
-- La fuente `clima` muestreaba `puntos_de_muestreo(traza, cada_km=50)` sobre la
-- traza de `corredores.yaml`: 53 puntos, TODOS dentro de los 3 corredores
-- originales (Rosario-Cordoba, Rosario-Bahia Blanca, accesos AMBA). El MVP ya
-- es nacional: el 80 % de lo que se ingiere cae fuera de esos corredores y solo
-- 1.735 de 20.345 tramos de `red_vial` (8,5 %) tenian un punto de clima a menos
-- de 30 km (`radio_weather_m` del motor de probabilidad).
--
-- Consecuencia verificada: las señales `clima_lluvia` y `clima_rafaga` NUNCA
-- aportaron nada. El maximo historico de `precipitacion_mm` en toda la tabla
-- era 2,2 mm contra un umbral de 15, y la rafaga maxima 40 km/h contra 60. Eso
-- no dice que no llueva en Argentina: dice que no estabamos mirando. No es un
-- umbral mal puesto, es un muestreo mal puesto.
--
-- ---------------------------------------------------------------------------
-- LA DECISION: grilla geografica anclada, restringida a la red
-- ---------------------------------------------------------------------------
-- `celdas_clima` es una grilla regular de PASO GRADOS anclada al (0,0) del
-- sistema de coordenadas, de la que solo se materializan las celdas por las que
-- pasa al menos un tramo de `red_vial`. Cada celda se muestrea en su CENTRO.
--
-- PASO = 0,35 grados. Es LA decision de esta tabla y la mas cara de cambiar
-- (ver mas abajo). Por que 0,35:
--   * El motor busca clima a <= 30 km del tramo (`radio_weather_m`). La peor
--     distancia posible entre un punto de la red y el centro de SU celda es la
--     media diagonal de la celda (`core.geo.media_diagonal_celda_km`):
--     sqrt((paso*111,19/2)^2 + (paso*111,19*cos(lat)/2)^2). A 0,35 grados da
--     26,6 km en el extremo NORTE de la red (lat -21,86, donde el grado de
--     longitud es mas largo) y 22,5 km en Tierra del Fuego. 26,6 < 30 ⇒
--     cobertura GARANTIZADA por geometria, no por suerte: cada tramo de la red
--     tiene su punto de clima. Medido despues de construirla: la peor distancia
--     real tramo-celda es 24,5 km y el promedio 11,4 km.
--   * A 0,40 grados la media diagonal en el norte da 30,4 km y se pasa del
--     radio: la cobertura deja de estar garantizada justo donde la red es mas
--     rala. 0,35 es el paso mas GRUESO (= mas barato en llamadas) que todavia
--     entra en el radio de 30 km en toda la Argentina continental.
--   * Da 2.145 celdas sobre la red (contra 3.778 a 0,25 y 14.054 a 0,10). Con
--     el tope del plan gratuito de Open-Meteo (10.000 llamadas/dia, y cada
--     coordenada de una consulta multi-punto cuenta como una llamada) 2.145
--     celdas x 3 corridas/dia = 6.435 llamadas/dia, el 64 % del tope. A 0,25
--     serian 11.334/dia: no entra.
--   * Es mas gruesa que la resolucion nativa de los modelos que sirve
--     Open-Meteo para Argentina (ECMWF IFS 0,25 grados, GFS 0,11): muestrear
--     mas fino no traeria informacion nueva, traeria interpolacion.
--
-- ESTABILIDAD (la razon de ser de la tabla). Los bordes de la grilla NO
-- dependen de los datos: la celda de un punto es
-- (floor(lat/paso), floor(lon/paso)), anclada al origen, con el mismo criterio
-- con que `red_vial` se anclo al km 0 de cada ruta. Si mañana se carga mas red,
-- las celdas existentes no se mueven: solo aparecen celdas nuevas. Eso importa
-- porque la clave de `weather_samples` es la POSICION (`lat_r`, `lon_r`): un
-- cambio de paso mueve todos los centros y parte la serie historica del clima
-- en dos mitades que no se pueden empalmar.
--
-- ⚠️ NO CAMBIAR `paso` SIN MIGRAR. La regla esta puesta en la base, no en un
-- comentario: `refrescar_grilla_clima()` aborta si encuentra celdas con otro
-- paso, y `weather_samples.celda_id` referencia `celdas_clima` con
-- ON DELETE RESTRICT, asi que borrar la grilla vieja falla mientras exista una
-- sola muestra que la use. Migrar de verdad significa decidir que se hace con
-- la serie vieja (se reproyecta al centro nuevo o se archiva), no borrarla.
--
-- ---------------------------------------------------------------------------
-- `tramo_celda_clima`: el mapeo tramo -> celda, materializado
-- ---------------------------------------------------------------------------
-- No es optimizacion prematura. `probabilidad._leer_clima_por_tramo` resolvia
-- el vecino mas cercano con un `DISTINCT ON` + `ST_DWithin` sobre TODA la red,
-- una vez POR VENTANA y POR CORRIDA: 20.345 tramos x 5 ventanas
-- (`ventanas_horas: [6,12,24,72,168]`) x 48 corridas/dia. Medido sobre esta
-- misma base, una sola pasada de ese cruce tardaba ~2 minutos.
--
-- El mapeo es cuasi-estatico: la red cambia cuando se corre `red-vial cargar`,
-- la grilla cuando aparece red en una celda nueva. Se calcula una vez y el
-- motor pasa a leer un indice. Se guarda `metros` (distancia real tramo-centro)
-- SIN filtrar por radio a proposito: el radio (`radio_weather_m`) es
-- configuracion viva del motor y tiene que poder cambiar sin recalcular nada.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS celdas_clima (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- indices de la grilla anclada al origen: i = floor(lat/paso), j = floor(lon/paso)
    i         integer NOT NULL,
    j         integer NOT NULL,
    paso      numeric(5,4) NOT NULL,
    -- centro de la celda: es el punto que se le pide a Open-Meteo y el que
    -- forma la clave (lat_r, lon_r) de weather_samples
    lat       double precision NOT NULL,
    lon       double precision NOT NULL,
    lat_r     numeric(7,4) GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    lon_r     numeric(7,4) GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED,
    geom      geography(POINT, 4326) NOT NULL,
    -- false cuando la celda dejo de tener red (recarga de red_vial): se
    -- conserva la fila para no romper el historico, pero no se muestrea mas.
    vigente   boolean NOT NULL DEFAULT true,
    tramos_cercanos integer NOT NULL DEFAULT 0,
    creada_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT celdas_clima_unica UNIQUE (i, j, paso),
    CONSTRAINT celdas_clima_paso_positivo CHECK (paso > 0)
);

COMMENT ON TABLE celdas_clima IS
    'Grilla geografica anclada al origen (paso en grados), restringida a las '
    'celdas por las que pasa red_vial. Cada celda se muestrea en su centro. '
    'El paso NO se cambia sin migrar: mueve los centros y parte la serie de '
    'weather_samples. Ver db/migrations/040_grilla_clima.sql.';
COMMENT ON COLUMN celdas_clima.vigente IS
    'false = la celda ya no contiene red; se conserva por el historico pero no se muestrea.';
COMMENT ON COLUMN celdas_clima.tramos_cercanos IS
    'Cuantos tramos de red_vial tienen a esta celda como la mas cercana (diagnostico).';

CREATE INDEX IF NOT EXISTS ix_celdas_clima_geom ON celdas_clima USING gist (geom);
-- La posicion redondeada es la que empalma con weather_samples(lat_r, lon_r):
-- dos celdas distintas no pueden compartirla o se mezclarian dos series.
CREATE UNIQUE INDEX IF NOT EXISTS ix_celdas_clima_pos ON celdas_clima (lat_r, lon_r);


CREATE TABLE IF NOT EXISTS tramo_celda_clima (
    tramo_id     bigint PRIMARY KEY REFERENCES red_vial(id) ON DELETE CASCADE,
    celda_id     bigint NOT NULL REFERENCES celdas_clima(id) ON DELETE CASCADE,
    metros       double precision NOT NULL,
    calculado_en timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE tramo_celda_clima IS
    'Celda de clima mas cercana a cada tramo de red_vial, materializada. '
    'La recalcula refrescar_grilla_clima(). `metros` se guarda sin filtrar por '
    'radio: el radio es configuracion del motor (radio_weather_m).';

CREATE INDEX IF NOT EXISTS ix_tramo_celda_clima_celda ON tramo_celda_clima (celda_id);


-- ---------------------------------------------------------------------------
-- weather_samples: la muestra pasa a colgar de una celda, no de un corredor
-- ---------------------------------------------------------------------------
-- `corredor` y `punto_idx` quedan para las filas viejas (las 53 posiciones
-- sobre la traza) y pasan a ser opcionales: una celda de la grilla no pertenece
-- a ningun corredor y su `punto_idx` dentro del lote no significa nada estable.
-- La identidad de la fila NO cambia: sigue siendo
-- (lat_r, lon_r, medido_en, emitido_en). `celda_id` es la denormalizacion que
-- le permite al motor unir por entero en vez de por un par de numeric.
ALTER TABLE weather_samples ALTER COLUMN corredor  DROP NOT NULL;
ALTER TABLE weather_samples ALTER COLUMN punto_idx DROP NOT NULL;
ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS celda_id bigint
        REFERENCES celdas_clima(id) ON DELETE RESTRICT;

COMMENT ON COLUMN weather_samples.celda_id IS
    'Celda de la grilla muestreada. NULL en las filas anteriores a la '
    'migracion 040 (muestreo por traza de corredor).';

-- El motor lee "todas las muestras de estas celdas en esta ventana, quedandose
-- con la emision mas reciente de cada hora": ese es exactamente el orden del
-- indice.
CREATE INDEX IF NOT EXISTS ix_weather_samples_celda_hora
    ON weather_samples (celda_id, medido_en, emitido_en DESC);

-- `ix_weather_samples_punto_hora` (lat_r, lon_r, medido_en) es REDUNDANTE: la
-- constraint unica `weather_samples_posicion_hora_emision_key` indexa
-- (lat_r, lon_r, medido_en, emitido_en), o sea las mismas columnas con una mas
-- al final, y sirve para cualquier consulta que use el prefijo -- incluido el
-- self-join de pronostico contra observacion documentado en FUENTE.md
-- (verificado con EXPLAIN: al borrarlo el plan pasa a la constraint unica, con
-- el mismo Index Cond). Existia desde la migracion 015, cuando todavia no habia
-- `emitido_en` en la clave y por lo tanto no habia indice que lo cubriera.
--
-- Se borra ACA y no antes porque recien ahora importa: pesa 74 bytes por fila y
-- con el horizonte de 48 h la tabla pasa a crecer ~367.000 filas por dia. Son
-- ~4 GB de indice que no aporta un solo plan.
DROP INDEX IF EXISTS ix_weather_samples_punto_hora;


-- ---------------------------------------------------------------------------
-- refrescar_grilla_clima(): (re)construye la grilla y el mapeo
-- ---------------------------------------------------------------------------
-- Idempotente. Solo INSERTA celdas: nunca borra, para no invalidar el historico
-- ni el FK de weather_samples. Las celdas que se quedaron sin red se marcan
-- `vigente = false`.
--
-- La densificacion (`ST_Segmentize` a paso/4) es para no saltearse celdas: los
-- tramos de red_vial miden 10 km y una celda de 0,35 grados mide ~39 x 36 km,
-- asi que en la practica alcanzarian los vertices reales, pero un tramo largo y
-- recto (red provincial sin mojones) podria cruzar una celda sin dejar vertice.
CREATE OR REPLACE FUNCTION refrescar_grilla_clima(p_paso numeric DEFAULT 0.35)
RETURNS TABLE (celdas_nuevas bigint, celdas_vigentes bigint, tramos_mapeados bigint)
LANGUAGE plpgsql AS $$
DECLARE
    v_otro numeric;
    v_nuevas bigint;
BEGIN
    SELECT min(paso) INTO v_otro FROM celdas_clima WHERE paso <> p_paso;
    IF v_otro IS NOT NULL THEN
        RAISE EXCEPTION
            'celdas_clima ya tiene celdas con paso %, y se pidio %. Cambiar el '
            'paso mueve todos los centros y parte la serie historica de '
            'weather_samples. Ver db/migrations/040_grilla_clima.sql.',
            v_otro, p_paso;
    END IF;

    CREATE TEMP TABLE _ij_red ON COMMIT DROP AS
    WITH vertices AS (
        SELECT (ST_DumpPoints(ST_Segmentize(geom::geometry, (p_paso / 4)::float8))).geom AS g
          FROM red_vial
         WHERE geom IS NOT NULL
    )
    -- El redondeo a 9 decimales antes del floor es el mismo que hace
    -- `core.geo.celda_de_punto`: en punto flotante -58.45/0.35 da
    -- -167.00000000000003 y un punto justo sobre el borde caeria en la celda de
    -- al lado. Sin esto, Python y la base no coincidirian celda por celda.
    SELECT DISTINCT
           floor(round((ST_Y(g) / p_paso::float8)::numeric, 9))::int AS i,
           floor(round((ST_X(g) / p_paso::float8)::numeric, 9))::int AS j
      FROM vertices;

    WITH nuevas AS (
        INSERT INTO celdas_clima (i, j, paso, lat, lon, geom)
        SELECT r.i, r.j, p_paso, c.lat, c.lon,
               ST_SetSRID(ST_MakePoint(c.lon, c.lat), 4326)::geography
          FROM _ij_red r
          CROSS JOIN LATERAL (
              SELECT round(((r.i + 0.5) * p_paso)::numeric, 4)::float8 AS lat,
                     round(((r.j + 0.5) * p_paso)::numeric, 4)::float8 AS lon
          ) c
        ON CONFLICT (i, j, paso) DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO v_nuevas FROM nuevas;

    UPDATE celdas_clima c
       SET vigente = EXISTS (SELECT 1 FROM _ij_red r WHERE r.i = c.i AND r.j = c.j);

    -- Mapeo tramo -> celda mas cercana. KNN sobre el indice GiST de
    -- celdas_clima: una busqueda por tramo, no un producto cartesiano.
    --
    -- Se piden 4 candidatas y recien despues se ordena por `ST_Distance`. El
    -- operador `<->` de geography ordena por distancia sobre la ESFERA y
    -- `ST_Distance` mide sobre el ELIPSOIDE: cuando un tramo corre justo entre
    -- dos celdas (diferencias de ~10 m sobre 15 km) las dos medidas eligen
    -- celdas distintas, y el mapeo materializado dejaria de coincidir con lo
    -- que devolvia la consulta en vivo. Con el reordenamiento exacto coinciden
    -- tramo por tramo. 4 candidatas alcanzan: son las celdas del entorno
    -- inmediato y el empate nunca involucra mas de dos.
    DELETE FROM tramo_celda_clima;
    INSERT INTO tramo_celda_clima (tramo_id, celda_id, metros)
    SELECT r.id, c.id, c.metros
      FROM red_vial r
      CROSS JOIN LATERAL (
          SELECT cerca.id, ST_Distance(r.geom, cerca.geom) AS metros
            FROM (
                SELECT cc.id, cc.geom
                  FROM celdas_clima cc
                 WHERE cc.vigente
                 ORDER BY cc.geom <-> r.geom
                 LIMIT 4
            ) cerca
           ORDER BY 2
           LIMIT 1
      ) c
     WHERE r.geom IS NOT NULL;

    UPDATE celdas_clima c
       SET tramos_cercanos = COALESCE(
               (SELECT count(*) FROM tramo_celda_clima t WHERE t.celda_id = c.id), 0);

    RETURN QUERY
    SELECT v_nuevas,
           (SELECT count(*) FROM celdas_clima WHERE vigente),
           (SELECT count(*) FROM tramo_celda_clima);
END;
$$;

COMMENT ON FUNCTION refrescar_grilla_clima(numeric) IS
    'Reconstruye celdas_clima (solo inserta) y tramo_celda_clima. Idempotente. '
    'Aborta si la grilla existente usa otro paso.';


-- ---------------------------------------------------------------------------
-- La fuente deja de iterar corredores y baja la frecuencia
-- ---------------------------------------------------------------------------
-- 2.145 celdas x 3 corridas/dia = 6.435 llamadas/dia (64 % del tope gratuito de
-- 10.000/dia). A la frecuencia vieja (180 min, 8 corridas/dia) serian
-- 17.160/dia y la fuente se cortaria sola. El hueco de 8 h entre corridas lo
-- cubre `past_hours=9`: la serie horaria observada sigue completa.
UPDATE sources
   SET frecuencia_minutos = 480,
       corredores = '{}',
       notas = 'Grilla de 0,35 grados anclada al origen, restringida a las celdas '
               'con red (celdas_clima). ~2.145 puntos por corrida en lotes de 200. '
               'Ver ingest/sources/clima/FUENTE.md y db/migrations/040_grilla_clima.sql.'
 WHERE clave = 'clima';
