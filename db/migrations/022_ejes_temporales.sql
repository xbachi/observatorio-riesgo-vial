-- 022_ejes_temporales.sql
--
-- Separa los tres ejes temporales que hasta ahora vivian mezclados en
-- `vigencia_desde` / `vigencia_hasta`:
--
--   1. CUANDO PASA EL FENOMENO  -> `ocurrido_desde` / `ocurrido_hasta`
--   2. CUANDO LO PUBLICO LA FUENTE -> `publicado_en`
--   3. CUANDO LO SUPIMOS NOSOTROS  -> ya existia y NO se toca:
--      `raw_documents.capturado_en`, `observations.creado_en`,
--      `events.primera_vez_visto` / `events.ultima_actualizacion`.
--
-- El problema: cada fuente escribia en `vigencia_desde` una cosa distinta
-- (TomTom el inicio real del incidente; SMN una ventana pronosticada a 24-48 h;
-- Vialidad Nacional / Cordoba / rutas.ar / GNA la fecha de publicacion del
-- parte). Como `events.vigencia_desde = min(...)` de sus observaciones, el
-- evento consolidado heredaba un valor sin semantica unica. Eso rompia la
-- metrica de anticipacion (mezclaba lag de publicacion con anticipacion real).
--
-- `naturaleza_ventana` dice que representa la ventana `ocurrido_*`:
--   observada     el fenomeno esta pasando o ya paso; la ventana es un hecho.
--   anunciada     ventana oficial anunciada de antemano (feriados, restricciones).
--   pronosticada  ventana de pronostico, puede no cumplirse (alertas SMN).
--   desconocida   la fuente no permite saberlo (o solo publica fecha de parte).
--
-- Precedencia al consolidar un evento (ver `core/dedup.py::naturaleza_mas_fuerte`):
--   observada > anunciada > pronosticada > desconocida
-- Criterio: gana la ventana con mayor certeza de cumplirse. Una ventana
-- observada es un hecho; una anunciada la fija quien corta la ruta; una
-- pronosticada depende del clima; `desconocida` es ausencia de informacion y
-- nunca puede ganarle a algo informado.
--
-- DEPRECADOS: `vigencia_desde` / `vigencia_hasta` en ambas tablas se conservan
-- solo por compatibilidad con el dashboard (`web/`). No usarlos para metricas
-- nuevas: no tienen semantica unica. Se van a borrar cuando `web/` migre a
-- `ocurrido_*` / `publicado_en`.

DO $$ BEGIN
    CREATE TYPE naturaleza_ventana AS ENUM (
        'observada',
        'anunciada',
        'pronosticada',
        'desconocida'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

ALTER TABLE observations
    ADD COLUMN IF NOT EXISTS ocurrido_desde     timestamptz,
    ADD COLUMN IF NOT EXISTS ocurrido_hasta     timestamptz,
    ADD COLUMN IF NOT EXISTS publicado_en       timestamptz,
    ADD COLUMN IF NOT EXISTS naturaleza_ventana naturaleza_ventana
        NOT NULL DEFAULT 'desconocida';

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS ocurrido_desde     timestamptz,
    ADD COLUMN IF NOT EXISTS ocurrido_hasta     timestamptz,
    ADD COLUMN IF NOT EXISTS publicado_en       timestamptz,
    ADD COLUMN IF NOT EXISTS naturaleza_ventana naturaleza_ventana
        NOT NULL DEFAULT 'desconocida';

COMMENT ON COLUMN observations.ocurrido_desde IS
    'Inicio del fenomeno (real, anunciado o pronosticado). NULL si la fuente solo publica la fecha del parte.';
COMMENT ON COLUMN observations.ocurrido_hasta IS
    'Fin del fenomeno. NULL si la fuente no lo dice (lo cierra marcar_vencidos).';
COMMENT ON COLUMN observations.publicado_en IS
    'Cuando la fuente publico/actualizo el dato. No es cuando lo capturamos (eso es creado_en).';
COMMENT ON COLUMN observations.naturaleza_ventana IS
    'Que representa ocurrido_desde/hasta: observada|anunciada|pronosticada|desconocida.';
COMMENT ON COLUMN observations.vigencia_desde IS
    'DEPRECADO: semantica ambigua segun la fuente. Usar ocurrido_desde o publicado_en.';
COMMENT ON COLUMN observations.vigencia_hasta IS
    'DEPRECADO: semantica ambigua segun la fuente. Usar ocurrido_hasta.';

COMMENT ON COLUMN events.ocurrido_desde IS
    'Minimo de ocurrido_desde de sus observaciones.';
COMMENT ON COLUMN events.ocurrido_hasta IS
    'Maximo de ocurrido_hasta de sus observaciones.';
COMMENT ON COLUMN events.publicado_en IS
    'Publicacion mas temprana entre sus observaciones.';
COMMENT ON COLUMN events.naturaleza_ventana IS
    'Naturaleza mas fuerte entre sus observaciones (observada > anunciada > pronosticada > desconocida).';
COMMENT ON COLUMN events.vigencia_desde IS
    'DEPRECADO: solo para compatibilidad con el dashboard. Usar ocurrido_desde.';
COMMENT ON COLUMN events.vigencia_hasta IS
    'DEPRECADO: solo para compatibilidad con el dashboard. Usar ocurrido_hasta.';

CREATE INDEX IF NOT EXISTS ix_observations_ocurrido_desde
    ON observations (ocurrido_desde);
CREATE INDEX IF NOT EXISTS ix_observations_naturaleza
    ON observations (naturaleza_ventana);
CREATE INDEX IF NOT EXISTS ix_events_ocurrido_desde
    ON events (ocurrido_desde);

-- ---------------------------------------------------------------------------
-- Migracion de datos existentes.
--
-- Regla por `sources.clave` (una fila por fuente; las fuentes que todavia no
-- existen simplemente no matchean y quedan con el default 'desconocida'):
--
--   FUENTES DE FENOMENO -> el valor actual de vigencia_* pasa a ocurrido_*
--     tomtom             observada     `startTime` es el inicio del incidente.
--     smn_alertas        pronosticada  ventana `dateN` de la alerta (24-48 h).
--     fadeeac            anunciada     ventana de restriccion por feriado.
--     dvba               anunciada     la nota trae fecha propia del corte.
--
--   FUENTES DE PUBLICACION -> el valor actual pasa a publicado_en y
--   ocurrido_desde queda NULL (la fuente no dice cuando empieza el hecho)
--     rutas_ra           `last_edited_date` de la capa.
--     vialidad_nacional  fecha de actualizacion del parte.
--     vialidad_cordoba   fila FECHA del parte (solo dia).
--     vialidad_santa_fe  idem (parte provincial).
--     pasos_*            marca de la capa de GNA (dias de atraso).
--
--   RESTO (medios, futuras) -> se conserva en ocurrido_* con naturaleza
--   'desconocida': el texto habla del hecho, pero no sabemos que tipo de
--   ventana es. Es la opcion honesta: no perdemos el dato ni le inventamos
--   semantica.
-- ---------------------------------------------------------------------------

WITH regla (clave, eje, naturaleza) AS (
    VALUES
        ('tomtom',                'fenomeno',    'observada'),
        ('smn_alertas',           'fenomeno',    'pronosticada'),
        ('fadeeac',               'fenomeno',    'anunciada'),
        ('dvba',                  'fenomeno',    'anunciada'),
        ('vialidad_buenos_aires', 'fenomeno',    'anunciada'),
        ('rutas_ra',              'publicacion', 'desconocida'),
        ('vialidad_nacional',     'publicacion', 'desconocida'),
        ('vialidad_cordoba',      'publicacion', 'desconocida'),
        ('vialidad_santa_fe',     'publicacion', 'desconocida'),
        ('pasos_ar',              'publicacion', 'desconocida'),
        ('pasos_gna',             'publicacion', 'desconocida'),
        ('pasos_cl',              'publicacion', 'desconocida')
)
UPDATE observations o
   SET ocurrido_desde = CASE WHEN r.eje = 'fenomeno' THEN o.vigencia_desde END,
       ocurrido_hasta = CASE WHEN r.eje = 'fenomeno' THEN o.vigencia_hasta END,
       publicado_en   = CASE WHEN r.eje = 'publicacion' THEN o.vigencia_desde END,
       naturaleza_ventana = r.naturaleza::naturaleza_ventana
  FROM sources s
  JOIN regla r ON r.clave = s.clave
 WHERE s.id = o.source_id;

-- Resto de las fuentes: se conserva la ventana, sin afirmar su naturaleza.
UPDATE observations o
   SET ocurrido_desde = o.vigencia_desde,
       ocurrido_hasta = o.vigencia_hasta
 WHERE o.ocurrido_desde IS NULL
   AND o.publicado_en IS NULL
   AND (o.vigencia_desde IS NOT NULL OR o.vigencia_hasta IS NOT NULL);

-- Eventos: se reconsolidan desde sus observaciones, con el mismo criterio que
-- `core/dedup.py::recalcular_evento`. Los eventos que ya no tienen ninguna
-- observacion quedan con NULL / 'desconocida' (no hay de donde derivarlos).
WITH consolidado AS (
    SELECT o.event_id,
           min(o.ocurrido_desde) AS ocurrido_desde,
           max(o.ocurrido_hasta) AS ocurrido_hasta,
           min(o.publicado_en)   AS publicado_en,
           (ARRAY['desconocida', 'pronosticada', 'anunciada', 'observada'])[
               max(CASE o.naturaleza_ventana
                       WHEN 'observada'    THEN 4
                       WHEN 'anunciada'    THEN 3
                       WHEN 'pronosticada' THEN 2
                       ELSE 1
                   END)
           ] AS naturaleza
      FROM observations o
     WHERE o.event_id IS NOT NULL
     GROUP BY o.event_id
)
UPDATE events e
   SET ocurrido_desde = c.ocurrido_desde,
       ocurrido_hasta = c.ocurrido_hasta,
       publicado_en   = c.publicado_en,
       naturaleza_ventana = c.naturaleza::naturaleza_ventana
  FROM consolidado c
 WHERE c.event_id = e.id;
