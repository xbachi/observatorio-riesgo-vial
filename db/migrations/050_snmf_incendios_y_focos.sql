-- 050_snmf_incendios_y_focos.sql
--
-- Fuego: la señal que le faltaba entera al observatorio.
--
-- ---------------------------------------------------------------------------
-- POR QUE
-- ---------------------------------------------------------------------------
-- Medido sobre el registro de eventos del sistema nacional de emergencias
-- (capa `eventos_siname` del portal del Ministerio de Seguridad, 6.492 filas):
--
--     4.947  Incendio                (76 %)
--       549  Tormentas Severas
--       182  Inundacion
--       109  Evento de Transporte
--
-- Tres de cada cuatro emergencias que el Estado registra son incendios, y hoy
-- el observatorio no tiene NINGUNA señal de fuego. Es el hueco tematico mas
-- grande que queda.
--
-- ---------------------------------------------------------------------------
-- DOS COSAS DISTINTAS, DOS TRATAMIENTOS DISTINTOS
-- ---------------------------------------------------------------------------
-- 1. `snmf` — INCENDIO REPORTADO. Alguien del sistema federal de manejo del
--    fuego cargo un incendio con nombre, provincia, coordenada y fecha de
--    inicio. Es un HECHO reportado por una fuente oficial: va por el pipeline
--    normal (`observations` -> `events`), con sus ejes temporales.
--
-- 2. `focos_viirs` — FOCO DE CALOR. Un pixel de 375 m que un radiometro vio
--    caliente. NO es un hecho reportado por nadie: es una MEDICION, igual que
--    `weather_samples` o `niveles_rio`. Va a su propia tabla (`focos_calor`) y
--    **no genera ni una sola `observation`**.
--
--    La regla ya estaba decidida antes de esta migracion y no cambia: *un foco
--    de calor no emite evento hasta que la visibilidad observada lo confirme*.
--    La confirmacion existe desde la migracion 042: `tiepre` publica el estado
--    del tiempo de 121 estaciones de superficie y su campo de texto trae
--    literalmente `humo` y `polvo en suspension`, que es el mecanismo fisico
--    por el que un incendio corta una ruta. Convertir un foco en evento sin esa
--    confirmacion seria inventar un hecho que nadie reporto.
--
-- ---------------------------------------------------------------------------
-- POR QUE EL FOCO SE FILTRA POR CERCANIA A LA RED VIAL
-- ---------------------------------------------------------------------------
-- Medido el 2026-08-16 sobre las ultimas 24 h del servicio publico de VIIRS,
-- recortado al bbox de Argentina (804 focos):
--
--     <=  1 km de red_vial:  23
--     <=  2 km:              49
--     <=  5 km:              75
--     <= 10 km:              95
--     <= 20 km:             139
--     <= 30 km:             172
--     <= 50 km:             203
--
-- O sea que el 83 % de lo que cae en el bbox esta a mas de 20 km de cualquier
-- traza de `red_vial` (y buena parte ni siquiera esta en Argentina: el bbox
-- toma pedazos de Brasil, Paraguay, Bolivia y Chile). Guardarlo seria pagar
-- disco por monte que no le importa a nadie que maneja un camion. El radio se
-- configura en `ingest/config/focos_calor.yaml`; el default es 20 km, no 5,
-- porque lo que corta la ruta no es el fuego sino el HUMO, y una pluma de humo
-- viaja decenas de kilometros. El corte esta en la ingesta a proposito: filtrar
-- despues obligaria a guardar todo primero.
--
-- Presupuesto de disco, con el default de 20 km: ~140 focos/dia -> ~51.000
-- filas/año -> del orden de 20 MB/año de tabla mas ~8 MB/año de crudos. La
-- fuente esta pensada para vivir en decenas de MB, no en cientos.
--
-- ---------------------------------------------------------------------------
-- POR QUE NO HAY UN `tipo_evento` NUEVO PARA INCENDIO
-- ---------------------------------------------------------------------------
-- Tentacion obvia: `ALTER TYPE tipo_evento ADD VALUE 'incendio'`. No se hace
-- aca, y no es por miedo al ALTER (es aditivo y seguro) sino porque el enum lo
-- leen tambien `web/` (etiquetas y colores del dashboard) y las tablas de
-- incompatibilidad de `ingest/config/confianza.yaml`. Un valor nuevo que nadie
-- mas conoce se dibuja como un hueco en el dashboard y no participa de ninguna
-- regla de contradiccion: seria peor que no tenerlo.
--
-- Un incendio del SNMF entra entonces como `tipo = 'otro'` con `causa` = el
-- subtipo publicado ("Incendio Forestal", "Incendio de Interfase", ...). Es
-- honesto: sabemos que hubo fuego cerca de la red, NO sabemos que efecto tuvo
-- sobre la calzada, y el tipo de evento describe el efecto vial, no el
-- fenomeno. Cuando el motor sepa leer fuego + humo, agregar el enum es un
-- cambio de una linea aca mas su mapeo en `web/`.

-- ---------------------------------------------------------------------------
-- `focos_calor`
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS focos_calor (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Que SERIE es, no que fuente de `sources` la escribio (mismo criterio que
    -- `weather_samples.fuente`, que dice `smn-tiepre` y no `tiepre`).
    fuente        text NOT NULL,
    -- 'N' = Suomi-NPP, 'N20' = NOAA-20, 'N21' = NOAA-21. Los tres pasan por
    -- Argentina y los tres publican en la misma capa: sin este campo dos
    -- pasadas distintas del mismo minuto se pisarian.
    satelite      text,

    -- Momento de la ADQUISICION del pixel (UTC). No es cuando lo bajamos:
    -- eso es `capturado_en`.
    medido_en     timestamptz NOT NULL,

    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    -- Mismo truco que `weather_samples`: la clave natural es la posicion
    -- redondeada, porque el proveedor publica el centro del pixel con mas
    -- decimales de los que significan algo.
    lat_r         numeric(7,4) GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    lon_r         numeric(7,4) GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED,
    geom          geography(Point, 4326) NOT NULL,

    -- Texto crudo del proveedor: 'low' | 'nominal' | 'high'. NO se traduce a
    -- un numero: es una etiqueta de calidad del algoritmo de deteccion, no una
    -- probabilidad, y convertirla a 0,3/0,6/0,9 seria inventar una escala.
    confianza     text,
    frp_mw        double precision,   -- Fire Radiative Power (MW)
    brillo_ti4_k  double precision,   -- temperatura de brillo canal I-4 (K)
    brillo_ti5_k  double precision,   -- temperatura de brillo canal I-5 (K)
    dia_noche     text,               -- 'D' | 'N'
    version       text,               -- coleccion y origen ('2.0NRT', ...)

    -- Tramo mas cercano y su distancia. Se calcula UNA vez, en la ingesta,
    -- porque es justamente el filtro que decide si la fila se guarda: dejarlo
    -- para la consulta significaria guardar todo el monte del pais.
    tramo_id      bigint REFERENCES red_vial(id) ON DELETE SET NULL,
    distancia_tramo_m double precision NOT NULL,

    capturado_en  timestamptz NOT NULL DEFAULT now(),

    -- Dos corridas seguidas ven la misma pasada del satelite. La clave la
    -- vuelve idempotente sin depender de un id del proveedor (el `OBJECTID`
    -- del servicio se renumera con cada recarga del layer: no sirve de
    -- identidad).
    CONSTRAINT focos_calor_unico UNIQUE (fuente, satelite, medido_en, lat_r, lon_r)
);

COMMENT ON TABLE focos_calor IS
    'Focos de calor satelitales (VIIRS). Es una MEDICION, no un hecho '
    'reportado: no genera observations ni events. Un foco no emite evento '
    'hasta que la visibilidad observada (weather_samples, fuente smn-tiepre) '
    'lo confirme. Solo se guardan los focos cercanos a red_vial: ver el '
    'radio en ingest/config/focos_calor.yaml.';
COMMENT ON COLUMN focos_calor.confianza IS
    'Etiqueta cruda del proveedor (low|nominal|high). No es una probabilidad '
    'y no se traduce a numero.';
COMMENT ON COLUMN focos_calor.distancia_tramo_m IS
    'Distancia al tramo de red_vial mas cercano, en metros. Calculada en la '
    'ingesta porque es el filtro que decide si la fila entra.';

-- "Focos de las ultimas N horas", que es la unica consulta operativa.
CREATE INDEX IF NOT EXISTS ix_focos_calor_medido_en
    ON focos_calor (medido_en DESC);
-- "Focos cerca de este tramo", para el cruce con la visibilidad observada.
CREATE INDEX IF NOT EXISTS ix_focos_calor_tramo_hora
    ON focos_calor (tramo_id, medido_en DESC);
-- Cruce espacial contra estaciones de tiepre / celdas de clima.
CREATE INDEX IF NOT EXISTS ix_focos_calor_geom
    ON focos_calor USING gist (geom);


-- ---------------------------------------------------------------------------
-- Alta de las dos fuentes
-- ---------------------------------------------------------------------------
-- Refleja `db/migrations/010_seed_sources.sql`: en una base nueva las dos
-- quedan sembradas de una y este INSERT no hace nada.
--
-- `snmf` es `oficial` sin discusion: es el sistema federal de manejo del fuego
-- cargando sus propios incendios en el portal del Ministerio de Seguridad.
--
-- `focos_viirs` va tambien como `oficial` (NASA/NOAA), pero la categoria NUNCA
-- se ejercita: la fuente no produce `observations`, asi que `core.confianza`
-- jamas la mira. Se pone el valor mas cercano a la verdad en vez de dejar el
-- campo mintiendo.
--
-- Frecuencias: `snmf` cada 360 min porque su propia latencia de publicacion es
-- de ~19 h (mediana medida sobre los 149 incendios de los ultimos 90 dias):
-- pedirle mas seguido no adelanta nada. `focos_viirs` cada 180 min porque los
-- tres satelites juntos dan del orden de 4-6 pasadas diarias sobre Argentina.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('snmf',
     'SNMF - Incendios reportados (formulario de eventos SINAME)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0',
     '{}', 360, true,
     'Incendios cargados por el sistema federal de manejo del fuego en el '
     'portal del Ministerio de Seguridad (mismo host y mismas credenciales que '
     'rutas_ra). Entra como tipo_evento = otro con causa = el subtipo '
     'publicado: sabemos que hubo fuego, no que efecto tuvo sobre la calzada. '
     'OJO: la capa `eventos_siname`, que es la que se suele encontrar primero, '
     'esta CONGELADA (ultima alta 2025-09-18); la viva es esta. '
     'Ver ingest/sources/snmf/FUENTE.md.'),

    ('focos_viirs',
     'VIIRS - Focos de calor (NASA FIRMS via ArcGIS publico)',
     'api', 'oficial',
     'https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0',
     '{}', 180, true,
     'Sin credencial. Escribe en focos_calor: NO genera observations ni events. '
     'Un foco es una medicion, no un hecho reportado, y no emite evento hasta '
     'que la visibilidad observada (tiepre) lo confirme. Solo se guardan los '
     'focos cercanos a red_vial (radio en ingest/config/focos_calor.yaml): sin '
     'ese filtro el 83 % de lo que cae en el bbox de Argentina es monte a mas '
     'de 20 km de cualquier ruta. Ver ingest/sources/snmf/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
