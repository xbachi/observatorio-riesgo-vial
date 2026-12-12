-- Los avisos meteorológicos e hidrológicos describen un fenómeno.
-- La presencia de agua en la calzada requiere evidencia vial propia.
INSERT INTO taxonomia_tipo_evento (tipo,categoria,subcategoria,fenomeno) VALUES
    ('lluvia',   'meteorologia','lluvia',  'lluvia'),
    ('tormenta', 'meteorologia','tormenta','lluvia'),
    ('crecida',  'hidrologia',  'crecida', 'crecida')
ON CONFLICT (tipo) DO NOTHING;

-- Corregir sólo clasificaciones mecánicas inequívocas. Preservar cada
-- documento, la identidad y los cuatro tiempos. Se conservan las versiones
-- originales en event_revisiones y se marca la corrección como reproceso.
CREATE TEMP TABLE avisos_a_reclasificar ON COMMIT DROP AS
WITH conocidos AS (
    SELECT o.event_id, s.clave,
           CASE WHEN s.clave='shn' THEN 'crecida'
                WHEN s.clave='smn_alertas' AND split_part(o.id_externo, ':', 2)='41' THEN 'tormenta'
                WHEN s.clave='smn_alertas' AND split_part(o.id_externo, ':', 2)='37' THEN 'lluvia'
                WHEN s.clave IN ('smn_cap','smn_acp') AND o.causa ILIKE '%tormenta%' THEN 'tormenta'
                WHEN s.clave IN ('smn_cap','smn_acp') AND o.causa ~* '(lluvia|precipitac)' THEN 'lluvia'
           END AS nuevo
      FROM observations o JOIN sources s ON s.id=o.source_id
      JOIN events e ON e.id=o.event_id
     WHERE o.tipo='agua_sobre_calzada' AND e.tipo='agua_sobre_calzada'
       AND o.extraido_por='regla' AND starts_with(e.clave_estable, s.clave||':')
       AND s.clave IN ('smn_cap','smn_alertas','smn_acp','shn')
       AND NOT coalesce(e.revisado_por_humano,false)
       AND e.revisado_en IS NULL AND e.veredicto_humano IS NULL
       AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id OR u.destino_id=e.id)
       AND NOT EXISTS (SELECT FROM intervenciones_evento h WHERE h.event_id=e.id)
       AND NOT EXISTS (SELECT FROM revision_partes r WHERE r.event_id=e.id AND r.resuelta_en IS NULL)
       AND NOT EXISTS (SELECT FROM impactos i WHERE i.hecho_id=e.id AND i.verificado_en IS NOT NULL)
)
SELECT event_id, min(nuevo)::tipo_evento AS tipo
  FROM conocidos c
 GROUP BY event_id
HAVING min(nuevo)=max(nuevo) AND count(DISTINCT clave)=1
   AND count(nuevo)=(SELECT count(*) FROM observations o WHERE o.event_id=c.event_id);

SELECT set_config('observatorio.revision_motivo', 'reproceso', true);
UPDATE observations o SET tipo=c.tipo FROM avisos_a_reclasificar c
 WHERE c.event_id=o.event_id AND o.tipo='agua_sobre_calzada';
UPDATE events e SET tipo=c.tipo FROM avisos_a_reclasificar c
 WHERE c.event_id=e.id AND e.tipo='agua_sobre_calzada';
SELECT set_config('observatorio.revision_motivo', '', true);

-- Fuente compartida para las frecuencias y las consecuencias automáticas.
-- Un CAP con certainty=Observed puede describir una tormenta observada y
-- aun así carecer de cualquier constatación de daños en la ruta.
CREATE OR REPLACE VIEW hechos_viales_evaluables AS
SELECT e.* FROM events e
 WHERE e.estado<>'desmentido'
   AND (e.veredicto_humano IS NULL OR e.veredicto_humano='correcto')
   AND coalesce(e.naturaleza_ventana::text, 'desconocida') NOT IN ('pronosticada','anunciada')
   AND e.tipo NOT IN ('lluvia','tormenta','crecida','conflicto_anunciado')
   AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id)
   AND NOT EXISTS (
       SELECT FROM observations o JOIN sources s ON s.id=o.source_id
        WHERE o.event_id=e.id
        GROUP BY o.event_id
       HAVING bool_and(s.clave IN ('smn_cap','smn_alertas','smn_acp','shn'))
   );

-- No borrar impactos históricos ni ocultar testimonios o firmas de campo.
-- Las muestras automáticas de un pronóstico quedan fuera del backtest.
CREATE OR REPLACE VIEW impactos_evaluables AS
SELECT i.* FROM impactos i
 WHERE i.origen<>'automatico' OR i.hecho_id IS NULL OR i.verificado_en IS NOT NULL
    OR EXISTS (SELECT FROM hechos_viales_evaluables e WHERE e.id=i.hecho_id);

CREATE OR REPLACE VIEW tramos_a_verificar AS
SELECT i.hecho_id,i.tramo_id,min(i.desde) AS desde,max(i.hasta) AS hasta,
       max(i.consecuencia) AS consecuencia,count(*)::int AS filas,
       md5(string_agg(i.id||'-'||i.xmin::text,',' ORDER BY i.id)) AS version
  FROM impactos i JOIN hechos_viales_evaluables e ON e.id=i.hecho_id
 WHERE i.verificado_en IS NULL AND i.origen='automatico' AND i.desde<=statement_timestamp()
 GROUP BY i.hecho_id,i.tramo_id;

-- Una emisión que el propio archivo fecha después de su captura no sirve
-- para medir ventaja. Mantener el valor publicado para poder auditarlo.
CREATE OR REPLACE VIEW ventanas_documentales AS
SELECT o.event_id AS id,o.id AS observacion_id,
       o.creado_en AS recibida_en,o.ocurrido_desde,o.naturaleza_ventana,
       EXTRACT(epoch FROM o.ocurrido_desde-o.creado_en)/3600.0 AS horas,
       o.publicado_en IS NOT NULL AND o.publicado_en>o.creado_en AS emision_posterior
  FROM observations o JOIN events e ON e.id=o.event_id
 WHERE o.ocurrido_desde IS NOT NULL AND o.creado_en<=statement_timestamp()
   AND o.naturaleza_ventana IN ('anunciada','pronosticada')
   AND e.estado<>'desmentido' AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id);

CREATE OR REPLACE VIEW primera_ventana_informada AS
SELECT DISTINCT ON (id) id,observacion_id,recibida_en,ocurrido_desde,naturaleza_ventana,horas
  FROM ventanas_documentales WHERE NOT emision_posterior
 ORDER BY id,recibida_en,observacion_id;
