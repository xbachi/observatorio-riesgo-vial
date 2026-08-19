-- 107 — `cobertura_red` deja de recalcular en cada lectura dos cosas que ya
-- están calculadas: qué tramo tiene clima cerca y si el tramo tuvo alguna señal.
--
-- QUÉ SE MIDIÓ ANTES DE TOCAR NADA (2026-08-19, en caliente, base con la 104
-- aplicada y `ANALYZE amenazas` recién corrido)
-- ============================================================================
-- `uv run cli.py cobertura` tardaba **43,1 s**. Lee `cobertura_red` TRES veces
-- (el resumen, las peores rutas y el corte por provincia) más `cobertura_fuentes`.
-- La consulta del resumen sola: **11,6 s**. Desagregada por CTE:
--
--   * `con_amenaza`  — **8,5 s**.  Seq scan de las 720.892 filas de `amenazas`
--                      + `Unique` sobre las 1.649.403 de `amenaza_evidencia`
--                      (2,9 s sólo eso) para contestar un booleano.
--   * `con_clima`    — 0,6 s.  Semi-join `EXISTS` contra `puntos_clima`.
--   * `con_mojon`    — 0,65 s.
--
-- ⚠️ La revisión que originó este arreglo (A-13) atribuía los 28–43 s al
-- `EXISTS` espacial de `con_clima` ("se estima rows=7, real 20.282 → nested loop
-- con 412 M filas descartadas"). La MISESTIMACIÓN existe y está confirmada
-- (el planner dice rows=3, la realidad son 10.141 por worker), pero el semi-join
-- corta en el primer punto que cumple, así que cuesta 0,6 s y no 30. **El que
-- cuesta es `con_amenaza`.** Se arreglan los dos, y se deja escrito cuál era
-- cuál para que nadie vuelva a optimizar el barato.
--
-- 1. `tiene_clima`: MATERIALIZADO, NO CALCULADO
-- ============================================================================
-- "¿este tramo tiene un punto de clima a menos de 30 km?" es función pura de dos
-- catálogos que casi no cambian: `red_vial` (20.345 tramos fijos) y
-- `puntos_clima` (2.718 posiciones, la grilla nacional de 0,35° más las
-- estaciones de `tiepre`). Es exactamente el caso de la migración 074: si el
-- resultado no depende de cuándo se pregunte, no hay razón para recalcularlo en
-- cada lectura.
--
-- Se mantiene con TRIGGERS y nunca desde Python, por la misma razón que
-- `evento_tramo` y `event_revisiones`: se escribe en la MISMA transacción que
-- cambia el dato del que depende, así que no hay ventana en la que la pantalla
-- muestre una cobertura vieja como si fuera de ahora. Y las dos direcciones
-- están cubiertas —un punto nuevo y un tramo nuevo—, que es lo que hace que el
-- orden de carga de una base nueva no importe.
--
-- El `ST_DWithin` va sobre `geography` SIN cast, con el lado indexado (`red_vial`
-- o `puntos_clima`, según la dirección) del lado que puede usar su GiST.
--
-- 2. `tuvo_senal`: LA MISMA PREGUNTA, SIN EL JOIN DE 1,6 MILLONES DE FILAS
-- ============================================================================
-- `tuvo_senal` era `bool_or(ev.amenaza_id IS NOT NULL)` contra un
-- `SELECT DISTINCT amenaza_id FROM amenaza_evidencia`. Pero una amenaza tiene
-- filas de evidencia si y sólo si tuvo aportes, y tiene aportes si y sólo si su
-- desglose `senales` no está vacío: `evaluar_tramo` devuelve `None` cuando no
-- hay ningún aporte, y las lecturas verdes se filtran a los fenómenos que ya
-- están en el desglose. O sea que la respuesta ya estaba en una columna de
-- `amenazas`, en la misma pasada que los otros tres agregados.
--
-- VERIFICADO, no deducido: `bool_or(a.senales <> '{}'::jsonb)` da el MISMO valor
-- que el join en los 14.238 tramos con amenazas — **0 diferencias** (la consulta
-- de comparación está abajo, en el bloque de verificación, y corre en esta misma
-- migración). Costo: de 8,5 s a **1,8 s**, y sin tocar `amenaza_evidencia`.
--
-- Y desde A-4 la distinción importa MÁS que antes, no menos: `amenaza_de_cierre`
-- escribe filas con `senales = '{}'` y cero evidencia (una fila que dice "este
-- tramo dejó de tener señal"). Las dos formas la excluyen igual, que es lo
-- correcto: una ausencia declarada no es una señal.
--
-- QUÉ NO CAMBIA
-- ============================================================================
-- Las 18 columnas, su orden, su tipo y su valor. `CREATE OR REPLACE VIEW` sólo
-- admite agregar al final, así que un cambio de forma haría fallar la migración
-- sola; el de valor lo verifica el bloque del final.

SET LOCAL statement_timeout = '10min';

-- ---------------------------------------------------------------------------
-- El catálogo materializado
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tramo_clima (
    tramo_id  bigint PRIMARY KEY REFERENCES red_vial(id) ON DELETE CASCADE,
    -- Cuándo se estableció. No participa de ninguna consulta: está para poder
    -- contestar "¿esto se recalculó después del último `red-vial cargar`?" sin
    -- tener que deducirlo.
    visto_en  timestamptz NOT NULL DEFAULT now()
);

comment on table tramo_clima is
    'Tramos con al menos un punto de `puntos_clima` a 30 km o menos. Es el '
    '`tiene_clima` de `cobertura_red`, materializado (migración 107): función '
    'pura de dos catálogos casi fijos, mantenida por trigger en las dos '
    'direcciones (punto nuevo y tramo nuevo), nunca desde Python.';

-- Dirección 1: llega un punto de clima nuevo. Marca todos los tramos que
-- alcanza. `puntos_clima` sólo recibe INSERT (su clave es la posición, y una
-- posición nueva nunca llega por el `DO UPDATE` de un upsert), así que no hay
-- caso de UPDATE ni de DELETE que atender.
CREATE OR REPLACE FUNCTION tramo_clima_por_punto() RETURNS trigger AS $$
BEGIN
    INSERT INTO tramo_clima (tramo_id)
    SELECT rv.id
      FROM red_vial rv
     WHERE rv.geom IS NOT NULL
       AND ST_DWithin(rv.geom, NEW.geom, 30000)
    ON CONFLICT (tramo_id) DO NOTHING;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_puntos_clima_tramo ON puntos_clima;
CREATE TRIGGER tr_puntos_clima_tramo
    AFTER INSERT ON puntos_clima
    FOR EACH ROW
    EXECUTE FUNCTION tramo_clima_por_punto();

-- Dirección 2: cambia la red. `red-vial cargar` reemplaza los tramos, y sin
-- esto el catálogo quedaría hablando de una traza que ya no existe. Se resuelve
-- por tramo y no por lote a propósito: es el mismo criterio que el trigger de
-- match (074), y una consulta GiST por tramo son ~0,06 ms — una recarga completa
-- de los 20.345 tramos cuesta ~1,2 s, una sola vez.
--
-- El DELETE del `ELSE` es lo que hace que la relación sea una FUNCIÓN y no una
-- acumulación: si a un tramo se le saca la geometría, deja de tener clima.
CREATE OR REPLACE FUNCTION tramo_clima_por_tramo() RETURNS trigger AS $$
BEGIN
    IF NEW.geom IS NOT NULL AND EXISTS (
        SELECT 1 FROM puntos_clima p WHERE ST_DWithin(NEW.geom, p.geom, 30000)
    ) THEN
        INSERT INTO tramo_clima (tramo_id) VALUES (NEW.id)
        ON CONFLICT (tramo_id) DO NOTHING;
    ELSE
        DELETE FROM tramo_clima WHERE tramo_id = NEW.id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_red_vial_clima ON red_vial;
CREATE TRIGGER tr_red_vial_clima
    AFTER INSERT OR UPDATE OF geom ON red_vial
    FOR EACH ROW
    EXECUTE FUNCTION tramo_clima_por_tramo();

-- Carga inicial: exactamente el `EXISTS` que hacía la vista.
INSERT INTO tramo_clima (tramo_id)
SELECT rv.id
  FROM red_vial rv
 WHERE rv.geom IS NOT NULL
   AND EXISTS (SELECT 1 FROM puntos_clima p WHERE ST_DWithin(rv.geom, p.geom, 30000))
ON CONFLICT (tramo_id) DO NOTHING;

-- ---------------------------------------------------------------------------
-- La vista, con las mismas columnas y los mismos valores
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW cobertura_red AS
with con_mojon as (
    select distinct rv.id
      from red_vial rv
      join mojones_km m
        on m.ruta = rv.ruta
       and m.km >= rv.km_desde
       and m.km <= rv.km_hasta
),
-- `con_amenaza` en UNA pasada sobre `amenazas` y sin tocar `amenaza_evidencia`.
-- Ver arriba por qué `senales <> '{}'` responde exactamente lo mismo que el join
-- que había (verificado: 0 diferencias en 14.238 tramos) y por qué eso sigue
-- siendo cierto —y más importante— desde que existen las filas de cierre de A-4.
con_amenaza as (
    select a.tramo_id,
           count(*)                                                as amenazas,
           max(a.calculado_en)                                     as ultima_amenaza,
           count(*) filter (where a.estado <> 'INFO')               as amenazas_no_info,
           bool_or(a.senales <> '{}'::jsonb)                        as tuvo_senal
      from amenazas a
     group by a.tramo_id
)
select rv.id                       as tramo_id,
       rv.ruta,
       rv.km_desde,
       rv.km_hasta,
       rv.jurisdiccion,
       rv.provincia,
       rv.origen,
       rv.geom is not null         as tiene_geom,
       rv.km_oficial,
       cm.id is not null           as tiene_mojones,
       -- Antes: `EXISTS (… ST_DWithin(rv.geom, p.geom, 30000))` recalculado en
       -- cada lectura. Ahora una fila en `tramo_clima`, que dice lo mismo.
       tc.tramo_id is not null     as tiene_clima,
       rv.tmda is not null         as tiene_tmda,
       coalesce(ce.eventos, 0)     as eventos_cerca,
       coalesce(ca.amenazas, 0)    as amenazas_calculadas,
       coalesce(ca.amenazas_no_info, 0) as amenazas_no_info,
       ca.ultima_amenaza,
       coalesce(ca.tuvo_senal, false)   as tuvo_senal,
       (rv.geom is not null)::int
       + (cm.id is not null)::int
       + (tc.tramo_id is not null)::int
       + (rv.tmda is not null)::int
       + coalesce(ca.tuvo_senal, false)::int as capas_presentes
  from red_vial rv
  left join tramo_clima tc on tc.tramo_id = rv.id
  left join con_mojon cm   on cm.id = rv.id
  left join (select et.tramo_id as id, count(distinct et.event_id) as eventos
               from evento_tramo et group by et.tramo_id) ce on ce.id = rv.id
  left join con_amenaza ca on ca.tramo_id = rv.id;

comment on view cobertura_red is
    'Qué capas tiene cada tramo de la red. Desde la 107 no recalcula nada '
    'espacial: `tiene_clima` sale de `tramo_clima` (mantenida por trigger) y '
    '`tuvo_senal` de `amenazas.senales` en la misma pasada que los otros '
    'agregados, sin tocar `amenaza_evidencia`.';

-- ---------------------------------------------------------------------------
-- Verificación de una sola vez (no una constraint)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_dif    bigint;
    v_faltan bigint;
BEGIN
    -- (a) `tramo_clima` dice exactamente lo mismo que el `EXISTS` espacial que
    -- reemplaza, en los dos sentidos.
    SELECT count(*) INTO v_dif FROM (
        SELECT rv.id FROM red_vial rv
         WHERE rv.geom IS NOT NULL
           AND EXISTS (SELECT 1 FROM puntos_clima p WHERE ST_DWithin(rv.geom, p.geom, 30000))
        EXCEPT SELECT tramo_id FROM tramo_clima
        UNION ALL
        SELECT tramo_id FROM tramo_clima
        EXCEPT
        SELECT rv.id FROM red_vial rv
         WHERE rv.geom IS NOT NULL
           AND EXISTS (SELECT 1 FROM puntos_clima p WHERE ST_DWithin(rv.geom, p.geom, 30000))
    ) d;
    IF v_dif <> 0 THEN
        RAISE EXCEPTION 'tramo_clima difiere del ST_DWithin en % tramos', v_dif;
    END IF;

    -- (b) `tuvo_senal` por `senales` da lo mismo que por `amenaza_evidencia`.
    -- Es la afirmación que justifica sacar el join, así que se verifica contra
    -- los datos reales de esta base y no se deja como razonamiento. Es la parte
    -- cara de la migración (~40 s sobre 720.892 amenazas y 1.649.403 filas de
    -- evidencia) y por eso está el `statement_timeout` de arriba.
    WITH por_evidencia AS (
        SELECT a.tramo_id, bool_or(ev.amenaza_id IS NOT NULL) AS t
          FROM amenazas a
          LEFT JOIN (SELECT DISTINCT amenaza_id FROM amenaza_evidencia) ev
                 ON ev.amenaza_id = a.id
         GROUP BY a.tramo_id
    ), por_senales AS (
        SELECT a.tramo_id, bool_or(a.senales <> '{}'::jsonb) AS t
          FROM amenazas a GROUP BY a.tramo_id
    )
    SELECT count(*) INTO v_dif
      FROM por_evidencia e FULL JOIN por_senales s USING (tramo_id)
     WHERE e.t IS DISTINCT FROM s.t;
    IF v_dif <> 0 THEN
        RAISE EXCEPTION 'tuvo_senal difiere en % tramos entre `senales` y `amenaza_evidencia`', v_dif;
    END IF;

    -- (c) la vista sigue teniendo las 18 columnas de siempre.
    SELECT count(*) INTO v_faltan FROM (
        SELECT unnest(ARRAY['tramo_id','ruta','km_desde','km_hasta','jurisdiccion',
                            'provincia','origen','tiene_geom','km_oficial',
                            'tiene_mojones','tiene_clima','tiene_tmda',
                            'eventos_cerca','amenazas_calculadas','amenazas_no_info',
                            'ultima_amenaza','tuvo_senal','capas_presentes']) AS c
        EXCEPT
        SELECT column_name FROM information_schema.columns WHERE table_name = 'cobertura_red'
    ) f;
    IF v_faltan <> 0 THEN
        RAISE EXCEPTION 'cobertura_red perdió % columnas', v_faltan;
    END IF;
END $$;
