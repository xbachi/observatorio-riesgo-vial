-- 116: los NOMBRES de las señales, materializados al lado del jsonb.
--
-- `/amenazas` lista las ~15.000 amenazas vigentes de una ventana y de cada una
-- muestra qué señales aportaron —los nombres, nunca el detalle—. Eso se
-- resolvía leyendo `senales` fila por fila:
--
--     COALESCE((SELECT array_agg(k ORDER BY k)
--                 FROM jsonb_object_keys(v.senales) AS k), '{}')
--
-- Medido el 2026-08-20 sobre 857.498 filas: la consulta entera tarda 3,1–4,2 s
-- y sin esa expresión 1,15 s. Los 2 s no son ni el `ORDER BY` (quitarlo no
-- cambia nada) ni descomprimir el jsonb (rendirlo a texto cuesta 0,3 s): son
-- el SubPlan, que Postgres re-evalúa por fila y que vuelve a materializar el
-- varlena de `senales` en cada una de las 15.024 vueltas. Cualquier variante
-- escalar paga lo mismo (`jsonb_path_query_array` midió 3,4 s).
--
-- Por eso la lista de nombres se guarda como columna y no se calcula al leer:
-- lo que la pantalla necesita son ~20 bytes de `text[]`, y el promedio de
-- `senales` es 1,5 kB (máximo 3,7 kB). Es GENERATED ... STORED y no una
-- columna común a propósito: el motor (`core/probabilidad.py`) escribe
-- `amenazas` desde un solo lugar hoy, pero el día que escriba desde dos, una
-- columna común se desincroniza en silencio y la pantalla miente sobre qué
-- señal originó una amenaza. Generada, no puede.
--
-- El orden alfabético queda dentro de la función y no en cada consulta: es la
-- forma en que la UI las muestra, y `jsonb_object_keys` devuelve el orden
-- interno del binario (longitud, después bytes), que es estable pero no es el
-- que nadie espera leer.

CREATE OR REPLACE FUNCTION nombres_senales(s jsonb)
RETURNS text[]
LANGUAGE sql
IMMUTABLE STRICT PARALLEL SAFE
AS $$
  SELECT COALESCE(array_agg(k ORDER BY k), '{}'::text[])
    FROM jsonb_object_keys(s) AS k
$$;

COMMENT ON FUNCTION nombres_senales(jsonb) IS
  'Los nombres de las señales de una amenaza, ordenados. IMMUTABLE porque la '
  'usa la columna generada `amenazas.senales_nombres`.';

-- Reescribe la tabla (1 GB al 2026-08-20). El `statement_timeout` de la base
-- es 30 s: se sube SÓLO acá, igual que hace `probabilidad.reconstruir_match`.
SET LOCAL statement_timeout = '20min';

ALTER TABLE amenazas
  ADD COLUMN senales_nombres text[]
  GENERATED ALWAYS AS (nombres_senales(senales)) STORED;

COMMENT ON COLUMN amenazas.senales_nombres IS
  'Nombres de las claves de `senales`, ordenados. Es lo único que lee el '
  'listado; el detalle sigue en `senales` y sólo lo abre `/amenazas/[id]`.';

-- La vista enumera sus columnas, así que la nueva no aparece sola. Se agrega
-- al final: `CREATE OR REPLACE VIEW` sólo admite APPEND.
CREATE OR REPLACE VIEW amenazas_vigentes AS
  SELECT DISTINCT ON (tramo_id, ventana_horas)
         id, tramo_id, ventana_horas, calculado_en, desde, hasta,
         probabilidad, estado, forzada_por_cierre, senales, version_reglas,
         exposicion, vulnerabilidad, riesgo, riesgo_detalle, composicion,
         procedencia, cobertura_degradada, senales_nombres
    FROM amenazas a
   WHERE calculado_en >= (now() - '24:00:00'::interval)
   ORDER BY tramo_id, ventana_horas, calculado_en DESC;
