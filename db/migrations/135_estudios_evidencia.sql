-- 135_estudios_evidencia.sql
--
-- LOS ESTUDIOS DEJAN DE VIVIR EN MARKDOWN.
--
-- EL PROBLEMA
-- El 2026-08-22 se midio, por primera vez, si una senial del sistema tiene
-- respaldo en un instrumento: cuando un organismo reporto crecida sobre la
-- ruta, el rio estaba sobre su propio percentil 95 el 60 % de las veces, doce
-- veces mas seguido de lo que saldria por azar. El resultado quedo en un `.md`.
--
-- Eso no escala y no se puede consultar. Con un documento por estudio no se
-- puede contestar "que estudios estan bloqueados y por que", ni "el rio sigue
-- rindiendo el doble que la lluvia", ni ver como se mueve un numero cuando el
-- corpus crece. Un markdown es una foto; esto es una serie.
--
-- QUE GUARDA, Y POR QUE ESTAS COLUMNAS
-- Una fila por `(fenomeno, variable, ventana, corrida)`. El contrato es el de
-- `backtest_corridas` (migracion 057): `parametros` y `resultados` en jsonb,
-- pero `calculable` y `motivo_no_calculable` como COLUMNAS PROPIAS y no
-- escondidas adentro del jsonb --- para poder preguntar por los bloqueos con un
-- `WHERE` en vez de cavar en un documento.
--
-- Las tres columnas de tamanio de muestra existen porque leer una tasa sin
-- ellas es leerla mal, y las tres miden cosas distintas:
--
--   `n_casos`       filas de impacto. Es el numero grande y el mas enganioso.
--   `n_episodios`   ⭐ EL QUE VALE. Los hechos del mismo temporal no son
--                   observaciones independientes: medido el 2026-08-23, los 160
--                   hechos de crecida son 27 episodios distintos (5,9 hechos por
--                   episodio) y los 379 de lluvia son 39. Publicar "160 casos"
--                   exagera la confianza por un factor de seis.
--   `n_entidades`   estaciones o celdas. 500 casos sobre 3 estaciones son tres
--                   rios repetidos, no 500 observaciones.
--
-- QUE **NO** HACE: no guarda el detalle de cada caso. Eso vive en `impactos` y
-- en las series; aca va el resumen comparable. Y no se borra: un estudio viejo
-- es lo unico contra lo que se puede comparar el de manana.

CREATE TABLE IF NOT EXISTS estudios_evidencia (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corrido_en           timestamptz NOT NULL DEFAULT now(),

    -- Que se estudio.
    fenomeno             text        NOT NULL,
    variable             text        NOT NULL,
    -- Ventana de los hechos considerados.
    desde                timestamptz NOT NULL,
    hasta                timestamptz NOT NULL,

    -- Tamanio de muestra. Ver el comentario de arriba: son tres cosas
    -- distintas y las tres tienen que viajar juntas.
    n_casos              integer     NOT NULL DEFAULT 0,
    n_episodios          integer     NOT NULL DEFAULT 0,
    n_entidades          integer     NOT NULL DEFAULT 0,
    n_controles          bigint      NOT NULL DEFAULT 0,

    -- El contrato de honestidad, en columnas consultables.
    calculable           boolean     NOT NULL DEFAULT false,
    motivo_no_calculable text,

    parametros           jsonb       NOT NULL DEFAULT '{}'::jsonb,
    resultados           jsonb       NOT NULL DEFAULT '{}'::jsonb,

    -- Un estudio con un motivo tiene que declararse NO calculable, y uno
    -- calculable no puede traer motivo. Sin esto, un resultado bloqueado se
    -- copia a una planilla como si fuera un numero bueno.
    CONSTRAINT estudios_evidencia_motivo_coherente
        CHECK ((motivo_no_calculable IS NULL) = calculable),

    -- Un estudio calculable sin episodios seria una tasa sobre nada.
    CONSTRAINT estudios_evidencia_calculable_con_muestra
        CHECK (NOT calculable OR n_episodios > 0)
);

CREATE INDEX IF NOT EXISTS ix_estudios_evidencia_que
    ON estudios_evidencia (fenomeno, variable, corrido_en DESC);

CREATE INDEX IF NOT EXISTS ix_estudios_evidencia_bloqueados
    ON estudios_evidencia (motivo_no_calculable)
 WHERE NOT calculable;

COMMENT ON TABLE estudios_evidencia IS
    'Resultados del barrido caso-control, comparables entre si y en el tiempo. '
    'Reemplaza al documento por estudio: un markdown es una foto, esto es una '
    'serie. Nunca se borra --- un estudio viejo es lo unico contra lo que se '
    'puede comparar el de maniana.';

COMMENT ON COLUMN estudios_evidencia.n_episodios IS
    'EL n QUE VALE. Los hechos del mismo temporal no son independientes: los 160 '
    'hechos de crecida del corpus son 27 episodios (2026-08-23). Publicar el '
    'conteo de casos exagera la confianza por un factor de seis.';

COMMENT ON COLUMN estudios_evidencia.n_controles IS
    'Contra cuantas observaciones se comparo. En el metodo de percentil propio '
    'el control es toda la serie de la entidad, asi que suele ser enorme: 779.398 '
    'dias-estacion para crecida. Sin este numero, un enriquecimiento no se puede '
    'interpretar.';
