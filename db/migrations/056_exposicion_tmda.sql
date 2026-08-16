-- 056_exposicion_tmda.sql
--
-- LA SEGUNDA MITAD DE LA DOCTRINA DE LA OMM: Riesgo = Amenaza x Exposicion x
-- Vulnerabilidad (WMO-No. 1150). Hasta hoy el motor calculaba SOLO la amenaza.
--
-- ===========================================================================
-- ⛔ LO QUE ESTA MIGRACION *NO* HACE, Y ES LO MAS IMPORTANTE DE TODO EL ARCHIVO
-- ===========================================================================
-- **No toca `amenazas.probabilidad`.** Esa columna significa
-- *P(tramo no transitable)* y es la UNICA magnitud del sistema que algun dia se
-- puede verificar contra la realidad: el catalogo `impactos` (migracion 043)
-- existe para eso y para nada mas. Si se le multiplicara el transito medio
-- diario, dejaria de significar eso —un tramo con probabilidad 0,9 y poco
-- transito y otro con 0,3 y mucho darian el mismo numero— y **el backtest se
-- volveria imposible para siempre**, porque el historico ya escrito quedaria
-- mezclando dos magnitudes distintas sin forma de separarlas despues.
--
-- Entonces:
--   * `probabilidad` se calcula igual que antes y `estado`
--     (INFO/WATCH/WARNING/CRITICAL) sigue derivando SOLO de ella;
--   * la exposicion, la vulnerabilidad y el riesgo van en COLUMNAS NUEVAS;
--   * el ORDEN de la lista de amenazas sale del riesgo, el ESTADO sale de la
--     probabilidad. Son dos preguntas distintas: "¿que tan probable es que esto
--     se corte?" y "¿cuanto me importa que se corte esto?".
--
-- ===========================================================================
-- LA TRAMPA DEL MODELO MULTIPLICATIVO
-- ===========================================================================
-- Exposicion CERO convierte cualquier riesgo en cero. "No sabemos cuanto pasa
-- por aca" NO es "no pasa nadie". Por eso `red_vial.exposicion` y
-- `amenazas.exposicion` / `amenazas.riesgo` son NULLABLE **sin default**: un
-- tramo sin TMDA queda con riesgo NULL, se ordena por probabilidad y la
-- pantalla lo dice. Un `DEFAULT 0` en cualquiera de esas columnas seria un bug
-- silencioso que mandaria al fondo del ranking a los 16.727 tramos
-- provinciales.
--
-- ===========================================================================
-- POR QUE EL TMDA ES UN ATRIBUTO DE `red_vial` Y NO UNA FUENTE
-- ===========================================================================
-- Mismo criterio que `mojones_km` y que `puentes_limitados`: es dato ESTATICO
-- (un promedio anual publicado una vez por año), no un hecho con vigencia. No
-- genera `observations` ni `events`, no tiene corrida periodica y no entra al
-- pipeline. Se carga con un modulo invocable
-- (`python -m sources.red_vial.tmda`, ver `sources/red_vial/TMDA.md`).

-- ---------------------------------------------------------------------------
-- 1. EL DATO CRUDO: una fila por seccion/estacion de conteo publicada
-- ---------------------------------------------------------------------------
-- Se guarda tal cual viene, ANTES de mapearlo a tramos, por la misma razon por
-- la que existe `raw_documents`: si mañana cambia el criterio de mapeo
-- (`km_oficial`, tolerancias, promedio vs. maximo) hay que poder rehacerlo sin
-- volver a bajar nada, y hay que poder auditar de que fila salio el numero de
-- un tramo.
CREATE TABLE IF NOT EXISTS tmda_secciones (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente       text    NOT NULL,
    anio         integer NOT NULL,
    ruta         text    NOT NULL,
    provincia    text,
    -- Progresivas OFICIALES de DNV, las mismas que usa `mojones_km`. La seccion
    -- publicada puede ser mas larga que los 10 km de un tramo (tipicamente va
    -- de una interseccion a la siguiente).
    km_desde     numeric NOT NULL,
    km_hasta     numeric NOT NULL,
    -- Tránsito medio diario anual, vehiculos/dia en ambos sentidos.
    tmda         integer NOT NULL CHECK (tmda >= 0),
    seccion      text,
    detalle      jsonb   NOT NULL DEFAULT '{}'::jsonb,
    cargado_en   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tmda_secciones_km_ordenados CHECK (km_hasta >= km_desde),
    CONSTRAINT tmda_secciones_unica UNIQUE (fuente, anio, ruta, km_desde, km_hasta)
);

CREATE INDEX IF NOT EXISTS ix_tmda_secciones_ruta_km
    ON tmda_secciones (ruta, km_desde, km_hasta);

COMMENT ON TABLE tmda_secciones IS
    'TMDA por seccion de la red vial nacional, tal como lo publica el organismo. '
    'Dato estatico anual: no es una fuente del pipeline y no genera events.';

-- ---------------------------------------------------------------------------
-- 2. EL ATRIBUTO PERMANENTE DEL TRAMO
-- ---------------------------------------------------------------------------
-- `exposicion` es el PERCENTIL (`cume_dist`) del TMDA del tramo dentro de la
-- distribucion de los tramos que tienen dato. No se divide por un maximo
-- arbitrario: la distribucion del TMDA es de cola larguisima (el acceso a un
-- area metropolitana tiene dos ordenes de magnitud mas que una ruta de la Puna)
-- y dividir por el maximo dejaria al 95 % de la red bajo 0,05, con el orden
-- decidido por tres tramos.
--
-- `cume_dist` y no `percent_rank`: `percent_rank` le da exactamente 0 al tramo
-- de menor transito y eso volveria a meter el cero multiplicativo por la
-- ventana. `cume_dist` esta en (0, 1].
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS tmda          integer;
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS tmda_anio     integer;
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS tmda_fuente   text;
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS tmda_estacion text;
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS exposicion    numeric(5, 4);

DO $$ BEGIN
    ALTER TABLE red_vial ADD CONSTRAINT red_vial_exposicion_rango
        CHECK (exposicion IS NULL OR (exposicion > 0 AND exposicion <= 1));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    ALTER TABLE red_vial ADD CONSTRAINT red_vial_tmda_no_negativo
        CHECK (tmda IS NULL OR tmda >= 0);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE INDEX IF NOT EXISTS ix_red_vial_exposicion
    ON red_vial (exposicion DESC) WHERE exposicion IS NOT NULL;

COMMENT ON COLUMN red_vial.tmda IS
    'Transito medio diario anual (veh/dia) de la seccion que contiene al tramo. '
    'NULL = no hay estacion de conteo publicada para este tramo, NO cero.';
COMMENT ON COLUMN red_vial.exposicion IS
    'Percentil (cume_dist) del TMDA del tramo en la distribucion nacional de los '
    'tramos CON dato. En (0, 1]. NULL = exposicion desconocida, nunca 0.';

-- ---------------------------------------------------------------------------
-- 3. LAS TRES COLUMNAS NUEVAS DE `amenazas`
-- ---------------------------------------------------------------------------
-- Se copia la exposicion a cada fila de `amenazas` en vez de leerla siempre por
-- JOIN contra `red_vial`, y no es desnormalizacion por comodidad: `amenazas` es
-- la SERIE DE PREDICCIONES y es el insumo del backtest. Si el TMDA se recarga
-- el año que viene con otros numeros, una fila de 2026 tiene que seguir
-- diciendo con que exposicion se la priorizo ese dia. Un JOIN contra el valor
-- de hoy reescribiria el pasado.
ALTER TABLE amenazas ADD COLUMN IF NOT EXISTS exposicion     numeric(5, 4);
ALTER TABLE amenazas ADD COLUMN IF NOT EXISTS vulnerabilidad numeric(4, 3);
ALTER TABLE amenazas ADD COLUMN IF NOT EXISTS riesgo         numeric(5, 4);
ALTER TABLE amenazas ADD COLUMN IF NOT EXISTS riesgo_detalle jsonb NOT NULL DEFAULT '{}'::jsonb;

DO $$ BEGIN
    -- El riesgo existe SI Y SOLO SI existe la exposicion. Es la invariante que
    -- impide que alguien "complete" un riesgo con exposicion desconocida.
    ALTER TABLE amenazas ADD CONSTRAINT amenazas_riesgo_con_exposicion
        CHECK ((riesgo IS NULL) = (exposicion IS NULL));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    ALTER TABLE amenazas ADD CONSTRAINT amenazas_exposicion_rango
        CHECK (exposicion IS NULL OR (exposicion > 0 AND exposicion <= 1));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    -- La vulnerabilidad arranca en 1,00 ("no sabemos nada malo de este tramo")
    -- y solo puede subir. No hay dato que haga a un tramo MENOS vulnerable.
    ALTER TABLE amenazas ADD CONSTRAINT amenazas_vulnerabilidad_desde_la_base
        CHECK (vulnerabilidad IS NULL OR vulnerabilidad >= 1);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN amenazas.exposicion IS
    'Percentil de transito del tramo al momento del calculo. NULL = desconocida.';
COMMENT ON COLUMN amenazas.vulnerabilidad IS
    'Factor >= 1 por fragilidad del tramo (puente limitado, tasa base de crecida). '
    '1,00 = base, o sea "no sabemos nada malo de este tramo".';
COMMENT ON COLUMN amenazas.riesgo IS
    'probabilidad x exposicion x vulnerabilidad. Ordena la lista; NO define el '
    'estado, que sigue saliendo solo de la probabilidad. NULL sin exposicion.';

-- El ranking por riesgo de la ventana vigente es la consulta del tablero.
CREATE INDEX IF NOT EXISTS ix_amenazas_riesgo
    ON amenazas (ventana_horas, riesgo DESC) WHERE riesgo IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 4. LA VISTA VIGENTE TIENE QUE VER LAS COLUMNAS NUEVAS
-- ---------------------------------------------------------------------------
-- `amenazas_vigentes` se definio con `SELECT a.*` (migracion 030), pero una
-- vista congela la lista de columnas en el momento de crearse: sin este
-- `CREATE OR REPLACE` el tablero seguiria sin ver `riesgo`. Se puede reemplazar
-- porque las columnas nuevas quedan AL FINAL de la lista, que es la unica
-- ampliacion que Postgres permite sobre una vista existente.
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

-- ---------------------------------------------------------------------------
-- 5. `cobertura_red.tiene_tmda` DEJA DE SER UNA CONSTANTE
-- ---------------------------------------------------------------------------
-- La migracion 039 dejo `false as tiene_tmda` a proposito, con el comentario
-- "cuando entre la fuente, esta columna deja de ser constante y la celda cambia
-- sola". Es hoy. **Se cambian SOLO esas dos apariciones de `false`** (la
-- columna y el sumando de `capas_presentes`, que sumaba `false::int` y por eso
-- la quinta capa nunca contaba); el resto es la definicion de la 039 palabra
-- por palabra, para que este archivo no se convierta en una segunda version de
-- la vista que diverja de la original.
CREATE OR REPLACE VIEW cobertura_red AS
with puntos_clima as (
    select distinct
           st_setsrid(st_makepoint(lon_r::float8, lat_r::float8), 4326)::geography as geom
      from weather_samples
     where lat_r is not null and lon_r is not null
),
con_clima as (
    select distinct rv.id
      from red_vial rv
      join puntos_clima p on st_dwithin(rv.geom, p.geom, 30000)
     where rv.geom is not null
),
con_mojon as (
    select distinct rv.id
      from red_vial rv
      join mojones_km m
        on m.ruta = rv.ruta
       and m.km >= rv.km_desde
       and m.km <= rv.km_hasta
),
con_evento as (
    select rv.id, count(distinct e.id) as eventos
      from red_vial rv
      join events e
        on e.geom is not null
       and st_dwithin(rv.geom, e.geom, 2000)
     where rv.geom is not null
     group by rv.id
),
con_amenaza as (
    select a.tramo_id,
           count(*)                                          as amenazas,
           max(a.calculado_en)                               as ultima_amenaza,
           count(*) filter (where a.estado <> 'INFO')        as amenazas_no_info
      from amenazas a
     group by a.tramo_id
),
con_senal as (
    select distinct a.tramo_id
      from amenazas a
      join amenaza_evidencia ae on ae.amenaza_id = a.id
)
select
    rv.id                                   as tramo_id,
    rv.ruta,
    rv.km_desde,
    rv.km_hasta,
    rv.jurisdiccion,
    rv.provincia,
    rv.origen,
    rv.geom is not null                     as tiene_geom,
    rv.km_oficial,
    cm.id is not null                       as tiene_mojones,
    cc.id is not null                       as tiene_clima,
    -- Ahora si: TMDA cargado (migracion 056). Un false aca significa "no hay
    -- estacion de conteo publicada que cubra este tramo", no "no pasa nadie".
    rv.tmda is not null                     as tiene_tmda,
    coalesce(ce.eventos, 0)                 as eventos_cerca,
    coalesce(ca.amenazas, 0)                as amenazas_calculadas,
    coalesce(ca.amenazas_no_info, 0)        as amenazas_no_info,
    ca.ultima_amenaza,
    cs.tramo_id is not null                 as tuvo_senal,
    (
        (rv.geom is not null)::int
      + (cm.id is not null)::int
      + (cc.id is not null)::int
      + (rv.tmda is not null)::int
      + (cs.tramo_id is not null)::int
    )                                       as capas_presentes
from red_vial rv
left join con_clima   cc on cc.id = rv.id
left join con_mojon   cm on cm.id = rv.id
left join con_evento  ce on ce.id = rv.id
left join con_amenaza ca on ca.tramo_id = rv.id
left join con_senal   cs on cs.tramo_id = rv.id;

comment on view cobertura_red is
    'Una fila por tramo de red_vial con que capas de datos lo cubren '
    '(geometria, mojones, clima a <30 km, TMDA, senal historica). Responde '
    '"sobre que parte de la red no sabemos nada".';
