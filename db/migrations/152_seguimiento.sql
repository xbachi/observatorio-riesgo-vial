-- Bitácora de turno. La identidad es el parte o el par tramo/ventana.
-- Un cambio de agrupación o de cálculo no crea otro hilo. Las referencias
-- quedan como instantáneas para no bloquear la depuración del motor.
CREATE TABLE IF NOT EXISTS seguimiento_cambios (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clave text NOT NULL,
    anterior bigint UNIQUE REFERENCES seguimiento_cambios(id),
    registrado_en timestamptz NOT NULL DEFAULT clock_timestamp(),
    responsable text NOT NULL CHECK (length(btrim(responsable)) BETWEEN 1 AND 160),
    nota text NOT NULL CHECK (length(btrim(nota)) BETWEEN 1 AND 4000),
    abierto boolean NOT NULL,
    revisar_en timestamptz CHECK (revisar_en IS NULL OR (abierto AND isfinite(revisar_en))),
    evento_id bigint,
    tramo_id bigint,
    ventana_horas integer,
    amenaza_id bigint,
    referencia jsonb NOT NULL,
    CHECK ((evento_id IS NOT NULL AND tramo_id IS NULL AND amenaza_id IS NULL AND ventana_horas IS NULL)
        OR (evento_id IS NULL AND tramo_id IS NOT NULL AND amenaza_id IS NOT NULL AND ventana_horas IS NOT NULL)),
    CHECK (clave=coalesce('e-'||evento_id, 't-'||ventana_horas||'-'||tramo_id))
);
CREATE INDEX IF NOT EXISTS seguimiento_por_clave ON seguimiento_cambios(clave,id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS seguimiento_inicio ON seguimiento_cambios(clave) WHERE anterior IS NULL;

CREATE OR REPLACE VIEW seguimiento_ultimo AS
    SELECT DISTINCT ON (clave) * FROM seguimiento_cambios ORDER BY clave,id DESC;

CREATE OR REPLACE VIEW seguimiento_actual AS
SELECT s.*, s.abierto AND coalesce(s.revisar_en <= statement_timestamp(),false) AS vencido,
       CASE WHEN s.evento_id IS NULL THEN coalesce(v.vigencia,'sin_datos')
            WHEN u.destino_id IS NOT NULL THEN 'unificado'
            WHEN e.id IS NULL THEN 'sin_datos'
            WHEN p.revision IS NOT NULL OR p.conflicto THEN 'en_revision'
            WHEN p.vigente AND p.desde > statement_timestamp() THEN 'programado'
            WHEN p.vigente THEN 'vigente'
            ELSE 'retirado' END AS vigencia,
       CASE WHEN s.evento_id IS NULL THEN s.amenaza_id IS DISTINCT FROM v.amenaza_id
            ELSE e.id IS NULL OR u.destino_id IS NOT NULL OR e.ultima_actualizacion IS DISTINCT FROM
                       (s.referencia->>'actualizado')::timestamptz
                 OR e.estado::text IS DISTINCT FROM s.referencia->>'estado'
                 OR p.revision IS DISTINCT FROM s.referencia->>'revision'
                 OR e.veredicto_humano::text IS DISTINCT FROM s.referencia->>'veredicto'
       END AS cambio, v.amenaza_id AS calculo_actual, u.destino_id AS unificado_en
  FROM seguimiento_ultimo s
  LEFT JOIN events e ON e.id=s.evento_id
  LEFT JOIN partes_en_seguimiento p ON p.id=s.evento_id
  LEFT JOIN eventos_unificados u ON u.origen_id=s.evento_id
  LEFT JOIN estado_actual_tramo v ON v.tramo_id=s.tramo_id AND v.ventana_horas=s.ventana_horas;

-- Se compara la versión vista por el analista después del bloqueo por clave.
-- Un cierre concurrente no se puede pisar con una ficha abierta en otro turno.
CREATE OR REPLACE FUNCTION registrar_seguimiento(
    p_clave text, p_amenaza bigint, p_anterior bigint, p_abierto boolean,
    p_responsable text, p_nota text, p_revisar_en timestamptz DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
    previo seguimiento_cambios%ROWTYPE;
    evento bigint;
    tramo bigint;
    horas integer;
    datos jsonb;
    nuevo bigint;
BEGIN
    p_responsable := nullif(btrim(p_responsable),'');
    p_nota := nullif(btrim(p_nota),'');
    IF p_clave IS NULL OR p_clave !~ '^(e-[1-9][0-9]{0,15}|t-(6|12|24|72|168)-[1-9][0-9]{0,15})$'
       OR p_abierto IS NULL OR p_responsable IS NULL OR p_nota IS NULL
       OR length(p_responsable)>160 OR length(p_nota)>4000 THEN
        RAISE EXCEPTION 'Verificá la referencia, el responsable y la nota' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_clave,152));
    SELECT * INTO previo FROM seguimiento_cambios WHERE clave=p_clave ORDER BY id DESC LIMIT 1;
    IF previo.id IS DISTINCT FROM p_anterior THEN
        RAISE EXCEPTION 'Otro operador actualizó el caso' USING ERRCODE='P0152';
    END IF;
    IF (NOT p_abierto AND (NOT coalesce(previo.abierto,false) OR p_revisar_en IS NOT NULL))
        OR (p_revisar_en IS NOT NULL AND (NOT isfinite(p_revisar_en) OR p_revisar_en<=clock_timestamp())) THEN
        RAISE EXCEPTION 'Revisá el estado y la próxima revisión' USING ERRCODE='22023';
    END IF;
    IF left(p_clave,2)='e-' THEN
        evento := split_part(p_clave,'-',2)::bigint;
        IF p_amenaza IS NOT NULL THEN RAISE EXCEPTION 'Identidad ambigua' USING ERRCODE='22023'; END IF;
        SELECT jsonb_build_object('ruta',e.ruta,'provincia',e.provincia,'localidad',e.localidad,
            'tipo',e.tipo,'actualizado',e.ultima_actualizacion,'estado',e.estado,
            'veredicto',e.veredicto_humano,'revision',p.revision,'km_desde',e.km_desde,'km_hasta',e.km_hasta)
          INTO datos FROM events e LEFT JOIN partes_en_seguimiento p ON p.id=e.id WHERE e.id=evento;
    ELSE
        tramo := split_part(p_clave,'-',3)::bigint;
        horas := split_part(p_clave,'-',2)::int;
        SELECT jsonb_build_object('ruta',r.ruta,'provincia',r.provincia,'km_desde',r.km_desde,
            'km_hasta',r.km_hasta,'km_oficial',r.km_oficial,'actualizado',a.calculado_en,
            'estado',a.estado,'por_cierre',a.forzada_por_cierre,'version',a.version_reglas)
          INTO datos FROM amenazas a JOIN red_vial r ON r.id=a.tramo_id
         WHERE a.id=p_amenaza AND a.tramo_id=tramo AND a.ventana_horas=horas;
    END IF;
    -- Conservar y poder cerrar la tarea si se retiró la referencia original.
    IF datos IS NULL AND previo.id IS NOT NULL AND previo.amenaza_id IS NOT DISTINCT FROM p_amenaza THEN
        datos := previo.referencia;
    END IF;
    IF datos IS NULL THEN RAISE EXCEPTION 'Referencia inexistente' USING ERRCODE='22023'; END IF;
    INSERT INTO seguimiento_cambios(clave,anterior,responsable,nota,abierto,revisar_en,
                                    evento_id,tramo_id,ventana_horas,amenaza_id,referencia)
    VALUES(p_clave,p_anterior,p_responsable,p_nota,p_abierto,p_revisar_en,evento,tramo,horas,p_amenaza,datos)
    RETURNING id INTO nuevo;
    RETURN nuevo;
END;
$$;

-- Asociar cada tramo visible con el cálculo del mismo corte que usó el mapa.
-- Los cálculos de un grupo pueden ser distintos incluso con igual nivel.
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
   'vinculos',coalesce((SELECT jsonb_object_agg(v.tramo,to_jsonb(v)) FROM vinculos v),'{}'),
   'seguimiento',jsonb_build_object(
        'abiertos',(SELECT count(*) FROM abiertos),
        'vencidos',(SELECT count(*) FROM abiertos WHERE vencido),
        'visibles',coalesce((SELECT jsonb_agg(clave ORDER BY clave) FROM abiertos
             WHERE clave IN (SELECT id FROM casos UNION ALL SELECT clave FROM vinculos)), '[]')))
$$;

-- Una corrección de la evidencia de campo también crea una nueva versión.
-- Compararla dentro del bloqueo que adquiere la función compartida con la CLI.
CREATE OR REPLACE FUNCTION responder_alerta_revisada(
    p_alerta bigint, p_version bigint, p_decision text, p_por text, p_consecuencia text,
    p_nota text, p_observacion jsonb
) RETURNS TABLE(respuesta_id bigint, impacto_id bigint) LANGUAGE plpgsql AS $$
DECLARE version_vista bigint;
BEGIN
    PERFORM 1 FROM alertas WHERE id=p_alerta FOR UPDATE;
    SELECT max(id) INTO version_vista FROM historial_respuesta_alerta WHERE alerta_id=p_alerta;
    IF version_vista IS DISTINCT FROM p_version THEN
        RAISE EXCEPTION 'La respuesta cambió desde que abriste la ficha' USING ERRCODE='P0152';
    END IF;
    RETURN QUERY SELECT r.respuesta_id,r.impacto_id
      FROM registrar_respuesta_alerta(p_alerta,p_decision,p_por,p_consecuencia,p_nota,p_observacion) r;
END;
$$;

-- Un mismo veredicto desde la bandeja y la ficha. Las revisiones explícitas
-- tienen prioridad incluso si el analista había cerrado la versión anterior.
CREATE OR REPLACE VIEW control_partes AS
SELECT e.id,
       CASE WHEN u.origen_id IS NULL THEN coalesce(r.motivo,
            CASE WHEN NOT e.revisado_por_humano AND e.estado<>'desmentido' THEN
              CASE WHEN e.contradicciones <> '[]'::jsonb THEN 'conflicto'
                   WHEN e.estado='dudoso' THEN 'dudoso'
                   WHEN e.confianza<=0.7 OR e.confianza IS NULL THEN 'confianza' END
            END)
       END AS motivo,
       e.estado IN ('activo','dudoso') AND coalesce(e.ocurrido_hasta,e.vigencia_hasta,
           'infinity'::timestamptz)>statement_timestamp() AS activo,
       r.raw_document_id,
       md5(concat_ws('-',e.id,e.xmin,r.id,r.version,u.destino_id,
           (SELECT max(o.id) FROM observations o WHERE o.event_id=e.id))) AS version
  FROM events e
  LEFT JOIN eventos_unificados u ON u.origen_id=e.id
  LEFT JOIN LATERAL (
     SELECT rp.id,rp.motivo,rp.xmin AS version,rp.raw_document_id FROM revision_partes rp
      WHERE rp.event_id=e.id AND rp.resuelta_en IS NULL
      ORDER BY (rp.motivo='nuevo_tras_desmentido') DESC,rp.abierta_en DESC,rp.id DESC LIMIT 1
  ) r ON true;

-- El hecho puede abarcar varios tramos. La firma de un tramo no corrobora los
-- restantes. Se excluyen del muestreo los descartes y los sucesos futuros.
CREATE OR REPLACE VIEW tramos_a_verificar AS
SELECT i.hecho_id,i.tramo_id,min(i.desde) AS desde,max(i.hasta) AS hasta,
       max(i.consecuencia) AS consecuencia,count(*)::int AS filas,
       md5(string_agg(i.id||'-'||i.xmin::text,',' ORDER BY i.id)) AS version
  FROM impactos i JOIN events e ON e.id=i.hecho_id
 WHERE i.verificado_en IS NULL AND i.origen='automatico'
   AND e.estado<>'desmentido' AND i.desde<=statement_timestamp()
   AND (e.veredicto_humano IS NULL OR e.veredicto_humano='correcto')
   AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id)
 GROUP BY i.hecho_id,i.tramo_id;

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
           verificado_por=btrim(p_responsable),verificado_en=clock_timestamp(),nota=btrim(p_nota)
      FROM tramos_a_verificar t
     WHERE t.hecho_id=p_evento AND t.tramo_id=p_tramo AND t.version=p_version
       AND i.hecho_id=t.hecho_id AND i.tramo_id=t.tramo_id AND i.origen='automatico'
       AND i.verificado_en IS NULL AND i.desde<=statement_timestamp();
    GET DIAGNOSTICS cantidad=ROW_COUNT;
    IF cantidad=0 THEN RAISE EXCEPTION 'El caso ya cambió' USING ERRCODE='P0152'; END IF;
    RETURN cantidad;
END;
$$;

-- Ventaja documental. El comienzo y la recepción provienen de la MISMA
-- observación. La existencia previa del evento no adelanta el anuncio.
CREATE OR REPLACE VIEW primera_ventana_informada AS
SELECT DISTINCT ON (o.event_id) o.event_id AS id,o.id AS observacion_id,
       o.creado_en AS recibida_en,o.ocurrido_desde,o.naturaleza_ventana,
       EXTRACT(epoch FROM o.ocurrido_desde-o.creado_en)/3600.0 AS horas
  FROM observations o JOIN events e ON e.id=o.event_id
 WHERE o.ocurrido_desde IS NOT NULL AND o.creado_en<=statement_timestamp()
   AND o.naturaleza_ventana IN ('anunciada','pronosticada')
   AND e.estado<>'desmentido' AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id)
 ORDER BY o.event_id,o.creado_en,o.id;
