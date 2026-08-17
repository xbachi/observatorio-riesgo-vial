-- 089_fuente_pna.sql
--
-- Alta de `pna`: alturas de río de la Prefectura Naval Argentina, capa
-- `Hosted/DSIG_Altura_Rios/FeatureServer/0` del portal SINAME (MinSeg).
--
-- ===========================================================================
-- POR QUÉ TABLA PROPIA Y NO `niveles_rio` / `estaciones_hidro`
-- ===========================================================================
-- `niveles_rio` (verificado con `\d niveles_rio` el 2026-08-17) NO tiene
-- columna `fuente`: distingue ANA de todo lo demás por `pais` (default 'BR')
-- y guarda `nivel_cm` con `codigo_estacion` como identidad. PNA no calza ahí
-- sin inventar una columna que hoy no existe, y la capa trae su PROPIO umbral
-- por puerto (`alerta`, `evacuacion`) al lado del dato -- que es justo lo que
-- `estaciones_hidro` reserva para catálogos con `operador` propio ('ina',
-- 'ana'), no para una medición con umbral embebido en cada fila. Se sigue la
-- decisión explícita de la tarea: no calza ⇒ tabla propia.
--
-- ===========================================================================
-- CONTRATO VERIFICADO 2026-08-17 (spike en vivo, `ClienteSiname`, CON token)
-- ===========================================================================
-- URL directa funcionó tal cual, sin el proxy de `docs/fuentes_portal_minseg.md`:
--
--   https://gis.minseg.gob.ar/server/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer/0
--
-- 90 features, sin paginar (`maxRecordCount` no se alcanza). Campos reales
-- (bastante distintos de lo supuesto en la tarea, ver mapeo en FUENTE.md):
--
--   puerto, cod_puerto, rio, estado (CRECE/BAJA/ESTAC./S/E.), registro,
--   anterior (= "registro_precedente"), variacion, alerta, evacuacion,
--   tiempo (horas entre lecturas: 12 la mayoría, 24 las 4 represas/estaciones
--   brasileñas), fecha/fecha_utc (instante del registro), fecha_anterior/
--   fecha_anterior_utc, fh_actualizacion (sello del lote, igual en las 90
--   filas), maxima/minima/media/fecha_maxima/fecha_minima (estadística
--   histórica del puerto, se queda en el crudo de `raw_documents`, no se
--   persiste acá), latitud, longitud, objectid.
--
-- `cod_puerto` y `objectid` son ambos únicos sobre las 90 filas (verificado);
-- se usa `cod_puerto` como `id_externo` por ser el código operativo de PNA
-- (más estable que un `objectid` de ArcGIS, que la capa puede renumerar).
--
-- 86 de los 90 puertos son argentinos; 4 son brasileños aguas arriba del
-- Iguazú/Alto Paraná (CAXIA, REPRESA ITAIPU, REPRESA CAPANEMA, GUAYRA) --
-- mismo rol de anticipación que las estaciones de `ana`, por eso `pais`.
--
-- Unidad de `registro`/`alerta`/`evacuacion`/`anterior`: NO está declarada
-- por el servicio. Por la magnitud de los valores (hasta ~208 en la represa
-- de Itaipú, órdenes de un metro en los puertos chicos del Delta) son metros
-- sobre el cero de la regla de CADA puerto, igual que ANA (ver
-- `sources/ana/FUENTE.md`, "cero local y arbitrario"): los valores absolutos
-- NO son comparables entre puertos, sólo la tendencia de cada serie contra
-- sí misma y contra SU PROPIO umbral. Se guardan tal cual publica PNA, sin
-- convertir a cm (a diferencia de `niveles_rio.nivel_cm`): esta tabla no
-- comparte columna con esa, así que no hay beneficio en imitar su unidad y sí
-- riesgo de inventar una conversión no verificada.
--
-- ===========================================================================
-- LA TABLA
-- ===========================================================================
CREATE TABLE IF NOT EXISTS alturas_pna (
    id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- `cod_puerto` de la capa, como texto. Identidad natural del puerto/
    -- estación de PNA (único sobre las 90 filas verificado 2026-08-17).
    id_externo             text NOT NULL,
    estacion               text NOT NULL,   -- `puerto`
    rio                    text,
    pais                   text NOT NULL DEFAULT 'AR',

    lat                    double precision,
    lon                    double precision,
    geom                   geography(POINT, 4326),

    -- Metros sobre el cero de la regla del puerto (cero local, no comparable
    -- entre puertos). Ver nota de unidad arriba.
    registro               numeric(10, 3),
    registro_precedente    numeric(10, 3),  -- `anterior`
    variacion              numeric(10, 3),  -- delta publicado por PNA, informativo

    -- Umbrales oficiales de ESTE puerto, publicados en la misma fila (a
    -- diferencia de `estaciones_hidro`, donde el umbral vive en el catálogo
    -- separado de la medición). `sources/pna/umbrales.py` los clasifica sin
    -- mezclarse con esta migración: la regla es código, no SQL.
    alerta                 numeric(10, 3),
    evacuacion             numeric(10, 3),

    -- Texto de tendencia TAL CUAL lo publica PNA (CRECE/BAJA/ESTAC./S/E.).
    -- Se guarda además de que `sources/pna/umbrales.py` calcula su PROPIA
    -- tendencia (signo de registro - registro_precedente): son dos lecturas
    -- independientes, la de PNA queda de auditoría/contraste, nunca se pisan.
    estado_pna             text,

    -- Horas entre esta lectura y la anterior (`tiempo`: 12 la mayoría de los
    -- puertos, 24 las estaciones/represas brasileñas). Sirve para juzgar
    -- cuán stale es un `registro` sin adivinar la cadencia esperada.
    horas_entre_lecturas   smallint,

    -- Instante de ESTE registro (`fecha_utc`, ya en UTC). Distinto de
    -- `emitido_en`: `medido_en` es cuándo se tomó la lectura en el puerto.
    medido_en              timestamptz NOT NULL,

    -- Cuándo el sistema de PNA tocó por última vez el LOTE completo
    -- (`fh_actualizacion`, idéntico en las 90 filas de una misma consulta).
    -- Es la marca de publicación del snapshot, no de la lectura individual.
    emitido_en             timestamptz NOT NULL,

    capturado_en           timestamptz NOT NULL DEFAULT now(),

    UNIQUE (id_externo, medido_en)
);

CREATE INDEX IF NOT EXISTS ix_alturas_pna_geom ON alturas_pna USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_alturas_pna_estacion_medido
    ON alturas_pna (id_externo, medido_en DESC);

COMMENT ON TABLE alturas_pna IS
    'MEDICIÓN (no hecho reportado ni inferencia): alturas de río de la '
    'Prefectura Naval Argentina, capa DSIG_Altura_Rios del portal SINAME. '
    'No genera observations ni events. Umbral embebido por fila (alerta/'
    'evacuacion), clasificado por sources/pna/umbrales.py. Ver '
    'ingest/sources/pna/FUENTE.md.';

COMMENT ON COLUMN alturas_pna.registro IS
    'Metros sobre el cero de la regla del puerto (cero LOCAL, no declarado '
    'por el servicio, no comparable entre puertos). Ver FUENTE.md.';

COMMENT ON COLUMN alturas_pna.estado_pna IS
    'Tendencia tal cual la publica PNA (CRECE/BAJA/ESTAC./S/E.), de '
    'auditoría. La tendencia que usa el motor la calcula '
    'sources/pna/umbrales.py::tendencia() a partir de registro/'
    'registro_precedente, independiente de este campo.';

-- ===========================================================================
-- ALTA DE LA FUENTE
-- ===========================================================================
-- Canal protegido de SINAME (mismo criterio que smn_alertas/smn_acp/rutas_ra/
-- pasos_gna/fwi/snmf/aparcaderos en la migración 085): acceso institucional
-- para el fin por el que se otorgó, no licencia de reuso comercial ni de
-- redistribución.
--
-- 60 min: mismo orden de magnitud que `ana` (otra medición hidrológica de
-- baja frecuencia real, ventana de 3 días) y suficiente margen sobre la
-- cadencia observada de la propia capa (12/24 h entre lecturas por puerto).
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                      corredores, frecuencia_minutos, activa, notas,
                      licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('pna',
     'Prefectura Naval Argentina - Alturas de río (SINAME)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/DSIG_Altura_Rios/FeatureServer/0',
     '{}', 60, true,
     'Capa DSIG_Altura_Rios del portal SINAME (MinSeg), con token de '
     'ClienteSiname; URL directa funciona sin el proxy de '
     'fuentes_portal_minseg.md. MEDICIÓN pura: extraer() siempre devuelve '
     '[], las 90 filas (86 puertos argentinos + 4 estaciones/represas '
     'brasileñas del Iguazú/Alto Paraná) van a `alturas_pna` vía '
     'persistir_extra, upsert por (id_externo=cod_puerto, medido_en). '
     'Umbral alerta/evacuacion viene embebido por puerto; clasificado por '
     'sources/pna/umbrales.py. No genera observations ni events. Ver '
     'ingest/sources/pna/FUENTE.md.',
     'SINAME - acceso institucional (Res. 225/2023 Art. 8), sin licencia '
     'pública declarada', true, 'requiere_autorizacion', 'requiere_autorizacion')
ON CONFLICT (clave) DO NOTHING;
