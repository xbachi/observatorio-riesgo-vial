-- 047_estaciones_hidro.sql
--
-- 1. `estaciones_hidro` pasa de YAML curado a mano (8 filas) a TABLA, porque
--    ahora hay un catálogo de 10.699 series que la alimenta sola.
-- 2. `niveles_rio` gana la marca estructural que separa lo que llegó EN VIVO
--    de lo que se cargó HACIA ATRÁS.
--
-- ===========================================================================
-- QUÉ CAMBIA Y POR QUÉ
-- ===========================================================================
-- Hasta hoy la única señal de crecida del observatorio era RELATIVA: la serie
-- de una estación de ANA (Brasil) subiendo contra sí misma. `reglas_probabilidad
-- .yaml` lo dice en voz alta: "la API no publica umbral de inundación ni período
-- de retorno, y un umbral absoluto sería un número inventado". Y es cierto: el
-- cero de cada regla limnimétrica es local y arbitrario, así que "700 cm" no
-- significa nada sin el umbral de ESA estación.
--
-- El INA (https://alerta.ina.gob.ar/a5/, sin credencial) publica, junto al
-- dato, el umbral oficial contra el cual medirlo: `nivel_alerta`,
-- `nivel_evacuacion`, `nivel_aguas_bajas`, el `cero_ign` (cota IGN del cero de
-- la regla, que es lo que hace comparables dos estaciones distintas) y, en
-- algunas, los percentiles de referencia de la serie histórica. Con eso la
-- señal deja de ser "subió" y pasa a ser "está 40 cm por encima del nivel de
-- alerta oficial de Paraná".
--
-- Un umbral por estación no cabe en `niveles_rio`: se repetiría en cada una de
-- las cientos de miles de filas de la serie y cambiaría cuando el INA lo
-- revise (lo revisa). Es un atributo de la ESTACIÓN, y la estación no tenía
-- tabla: vivía en `ingest/config/estaciones_hidro.yaml`, ocho filas escritas a
-- mano. Ocho filas se escriben a mano; noventa y dos que salen de un catálogo
-- remoto y traen umbral, provincia, red, rango de la serie y distancia a la
-- ruta más cercana, no.
--
-- EL YAML NO SE BORRA. Queda como SEMILLA y como OVERRIDE: es donde viven los
-- campos que ningún catálogo publica (`propagacion_dias_min/max`,
-- `rutas_afectadas`, las notas de por qué una estación está desactivada) y es
-- lo que se edita a mano. `cli.py ina catalogo` sincroniza las dos mitades:
-- las estaciones de ANA desde el YAML y las del INA desde la API.
--
-- ===========================================================================
-- 1. LA TABLA
-- ===========================================================================
CREATE TABLE IF NOT EXISTS estaciones_hidro (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Identidad. `operador` + `codigo` es la clave de negocio: ANA usa códigos
    -- de 8 dígitos ('77150000'), el INA usa el id de estación de su catálogo.
    -- Van en tablas del mismo operador, así que el par no colisiona.
    operador              text NOT NULL,
    codigo                text NOT NULL,

    -- INA distingue ESTACIÓN de SERIE: una estación publica varias series
    -- (altura instantánea, media diaria, máxima mensual, caudal...). El umbral
    -- cuelga de la estación; el dato, de la serie. Guardamos cuál de las series
    -- de altura instantánea es la canónica, porque una estación puede tener
    -- varias y hay que elegir siempre la misma o la serie se parte en dos.
    serie_id              integer,

    nombre                text,
    rio                   text,
    pais                  text NOT NULL DEFAULT 'AR',
    provincia             text,
    red                   text,
    geom                  geography(POINT, 4326),

    -- ---------------------------------------------------------------------
    -- LOS UMBRALES OFICIALES. Esto es lo que no teníamos.
    -- ---------------------------------------------------------------------
    -- El INA los publica en METROS; se guardan en CENTÍMETROS para que la
    -- comparación contra `niveles_rio.nivel_cm` sea directa y sin factor de
    -- conversión suelto en el código que consulta.
    nivel_alerta_cm       numeric(10, 2),
    nivel_evacuacion_cm   numeric(10, 2),
    nivel_aguas_bajas_cm  numeric(10, 2),

    -- Cota IGN del cero de la regla, en METROS (no lleva sufijo _cm porque no
    -- es un nivel de río: es la altura sobre el nivel del mar del punto desde
    -- el que esa regla mide). Es lo único que hace comparables dos estaciones:
    -- cota absoluta = cero_ign_m + nivel_cm/100.
    cero_ign_m            numeric(10, 3),

    -- Percentiles de la serie histórica que publica el INA, tal cual vienen:
    -- {"5": 22.4, "25": 15.7, "50": 13.4, "75": 11.7, "95": 9.4} en metros.
    -- OJO con la orientación: el 5 es MAYOR que el 95, o sea que la clave es el
    -- porcentaje del tiempo que el río estuvo POR ENCIMA de ese nivel
    -- (percentil de excedencia, la convención de las curvas de duración de
    -- caudales). Se guarda crudo como jsonb en vez de en cinco columnas porque
    -- no todas las estaciones traen el mismo juego de percentiles.
    percentiles_ref       jsonb,

    -- Rango declarado de la serie en el catálogo del operador y cuántos
    -- registros dice tener. Es lo que permite presupuestar una carga histórica
    -- ANTES de bajar nada.
    rango_desde           timestamptz,
    rango_hasta           timestamptz,
    registros_declarados  bigint,

    -- ---------------------------------------------------------------------
    -- LA CONEXIÓN CON LA RED VIAL
    -- ---------------------------------------------------------------------
    -- Una estación hidrológica sin ruta cerca es un dato ambiental, no una
    -- señal vial. `dist_ruta_km` y `tramo_id` son el resultado del filtro que
    -- corre `cli.py ina catalogo`: se guardan para poder auditar el criterio
    -- sin volver a calcularlo, y para que el motor sepa a QUÉ tramo le habla
    -- esta estación.
    dist_ruta_km          numeric(8, 2),
    tramo_id              bigint REFERENCES red_vial (id) ON DELETE SET NULL,

    -- Lo que ningún catálogo publica y sale del YAML: qué rutas anticipa y con
    -- cuántos días de adelanto (ver el encabezado de estaciones_hidro.yaml
    -- sobre por qué esos días NO están calibrados).
    rutas_afectadas       text[] NOT NULL DEFAULT '{}',
    propagacion_dias_min  integer,
    propagacion_dias_max  integer,

    activa                boolean NOT NULL DEFAULT true,
    notas                 text,
    actualizado_en        timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT estaciones_hidro_clave UNIQUE (operador, codigo),

    -- Evacuación por debajo de alerta sería un error de carga (o un cambio de
    -- unidad no aplicado), no un dato raro: se rechaza. `IS NOT TRUE` en vez de
    -- `<=` para que los nulos pasen: la mayoría de las estaciones no publica
    -- los tres niveles.
    CONSTRAINT estaciones_hidro_niveles_ordenados
        CHECK (NOT (nivel_evacuacion_cm < nivel_alerta_cm)),
    CONSTRAINT estaciones_hidro_bajas_ordenado
        CHECK (NOT (nivel_aguas_bajas_cm > nivel_alerta_cm))
);

COMMENT ON TABLE estaciones_hidro IS
    'Catálogo de estaciones hidrológicas con su UMBRAL OFICIAL. Reemplaza como '
    'fuente de verdad a ingest/config/estaciones_hidro.yaml, que queda como '
    'semilla y override editable a mano. Se sincroniza con `cli.py ina '
    'catalogo`. Las series de medición van a niveles_rio; acá vive lo que NO '
    'cambia hora a hora. Ver ingest/sources/ina/FUENTE.md.';

COMMENT ON COLUMN estaciones_hidro.operador IS
    'Quién opera la estación y de qué API la leemos: ana (Brasil) o ina '
    '(Argentina). Es la mitad de la clave de negocio.';
COMMENT ON COLUMN estaciones_hidro.serie_id IS
    'INA: id de la SERIE de altura instantánea que leemos de esa estación. Una '
    'estación puede publicar varias (distinto procedimiento o fuente); se elige '
    'la de mayor cobertura y se fija acá, porque alternar entre ellas partiría '
    'la serie temporal en dos. Null en ANA, que no separa estación de serie.';
COMMENT ON COLUMN estaciones_hidro.nivel_alerta_cm IS
    'NIVEL DE ALERTA OFICIAL del operador, en cm sobre el cero de ESA regla. '
    'Es el número que el observatorio no tenía: convierte "el río subió" en '
    '"el río está por encima del umbral oficial". Comparable directo contra '
    'niveles_rio.nivel_cm de la misma estación. El INA lo publica en metros.';
COMMENT ON COLUMN estaciones_hidro.nivel_evacuacion_cm IS
    'Nivel de evacuación oficial (cm). Por encima de éste hay evacuación de '
    'población ribereña: para una ruta es la señal de corte, no de precaución.';
COMMENT ON COLUMN estaciones_hidro.nivel_aguas_bajas_cm IS
    'Nivel de aguas bajas (cm). El extremo opuesto: bajante. No es una amenaza '
    'vial pero sí lo es fluvial (calado de barcazas) y es el piso contra el '
    'cual se lee una crecida.';
COMMENT ON COLUMN estaciones_hidro.cero_ign_m IS
    'Cota IGN del cero de la regla, en METROS sobre el nivel del mar. Único '
    'campo que hace comparables dos estaciones: cota = cero_ign_m + nivel_cm/100.';
COMMENT ON COLUMN estaciones_hidro.percentiles_ref IS
    'Percentiles de EXCEDENCIA de la serie histórica, en metros, tal cual los '
    'publica el operador: la clave es el % del tiempo que el río estuvo POR '
    'ENCIMA de ese nivel (por eso p5 > p95). Permite ubicar una lectura en la '
    'distribución de la propia estación cuando no hay nivel_alerta.';
COMMENT ON COLUMN estaciones_hidro.provincia IS
    'Provincia SEGÚN EL OPERADOR, normalizada de las tres grafías con las que '
    'el INA la escribe (ENTRERIOS / Entre Rios / Entre Ríos). NO ES CONFIABLE: '
    'la estación 174 (San Justo, RP2, río Salado santafesino, -30,74 / -60,62) '
    'figura en Chubut. Tampoco hay con qué corregirla: red_vial.provincia es '
    'NULL en 78 de los 92 tramos apuntados por tramo_id. Se guarda lo que dice '
    'la fuente y se usa como indicativo, no como dato.';
COMMENT ON COLUMN estaciones_hidro.dist_ruta_km IS
    'Distancia al tramo de red_vial más cercano, en km, al momento del último '
    'barrido del catálogo. El filtro de alta descarta las estaciones a más de '
    '15 km: son de delta e islas, donde no hay ruta que se pueda cortar.';
COMMENT ON COLUMN estaciones_hidro.registros_declarados IS
    'Cuántas observaciones dice el catálogo que tiene la serie. Sirve para '
    'presupuestar una carga histórica ANTES de bajarla; no se verifica.';


-- Consulta natural del motor: "estaciones con umbral cerca de este tramo".
CREATE INDEX IF NOT EXISTS ix_estaciones_hidro_geom
    ON estaciones_hidro USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_estaciones_hidro_tramo
    ON estaciones_hidro (tramo_id) WHERE tramo_id IS NOT NULL;
-- Parcial: las que sirven para una señal absoluta son las que TIENEN umbral.
CREATE INDEX IF NOT EXISTS ix_estaciones_hidro_con_umbral
    ON estaciones_hidro (operador, codigo) WHERE nivel_alerta_cm IS NOT NULL;


-- ===========================================================================
-- 2. LA MARCA ANTI-FUGA EN `niveles_rio`
-- ===========================================================================
-- `niveles_rio` no cambia de FORMA: las filas argentinas entran por las mismas
-- columnas, con `pais = 'AR'`. Lo que gana es la distinción que la migración
-- 045 puso en `weather_samples`: una fila que reconstruimos HACIA ATRÁS no
-- puede parecerse a una que llegó en vivo.
--
-- La fuga acá NO es la misma que en ERA5 y conviene decir en qué se diferencia,
-- porque el reflejo "el limnímetro medía 4,70 m en 1996, eso era sabible en
-- 1996" es cierto y es la trampa:
--
--   * El VALOR sí era sabible... pero no ÉSTE valor. Los `timeupdate` de la
--     API lo muestran: la serie de San Fernando de 2015 tiene
--     timeupdate = 2022-11-14. Lo que bajamos hoy es la serie VALIDADA y
--     corregida a posteriori (outliers sacados, huecos rellenados), no lo que
--     estaba en el cable ese día.
--   * El UMBRAL es de hoy. `nivel_alerta` es el vigente en 2026 y el INA lo
--     revisa. Comparar una lectura de 1996 contra el umbral de 2026 es un
--     juicio retrospectivo, perfectamente válido para calcular una TASA BASE
--     ("cada cuánto se cruza el umbral acá") e inválido para medir si
--     habríamos avisado.
--   * NOSOTROS no teníamos la fila. Cualquier backtest de anticipación mide la
--     capacidad del OBSERVATORIO, y el observatorio no tenía esta serie hasta
--     hoy.
--
-- Se resuelve igual que en la 045, con dos mecanismos que se refuerzan:
--
--   1. `carga` + `es_historico` (GENERADA): el filtro explícito y legible, que
--      el código no puede desincronizar porque no la escribe.
--   2. `emitido_en`: "desde cuándo este número estuvo disponible". En vivo es
--      la hora de la corrida; en la carga histórica es la hora de la carga, o
--      sea HOY. Cualquier backtest honesto filtra `emitido_en <= momento de la
--      decisión` y con eso las filas históricas desaparecen solas de toda
--      decisión anterior a hoy, sin que nadie se tenga que acordar de
--      `es_historico`.
--
-- Y un CHECK que impide aflojar la convención: una fila histórica nunca puede
-- declarar que estuvo disponible dentro de los 7 días de haber sido medida.
-- Eso obliga a que la carga histórica termine 7 días antes de hoy —que además
-- es lo correcto: la última semana la trae la fuente en vivo, con su
-- `emitido_en` real.

ALTER TABLE niveles_rio
    ADD COLUMN IF NOT EXISTS carga text NOT NULL DEFAULT 'vivo';

ALTER TABLE niveles_rio DROP CONSTRAINT IF EXISTS niveles_rio_carga_valida;
ALTER TABLE niveles_rio
    ADD CONSTRAINT niveles_rio_carga_valida CHECK (carga IN ('vivo', 'historico'));

ALTER TABLE niveles_rio
    ADD COLUMN IF NOT EXISTS es_historico boolean
        GENERATED ALWAYS AS (carga = 'historico') STORED;

-- `emitido_en` se agrega nullable, se rellena con `capturado_en` para las filas
-- que ya existen (que son todas en vivo: para ellas capturar y estar
-- disponible es lo mismo) y recién entonces se hace NOT NULL.
ALTER TABLE niveles_rio
    ADD COLUMN IF NOT EXISTS emitido_en timestamptz;
UPDATE niveles_rio SET emitido_en = capturado_en WHERE emitido_en IS NULL;
ALTER TABLE niveles_rio ALTER COLUMN emitido_en SET DEFAULT now();
ALTER TABLE niveles_rio ALTER COLUMN emitido_en SET NOT NULL;

ALTER TABLE niveles_rio DROP CONSTRAINT IF EXISTS niveles_rio_historico_sin_fuga;
ALTER TABLE niveles_rio
    ADD CONSTRAINT niveles_rio_historico_sin_fuga
    CHECK (NOT (carga = 'historico') OR emitido_en >= medido_en + interval '7 days');

COMMENT ON COLUMN niveles_rio.carga IS
    'Cómo entró la fila: vivo = la trajo una corrida de la fuente cuando el '
    'dato era nuevo; historico = la trajo un backfill manual, hacia atrás. '
    'Ver db/migrations/047_estaciones_hidro.sql.';
COMMENT ON COLUMN niveles_rio.es_historico IS
    'true = fila reconstruida HACIA ATRÁS. SIRVE para tasas base (cada cuánto '
    'esta estación cruza su nivel de alerta) y NO sirve para medir anticipación: '
    'la serie que publica el operador está validada a posteriori, el umbral '
    'contra el que se la compara es el de hoy, y el observatorio no tenía esa '
    'fila cuando el hecho ocurrió. Todo backtest de "¿habríamos avisado?" filtra '
    'NOT es_historico, o equivalente y más robusto, emitido_en <= la decisión.';
COMMENT ON COLUMN niveles_rio.emitido_en IS
    'Instante desde el cual este número estuvo disponible PARA NOSOTROS. En '
    'vivo es la hora de la corrida (= capturado_en). En la carga histórica es '
    'la hora de la carga. Filtrar por emitido_en es lo que evita la fuga de '
    'información en cualquier backtest, sin depender de que alguien se acuerde '
    'de es_historico.';
COMMENT ON COLUMN niveles_rio.pais IS
    'País donde está la estación (ISO-2). BR = aguas arriba, en Brasil (ANA): '
    'ahí el valor es la ANTICIPACIÓN, días antes de que la onda cruce. '
    'AR = territorio propio (INA): ahí el valor es el UMBRAL OFICIAL, que sólo '
    'el INA publica junto al dato.';

-- Las filas en vivo van a ser una minoría frente a la carga histórica, y son
-- las únicas que sirven para medir anticipación: el índice parcial hace barato
-- el `WHERE NOT es_historico` que tiene que aparecer en todo backtest.
CREATE INDEX IF NOT EXISTS ix_niveles_rio_vivo
    ON niveles_rio (codigo_estacion, medido_en DESC)
    WHERE NOT es_historico;


-- ===========================================================================
-- 3. ALTA DE LA FUENTE
-- ===========================================================================
-- Reflejo de 010_seed_sources.sql: en una base nueva ya queda sembrada de allá
-- y acá no hace nada (mismo patrón que 016/017/026/042/045).
--
-- 180 min: casi todas estas estaciones publican una lectura diaria o horaria, y
-- cada corrida pide una ventana de días completa con upsert, así que bajar más
-- seguido no agrega información. Y son 92 series en UNA sola llamada
-- (`series_id` repetido), no 92 llamadas: el costo por ciclo es un GET.
--
-- Sin corredores: las rutas que cubre (RN12, RN11, RN14, RN9 y 21 nacionales
-- más) no son c1/c2/c3.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'ina', 'INA Argentina - Alerta hidrológico a5 (nivel de río + umbral oficial)',
    'api', 'oficial',
    'https://alerta.ina.gob.ar/a5',
    '{}', 180, true,
    'ÚNICA fuente del país que publica el UMBRAL OFICIAL junto al dato '
    '(nivel_alerta, nivel_evacuacion, nivel_aguas_bajas, cero_ign). Escribe en '
    'niveles_rio con pais = AR y carga = vivo (mediciones, no eventos): no '
    'genera observations ni events. El catálogo se sincroniza aparte con '
    '`cli.py ina catalogo` y la serie histórica con `cli.py ina cargar`. '
    'Sin credencial. Ver ingest/sources/ina/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
