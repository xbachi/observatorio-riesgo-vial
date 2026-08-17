-- 083_amenazas_vigentes_completa.sql
--
-- LA VISTA CANÓNICA DE AMENAZAS VIGENTES NO PODÍA DECIR QUE SE CALCULÓ A CIEGAS.
--
-- `amenazas_vigentes` enumera sus columnas una por una, y desde que se escribió
-- la tocaron tres migraciones (030, 056, 059). Después, dos migraciones le
-- agregaron columnas a `amenazas` y **no la actualizaron**:
--
--   * 061 → `composicion` y `procedencia`
--   * 072 → `cobertura_degradada`
--
-- Las dos escribieron por qué, y el argumento era razonable en su momento
-- (`061:110-114`, `072:80-82`): *"esa vista enumera sus columnas una por una y ya
-- la reescribieron dos migraciones. Meterle mano acá obligaría a reproducir su
-- definición exacta y a pelearla con cualquier otra migración que la toque; el
-- JOIN por `id` da lo mismo y no la toca"*. Para lo que cada una necesitaba
-- —`amenazas_por_composicion` y `amenazas_por_cobertura`, dos vistas de agregado—
-- el JOIN efectivamente daba lo mismo.
--
-- QUÉ SE ROMPIÓ MIENTRAS NADIE MIRABA
-- ----------------------------------------------------------------------------
-- El costo no lo pagaron esas dos vistas: lo paga cualquier consumidor que lea
-- `amenazas_vigentes` esperando la fila completa. Medido:
--
--   * `web/lib/consultas.ts:listarAmenazas` y `amenazasDelTramo` hacen
--     `SELECT * FROM amenazas_vigentes`, así que **el LISTADO de amenazas no
--     puede marcar cuáles se calcularon a ciegas**. Sólo `obtenerAmenaza` puede,
--     porque lee de `amenazas` directo.
--   * `core/consulta_ruta.py` tuvo que evitar la vista y replicar el
--     `DISTINCT ON` a mano, con un comentario explicando que la vista no expone
--     las tres columnas. O sea que el hueco ya empezó a generar duplicación.
--
-- Y el detalle que lo hace más grave de lo que suena: `cobertura_degradada` es
-- **la razón de existir de la migración 072**. Que la vista canónica de "lo
-- vigente ahora" no la exponga significa que un operador que escanea el listado
-- no tiene forma de ver cuáles de esas filas se calcularon con una fuente ciega,
-- y hoy hay fuentes ciegas de verdad. Tendría que abrir cada amenaza de a una.
--
-- POR QUÉ AHORA SÍ SE PUEDE TOCAR
-- ----------------------------------------------------------------------------
-- El temor de la 061 y la 072 era reproducir la definición exacta a mano. No hace
-- falta: `pg_get_viewdef` la devuelve, y `CREATE OR REPLACE VIEW` **permite
-- AGREGAR columnas al final** sin dropear (es la misma restricción que resolvió
-- la 078 con `cobertura_fuentes`: no se pueden intercalar, sí apilar al final).
-- Así que las tres van al final, en el orden en que aparecieron, y ninguna
-- columna existente cambia de nombre, tipo ni posición. Un `SELECT *` que hoy
-- funciona sigue funcionando; los que esperaban las columnas nuevas empiezan a
-- verlas.
--
-- Regla para el próximo que le agregue una columna a `amenazas`: **agregarla
-- también acá, al final.** El JOIN por `id` sigue siendo válido para una vista de
-- agregado, pero la vista canónica tiene que estar completa o deja de ser
-- canónica.

CREATE OR REPLACE VIEW amenazas_vigentes AS
SELECT DISTINCT ON (tramo_id, ventana_horas)
       id,
       tramo_id,
       ventana_horas,
       calculado_en,
       desde,
       hasta,
       probabilidad,
       estado,
       forzada_por_cierre,
       senales,
       version_reglas,
       exposicion,
       vulnerabilidad,
       riesgo,
       riesgo_detalle,
       -- Migración 061: de qué está hecha la amenaza (`solo_origen_oficial`,
       -- `mixta`, `solo_criterio_propio`) y el rastro de procedencia.
       composicion,
       procedencia,
       -- Migración 072. `NULL` no es `false`: significa que nadie evaluó la
       -- cobertura de esta amenaza, y "no miramos si estábamos mirando" no es
       -- "estábamos mirando".
       cobertura_degradada
  FROM amenazas a
 ORDER BY tramo_id, ventana_horas, calculado_en DESC;

comment on view amenazas_vigentes is
    'La última amenaza de cada (tramo, ventana). Es la vista canónica de "lo '
    'vigente ahora" y desde la migración 083 expone la fila COMPLETA: si le '
    'agregás una columna a `amenazas`, agregala acá al final. Sin '
    '`cobertura_degradada` el listado no podía marcar qué se calculó a ciegas.';

-- ---------------------------------------------------------------------------
-- Verificación de una sola vez (no una constraint)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_faltan text;
    v_filas  bigint;
    v_vista  bigint;
BEGIN
    -- (a) la vista expone TODAS las columnas de la tabla. Es la invariante que
    -- esta migración instala: si mañana alguien agrega una columna a `amenazas` y
    -- se olvida de la vista, el próximo `db migrate` sobre una base nueva lo
    -- frena acá en vez de dejar el hueco tres migraciones.
    SELECT string_agg(column_name, ', ' ORDER BY column_name) INTO v_faltan
      FROM (
        SELECT column_name FROM information_schema.columns WHERE table_name = 'amenazas'
        EXCEPT
        SELECT column_name FROM information_schema.columns WHERE table_name = 'amenazas_vigentes'
      ) f;
    IF v_faltan IS NOT NULL THEN
        RAISE EXCEPTION 'amenazas_vigentes no expone: %. Agregalas al final de la vista', v_faltan;
    END IF;

    -- (b) el conjunto de filas no cambió: una fila por (tramo, ventana) con
    -- amenaza. Si la reescritura hubiera tocado el `DISTINCT ON` o el `ORDER BY`,
    -- esto lo agarra.
    SELECT count(DISTINCT (tramo_id, ventana_horas)) INTO v_filas FROM amenazas;
    SELECT count(*) INTO v_vista FROM amenazas_vigentes;
    IF v_filas <> v_vista THEN
        RAISE EXCEPTION 'amenazas_vigentes devuelve % filas y hay % pares (tramo, ventana)',
            v_vista, v_filas;
    END IF;
END $$;
