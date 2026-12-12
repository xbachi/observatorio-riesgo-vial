-- El dato que identifica el testimonio es el aviso. La hora observada
-- puede faltar o corregirse sin crear una segunda observación de campo.
ALTER TABLE impactos
    ADD COLUMN IF NOT EXISTS alerta_id bigint REFERENCES alertas(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS observado_desde timestamptz,
    ADD COLUMN IF NOT EXISTS observado_hasta timestamptz,
    ADD COLUMN IF NOT EXISTS inicio_confirmado boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS tramo_confirmado boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN impactos.observado_desde IS
    'Inicio observado por el operador. NULL significa hora desconocida. En ese caso desde/hasta son sólo la marca técnica del registro.';
COMMENT ON COLUMN impactos.inicio_confirmado IS
    'El operador identificó el inicio efectivo del impacto. Solo entonces es medible la anticipación.';

-- Reutilizar exclusivamente el vínculo inequívoco guardado en la respuesta.
-- No deducir horas ni agrupar posibles duplicados anteriores por proximidad.
WITH univocos AS (
    SELECT impacto_id, min(alerta_id) AS alerta_id FROM alerta_respuestas
     WHERE impacto_id IS NOT NULL GROUP BY impacto_id HAVING count(*) = 1
)
UPDATE impactos i SET alerta_id = u.alerta_id
  FROM univocos u
 WHERE u.impacto_id = i.id AND i.alerta_id IS NULL
   AND i.hecho_id IS NULL AND i.origen = 'manual';

CREATE UNIQUE INDEX IF NOT EXISTS impactos_unico_por_alerta
    ON impactos(alerta_id) WHERE alerta_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS impactos_unico_externo
    ON impactos(tramo_id, fenomeno, desde) WHERE hecho_id IS NULL AND alerta_id IS NULL;
DROP INDEX IF EXISTS impactos_unico_sin_hecho;

CREATE OR REPLACE FUNCTION objeto_testimonio(v jsonb) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE convertido jsonb;
BEGIN
    IF jsonb_typeof(v) = 'object' THEN RETURN v; END IF;
    IF jsonb_typeof(v) = 'string' THEN
        BEGIN
            convertido := (v #>> '{}')::jsonb;
            IF jsonb_typeof(convertido) = 'object' THEN RETURN convertido; END IF;
        EXCEPTION WHEN invalid_text_representation THEN NULL;
        END;
    END IF;
    RETURN jsonb_build_object('detalle_anterior', v);
END;
$$;

UPDATE impactos SET detalle = objeto_testimonio(detalle)
 WHERE alerta_id IS NOT NULL AND jsonb_typeof(detalle) IS DISTINCT FROM 'object';

CREATE OR REPLACE VIEW testimonios_a_revisar AS
WITH candidatos AS (
    SELECT i.id, i.alerta_id, objeto_testimonio(i.detalle)->>'alerta_id' AS referencia,
           i.observado_desde, i.tramo_confirmado
      FROM impactos i WHERE i.origen = 'manual' AND i.hecho_id IS NULL
), repetidos AS (
    SELECT referencia FROM candidatos WHERE referencia IS NOT NULL
     GROUP BY referencia HAVING count(*) > 1
)
SELECT c.*, (r.referencia IS NOT NULL) AS posible_duplicado
  FROM candidatos c LEFT JOIN repetidos r USING (referencia)
 WHERE r.referencia IS NOT NULL OR c.alerta_id IS NULL
    OR c.observado_desde IS NULL OR NOT c.tramo_confirmado;

CREATE TABLE IF NOT EXISTS historial_respuesta_alerta (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alerta_id bigint NOT NULL REFERENCES alertas(id) ON DELETE CASCADE,
    registrada_en timestamptz NOT NULL,
    responsable text NOT NULL,
    respuesta jsonb NOT NULL,
    testimonio jsonb
);
CREATE INDEX IF NOT EXISTS ix_historial_respuesta_alerta
    ON historial_respuesta_alerta(alerta_id, registrada_en DESC, id DESC);

CREATE OR REPLACE FUNCTION registrar_respuesta_alerta(
    p_alerta bigint, p_decision text, p_por text, p_consecuencia text, p_nota text,
    p_observacion jsonb DEFAULT '{}', p_ahora timestamptz DEFAULT statement_timestamp()
) RETURNS TABLE(respuesta_id bigint, impacto_id bigint, alerta_id bigint, decision text, que_paso text)
LANGUAGE plpgsql AS $$
DECLARE
    aviso alertas%ROWTYPE;
    anterior impactos%ROWTYPE;
    respuesta alerta_respuestas%ROWTYPE;
    previo jsonb;
    testimonio jsonb;
    id_impacto bigint;
    tramo bigint;
    localizado boolean;
    inicio timestamptz;
    fin timestamptz;
    confirmado boolean;
    cambia_medicion boolean;
    fenomeno_elegido text;
    dato jsonb;
    t text;
BEGIN
    p_por := nullif(btrim(p_por), '');
    p_nota := nullif(btrim(p_nota), '');
    IF p_por IS NULL OR length(p_por) > 160 OR length(p_nota) > 4000 OR p_ahora IS NULL THEN
        RAISE EXCEPTION 'Verificá el responsable y la extensión de la nota' USING ERRCODE = '22023';
    END IF;
    IF jsonb_typeof(p_observacion) IS DISTINCT FROM 'object'
        OR length(p_observacion->>'evidencia') > 4000 THEN
        RAISE EXCEPTION 'Datos de observación inválidos' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO aviso FROM alertas a WHERE a.id = p_alerta FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'No existe la alerta %', p_alerta USING ERRCODE = '22023'; END IF;
    SELECT * INTO respuesta FROM alerta_respuestas r WHERE r.alerta_id = p_alerta;
    previo := to_jsonb(respuesta);
    id_impacto := respuesta.impacto_id;
    IF p_consecuencia IS NOT NULL THEN
        SELECT * INTO anterior FROM impactos i WHERE i.alerta_id = p_alerta FOR UPDATE;
        IF id_impacto IS NOT NULL AND anterior.id IS DISTINCT FROM id_impacto THEN
            RAISE EXCEPTION 'Revisá el vínculo previo del testimonio antes de corregirlo' USING ERRCODE = '22023';
        END IF;
        tramo := coalesce((p_observacion->>'tramo_id')::bigint, anterior.tramo_id, aviso.tramo_id);
        localizado := aviso.tramos = 1 OR coalesce(anterior.tramo_confirmado, false)
                     OR p_observacion->>'tramo_id' IS NOT NULL;
        IF tramo <> aviso.tramo_id AND NOT EXISTS (
            SELECT 1 FROM alerta_amenaza m WHERE m.alerta_id = p_alerta AND m.tramo_id = tramo
        ) THEN
            RAISE EXCEPTION 'El tramo está fuera del aviso' USING ERRCODE = '22023';
        END IF;

        FOREACH t IN ARRAY ARRAY[p_observacion->>'desde',p_observacion->>'hasta'] LOOP
            IF t IS NOT NULL AND t !~ '(Z|[+-][0-9]{2}:[0-9]{2})$' THEN
                RAISE EXCEPTION 'La hora debe incluir zona horaria' USING ERRCODE = '22023';
            END IF;
        END LOOP;
        IF coalesce((p_observacion->>'hora_desconocida')::boolean,false) THEN
            IF p_observacion ?| ARRAY['desde','hasta']
               OR coalesce((p_observacion->>'inicio_confirmado')::boolean,false) THEN
                RAISE EXCEPTION 'No combines hora desconocida con un intervalo' USING ERRCODE = '22023';
            END IF;
            inicio := NULL;
            fin := NULL;
            confirmado := false;
        ELSIF p_observacion ? 'desde' OR p_observacion ? 'hasta' THEN
            inicio := (p_observacion->>'desde')::timestamptz;
            fin := coalesce((p_observacion->>'hasta')::timestamptz, inicio);
            confirmado := coalesce((p_observacion->>'inicio_confirmado')::boolean,false);
            IF inicio IS NULL OR NOT isfinite(inicio) OR NOT isfinite(fin) OR fin < inicio OR fin > p_ahora THEN
                RAISE EXCEPTION 'El intervalo debe estar ordenado y haber ocurrido' USING ERRCODE = '22023';
            END IF;
        ELSE
            inicio := anterior.observado_desde;
            fin := anterior.observado_hasta;
            confirmado := coalesce((p_observacion->>'inicio_confirmado')::boolean,
                                     anterior.inicio_confirmado, false);
        END IF;
        IF p_consecuencia = 'sin_impacto' THEN confirmado := false; END IF;
        IF inicio IS NULL AND coalesce((p_observacion->>'inicio_confirmado')::boolean,false) THEN
            RAISE EXCEPTION 'Indicá el comienzo observado' USING ERRCODE = '22023';
        END IF;
        SELECT CASE WHEN count(*) = 1 THEN min(f) ELSE 'reporte_vial' END
          INTO fenomeno_elegido FROM unnest(aviso.fenomenos) f
         WHERE f IN ('lluvia','viento','nieve','visibilidad','crecida','fuego','bloqueo','conflicto');
        IF p_observacion->>'fenomeno' IS NOT NULL THEN
            fenomeno_elegido := p_observacion->>'fenomeno';
            IF NOT (fenomeno_elegido = ANY(aviso.fenomenos) AND
                    fenomeno_elegido IN ('lluvia','viento','nieve','visibilidad','crecida','fuego','bloqueo','conflicto'))
               AND fenomeno_elegido <> 'reporte_vial' THEN
                RAISE EXCEPTION 'El fenómeno no corresponde al aviso' USING ERRCODE = '22023';
            END IF;
        ELSIF anterior.fenomeno IS NOT NULL THEN
            fenomeno_elegido := anterior.fenomeno;
        END IF;
        IF fenomeno_elegido = 'viento' THEN fenomeno_elegido := 'rafaga'; END IF;
        dato := coalesce(anterior.detalle,'{}'::jsonb) || jsonb_build_object(
            'origen_dato','respuesta_a_alerta','alerta_id',aviso.id,'estado_alertado',aviso.estado,
            'ventana_horas',aviso.ventana_horas,'ruta',aviso.ruta,'km_desde',aviso.km_desde,
            'km_hasta',aviso.km_hasta,'tramos_del_grupo',aviso.tramos,'fenomenos',aviso.fenomenos,
            'testimonios',1,'hora_conocida',inicio IS NOT NULL,
            'evidencia',coalesce(nullif(btrim(p_observacion->>'evidencia'),''),anterior.detalle->>'evidencia')
        );
        IF anterior.id IS NULL THEN
            INSERT INTO impactos (tramo_id,alerta_id,fenomeno,desde,hasta,consecuencia,origen,
                verificado_por,verificado_en,nota,detalle,observado_desde,observado_hasta,
                inicio_confirmado,tramo_confirmado)
            VALUES (tramo,p_alerta,fenomeno_elegido,coalesce(inicio,p_ahora),coalesce(fin,p_ahora),
                p_consecuencia::consecuencia_impacto,'manual',p_por,p_ahora,p_nota,dato,inicio,fin,
                confirmado,localizado)
            RETURNING id INTO id_impacto;
        ELSE
            id_impacto := anterior.id;
            cambia_medicion := (tramo, fenomeno_elegido, inicio, fin) IS DISTINCT FROM
                (anterior.tramo_id, anterior.fenomeno, anterior.observado_desde, anterior.observado_hasta);
            UPDATE impactos i SET tramo_id = tramo, fenomeno = fenomeno_elegido,
                desde = coalesce(inicio, CASE WHEN cambia_medicion THEN p_ahora ELSE i.desde END),
                hasta = coalesce(fin, CASE WHEN cambia_medicion THEN p_ahora ELSE i.hasta END),
                consecuencia = p_consecuencia::consecuencia_impacto, verificado_por = p_por,
                verificado_en = p_ahora, nota = coalesce(p_nota,i.nota), detalle = dato,
                observado_desde = inicio, observado_hasta = fin, inicio_confirmado = confirmado,
                tramo_confirmado = localizado,
                magnitud = CASE WHEN NOT cambia_medicion THEN i.magnitud END,
                magnitud_unidad = CASE WHEN NOT cambia_medicion THEN i.magnitud_unidad END,
                magnitud_fuente = CASE WHEN NOT cambia_medicion THEN i.magnitud_fuente END
             WHERE i.id = id_impacto AND (i.tramo_id,i.fenomeno,i.consecuencia::text,i.verificado_por,
                i.nota,i.detalle,i.observado_desde,i.observado_hasta,i.inicio_confirmado,i.tramo_confirmado)
                IS DISTINCT FROM (tramo,fenomeno_elegido,p_consecuencia,p_por,coalesce(p_nota,i.nota),
                                   dato,inicio,fin,confirmado,localizado);
        END IF;
    ELSIF p_observacion <> '{}'::jsonb THEN
        RAISE EXCEPTION 'Una decisión pendiente no acredita una observación' USING ERRCODE = '22023';
    END IF;

    INSERT INTO alerta_respuestas AS r (alerta_id,respondida_en,respondido_por,decision,que_paso,impacto_id,nota)
    VALUES (p_alerta,p_ahora,p_por,p_decision::decision_operador,
            coalesce(p_consecuencia::consecuencia_impacto,respuesta.que_paso),id_impacto,p_nota)
    ON CONFLICT ON CONSTRAINT alerta_respuestas_una_por_alerta DO UPDATE SET
        respondida_en = excluded.respondida_en, respondido_por = excluded.respondido_por,
        decision = excluded.decision, que_paso = coalesce(excluded.que_paso,r.que_paso),
        impacto_id = coalesce(excluded.impacto_id,r.impacto_id), nota = coalesce(excluded.nota,r.nota)
      WHERE (r.respondido_por,r.decision,r.que_paso,r.impacto_id,r.nota) IS DISTINCT FROM
        (excluded.respondido_por,excluded.decision,coalesce(excluded.que_paso,r.que_paso),
         coalesce(excluded.impacto_id,r.impacto_id),coalesce(excluded.nota,r.nota));

    SELECT * INTO respuesta FROM alerta_respuestas r WHERE r.alerta_id = p_alerta;
    SELECT to_jsonb(i) INTO testimonio FROM impactos i WHERE i.id = respuesta.impacto_id;
    IF previo IS DISTINCT FROM to_jsonb(respuesta)
        OR (p_consecuencia IS NOT NULL AND to_jsonb(anterior) IS DISTINCT FROM testimonio) THEN
        INSERT INTO historial_respuesta_alerta(alerta_id,registrada_en,responsable,respuesta,testimonio)
        VALUES (p_alerta,p_ahora,p_por,to_jsonb(respuesta),testimonio);
    END IF;
    RETURN QUERY SELECT respuesta.id, respuesta.impacto_id, p_alerta, respuesta.decision::text,
                        respuesta.que_paso::text;
END;
$$;
