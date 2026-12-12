-- Comparar cada emisión con su propia recepción. Una fuente nueva
-- puede publicar después de que otra ya haya informado el mismo parte.
CREATE OR REPLACE FUNCTION accesos_territoriales(situacion jsonb)
RETURNS jsonb LANGUAGE sql STABLE AS $$
WITH casos AS (
    SELECT * FROM jsonb_to_recordset(situacion->'casos') AS c(id text,tramos bigint[])
), tramos AS (
    SELECT DISTINCT unnest(tramos) AS id FROM casos
), vinculos AS (
    SELECT r.id AS tramo, a.amenaza_id AS amenaza, r.ruta, r.km_desde, r.km_hasta, r.km_oficial,
           't-'||a.ventana_horas||'-'||r.id AS clave
      FROM tramos t JOIN red_vial r ON r.id=t.id
      JOIN estado_actual_tramo a ON a.tramo_id=t.id
       AND a.ventana_horas=(situacion->'cobertura'->>'horas')::int AND a.vigencia='vigente'
), abiertos AS (
    SELECT clave,revisar_en<=statement_timestamp() AS vencido FROM seguimiento_ultimo WHERE abierto
)
SELECT situacion || jsonb_build_object(
   'casos',coalesce((
     SELECT jsonb_agg(c.dato || jsonb_build_object('recibido_en', (
         SELECT min(o.creado_en) FROM observations o
          WHERE o.event_id=(c.dato->>'evento_id')::bigint
            AND o.publicado_en=(c.dato->>'publicado_en')::timestamptz
     )) ORDER BY c.orden)
     FROM jsonb_array_elements(situacion->'casos') WITH ORDINALITY AS c(dato,orden)
   ),'[]'),
   'vinculos',coalesce((SELECT jsonb_object_agg(v.tramo,to_jsonb(v)) FROM vinculos v),'{}'),
   'seguimiento',jsonb_build_object(
        'abiertos',(SELECT count(*) FROM abiertos),
        'vencidos',(SELECT count(*) FROM abiertos WHERE vencido),
        'visibles',coalesce((SELECT jsonb_agg(clave ORDER BY clave) FROM abiertos
             WHERE clave IN (SELECT id FROM casos UNION ALL SELECT clave FROM vinculos)), '[]')))
$$;
