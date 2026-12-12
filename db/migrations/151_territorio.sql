-- Conservar la edición de las progresivas oficiales. Las filas previas se
-- cargaban exclusivamente desde kmRutaNacionales.
ALTER TABLE mojones_km ADD COLUMN IF NOT EXISTS fuente text NOT NULL DEFAULT 'siname';
ALTER TABLE anclas_km ADD COLUMN IF NOT EXISTS edicion text;
-- Una sola instantánea para la página de casos, los puntos del mapa y sus totales.
-- Ningún filtro espacial implícito. Un caso sin coordenadas sigue en la bandeja.
-- Se recorta una sola vez en la proyección del visor. Incluso la intersección
-- de una línea horizontal totalmente contenida puede quedar vacía en GEOS
-- 3.9. Al tocar justo el borde hay intersección aunque el recorte sea vacío.
CREATE OR REPLACE FUNCTION recorte_territorial(forma geometry, area geometry)
RETURNS geometry LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
DECLARE
    recorte geometry;
BEGIN
    IF forma IS NULL OR ST_IsEmpty(forma) THEN RETURN NULL; END IF;
    IF area IS NULL OR ST_Covers(area,forma) THEN RETURN forma; END IF;
    IF NOT ST_Intersects(area,forma) THEN RETURN NULL; END IF;
    recorte := ST_ClipByBox2D(forma,area::box2d);
    IF recorte IS NULL OR ST_IsEmpty(recorte) THEN RETURN ST_ClosestPoint(forma,area); END IF;
    RETURN recorte;
END
$$;

CREATE OR REPLACE FUNCTION punto_territorial(forma geometry, area geometry, zona geometry)
RETURNS geometry LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
DECLARE
    g geometry := recorte_territorial(forma,area);
    inter geometry;
BEGIN
    IF g IS NULL THEN RETURN NULL; END IF;
    IF zona IS NOT NULL AND NOT ST_Covers(zona,g) THEN
        IF NOT ST_Intersects(g,zona) THEN RETURN NULL; END IF;
        inter := ST_Intersection(g,zona);
        IF inter IS NULL OR ST_IsEmpty(inter) THEN RETURN ST_ClosestPoint(g,zona); END IF;
        g := inter;
    END IF;
    IF ST_GeometryType(g)='ST_LineString' THEN RETURN ST_LineInterpolatePoint(g,0.5); END IF;
    RETURN ST_PointOnSurface(g);
END
$$;

CREATE OR REPLACE FUNCTION pertenece_territorio(
    forma geography, provincia_fila text, p_provincia text, p_zona integer, p_area geometry
) RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT (p_provincia IS NULL OR CASE
                WHEN nullif(btrim(provincia_fila), '') IS NOT NULL
                  THEN sin_acentos(btrim(provincia_fila)) = sin_acentos(p_provincia)
                ELSE EXISTS (
                    SELECT FROM provincias_partes pp JOIN provincias p USING (in1)
                     WHERE sin_acentos(p.nombre) = sin_acentos(p_provincia)
                       AND ST_Intersects(pp.geom, forma::geometry)
                ) END)
       AND (p_zona IS NULL OR EXISTS (SELECT FROM zonas_smn z
                 WHERE z.id_smn=p_zona AND ST_Intersects(z.geom::geometry,
                       recorte_territorial(forma::geometry,p_area))))
       AND (p_area IS NULL OR (forma IS NOT NULL AND ST_Intersects(p_area, forma::geometry)))
$$;

CREATE OR REPLACE VIEW partes_en_seguimiento AS
SELECT e.id, e.tipo, e.ruta, e.jurisdiccion, e.km_desde, e.km_hasta, e.localidad, e.provincia,
       e.resumen, e.severidad, e.estado, e.confianza, e.geom, e.ultima_actualizacion,
       e.publicado_en, e.naturaleza_ventana, e.revisado_por_humano,
       coalesce(e.ocurrido_desde,e.vigencia_desde) AS desde,
       coalesce(e.ocurrido_hasta,e.vigencia_hasta) AS hasta,
       coalesce(e.contradicciones <> '[]'::jsonb,false) AS conflicto,
       r.motivo AS revision, t.fenomeno, t.categoria,
       e.estado IN ('activo','dudoso')
          AND (e.veredicto_humano IS NULL OR e.veredicto_humano='correcto')
          AND (coalesce(e.ocurrido_hasta,e.vigencia_hasta) IS NULL
               OR coalesce(e.ocurrido_hasta,e.vigencia_hasta) > statement_timestamp()) AS vigente
  FROM events e
  LEFT JOIN taxonomia_tipo_evento t ON t.tipo=e.tipo
  LEFT JOIN LATERAL (
     SELECT rp.motivo FROM revision_partes rp
      WHERE rp.event_id=e.id AND rp.resuelta_en IS NULL ORDER BY rp.abierta_en DESC, rp.id DESC LIMIT 1
  ) r ON true
 WHERE (e.estado IN ('activo','dudoso') OR r.motivo IS NOT NULL)
   AND NOT EXISTS (SELECT FROM eventos_unificados u WHERE u.origen_id=e.id);

CREATE INDEX IF NOT EXISTS ix_tramo_por_provincia_territorio ON red_vial(provincia, ruta);
CREATE INDEX IF NOT EXISTS ix_evidencia_cierre_evento
    ON amenaza_evidencia(amenaza_id,event_id) WHERE senal='cierre_confirmado' AND aporte>0;
CREATE INDEX IF NOT EXISTS ix_tiempo_observado_reciente
    ON weather_samples(medido_en DESC, fuente) WHERE NOT es_pronostico AND NOT es_reanalisis;

-- Ahora (0) muestra partes en curso. Usa 6 h sólo para buscar el respaldo
-- oficial más cercano. Nunca presenta una probabilidad de 6 h como instantánea.
CREATE OR REPLACE FUNCTION situacion_territorial(
    p_ventana integer DEFAULT 24, p_provincia text DEFAULT NULL, p_zona integer DEFAULT NULL,
    p_area geometry DEFAULT NULL, p_buscar text DEFAULT NULL, p_clase text DEFAULT NULL,
    p_nivel text DEFAULT NULL, p_fenomeno text DEFAULT NULL, p_orden text DEFAULT 'prioridad',
    p_pagina integer DEFAULT 1, p_seleccion text DEFAULT NULL, p_tamano integer DEFAULT 40
) RETURNS jsonb LANGUAGE sql STABLE AS $$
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
), partes AS (
    SELECT e.*, c.amenaza_id, c.tramos, c.vigente_hasta, c.evaluado_en, c.degradada,
           (e.revision IS NOT NULL OR e.conflicto OR e.estado='dudoso'
             OR (NOT coalesce(e.revisado_por_humano,false) AND coalesce(e.confianza,0)<0.5)) AS pendiente,
           coalesce(e.provincia,r.provincia) AS provincia_ubicada,
           coalesce(e.geom,r.geom) AS ubicacion
      FROM partes_en_seguimiento e CROSS JOIN parametros p
      LEFT JOIN confirmados c ON c.event_id=e.id
      LEFT JOIN LATERAL (
          SELECT t.provincia,t.geom FROM (
              SELECT unnest(c.tramos) AS id
              UNION ALL SELECT m.tramo_id FROM evento_tramo m WHERE m.event_id=e.id
          ) enlazados JOIN red_vial t ON t.id=enlazados.id
          ORDER BY (p_provincia IS NOT NULL AND sin_acentos(t.provincia)=sin_acentos(p_provincia))
                   DESC NULLS LAST, t.id LIMIT 1
      ) r ON (e.provincia IS NULL OR e.geom IS NULL)
     WHERE ((e.vigente AND (e.desde IS NULL OR
                  CASE WHEN p_ventana=0 THEN e.desde <= p.corte
                       ELSE e.desde < p.corte+make_interval(hours=>p.horas) END))
            OR (NOT e.vigente AND e.revision IS NOT NULL))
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
           e.pendiente,e.conflicto,e.revision,e.ruta,e.localidad,e.provincia_ubicada AS provincia,
           e.km_desde,e.km_hasta,NULL::boolean AS km_oficial,
           left(e.resumen,300) AS resumen,e.id AS evento_id,e.amenaza_id,e.tramos,
           NULL::float8 AS probabilidad,NULL::float8 AS riesgo,e.degradada,e.evaluado_en,e.vigente_hasta,
           e.ultima_actualizacion AS actualizado,e.publicado_en,e.desde,e.hasta,
           e.naturaleza_ventana::text AS naturaleza,e.ubicacion AS geom,
           (e.geom IS NULL AND e.ubicacion IS NOT NULL) AS por_tramo
      FROM partes e
     WHERE pertenece_territorio(e.ubicacion,e.provincia_ubicada,p_provincia,p_zona,p_area)
    UNION ALL
    SELECT 't-'||p_ventana||'-'||s.tramos[1],
           CASE WHEN estimada THEN 'estimacion' ELSE 'revision' END,
           CASE WHEN NOT estimada THEN 'revisar' WHEN estado='CRITICAL' THEN 'critico'
                WHEN estado='WARNING' THEN 'alto' ELSE 'atencion' END,
           CASE WHEN estimada THEN 'amenaza' ELSE 'sin_respaldo' END,fenomeno,
           NOT estimada,false,NULL,ruta,NULL,provincia,km_desde,km_hasta,km_oficial,
           NULL,NULL,amenaza_id,tramos,CASE WHEN estimada THEN probabilidad END,
           riesgo,cobertura_degradada,evaluado_en,vigente_hasta,ultima_actualizacion,NULL,
           evaluado_en,hasta,'estimacion',geom,true
      FROM segmentos s
), filtrados AS MATERIALIZED (
    SELECT c.*,punto_territorial(c.geom::geometry,p_area,p.zona) AS punto,
           row_number() OVER (ORDER BY
              CASE WHEN p_orden='reciente' THEN actualizado END DESC NULLS LAST,
              CASE WHEN clase='oficial' THEN 0 WHEN nivel='revisar' THEN 1
                   WHEN nivel='critico' THEN 2 WHEN nivel='alto' THEN 3
                   WHEN nivel='atencion' THEN 4 ELSE 5 END,
              riesgo DESC NULLS LAST, actualizado DESC NULLS LAST, id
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
             THEN regexp_replace(sin_acentos(c.ruta),'[^a-z0-9]', '', 'g')=p.busqueda
             ELSE strpos(
             regexp_replace(sin_acentos(concat_ws(' ',c.ruta,c.localidad,c.provincia,c.resumen,c.tipo,
                                                  c.fenomeno,c.id,c.km_desde,c.km_hasta)), '[^a-z0-9]', '', 'g'),
             p.busqueda)>0 END)
), cuenta AS (
    SELECT count(*) AS total, count(*) FILTER (WHERE punto IS NULL OR ST_IsEmpty(punto)) AS sin_ubicacion,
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
    SELECT id, posicion, clase, nivel, pendiente,
           round(ST_X(punto)::numeric,5) AS lon,round(ST_Y(punto)::numeric,5) AS lat
      FROM filtrados WHERE punto IS NOT NULL AND NOT ST_IsEmpty(punto)
     ORDER BY posicion LIMIT 25000
)
SELECT jsonb_build_object(
    'corte',p.corte,'ventana',p_ventana,
    'simulacion',EXISTS(SELECT FROM sources WHERE clave IN ('demo_parte','demo_piloto')),
    'pagina',q.actual,'paginas',q.paginas,'tamano',q.tamano,
    'total',q.total,'sin_ubicacion',q.sin_ubicacion,'oficiales',q.oficiales,
    'pendientes',q.pendientes,'estimaciones',q.estimaciones,'encontrado',q.seleccion IS NOT NULL,
    'cobertura',jsonb_build_object(
        'tramos',(SELECT count(*) FROM red),
        'evaluados',(SELECT count(*) FROM red JOIN ultima_evaluacion_ventana m ON m.ventana_horas=p.horas
                      JOIN motor_alcances h ON m.alcance=h.huella WHERE h.evaluados @> red.id),
        'con_senal',(SELECT count(*) FROM estado WHERE vigencia='vigente'),
        'degradados',(SELECT count(*) FROM estado WHERE vigencia='vigente' AND cobertura_degradada),
        'sin_geometria',(SELECT count(*) FROM red WHERE geom IS NULL),
        'clima_completo',(SELECT count(*) FROM red JOIN ultima_evaluacion_ventana m ON m.ventana_horas=p.horas
                            JOIN motor_alcances h ON m.alcance=h.huella WHERE h.clima_completo @> red.id),
        'evaluado_en',(SELECT evaluado_en FROM ultima_evaluacion_ventana WHERE ventana_horas=p.horas),
        'vigente_hasta',(SELECT vigente_hasta FROM ultima_evaluacion_ventana WHERE ventana_horas=p.horas),
        'horas',p.horas
    ),
    'casos',coalesce((SELECT jsonb_agg((to_jsonb(v)-'geom'-'punto') || jsonb_build_object(
        'lon',round(ST_X(v.punto)::numeric,5),'lat',round(ST_Y(v.punto)::numeric,5)
    ) ORDER BY v.posicion) FROM visibles v),'[]'::jsonb),
    'puntos',coalesce((SELECT jsonb_agg(to_jsonb(x) ORDER BY posicion) FROM mapeados x),'[]'::jsonb)
) FROM pagina q CROSS JOIN parametros p
$$;
