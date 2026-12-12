-- Una coincidencia de CAP agrupa tarjetas, sin unificar eventos, cálculos
-- ni bitácoras. No atribuir una provincia ni una zona por el primer tramo.
CREATE OR REPLACE FUNCTION zona_smn_de_poligono(g geometry)
RETURNS integer LANGUAGE sql STABLE STRICT PARALLEL SAFE AS $$
    -- El CAP escribe menos dígitos que el catálogo. Verificar tanto el borde
    -- como la superficie y abstenerse si hay más de una coincidencia.
    SELECT CASE WHEN ST_Dimension(g)=2 AND NOT ST_IsEmpty(g) AND ST_IsValid(g,0) THEN (
    SELECT CASE WHEN count(*)=1 THEN min(z.id_smn) END
      FROM zonas_smn z
     WHERE z.geom::geometry && g
       AND ST_IsValid(z.geom::geometry,0)
       AND ST_Covers(z.geom::geometry,ST_PointOnSurface(g))
       AND abs(ST_Area(g)/nullif(ST_Area(z.geom::geometry),0)-1) <= 0.00001
       AND ST_HausdorffDistance(ST_Boundary(g),ST_Boundary(z.geom::geometry)) <= 0.000001
    ) END
$$;

-- Algunos CAP codifican un hueco concatenando dos anillos cerrados en
-- un único polygon, y vuelven al primer punto. El segmento que une los
-- anillos cruza el área excluida. ST_MakeValid del trazado completo puede
-- agregar superficie. Solo se reconocen dos anillos explícitos si el
-- resultado es válido y reproduce una única zona del catálogo del SMN.
CREATE OR REPLACE FUNCTION zona_con_hueco_cap(g geometry)
RETURNS integer LANGUAGE plpgsql STABLE STRICT AS $$
DECLARE
    linea geometry;
    n int;
    fin int;
    reconstruida geometry;
    zona int;
    catalogo geometry;
BEGIN
    IF ST_GeometryType(g)<>'ST_Polygon' OR ST_NumInteriorRings(g)<>0 OR ST_IsValid(g,0)
        THEN RETURN NULL; END IF;
    linea := ST_ExteriorRing(g);
    n := ST_NPoints(linea);
    IF n<9 THEN RETURN NULL; END IF;
    SELECT min(i) INTO fin FROM generate_series(4,n-5) i
     WHERE ST_Equals(ST_StartPoint(linea),ST_PointN(linea,i));
    IF fin IS NULL OR NOT ST_Equals(ST_PointN(linea,fin+1),ST_PointN(linea,n-1))
        THEN RETURN NULL; END IF;
    reconstruida := ST_MakePolygon(
        ST_MakeLine(ARRAY(SELECT ST_PointN(linea,i) FROM generate_series(1,fin) i ORDER BY i)),
        ARRAY[ST_MakeLine(ARRAY(SELECT ST_PointN(linea,i) FROM generate_series(fin+1,n-1) i ORDER BY i))]
    );
    IF NOT ST_IsValid(reconstruida,0) THEN RETURN NULL; END IF;
    zona := zona_smn_de_poligono(reconstruida);
    IF zona IS NULL THEN RETURN NULL; END IF;
    SELECT ST_SnapToGrid(z.geom::geometry,0.000001) INTO catalogo
      FROM zonas_smn z WHERE z.id_smn=zona;
    reconstruida := ST_SnapToGrid(reconstruida,0.000001);
    IF ST_IsEmpty(catalogo) OR NOT ST_IsValid(catalogo,0)
        OR ST_IsEmpty(reconstruida) OR NOT ST_IsValid(reconstruida,0) THEN RETURN NULL; END IF;
    RETURN CASE WHEN ST_Equals(catalogo,reconstruida) THEN zona END;
END
$$;

ALTER TABLE observations ADD COLUMN IF NOT EXISTS contorno_cap_original geography;
ALTER TABLE observations ADD COLUMN IF NOT EXISTS zona_recuperada_smn integer;
COMMENT ON COLUMN observations.contorno_cap_original IS
    'Polígono CAP inválido antes de evaluar su geometría. El XML permanece intacto en raw_documents.';
COMMENT ON COLUMN observations.zona_recuperada_smn IS
    'Catálogo usado para validar dos anillos explícitos. NULL con contorno_cap_original indica abstención.';

-- Antes de que los triggers de match y la consolidación vean la geometría.
-- Repetir UPDATE SET geom=geom sobre un dato corregido conserva la auditoría.
CREATE OR REPLACE FUNCTION validar_area_smn_cap()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    zona integer;
BEGIN
    IF TG_OP='UPDATE' AND OLD.contorno_cap_original IS NOT NULL THEN
        IF ST_AsBinary(OLD.geom) IS NOT DISTINCT FROM ST_AsBinary(NEW.geom)
            AND OLD.source_id=NEW.source_id THEN RETURN NEW; END IF;
        NEW.contorno_cap_original := NULL;
        NEW.zona_recuperada_smn := NULL;
    END IF;
    IF NEW.geom IS NULL OR ST_Dimension(NEW.geom::geometry)<>2
       OR NOT EXISTS (SELECT FROM sources s WHERE s.id=NEW.source_id AND s.clave='smn_cap')
       OR ST_IsValid(NEW.geom::geometry,0) THEN RETURN NEW; END IF;
    NEW.contorno_cap_original := NEW.geom;
    zona := zona_con_hueco_cap(NEW.geom::geometry);
    NEW.zona_recuperada_smn := zona;
    NEW.geom := (SELECT z.geom FROM zonas_smn z WHERE z.id_smn=zona);
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS tr_validar_area_smn_cap ON observations;
CREATE TRIGGER tr_validar_area_smn_cap BEFORE INSERT OR UPDATE OF geom ON observations
    FOR EACH ROW EXECUTE FUNCTION validar_area_smn_cap();

-- Reparar también los enlaces históricos de avisos automáticos simples,
-- conservando las dos geometrías y las decisiones humanas. La comparación
-- binaria evita reemplazar una ubicación elegida de otra fuente.
CREATE TEMP TABLE areas_cap_a_verificar ON COMMIT DROP AS
SELECT o.id AS observacion_id,e.id AS evento_id FROM observations o
  JOIN sources s ON s.id=o.source_id AND s.clave='smn_cap'
  JOIN events e ON e.id=o.event_id
 WHERE o.extraido_por='regla' AND starts_with(e.clave_estable,'smn_cap:')
   AND ST_Dimension(o.geom::geometry)=2 AND NOT ST_IsValid(o.geom::geometry,0)
   AND ST_AsBinary(e.geom)=ST_AsBinary(o.geom) AND NOT coalesce(e.geom_derivada,false)
   AND NOT coalesce(e.revisado_por_humano,false)
   AND e.revisado_en IS NULL AND e.veredicto_humano IS NULL
   AND NOT EXISTS (SELECT FROM observations x WHERE x.event_id=e.id AND x.id<>o.id)
   AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id OR u.destino_id=e.id)
   AND NOT EXISTS (SELECT FROM intervenciones_evento h WHERE h.event_id=e.id)
   AND NOT EXISTS (SELECT FROM revision_partes r WHERE r.event_id=e.id)
   AND NOT EXISTS (SELECT FROM seguimiento_cambios h WHERE h.clave='e-'||e.id)
   AND NOT EXISTS (SELECT FROM impactos i WHERE i.hecho_id=e.id AND i.verificado_en IS NOT NULL);

SELECT set_config('observatorio.revision_motivo','reproceso',true);
UPDATE observations o SET geom=o.geom FROM areas_cap_a_verificar v WHERE o.id=v.observacion_id;
UPDATE events e SET geom=o.geom FROM areas_cap_a_verificar v JOIN observations o ON o.id=v.observacion_id
 WHERE e.id=v.evento_id;
SELECT set_config('observatorio.revision_motivo','',true);

-- La ficha, el historial y la cola de revisión también pueden contener
-- partes ya vencidos. Consultar el contorno completo, nunca el simplificado.
CREATE OR REPLACE FUNCTION rotulo_zona_smn(g geometry)
RETURNS jsonb LANGUAGE sql STABLE STRICT PARALLEL SAFE AS $$
    SELECT jsonb_build_object('id',z.id_smn,'nombre',z.nombre)
      FROM zonas_smn z WHERE z.id_smn=(SELECT zona_smn_de_poligono(g))
$$;

CREATE OR REPLACE VIEW avisos_cap_territorio AS
SELECT e.id AS evento_id,o.id AS observacion_id,o.raw_document_id AS documento_id,
       o.creado_en AS recibido_en,o.publicado_en,o.causa,o.source_id,
       r.estado='parcial' AS entrega_parcial,
       zona_smn_de_poligono(e.geom::geometry) AS zona_id,
       CASE WHEN e.estado='activo' AND e.naturaleza_ventana='pronosticada'
                 AND e.ocurrido_desde IS NOT NULL AND e.ocurrido_hasta IS NOT NULL
                 AND e.publicado_en=o.publicado_en AND o.raw_document_id IS NOT NULL
                 AND e.geom IS NOT NULL AND e.tipo=o.tipo AND e.severidad=o.severidad AND e.resumen IS NOT NULL
                 AND e.ruta IS NULL AND e.veredicto_humano IS NULL AND e.revisado_en IS NULL
                 AND NOT coalesce(e.revisado_por_humano,false)
                 AND coalesce(e.contradicciones,'[]')='[]' AND o.extraido_por='regla'
                 AND NOT EXISTS (SELECT FROM observations x WHERE x.event_id=e.id AND x.id<>o.id)
                 AND NOT EXISTS (SELECT FROM intervenciones_evento i WHERE i.event_id=e.id)
                 AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id OR u.destino_id=e.id)
                 AND NOT EXISTS (SELECT FROM revision_partes r WHERE r.event_id=e.id)
                 AND NOT EXISTS (SELECT FROM seguimiento_cambios h WHERE h.clave='e-'||e.id)
                 AND NOT EXISTS (SELECT FROM impactos i WHERE i.hecho_id=e.id AND i.verificado_en IS NOT NULL)
            THEN jsonb_build_array(
                 date_trunc('minute',o.publicado_en),e.tipo,e.severidad,e.confianza,e.localidad,
                 e.provincia,e.ocurrido_desde,e.ocurrido_hasta,e.naturaleza_ventana,o.causa,
                 e.probabilidad_ocurrencia,ST_AsEWKB(e.geom::geometry),ST_AsEWKB(o.contorno_cap_original::geometry),
                 regexp_replace(e.resumen,'^([^:()]+) \(emitido [0-9T+:.Z-]+\): ','\1: '),
                 regexp_replace(o.descripcion_original,'^([^:()]+) \(emitido [0-9T+:.Z-]+\): ','\1: '))
       END AS coincidencia,
       CASE WHEN o.zona_recuperada_smn IS NOT NULL THEN 'catalogo'
            WHEN o.contorno_cap_original IS NOT NULL THEN 'sin_area'
            WHEN NOT ST_IsValid(e.geom::geometry,0) THEN 'revisar' END AS control_area
  FROM events e
  JOIN LATERAL (
     SELECT o.* FROM observations o JOIN sources s ON s.id=o.source_id AND s.clave='smn_cap'
      WHERE o.event_id=e.id ORDER BY o.creado_en DESC,o.id DESC LIMIT 1
  ) o ON true
  LEFT JOIN raw_documents d ON d.id=o.raw_document_id
  LEFT JOIN ingestion_runs r ON r.id=d.ingestion_run_id
 WHERE starts_with(e.clave_estable,'smn_cap:') AND e.estado IN ('activo','dudoso')
   AND (ST_GeometryType(e.geom::geometry) IN ('ST_Polygon','ST_MultiPolygon')
        OR (e.geom IS NULL AND o.contorno_cap_original IS NOT NULL));

-- El contorno mostrado sigue siendo el original. Para buscar rutas y colocar
-- la marca hay que usar la MISMA intersección de área y zona. El contacto
-- de bordes de zonas vecinas no extiende un aviso a la zona de al lado.
CREATE OR REPLACE FUNCTION sector_de_aviso(g geometry, area geometry, zona geometry)
RETURNS geometry LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
DECLARE
    sector geometry := g;
BEGIN
    IF sector IS NULL OR ST_IsEmpty(sector) THEN RETURN NULL; END IF;
    IF area IS NOT NULL AND NOT ST_Covers(area,sector) THEN
        IF NOT ST_Intersects(area,sector) THEN RETURN NULL; END IF;
        sector := ST_CollectionExtract(ST_Intersection(sector,area),3);
    END IF;
    IF zona IS NOT NULL AND NOT ST_Covers(zona,sector) THEN
        IF NOT ST_Intersects(zona,sector) THEN RETURN NULL; END IF;
        sector := ST_CollectionExtract(ST_Intersection(sector,zona),3);
    END IF;
    RETURN CASE WHEN NOT ST_IsEmpty(sector) THEN sector END;
END
$$;

-- El catálogo provincial se subdivide para evitar intersectar cientos de
-- miles de vértices por aviso. Elegir un punto interior de la zona filtrada.
CREATE OR REPLACE FUNCTION punto_de_aviso(g geometry, provincia text)
RETURNS geometry LANGUAGE plpgsql STABLE PARALLEL SAFE AS $$
DECLARE
    punto geometry := ST_PointOnSurface(g);
BEGIN
    IF g IS NULL OR provincia IS NULL THEN RETURN punto; END IF;
    IF EXISTS (SELECT FROM provincias_partes pp JOIN provincias p USING(in1)
                WHERE sin_acentos(p.nombre)=sin_acentos(provincia)
                  AND ST_Contains(pp.geom,punto)) THEN RETURN punto; END IF;
    SELECT ST_PointOnSurface(ST_CollectionExtract(ST_Intersection(pp.geom,g),3))
      INTO punto FROM provincias_partes pp JOIN provincias p USING(in1)
     WHERE sin_acentos(p.nombre)=sin_acentos(provincia)
       AND pp.geom && g AND ST_Relate(pp.geom,g,'2********')
     ORDER BY ST_Distance(pp.geom,ST_PointOnSurface(g)),pp.id LIMIT 1;
    RETURN punto;
END
$$;

CREATE OR REPLACE FUNCTION rutas_de_aviso(evento bigint, sector geometry, p_provincia text, buscar text DEFAULT NULL)
RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT coalesce(array_agg(DISTINCT r.ruta ORDER BY r.ruta),'{}'::text[])
      FROM evento_tramo m JOIN red_vial r ON r.id=m.tramo_id
     WHERE m.event_id=evento AND r.ruta IS NOT NULL AND r.geom IS NOT NULL
       AND (p_provincia IS NULL OR sin_acentos(r.provincia)=sin_acentos(p_provincia))
       AND (buscar IS NULL OR regexp_replace(sin_acentos(r.ruta),'[^a-z0-9]','','g')=buscar)
       AND r.geom::geometry && sector AND ST_Relate(r.geom::geometry,sector,'T********')
$$;


-- Ahora (0) muestra partes en curso. Usa 6 h sólo para buscar el respaldo
-- oficial más cercano. Nunca presenta una probabilidad de 6 h como instantánea.
CREATE OR REPLACE FUNCTION situacion_territorial(
    p_ventana integer DEFAULT 24, p_provincia text DEFAULT NULL, p_zona integer DEFAULT NULL,
    p_area geometry DEFAULT NULL, p_buscar text DEFAULT NULL, p_clase text DEFAULT NULL,
    p_nivel text DEFAULT NULL, p_fenomeno text DEFAULT NULL, p_orden text DEFAULT 'prioridad',
    p_pagina integer DEFAULT 1, p_seleccion text DEFAULT NULL, p_tamano integer DEFAULT 40
) RETURNS jsonb LANGUAGE sql STABLE SET jit=off AS $$
-- En consultas interactivas la compilación JIT puede costar más que
-- recorrer una sola zona. La opción queda acotada a esta función.
WITH parametros AS (
    SELECT statement_timestamp() AS corte, coalesce(nullif(p_ventana, 0), 6) AS horas,
           (SELECT z.geom::geometry FROM zonas_smn z WHERE z.id_smn=p_zona) AS zona,
           least(100,greatest(1,p_tamano)) AS tamano,
           regexp_replace(sin_acentos(p_buscar),'[^a-z0-9]', '', 'g') AS busqueda
), red AS MATERIALIZED (
    SELECT r.id, r.ruta, r.km_desde, r.km_hasta, r.provincia, r.jurisdiccion, r.geom,
           r.km_oficial, r.tmda
      FROM red_vial r WHERE pertenece_territorio(r.geom, r.provincia, p_provincia,p_zona,p_area)
), estado AS MATERIALIZED (
    SELECT v.*, r.ruta, r.km_desde, r.km_hasta, r.provincia, r.jurisdiccion, r.geom, r.km_oficial
      FROM estado_actual_tramo v JOIN red r ON r.id=v.tramo_id
     WHERE v.ventana_horas=(SELECT horas FROM parametros)
), activos AS MATERIALIZED (
    SELECT * FROM estado WHERE vigencia='vigente' AND estado IN ('WATCH','WARNING','CRITICAL')
), confirmados AS (
    SELECT ev.event_id, (array_agg(a.amenaza_id ORDER BY a.tramo_id))[1] AS amenaza_id,
           array_agg(DISTINCT a.tramo_id ORDER BY a.tramo_id) AS tramos,
           min(a.vigente_hasta) AS vigente_hasta, max(a.evaluado_en) AS evaluado_en,
           bool_or(a.cobertura_degradada) AS degradada
      FROM activos a JOIN amenaza_evidencia ev ON ev.amenaza_id=a.amenaza_id
     WHERE a.forzada_por_cierre AND ev.senal='cierre_confirmado' AND ev.aporte>0
       AND ev.event_id IS NOT NULL AND coalesce(ev.detalle->>'en_sombra','false') <> 'true'
     GROUP BY ev.event_id
), cap AS MATERIALIZED (
    SELECT a.evento_id, a.zona_id, a.source_id, a.control_area, bool_or(a.entrega_parcial) OVER w AS entrega_parcial,
           max(a.recibido_en) OVER w AS ultima_recepcion,
           first_value(a.evento_id) OVER w AS elegido,
           min(a.evento_id) OVER w AS primero,
           jsonb_agg(jsonb_build_object(
               'evento',a.evento_id,'documento',a.documento_id,
               'publicado',a.publicado_en,'recibido',a.recibido_en
           )) OVER w AS partes
      FROM avisos_cap_territorio a
    WINDOW w AS (
        PARTITION BY coalesce(a.coincidencia,to_jsonb(a.evento_id))
        ORDER BY ('e-'||a.evento_id=p_seleccion) DESC NULLS LAST,a.evento_id
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    )
), candidatos AS MATERIALIZED (
    SELECT e.*, c.amenaza_id, c.tramos, c.vigente_hasta, c.evaluado_en, c.degradada,
           a.source_id AS fuente_cap, a.entrega_parcial, a.control_area,
           CASE WHEN jsonb_array_length(a.partes)>1 THEN a.ultima_recepcion
                ELSE e.ultima_actualizacion END AS orden_fecha,
           (ctl.motivo IS NOT NULL OR e.conflicto OR e.estado='dudoso') AS pendiente,
           ctl.motivo AS motivo_pendiente, a.partes AS coincidentes,
           coalesce(a.primero,e.id) AS id_orden,
           z.id_smn AS zona_id, z.nombre AS zona_nombre,
           coalesce(e.provincia,r.provincia) AS provincia_ubicada,
           CASE WHEN a.control_area IN ('sin_area','revisar') THEN NULL
                ELSE coalesce(e.geom,r.geom) END AS ubicacion,
           coalesce(e.ruta IS NULL AND ST_Dimension(e.geom::geometry)=2
                    AND coalesce(a.control_area,'')<>'revisar',false) AS poligono
      FROM partes_en_seguimiento e CROSS JOIN parametros p
      JOIN control_partes ctl ON ctl.id=e.id
      LEFT JOIN cap a ON a.evento_id=e.id
      LEFT JOIN zonas_smn z ON z.id_smn=CASE
          WHEN a.evento_id IS NOT NULL THEN a.zona_id
          WHEN e.ruta IS NULL AND ST_Dimension(e.geom::geometry)=2
              THEN zona_smn_de_poligono(e.geom::geometry) END
      LEFT JOIN confirmados c ON c.event_id=e.id
      LEFT JOIN LATERAL (
          SELECT t.provincia,t.geom FROM (
              SELECT unnest(c.tramos) AS id
              UNION ALL SELECT m.tramo_id FROM evento_tramo m WHERE m.event_id=e.id
          ) enlazados JOIN red_vial t ON t.id=enlazados.id
          WHERE e.geom IS NULL OR (e.provincia IS NULL AND ST_Dimension(e.geom::geometry)<>2)
          ORDER BY (p_provincia IS NOT NULL AND sin_acentos(t.provincia)=sin_acentos(p_provincia))
                   DESC NULLS LAST, t.id LIMIT 1
      ) r ON true
     WHERE (a.evento_id IS NULL OR a.elegido=e.id)
       AND (p_zona IS NULL OR z.id_smn IS NULL OR z.id_smn=p_zona)
       AND ((e.vigente AND (e.desde IS NULL OR
                  CASE WHEN p_ventana=0 THEN e.desde <= p.corte
                       ELSE e.desde < p.corte+make_interval(hours=>p.horas) END))
            OR (NOT e.vigente AND e.revision IS NOT NULL))
), sectores AS MATERIALIZED (
    SELECT e.*, CASE WHEN poligono THEN
             sector_de_aviso(e.geom::geometry,p_area,CASE WHEN e.zona_id IS NULL THEN p.zona END)
           END AS sector
      FROM candidatos e CROSS JOIN parametros p
     WHERE (p_zona IS NULL OR p.zona IS NOT NULL)
       AND (poligono OR pertenece_territorio(e.ubicacion,e.provincia_ubicada,p_provincia,p_zona,p_area))
), partes AS MATERIALIZED (
    SELECT e.*, CASE
        WHEN poligono AND p_provincia IS NOT NULL
             AND sin_acentos(e.provincia)=sin_acentos(p_provincia)
             AND NOT EXISTS (SELECT FROM provincias p JOIN provincias_partes pp USING(in1)
                              WHERE sin_acentos(p.nombre)=sin_acentos(p_provincia))
             THEN ST_PointOnSurface(e.sector)
        WHEN poligono THEN punto_de_aviso(e.sector,p_provincia)
                     ELSE punto_territorial(e.ubicacion::geometry,p_area,p.zona) END AS punto
      FROM sectores e CROSS JOIN parametros p
), modelos AS (
    SELECT a.*, coalesce(f.fenomeno,'sin_clasificar') AS fenomeno,
           f.hechos, NOT a.forzada_por_cierre AS estimada
      FROM activos a
      LEFT JOIN LATERAL (
          SELECT (array_agg(ev.fenomeno ORDER BY ev.aporte DESC,ev.id)
                        FILTER (WHERE ev.fenomeno IS NOT NULL))[1] AS fenomeno,
                 array_agg(DISTINCT ev.event_id ORDER BY ev.event_id)
                        FILTER (WHERE ev.event_id IS NOT NULL) AS hechos
            FROM amenaza_evidencia ev
           WHERE ev.amenaza_id=a.amenaza_id AND ev.aporte>0
             AND coalesce(ev.detalle->>'en_sombra','false') <> 'true'
      ) f ON true
     WHERE p_ventana<>0 AND (NOT a.forzada_por_cierre OR NOT EXISTS (
           SELECT FROM amenaza_evidencia ev
            WHERE ev.amenaza_id=a.amenaza_id AND ev.senal='cierre_confirmado'
              AND ev.aporte>0 AND ev.event_id IS NOT NULL))
), vecinos AS (
    SELECT m.*, CASE WHEN m.km_desde IS NOT NULL AND m.ruta IS NOT NULL
              AND m.km_desde=lag(m.km_hasta) OVER w
              AND m.geom IS NOT NULL AND lag(m.geom) OVER w IS NOT NULL
              AND ST_DWithin(m.geom,lag(m.geom) OVER w,1500)
             THEN 0 ELSE 1 END AS inicia
      FROM modelos m
    WINDOW w AS (PARTITION BY m.ruta,m.jurisdiccion,m.provincia,m.estado,m.fenomeno,
                              m.estimada,m.cobertura_degradada,m.km_oficial,m.hechos
                     ORDER BY m.km_desde,m.tramo_id)
), bloques AS (
    SELECT m.*,sum(inicia) OVER (
        ORDER BY ruta,jurisdiccion,provincia,estado,fenomeno,estimada,cobertura_degradada,
                 km_oficial,hechos,km_desde,tramo_id
    ) AS bloque FROM vecinos m
), segmentos AS (
    SELECT bloque,ruta,provincia,estado,fenomeno,estimada,cobertura_degradada,
           min(km_desde) AS km_desde,max(km_hasta) AS km_hasta, bool_and(km_oficial) AS km_oficial,
           (array_agg(amenaza_id ORDER BY probabilidad DESC,tramo_id))[1] AS amenaza_id,
           array_agg(tramo_id ORDER BY km_desde,tramo_id) AS tramos,
           max(probabilidad) AS probabilidad,max(riesgo) AS riesgo,
           max(calculado_en) AS ultima_actualizacion,min(evaluado_en) AS evaluado_en,
           min(vigente_hasta) AS vigente_hasta,min(horizonte_hasta) AS hasta,
           (array_agg(geom ORDER BY probabilidad DESC,tramo_id))[1] AS geom
      FROM bloques
     GROUP BY bloque,ruta,provincia,estado,fenomeno,estimada,cobertura_degradada
), casos AS (
    SELECT 'e-'||e.id AS id,
           CASE WHEN NOT vigente THEN 'revision'
                WHEN amenaza_id IS NOT NULL AND NOT conflicto AND revision IS NULL THEN 'oficial'
                ELSE 'parte' END AS clase,
           CASE WHEN conflicto OR revision IS NOT NULL OR NOT vigente THEN 'revisar'
                WHEN amenaza_id IS NOT NULL OR severidad='critica' THEN 'critico'
                WHEN severidad='alta' THEN 'alto'
                WHEN severidad='media' THEN 'atencion' ELSE 'informativo' END AS nivel,
           e.tipo::text AS tipo,coalesce(e.fenomeno,'sin_clasificar') AS fenomeno,
           e.pendiente,e.conflicto,e.revision,e.ruta,e.localidad,
           CASE WHEN e.poligono THEN coalesce(p_provincia,pr.nombre,e.provincia)
                ELSE e.provincia_ubicada END AS provincia,
           e.km_desde,e.km_hasta,NULL::boolean AS km_oficial,
           left(e.resumen,300) AS resumen,e.id AS evento_id,e.amenaza_id,e.tramos,
           NULL::float8 AS probabilidad,NULL::float8 AS riesgo,e.degradada,e.evaluado_en,e.vigente_hasta,
           e.ultima_actualizacion AS actualizado,e.publicado_en,e.desde,e.hasta,
           e.naturaleza_ventana::text AS naturaleza,e.ubicacion AS geom,
           (e.geom IS NULL AND e.ubicacion IS NOT NULL) AS por_tramo,
           e.punto,e.sector,e.zona_id,e.zona_nombre,e.coincidentes,e.motivo_pendiente,
           e.fuente_cap,e.entrega_parcial,e.control_area,e.orden_fecha,'e-'||e.id_orden AS orden_id
      FROM partes e
      LEFT JOIN LATERAL (
          SELECT p.nombre FROM provincias_partes pp JOIN provincias p USING(in1)
           WHERE e.poligono AND ST_Covers(pp.geom,e.punto)
           ORDER BY p.in1 LIMIT 1
      ) pr ON true
     WHERE NOT e.poligono OR e.punto IS NOT NULL
    UNION ALL
    SELECT 't-'||p_ventana||'-'||s.tramos[1],
           CASE WHEN estimada THEN 'estimacion' ELSE 'revision' END,
           CASE WHEN NOT estimada THEN 'revisar' WHEN estado='CRITICAL' THEN 'critico'
                WHEN estado='WARNING' THEN 'alto' ELSE 'atencion' END,
           CASE WHEN estimada THEN 'amenaza' ELSE 'sin_respaldo' END,fenomeno,
           NOT estimada,false,NULL,ruta,NULL,provincia,km_desde,km_hasta,km_oficial,
           NULL,NULL,amenaza_id,tramos,CASE WHEN estimada THEN probabilidad END,
           riesgo,cobertura_degradada,evaluado_en,vigente_hasta,ultima_actualizacion,NULL,
           evaluado_en,hasta,'estimacion',geom,true,
           punto_territorial(geom::geometry,p_area,p.zona),NULL,NULL,NULL,NULL,NULL,
           NULL,NULL,NULL,ultima_actualizacion,'t-'||p_ventana||'-'||s.tramos[1]
      FROM segmentos s CROSS JOIN parametros p
), filtrados AS MATERIALIZED (
    SELECT c.*,
           row_number() OVER (ORDER BY
              CASE WHEN p_orden='reciente' THEN orden_fecha END DESC NULLS LAST,
              CASE WHEN clase='oficial' THEN 0 WHEN nivel='revisar' THEN 1
                   WHEN nivel='critico' THEN 2 WHEN nivel='alto' THEN 3
                   WHEN nivel='atencion' THEN 4 ELSE 5 END,
              riesgo DESC NULLS LAST, orden_fecha DESC NULLS LAST, orden_id
           ) AS posicion
      FROM casos c CROSS JOIN parametros p
     WHERE (p_clase IS NULL OR CASE WHEN p_clase='pendientes' THEN pendiente
                                   WHEN p_clase='partes' THEN evento_id IS NOT NULL
                                   ELSE clase=p_clase END)
       AND (p_nivel IS NULL OR nivel=p_nivel)
       AND (p_fenomeno IS NULL OR fenomeno=p_fenomeno)
       -- «RN 3» no debe sumar RN 33, RN 34 ni casos sin relación cuyo id
       -- se forme al concatenar otros campos.
       AND (p_buscar IS NULL OR CASE WHEN p.busqueda ~ '^r[np][0-9]+[a-z]?$'
             THEN CASE WHEN c.sector IS NOT NULL THEN
                     cardinality(rutas_de_aviso(c.evento_id,c.sector,p_provincia,p.busqueda))>0
                  ELSE regexp_replace(sin_acentos(c.ruta),'[^a-z0-9]', '', 'g')=p.busqueda END
             ELSE strpos(
             regexp_replace(sin_acentos(concat_ws(' ',c.ruta,c.localidad,c.provincia,c.resumen,c.tipo,
                                                  c.fenomeno,c.id,c.km_desde,c.km_hasta,c.zona_nombre)), '[^a-z0-9]', '', 'g'),
             p.busqueda)>0 END)
), cuenta AS (
    SELECT count(*) AS total,
           coalesce(sum(greatest(jsonb_array_length(coincidentes)-1,0)),0) AS coincidencias,
           count(*) FILTER (WHERE punto IS NULL OR ST_IsEmpty(punto)) AS sin_ubicacion,
           count(*) FILTER (WHERE clase='oficial') AS oficiales,
           count(*) FILTER (WHERE clase='estimacion') AS estimaciones,
           count(*) FILTER (WHERE pendiente) AS pendientes,
           max(posicion) FILTER (WHERE id=p_seleccion) AS seleccion
      FROM filtrados
), pagina AS (
    SELECT q.*,p.tamano,greatest(1,ceil(q.total::numeric/p.tamano))::int AS paginas,
           greatest(1,least(ceil(q.total::numeric/p.tamano),
                            coalesce(ceil(q.seleccion::numeric/p.tamano),p_pagina)))::int AS actual
      FROM cuenta q CROSS JOIN parametros p
), visibles AS (
    SELECT f.* FROM filtrados f CROSS JOIN pagina p
     WHERE f.posicion>(p.actual-1)*p.tamano AND f.posicion<=p.actual*p.tamano
), mapeados AS (
    SELECT id, posicion, clase, nivel, pendiente, tipo, ruta, zona_nombre, localidad, provincia,
           fuente_cap, motivo_pendiente, naturaleza, conflicto,
           round(ST_X(punto)::numeric,5) AS lon,round(ST_Y(punto)::numeric,5) AS lat
      FROM filtrados WHERE punto IS NOT NULL AND NOT ST_IsEmpty(punto)
     ORDER BY posicion LIMIT 25000
)
SELECT jsonb_build_object(
    'corte',p.corte,'ventana',p_ventana,
    'simulacion',EXISTS(SELECT FROM sources WHERE clave IN ('demo_parte','demo_piloto')),
    'pagina',q.actual,'paginas',q.paginas,'tamano',q.tamano,
    -- Navegar también por los casos sin punto o fuera del límite cartográfico.
    'antes_de_pagina',(SELECT f.id FROM filtrados f WHERE f.posicion=(q.actual-1)*q.tamano),
    'despues_de_pagina',(SELECT f.id FROM filtrados f WHERE f.posicion=q.actual*q.tamano+1),
    'total',q.total,'coincidencias',q.coincidencias,'sin_ubicacion',q.sin_ubicacion,'oficiales',q.oficiales,
    'pendientes',q.pendientes,'estimaciones',q.estimaciones,'encontrado',q.seleccion IS NOT NULL,
    'cobertura',jsonb_build_object(
        'tramos',(SELECT count(*) FROM red),
        'evaluados',(SELECT count(*) FROM red JOIN ultima_evaluacion_ventana m ON m.ventana_horas=p.horas
                      JOIN motor_alcances h ON m.alcance=h.huella WHERE h.evaluados @> red.id),
        'con_senal',(SELECT count(*) FROM estado WHERE vigencia='vigente'),
        'informativos',(SELECT count(*) FROM estado WHERE vigencia='vigente' AND estado='INFO'),
        'degradados',(SELECT count(*) FROM estado WHERE vigencia='vigente' AND cobertura_degradada),
        'sin_geometria',(SELECT count(*) FROM red WHERE geom IS NULL),
        'clima_completo',(SELECT count(*) FROM red JOIN ultima_evaluacion_ventana m ON m.ventana_horas=p.horas
                            JOIN motor_alcances h ON m.alcance=h.huella WHERE h.clima_completo @> red.id),
        'evaluado_en',(SELECT evaluado_en FROM ultima_evaluacion_ventana WHERE ventana_horas=p.horas),
        'vigente_hasta',(SELECT vigente_hasta FROM ultima_evaluacion_ventana WHERE ventana_horas=p.horas),
        'horas',p.horas
    ),
    'casos',coalesce((SELECT jsonb_agg((to_jsonb(v)-'geom'-'punto'-'sector'-'orden_id'-'orden_fecha') || jsonb_build_object(
        'area_aviso',CASE WHEN v.sector IS NOT NULL THEN
           ST_AsGeoJSON(ST_SimplifyPreserveTopology(v.geom::geometry,0.001),5)::jsonb END,
        'rutas_zona',CASE WHEN v.sector IS NOT NULL THEN
           rutas_de_aviso(v.evento_id,v.sector,p_provincia) END,
        'lon',round(ST_X(v.punto)::numeric,5),'lat',round(ST_Y(v.punto)::numeric,5)
    ) ORDER BY v.posicion) FROM visibles v),'[]'::jsonb),
    'puntos',coalesce((SELECT jsonb_agg(to_jsonb(x) ORDER BY posicion) FROM mapeados x),'[]'::jsonb)
) FROM pagina q CROSS JOIN parametros p
$$;
