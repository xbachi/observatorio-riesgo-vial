-- La progresiva oficial ubica un tramo aun cuando el parte carece de
-- coordenadas y todavía no hay un cierre confirmado. Nunca sobrescribir
-- events.geom ni atribuir al informante una geometría calculada.
CREATE OR REPLACE VIEW referencias_del_parte AS
SELECT k.event_id,r.id AS tramo_id,r.provincia,r.geom,r.km_desde,r.km_hasta
  FROM tramos_por_km() k JOIN red_vial r ON r.id=k.tramo_id
  JOIN events e ON e.id=k.event_id
 WHERE e.geom IS NULL AND r.geom IS NOT NULL AND NOT ST_IsEmpty(r.geom::geometry)
   AND (NOT starts_with(r.ruta,'RP') OR
        (nullif(trim(e.provincia),'') IS NOT NULL AND nullif(trim(r.provincia),'') IS NOT NULL));

CREATE OR REPLACE FUNCTION referencia_en_red(evento bigint)
RETURNS jsonb LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'tramos',count(*),
        'geom',ST_AsGeoJSON(ST_Collect(r.geom::geometry ORDER BY r.km_desde,r.tramo_id),6)::jsonb,
        'caja',jsonb_build_array(ST_XMin(ST_Extent(r.geom::geometry)),ST_YMin(ST_Extent(r.geom::geometry)),
                                 ST_XMax(ST_Extent(r.geom::geometry)),ST_YMax(ST_Extent(r.geom::geometry)))
    )
      FROM referencias_del_parte r WHERE r.event_id=evento HAVING count(*)>0
$$;

-- Función de la 156. Al buscar la referencia se conserva la prioridad de
-- los tramos confirmados y se acota la elección al área del operador.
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
              SELECT unnest(c.tramos) AS id,0 AS prioridad
              UNION ALL
              SELECT ref.tramo_id,1 FROM referencias_del_parte ref
               WHERE e.geom IS NULL AND e.km_desde IS NOT NULL AND ref.event_id=e.id
              UNION ALL
              SELECT m.tramo_id,2 FROM tramos_del_hecho m
               WHERE e.geom IS NOT NULL AND m.event_id=e.id
          ) enlazados JOIN red_vial t ON t.id=enlazados.id
          WHERE (e.geom IS NULL OR (e.provincia IS NULL AND ST_Dimension(e.geom::geometry)<>2))
            AND (e.geom IS NOT NULL OR pertenece_territorio(t.geom,t.provincia,p_provincia,p_zona,p_area))
          ORDER BY (t.geom IS NOT NULL) DESC, prioridad,
                   (p_provincia IS NOT NULL AND sin_acentos(t.provincia)=sin_acentos(p_provincia))
                   DESC NULLS LAST, t.km_desde, t.id LIMIT 1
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
