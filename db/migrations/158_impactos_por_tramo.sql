-- Validar el par completo. Mantener el registro original aunque la vía
-- vecina o una corrección de ubicación dejen de ser una atribución válida.
CREATE OR REPLACE VIEW hechos_por_tramo_evaluables AS
SELECT t.event_id AS hecho_id,t.tramo_id
  FROM tramos_del_hecho t JOIN hechos_viales_evaluables e ON e.id=t.event_id;

CREATE OR REPLACE VIEW impactos_evaluables AS
SELECT i.* FROM impactos i
 WHERE i.origen<>'automatico' OR i.hecho_id IS NULL OR i.verificado_en IS NOT NULL
    OR EXISTS (SELECT FROM hechos_por_tramo_evaluables h
                WHERE h.hecho_id=i.hecho_id AND h.tramo_id=i.tramo_id);

-- El experto pudo abrir el formulario antes de que cambiara la descripción
-- o la ubicación del hecho. El número de versión incluye también esa edición.
CREATE OR REPLACE VIEW tramos_a_verificar AS
SELECT i.hecho_id,i.tramo_id,min(i.desde) AS desde,max(i.hasta) AS hasta,
       max(i.consecuencia) AS consecuencia,count(*)::int AS filas,
       md5(string_agg(i.id||'-'||i.xmin::text||'-'||e.xmin::text,',' ORDER BY i.id)) AS version
  FROM impactos i JOIN events e ON e.id=i.hecho_id
  JOIN hechos_por_tramo_evaluables h ON h.hecho_id=i.hecho_id AND h.tramo_id=i.tramo_id
 WHERE i.verificado_en IS NULL AND i.origen='automatico' AND i.desde<=statement_timestamp()
 GROUP BY i.hecho_id,i.tramo_id;

CREATE OR REPLACE VIEW catalogo_impactos AS
SELECT i.fenomeno,i.consecuencia::text AS consecuencia,
       count(*) AS filas,
       count(*) FILTER (WHERE i.magnitud IS NOT NULL) AS con_magnitud,
       count(*) FILTER (WHERE i.verificado_en IS NOT NULL) AS verificadas,
       count(*) FILTER (WHERE i.hecho_id IS NULL) AS sin_hecho,
       min(i.magnitud) AS magnitud_min,max(i.magnitud) AS magnitud_max,
       min(i.desde) AS primera,max(i.hasta) AS ultima
  FROM impactos_evaluables i GROUP BY i.fenomeno,i.consecuencia;

-- Todos los fenómenos firmados en una acción deben compartir un instante.
-- clock_timestamp() variaba por fila y la ficha mostraba varias firmas.
CREATE OR REPLACE FUNCTION verificar_tramo(
   p_evento bigint, p_tramo bigint, p_version text, p_consecuencia consecuencia_impacto,
   p_responsable text, p_nota text
) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE cantidad integer;
BEGIN
    IF nullif(btrim(p_responsable),'') IS NULL OR length(p_responsable)>160
       OR nullif(btrim(p_nota),'') IS NULL OR length(p_nota)>4000 OR p_consecuencia IS NULL THEN
        RAISE EXCEPTION 'Completá la verificación' USING ERRCODE='22023';
    END IF;
    PERFORM 1 FROM events WHERE id=p_evento FOR UPDATE;
    PERFORM 1 FROM impactos WHERE hecho_id=p_evento AND tramo_id=p_tramo ORDER BY id FOR UPDATE;
    UPDATE impactos i SET consecuencia=p_consecuencia,origen='corroborado',
           verificado_por=btrim(p_responsable),verificado_en=statement_timestamp(),nota=btrim(p_nota)
      FROM tramos_a_verificar t
     WHERE t.hecho_id=p_evento AND t.tramo_id=p_tramo AND t.version=p_version
       AND i.hecho_id=t.hecho_id AND i.tramo_id=t.tramo_id AND i.origen='automatico'
       AND i.verificado_en IS NULL AND i.desde<=statement_timestamp();
    GET DIAGNOSTICS cantidad=ROW_COUNT;
    IF cantidad=0 THEN RAISE EXCEPTION 'El caso ya cambió' USING ERRCODE='P0152'; END IF;
    RETURN cantidad;
END;
$$;
