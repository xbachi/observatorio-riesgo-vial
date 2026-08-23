-- 136_propagacion_rio.sql
--
-- CUANTO TARDA EL AGUA EN LLEGAR. EL PRIMER PARAMETRO DEL SISTEMA AJUSTADO
-- CONTRA DATOS Y NO ELEGIDO A OJO.
--
-- EL PROBLEMA
-- Medido el 2026-08-22: cuando un organismo reporta crecida sobre la ruta, el
-- rio de la estacion MAS CERCANA ya habia cruzado su percentil 95 --- pero el
-- ultimo cruce identificable ocurre apenas ~27 h antes en 9 de cada 10 casos.
-- Un dia de margen.
--
-- Un dia es poco, y la estacion mas cercana es la peor forma de mirar un rio:
-- el agua VIAJA. La estacion de aguas arriba sabe hoy lo que la de abajo va a
-- hacer maniana. Medido sobre 11.000 dias de serie:
--
--     Puerto Iguazu -> Corrientes   4 dias   r = 0,895
--     Puerto Iguazu -> Empedrado    5 dias   r = 0,882
--
-- Cuatro o cinco dias, contra veintisiete horas. La curva de correlacion tiene
-- un maximo claro y cae simetrica a los dos lados: es fisica, no ruido.
--
-- POR QUE ESTE PARAMETRO SI SE PUEDE AJUSTAR Y LOS PESOS DEL YAML NO
-- Son dos regimenes de datos distintos y confundirlos es el error caro:
--
--   * El corpus de CASOS tiene 27 episodios de crecida y 39 de lluvia. Con eso
--     se sostienen dos o tres parametros. Ajustar los ~40 pesos del YAML contra
--     eso seria sobreajustar y dejar el motor PEOR calibrado que ahora pero con
--     apariencia de calibrado, que es el unico resultado inaceptable.
--   * Las SERIES CONTINUAS tienen 779.398 dias-estacion desde 1996 y 414 pares
--     de estaciones sobre el mismo rio. Cada par tiene ~11.000 dias para
--     estimar UN numero. Ahi el ajuste se sostiene solo.
--
-- Esta tabla es del segundo tipo. No hay que inventar el mecanismo para que el
-- motor la use: `core/probabilidad.py:_leer_prior_crecida` ya lee la vista
-- `prior_crecida_estacion` (migracion 048), que calcula una tasa base por
-- estacion desde los datos. Es el mismo patron.
--
-- MATERIALIZADA Y NO VISTA, a proposito: 414 correlaciones cruzadas sobre
-- 11.000 dias cada una no entran en el `statement_timeout` de 30 s. Se calcula
-- con `cli.py rios propagacion`, como `tramo_presa` o `tramo_volcan`.
--
-- QUE **NO** GUARDA: el par cuya curva no tiene un maximo claro. Si la
-- correlacion es plana, o el maximo cae en el borde del rango probado, no hay
-- desfase identificable y la fila NO se escribe. Un desfase inventado es peor
-- que ninguno: le daria al motor una anticipacion que no existe.

CREATE TABLE IF NOT EXISTS propagacion_rio (
    estacion_arriba  text        NOT NULL,
    estacion_abajo   text        NOT NULL,
    rio              text,
    -- Dias que tarda una crecida en ir de una estacion a la otra. Es el desfase
    -- que MAXIMIZA la correlacion entre las dos series, no una estimacion
    -- hidraulica ni un numero de manual.
    dias_desfase     smallint    NOT NULL,
    correlacion      numeric(5,4) NOT NULL,
    -- Cuanto separa al maximo de su vecino. Es la medida de que tan "claro" es
    -- el pico: un maximo que le gana por 0,001 al desfase de al lado no
    -- identifica nada.
    margen           numeric(6,5) NOT NULL,
    n_dias           integer     NOT NULL,
    calculado_en     timestamptz NOT NULL DEFAULT now(),

    PRIMARY KEY (estacion_arriba, estacion_abajo),

    -- Aguas arriba avisa ANTES: un desfase negativo significaria que se
    -- invirtio el par y estariamos leyendo el rio al reves.
    CONSTRAINT propagacion_rio_desfase_positivo CHECK (dias_desfase >= 0),
    CONSTRAINT propagacion_rio_no_es_la_misma   CHECK (estacion_arriba <> estacion_abajo)
);

CREATE INDEX IF NOT EXISTS ix_propagacion_rio_abajo
    ON propagacion_rio (estacion_abajo, dias_desfase DESC);

COMMENT ON TABLE propagacion_rio IS
    'Cuanto tarda el agua entre dos estaciones del mismo rio, medido por '
    'correlacion cruzada sobre 30 anios de serie. El PRIMER parametro del '
    'sistema ajustado contra datos en vez de elegido a ojo. Solo entran los '
    'pares con un maximo claro: un desfase inventado le daria al motor una '
    'anticipacion que no existe.';

COMMENT ON COLUMN propagacion_rio.margen IS
    'Cuanto le gana la correlacion del maximo a la del desfase vecino. Es el '
    'criterio de "pico claro": por debajo del minimo, el par no se guarda.';
