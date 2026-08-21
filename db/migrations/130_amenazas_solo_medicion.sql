-- 130_amenazas_solo_medicion.sql
--
-- AISLAR LO UNICO QUE ES NUESTRO.
--
-- Medido el 2026-08-21 sobre la ventana de 72 h de los ultimos 2 dias: de 1.893
-- amenazas WATCH+, **154 (8 %) sobre 71 tramos** salen SOLO de medicion --
-- ninguna fuente reporto ni anuncio nada, el motor lo infirio. Todo lo demas es
-- relay con geografia encima: alguien ya publico el hecho y nosotros lo
-- ubicamos en tramos.
--
-- Esas 154 son el producto: nadie publica "este tramo tiene riesgo porque
-- llovio aca arriba". Se componen de crecida (rio_umbral + prior_crecida, 49),
-- nieve (clima_nieve, 47) y fuego (foco_calor + indice_fuego, ~25); las unicas
-- 11 WARNING del subconjunto son todas de nieve.
--
-- POR QUE HACE FALTA UNA COLUMNA
-- Las dos mitades tienen TASAS BASE distintas y mezclarlas esconde las dos: un
-- acierto sobre un corte que la autoridad vial ya declaro no dice lo mismo que
-- un acierto sobre un tramo que marcamos nosotros mirando un pluviometro. El
-- backtest hoy las promedia. Y medirlo al vuelo cuesta un `jsonb_each` sobre
-- 1,01 M de filas, o sea que nadie lo va a mirar seguido.
--
-- QUE CUENTA COMO **REPORTADO** (y no es obvio)
-- Cualquier sub-senal `evento_*`, mas `bloqueo`, `cierre_confirmado`,
-- `alerta_smn` y `pna_umbral`.
--
-- `alerta_smn` sorprende, y es justamente el caso que hay que cuidar: es un
-- AVISO PUBLICADO por el organismo, no una inferencia nuestra. Meterlo del lado
-- propio infla el numero -- la primera medicion de esta serie lo hizo y dio
-- 211 amenazas sobre 87 tramos (12 %) en vez de 154 sobre 71 (8 %). `pna_umbral`
-- es lo mismo por otra via: Prefectura publica el nivel Y su umbral, asi que
-- comparar uno contra el otro no agrega juicio nuestro.
--
-- `prior_crecida` SI cuenta como propia: es la tasa base historica que
-- calculamos nosotros sobre nuestra propia serie, no algo que alguien publique.
--
-- POR QUE GENERADA Y NO ESCRITA POR EL MOTOR
-- Misma razon que `senales_nombres` (migracion 116): hoy `core/probabilidad.py`
-- escribe `amenazas` desde un solo lugar, pero el dia que escriba desde dos, una
-- columna comun se desincroniza EN SILENCIO y la metrica de calibracion empieza
-- a mentir sobre que se calibro. Generada no puede. Y ademas hace el backfill de
-- las 1,01 M de filas existentes sin una pasada aparte.

BEGIN;

-- Las sub-senales de un fenomeno viven en `senales -> <fenomeno> -> 'senales'`,
-- que es un array de texto. La funcion las aplana todas.
CREATE OR REPLACE FUNCTION subsenales_amenaza(s jsonb)
RETURNS text[]
LANGUAGE sql
IMMUTABLE STRICT PARALLEL SAFE
AS $$
  SELECT COALESCE(array_agg(DISTINCT x), '{}'::text[])
    FROM jsonb_each(s) AS f(k, v),
         LATERAL jsonb_array_elements_text(
           CASE WHEN jsonb_typeof(v -> 'senales') = 'array'
                THEN v -> 'senales' ELSE '[]'::jsonb END) AS x
$$;

COMMENT ON FUNCTION subsenales_amenaza(jsonb) IS
  'Todas las sub-senales de una amenaza, aplanadas y sin repetir. IMMUTABLE '
  'porque la usa la columna generada `amenazas.solo_medicion`. Distinta de '
  '`nombres_senales`, que devuelve los FENOMENOS (lluvia, crecida...); esta '
  'devuelve las senales concretas (clima_nieve, rio_umbral, alerta_smn...).';


CREATE OR REPLACE FUNCTION amenaza_solo_medicion(s jsonb)
RETURNS boolean
LANGUAGE sql
IMMUTABLE STRICT PARALLEL SAFE
AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM unnest(subsenales_amenaza(s)) AS x
     WHERE x LIKE 'evento%'
        OR x IN ('bloqueo', 'cierre_confirmado', 'alerta_smn', 'pna_umbral')
  )
$$;

COMMENT ON FUNCTION amenaza_solo_medicion(jsonb) IS
  'true si NINGUNA sub-senal es un hecho que un tercero ya publico. Ver el '
  'encabezado de la migracion 130: `alerta_smn` y `pna_umbral` cuentan como '
  'reportado aunque parezcan medicion, y `prior_crecida` cuenta como propia.';

-- Reescribe la tabla (2,5 GB al 2026-08-21). El `statement_timeout` de la base
-- es 30 s: se sube SOLO aca, igual que la 116 y que
-- `probabilidad.reconstruir_match`.
SET LOCAL statement_timeout = '30min';

ALTER TABLE amenazas
  ADD COLUMN solo_medicion boolean
  GENERATED ALWAYS AS (amenaza_solo_medicion(senales)) STORED;

COMMENT ON COLUMN amenazas.solo_medicion IS
  'true = esta amenaza la infirio el motor a partir de MEDICION, sin que '
  'ninguna fuente reportara ni anunciara el hecho. Es lo unico que el sistema '
  'produce y que no existe en ninguna fuente: 8 % de las WATCH+ al 2026-08-21. '
  'Se calibra APARTE del relay, que tiene otra tasa base.';

-- El acceso natural: "las propias, WATCH+, de esta ventana". El indice es
-- parcial porque el 92 % restante no se consulta por aca.
CREATE INDEX IF NOT EXISTS ix_amenazas_solo_medicion
  ON amenazas (ventana_horas, calculado_en DESC)
  WHERE solo_medicion AND estado <> 'INFO';

COMMIT;
