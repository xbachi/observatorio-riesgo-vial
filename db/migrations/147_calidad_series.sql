-- Las corridas anteriores se conservan con cobertura desconocida (NULL).
ALTER TABLE ingestion_runs
    ADD COLUMN IF NOT EXISTS documentos_recibidos integer,
    ADD COLUMN IF NOT EXISTS lotes_esperados integer,
    ADD COLUMN IF NOT EXISTS registros_utiles integer,
    ADD COLUMN IF NOT EXISTS detalle_cobertura jsonb;

CREATE INDEX IF NOT EXISTS ix_ingestion_serie_nueva
    ON ingestion_runs(source_id, terminada_en DESC)
    WHERE NOT dry_run AND terminada_en IS NOT NULL AND registros_utiles > 0
      AND items_nuevos > 0 AND detalle_cobertura @> '{"serie":true}';

CREATE INDEX IF NOT EXISTS ix_ingestion_ultima_cerrada
    ON ingestion_runs(source_id, iniciada_en DESC, id DESC)
    WHERE NOT dry_run AND terminada_en IS NOT NULL;

-- Se mantienen el orden de columnas y las claves de salud de la vista 112.
-- Las mediciones llegan a tablas especializadas, sin crear una observación vial.
CREATE OR REPLACE VIEW fuentes_nucleo AS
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
        WHEN c.ultima_corrida_ok IS NULL OR c.atraso_ciclos_ok > 1.5 THEN 'atrasada'
        WHEN ultimo.estado IN ('parcial', 'error')                    THEN 'atrasada'
        WHEN x.ultimo_dato_nuevo_en IS NULL
             OR x.ultimo_dato_nuevo_en
                < now() - make_interval(mins => 3 * s.frecuencia_minutos)
                                                                   THEN 'ok_sin_dato_nuevo'
        ELSE 'sana'
    END AS estado_salud,
    CASE
        WHEN c.ultima_corrida IS NULL THEN 'sin_corridas'
        WHEN ultimo.estado IS NULL THEN 'sin_finalizar'
        WHEN ultimo.estado = 'error' THEN 'error'
        WHEN ultimo.estado = 'parcial' THEN 'incompleta'
        WHEN ultimo.registros_utiles IS NULL THEN 'sin_detalle'
        WHEN c.atraso_ciclos_ok > 1.5 THEN 'atrasada'
        WHEN ultimo.registros_utiles = 0 OR ultimo.items_nuevos = 0 THEN 'sin_novedades'
        ELSE 'al_dia'
    END AS estado_datos,
    ultimo.documentos_recibidos, ultimo.lotes_esperados,
    ultimo.registros_utiles, ultimo.detalle_cobertura
FROM sources s
LEFT JOIN cobertura_fuentes c ON c.source_id = s.id
LEFT JOIN LATERAL (
    SELECT r.* FROM ingestion_runs r
     WHERE r.source_id = s.id AND NOT r.dry_run AND r.terminada_en IS NOT NULL
     ORDER BY r.iniciada_en DESC, r.id DESC LIMIT 1
) ultimo ON true
CROSS JOIN LATERAL (
    SELECT
        greatest(
            (SELECT max(o.creado_en) FROM observations o WHERE o.source_id = s.id),
            (SELECT r.terminada_en FROM ingestion_runs r
              WHERE r.source_id = s.id AND NOT r.dry_run AND r.terminada_en IS NOT NULL
                AND r.registros_utiles > 0 AND r.items_nuevos > 0
                AND r.detalle_cobertura @> '{"serie":true}'
              ORDER BY r.terminada_en DESC LIMIT 1)
        ) AS ultimo_dato_nuevo_en,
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
