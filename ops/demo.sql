-- Cargar con psql en una base observatorio_demo recién migrada.
\set ON_ERROR_STOP on
BEGIN;

DO $$ BEGIN
    IF current_database() <> 'observatorio_demo' THEN
        RAISE EXCEPTION 'La muestra requiere la base observatorio_demo';
    END IF;
    IF EXISTS (SELECT 1 FROM events) OR EXISTS (SELECT 1 FROM red_vial) THEN
        RAISE EXCEPTION 'La muestra requiere una base recién migrada, sin eventos ni tramos';
    END IF;
END $$;

UPDATE sources SET activa = false, motivo_desactivacion = 'Desactivada en la demo con datos simulados'
WHERE activa AND clave <> 'manual';

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, notas)
VALUES ('demo_parte', 'Parte vial simulado', 'api', 'oficial',
        'Fuente ficticia para probar el tablero.');

INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, jurisdiccion, provincia, origen)
VALUES ('RN9', 335, 345, 'SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)',
        'nacional', 'Santa Fe', 'demo'),
       ('RN33', 750, 760, 'SRID=4326;LINESTRING(-61.35 -33.28,-61.44 -33.34)',
        'nacional', 'Santa Fe', 'demo');

WITH corrida AS (
    INSERT INTO ingestion_runs (
        source_id, iniciada_en, terminada_en, estado, items_encontrados, items_nuevos
    )
    SELECT id, now() - interval '5 minutes', now() - interval '5 minutes', 'ok', 3, 3
    FROM sources WHERE clave = 'demo_parte'
    RETURNING id, source_id
), documento AS (
    INSERT INTO raw_documents (source_id, ingestion_run_id, contenido_hash, contenido_texto, content_type)
    SELECT source_id, id, 'demo-parte-vial',
           'Parte simulado: corte parcial en RN9, restricción anunciada en RN33 y obra concluida en RN9.',
           'text/plain'
    FROM corrida
    RETURNING id, source_id
), muestra AS (
    SELECT * FROM (VALUES
        ('demo-corte', 'corte_parcial'::tipo_evento, 'RN9', 'c1', 'Rosario', 340,
         -60.71, -32.92, 'Corte parcial simulado por agua sobre la calzada',
         'activa', 'alta'::severidad, interval '-45 minutes', NULL::interval),
        ('demo-restriccion', 'restriccion_vehicular', 'RN33', 'c2', 'Casilda', 755,
         -61.39, -33.31, 'Restricción simulada por obras programadas',
         'futura', 'media', interval '2 days', interval '14 days'),
        ('demo-obra', 'obra', 'RN9', 'c1', 'Rosario', 341,
         -60.72, -32.92, 'Obra simulada ya finalizada',
         'pasada', 'baja', interval '-3 days', interval '-2 days')
    ) AS datos(clave, tipo, ruta, corredor, localidad, km, lon, lat, resumen, momento, severidad, inicio, fin)
), evento AS (
    INSERT INTO events (
        clave_estable, tipo, ruta, jurisdiccion, localidad, provincia, km_desde, km_hasta,
        resumen, severidad, confianza, cantidad_fuentes, corredores, geom, estado,
        ocurrido_desde, ocurrido_hasta, naturaleza_ventana, publicado_en, vigencia_desde, vigencia_hasta
    )
    SELECT clave, tipo, ruta, 'nacional', localidad, 'Santa Fe', km, km,
           resumen, severidad, 0.65, 1, ARRAY[corredor], ST_SetSRID(ST_Point(lon, lat), 4326)::geography,
           CASE WHEN momento = 'pasada' THEN 'vencido'::estado_evento ELSE 'activo'::estado_evento END,
           now() + inicio, now() + fin,
           CASE WHEN momento = 'futura' THEN 'anunciada'::naturaleza_ventana ELSE 'observada'::naturaleza_ventana END,
           now() - interval '5 minutes', now() + inicio, now() + fin
    FROM muestra
    RETURNING *
)
INSERT INTO observations (
    source_id, raw_document_id, event_id, tipo, ruta, jurisdiccion, localidad, provincia,
    km_desde, km_hasta, descripcion_original, severidad, geom, confianza_extraccion,
    ocurrido_desde, ocurrido_hasta, naturaleza_ventana, publicado_en, vigencia_desde, vigencia_hasta
)
SELECT d.source_id, d.id, e.id, e.tipo, e.ruta, e.jurisdiccion, e.localidad, e.provincia,
       e.km_desde, e.km_hasta, e.resumen, e.severidad, e.geom, 0.8,
       e.ocurrido_desde, e.ocurrido_hasta, e.naturaleza_ventana, e.publicado_en, e.vigencia_desde, e.vigencia_hasta
FROM evento e CROSS JOIN documento d;

INSERT INTO amenazas (tramo_id, ventana_horas, desde, hasta, probabilidad, estado, version_reglas)
SELECT t.id, h.ventana, now(), now() + make_interval(hours => h.ventana),
       CASE t.ruta WHEN 'RN9' THEN 0.65 ELSE 0.35 END,
       CASE t.ruta WHEN 'RN9' THEN 'WARNING'::estado_amenaza ELSE 'WATCH'::estado_amenaza END,
       'demo'
FROM red_vial t CROSS JOIN unnest(ARRAY[6, 12, 24]) AS h(ventana)
WHERE t.origen = 'demo';

SELECT match_geo_reconstruir();

COMMIT;
