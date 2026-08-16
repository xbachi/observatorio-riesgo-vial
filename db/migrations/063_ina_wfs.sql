-- 063_ina_wfs.sql
--
-- La capa WFS del MISMO organismo que ya ingerimos por la API `a5`:
--
--   GET https://alerta.ina.gob.ar/geoserver/public2/ows
--       ?service=WFS&version=2.0.0&request=GetFeature
--       &typeNames=public2:ultimas_alturas_con_timeseries
--       &outputFormat=application/json
--   -> HTTP 200, totalFeatures = 360, SIN TOKEN, 1,5 MB
--
-- ===========================================================================
-- QUÉ APORTA Y QUÉ **NO** APORTA (medido, no supuesto)
-- ===========================================================================
-- Lo primero que hay que decir es lo que la capa NO aporta, porque es lo
-- contrario de lo que su tamaño sugiere.
--
-- El valor entero de la fuente `ina` es el UMBRAL OFICIAL (`nivel_alerta`), que
-- ninguna otra fuente del país publica. Medido el 2026-08-16, cruzando las 360
-- features contra las 96 estaciones con umbral que la API `a5` ya nos daba
-- (`estaciones_hidro.codigo` == la propiedad `unid` de la capa, que es el id de
-- ESTACIÓN de `a5`; su `series_id` es el id de SERIE):
--
--   * la capa trae **89** estaciones con `nivel_de_alerta` ≠ 0;
--   * **85** de esas 89 ya las teníamos, con el umbral **idéntico al centavo**
--     (0 discrepancias sobre 85 pares);
--   * las **4** restantes son *exactamente* las cuatro que el filtro de 15 km
--     de `sources/ina/catalogo.py` había descartado a propósito por estar en
--     delta e islas —Canal Nuevo, Martín García, Guazucito, Chaná Miní—;
--   * y la capa **PIERDE 7** de las nuestras: Rosario del Tala, Bouvier,
--     Federación, Puerto Maní, Paraná-Goya, Paraguay-Pto.Pilcomayo y
--     Paraná-Túnel.
--
-- O sea: en la dimensión que importa, la capa nueva es un SUBCONJUNTO de la API
-- vieja, no un superconjunto. Ganancia neta de estaciones con umbral oficial
-- cerca de una ruta: **cero**. `a5` no se reemplaza; se une.
--
-- Lo que la capa SÍ aporta, que es otra cosa y es mucha:
--
--   1. **275 estaciones nuevas** (360 − 85 compartidas), casi todas de la red
--      `sat2` (243), telemétricas, con lectura reciente y **7 días de serie
--      embebidos** en la misma respuesta. Sin umbral: son señal RELATIVA, del
--      mismo tipo que `ana` (Brasil). No convierten "subió" en "pasó el
--      umbral", pero sí ponen un sensor donde no había ninguno.
--   2. **Cobertura vial x3,9**: los tramos de `red_vial` a ≤15 km de una
--      estación pasan de **761 a 2.978** (medido). 347 de las 360 caen a ≤15 km
--      de un tramo.
--   3. **`tendencia` y `estado` calculados por la propia fuente**, que son un
--      EJE DISTINTO del umbral (ver más abajo) y que hasta hoy no teníamos.
--   4. **Un GET anónimo** en lugar de 1 llamada de catálogo + 92 de detalle.
--   5. La geometría de **tramos de río** (`tramos_condicion_params`), primera
--      línea de curso de agua del proyecto, intersectable con `red_vial`.
--
-- ===========================================================================
-- 1. LO QUE `estaciones_hidro` NO SABÍA DECIR
-- ===========================================================================
-- La tabla de la 047 modela la estación como un objeto ESTÁTICO: identidad,
-- umbral, geometría, rango de la serie. La capa nueva trae, además, el ÚLTIMO
-- ESTADO INFORMADO POR LA FUENTE, que no es un umbral ni una medición más:
--
--   * `tendencia` (baja | crece | permanece) es lo que la fuente dice sobre la
--     DERIVADA de la serie. No se deduce del umbral ni el umbral se deduce de
--     ella: un río puede estar en alerta y bajando, o normal y creciendo. Son
--     dos ejes ortogonales y se guardan en dos columnas distintas a propósito.
--   * `estado` (normal | alerta | evacuacion) es lo que la fuente dice sobre el
--     UMBRAL. Se guarda tal cual llega —no se recalcula— para poder auditar a
--     la fuente contra nuestra propia cascada. Verificado sobre las 89 con
--     umbral: el `estado` del INA coincide con la cascada correcta en las 89.
--   * `condicion` / `percentil` ubican la lectura en la distribución histórica
--     de la propia estación ("aguas medias altas", percentil 25). Es la
--     alternativa al umbral cuando no hay umbral, y la capa la trae en 24 de
--     las 360 (sólo 2 de las 275 nuevas: no alcanza para reemplazar nada).
--
-- `duplicada_de` es el precio de unir dos catálogos del mismo organismo: `a5`
-- publica la MISMA escala física bajo dos ids de estación distintos (Rosario
-- del Tala es la estación 2 y también la 2203, a 20 m una de otra). Si las dos
-- filas quedan activas, el motor cuenta dos veces la misma evidencia sobre el
-- mismo tramo. No se borra ninguna —las dos existen en la fuente— pero la que
-- pierde queda marcada y el motor la excluye con `duplicada_de IS NULL`.

ALTER TABLE estaciones_hidro
    ADD COLUMN IF NOT EXISTS origen_catalogo   text NOT NULL DEFAULT 'a5',
    ADD COLUMN IF NOT EXISTS tabla_origen      text,
    ADD COLUMN IF NOT EXISTS tendencia_fuente  text,
    ADD COLUMN IF NOT EXISTS estado_fuente     text,
    ADD COLUMN IF NOT EXISTS condicion_fuente  text,
    ADD COLUMN IF NOT EXISTS percentil_actual  numeric(5, 1),
    ADD COLUMN IF NOT EXISTS valor_ultimo_cm   numeric(12, 2),
    ADD COLUMN IF NOT EXISTS medido_ultimo_en  timestamptz,
    ADD COLUMN IF NOT EXISTS duplicada_de      text;

ALTER TABLE estaciones_hidro DROP CONSTRAINT IF EXISTS estaciones_hidro_origen_valido;
ALTER TABLE estaciones_hidro
    ADD CONSTRAINT estaciones_hidro_origen_valido
    CHECK (origen_catalogo IN ('a5', 'wfs', 'a5+wfs', 'yaml'));

-- `permanece` es la palabra de la fuente; no se traduce a 'estable' para que
-- una comparación contra el crudo sea directa.
ALTER TABLE estaciones_hidro DROP CONSTRAINT IF EXISTS estaciones_hidro_tendencia_valida;
ALTER TABLE estaciones_hidro
    ADD CONSTRAINT estaciones_hidro_tendencia_valida
    CHECK (tendencia_fuente IS NULL
           OR tendencia_fuente IN ('baja', 'crece', 'permanece', 'sin_dato'));

ALTER TABLE estaciones_hidro DROP CONSTRAINT IF EXISTS estaciones_hidro_estado_valido;
ALTER TABLE estaciones_hidro
    ADD CONSTRAINT estaciones_hidro_estado_valido
    CHECK (estado_fuente IS NULL
           OR estado_fuente IN ('normal', 'alerta', 'evacuacion', 'sin_umbral'));

COMMENT ON COLUMN estaciones_hidro.origen_catalogo IS
    'De qué catálogo del INA salió la fila: a5 (API estación por estación, la '
    'única que publica los 96 umbrales), wfs (capa GeoServer, 360 estaciones en '
    'un GET) o a5+wfs (las 85 que están en las dos, con umbral idéntico). '
    'Ver db/migrations/063_ina_wfs.sql.';
COMMENT ON COLUMN estaciones_hidro.tabla_origen IS
    'Red de origen SEGÚN EL INA (`tabla` de la capa WFS): sat2 (telemetría del '
    'Sistema de Alerta Temprana), alturas_prefe (escalas de Prefectura Naval), '
    'ina_delta, alturas_bdhi, estaciones_shn, alturas_varios, estaciones_pvnymm, '
    'quilmes. Es más fino que `red`, que sólo la API a5 informa y sólo en 92.';
COMMENT ON COLUMN estaciones_hidro.tendencia_fuente IS
    'Tendencia que REPORTA LA FUENTE (baja | crece | permanece), no calculada '
    'por nosotros. EJE DISTINTO del umbral: un río puede estar en alerta y '
    'bajando. Nunca se mezcla con estado_fuente ni con nivel_alerta_cm.';
COMMENT ON COLUMN estaciones_hidro.estado_fuente IS
    'Estado frente al umbral que REPORTA LA FUENTE (normal | alerta | '
    'evacuacion), guardado tal cual para poder auditarla. La cascada propia es '
    'la función estado_por_umbral(): registro >= evacuación -> EVACUACION; '
    'si no, registro >= alerta -> ALERTA; si no, NORMAL.';
COMMENT ON COLUMN estaciones_hidro.condicion_fuente IS
    'Etiqueta de la fuente sobre la distribución histórica de la propia '
    'estación (aguas bajas / medias bajas / medias / medias altas / altas). '
    'Es la alternativa al umbral cuando no hay umbral; la capa la trae en 24 '
    'de 360 y en sólo 2 de las 275 estaciones nuevas.';
COMMENT ON COLUMN estaciones_hidro.percentil_actual IS
    'Percentil de EXCEDENCIA en el que cae la última lectura (misma convención '
    'que percentiles_ref: 5 es mucho más alto que 95).';
COMMENT ON COLUMN estaciones_hidro.valor_ultimo_cm IS
    'Última lectura conocida, en cm, tal como la publica la capa. Es CACHÉ de '
    'lo que también está en niveles_rio: la serie es la fuente de verdad, esto '
    'existe para poder listar 360 estaciones sin un LATERAL por fila.';
COMMENT ON COLUMN estaciones_hidro.duplicada_de IS
    'Si no es NULL, esta estación es la MISMA escala física que la estación '
    '`ina` de ese código (a menos de 500 m) y no debe contarse como evidencia '
    'independiente. Pasa porque a5 publica la misma escala bajo dos ids: '
    'Rosario del Tala es la 2 y la 2203, a 20 m. Toda consulta del motor lleva '
    '`duplicada_de IS NULL`.';

CREATE INDEX IF NOT EXISTS ix_estaciones_hidro_canonicas
    ON estaciones_hidro (operador, codigo) WHERE duplicada_de IS NULL;


-- ===========================================================================
-- 2. LA CASCADA DE UMBRAL, COMO FUNCIÓN
-- ===========================================================================
-- Está acá y no sólo en Python porque las dos mitades del proyecto la
-- necesitan (el motor lee SQL; los tests leen Python) y dos copias de una regla
-- de tres ramas se desincronizan.
--
-- La regla es una CASCADA y el orden importa:
--
--     if registro >= evacuacion:   EVACUACION
--     elif registro >= alerta:     ALERTA
--     else:                        NORMAL
--
-- Dos errores documentados que esta función existe para no volver a cometer:
--
--   * **la desigualdad invertida** (`registro <= alerta`), que da alerta cuando
--     el río está bajo y normal cuando está desbordado. Es el error más caro
--     posible porque no rompe nada: produce números plausibles y al revés.
--   * **`registro >= alerta AND registro <> evacuacion`**, que aparece en
--     documentación de visores. Esa cláusula final sólo tiene sentido como
--     exclusión mutua entre CLASES DE SÍMBOLO de un mapa (para que un punto no
--     se dibuje dos veces). Hidrológicamente es absurda: implicaría que un río
--     exactamente en cota de evacuación no está en alerta. NO SE COPIA.
--
-- Los bordes, explícitos: el `>=` es inclusivo en las dos ramas. Un registro
-- EXACTAMENTE igual al nivel de evacuación es EVACUACION, no ALERTA. Un
-- registro exactamente igual al nivel de alerta es ALERTA, no NORMAL.
--
-- Sin umbral no hay estado: devuelve NULL, no 'normal'. Decir "normal" sobre
-- una estación que no tiene con qué compararse es afirmar algo que no sabemos,
-- y son 271 de las 360.
CREATE OR REPLACE FUNCTION estado_por_umbral(
    registro numeric, alerta numeric, evacuacion numeric
) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN registro IS NULL THEN NULL
        WHEN evacuacion IS NOT NULL AND registro >= evacuacion THEN 'evacuacion'
        WHEN alerta     IS NOT NULL AND registro >= alerta     THEN 'alerta'
        WHEN alerta     IS NOT NULL OR  evacuacion IS NOT NULL THEN 'normal'
        ELSE NULL
    END
$$;

COMMENT ON FUNCTION estado_por_umbral(numeric, numeric, numeric) IS
    'Cascada oficial de umbral hidrológico, en las MISMAS unidades para los '
    'tres argumentos (el proyecto usa cm). >= evacuación -> evacuacion; si no, '
    '>= alerta -> alerta; si no, normal. NULL si no hay umbral con qué '
    'comparar: sin umbral no hay estado. Espejo exacto de '
    'sources.ina.umbral.estado_por_umbral(). Ver 063_ina_wfs.sql.';


-- ===========================================================================
-- 3. `tramos_rio`: la primera geometría de curso de agua del proyecto
-- ===========================================================================
-- `public2:tramos_condicion_params` devuelve 25 features sobre **18 tramos de
-- río distintos** (cada tramo aparece una vez por variable: altura y, en 7
-- casos, caudal). La geometría del tramo NO es la geometría de la feature —la
-- feature es el punto de la estación— sino la propiedad `geom_tramo`, un
-- MultiLineString con la traza del tramo navegable.
--
-- POR QUÉ SE CARGA: hasta hoy el observatorio tenía puntos de medición y tenía
-- 20.345 tramos de `red_vial`, y ninguna forma de preguntar "¿por dónde cruza
-- esta ruta este río?". Un punto a 3 km de una ruta no dice si la ruta cruza el
-- río o corre paralela a 3 km; una línea sí. Es lo que permite pasar de
-- "estación cerca" a "cruce de ruta y río", que es donde de verdad se corta el
-- tránsito.
--
-- QUÉ NO ES: no son eventos. Nadie reportó nada. Son la traza de un tramo
-- fluvial con la condición que la fuente le asigna hoy, igual que
-- `weather_samples` o `niveles_rio`: una medición con geometría.
--
-- LÍMITE HONESTO: 18 tramos cubren el Paraná, el Uruguay, el Paraguay y el
-- Iguazú y nada más. No es una capa hidrográfica nacional; es la red navegable
-- que el INA monitorea. Para el resto del país no hay línea de río.
CREATE TABLE IF NOT EXISTS tramos_rio (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- `unid` es el id de ESTACIÓN de a5 que representa al tramo (el tramo
    -- "Andresito - Desembocadura" se mide en la escala 8). `series_id` es la
    -- serie concreta: el par distingue la fila de altura de la de caudal del
    -- mismo tramo.
    unid              integer NOT NULL,
    series_id         integer NOT NULL,
    var_id            integer,
    variable          text,

    nombre            text,
    rio               text,

    -- Última lectura de la variable de ESE tramo, en las unidades nativas de
    -- la variable (m para altura, m3/s para caudal). NO se convierte a cm
    -- porque acá conviven dos variables con dos unidades: convertir una sola
    -- sería una trampa esperando a alguien.
    valor             numeric(14, 4),
    valor_precedente  numeric(14, 4),
    unidades          text,

    -- Los dos ejes, otra vez separados: tendencia (derivada) y condición
    -- (posición en la distribución histórica). Acá NO hay umbral de alerta:
    -- la capa de tramos no lo publica, así que `estado_por_umbral` no aplica.
    tendencia         text,
    condicion         text,
    percentil         numeric(5, 1),
    percentiles       jsonb,

    cero_ign_m        numeric(10, 3),
    medido_en         timestamptz,

    -- La traza del tramo. MultiLineString porque un tramo del Paraná viene
    -- partido en varios hilos (brazos, islas). `geography` como todo el resto
    -- del proyecto, para que ST_DWithin contra red_vial sea en metros.
    geom              geography(MULTILINESTRING, 4326),

    capturado_en      timestamptz NOT NULL DEFAULT now(),
    actualizado_en    timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT tramos_rio_clave UNIQUE (unid, series_id),
    CONSTRAINT tramos_rio_tendencia_valida
        CHECK (tendencia IS NULL
               OR tendencia IN ('baja', 'crece', 'permanece', 'sin_dato'))
);

COMMENT ON TABLE tramos_rio IS
    'Tramos de río navegable del INA (capa WFS public2:tramos_condicion_params), '
    'con su traza y la condición que la fuente les asigna. PRIMERA geometría de '
    'curso de agua del observatorio: es lo que permite cruzar la hidrología con '
    'red_vial por INTERSECCIÓN y no sólo por cercanía a un punto. NO son eventos '
    'ni observaciones. 18 tramos sobre Paraná, Uruguay, Paraguay e Iguazú; el '
    'resto del país no tiene línea de río en esta fuente. Ver '
    'ingest/sources/ina/FUENTE.md.';
COMMENT ON COLUMN tramos_rio.valor IS
    'Última lectura en UNIDADES NATIVAS de la variable: metros para altura '
    'hidrométrica, m3/s para caudal. A diferencia de estaciones_hidro no se '
    'normaliza a cm, porque en esta tabla conviven las dos variables.';
COMMENT ON COLUMN tramos_rio.condicion IS
    'Etiqueta de la fuente sobre la distribución histórica del tramo (aguas '
    'bajas / medias bajas / medias / medias altas / altas), derivada del '
    'percentil. Es lo más parecido a un umbral que publica esta capa, y NO es '
    'un umbral: no hay nivel de alerta ni de evacuación por tramo.';

CREATE INDEX IF NOT EXISTS ix_tramos_rio_geom ON tramos_rio USING GIST (geom);


-- ===========================================================================
-- 4. ALTA DE LA FUENTE
-- ===========================================================================
-- Reflejo de 010_seed_sources.sql (mismo patrón que 016/017/026/042/045/047).
--
-- Fuente SEPARADA de `ina` y no una variante suya, porque son dos contratos
-- distintos con dos costos distintos: `ina` es un GET a la API a5 con las 92
-- series de umbral; `ina_wfs` es un GET a GeoServer con 360 estaciones y sus
-- últimos 7 días embebidos (33.100 lecturas, 1,5 MB). Si mañana una se cae, el
-- observatorio tiene que poder ver CUÁL, y `ingestion_runs` sólo lo distingue
-- si son dos filas de `sources`.
--
-- 180 min: la misma cadencia que `ina`. La capa se actualiza cuando llega el
-- dato telemétrico (cada 1-3 h según la estación) y cada corrida trae 7 días
-- con upsert, así que bajar más seguido no agrega información.
--
-- Sin corredores: las rutas que cubre (litoral) no son c1/c2/c3.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'ina_wfs', 'INA Argentina - Capa WFS de alturas (360 estaciones + serie de 7 días)',
    'api', 'oficial',
    'https://alerta.ina.gob.ar/geoserver/public2/ows',
    '{}', 180, true,
    'MISMO organismo que `ina`, otro endpoint: un GET anónimo devuelve 360 '
    'estaciones con su última lectura, tendencia, estado y los últimos 7 días '
    'de serie embebidos. NO reemplaza a `ina`: en umbral oficial es un '
    'SUBCONJUNTO (89 contra 96, y las 4 que agrega son las que el filtro de '
    '15 km descarta por estar en delta). Lo que agrega son 275 estaciones sin '
    'umbral —señal relativa, como `ana`— que triplican la cobertura vial: los '
    'tramos de red_vial con estación a menos de 15 km pasan de 761 a 2.978. '
    'Escribe en niveles_rio (mediciones, no eventos): no genera observations '
    'ni events. El catálogo se sincroniza con '
    '`uv run python -m sources.ina.wfs sincronizar`. '
    'Ver ingest/sources/ina/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
