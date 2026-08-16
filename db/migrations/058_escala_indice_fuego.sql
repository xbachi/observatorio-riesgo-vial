-- 058_escala_indice_fuego.sql
--
-- `indices_peligro_fuego` guardaba DOS escalas distintas en la misma columna.
--
-- ---------------------------------------------------------------------------
-- QUE SE AVERIGUO
-- ---------------------------------------------------------------------------
-- La migracion 052 dejo escrito que la regla `clase = 1 + #{umbral_i : fwi >=
-- umbral_i}` reproduce el `indice_de_peligro` publicado en las 312 filas de
-- `function = fun1` (0 discrepancias) y FALLA en 32 de las 48 filas de
-- `function = fun2` (12 estaciones patagonicas, cuarteto constante
-- [0, 30, 74, 83]). Se marco como "no auditable" y quedo sin explicar.
--
-- Ya esta explicado, y NO era un dato mal publicado. Se midio contra el archivo
-- historico del propio organismo (capa `Hosted/indices_estaciones`, 1.100.091
-- filas, consultada por AGREGADOS con `outStatistics` y `returnCountOnly` — no
-- se bajo una sola fila, no cuesta disco):
--
--   * `function` NO es una variante de calibracion: es **que funcion lee los
--     cuatro `umbral_*`**. Son dos indices distintos publicados en la misma
--     capa y en las mismas cuatro columnas.
--
--   * `fun1` (1.032.399 filas historicas, 78 estaciones, **76 cuartetos
--     distintos**) clasifica el **FWI** contra cuatro cortes PROPIOS de cada
--     estacion. Es lo que decia la 052 y sigue siendo cierto.
--
--   * `fun2` (67.692 filas, 13 estaciones, **UN SOLO cuarteto** para todas)
--     clasifica el **FFMC**, no el FWI, y los cuatro numeros no son cuatro
--     cortes: son parametros de otra funcion.
--
--         umbral_2 = 74  -> corte de FFMC  bajo | medio
--         umbral_3 = 83  -> corte de FFMC  medio | alto
--         umbral_1 = 30  -> corte de VIENTO en km/h (sube la banda media)
--         umbral_0 =  0  -> sin uso
--
--     Verificado sobre las 67.692 filas historicas:
--
--         ffmc <  74                    -> clase 1 :  7.404 / 7.404   (100,00 %)
--         74 <= ffmc < 83               -> clase 2 o 4 (nunca 1 ni 5)
--         ffmc >= 83                    -> clase 5 : 51.355 / 51.369  ( 99,97 %)
--         ffmc <  30                    -> clase 1 :    888 /   888   (100,00 %)
--         ffmc en [30, 74)              -> clase 1 :  6.516 / 6.516   (100,00 %)
--
--     Los dos ultimos renglones son la prueba de que 0 y 30 NO son cortes de
--     FFMC: si lo fueran, esas filas caerian en clases distintas. `fun2` no
--     emite la clase 3 NUNCA (0 filas en 67.692). La subida de la banda media
--     a clase 4 arranca en `viento >= 30` (minimo exacto 30,00 km/h en las 940
--     filas de clase 4) y aparece recien el 2024-02-07; la condicion secundaria
--     que decide cuales de las filas ventosas suben QUEDA SIN DETERMINAR (940
--     de 2.130). No importa para nada de lo que sigue: la clase 4 pesa menos
--     que la 5 y ambas terminan en cero.
--
-- O sea: NEUQUEN AERO en clase 5 con FWI 5,77 **es correcto**. Lo miramos
-- contra la variable equivocada. El FFMC de esa fila es 83,66 >= 83.
-- La regla `1 + #{umbral_i : fwi >= umbral_i}` aplicada a `fun2` no es una
-- verificacion que falla: es una pregunta que no corresponde hacer.
--
-- ---------------------------------------------------------------------------
-- EL PROBLEMA REAL, QUE SI ERA NUESTRO
-- ---------------------------------------------------------------------------
-- Las dos escalas se llaman igual (1..5) y NO significan lo mismo. Medido
-- sobre el mismo periodo (desde 2024-02-07, cuando `fun2` tomo su forma
-- actual):
--
--     clase 5 de fun1 :  49.000 / 386.452  = 12,68 % de los dias
--     clase 5 de fun2 :  41.578 /  56.510  = 73,58 % de los dias
--
-- La clase 5 de `fun2` se enciende **tres dias de cada cuatro, todo el anio**.
-- No es "peligro extremo": es el estado normal de la Patagonia medido con
-- FFMC. Y `reglas_probabilidad.yaml` le aplicaba el peso de la clase 5 de
-- `fun1` (0,12, el techo de la señal) porque la columna era la misma.
--
-- Ese es el origen exacto de los tres tramos de la RN22 en WATCH el
-- 2026-08-16: NEUQUEN AERO, clase 5 de `fun2`, aporte 0,108, en pleno
-- invierno patagonico. Y de otros 524 tramos con el mismo aporte.
--
-- ---------------------------------------------------------------------------
-- LA HOMOLOGACION, Y POR QUE NO ES UNA ESCALA INVENTADA
-- ---------------------------------------------------------------------------
-- No se recalcula ninguna clase ni se inventa un corte. Se traduce una escala
-- publicada a la otra escala publicada, usando la FRECUENCIA de cada clase en
-- el archivo del propio organismo, mismo periodo para las dos:
--
--     fun1: la clase >= 5 cubre el top 12,68 % de los dias
--           la clase >= 4 cubre el top 25,57 %
--           la clase >= 3 cubre el top 48,01 %
--           la clase >= 2 cubre el top 73,09 %
--
--     fun2: la clase 5 cubre el top  0,00 % .. 73,58 %
--           la clase 4 cubre el top 73,58 % .. 75,24 %
--           la clase 2 cubre el top 75,24 % .. 88,13 %
--           la clase 1 cubre el top 88,13 % ..100,00 %
--
-- **La clase 5 de `fun2` (top 73,58 %) es, con 0,5 puntos de diferencia, la
-- clase >= 2 de `fun1` (top 73,09 %).** Adentro de ese 73,58 % hay dias que en
-- `fun1` serian clase 5 y dias que serian clase 2, y `fun2` NO permite
-- distinguirlos: es una sola banda. Lo unico que se puede afirmar de TODAS las
-- filas de la clase 5 de `fun2` es el borde inferior de la banda, y ese borde
-- es la clase 2 de `fun1`.
--
-- Se toma el borde inferior y no el promedio a proposito. El promedio
-- (equivalente a clase 3) le pondria a los tres cuartos de los dias del anio
-- la probabilidad de un dia del cuarto superior, que es exactamente el
-- sobre-aviso que se esta corrigiendo.
--
--     fun2 clase 1 -> 1        fun2 clase 4 -> 2
--     fun2 clase 2 -> 1        fun2 clase 5 -> 2
--
-- Las clases 1 y 2 pesan CERO en `reglas_probabilidad.yaml`, y pesan cero por
-- el motivo que esta escrito ahi: "una señal que se enciende en todos lados no
-- informa nada". Una clase con 73,58 % de tasa base es el caso de manual. O
-- sea que `fun2` deja de aportar — no porque la descartemos por sospechosa,
-- sino porque su clase mas alta equivale a una clase que ya valia cero.
--
-- Mismo criterio que el umbral de Federacion en el INA y que las antorchas de
-- Vaca Muerta: el dato no se borra, se lo deja de leer como lo que no es.
--
-- REVERSIBLE: si el SNMF alguna vez parte la banda `ffmc >= 83` en tres (los
-- cortes canadienses 84 / 88 / 91), la tabla de homologacion cambia en
-- `sources/fwi/fuente.py` y la señal vuelve sola. Nada de esto toca el motor.
--
-- ---------------------------------------------------------------------------
-- QUE HACE ESTA MIGRACION
-- ---------------------------------------------------------------------------
-- `indice_publicado` = la clase del organismo, TAL CUAL, intocable.
-- `escala`           = con que funcion la calculo.
-- `indice_de_peligro`= la clase EN LA ESCALA COMUN (la de `fun1`), que es la
--                      que lee el motor. Para `fun1` es identica al publicado
--                      (312 de 360 filas no cambian ni un valor).
--
-- Se elige esto y no un "campo nuevo que el motor deberia leer" porque el
-- motor compara `indice_de_peligro` contra `peso_por_clase`, y una tabla de
-- pesos solo puede hablar de UNA escala. Poner dos escalas en la columna que
-- indexa esa tabla era el bug.

ALTER TABLE indices_peligro_fuego
    ADD COLUMN IF NOT EXISTS indice_publicado smallint,
    ADD COLUMN IF NOT EXISTS escala           text;

-- Backfill. Antes de esta migracion `indice_de_peligro` guardaba el publicado.
UPDATE indices_peligro_fuego
   SET indice_publicado = COALESCE(indice_publicado, indice_de_peligro),
       escala = COALESCE(escala, CASE funcion
                                     WHEN 'fun1' THEN 'fwi_estacion'
                                     WHEN 'fun2' THEN 'ffmc_patagonia'
                                 END);

-- La homologacion (ver arriba). Solo toca la escala patagonica.
UPDATE indices_peligro_fuego
   SET indice_de_peligro = CASE indice_publicado
                               WHEN 1 THEN 1
                               WHEN 2 THEN 1
                               WHEN 3 THEN 2   -- fun2 no la emite nunca; por si acaso
                               WHEN 4 THEN 2
                               WHEN 5 THEN 2
                           END
 WHERE escala = 'ffmc_patagonia'
   AND indice_publicado IS NOT NULL;

-- `indice_reproducible` era la respuesta a "¿los cuatro umbral_* reproducen la
-- clase si los leo como cortes de FWI?". En `ffmc_patagonia` esa pregunta no
-- corresponde: esas cuatro columnas no son cortes de FWI. `false` decia "se
-- verifico y no cierra"; lo correcto es `NULL`, "no aplica". Con esto el
-- contador `fuego_indice_no_auditable` del resumen deja de contar 422-527
-- amenazas por una verificacion que estaba mal planteada.
UPDATE indices_peligro_fuego
   SET indice_reproducible = NULL
 WHERE escala = 'ffmc_patagonia';

ALTER TABLE indices_peligro_fuego
    ALTER COLUMN indice_publicado SET NOT NULL;

ALTER TABLE indices_peligro_fuego
    DROP CONSTRAINT IF EXISTS indices_peligro_fuego_clase_publicada;
ALTER TABLE indices_peligro_fuego
    ADD CONSTRAINT indices_peligro_fuego_clase_publicada
        CHECK (indice_publicado BETWEEN 1 AND 5);

COMMENT ON COLUMN indices_peligro_fuego.indice_publicado IS
    'Clase 1..5 TAL COMO la publica el SNMF. Nunca se toca. Es lo que hay que '
    'mostrar cuando se cita al organismo y contra lo que se compara si alguna '
    'vez se le pregunta por que dice lo que dice.';
COMMENT ON COLUMN indices_peligro_fuego.escala IS
    'Con que funcion calculo el organismo la clase, y por lo tanto que '
    'significa: fwi_estacion (`function = fun1`, 78 estaciones, FWI contra 4 '
    'cortes propios de cada estacion) | ffmc_patagonia (`function = fun2`, 13 '
    'estaciones patagonicas, FFMC contra 74 y 83 + viento 30 km/h, cuarteto '
    'constante [0,30,74,83] para todas). NULL = funcion que todavia no '
    'estudiamos; ver la vista escalas_indice_fuego.';
COMMENT ON COLUMN indices_peligro_fuego.indice_de_peligro IS
    'Clase 1..5 EN LA ESCALA COMUN (la de fwi_estacion). Es la que lee el '
    'motor, porque `peso_por_clase` solo puede hablar de una escala. Para '
    'fwi_estacion es identica a indice_publicado. Para ffmc_patagonia es la '
    'homologacion por frecuencia (5 y 4 -> 2; 2 y 1 -> 1), porque la clase 5 '
    'de esa escala se enciende el 73,58 % de los dias y equivale a la clase '
    '>= 2 de la otra (73,09 %). Ver migracion 058.';
COMMENT ON COLUMN indices_peligro_fuego.indice_reproducible IS
    'Solo para escala = fwi_estacion: true si `1 + #(fwi >= umbral_i)` '
    'reproduce la clase publicada (312/312 el 2026-08-16). NULL en '
    'ffmc_patagonia: alli los umbral_* no son cortes de FWI y la pregunta no '
    'corresponde. NULL tambien cuando falta el FWI o algun umbral.';

CREATE INDEX IF NOT EXISTS ix_indices_peligro_fuego_escala
    ON indices_peligro_fuego (escala, indice_publicado);


-- ---------------------------------------------------------------------------
-- EL DETECTOR GENERICO
-- ---------------------------------------------------------------------------
-- No hay ninguna lista de 13 estaciones escrita a mano en ningun lado, ni acá
-- ni en la fuente. Lo que hay es esta vista, que contesta con datos y sin
-- ninguna constante elegida a dedo, y sirve igual el dia que aparezca una
-- `fun3`:
--
--   ¿La funcion calibra POR ESTACION? Se cuenta cuantos cuartetos distintos
--   publica cada `function` y sobre cuantas estaciones. Si calibra por
--   estacion, hay aproximadamente un cuarteto por estacion; si no calibra, hay
--   uno solo para todas y los cuatro numeros son otra cosa.
--
--       fun1 -> 68 cuartetos / 78 estaciones = 0,87 por estacion  (calibra)
--       fun2 ->  1 cuarteto  / 12 estaciones = 0,08 por estacion  (NO calibra)
--
--   (medido sobre las 360 filas de un dia; sobre el archivo completo de la
--   capa `indices_estaciones` da 76 cuartetos para `fun1` y 1 para `fun2`)
--
--   No hace falta un umbral: la separacion entre 0,87 y 0,08 es de un orden de
--   magnitud. (Un `cuarteto_compartido` a secas NO alcanzaba: entre las 78
--   estaciones de `fun1` hay pares que coinciden por redondeo, hasta 3.)
--
--   La segunda columna que hay que mirar es `pct_clase_maxima`: si la clase
--   mas alta de la escala se enciende en la mayoria de las filas, no informa
--   nada, mida lo que mida, y no puede pesar como la clase mas alta de una
--   escala que si discrimina.
--
-- Es el mismo tipo de deteccion que la del umbral sospechoso del INA: una
-- propiedad medible del dato, no un nombre en una lista.
CREATE OR REPLACE VIEW escalas_indice_fuego AS
WITH por_cuarteto AS (
    SELECT funcion, escala, umbral_0, umbral_1, umbral_2, umbral_3,
           count(DISTINCT codigo) AS estaciones
      FROM indices_peligro_fuego
     GROUP BY 1, 2, 3, 4, 5, 6
)
SELECT i.funcion,
       i.escala,
       count(DISTINCT i.codigo)                                 AS estaciones,
       count(*)                                                 AS filas,
       (SELECT count(*) FROM por_cuarteto c
         WHERE c.funcion IS NOT DISTINCT FROM i.funcion)        AS cuartetos_distintos,
       round((SELECT count(*)::numeric FROM por_cuarteto c
               WHERE c.funcion IS NOT DISTINCT FROM i.funcion)
             / nullif(count(DISTINCT i.codigo), 0), 2)          AS cuartetos_por_estacion,
       max(i.indice_publicado)                                  AS clase_maxima,
       round(100.0 * count(*) FILTER (
                 WHERE i.indice_publicado = (
                     SELECT max(j.indice_publicado)
                       FROM indices_peligro_fuego j
                      WHERE j.funcion IS NOT DISTINCT FROM i.funcion))
             / nullif(count(*), 0), 2)                          AS pct_clase_maxima,
       count(DISTINCT i.indice_publicado)                       AS clases_distintas
  FROM indices_peligro_fuego i
 GROUP BY i.funcion, i.escala;

COMMENT ON VIEW escalas_indice_fuego IS
    'Detector generico de escalas mezcladas en indices_peligro_fuego, sin '
    'ninguna lista de estaciones ni umbral elegido a dedo. '
    'cuartetos_por_estacion cerca de 1 = la funcion calibra sus cortes por '
    'estacion (fun1: 0,97). Cerca de 0 = un cuarteto unico para todas, o sea '
    'que los umbral_* NO son cortes por estacion y hay que averiguar que son '
    '(fun2: 0,08 — alli 74 y 83 son cortes de FFMC y 30 es un corte de viento '
    'en km/h). pct_clase_maxima alto = la clase mas alta no discrimina. '
    'Ver migracion 058.';


-- ---------------------------------------------------------------------------
-- Nota de la fuente
-- ---------------------------------------------------------------------------
UPDATE sources
   SET notas = 'SIN TOKEN: es la unica capa del portal minseg que contesta '
               'anonima, y por eso no se cae si se cae la credencial '
               'institucional. 360 filas exactas (90 estaciones x hoy + 3 dias '
               'de pronostico). Escribe en indices_peligro_fuego: NO genera '
               'observations ni events, un indice de peligro es una condicion '
               'y no un hecho reportado. OJO, LA CAPA PUBLICA DOS ESCALAS EN '
               'LAS MISMAS COLUMNAS: `function = fun1` (78 estaciones) '
               'clasifica el FWI contra 4 cortes propios de cada estacion; '
               '`function = fun2` (13 estaciones patagonicas, cuarteto '
               'constante [0,30,74,83]) clasifica el FFMC contra 74 y 83 mas '
               'un corte de viento de 30 km/h, y su clase 5 se enciende el '
               '73,58 % de los dias. Se guardan las dos tal cual en '
               'indice_publicado y se homologan a la escala comun en '
               'indice_de_peligro, que es lo que lee el motor. NO confundir '
               'con la capa indices_estaciones, que es el mismo indice con '
               '1.100.091 filas de archivo. Ver ingest/sources/fwi/FUENTE.md '
               'y db/migrations/058_escala_indice_fuego.sql.'
 WHERE clave = 'fwi';
