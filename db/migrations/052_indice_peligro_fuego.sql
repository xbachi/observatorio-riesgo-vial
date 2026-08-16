-- 052_indice_peligro_fuego.sql
--
-- El rol que le faltaba al fuego: el PRONOSTICO.
--
-- ---------------------------------------------------------------------------
-- POR QUE ESTA MIGRACION EXISTE
-- ---------------------------------------------------------------------------
-- El motor de probabilidad (core/probabilidad.py, v3) combina las señales por
-- FENOMENO y por ROL: dentro de un fenomeno toma el maximo y le aplica un
-- factor de corroboracion segun cuantos roles independientes lo sostienen;
-- entre fenomenos usa noisy-OR. Ese diseño existe hace rato y casi nunca se
-- ejecuta, porque el observatorio tiene UN SOLO OJO por fenomeno.
--
-- El fuego es el primer caso donde se pueden tener los tres roles a la vez:
--
--     observacion -> `focos_calor`  (VIIRS, migracion 050)   139 focos
--     reporte     -> `events` de la fuente `snmf`             42 eventos
--     pronostico  -> ESTA TABLA                              360 filas/dia
--
-- ---------------------------------------------------------------------------
-- LA FUENTE
-- ---------------------------------------------------------------------------
-- `Hosted/indices_kriging/FeatureServer/0` del portal del Ministerio de
-- Seguridad. Verificado el 2026-08-16:
--
--   * **Contesta SIN TOKEN.** Es la unica fuente del portal minseg que no
--     depende del permiso institucional, y eso la hace mas robusta que `snmf`
--     o `rutas_ra`: si maniana se cae la credencial, esta sigue.
--   * 360 filas exactas: **90 estaciones x 4 dias** (el dia calculado con
--     observacion mas tres dias de pronostico). No pagina.
--   * `kriggin_date` dice el horizonte de cada fila: `Oficial` (dia calculado
--     con el dato del SMN) y `pronostico+1|+2|+3`.
--
-- NO se ingiere `Hosted/indices_estaciones`, que es el MISMO indice por
-- estacion pero con **1.100.091 filas** de archivo historico. Con el disco de
-- hoy (~2,8 GB libres) eso esta prohibido. Sirve para calibrar los umbrales de
-- clase contra impacto vial el dia que haya disco y verdad de campo; hoy no.
--
-- ---------------------------------------------------------------------------
-- ES UNA MEDICION/PRONOSTICO, NO UN HECHO
-- ---------------------------------------------------------------------------
-- Mismo tratamiento que `weather_samples`, `niveles_rio` y `focos_calor`: tabla
-- propia, **cero `observations` y cero `events`**. Un indice de peligro alto no
-- es un hecho que alguien reporto sobre la calzada: es una condicion. Meterlo
-- en `events` inflaria la tasa base y destruiria la metrica de anticipacion,
-- que es la que define si esto es un negocio.
--
-- ---------------------------------------------------------------------------
-- LA ESCALA ES DEL ORGANISMO, NO NUESTRA
-- ---------------------------------------------------------------------------
-- La capa publica el indice FWI canadiense (`fwi`) y sus cinco componentes
-- (`ffmc`, `dmc`, `dc`, `isi`, `bui`), PERO ademas publica la clase de peligro
-- ya resuelta en `indice_de_peligro` (1..5) y los cuatro cortes de clase de
-- CADA estacion en `umbral_0..umbral_3`. Los cortes son POR ESTACION: un FWI de
-- 12 es clase 2 en Laboulaye (cortes 4,6 / 11,8 / 25,6 / 45,7) y clase 1 en una
-- estacion de umbral mas alto. Un umbral unico nacional habria sido un numero
-- inventado.
--
-- Por eso se guarda `indice_de_peligro` TAL CUAL y el motor lo usa tal cual. Se
-- guardan igual el FWI y los cuatro umbrales, para poder mostrar contra que se
-- midio y para poder recalibrar el dia que haya impacto vial observado.
--
-- ⚠️ VERIFICACION QUE HAY QUE DEJAR ESCRITA: `indice_reproducible`.
-- Sobre las 360 filas del 2026-08-16 la regla `1 + #{umbral_i : fwi >= umbral_i}`
-- reproduce EXACTAMENTE el `indice_de_peligro` publicado en las 312 filas cuyo
-- campo `function` dice `fun1` (78 estaciones, 0 discrepancias). En las 48 filas
-- de `fun2` —12 estaciones patagonicas: NEUQUEN, TRELEW, VIEDMA, CHOELE CHOEL,
-- SAN ANTONIO OESTE, COMODORO RIVADAVIA, PUERTO DESEADO, SAN JULIAN, RIO
-- GALLEGOS, PERITO MORENO, SIERRA COLORADA, LAS LAJAS— NO la reproduce en 32 de
-- 48, y los umbrales publicados son el mismo cuarteto constante [0, 30, 74, 83]
-- para las doce. Casos: NEUQUEN AERO publica **clase 5 con FWI 2,56** y SAN
-- JULIAN **clase 5 con FWI 3,15**; en cualquier estacion `fun1` ese FWI es
-- clase 1.
--
-- No se corrige ni se descarta: la clase la define el organismo y no nosotros.
-- Lo que se hace es CALCULARLO Y GUARDARLO en `indice_reproducible`, para que
-- la evidencia de la amenaza diga si la clase que la sostiene se puede auditar
-- contra los umbrales publicados o hay que creerle a ojos cerrados. Es
-- exactamente el mismo criterio que `base_umbral` en las señales de clima.
--
-- ---------------------------------------------------------------------------
-- SE GUARDAN TODAS LAS EMISIONES
-- ---------------------------------------------------------------------------
-- La clave unica incluye `calculado_en` (el `fecha_calculo` del servicio),
-- igual que `pronostico_caudal` guarda todas sus emisiones: el pronostico de
-- peligro para el jueves emitido el lunes y el emitido el miercoles son dos
-- afirmaciones distintas, y pisarlas hace imposible medir despues si el
-- pronostico acerto. Cuesta 360 filas/dia (~130.000/anio, unos pocos MB): el
-- registro de lo que sabiamos cada dia es mas barato que volver a no tenerlo.
-- El motor lee SIEMPRE la emision mas reciente de cada (estacion, fecha).

CREATE TABLE IF NOT EXISTS indices_peligro_fuego (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Que SERIE es, no que fuente de `sources` la escribio (mismo criterio que
    -- `weather_samples.fuente = 'smn-tiepre'` y `focos_calor.fuente`).
    fuente        text NOT NULL,

    -- Identidad de la estacion. `codigo` es el numero OMM (87534, ...) y es
    -- estable; `id`/`ref`/`objectid` del servicio no lo son.
    codigo        text NOT NULL,
    estacion      text NOT NULL,
    -- Region del SNMF (CENTRO, NEA, NOA, NORTE, PAMPEANA, PATAGONIA). NO es la
    -- region del SMN de `umbrales_smn.yaml`: son dos zonificaciones distintas y
    -- no se mezclan.
    region        text,
    cod_prov      text,
    -- MANUAL = estacion real; FICTICIA = punto que el SNMF agrega para tapar un
    -- hueco de la red (13 de las 90). Se guarda porque una clase de peligro
    -- sostenida por un punto ficticio no es la misma afirmacion que una
    -- sostenida por una estacion que mide.
    tipo_estacion text,

    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    geom          geography(Point, 4326) NOT NULL,

    -- Dia al que se refiere el indice.
    fecha         date NOT NULL,
    -- Instante de validez: el mediodia LOCAL de ese dia (campo `fecha_` del
    -- servicio, 15:00 UTC = 12:00 ART). Es la hora canonica de calculo de los
    -- indices de peligro, y es contra este instante que el motor mide la
    -- antelacion del pronostico.
    valido_en     timestamptz NOT NULL,
    -- Horizonte declarado por el servicio en `kriggin_date`: 0 = `Oficial`
    -- (calculado con observacion), 1..3 = `pronostico+N`.
    dias_antelacion smallint NOT NULL,
    es_pronostico boolean NOT NULL,
    -- `fuente` del servicio: SMN_API | pronostico+N | sin reportes | check.
    -- Dice de donde salio la meteorologia de ESA fila. `sin reportes` significa
    -- que la estacion no reporto y el indice se arrastro.
    origen_dato   text,
    dato_oficial  boolean,

    -- ⭐ LA CLASE DEL ORGANISMO, 1..5. Es lo que usa el motor.
    indice_de_peligro smallint NOT NULL,
    -- Que funcion de clasificacion declara el servicio (`fun1` | `fun2`).
    funcion       text,
    -- Los cuatro cortes de clase de ESTA estacion, tal como los publica la capa.
    umbral_0      double precision,
    umbral_1      double precision,
    umbral_2      double precision,
    umbral_3      double precision,
    -- True si `1 + #{umbral_i : fwi >= umbral_i}` da el `indice_de_peligro`
    -- publicado. Ver la advertencia larga de arriba: hoy es false en 32 de las
    -- 360 filas, todas de las 12 estaciones patagonicas de `fun2`.
    indice_reproducible boolean,

    -- FWI canadiense y sus componentes. Se guardan para poder auditar la clase
    -- y para poder recalibrar cuando haya impacto vial observado.
    fwi           double precision,
    ffmc          double precision,
    dmc           double precision,
    dc            double precision,
    isi           double precision,
    bui           double precision,

    -- Meteorologia con la que se calculo. No reemplaza a `weather_samples`:
    -- es el insumo declarado del indice, no una medicion nuestra.
    temperatura_c    double precision,
    humedad_pct      double precision,
    viento_kmh       double precision,
    precipitacion_mm double precision,
    llovio           boolean,

    -- `fecha_calculo` del servicio: cuando el SNMF corrio el calculo.
    calculado_en  timestamptz,
    capturado_en  timestamptz NOT NULL DEFAULT now(),

    -- Ver "SE GUARDAN TODAS LAS EMISIONES". Sin `calculado_en` en la clave, la
    -- corrida de maniana pisaria el pronostico de hoy para el mismo dia y no
    -- quedaria forma de medir si acerto.
    CONSTRAINT indices_peligro_fuego_unico
        UNIQUE (fuente, codigo, fecha, calculado_en),
    -- La clase es una escala cerrada del organismo. Si algun dia publican un 6,
    -- que la ingesta falle fuerte en vez de meter un valor que el motor no sabe
    -- pesar y que se convertiria en un cero silencioso.
    CONSTRAINT indices_peligro_fuego_clase
        CHECK (indice_de_peligro BETWEEN 1 AND 5),
    CONSTRAINT indices_peligro_fuego_horizonte
        CHECK (dias_antelacion >= 0)
);

COMMENT ON TABLE indices_peligro_fuego IS
    'Indice de peligro de incendio (FWI canadiense) por estacion y dia, del '
    'SNMF via el portal del Ministerio de Seguridad (capa indices_kriging, '
    'SIN TOKEN). Es un PRONOSTICO, no un hecho: no genera observations ni '
    'events. La clase 1..5 la publica el organismo y se usa tal cual; los '
    'cortes de clase son POR ESTACION. Ver ingest/sources/fwi/FUENTE.md.';
COMMENT ON COLUMN indices_peligro_fuego.indice_de_peligro IS
    'Clase de peligro 1..5 publicada por el SNMF. NO se recalcula: los cortes '
    'son por estacion (umbral_0..umbral_3) y el organismo es quien los define.';
COMMENT ON COLUMN indices_peligro_fuego.indice_reproducible IS
    'True si 1 + #(fwi >= umbral_i) reproduce la clase publicada. False en las '
    '12 estaciones patagonicas de `fun2`, que publican el cuarteto constante '
    '[0,30,74,83] y clases que ningun campo publicado explica (NEUQUEN AERO: '
    'clase 5 con FWI 2,56). La clase se usa igual; el flag deja que la '
    'evidencia diga que no se puede auditar.';
COMMENT ON COLUMN indices_peligro_fuego.valido_en IS
    'Mediodia local del dia del indice (campo `fecha_` del servicio). Es el '
    'instante contra el que el motor mide la antelacion del pronostico.';

-- "El indice de estos dias", que es la consulta del motor.
CREATE INDEX IF NOT EXISTS ix_indices_peligro_fuego_fecha
    ON indices_peligro_fuego (fecha, indice_de_peligro DESC);
-- Cruce espacial estacion -> red_vial.
CREATE INDEX IF NOT EXISTS ix_indices_peligro_fuego_geom
    ON indices_peligro_fuego USING gist (geom);
-- "La emision mas reciente de cada estacion para cada dia".
CREATE INDEX IF NOT EXISTS ix_indices_peligro_fuego_emision
    ON indices_peligro_fuego (codigo, fecha, calculado_en DESC);


-- ---------------------------------------------------------------------------
-- El fenomeno `fuego` en la evidencia
-- ---------------------------------------------------------------------------
-- `amenaza_evidencia.fenomeno` es texto libre a proposito (migracion 046): la
-- lista vive en el YAML y no en un enum, para que agregar un fenomeno no exija
-- una migracion. Lo que si hay que actualizar es el COMENTARIO, que es donde
-- alguien que llega a la tabla lee cuales son los valores posibles.
COMMENT ON COLUMN amenaza_evidencia.fenomeno IS
    'De que habla el aporte: lluvia | viento | nieve | visibilidad | crecida | '
    'fuego | bloqueo | conflicto. NULL = no describe ningun fenomeno (tasa '
    'base, cierre confirmado, alertas de temperatura extrema), y esos siguen '
    'combinandose como evidencia independiente. Dentro de un mismo fenomeno el '
    'motor toma el MAXIMO, no noisy-OR: dos señales del mismo fenomeno son la '
    'misma cosa medida dos veces. La lista vive en '
    'ingest/config/reglas_probabilidad.yaml, no en un enum.';


-- ---------------------------------------------------------------------------
-- Alta de la fuente
-- ---------------------------------------------------------------------------
-- Refleja `db/migrations/010_seed_sources.sql`: en una base nueva queda
-- sembrada de una y este INSERT no hace nada.
--
-- `oficial`: es el Servicio Nacional de Manejo del Fuego publicando su propio
-- indice. La categoria no se ejercita nunca (la fuente no produce
-- `observations`, asi que `core.confianza` no la mira), pero se pone el valor
-- verdadero en vez de dejar el campo mintiendo.
--
-- 720 minutos: el servicio recalcula UNA vez por dia (todas las filas del
-- 2026-08-16 tenian `fecha_calculo` de la tarde del 15). Pedirlo cada 12 h
-- alcanza para tomarlo el mismo dia que sale sin martillar el portal por un
-- dato que no se mueve.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('fwi',
     'SNMF - Indice de peligro de incendio (FWI, capa indices_kriging)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/indices_kriging/FeatureServer/0',
     '{}', 720, true,
     'SIN TOKEN: es la unica capa del portal minseg que contesta anonima, y por '
     'eso no se cae si se cae la credencial institucional. 360 filas exactas '
     '(90 estaciones x hoy + 3 dias de pronostico). Escribe en '
     'indices_peligro_fuego: NO genera observations ni events, un indice de '
     'peligro es una condicion y no un hecho reportado. La clase 1..5 la '
     'publica el organismo y se usa tal cual; los cortes son POR ESTACION. '
     'OJO: 12 estaciones patagonicas publican clases que sus propios umbrales '
     'no reproducen (NEUQUEN AERO, clase 5 con FWI 2,56) y quedan marcadas con '
     'indice_reproducible = false. NO confundir con la capa indices_estaciones, '
     'que es el mismo indice con 1.100.091 filas de archivo. '
     'Ver ingest/sources/fwi/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
