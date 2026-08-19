-- 109_alturas_pna_medido_en.sql
--
-- Toda la serie `alturas_pna` está 3 h adelantada. Se corrige en su lugar,
-- fila por fila, contra el crudo del que salió cada una.
--
-- ===========================================================================
-- QUÉ PASÓ
-- ===========================================================================
-- La capa `DSIG_Altura_Rios` (Prefectura vía SINAME) publica el instante de
-- cada lectura en DOS columnas, las dos en epoch ms **UTC**:
--
--   * `fecha`      — el instante real de la lectura.
--   * `fecha_utc`  — `fecha + 3 h`. El productor ya convirtió de hora argentina
--                    a UTC y dejó las dos versiones; el nombre del campo hizo
--                    que nosotros convirtiéramos de nuevo.
--
-- `sources/pna/fuente.py:196` leía `fecha_utc`, así que cada fila entró con
-- `medido_en = lectura + 3 h`. Verificado contra la página oficial de
-- Prefectura el 2026-08-19 (contenidosweb.prefecturanaval.gob.ar/alturas):
--
--   | puerto     | `fecha` | `fecha_utc` | la página dice | lo que guardábamos |
--   |------------|---------|-------------|----------------|--------------------|
--   | TIGRE      | 14:00Z  | 17:00Z      | 19/AUG 11:00   | 14:00 ART          |
--   | CORRIENTES | 03:00Z  | 06:00Z      | 19/AUG 00:00   | 03:00 ART          |
--
-- 14:00Z ES 11:00 ART: `fecha` coincide con la página y `fecha_utc` no. Los dos
-- síntomas que lo delataron en la base: **1 fila con `medido_en > now()`**
-- (TIGRE, capturada 12:01 ART con una medición fechada 14:00 ART) y **3 filas
-- con `emitido_en < medido_en`**, o sea una lectura emitida antes de medirse.
--
-- ===========================================================================
-- POR QUÉ SE CORRIGE CONTRA EL CRUDO Y NO CON UN `- INTERVAL '3 hours'` SECO
-- ===========================================================================
-- Un UPDATE global de −3 h da hoy exactamente el mismo resultado (medido: los
-- 362 pares `(fecha, fecha_utc)` de los 23 crudos de `pna` cumplen
-- `fecha_utc = fecha + 3 h`, sin una sola excepción). Pero tiene un modo de
-- falla feo y silencioso: **depende del orden del despliegue**. Si el scheduler
-- llega a correr con el código ya arreglado antes de que se aplique esta
-- migración, esas filas nuevas —que serían correctas— quedarían corridas 3 h
-- para atrás, y ningún chequeo posterior lo notaría.
--
-- Reconstruir el valor desde el crudo no tiene ese problema:
--
--   * Es **idempotente**: después de correr, `medido_en` vale `fecha` y ya no
--     empareja con ningún `fecha_utc`, así que una segunda corrida no toca nada.
--   * Es **independiente del orden**: una fila escrita por el código arreglado
--     ya tiene `medido_en = fecha` y no entra al UPDATE.
--   * Es **verificable**: se corrige sólo lo que se puede identificar contra la
--     evidencia que sí guardamos. `raw_documents` no se borra nunca (CLAUDE.md),
--     así que el crudo del que salió cada fila sigue ahí.
--
-- Y **se corrige en vez de borrar y reprocesar** por dos razones:
--   1. `capturado_en` es la única columna que dice cuándo vimos por primera vez
--      cada lectura. Borrar y reprocesar la reescribiría desde
--      `raw_documents.capturado_en`; hoy daría lo mismo, pero la corrección no
--      debería depender de que los 23 crudos sigan estando.
--   2. Borrar obliga a 23 reprocesos a mano para no dejar la tabla vacía.
--
-- `emitido_en` NO se toca: sale de `fh_actualizacion`, que es un epoch
-- independiente y correcto. El código tiene un fallback `emitido_en =
-- medido_en` para cuando ese campo falta, y si se hubiera usado habría que
-- corregirlo también; medido antes de escribir esto, **0 de 362 filas** tienen
-- `emitido_en = medido_en`: el fallback nunca se activó.
--
-- Volumen al momento de escribir esto: 362 filas (2026-08-16 al 19), 362
-- reconocidas contra el crudo, **0 ambiguas**. `alturas_pna` todavía no
-- alimenta ni al motor ni al dashboard (GAP 4 de la auditoría de paridad), así
-- que no hay ninguna inferencia calculada sobre los valores viejos que haya que
-- invalidar.

BEGIN;

-- El par `(cod_puerto, fecha, fecha_utc)` tal como lo publicó la fuente, sacado
-- de los crudos de `pna`. `contenido_texto` es el `json.dumps` de la lista de
-- atributos, así que cada elemento del array es una fila de la capa.
CREATE TEMP TABLE pna_pares ON COMMIT DROP AS
SELECT DISTINCT
       (e ->> 'cod_puerto')                                AS id_externo,
       to_timestamp((e ->> 'fecha')::bigint / 1000.0)      AS fecha,
       to_timestamp((e ->> 'fecha_utc')::bigint / 1000.0)  AS fecha_utc
  FROM raw_documents rd
  JOIN sources s ON s.id = rd.source_id AND s.clave = 'pna'
 CROSS JOIN LATERAL jsonb_array_elements(rd.contenido_texto::jsonb) AS e
 WHERE e ->> 'cod_puerto' IS NOT NULL
   AND e ->> 'fecha'      IS NOT NULL
   AND e ->> 'fecha_utc'  IS NOT NULL;

CREATE INDEX ON pna_pares (id_externo, fecha_utc);
CREATE INDEX ON pna_pares (id_externo, fecha);

UPDATE alturas_pna a
   SET medido_en = p.fecha
  FROM pna_pares p
 WHERE a.id_externo = p.id_externo
   AND a.medido_en  = p.fecha_utc
   -- Abstención ante ambigüedad: si el `medido_en` que tiene la fila también
   -- es una `fecha` legítima de ese puerto, no se puede saber si está corrida o
   -- si ya la escribió el código arreglado. Hoy no pasa en ninguna de las 362
   -- filas; si algún día pasa, la fila se deja como está y la verificación de
   -- abajo lo va a mostrar en vez de corromperla en silencio.
   AND NOT EXISTS (
       SELECT 1 FROM pna_pares q
        WHERE q.id_externo = a.id_externo
          AND q.fecha      = a.medido_en
   );

-- Verificación: después de la corrección no puede quedar ninguna lectura
-- medida en el futuro, ni medida después de que la capturáramos, ni emitida
-- antes de medirse. Si queda alguna, el defecto era otro y hay que mirarlo
-- antes de dar esto por bueno.
DO $$
DECLARE
    futuras     bigint;
    post_captura bigint;
    invertidas  bigint;
BEGIN
    SELECT count(*) FILTER (WHERE medido_en > now()),
           count(*) FILTER (WHERE medido_en > capturado_en),
           count(*) FILTER (WHERE emitido_en < medido_en)
      INTO futuras, post_captura, invertidas
      FROM alturas_pna;
    IF futuras > 0 OR post_captura > 0 OR invertidas > 0 THEN
        RAISE EXCEPTION
            'alturas_pna: quedan % fila(s) con medido_en futuro, % medidas '
            'después de capturarlas y % con emitido_en anterior a medido_en',
            futuras, post_captura, invertidas;
    END IF;
END $$;

COMMIT;
