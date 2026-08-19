-- 112 — Las vistas que el dashboard del núcleo necesita para dejar los fixtures.
--
-- ===========================================================================
-- POR QUÉ ESTO ES SQL Y NO TYPESCRIPT
-- ===========================================================================
-- `web/data/tipos-front.ts` marca con `@requerimiento-backend` cada campo que
-- hoy inventa el mock: `situacion`, `urgencia`, `certeza`, `categoria`,
-- `subcategoria`, `fenomeno`, `pendiente_validacion`, `caja`, `estado_salud`,
-- `metodo_ingesta`… Todos son REGLA DE NEGOCIO —combinan `estado`,
-- `naturaleza_ventana`, `contradicciones`, `cantidad_fuentes`, revisión
-- humana— y `docs/REQUERIMIENTOS-BACKEND.md` es explícito: tienen que llegar
-- YA CALCULADOS, el front no los deriva. Si vivieran en el front, dos
-- pantallas podrían discrepar sobre si un evento está ACTIVO, y ninguna
-- consulta SQL de auditoría podría contar lo mismo que muestra la pantalla.
--
-- Nada acá escribe: son vistas y una función. `stats` sigue contando sobre
-- `events` y no cambia.
--
-- ===========================================================================
-- LO QUE NO SE PUEDE CUMPLIR CON LAS COLUMNAS DE HOY (fallbacks declarados)
-- ===========================================================================
-- 1. `urgencia`/`certeza` son campos CAP, y el CAP del SMN los trae por
--    alerta. NO guardamos el XML CAP por evento (`core/cap.py` lo parsea y
--    tira lo que no usa), así que acá SIEMPRE se derivan de las columnas.
--    Para un evento que vino de un CAP, la derivada puede no coincidir con la
--    que el organismo declaró. Es una aproximación, no el dato del emisor.
-- 2. `certeza`: la regla acordada es `revisado ∨ cantidad_fuentes≥2` →
--    observada, 1 fuente oficial → probable, resto → posible, y
--    `naturaleza_ventana='desconocida'` → desconocida. El orden entre la
--    última y las otras estaba sin fijar, y el orden ES la regla. Queda así:
--
--      1º  revisado por un humano  → observada
--      2º  ventana desconocida     → desconocida
--      3º  ≥2 fuentes              → observada
--      4º  1 fuente oficial        → probable
--      5º  resto                   → posible
--
--    La guarda de la ventana va antes que el conteo de fuentes —si no sabemos
--    caracterizar CUÁNDO pasa el hecho, no afirmamos que está "observado";
--    cuesta 106 de los 1.050 eventos de hoy— pero DESPUÉS de la revisión
--    humana, y eso se corrigió con un caso a la vista: una carga manual
--    confirmada a mano salía `certeza = desconocida`, o sea que el sistema
--    decía no saber sobre un hecho que una persona acababa de mirar. La
--    revisión humana es la evidencia más fuerte que hay; no la puede tapar la
--    ausencia de una ventana temporal.
-- 3. `estado='dudoso'` (1 evento hoy) no tiene `Situacion` propia en el front.
--    Entra por la rama SIN_CONFIRMAR, que es lo que significa, y no por el
--    `ELSE` que lo mostraría como ACTIVO.
-- 4. `ok_sin_dato_nuevo` necesita un "hace N ciclos que no entra nada": N = 3
--    ciclos de `sources.frecuencia_minutos`. Elegido, no medido.
-- 5. `caida` en §1 dice "fallidas_24h consecutivas recientes"; `cobertura_fuentes`
--    publica el conteo, no la racha. Se implementa como: hubo al menos 2
--    fallidas en 24 h Y hace más de 2 ciclos que no hay una corrida OK.
-- 6. `metodo_ingesta` no toca el enum `tipo_fuente` (que no tiene `manual`):
--    se deriva en la vista. Agregar un valor a un enum no se puede usar en la
--    misma transacción que lo agrega, y el enum lo leen las fuentes reales.
--
-- ===========================================================================
-- CASTS A `geometry`
-- ===========================================================================
-- CLAUDE.md prohíbe castear `geography`→`geometry` en los cruces contra
-- `red_vial`, porque ahí anula el índice GiST. Acá los casts son ESCALARES
-- (envolvente y serialización GeoJSON de la fila que ya se eligió), no
-- predicados de join: no hay índice que anular. Ningún `ST_DWithin` de esta
-- migración castea.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Taxonomía: tipo de evento → categoría / subcategoría / fenómeno
-- ---------------------------------------------------------------------------
-- Espejo de `fenomeno_por_tipo_evento` (`ingest/config/reglas_probabilidad.yaml`)
-- ampliado con la categoría y la subcategoría que el front necesita para
-- filtros, iconografía y leyenda. Es tabla y no CASE para que se pueda
-- consultar, auditar y corregir sin una migración por cada retoque.
--
-- `otro` va a `sin_clasificar`, categoría PROPIA. Antes el mock lo mandaba a
-- `ambiental/contaminacion` y, como la lista se agrupa por categoría, armaba
-- un bloque "Ambiental" con 36 eventos que no tenían nada de ambientales
-- (REQUERIMIENTOS-BACKEND §1). Un tipo sin clasificar no hereda una categoría
-- ajena.
CREATE TABLE IF NOT EXISTS taxonomia_tipo_evento (
    tipo         tipo_evento PRIMARY KEY,
    categoria    text NOT NULL,
    subcategoria text NOT NULL,
    fenomeno     text
);

COMMENT ON TABLE taxonomia_tipo_evento IS
    'tipo_evento → categoría/subcategoría/fenómeno. Espejo de fenomeno_por_tipo_evento (reglas_probabilidad.yaml) + la taxonomía de presentación del dashboard.';

INSERT INTO taxonomia_tipo_evento (tipo, categoria, subcategoria, fenomeno) VALUES
    ('agua_sobre_calzada',     'hidrologia',      'agua_sobre_calzada', 'lluvia'),
    ('nieve_hielo',            'meteorologia',    'nieve_hielo',        'nieve'),
    ('viento_fuerte',          'meteorologia',    'viento',             'viento'),
    ('visibilidad_reducida',   'meteorologia',    'visibilidad',        'visibilidad'),
    ('corte_total',            'transporte',      'corte',              'bloqueo'),
    ('corte_parcial',          'transporte',      'corte',              'bloqueo'),
    ('restriccion_vehicular',  'transporte',      'restriccion',        'bloqueo'),
    ('obra',                   'transporte',      'obra',               'bloqueo'),
    ('accidente',              'transporte',      'accidente',          'bloqueo'),
    ('frontera_cerrada',       'transporte',      'frontera',           'bloqueo'),
    ('frontera_demora',        'transporte',      'frontera',           'bloqueo'),
    ('manifestacion_en_curso', 'seguridad',       'manifestacion',      'conflicto'),
    ('conflicto_anunciado',    'seguridad',       'conflicto',          'conflicto'),
    ('otro',                   'sin_clasificar',  'sin_clasificar',     NULL)
ON CONFLICT (tipo) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 1 bis. Búsqueda sin acentos
-- ---------------------------------------------------------------------------
-- El buscador de la lista tiene que encontrar "Córdoba" tecleando "cordoba".
-- El mock lo resolvía en JS con `normalize('NFD')`; en SQL lo natural sería
-- `unaccent`, pero eso es una extensión que hoy no está instalada y CLAUDE.md
-- pide preguntar antes de agregar dependencias. `translate` sobre las vocales
-- acentuadas del castellano alcanza para lo que buscamos (nombres de rutas,
-- localidades y provincias argentinas) y no agrega nada al sistema.
CREATE OR REPLACE FUNCTION sin_acentos(t text)
RETURNS text
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT lower(translate(coalesce(t, ''),
                           'áàäâãéèëêíìïîóòöôõúùüûñçÁÀÄÂÃÉÈËÊÍÌÏÎÓÒÖÔÕÚÙÜÛÑÇ',
                           'aaaaaeeeeiiiiooooouuuuncAAAAAEEEEIIIIOOOOOUUUUNC'));
$$;

COMMENT ON FUNCTION sin_acentos(text) IS
    'Minúsculas sin tildes para el buscador del dashboard. Reemplaza a unaccent, que no está instalado.';

-- ---------------------------------------------------------------------------
-- 2. La fuente `manual`
-- ---------------------------------------------------------------------------
-- La carga manual escribe `raw_documents` + `observations` como cualquier
-- fuente, así que necesita una fila en `sources` o el FK no cierra.
--
-- `categoria_confianza = 'oficial'` (0.7 en `config/confianza.yaml`) es una
-- decisión, no un default: la carga la hace un operador interno del
-- observatorio. Queda anotado que `CargaManual.origen.tipo` distingue
-- `organismo|medio|operador_interno|conductor|sensor` y esta única categoría
-- va a estar mal para los extremos —un reporte de conductor cargado a mano
-- nace con más confianza que un medio—. Si eso molesta, la salida no es
-- cambiar el número sino partir la fuente por origen.
--
-- `tipo = 'api'` porque el enum `tipo_fuente` no tiene `manual`; el front lo
-- ve como `manual` por `metodo_ingesta`, derivado más abajo.
INSERT INTO sources (
    clave, nombre, tipo, categoria_confianza, url_base, corredores,
    frecuencia_minutos, activa, linaje_raiz, requiere_atribucion,
    reuso_comercial, redistribucion, notas
) VALUES (
    'manual',
    'Carga manual',
    'api',
    'oficial',
    NULL,
    '{}',
    525600,           -- no la corre ningún scheduler; un año, para que el atraso no signifique nada
    true,
    'manual',
    false,
    'permitido',
    'permitido',
    'Altas cargadas a mano desde el dashboard (/carga). No la ingiere el scheduler.'
)
ON CONFLICT (clave) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3. eventos_nucleo
-- ---------------------------------------------------------------------------
-- `caja` = envolvente de `geom`. REQUERIMIENTOS §1 pide no recalcularla en el
-- cliente por cada geometría (las hay de 11.060 vértices, migración 076).
-- `ST_Envelope` sobre la fila ya elegida es O(vértices) una sola vez y el tope
-- de la consulta (1.500 eventos) acota el total; no se materializa en esta
-- pasada.
--
-- `geom` viaja SIMPLIFICADA con la misma tolerancia que el mapa viejo
-- (0,0005° ≈ 45–55 m, 5 decimales ≈ 1 m; ver `web/lib/consultas.ts`). La caja
-- se calcula sobre la geometría COMPLETA, no sobre la simplificada: encuadrar
-- el mapa con una envolvente recortada dejaría afuera puntas del evento.
DROP VIEW IF EXISTS eventos_nucleo CASCADE;
CREATE VIEW eventos_nucleo AS
SELECT
    e.id,
    e.tipo,
    e.ruta,
    e.jurisdiccion,
    e.km_desde::float8                        AS km_desde,
    e.km_hasta::float8                        AS km_hasta,
    e.sentido,
    e.localidad,
    e.provincia,
    e.causa,
    e.resumen,
    e.severidad,
    e.estado,
    e.confianza::float8                       AS confianza,
    e.cantidad_fuentes,
    e.corredores,
    CASE WHEN e.geom IS NULL THEN NULL ELSE
        ST_AsGeoJSON(
            ST_Simplify(
                CASE WHEN ST_Dimension(e.geom::geometry) = 1
                     THEN ST_LineMerge(e.geom::geometry)
                     ELSE e.geom::geometry END,
                0.0005, true),
            5)::json
    END                                       AS geom,
    e.geom_derivada,
    e.primera_vez_visto,
    e.ultima_actualizacion,
    e.revisado_por_humano,
    e.veredicto_humano,
    e.notas_revision,
    e.revisado_en,
    e.ocurrido_desde,
    e.ocurrido_hasta,
    e.publicado_en,
    e.naturaleza_ventana,
    e.contradicciones,
    e.probabilidad_ocurrencia::float8          AS probabilidad_ocurrencia,
    e.clave_estable,
    e.restriccion_tonelaje_max_kg,
    e.restriccion_cadenas,
    e.restriccion_clase_vehiculo,
    t.categoria,
    t.subcategoria,
    t.fenomeno,
    d.situacion,
    d.urgencia,
    d.certeza,
    -- Bandeja de revisión humana (§1): activo, sin revisar, y o bien sin
    -- confirmar o bien con confianza por debajo de 0,5.
    (e.estado = 'activo'
     AND NOT e.revisado_por_humano
     AND (d.situacion = 'SIN_CONFIRMAR' OR e.confianza < 0.5))          AS pendiente_validacion,
    CASE WHEN e.geom IS NULL THEN NULL ELSE
        json_build_array(
            ST_XMin(ST_Envelope(e.geom::geometry)),
            ST_YMin(ST_Envelope(e.geom::geometry)),
            ST_XMax(ST_Envelope(e.geom::geometry)),
            ST_YMax(ST_Envelope(e.geom::geometry)))
    END                                        AS caja
FROM events e
JOIN taxonomia_tipo_evento t ON t.tipo = e.tipo
CROSS JOIN LATERAL (
    SELECT
        -- Orden del CASE, y el orden IMPORTA: lo revocado gana sobre todo (no
        -- se muestra como activo algo que un humano descartó), el conflicto
        -- gana sobre el vencimiento (dos fuentes que se contradicen es lo que
        -- hay que mirar), y recién después el eje temporal.
        CASE
            WHEN e.estado = 'desmentido'
                 OR e.veredicto_humano IN ('incorrecto', 'no_es_vial')      THEN 'REVOCADO'
            WHEN e.contradicciones <> '[]'::jsonb                          THEN 'EN_CONFLICTO'
            WHEN e.estado = 'vencido'                                      THEN 'VENCIDO'
            WHEN e.estado = 'activo'
                 AND e.naturaleza_ventana IN ('anunciada', 'pronosticada')
                 AND e.ocurrido_desde > now()                              THEN 'PRONOSTICADO'
            WHEN e.estado = 'dudoso'                                       THEN 'SIN_CONFIRMAR'
            WHEN e.estado = 'activo'
                 AND e.cantidad_fuentes = 1
                 AND e.confianza < 0.5
                 AND NOT e.revisado_por_humano                             THEN 'SIN_CONFIRMAR'
            ELSE 'ACTIVO'
        END AS situacion,
        -- Urgencia CAP derivada del eje `ocurrido_*` contra ahora.
        CASE
            WHEN e.estado IN ('vencido', 'desmentido')                     THEN 'pasada'
            WHEN e.ocurrido_desde IS NULL AND e.ocurrido_hasta IS NULL     THEN 'desconocida'
            WHEN e.ocurrido_hasta IS NOT NULL
                 AND e.ocurrido_hasta < now()                              THEN 'pasada'
            WHEN e.ocurrido_desde > now() + interval '24 hours'            THEN 'futura'
            WHEN e.ocurrido_desde > now()                                  THEN 'esperada'
            ELSE 'inmediata'
        END AS urgencia,
        -- Certeza CAP. La guarda de `desconocida` va primera a propósito
        -- (ver fallback 2 en el encabezado).
        CASE
            WHEN e.revisado_por_humano                                     THEN 'observada'
            WHEN e.naturaleza_ventana = 'desconocida'                      THEN 'desconocida'
            WHEN e.cantidad_fuentes >= 2                                   THEN 'observada'
            WHEN e.cantidad_fuentes = 1 AND EXISTS (
                     SELECT 1 FROM observations o
                     JOIN sources s ON s.id = o.source_id
                     WHERE o.event_id = e.id
                       AND s.categoria_confianza = 'oficial')              THEN 'probable'
            ELSE 'posible'
        END AS certeza
) d;

COMMENT ON VIEW eventos_nucleo IS
    'events + taxonomía + los campos de presentación que docs/REQUERIMIENTOS-BACKEND.md §1 exige calculados en el backend. No escribe nada.';

-- ---------------------------------------------------------------------------
-- 4. observaciones_nucleo
-- ---------------------------------------------------------------------------
-- `linaje_raiz` viaja porque "4 fuentes" y "4 republicaciones de la misma
-- fuente" no son lo mismo y el detalle de evento tiene que poder decirlo.
DROP VIEW IF EXISTS observaciones_nucleo CASCADE;
CREATE VIEW observaciones_nucleo AS
SELECT
    o.id,
    o.raw_document_id,
    o.source_id,
    o.event_id,
    o.tipo,
    o.ruta,
    o.jurisdiccion,
    o.km_desde::float8                        AS km_desde,
    o.km_hasta::float8                        AS km_hasta,
    o.sentido,
    o.localidad,
    o.provincia,
    o.causa,
    o.descripcion_original,
    o.severidad,
    o.extraido_por,
    o.modelo_llm,
    o.confianza_extraccion::float8            AS confianza_extraccion,
    CASE WHEN o.geom IS NULL THEN NULL ELSE
        ST_AsGeoJSON(
            ST_Simplify(
                CASE WHEN ST_Dimension(o.geom::geometry) = 1
                     THEN ST_LineMerge(o.geom::geometry)
                     ELSE o.geom::geometry END,
                0.0005, true),
            5)::json
    END                                       AS geom,
    o.id_externo,
    o.creado_en,
    o.ocurrido_desde,
    o.ocurrido_hasta,
    o.publicado_en,
    o.naturaleza_ventana,
    o.probabilidad_ocurrencia::float8         AS probabilidad_ocurrencia,
    o.restriccion_tonelaje_max_kg,
    o.restriccion_cadenas,
    o.restriccion_clase_vehiculo,
    s.clave                                   AS fuente_clave,
    s.linaje_raiz,
    t.categoria,
    t.subcategoria
FROM observations o
JOIN sources s ON s.id = o.source_id
JOIN taxonomia_tipo_evento t ON t.tipo = o.tipo;

COMMENT ON VIEW observaciones_nucleo IS
    'observations + sources(clave, linaje_raiz) + taxonomía.';

-- ---------------------------------------------------------------------------
-- 5. amenazas_nucleo
-- ---------------------------------------------------------------------------
-- El filtro `estado <> ''INFO''` NO va acá: lo aplica quien consulta, igual
-- que `geojsonAmenazas`. Una vista que lo esconde impide contar cuántas filas
-- INFO produjo el motor, que es parte de medir el motor.
--
-- `categoria` sale del fenómeno de la evidencia que más aporta, y el mapa
-- fenómeno→categoría es EL MISMO que el de `taxonomia_tipo_evento` para que
-- un filtro de categoría signifique lo mismo en la capa de eventos y en la de
-- amenazas. Por eso `lluvia` cae en `hidrologia` (el único tipo con fenómeno
-- lluvia es `agua_sobre_calzada`) y no en `meteorologia`, que sería lo
-- intuitivo pero partiría el filtro en dos.
DROP VIEW IF EXISTS amenazas_nucleo CASCADE;
CREATE VIEW amenazas_nucleo AS
SELECT
    a.id,
    a.tramo_id,
    a.ventana_horas,
    a.calculado_en,
    a.desde,
    a.hasta,
    a.probabilidad::float8                    AS probabilidad,
    a.estado,
    a.forzada_por_cierre,
    a.senales,
    a.version_reglas,
    a.exposicion::float8                      AS exposicion,
    a.vulnerabilidad::float8                  AS vulnerabilidad,
    a.riesgo::float8                          AS riesgo,
    a.composicion,
    a.cobertura_degradada,
    CASE WHEN t.geom IS NULL THEN NULL ELSE
        ST_AsGeoJSON(ST_Simplify(t.geom::geometry, 0.0005, true), 5)::json
    END                                       AS geom,
    t.ruta,
    t.km_desde::float8                        AS km_desde,
    t.km_hasta::float8                        AS km_hasta,
    t.provincia,
    ev.fenomeno,
    CASE ev.fenomeno
        WHEN 'lluvia'      THEN 'hidrologia'
        WHEN 'crecida'     THEN 'hidrologia'
        WHEN 'viento'      THEN 'meteorologia'
        WHEN 'nieve'       THEN 'meteorologia'
        WHEN 'visibilidad' THEN 'meteorologia'
        WHEN 'fuego'       THEN 'incendios'
        WHEN 'bloqueo'     THEN 'transporte'
        WHEN 'conflicto'   THEN 'seguridad'
        ELSE 'sin_clasificar'
    END                                       AS categoria,
    ev.evidencia
FROM amenazas a
JOIN red_vial t ON t.id = a.tramo_id
CROSS JOIN LATERAL (
    SELECT
        COALESCE((
            SELECT x.fenomeno
            FROM amenaza_evidencia x
            WHERE x.amenaza_id = a.id AND x.fenomeno IS NOT NULL
            ORDER BY x.aporte DESC NULLS LAST, x.id
            LIMIT 1
        ), NULL) AS fenomeno,
        COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                       'id', x.id,
                       'amenaza_id', x.amenaza_id,
                       'senal', x.senal,
                       'event_id', x.event_id,
                       'observation_id', x.observation_id,
                       'aporte', x.aporte::float8,
                       'calibracion', x.calibracion,
                       'fenomeno', x.fenomeno,
                       'rol', x.rol)
                   ORDER BY x.aporte DESC NULLS LAST, x.id)
            FROM amenaza_evidencia x
            WHERE x.amenaza_id = a.id
        ), '[]'::jsonb) AS evidencia
) ev;

COMMENT ON VIEW amenazas_nucleo IS
    'amenazas + red_vial (geom/ruta/km/provincia) + fenómeno y categoría derivados de amenaza_evidencia + la evidencia agregada. NO filtra INFO: eso lo hace quien consulta.';

-- ---------------------------------------------------------------------------
-- 6. fuentes_nucleo
-- ---------------------------------------------------------------------------
-- `cobertura_fuentes` (078/082) ya calcula atrasos y conteos de corridas; acá
-- se le agrega lo que el panel de fuentes necesita y ella no tiene: cuándo
-- entró el último dato NUEVO (distinto de "corrió"), el último crudo, el
-- volumen del día, por qué falló y si esa fuente suele acertar.
DROP VIEW IF EXISTS fuentes_nucleo CASCADE;
CREATE VIEW fuentes_nucleo AS
SELECT
    s.id,
    s.clave,
    s.nombre,
    s.tipo,
    s.categoria_confianza,
    s.url_base,
    s.corredores,
    s.frecuencia_minutos,
    s.activa,
    s.motivo_desactivacion,
    s.linaje_raiz,
    s.licencia,
    s.requiere_atribucion,
    s.ventana_desde::text                     AS ventana_desde,
    s.ventana_hasta::text                     AS ventana_hasta,
    s.pausada_hasta,
    s.pausada_motivo,
    s.reuso_comercial,
    s.redistribucion,
    s.creado_en,
    -- de cobertura_fuentes
    c.ultima_corrida,
    c.atraso_min,
    c.atraso_ciclos::float8                   AS atraso_ciclos,
    c.ultima_corrida_ok,
    c.atraso_ciclos_ok::float8                AS atraso_ciclos_ok,
    c.corridas_24h::int                       AS corridas_24h,
    c.fallidas_24h::int                       AS fallidas_24h,
    c.corridas_sin_cerrar::int                AS corridas_sin_cerrar,
    c.observaciones::int                      AS observaciones,
    COALESCE(c.pausada, false)                AS pausada,
    -- extras del panel
    x.ultimo_dato_nuevo_en,
    x.ultimo_documento_id,
    x.observaciones_hoy,
    x.ultima_clase_fallo,
    x.errores_parser_24h,
    x.precision_historica,
    x.cuota,
    CASE WHEN s.clave = 'manual' THEN 'manual' ELSE s.tipo::text END AS metodo_ingesta,
    CASE
        WHEN NOT s.activa                                          THEN 'apagada'
        WHEN s.pausada_hasta IS NOT NULL
             AND s.pausada_hasta > now()                           THEN 'pausada'
        WHEN COALESCE(c.corridas_sin_cerrar, 0) > 0                THEN 'sin_cerrar'
        WHEN COALESCE(c.fallidas_24h, 0) >= 2
             AND (c.ultima_corrida_ok IS NULL
                  OR c.ultima_corrida_ok
                     < now() - make_interval(mins => 2 * s.frecuencia_minutos))
                                                                   THEN 'caida'
        WHEN COALESCE(c.atraso_ciclos, 0) > 1.5                    THEN 'atrasada'
        WHEN x.ultimo_dato_nuevo_en IS NULL
             OR x.ultimo_dato_nuevo_en
                < now() - make_interval(mins => 3 * s.frecuencia_minutos)
                                                                   THEN 'ok_sin_dato_nuevo'
        ELSE 'sana'
    END                                       AS estado_salud
FROM sources s
LEFT JOIN cobertura_fuentes c ON c.source_id = s.id
CROSS JOIN LATERAL (
    SELECT
        (SELECT max(o.creado_en) FROM observations o WHERE o.source_id = s.id)
            AS ultimo_dato_nuevo_en,
        (SELECT r.id FROM raw_documents r
          WHERE r.source_id = s.id
          ORDER BY r.capturado_en DESC, r.id DESC LIMIT 1)
            AS ultimo_documento_id,
        (SELECT count(*)::int FROM observations o
          WHERE o.source_id = s.id
            AND o.creado_en >= date_trunc('day', now() AT TIME ZONE 'America/Argentina/Buenos_Aires')
                               AT TIME ZONE 'America/Argentina/Buenos_Aires')
            AS observaciones_hoy,
        (SELECT ir.clase_fallo FROM ingestion_runs ir
          WHERE ir.source_id = s.id AND ir.estado = 'error'
          ORDER BY ir.iniciada_en DESC LIMIT 1)
            AS ultima_clase_fallo,
        (SELECT count(*)::int FROM parse_failures pf
          WHERE pf.source_id = s.id
            AND pf.ultima_vez_visto >= now() - interval '24 hours')
            AS errores_parser_24h,
        -- Cuota del PROVEEDOR, no de la fuente.
        --
        -- `api_call_counters.source_clave` no siempre es `sources.clave`:
        -- `clima` e `inundacion` pegan las dos contra Open-Meteo y comparten
        -- el contador `open_meteo`, porque el tope lo pone el proveedor
        -- (CLAUDE.md; la lista vive en `CLAVE_CUOTA` de
        -- `ingest/sources/{clima,inundacion}/fuente.py`). Buscando por
        -- `s.clave` las dos aparecían SIN cuota, que es exactamente al revés:
        -- comparten una y por eso se agotan juntas.
        --
        -- ⚠️ Este CASE es una SEGUNDA copia de esa lista. Si aparece otro
        -- proveedor compartido hay que tocar los dos lados. Se acepta acá y no
        -- se inventa una tabla porque son dos filas y porque el dueño de la
        -- regla es el código de ingesta, no la base.
        (SELECT jsonb_build_object(
                    'clave',        c.source_clave,
                    'periodo',      c.periodo,
                    'llamadas',     c.llamadas,
                    'tope',         c.tope,
                    'comparte_con', CASE WHEN c.source_clave <> s.clave
                                         THEN (SELECT jsonb_agg(o.clave ORDER BY o.clave)
                                                 FROM sources o
                                                WHERE o.clave <> s.clave
                                                  AND CASE o.clave
                                                        WHEN 'clima' THEN 'open_meteo'
                                                        WHEN 'inundacion' THEN 'open_meteo'
                                                        ELSE o.clave END = c.source_clave)
                                         ELSE NULL END)
         FROM api_call_counters c
         WHERE c.source_clave = CASE s.clave
                                  WHEN 'clima' THEN 'open_meteo'
                                  WHEN 'inundacion' THEN 'open_meteo'
                                  ELSE s.clave END
           AND c.periodo = to_char(now() AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM')
         LIMIT 1)
            AS cuota,
        -- NULL si nunca hubo revisión humana sobre eventos de esta fuente:
        -- "no sabemos si acierta" no es "acierta poco".
        (SELECT jsonb_build_object(
                    'correctas',   count(*) FILTER (WHERE e.veredicto_humano = 'correcto'),
                    'incorrectas', count(*) FILTER (WHERE e.veredicto_humano = 'incorrecto'),
                    'no_es_vial',  count(*) FILTER (WHERE e.veredicto_humano = 'no_es_vial'),
                    'desde',       min(e.revisado_en))
         FROM events e
         WHERE e.veredicto_humano IS NOT NULL
           AND EXISTS (SELECT 1 FROM observations o
                        WHERE o.event_id = e.id AND o.source_id = s.id)
         HAVING count(*) > 0)
            AS precision_historica
) x;

COMMENT ON VIEW fuentes_nucleo IS
    'sources + cobertura_fuentes + el semáforo estado_salud y los campos del panel de fuentes (docs/REQUERIMIENTOS-BACKEND.md §1).';

-- ---------------------------------------------------------------------------
-- 7. hitos_evento(event_id)
-- ---------------------------------------------------------------------------
-- El timeline del detalle de evento. No hace falta una tabla: sale de
-- `event_revisiones` (la bitácora que escribe el trigger `tr_events_revision`)
-- y de las observaciones ordenadas.
--
-- `motivo = 'latido'` NO produce hito: es el pulso de 24 h del trigger, no un
-- cambio. `'backfill'` tampoco: la migración 053 lo escribió con los valores
-- de HOY, no es un estado que el sistema haya observado en ese momento.
-- `'reproceso'` sí, pero etiquetado como lectura nuestra y no como cambio del
-- mundo.
CREATE OR REPLACE FUNCTION hitos_evento(p_event_id bigint)
RETURNS jsonb
LANGUAGE sql
STABLE
AS $$
WITH obs AS (
    SELECT o.id, o.creado_en, s.clave, s.linaje_raiz,
           row_number() OVER (ORDER BY o.creado_en, o.id) AS n
    FROM observations o
    JOIN sources s ON s.id = o.source_id
    WHERE o.event_id = p_event_id
),
primera AS (SELECT * FROM obs WHERE n = 1),
segunda_fuente AS (
    SELECT o.* FROM obs o
    WHERE o.linaje_raiz <> (SELECT linaje_raiz FROM primera)
    ORDER BY o.creado_en, o.id
    LIMIT 1
),
hitos AS (
    SELECT
        'obs-' || p.id                       AS id,
        p.creado_en                          AS en,
        'primera_observacion'                AS clase,
        'Primera observación'                AS titulo,
        NULL::text                           AS detalle,
        p.clave                              AS fuente_clave,
        NULL::text                           AS antes,
        NULL::text                           AS despues
    FROM primera p

    UNION ALL
    SELECT
        'obs2-' || sf.id, sf.creado_en, 'segunda_fuente',
        'Segunda fuente independiente',
        'Linaje distinto al de la primera observación: ' || sf.linaje_raiz,
        sf.clave, NULL, NULL
    FROM segunda_fuente sf

    UNION ALL
    SELECT
        'rev-' || r.id, r.conocido_desde, 'creacion',
        'Alta del evento', NULL, NULL,
        NULL, r.estado::text
    FROM event_revisiones r
    WHERE r.event_id = p_event_id AND r.motivo = 'alta'

    UNION ALL
    SELECT
        'sev-' || r.id, r.conocido_desde, 'cambio_severidad',
        'Cambió la severidad', NULL, NULL,
        (SELECT prev.severidad::text FROM event_revisiones prev
          WHERE prev.event_id = r.event_id AND prev.conocido_desde < r.conocido_desde
          ORDER BY prev.conocido_desde DESC LIMIT 1),
        r.severidad::text
    FROM event_revisiones r
    WHERE r.event_id = p_event_id
      AND r.motivo IN ('alta', 'cambio', 'reproceso')
      AND 'severidad' = ANY (r.campos_cambiados)

    UNION ALL
    SELECT
        'est-' || r.id, r.conocido_desde, 'cambio_estado',
        CASE WHEN r.motivo = 'reproceso'
             THEN 'Cambió el estado (relectura de un crudo, no un hecho nuevo)'
             ELSE 'Cambió el estado' END,
        NULL, NULL,
        (SELECT prev.estado::text FROM event_revisiones prev
          WHERE prev.event_id = r.event_id AND prev.conocido_desde < r.conocido_desde
          ORDER BY prev.conocido_desde DESC LIMIT 1),
        r.estado::text
    FROM event_revisiones r
    WHERE r.event_id = p_event_id
      AND r.motivo IN ('alta', 'cambio', 'reproceso')
      AND 'estado' = ANY (r.campos_cambiados)

    UNION ALL
    SELECT
        'conf-' || e.id, e.revisado_en, 'confirmacion',
        'Revisión humana: ' || e.veredicto_humano::text,
        e.notas_revision, NULL, NULL, e.veredicto_humano::text
    FROM events e
    WHERE e.id = p_event_id AND e.revisado_en IS NOT NULL
)
SELECT COALESCE(
    jsonb_agg(jsonb_build_object(
        'id', h.id, 'en', h.en, 'clase', h.clase, 'titulo', h.titulo,
        'detalle', h.detalle, 'fuente_clave', h.fuente_clave,
        'antes', h.antes, 'despues', h.despues)
    ORDER BY h.en, h.id),
    '[]'::jsonb)
FROM hitos h;
$$;

COMMENT ON FUNCTION hitos_evento(bigint) IS
    'Timeline legible de un evento a partir de event_revisiones + observations. Ignora los latidos de 24 h y el backfill de la 053.';

-- ---------------------------------------------------------------------------
-- 8. geom_por_ruta_km_nucleo(ruta, km_desde, km_hasta)
-- ---------------------------------------------------------------------------
-- Puerto a SQL de `core.geo.geom_por_ruta_km`, para que una carga manual por
-- "ruta + km" y una edición que corrige la progresiva ubiquen el hecho DONDE
-- LO UBICARÍA LA INGESTA, y no en otro lado. Sin esto, el mismo km caería en
-- dos posiciones distintas según por dónde entró el dato.
--
-- Misma lógica, mismo default de umbral (`UMBRAL_MOJON_KM = 3.0` km) y misma
-- capa (`mojones_km`, la que geolocaliza los eventos; `anclas_ruta_km` dibuja
-- `red_vial` y no se usa acá por la misma razón que en Python: cambiarla
-- movería eventos ya ubicados):
--   * tramo con dos o más mojones adentro  → LINESTRING por los mojones;
--   * si no, punto INTERPOLADO entre el mojón anterior y el posterior;
--   * si el km cae fuera del rango cubierto, el mojón del extremo y sólo si
--     está a menos del umbral.
--   * si nada de eso alcanza, NULL. No se inventan posiciones.
--
-- ⚠️ LO QUE NO SE PORTÓ: la tabla de alias de `core.geo.normalizar_ruta`
-- ("Ruta Nacional 9" → "RN9"). Acá la ruta se compara en mayúsculas y sin
-- espacios de más contra `mojones_km.ruta`, nada más. Una carga manual que
-- escriba la ruta en prosa NO va a matchear y el hecho queda sin geometría,
-- que es la falla segura: un evento sin ubicar se ve, uno mal ubicado no.
CREATE OR REPLACE FUNCTION geom_por_ruta_km_nucleo(
    p_ruta      text,
    p_km_desde  numeric,
    p_km_hasta  numeric DEFAULT NULL,
    p_umbral_km numeric DEFAULT 3.0
) RETURNS geography
LANGUAGE plpgsql
STABLE
AS $fn$
DECLARE
    v_ruta       text := upper(btrim(coalesce(p_ruta, '')));
    v_desde      numeric;
    v_hasta      numeric;
    v_linea      geometry;
    v_km_ant     numeric; v_lon_ant  float8; v_lat_ant  float8;
    v_km_des     numeric; v_lon_des  float8; v_lat_des  float8;
    v_frac       float8;
BEGIN
    IF v_ruta = '' OR p_km_desde IS NULL THEN
        RETURN NULL;
    END IF;

    v_desde := p_km_desde;
    v_hasta := coalesce(p_km_hasta, p_km_desde);
    IF v_hasta < v_desde THEN
        SELECT v_hasta, v_desde INTO v_desde, v_hasta;
    END IF;

    IF v_hasta > v_desde THEN
        SELECT ST_MakeLine(m.geom::geometry ORDER BY m.km)
          INTO v_linea
          FROM mojones_km m
         WHERE m.ruta = v_ruta AND m.km >= v_desde AND m.km <= v_hasta;
        IF v_linea IS NOT NULL AND ST_NPoints(v_linea) >= 2 THEN
            RETURN ST_SetSRID(v_linea, 4326)::geography;
        END IF;
    END IF;

    SELECT m.km, ST_X(m.geom::geometry), ST_Y(m.geom::geometry)
      INTO v_km_ant, v_lon_ant, v_lat_ant
      FROM mojones_km m
     WHERE m.ruta = v_ruta AND m.km <= v_desde
     ORDER BY m.km DESC LIMIT 1;

    SELECT m.km, ST_X(m.geom::geometry), ST_Y(m.geom::geometry)
      INTO v_km_des, v_lon_des, v_lat_des
      FROM mojones_km m
     WHERE m.ruta = v_ruta AND m.km >= v_desde
     ORDER BY m.km ASC LIMIT 1;

    IF v_km_ant IS NOT NULL AND v_km_des IS NOT NULL THEN
        IF v_km_des = v_km_ant THEN
            RETURN ST_SetSRID(ST_MakePoint(v_lon_ant, v_lat_ant), 4326)::geography;
        END IF;
        v_frac := (v_desde - v_km_ant) / (v_km_des - v_km_ant);
        RETURN ST_SetSRID(ST_MakePoint(
                   v_lon_ant + (v_lon_des - v_lon_ant) * v_frac,
                   v_lat_ant + (v_lat_des - v_lat_ant) * v_frac), 4326)::geography;
    END IF;

    IF v_km_ant IS NOT NULL AND (v_desde - v_km_ant) <= p_umbral_km THEN
        RETURN ST_SetSRID(ST_MakePoint(v_lon_ant, v_lat_ant), 4326)::geography;
    END IF;
    IF v_km_des IS NOT NULL AND (v_km_des - v_desde) <= p_umbral_km THEN
        RETURN ST_SetSRID(ST_MakePoint(v_lon_des, v_lat_des), 4326)::geography;
    END IF;

    RETURN NULL;
END;
$fn$;

COMMENT ON FUNCTION geom_por_ruta_km_nucleo(text, numeric, numeric, numeric) IS
    'Puerto SQL de core.geo.geom_por_ruta_km sobre mojones_km, para que la carga manual y la edición ubiquen igual que la ingesta. NO porta la tabla de alias de normalizar_ruta.';

COMMIT;
