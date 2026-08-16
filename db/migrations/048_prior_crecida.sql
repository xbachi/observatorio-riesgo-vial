-- 048_prior_crecida.sql
--
-- Una VISTA (no una tabla, no una materializada) que contesta, por estación con
-- umbral oficial, las dos preguntas que el motor de probabilidad necesita antes
-- de poder usar el umbral del INA:
--
--   1. ¿Cada cuánto, en ESTE punto, el río superó su nivel de alerta oficial?
--      Es una TASA BASE DE INUNDACIÓN POR PUNTO DE LA RED VIAL, y es algo que
--      el observatorio no podía calcular de ninguna otra forma: `tasa_base`
--      (eventos reportados por tramo) está cortocircuitada porque hay menos de
--      un día de historia de eventos. Acá hay 30 años.
--
--   2. ¿El umbral de esa estación es usable, o está roto?
--
-- ===========================================================================
-- POR QUÉ UNA VISTA Y NO UNA TABLA
-- ===========================================================================
-- Cuesta CERO bytes y nunca queda vieja. Una materializada sería más rápida
-- (el agregado son ~1,5 s sobre 711.583 filas) pero necesitaría que alguien la
-- refrescara después de cada `cli.py ina cargar`, y una tasa base silenciosamente
-- desactualizada es peor que una que tarda un segundo y medio. El motor la
-- consulta UNA vez por corrida, no una por ventana ni una por tramo.
--
-- ===========================================================================
-- POR QUÉ ACÁ Y NO EN PYTHON
-- ===========================================================================
-- Porque el criterio de "umbral sospechoso" ya existía en `sources/ina/catalogo.py`
-- (`SQL_UMBRAL_SOSPECHOSO`, lo que imprime `cli.py ina catalogo`) y el motor
-- necesita EXACTAMENTE el mismo. Dos copias de esa consulta en dos archivos
-- distintos divergen: el día que una se afine, el catálogo va a avisar de una
-- estación que el motor sigue usando, o al revés. Con la vista hay una sola
-- definición y las dos mitades la leen.
--
-- ===========================================================================
-- QUÉ ES UN UMBRAL SOSPECHOSO
-- ===========================================================================
-- Es el único error de esta fuente que NO se ve mirando el dato: la serie está
-- bien, el umbral está bien, y compararlos da basura. Dos formas:
--
-- (a) LA MEDIANA HISTÓRICA YA SUPERA EL UMBRAL. Si el río está "en alerta" más
--     de la mitad del tiempo, eso no es un umbral de alerta: es un umbral
--     referido a otro cero. Caso real: Federación (código 76, río Uruguay)
--     declara alerta 3,90 m y evacuación 4,20 m con una serie de mediana
--     34,20 m — la estación quedó dentro del embalse de Salto Grande y el
--     catálogo publica el umbral del río anterior a la represa. Resultado sin
--     filtro: 94,8 % de los estación-día "en alerta", o sea un prior que dice
--     que el río Uruguay está desbordado nueve de cada diez días.
--
-- (b) NO MONOTONÍA. Si el nivel de evacuación no está por encima del de alerta,
--     no hay rampa que construir entre los dos y la señal no puede ser
--     monótona. Hoy no dispara —la migración 047 lo chequea al escribir y las
--     84 estaciones con ambos umbrales tienen la evacuación entre 20 y 300 cm
--     por encima— pero el motor no puede depender de que un CHECK de otra
--     tabla siga existiendo. Y no es paranoia: los visores oficiales de
--     alturas clasifican el estado con expresiones de renderer de ArcGIS
--     (`evacuacion <= registro`, `registro >= alerta AND registro <> evacuacion`)
--     cuya propia documentación admite "posible solapamiento de la condición de
--     alerta por encima de evacuación". Eso sirve para elegir un color; como
--     función de riesgo tiene un hueco y un solape. La nuestra no puede.
--
-- El INA no publica la fecha de vigencia del umbral ni el valor anterior, así
-- que (a) no se puede CORREGIR. Se detecta, se excluye, y se deja visible.
--
-- ===========================================================================
-- `es_historico` NO ES UN DETALLE
-- ===========================================================================
-- La vista mira SOLO `es_historico`. La serie que bajamos hacia atrás es la
-- validada y corregida a posteriori por el INA, y el umbral contra el que la
-- comparamos es el vigente en 2026: eso es un juicio retrospectivo, válido para
-- una TASA BASE e inválido para medir anticipación. La señal en vivo del motor
-- mira lo contrario (`NOT es_historico`) y las dos mitades no se mezclan nunca.
-- Ver "La marca anti-fuga" en ingest/sources/ina/FUENTE.md.

CREATE OR REPLACE VIEW prior_crecida_estacion AS
SELECT
    e.operador,
    e.codigo,
    e.nombre,
    e.rio,
    e.nivel_alerta_cm,
    e.nivel_evacuacion_cm,
    -- Ancho de la rampa de la señal en vivo: de "justo en alerta" (aporte 0) a
    -- "en evacuación" (aporte máximo). NULL cuando la estación no publica
    -- evacuación (8 de 92); quien consulta decide con qué reemplazarlo.
    e.nivel_evacuacion_cm - e.nivel_alerta_cm       AS rango_cm,

    count(*)                                        AS dias,
    count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm) AS dias_alerta,
    -- La tasa base: fracción de estación-día por encima del umbral oficial.
    count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm)::numeric
        / nullif(count(*), 0)                       AS tasa_diaria,

    percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm) AS mediana_cm,
    min(n.medido_en)                                AS serie_desde,
    max(n.medido_en)                                AS serie_hasta,

    -- El veredicto, con los dos motivos separados para que se pueda auditar
    -- cuál de los dos disparó.
    percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm)
        >= e.nivel_alerta_cm                        AS mediana_sobre_umbral,
    (e.nivel_evacuacion_cm IS NOT NULL
     AND e.nivel_evacuacion_cm <= e.nivel_alerta_cm) AS umbrales_no_monotonos,
    (percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm) >= e.nivel_alerta_cm
     OR (e.nivel_evacuacion_cm IS NOT NULL
         AND e.nivel_evacuacion_cm <= e.nivel_alerta_cm)) AS umbral_sospechoso
FROM estaciones_hidro e
JOIN niveles_rio n
  ON n.codigo_estacion = e.operador || ':' || e.codigo
 AND n.es_historico
 AND n.nivel_cm IS NOT NULL
WHERE e.nivel_alerta_cm IS NOT NULL
GROUP BY e.operador, e.codigo, e.nombre, e.rio,
         e.nivel_alerta_cm, e.nivel_evacuacion_cm;

COMMENT ON VIEW prior_crecida_estacion IS
    'Tasa base de inundación POR PUNTO de la red vial: qué fracción de los '
    'estación-día de la serie histórica del INA superó el nivel de alerta '
    'OFICIAL de esa misma estación, más el veredicto de si ese umbral es '
    'usable. Se calcula SOLO sobre es_historico; la señal en vivo del motor '
    'mira NOT es_historico y las dos no se mezclan. Es la única fuente de prior '
    'del observatorio que no está cortocircuitada por falta de historia. '
    'Ver el bloque rio_umbral de ingest/config/reglas_probabilidad.yaml.';
