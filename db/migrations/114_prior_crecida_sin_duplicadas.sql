-- 114 — El prior de crecida cuenta una SECCIÓN, no una fila de catálogo
--
-- POR QUÉ
-- -------
-- `prior_crecida_estacion` agrupaba por `estaciones_hidro.codigo`. Pero el
-- catálogo del INA trae la misma sección de control bajo dos códigos: hay 8
-- pares marcados con `duplicada_de` por `sources/ina/wfs.marcar_duplicadas`,
-- a entre 0 y 395 m uno de otro.
--
-- La vista los publicaba como dos estaciones distintas, y como
-- `core.probabilidad._leer_prior_crecida` asocia por RADIO (15 km, no por
-- `tramo_id`), los dos alcanzaban el mismo tramo. El desempate ahí es "gana la
-- de mayor tasa", así que el piso histórico de un tramo salía de cuál de las
-- dos copias tenía la serie que daba el número más alto. Eso no es un
-- criterio: es un accidente de catálogo.
--
-- LO MEDIDO (2026-08-20), que es lo que decide la forma de esta migración:
--
--   - De los 8 pares, **4 no entran a la vista**: la copia duplicada no
--     declara `nivel_alerta_cm` y el `WHERE` ya la excluía. No eran problema.
--   - **3 pares declaran umbrales IDÉNTICOS** en las dos copias (Rosario del
--     Tala 700/830, Túnel subfluvial 470/500, Zárate 200/220).
--   - **1 par declara umbrales distintos**: Itatí, 684/754 contra 680/750. Son
--     4 cm, y 4 cm es exactamente la pista de que las dos filas están
--     referidas a CEROS DISTINTOS. Una serie de nivel sólo significa algo
--     contra su propio cero, así que ese par NO se fusiona.
--
--   - Y de los 3 fusionables, las series se comportan de dos maneras opuestas:
--       Rosario del Tala  canónica 2001-2026 (9.094 d)  duplicada 2019-2026 (2.102 d)  SE SOLAPAN
--       Zárate            canónica 1996-2026 (8.682 d)  duplicada 2020-2026 (1.955 d)  SE SOLAPAN
--       Túnel subfluvial  canónica 2020-2026 (1.807 d)  duplicada 2019-2020 (  305 d)  NO SE SOLAPAN
--     En dos casos la duplicada es un SUBCONJUNTO de la canónica y sumarlas
--     contaría dos veces los mismos días; en el tercero son COMPLEMENTARIAS y
--     no fusionarlas tira 305 días de historia real.
--
-- LA REGLA, que cubre los dos casos sin elegir entre ellos: la serie de una
-- sección es la unión de sus copias POR DÍA, y el nivel de un día es el MÁXIMO
-- que reportó cualquiera de ellas. Un día repetido se cuenta una vez; un día
-- que sólo tiene una copia entra igual. El umbral y el nombre son los de la
-- fila canónica, porque la identidad la define ella.
--
-- El `MAX` por día no es una preferencia por el número más alto: la serie
-- histórica es diaria y las dos copias miden lo mismo, así que cuando ambas
-- traen el día la diferencia es de redondeo o de un registro incompleto. Ante
-- dos lecturas del mismo día del mismo limnímetro, quedarse con la mayor es la
-- misma elección conservadora que ya hace el motor con el pico de la ventana.
--
-- NO cambia: `es_historico` sigue siendo la única serie que alimenta el prior
-- (la lectura en vivo la usa `_leer_niveles_sobre_umbral`, y mezclarlas sería
-- fuga retrospectiva), ni las columnas que devuelve la vista, ni el criterio de
-- `umbral_sospechoso`.

DROP VIEW IF EXISTS prior_crecida_estacion;

CREATE VIEW prior_crecida_estacion AS
WITH identidad AS (
    -- A qué sección pertenece cada fila del catálogo. Una duplicada se pliega
    -- sobre su canónica SÓLO si las dos declaran los mismos dos umbrales: sin
    -- eso no se puede afirmar que las series estén referidas al mismo cero.
    SELECT
        e.operador,
        e.codigo,
        CASE
            WHEN e.duplicada_de IS NOT NULL
             AND c.codigo IS NOT NULL
             AND c.nivel_alerta_cm IS NOT DISTINCT FROM e.nivel_alerta_cm
             AND c.nivel_evacuacion_cm IS NOT DISTINCT FROM e.nivel_evacuacion_cm
            THEN c.codigo
            ELSE e.codigo
        END AS codigo_seccion
    FROM estaciones_hidro e
    LEFT JOIN estaciones_hidro c
           ON c.codigo = e.duplicada_de AND c.operador = e.operador
    -- El filtro va ACA y no solo al final. Sin el, la CTE arrastra las 375
    -- filas del catalogo y `serie` termina agregando por dia la serie
    -- historica de TODAS, no de las ~90 que tienen umbral: medido, eso lleva
    -- la vista por encima del `statement_timeout` de 30 s y el motor la lee en
    -- cada `amenazas calcular`.
    --
    -- Es seguro adelantarlo: una copia sin umbral nunca se fusiona igual,
    -- porque la condicion de fusion exige que los DOS umbrales coincidan y
    -- `NULL IS NOT DISTINCT FROM 290` es falso. O sea que las 4 duplicadas sin
    -- umbral no aportaban serie a nadie ni antes ni ahora.
    WHERE e.nivel_alerta_cm IS NOT NULL
),
serie AS (
    -- Un día por sección, con el máximo de todas sus copias.
    SELECT
        i.operador,
        i.codigo_seccion,
        date_trunc('day', n.medido_en) AS dia,
        max(n.nivel_cm) AS nivel_cm,
        min(n.medido_en) AS desde,
        max(n.medido_en) AS hasta
    FROM identidad i
    JOIN niveles_rio n
      ON n.codigo_estacion = i.operador || ':' || i.codigo
     AND n.es_historico
     AND n.nivel_cm IS NOT NULL
    GROUP BY 1, 2, 3
)
SELECT
    e.operador,
    e.codigo,
    e.nombre,
    e.rio,
    e.nivel_alerta_cm,
    e.nivel_evacuacion_cm,
    e.nivel_evacuacion_cm - e.nivel_alerta_cm AS rango_cm,
    count(*) AS dias,
    count(*) FILTER (WHERE s.nivel_cm >= e.nivel_alerta_cm) AS dias_alerta,
    count(*) FILTER (WHERE s.nivel_cm >= e.nivel_alerta_cm)::numeric
        / NULLIF(count(*), 0)::numeric AS tasa_diaria,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY s.nivel_cm::double precision) AS mediana_cm,
    min(s.desde) AS serie_desde,
    max(s.hasta) AS serie_hasta,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY s.nivel_cm::double precision)
        >= e.nivel_alerta_cm::double precision AS mediana_sobre_umbral,
    e.nivel_evacuacion_cm IS NOT NULL
        AND e.nivel_evacuacion_cm <= e.nivel_alerta_cm AS umbrales_no_monotonos,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY s.nivel_cm::double precision)
        >= e.nivel_alerta_cm::double precision
        OR e.nivel_evacuacion_cm IS NOT NULL
       AND e.nivel_evacuacion_cm <= e.nivel_alerta_cm AS umbral_sospechoso
FROM estaciones_hidro e
JOIN serie s
  ON s.operador = e.operador AND s.codigo_seccion = e.codigo
WHERE e.nivel_alerta_cm IS NOT NULL
GROUP BY e.operador, e.codigo, e.nombre, e.rio,
         e.nivel_alerta_cm, e.nivel_evacuacion_cm;

COMMENT ON VIEW prior_crecida_estacion IS
    'Tasa base historica de crecida por SECCION de control (no por fila de '
    'catalogo): las copias marcadas con duplicada_de que declaran los mismos '
    'umbrales se pliegan sobre su canonica y su serie se une por dia con el '
    'maximo. Ver migracion 114. Solo es_historico: la lectura en vivo va por '
    'otro camino y mezclarlas seria fuga retrospectiva.';
