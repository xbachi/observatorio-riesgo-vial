-- 064_conae_condicion_antecedente.sql
--
-- LA CONDICION ANTECEDENTE: el hueco conceptual que quedaba en la rama hidrica.
--
-- ===========================================================================
-- POR QUE
-- ===========================================================================
-- El SMN define su criterio de alerta con tres parametros, y el tercero se
-- llama "factor adverso": una situacion NO NECESARIAMENTE METEOROLOGICA que
-- aumenta el impacto. El primer ejemplo que cita el propio organismo es SUELO
-- SATURADO.
--
-- Hoy el motor no tiene ninguna nocion de condicion antecedente: 60 mm de
-- lluvia sobre suelo seco (que se absorben) y 60 mm sobre suelo ya saturado
-- (que corren por arriba e inundan) entran al motor como el MISMO numero.
-- `weather_samples` mide lo que cae; nada media en que estado esta el suelo
-- donde cae.
--
-- Esta tabla guarda esa condicion, muestreada de los geoservicios de la CONAE,
-- por CELDA de `celdas_clima` -- la misma grilla nacional de 0,35 grados que
-- usa `clima` (migracion 040). Eso no es casualidad ni comodidad: el motor ya
-- tiene materializado `tramo_celda_clima` (tramo -> celda mas cercana), asi
-- que la condicion antecedente llega a los 20.345 tramos por el MISMO indice
-- que el clima, sin construir un mapeo nuevo ni un vecino mas cercano nuevo.
--
-- ===========================================================================
-- ES MEDICION, NO HECHO REPORTADO
-- ===========================================================================
-- Igual que `weather_samples`, `niveles_rio`, `focos_calor` e
-- `indices_peligro_fuego`: NO genera `observations` ni `events`. Un suelo
-- mojado no es un hecho sobre la ruta y no corta nada por si solo. Es un
-- MODULADOR de otras señales (ver "El enganche al motor" en
-- ingest/sources/conae/FUENTE.md).
--
-- ===========================================================================
-- LA ESCALA ES LA DEL ORGANISMO
-- ===========================================================================
-- Cada columna guarda el numero que publica la CONAE, en la unidad que publica
-- la CONAE, leida del SLD de cada capa (`request=GetStyles`), que es donde el
-- organismo declara sus cortes. No hay ninguna clase inventada aca:
--
--   * `api_mm`            API diario, en MILIMETROS. El SLD rotula sus cortes
--                         "0 mm, 10 mm, 25 mm, 50 mm ... 300 mm".
--   * `api_percentil`     Percentil 0-100 del promedio SEMANAL del API contra
--                         los ultimos 20 años (lo dice el Abstract de la capa).
--   * `cn_dinamico`       Numero de Curva (SCS) dinamico, escala 20-100 del SLD.
--   * `agua_pct`          Fraccion de agua en superficie 0-100 %.
--   * `humedad_suelo_pct` Humedad del perfil de suelo hasta 50 cm, en % (el SLD
--                         rotula "2 % ... 45 %").
--   * `humedad_percentil` Rango de percentiles de humedad, 1-100.
--   * `humedad_clase`     LAS CLASES SON LAS DE LA CONAE, de la Tabla 1 del
--                         manual de usuario del producto PSM (adaptacion de
--                         Edwards & McKee para la Region Pampeana):
--                         1-2 Extremadamente seco, 2-16 Seco, 16-84 Normal,
--                         84-98 Humedo, 98-100 Extremadamente humedo, 0 No dato.
--
-- Para `api_percentil` la CONAE NO publica clases (su leyenda solo tiene
-- intervalos de dibujo: 0,2,5,10,20..90,95,100). Por eso NO hay columna
-- `api_clase`: se guarda el numero y se declara que no hay clasificacion
-- oficial. Inventar los cortes seria exactamente lo que la casa no hace.
--
-- ===========================================================================
-- POR QUE `fecha` Y `humedad_fecha` SON DOS COLUMNAS DISTINTAS
-- ===========================================================================
-- Los productos NO estan sincronizados. Medido el 2026-08-16:
--   API diario / agua en superficie -> ultimo dia disponible 2026-08-15 (D-1)
--   Humedad de suelo (SAOCOM)       -> ultimo dia disponible 2026-08-14 (D-2)
-- Meterlos en una sola `fecha` obligaria a mentir en uno de los dos. `fecha` es
-- el dia de los productos diarios de estatus hidrico (que son los que cubren
-- todo el pais) y `humedad_fecha` es el dia del producto SAOCOM que se pego a
-- esa fila. Lo mismo para el percentil, que es SEMANAL y por eso lleva su
-- propio par desde/hasta.
--
-- ===========================================================================
-- COBERTURA: EL NUMERO QUE DECIDE EL DISEÑO
-- ===========================================================================
-- Contado contra las 2.145 celdas vigentes de `celdas_clima`:
--
--   Producto                          bbox declarado           celdas cubiertas
--   API diario / percentil API        lat -56..-9, lon -79..-34   2.145 (100 %)
--   Agua en superficie (FLD)          lat -55,9..-15, lon -75..-45 2.145 (100 %)
--   Humedad de suelo (SAOCOM DSS)     lat -40,6..-28, lon -68,3..-56,3  1.008 (47 %)
--   Numero de Curva dinamico          lat -41,1..-27,9, lon -68,3..-56,5 1.024 (48 %)
--
-- Y dentro de su propio bbox el producto SAOCOM tampoco esta completo: sobre
-- 80 celdas muestreadas al azar dio dato real en 48 (60 %), 0 ("dato no valido"
-- segun el manual) en 31 y 255 ("miscelanea": cuerpos de agua, ciudades) en 1.
-- O sea que la capa que da nombre al producto -- "humedad de suelo", la que uno
-- iria a buscar primero -- cubre en la practica ~28 % de la red en un dia dado.
--
-- Y la causa NO es la que uno supondria. No son las pasadas del satelite: el
-- manual dice que el producto solo se GENERA para la Region Pampeana, que es el
-- dominio donde la CONAE corre el modelo de suelos y cultivos (DSSAT) en el que
-- asimila la humedad superficial de SAOCOM. Fuera de ese dominio no hay
-- producto y nunca lo va a haber por esperar mas dias. Lo mismo el Numero de
-- Curva, limitado a Buenos Aires, Cordoba, Santa Fe, Entre Rios y La Pampa por
-- disponibilidad de datos de suelo.
--
-- La que cubre el pais entero, todos los dias, es la de PRECIPITACION
-- ANTECEDENTE (API), que es un producto derivado de GPM IMERG y no de un radar
-- de apertura sintetica. Carga real del 2026-08-16: 2.096 de 2.145 celdas con
-- API (97,7 %); las 49 restantes son centros de celda que caen sobre el mar
-- (mascara terrestre de IMERG) y quedan NULL para siempre. Humedad SAOCOM:
-- 577 celdas con dato (26,9 %), lo que confirma el ~28 % estimado.
--
-- El agua en superficie tiene su propio recorte, mas chico y declarado en el
-- manual: NO HAY PRODUCTO AL SUR DE LOS 50 GRADOS. Son 79 de las 2.145 celdas
-- (3,7 %), toda Santa Cruz y Tierra del Fuego. Ahi `agua_pct` y `agua_clase`
-- quedan en NULL para siempre, y eso no es una falla de la ingesta.
--
-- Por eso el orden de esta tabla es el inverso al que sugiere la intuicion:
-- el API es la variable PRINCIPAL y la humedad de suelo es la corroboracion
-- donde existe. Ver ingest/sources/conae/FUENTE.md.
--
-- ===========================================================================
-- VOLUMEN
-- ===========================================================================
-- 2.145 filas/dia (una por celda vigente), 1 corrida diaria: ~783.000 filas al
-- año, ~0,2 GB con indices. No necesita purga y no se define ninguna: es una
-- serie de condicion antecedente y su valor esta justamente en el historico
-- (para calibrar el modulador hay que poder cruzar "como estaba el suelo" con
-- "que paso despues"). Es tres ordenes de magnitud mas barata que
-- `weather_samples` (367.000 filas/dia).
-- ===========================================================================

CREATE TABLE IF NOT EXISTS condicion_antecedente (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- La celda de la grilla nacional de clima. ON DELETE RESTRICT por la misma
    -- razon que `weather_samples.celda_id`: borrar una celda partiria la serie.
    celda_id  bigint NOT NULL REFERENCES celdas_clima(id) ON DELETE RESTRICT,

    -- Centro de la celda, denormalizado (es el punto que se le pidio al
    -- GeoServer). Redundante con celdas_clima a proposito: hace que la fila se
    -- pueda leer y graficar sin join, igual que en weather_samples.
    lat       double precision NOT NULL,
    lon       double precision NOT NULL,

    -- Dia al que se refieren los productos DIARIOS de estatus hidrico. Es
    -- `date` y no `timestamptz` porque el producto es un mapa diario, no un
    -- instante: la CONAE lo publica como "API Diario 2026-08-15" y no hay hora.
    fecha     date NOT NULL,

    -- ------------------------------------------------------------------
    -- ESTATUS HIDRICO (geoservicios2 / EstatusHidrico) -- cobertura nacional
    -- ------------------------------------------------------------------
    -- Indice de precipitacion antecedente del dia, en MILIMETROS.
    -- Es LA variable de esta tabla: es la unica con cobertura nacional, todos
    -- los dias, y es literalmente "cuanta agua viene arrastrando este lugar".
    api_mm              double precision,

    -- Percentil (0-100) del promedio SEMANAL del API contra los ultimos 20
    -- años. Es la version NORMALIZADA y la que hay que usar para comparar
    -- lugares distintos: 10 mm de API es sequia en Misiones y es mucho en la
    -- meseta patagonica. Sin esto, un umbral en mm seria un umbral distinto en
    -- cada punto del pais.
    api_percentil       double precision,
    -- La semana que cubre el percentil. Es su propia ventana y NO coincide con
    -- `fecha`.
    api_percentil_desde date,
    api_percentil_hasta date,

    -- Numero de Curva (SCS/NRCS) dinamico, escala 20-100 del SLD. Cobertura
    -- parcial (48 % de las celdas). Se guarda porque es el parametro con el que
    -- la hidrologia clasica convierte lluvia en escorrentia, pero hoy NO se usa
    -- en el motor: sin cobertura nacional no puede sostener una regla.
    cn_dinamico         double precision,

    -- ------------------------------------------------------------------
    -- AGUA EN SUPERFICIE (geoservicios2 / Inundaciones) -- cobertura nacional
    -- ------------------------------------------------------------------
    -- Fraccion de agua en superficie por pixel, 0-100 %. NULL cuando el pixel
    -- no trae fraccion (ver `agua_clase`).
    agua_pct            double precision,
    -- La capa NO es una variable continua limpia: la banda mezcla tres codigos
    -- categoricos BAJOS con la rampa de fraccion, que vive DESPLAZADA 100
    -- unidades hacia arriba. Del manual de usuario, literal:
    --     0        = no dato
    --     1        = nubes
    --     2        = cuerpos de agua permanente
    --     100..200 = fraccion de agua, donde (valor - 100) = % de inundacion
    -- Esto es una trampa real y hay que decirla: un 1 o un 2 leidos como si
    -- fueran la variable continua darian "1 % y 2 % de agua", cuando en verdad
    -- significan "no vi nada porque habia nubes" y "aca siempre hay un rio".
    -- Se separan en dos columnas para que nadie promedie nubes con agua.
    --   sin_dato        -> el producto no trae valor en ese pixel
    --   nubes           -> pixel tapado: NO ES INFORMACION, es AUSENCIA de
    --                      informacion, y en un temporal es justamente cuando
    --                      mas nublado esta. Es el sesgo que hace que esta capa
    --                      no sirva sola para detectar una inundacion en curso.
    --   agua_permanente -> rio, laguna o embalse: esta siempre, no es novedad
    --   fraccion        -> hay fraccion de agua medida, en `agua_pct`
    agua_clase          text,

    -- ------------------------------------------------------------------
    -- HUMEDAD DE SUELO (geoservicios3 / HumedadDeSuelos) -- cobertura PARCIAL
    -- ------------------------------------------------------------------
    -- Producto SAOCOM. Todo esto es NULL en la mayoria de las celdas del pais
    -- (ver "COBERTURA" arriba). Leer siempre con esa expectativa.
    -- Humedad del perfil de suelo hasta 50 cm, en % (escala del SLD: 2-45).
    humedad_suelo_pct   double precision,
    -- Rango de percentiles de humedad, 1-100.
    humedad_percentil   smallint,
    -- Clase OFICIAL de la CONAE, literal del SLD `estilo_DSS_PSM`.
    humedad_clase       text,
    -- Dia del producto SAOCOM, que va D-2 mientras el API va D-1.
    humedad_fecha       date,
    -- true = el valor sale de la variante krigeada (interpolada) de la capa.
    -- La CONAE publica las dos; se prefiere la cruda y se cae a la krigeada
    -- solo si la cruda no trae dato en ese pixel.
    humedad_krigeada    boolean,

    -- ------------------------------------------------------------------
    -- PROCEDENCIA
    -- ------------------------------------------------------------------
    -- Nombres EXACTOS de las capas WMS que se consultaron para esta fila.
    -- No es decoracion: los sufijos _1.._7 de la CONAE son posiciones en una
    -- ventana movil de 7 dias y ROTAN todos los dias, asi que "DSS_MSM_1" no
    -- identifica nada por si mismo. Guardar el nombre junto a la fecha resuelta
    -- es lo unico que hace auditable de donde salio el numero.
    capas               jsonb NOT NULL DEFAULT '{}'::jsonb,

    capturado_en        timestamptz NOT NULL DEFAULT now(),

    -- Una fila por celda y por dia. La corrida del dia siguiente inserta; una
    -- segunda corrida del mismo dia actualiza y NO duplica.
    CONSTRAINT condicion_antecedente_unica UNIQUE (celda_id, fecha),

    -- Rangos declarados por el organismo. Son CHECKs laxos a proposito (no
    -- reproducen los cortes finos del SLD): estan para atajar un cambio de
    -- unidad o un centinela de nodata que se cuele, no para validar el modelo.
    CONSTRAINT condicion_antecedente_api_mm_rango
        CHECK (api_mm IS NULL OR api_mm >= 0),
    CONSTRAINT condicion_antecedente_api_pct_rango
        CHECK (api_percentil IS NULL OR api_percentil BETWEEN 0 AND 100),
    CONSTRAINT condicion_antecedente_cn_rango
        CHECK (cn_dinamico IS NULL OR cn_dinamico BETWEEN 0 AND 100),
    CONSTRAINT condicion_antecedente_agua_rango
        CHECK (agua_pct IS NULL OR agua_pct BETWEEN 0 AND 100),
    CONSTRAINT condicion_antecedente_humedad_rango
        CHECK (humedad_suelo_pct IS NULL OR humedad_suelo_pct BETWEEN 0 AND 100),
    CONSTRAINT condicion_antecedente_humedad_pct_rango
        CHECK (humedad_percentil IS NULL OR humedad_percentil BETWEEN 1 AND 100),
    -- Las clases son las de la CONAE y no se agregan sin que el organismo las
    -- agregue.
    CONSTRAINT condicion_antecedente_humedad_clase_valida
        CHECK (humedad_clase IS NULL OR humedad_clase IN (
            'extremadamente_seco', 'seco', 'normal', 'humedo',
            'extremadamente_humedo')),
    CONSTRAINT condicion_antecedente_agua_clase_valida
        CHECK (agua_clase IS NULL OR agua_clase IN (
            'sin_dato', 'nubes', 'agua_permanente', 'fraccion')),
    -- `agua_pct` solo tiene sentido cuando la clase es `fraccion`: en las otras
    -- tres el numero crudo (0, 1, 2) NO es un porcentaje. La regla esta en la
    -- base y no en un comentario, para que no se pueda escribir la confusion.
    CONSTRAINT condicion_antecedente_agua_pct_solo_fraccion
        CHECK (agua_pct IS NULL OR agua_clase = 'fraccion')
);

COMMENT ON TABLE condicion_antecedente IS
    'Condicion antecedente del suelo por celda de celdas_clima y por dia, '
    'muestreada de los geoservicios WMS de la CONAE. Es MEDICION: no genera '
    'observations ni events. El "factor adverso" del criterio de alerta del '
    'SMN. Escalas y clases son las que publica la CONAE en el SLD de cada capa. '
    'Ver ingest/sources/conae/FUENTE.md y db/migrations/064_conae_condicion_antecedente.sql.';

COMMENT ON COLUMN condicion_antecedente.api_mm IS
    'Indice de precipitacion antecedente (API) diario, en mm. Cobertura '
    'nacional (100 % de las celdas). Es la variable principal de la tabla.';
COMMENT ON COLUMN condicion_antecedente.api_percentil IS
    'Percentil 0-100 del promedio semanal del API contra los ultimos 20 años. '
    'La CONAE NO publica clases para este percentil, solo intervalos de dibujo: '
    'se guarda el numero y NO se define una clasificacion propia.';
COMMENT ON COLUMN condicion_antecedente.cn_dinamico IS
    'Numero de Curva (SCS) dinamico, 20-100. Cobertura parcial (~48 % de las '
    'celdas): no alcanza para sostener una regla del motor.';
COMMENT ON COLUMN condicion_antecedente.agua_clase IS
    'sin_dato | nubes | agua_permanente | fraccion. Codigos del manual: 0=no '
    'dato, 1=nubes, 2=agua permanente, 100..200=fraccion (valor-100 = %). '
    '`nubes` es AUSENCIA de informacion, no ausencia de agua.';
COMMENT ON COLUMN condicion_antecedente.humedad_clase IS
    'Clase oficial de la CONAE (Tabla 1 del manual del producto PSM): '
    '1-2 extremadamente_seco, 2-16 seco, 16-84 normal, 84-98 humedo, '
    '98-100 extremadamente_humedo. 0 = no dato (se guarda NULL).';
COMMENT ON COLUMN condicion_antecedente.humedad_krigeada IS
    'true = el valor viene de la variante krigeada (interpolada) de la capa '
    'SAOCOM, porque la cruda no traia dato en ese pixel.';
COMMENT ON COLUMN condicion_antecedente.capas IS
    'Nombres exactos de las capas WMS consultadas. Los sufijos _1.._7 de la '
    'CONAE ROTAN a diario: sin esto la fila no seria auditable.';

-- El motor lee "la condicion mas reciente de estas celdas": ese es el orden.
CREATE INDEX IF NOT EXISTS ix_condicion_antecedente_celda_fecha
    ON condicion_antecedente (celda_id, fecha DESC);
-- Y las consultas de distribucion/diagnostico barren por dia.
CREATE INDEX IF NOT EXISTS ix_condicion_antecedente_fecha
    ON condicion_antecedente (fecha DESC);


-- ---------------------------------------------------------------------------
-- La vista que va a leer el motor
-- ---------------------------------------------------------------------------
-- Une la ultima condicion de cada celda con el mapeo tramo -> celda que YA
-- existe (`tramo_celda_clima`, migracion 040). Esa reutilizacion es la razon
-- por la que esta fuente muestrea por celda y no por tramo: los 20.345 tramos
-- llegan gratis, sin un vecino mas cercano nuevo y sin 20.345 llamadas.
--
-- `metros` se expone SIN filtrar por radio, igual que en tramo_celda_clima: el
-- radio (`radio_weather_m`) es configuracion viva del motor y tiene que poder
-- cambiar sin recalcular nada.
CREATE OR REPLACE VIEW condicion_antecedente_por_tramo AS
SELECT t.tramo_id,
       t.celda_id,
       t.metros,
       c.fecha,
       c.api_mm,
       c.api_percentil,
       c.api_percentil_desde,
       c.api_percentil_hasta,
       c.cn_dinamico,
       c.agua_pct,
       c.agua_clase,
       c.humedad_suelo_pct,
       c.humedad_percentil,
       c.humedad_clase,
       c.humedad_fecha,
       -- Cuantos dias de atraso trae el dato respecto de hoy. El motor tiene
       -- que poder descartar una condicion vieja: si la CONAE no publica por
       -- tres dias, la fila sigue estando y el motor no debe tratarla como
       -- fresca.
       (CURRENT_DATE - c.fecha) AS dias_atraso
  FROM tramo_celda_clima t
  JOIN LATERAL (
      SELECT *
        FROM condicion_antecedente ca
       WHERE ca.celda_id = t.celda_id
       ORDER BY ca.fecha DESC
       LIMIT 1
  ) c ON true;

COMMENT ON VIEW condicion_antecedente_por_tramo IS
    'Ultima condicion antecedente de cada tramo de red_vial, resuelta por el '
    'mapeo tramo_celda_clima de la migracion 040. `dias_atraso` esta para que '
    'el motor pueda descartar dato viejo.';


-- ---------------------------------------------------------------------------
-- Alta de la fuente
-- ---------------------------------------------------------------------------
-- Reflejo de 010_seed_sources.sql: en una base nueva la fila queda sembrada de
-- una y esta migracion no hace nada.
--
-- 1440 min (diaria) porque los productos SON diarios: el API se publica una vez
-- por dia y el percentil es semanal. Correr mas seguido no traeria un numero
-- nuevo, solo martillaria un servicio publico de un organismo.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('conae',
     'CONAE - Condicion antecedente del suelo (estatus hidrico, geoservicios WMS)',
     'api', 'oficial',
     'https://geoservicios2.conae.gov.ar/geoserver/wms',
     '{}', 1440, true,
     'MEDICION, no hecho reportado: escribe en condicion_antecedente y NO genera '
     'observations ni events. Es el "factor adverso" (suelo saturado) del '
     'criterio de alerta del SMN, y se usa como MODULADOR de las señales de '
     'lluvia y crecida, nunca como disparador propio. '
     'Cuatro cosas verificadas que hay que saber: (1) WCS esta DESHABILITADO '
     '("Service WCS is disabled") y WFS no expone ningun featureType, asi que '
     'NO hay via de datos masiva: el unico acceso al valor del pixel es '
     'GetFeatureInfo punto a punto; (2) GetMap con format=image/geotiff NO '
     'devuelve el dato, devuelve la imagen YA COLOREADA con el SLD (8 bits, '
     'paleta RGB), asi que no sirve para leer valores; (3) el endpoint GLOBAL '
     '/geoserver/wms consulta capas de VARIOS workspaces en una sola llamada '
     'con query_layers=a,b,c y feature_count>1, y eso es lo que baja el costo a '
     '1 llamada por celda; (4) los sufijos _1.._7 son una ventana movil que '
     'ROTA a diario y ademas se desincroniza entre capas (el 2026-08-16, '
     'CNDINAMICO_1 apuntaba a 2025-05-25 y CNDINAMICO_2 al dia anterior): la '
     'capa se resuelve SIEMPRE leyendo GetCapabilities, nunca asumiendo el '
     'sufijo. Cobertura: API diario y agua en superficie llegan al 100 % de las '
     '2.145 celdas; la humedad de suelo SAOCOM solo al 47 % por bbox y ~28 % '
     'efectivo por pasadas del satelite. '
     'Ver ingest/sources/conae/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
