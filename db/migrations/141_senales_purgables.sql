-- 141_senales_purgables.sql
--
-- LA EXPLICACION DE UN "NO PASA NADA" NO ES LA PREDICCION.
--
-- LO MEDIDO (2026-08-23)
--     amenazas          3.412 MB / 1.420.037 filas
--       INFO            1.381.849 filas (97,3 %)
--         senales       1.868 MB
--         resto jsonb     488 MB
--       o sea 2,36 GB --- el 69 % de la tabla --- explicando tramos donde no
--       pasaba nada.
--     escritas hoy      206.433 INFO, y acelerando: 108k -> 155k -> 206k en
--                       tres dias. ~290 MB/dia.
--     libre en disco    57 GB
--
-- El proyecto ya tomo EXACTAMENTE esta decision una vez, para `amenaza_evidencia`
-- (`job_purgar_evidencia`, `dias_evidencia_info: 30`), y la tomo despues de que
-- esa tabla LLENARA EL DISCO el 2026-08-21. El razonamiento esta escrito en
-- `config/reglas_probabilidad.yaml`: "la evidencia es la explicacion, no la
-- prediccion; para medir si la amenaza acerto alcanza con `amenazas`". Palabra
-- por palabra, ese argumento vale para `amenazas.senales` de los INFO.
--
-- `job_espacio_en_disco` dice que `amenazas` "necesita una decision humana, no
-- una automatica". Esta es esa decision, y NO es borrar amenazas: la fila queda
-- entera --- `probabilidad`, `estado`, `tramo_id`, `ventana_horas`,
-- `calculado_en`, `version_reglas`, `senales_nombres`, `solo_medicion` ---. Lo
-- unico que se va es el parrafo que explica por que un tramo estaba tranquilo
-- hace un mes. El backtest no lee `senales`: lee la serie de predicciones.
--
-- POR QUE HACE FALTA ESTA MIGRACION Y NO ALCANZA UN UPDATE
-- `solo_medicion` y `senales_nombres` son columnas GENERADAS desde `senales`:
--
--     solo_medicion    amenaza_solo_medicion(senales)
--     senales_nombres  nombres_senales(senales)
--
-- Vaciar `senales` las vaciaria tambien, y esas dos SI se usan: `senales_nombres`
-- lo lee toda la pantalla de amenazas (`web/lib/consultas.ts`, que enumera
-- columnas justamente para no traer `senales`), y `solo_medicion` es la metrica
-- de cuanto de lo que decimos es propio (118 de 1.893 WATCH+ el 2026-08-21).
--
-- Se convierten en columnas normales conservando su valor (`DROP EXPRESSION`,
-- PG13+) y pasan a mantenerse con un TRIGGER --- mismo patron y mismo motivo que
-- `event_revisiones`, `evento_tramo` y `amenaza_vigente`: se escribe en la MISMA
-- transaccion, asi que no hay ventana donde el nombre no coincida con la senal.
--
-- Las dos columnas se sueltan en UN SOLO `ALTER TABLE`: son dos reescrituras de
-- 3,4 GB si se hacen por separado.

SET LOCAL statement_timeout = '30min';

ALTER TABLE amenazas
    ALTER COLUMN solo_medicion   DROP EXPRESSION,
    ALTER COLUMN senales_nombres DROP EXPRESSION;

-- El trigger que reemplaza a la expresion generada. BEFORE, para escribir sobre
-- NEW sin un segundo UPDATE.
CREATE OR REPLACE FUNCTION amenazas_derivadas_de_senales() RETURNS trigger AS $$
BEGIN
    -- ⚠️ Se recalcula SOLO si `senales` tiene contenido. Con `senales = '{}'`
    -- --- que es como queda una fila purgada --- se DEJAN los valores que ya
    -- tenia, en vez de pisarlos con el vacio que la funcion devolveria.
    --
    -- Sin esta guarda la purga se comeria las dos columnas que la migracion
    -- existe para salvar, que seria exactamente el bug que vino a evitar.
    IF NEW.senales IS NOT NULL AND NEW.senales <> '{}'::jsonb THEN
        NEW.solo_medicion   := amenaza_solo_medicion(NEW.senales);
        NEW.senales_nombres := nombres_senales(NEW.senales);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_amenazas_derivadas ON amenazas;
CREATE TRIGGER tr_amenazas_derivadas
    BEFORE INSERT OR UPDATE OF senales ON amenazas
    FOR EACH ROW EXECUTE FUNCTION amenazas_derivadas_de_senales();

-- La purga. Por lotes y devolviendo cuantas toco, igual que
-- `purgar_evidencia_amenazas`: un UPDATE de 1,38 M filas de una sola vez deja
-- 1,38 M tuplas muertas y duplica la tabla justo cuando el problema es el
-- espacio.
CREATE OR REPLACE FUNCTION purgar_senales_info(dias integer, lote integer DEFAULT 50000)
RETURNS integer AS $$
DECLARE
    tocadas integer;
BEGIN
    WITH viejas AS (
        SELECT id FROM amenazas
         WHERE estado = 'INFO'
           AND senales <> '{}'::jsonb
           AND calculado_en < now() - make_interval(days => dias)
         LIMIT lote
    )
    UPDATE amenazas a
       SET senales = '{}'::jsonb,
           -- `composicion` y `procedencia` son el mismo parrafo explicativo y
           -- otros 488 MB. Nadie los lee para un INFO viejo.
           --
           -- `procedencia` es NOT NULL, asi que va a `'{}'` y no a NULL: la
           -- columna dice "de donde salio cada aporte" y un objeto vacio es
           -- "de ninguno", que es exactamente lo que queda cuando no hay
           -- aportes guardados. NULL habria significado "no lo sabemos".
           composicion = NULL,
           procedencia = '{}'::jsonb
      FROM viejas v
     WHERE a.id = v.id;
    GET DIAGNOSTICS tocadas = ROW_COUNT;
    RETURN tocadas;
END;
$$ LANGUAGE plpgsql;

COMMENT ON FUNCTION purgar_senales_info IS
    'Vacia el jsonb explicativo (`senales`, `composicion`, `procedencia`) de las '
    'amenazas INFO mas viejas que `dias`. NO borra filas: la serie de '
    'predicciones que lee el backtest queda intacta, igual que `senales_nombres` '
    'y `solo_medicion`, que pasaron a mantenerse por trigger. Mismo criterio que '
    '`purgar_evidencia_amenazas`, escrito despues de que la evidencia llenara el '
    'disco el 2026-08-21.';
