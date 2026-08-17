-- 090_presas.sql
--
-- ORSEP: catálogo de presas (`presas` + `tramo_presa`, estático) y medición
-- operativa (`niveles_presa`), y REAPERTURA de la fuente `orsep`.
--
-- ===========================================================================
-- EL SPIKE CAMBIA LA CONCLUSIÓN DE `sources/orsep/FUENTE.md`
-- ===========================================================================
-- `sources/orsep/FUENTE.md` (2026-08-16) concluyó, con evidencia sólida, que
-- "no hay ninguna forma HTTP de obtener el caudal erogado de las presas
-- argentinas" -- verificado contra el dominio propio de ORSEP (caído,
-- redirigido sin backend), el portal `argentina.gob.ar/orsep` (secciones
-- regionales en 404) y `datos.gob.ar` (sin recurso útil).
--
-- Esa conclusión seguía siendo cierta para la web PÚBLICA. Lo que no se había
-- mirado es el portal SINAME (`gis.minseg.gob.ar`), y ahí la capa
-- `Hosted/ORSEP_Presas/FeatureServer/0` (spike 2026-08-17, `ClienteSiname`,
-- CON token; 21 features) tiene exactamente los campos que se buscaban:
-- `caudal_erogado_total__qe_`, `caudal_de_aporte__qa_`, `nivel_de_embalse`,
-- `tendencia`, `estado`, con valores DISTINTOS por presa (no es un catálogo
-- de nombres: Futaleufú trae `caudal_erogado = "220,26"` y `estado = "normal"`,
-- Florentino Ameghino trae `"S/D"` y `"N/C"`). Es la rama "viva" de la
-- decisión de la tarea, no la rama "estática 2023".
--
-- MATIZ QUE HAY QUE DEJAR ESCRITO: las 21 filas comparten EXACTAMENTE la
-- misma `fecha` (2025-06-01) y `ultima_fecha` (2025-06-02) -- un solo lote,
-- no 21 lecturas independientes. Medido el 2026-08-17, ese lote tiene **más
-- de un año**. No es un semáforo operativo en vivo: es un valor real que
-- alguien carga a mano de tanto en tanto (la copia hermana
-- `Hosted/ORSEPpresas/FeatureServer/0`, con `last_edited_date` 2023-11-13 y
-- `fecha` 2022-07-27, confirma que el patrón es "recarga manual esporádica",
-- no "stream muerto"). `sources/orsep/fuente.py` va a re-consultar la capa
-- con `frecuencia_minutos = 1440` (diaria) y, hasta que ORSEP toque el lote
-- de nuevo, cada corrida va a upsertear las MISMAS 21 filas sin generar
-- ninguna nueva en `niveles_presa` (mismo `medido_en`, `ON CONFLICT`
-- silencioso): es el comportamiento correcto, no un bug.
--
-- TAMPOCO son las 31 presas fiscalizadas que lista `sources/orsep/FUENTE.md`:
-- esta capa trae 21, con al menos dos fusiones evidentes ("Barreales - Loma
-- de la Lata" junta dos nombres del registro; "Mari Menuco - P. Banderita"
-- junta otros dos) y tres nombres que NO están en el registro de 31 (`Cabra
-- Corral`, `El Tunal`, `El Cadillal`). No se investiga esa discrepancia acá:
-- se deja anotada porque cualquier conteo "21 de 31" sería falso sin
-- resolverla. Salto Grande y Yacyretá siguen sin aparecer (confirma lo ya
-- sabido: son binacionales, no fiscalizadas por ORSEP).
--
-- Sigue siendo cierto lo que importaba de la conclusión anterior: NO hay
-- endpoint HTTP público. El dato existe por el canal protegido de SINAME
-- (Res. 225/2023), así que `reuso_comercial`/`redistribucion` quedan
-- `requiere_autorizacion`, igual que `smn_alertas`/`rutas_ra`/`fwi` (migración 085).
--
-- ===========================================================================
-- CATÁLOGO: `presas` + `tramo_presa`, MISMO PATRÓN QUE `volcanes` (087)
-- ===========================================================================
CREATE TABLE IF NOT EXISTS presas (
    id                              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre                          text NOT NULL,
    rio                             text,
    regional                        text,   -- regional ORSEP: Norte/Cuyo Centro/Comahue/Patagonia
    geom                            geography(POINT, 4326) NOT NULL,
    nro_orsep                       integer,  -- `nro` de la capa, identidad interna de ORSEP

    -- Cotas de DISEÑO (referencia estática, no cambian corrida a corrida).
    -- Unidad: metros (msnm por la magnitud de los valores reales, no
    -- declarada explícitamente por el servicio).
    nivel_maximo_normal_m           numeric(10, 3),
    nivel_maximo_extraordinario_m   numeric(10, 3),
    nivel_cresta_vertedero_m        numeric(10, 3),
    nivel_alerta_crecidas_m         numeric(10, 3),
    caudal_alerta_crecidas_m3s      numeric(12, 3),

    propiedades                     jsonb NOT NULL DEFAULT '{}'::jsonb,
    capa                            text NOT NULL,
    cargado_en                      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (nombre, geom)
);

CREATE INDEX IF NOT EXISTS ix_presas_geom ON presas USING GIST (geom);

COMMENT ON TABLE presas IS
    'Catálogo de presas de la capa ORSEP_Presas del portal SINAME (21 filas '
    'verificadas 2026-08-17, NO las 31 presas fiscalizadas del registro '
    'público -- ver sources/orsep/FUENTE.md por la discrepancia). Cotas de '
    'diseño estáticas; el estado OPERATIVO (caudal erogado, nivel de '
    'embalse, tendencia) va en niveles_presa, que sí varía por fila. Cargado '
    'por sources/orsep/carga.py::cargar_presas(cur), sin subcomando CLI: '
    '`uv run python -m sources.orsep.carga`.';

COMMENT ON COLUMN presas.nivel_alerta_crecidas_m IS
    'Umbral oficial de ORSEP para ESTA presa, `N/C` (no corresponde) en la '
    'mayoría de las filas de Comahue/Cuyo -- se guarda NULL, no se inventa '
    'un umbral. No confundir con niveles_presa.nivel_embalse_m (medición).';

CREATE TABLE IF NOT EXISTS tramo_presa (
    presa_id     bigint NOT NULL REFERENCES presas (id) ON DELETE CASCADE,
    tramo_id     bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m  double precision NOT NULL,
    PRIMARY KEY (presa_id, tramo_id)
);

CREATE INDEX IF NOT EXISTS ix_tramo_presa_tramo ON tramo_presa (tramo_id);

COMMENT ON TABLE tramo_presa IS
    'Tramos de red_vial a menos de 20 km de una presa (RADIO_TRAMO_PRESA_M en '
    'sources/orsep/carga.py), poblada por ST_DWithin sin dirección de flujo: '
    'un tramo AGUAS ARRIBA de la presa entra igual que uno aguas abajo. '
    'Limitación conocida y deliberada -- decidir el sentido del cauce por '
    'tramo es trabajo aparte (mismo criterio y misma limitación que '
    'tramo_volcan/030 con el radio en vez de la dirección). Recalculada a '
    'demanda por cargar_presas(cur), no por trigger: catálogo fijo contra '
    'red fija.';

-- ===========================================================================
-- MEDICIÓN: `niveles_presa` (lo que SÍ varía por corrida)
-- ===========================================================================
CREATE TABLE IF NOT EXISTS niveles_presa (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    presa_id             bigint NOT NULL REFERENCES presas (id) ON DELETE CASCADE,

    -- Texto crudo de ORSEP ("normal", "S/D" sin dato, "N/C" no corresponde).
    -- No se colapsa a NULL: la distinción entre "no corresponde" y "no se
    -- midió" es información, no ruido.
    estado               text,

    caudal_erogado_m3s   numeric(12, 3),
    caudal_aporte_m3s    numeric(12, 3),
    nivel_embalse_m      numeric(10, 3),

    -- Tendencia publicada por ORSEP (crece/baja/permanece/S/D), tal cual.
    -- A diferencia de `pna`, acá NO se calcula una tendencia propia: no hay
    -- un `registro_precedente` en esta capa contra el cual calcularla.
    tendencia            text,

    medido_en            timestamptz NOT NULL,   -- `fecha` de la capa
    capturado_en         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (presa_id, medido_en)
);

CREATE INDEX IF NOT EXISTS ix_niveles_presa_presa_medido
    ON niveles_presa (presa_id, medido_en DESC);

COMMENT ON TABLE niveles_presa IS
    'MEDICIÓN (no hecho reportado ni inferencia): estado operativo de cada '
    'presa del catálogo `presas` (caudal erogado/de aporte, nivel de '
    'embalse, tendencia), capa ORSEP_Presas del portal SINAME. No genera '
    'observations ni events. Las 21 filas de un mismo lote comparten '
    '`medido_en`: mientras ORSEP no publique un lote nuevo, las corridas '
    'sucesivas hacen upsert sin insertar filas (mismo medido_en). Ver '
    'sources/orsep/FUENTE.md.';

-- ===========================================================================
-- REAPERTURA DE LA FUENTE
-- ===========================================================================
-- La 051 la había dejado `activa = false` ("el dato no existe por HTTP
-- público"). Sigue siendo cierto para la web pública; deja de serlo para el
-- canal SINAME. `core/registro.py` ahora SÍ la registra (FuenteOrsep).
UPDATE sources
   SET activa = true,
       tipo = 'api',
       url_base = 'https://gis.minseg.gob.ar/server/rest/services/Hosted/ORSEP_Presas/FeatureServer/0',
       frecuencia_minutos = 1440,
       licencia = 'SINAME - acceso institucional (Res. 225/2023 Art. 8), sin licencia pública declarada',
       requiere_atribucion = true,
       reuso_comercial = 'requiere_autorizacion',
       redistribucion = 'requiere_autorizacion',
       motivo_desactivacion = NULL,
       notas = 'REABIERTA 2026-08-17: capa ORSEP_Presas del portal SINAME '
               '(MinSeg), con token de ClienteSiname. 21 presas con caudal '
               'erogado/de aporte, nivel de embalse, tendencia y estado -- '
               'el dato que la investigación anterior (ver notas previas y '
               'sources/orsep/FUENTE.md) había buscado sin éxito por HTTP '
               'público; existe por el canal protegido, no por la web '
               'abierta. Un solo lote congelado desde 2025-06 (>1 año al '
               '2026-08-17): frecuencia diaria por si ORSEP lo actualiza, '
               'sin esperar novedad frecuente. MEDICION pura: extrae() '
               'siempre [], escribe en niveles_presa vía persistir_extra. '
               'Catálogo geométrico (presas + tramo_presa) cargado aparte '
               'con sources/orsep/carga.py::cargar_presas(cur) -- '
               '`uv run python -m sources.orsep.carga`. Ver FUENTE.md.'
 WHERE clave = 'orsep';
