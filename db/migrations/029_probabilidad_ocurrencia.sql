-- 029_probabilidad_ocurrencia.sql
--
-- Separa CREENCIA de PROBABILIDAD. Hasta hoy `events.confianza` mezclaba dos
-- preguntas distintas en un solo numero:
--
--   confianza               ¿le creo a este reporte?  (quien lo dice, cuantos
--                           lo dicen, hace cuanto, si alguien lo contradice)
--   probabilidad_ocurrencia ¿va a pasar / sigue pasando el hecho?
--
-- No son la misma magnitud y no se derivan una de la otra: una fuente oficial
-- muy creible puede anunciar algo que probablemente no ocurra (una ventana de
-- obra que se suspende), y una fuente mediocre puede reportar algo que ya esta
-- ocurriendo con certeza. Mezclarlas hace que el numero no signifique nada:
-- 0.60 podia ser "fuente media que afirma" o "fuente muy confiable de un hecho
-- improbable".
--
-- ---------------------------------------------------------------------------
-- POR QUE UNA COLUMNA NUEVA Y NO SEGUIR USANDO confianza_extraccion
-- ---------------------------------------------------------------------------
-- Hoy la unica probabilidad real del sistema es `probabilityOfOccurrence` de
-- TomTom (certain / probable / risk_of / improbable), que viaja metida en
-- `observations.confianza_extraccion` por falta de campo propio. En TODAS las
-- demas fuentes ese mismo campo significa otra cosa: que tan segura esta la
-- extraccion de haber leido bien el texto. El parche que sostiene la ambiguedad
-- es la lista `fuentes_probabilidad_ocurrencia: [tomtom]` de
-- `ingest/config/confianza.yaml`, leida por `core/dedup.probabilidad_de_ocurrencia`.
-- Un campo por significado elimina el parche: cualquier fuente nueva que
-- publique una probabilidad la escribe donde corresponde, sin tocar una lista.
--
-- ---------------------------------------------------------------------------
-- CONSOLIDACION A NIVEL EVENTO: MAXIMO, NO PROMEDIO
-- ---------------------------------------------------------------------------
-- `events.probabilidad_ocurrencia` = max() sobre las observaciones que LA
-- INFORMAN (las que la dejan NULL no votan). Maximo y no promedio porque la
-- lectura mas afirmativa es la que manda: si una fuente dice "esto es seguro" y
-- otra "no informa", promediar castigaria el hecho por el silencio de la
-- segunda. Es el mismo criterio que ya usa `core/dedup.probabilidad_de_ocurrencia`.
-- NULL en el evento = ninguna fuente informa probabilidad. NULL NO es 0 ni 1:
-- es ausencia de informacion y el motor de probabilidad debe tratarlo asi (ver
-- `ingest/core/probabilidad.py`, que ante NULL no aplica factor).
--
-- ---------------------------------------------------------------------------
-- LO QUE ESTA MIGRACION **NO** HACE (queda pendiente, a proposito)
-- ---------------------------------------------------------------------------
-- 1. `sources/tomtom/fuente.py` sigue escribiendo `probabilityOfOccurrence` en
--    `confianza_extraccion`. Tiene que pasar a escribir en
--    `probabilidad_ocurrencia` y poner en `confianza_extraccion` la confianza
--    real de la extraccion (TomTom es API estructurada: 1.00).
-- 2. `core/confianza.py` / `core/dedup.probabilidad_de_ocurrencia` siguen
--    leyendo `confianza_extraccion` filtrando por
--    `fuentes_probabilidad_ocurrencia`. Tienen que leer la columna nueva, y esa
--    lista del YAML se puede borrar.
-- Ninguna de esas dos cosas se toca aca porque son archivos de otro agente en
-- esta tanda. La migracion deja el campo creado y con los datos ya cargados,
-- asi que el cambio de codigo es un reemplazo de columna, sin backfill.

ALTER TABLE observations
    ADD COLUMN IF NOT EXISTS probabilidad_ocurrencia numeric(3, 2);

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS probabilidad_ocurrencia numeric(3, 2);

DO $$ BEGIN
    ALTER TABLE observations
        ADD CONSTRAINT observations_probabilidad_rango
        CHECK (probabilidad_ocurrencia IS NULL
               OR (probabilidad_ocurrencia >= 0 AND probabilidad_ocurrencia <= 1));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    ALTER TABLE events
        ADD CONSTRAINT events_probabilidad_rango
        CHECK (probabilidad_ocurrencia IS NULL
               OR (probabilidad_ocurrencia >= 0 AND probabilidad_ocurrencia <= 1));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

COMMENT ON COLUMN observations.probabilidad_ocurrencia IS
    'Probabilidad, segun ESTA fuente, de que el hecho ocurra o persista [0,1]. '
    'NULL = la fuente no informa probabilidad (que NO es lo mismo que 0). '
    'No confundir con confianza_extraccion, que mide si leimos bien el dato.';

COMMENT ON COLUMN events.probabilidad_ocurrencia IS
    'Maximo de probabilidad_ocurrencia entre las observaciones que la informan. '
    'NULL = ninguna fuente la informa. Es una magnitud DISTINTA de `confianza`: '
    'confianza = creencia en que el reporte es cierto; esta = chance de que el '
    'hecho ocurra o persista.';

CREATE INDEX IF NOT EXISTS ix_events_probabilidad_ocurrencia
    ON events (probabilidad_ocurrencia)
    WHERE probabilidad_ocurrencia IS NOT NULL;

-- ---------------------------------------------------------------------------
-- BACKFILL: TomTom
-- ---------------------------------------------------------------------------
-- Es seguro porque para las observaciones de `tomtom` el valor guardado en
-- `confianza_extraccion` YA ES la probabilidad y nada mas que eso: lo escribe
-- `sources/tomtom/mapeo.mapear_confianza`, que traduce
--   certain -> 1.00 | probable -> 0.80 | risk_of -> 0.60 | improbable -> 0.40
-- No se copia ninguna otra fuente: en el resto el campo significa otra cosa.
--
-- LIMITACION CONOCIDA, que este backfill NO puede reparar: `mapear_confianza`
-- devuelve 0.60 tambien cuando TomTom NO manda `probabilityOfOccurrence`. O sea
-- que un 0.60 backfilleado puede ser un "risk_of" real o un "la API no dijo
-- nada". Son indistinguibles a esta altura porque el crudo ya se proceso; el
-- dato original sigue en `raw_documents` para quien quiera reconstruirlo. A
-- partir del cambio en `fuente.py` (pendiente, ver arriba) la ausencia tiene
-- que quedar NULL y no 0.60.
UPDATE observations o
   SET probabilidad_ocurrencia = o.confianza_extraccion
  FROM sources s
 WHERE s.id = o.source_id
   AND s.clave = 'tomtom'
   AND o.confianza_extraccion IS NOT NULL
   AND o.probabilidad_ocurrencia IS NULL;

-- Consolidacion a nivel evento con el mismo criterio que va a usar
-- `recalcular_evento`: maximo entre las observaciones que la informan.
WITH consolidado AS (
    SELECT event_id, max(probabilidad_ocurrencia) AS prob
      FROM observations
     WHERE event_id IS NOT NULL
       AND probabilidad_ocurrencia IS NOT NULL
     GROUP BY event_id
)
UPDATE events e
   SET probabilidad_ocurrencia = c.prob
  FROM consolidado c
 WHERE c.event_id = e.id
   AND e.probabilidad_ocurrencia IS DISTINCT FROM c.prob;
