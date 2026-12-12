-- Ejemplo ficticio y reproducible para revisar el tablero. Cada valor,
-- ubicación e intervalo es de prueba. No se consulta la red ni se envía nada.
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF current_database() <> 'observatorio_piloto' OR EXISTS (SELECT FROM red_vial)
     OR EXISTS (SELECT FROM events) OR EXISTS (SELECT FROM ingestion_runs)
     OR EXISTS (SELECT FROM raw_documents) THEN
    RAISE EXCEPTION 'Usar una base local observatorio_piloto recién migrada sin datos operativos';
  END IF;
END $$;

UPDATE sources SET activa=false,motivo_desactivacion='Entorno de simulación' WHERE activa;
INSERT INTO sources(clave,nombre,tipo,categoria_confianza,linaje_raiz,frecuencia_minutos)
VALUES ('demo_piloto','Guardia vial simulada','api','oficial','demo_piloto',15);

CREATE TEMP TABLE situacion_piloto ON COMMIT DROP AS
SELECT * FROM (VALUES
 ('RN7','Mendoza','Uspallata',1140,-69.35,-32.60,'corte_total','critica','bloqueo',-1,5,4,'Cierre total en el acceso a alta montaña'),
 ('RN9','Santa Fe','Rosario',330,-60.72,-32.93,'corte_parcial','alta','bloqueo',-2,4,8,'Versiones distintas sobre el carril habilitado'),
 ('RN12','Corrientes','Itatí',1120,-58.26,-27.28,'agua_sobre_calzada','alta','lluvia',-1,6,12,'Agua sobre la calzada en la zona de acceso'),
 ('RN22','Neuquén','Zapala',1390,-70.06,-38.89,'viento_fuerte','media','viento',-3,3,28,'Ráfagas y circulación asistida para vehículos altos'),
 ('RN3','Chubut','Comodoro Rivadavia',1810,-67.50,-45.86,'corte_total','critica','bloqueo',4,8,19,'Cierre programado del acceso norte por obras'),
 ('RP34','Córdoba','Altas Cumbres',40,-64.84,-31.61,'visibilidad_reducida','alta','visibilidad',-2,2,6,'Bancos de niebla en la zona del Cóndor'),
 ('RN16','Chaco','Sáenz Peña',170,-60.44,-26.80,'accidente','media','bloqueo',-1,2,14,'Personal de tránsito en el lugar'),
 ('RN14','Entre Ríos','Concordia',260,-58.08,-31.40,'obra','baja','bloqueo',-6,9,65,'Reducción a un carril por mantenimiento'),
 ('RN40','Río Negro','Bariloche',2050,-71.31,-41.15,'nieve_hielo','alta','nieve',19,26,23,'Restricción anunciada por hielo en la calzada'),
 ('RN3','Santa Cruz','Río Gallegos',2580,-69.24,-51.62,'viento_fuerte','media','viento',-2,4,16,'Viento cruzado en zona abierta'),
 ('RN11','Formosa','Clorinda',1280,-57.74,-25.29,'frontera_demora','media','bloqueo',-3,7,37,'Demoras informadas en el paso fronterizo'),
 ('RN34','Salta','Güemes',1130,-65.06,-24.67,'manifestacion_en_curso','alta','conflicto',-1,3,7,'Interrupciones intermitentes en el acceso'),
 ('RN3','Tierra del Fuego, Antártida e Islas del Atlántico Sur','Tolhuin',2940,-67.20,-54.51,'obra','baja','bloqueo',36,72,48,'Repavimentación programada en el acceso sur'),
 ('RN8','Buenos Aires','Pergamino',220,NULL,NULL,'restriccion_vehicular','media','bloqueo',-1,4,18,'Falta confirmar la ubicación exacta de la restricción'),
 ('RN40','San Juan','Jáchal',3440,-68.75,-30.24,'obra','baja','bloqueo',-10,-1,88,'Trabajo finalizado'),
 ('RN33','Santa Fe','Casilda',750,-61.39,-33.31,'modelo','alta','lluvia',4,15,9,NULL),
 ('RN33','Santa Fe','Casilda',760,-61.49,-33.31,'modelo','alta','lluvia',4,15,9,NULL),
 ('RN40','Mendoza','Malargüe',2970,-69.59,-35.48,'modelo','alta','nieve',7,18,14,NULL),
 ('RN9','Tucumán','San Miguel de Tucumán',1280,-65.20,-26.83,'modelo','media','lluvia',2,10,7,NULL),
 ('RN3','Buenos Aires','Bahía Blanca',680,-62.25,-38.72,'modelo','media','viento',2,12,22,NULL),
 ('RN237','Neuquén','Piedra del Águila',1450,-70.07,-40.04,'modelo','alta','nieve',13,30,12,NULL),
 ('RN12','Misiones','Posadas',1340,-55.95,-27.42,'modelo','media','crecida',18,28,32,NULL),
 ('RN25','Chubut','Trelew',0,-65.31,-43.27,'modelo','media','viento',-2,12,28,NULL),
 ('RN38','La Rioja','La Rioja',420,-66.83,-29.42,'sin_datos','baja',NULL,0,0,0,NULL)
) AS d(ruta,provincia,localidad,km,lon,lat,tipo,nivel,fenomeno,inicio,fin,minutos,resumen);

INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,geom,jurisdiccion,km_oficial,origen,tmda,tmda_anio)
SELECT ruta,km,km+10,provincia,CASE WHEN lat IS NOT NULL THEN
          ST_SetSRID(ST_MakeLine(ST_Point(lon+0.05,lat),ST_Point(lon-0.05,lat)),4326)::geography END,
       CASE WHEN ruta LIKE 'RN%' THEN 'nacional' ELSE 'provincial' END,ruta LIKE 'RN%','demo_piloto',
       CASE WHEN tipo='modelo' THEN 5000 END,CASE WHEN tipo='modelo' THEN 2025 END
  FROM situacion_piloto;

INSERT INTO ingestion_runs(source_id,iniciada_en,terminada_en,estado,items_encontrados,items_nuevos,
                           documentos_recibidos,registros_utiles)
SELECT id,now()-interval '6 minutes',now()-interval '3 minutes','ok',15,15,1,15
  FROM sources WHERE clave='demo_piloto';
INSERT INTO raw_documents(source_id,ingestion_run_id,contenido_hash,contenido_texto,content_type)
SELECT source_id,id,'piloto-guardia-01','Parte de prueba. Todas las incidencias son ficticias.'||E'\n'||
       (SELECT string_agg(concat_ws(' · ',ruta,localidad,resumen),E'\n')
        FROM situacion_piloto WHERE resumen IS NOT NULL),'text/plain'
  FROM ingestion_runs;

INSERT INTO events(clave_estable,tipo,ruta,km_desde,km_hasta,jurisdiccion,localidad,provincia,
                   resumen,severidad,confianza,cantidad_fuentes,geom,estado,ocurrido_desde,ocurrido_hasta,
                   naturaleza_ventana,publicado_en,primera_vez_visto,ultima_actualizacion,contradicciones)
SELECT 'piloto-'||r.id,d.tipo::tipo_evento,r.ruta,d.km+2,d.km+6,r.jurisdiccion,d.localidad,r.provincia,
       d.resumen,d.nivel::severidad,CASE WHEN d.localidad IN ('Rosario','Clorinda') THEN 0.4 ELSE 0.85 END,
       1,CASE WHEN d.lon IS NOT NULL THEN ST_SetSRID(ST_Point(d.lon,d.lat),4326)::geography END,
       CASE WHEN d.fin<0 THEN 'vencido' WHEN d.localidad='Clorinda' THEN 'dudoso'
            ELSE 'activo' END::estado_evento,
       now()+make_interval(hours=>d.inicio),now()+make_interval(hours=>d.fin),
       CASE WHEN d.inicio>0 THEN 'anunciada' ELSE 'observada' END::naturaleza_ventana,
       now()-make_interval(mins=>d.minutos+2),now()-make_interval(mins=>d.minutos+1),
       now()-make_interval(mins=>d.minutos),
       CASE WHEN d.localidad='Rosario' THEN '[{"motivo":"Alcance del cierre en revisión"}]' ELSE '[]' END::jsonb
  FROM red_vial r JOIN situacion_piloto d ON d.ruta=r.ruta AND d.km=r.km_desde
 WHERE d.resumen IS NOT NULL;

INSERT INTO observations(source_id,raw_document_id,event_id,tipo,ruta,jurisdiccion,localidad,provincia,
                         km_desde,km_hasta,descripcion_original,severidad,geom,confianza_extraccion,
                         ocurrido_desde,ocurrido_hasta,naturaleza_ventana,publicado_en,creado_en)
SELECT doc.source_id,doc.id,e.id,e.tipo,e.ruta,e.jurisdiccion,e.localidad,e.provincia,e.km_desde,e.km_hasta,
       e.resumen,e.severidad,e.geom,0.9,e.ocurrido_desde,e.ocurrido_hasta,e.naturaleza_ventana,
       e.publicado_en,e.ultima_actualizacion FROM events e CROSS JOIN raw_documents doc;
INSERT INTO revision_partes(event_id,motivo) SELECT id,'edicion' FROM events WHERE localidad='Rosario';
INSERT INTO evento_tramo(event_id,tramo_id)
SELECT e.id,r.id FROM red_vial r JOIN events e ON e.clave_estable='piloto-'||r.id WHERE r.geom IS NOT NULL
ON CONFLICT DO NOTHING;

-- Estos estados son ejemplos de presentación. La prueba recorrido.py
-- comprueba las inferencias de extremo a extremo con el motor real.
INSERT INTO amenazas(tramo_id,ventana_horas,calculado_en,desde,hasta,probabilidad,estado,
                     forzada_por_cierre,version_reglas,cobertura_degradada,riesgo,exposicion,
                     senales,procedencia)
SELECT r.id,h,now(),now(),now()+make_interval(hours=>h),
       CASE WHEN d.tipo='corte_total' THEN 1 WHEN d.nivel='alta' THEN 0.67 ELSE 0.43 END,
       (CASE WHEN d.tipo='corte_total' THEN 'CRITICAL'
             WHEN d.nivel='alta' THEN 'WARNING' ELSE 'WATCH' END)::estado_amenaza,
       d.tipo='corte_total','piloto',d.tipo='modelo' AND (d.ruta='RN237' OR h>24),
       CASE WHEN d.tipo='modelo' THEN 0.28 END, CASE WHEN d.tipo='modelo' THEN 0.58 END,
       jsonb_build_object(d.fenomeno,jsonb_build_object('senales',jsonb_build_array(
          CASE WHEN d.tipo='corte_total' THEN 'cierre_confirmado' ELSE 'clima_'||d.fenomeno END))),
       CASE WHEN d.tipo='modelo' THEN jsonb_build_object('cobertura',jsonb_build_object(
           'degradada',d.ruta='RN237' OR h>24,'fuentes_evaluadas',jsonb_build_array('clima'),
           'clima',jsonb_build_object('horas_solicitadas',h,
             'horas_validas',jsonb_build_object('lluvia',least(h,24),'nieve',least(h,24),
                 'rafaga',least(h,24),'temperatura',least(h,24)),
             'ultima_hora',now()+make_interval(hours=>least(h,24)),
             'emision',now()-interval '30 minutes','captura',now()-interval '9 minutes',
             'incompleta',h>24))) ELSE '{}'::jsonb END
  FROM red_vial r JOIN situacion_piloto d ON d.ruta=r.ruta AND d.km=r.km_desde
 CROSS JOIN unnest(ARRAY[6,12,24,72,168]) h
 WHERE d.tipo IN ('corte_total','modelo') AND d.inicio<h;

INSERT INTO amenaza_evidencia(amenaza_id,event_id,observation_id,senal,fenomeno,rol,aporte,detalle)
SELECT a.id,e.id,o.id,
       CASE WHEN a.forzada_por_cierre THEN 'cierre_confirmado'
            WHEN d.fenomeno='crecida' THEN 'pna_umbral' ELSE 'clima_'||d.fenomeno END,
       d.fenomeno,CASE WHEN a.forzada_por_cierre THEN 'reporte'
                      WHEN d.fenomeno='crecida' THEN 'observacion' ELSE 'pronostico' END,
       a.probabilidad,jsonb_build_object('fuentes',jsonb_build_array('demo_piloto'),
                'pico_en',now()+make_interval(hours=>greatest(1,d.inicio)),
                'ocurrido_desde',e.ocurrido_desde,'ocurrido_hasta',e.ocurrido_hasta,
                'distancia_km',1.8,'fuente','demo_piloto','resumen',e.resumen,
                'observaciones','Ejemplo simulado')
  FROM amenazas a JOIN red_vial r ON r.id=a.tramo_id
  JOIN situacion_piloto d ON d.ruta=r.ruta AND d.km=r.km_desde
  LEFT JOIN events e ON e.clave_estable='piloto-'||r.id
  LEFT JOIN observations o ON o.event_id=e.id;

INSERT INTO motor_alcances(huella,evaluados,con_resultado,con_clima,clima_completo)
SELECT 'piloto-'||horas,(SELECT range_agg(int8range(id,id+1)) FROM red_vial),
       range_agg(int8range(tramo_id,tramo_id+1)),
       range_agg(int8range(tramo_id,tramo_id+1)) FILTER (WHERE NOT forzada_por_cierre),
       coalesce(range_agg(int8range(tramo_id,tramo_id+1)) FILTER
                    (WHERE NOT forzada_por_cierre AND NOT cobertura_degradada),'{}')
 FROM unnest(ARRAY[6,12,24,72,168]) horas JOIN amenazas a ON a.ventana_horas=horas GROUP BY horas;
INSERT INTO motor_ventanas(ventana_horas,evaluado_en,vigente_hasta,version_reglas,hash_reglas,alcance,
                            tramos_evaluados,con_resultado,escrituras,retiradas)
SELECT ventana_horas,now(),now()+interval '90 minutes','piloto','piloto','piloto-'||ventana_horas,
       (SELECT count(*) FROM red_vial),count(*),count(*),0 FROM amenazas GROUP BY ventana_horas;

INSERT INTO alertas(clave,calculado_en,ventana_horas,estado,motivo,ruta,km_desde,km_hasta,provincias,
                    fenomenos,roles,tramos,tramo_id,amenaza_id,probabilidad_max,desde,hasta,expira_en,
                    forzada_por_cierre,version_reglas,cuerpo)
SELECT 'piloto-'||a.id,a.calculado_en,24,a.estado,'ascenso',r.ruta,r.km_desde,
       CASE WHEN r.ruta='RN33' THEN r.km_hasta+10 ELSE r.km_hasta END,
       ARRAY[r.provincia],ARRAY[ev.fenomeno],ARRAY[ev.rol],
       CASE WHEN r.ruta='RN33' THEN 2 ELSE 1 END,r.id,a.id,a.probabilidad,a.desde,a.hasta,
       a.hasta+interval '12 hours',a.forzada_por_cierre,'piloto',
       jsonb_build_object('simulacion',true,'evidencia',jsonb_build_array(jsonb_build_object(
              'senal',ev.senal,'detalle',ev.detalle,'aporte',ev.aporte,'event_id',ev.event_id)))
  FROM amenazas a JOIN red_vial r ON r.id=a.tramo_id JOIN amenaza_evidencia ev ON ev.amenaza_id=a.id
 WHERE a.ventana_horas=24 AND (a.forzada_por_cierre OR (r.ruta='RN33' AND r.km_desde=750));
INSERT INTO alerta_amenaza(alerta_id,amenaza_id,tramo_id)
SELECT a.id,m.id,r.id FROM alertas a JOIN red_vial r ON r.ruta=a.ruta
   AND r.km_desde>=a.km_desde AND r.km_hasta<=a.km_hasta
  JOIN amenazas m ON m.tramo_id=r.id AND m.ventana_horas=a.ventana_horas;

-- Puntos de referencia y lecturas para probar las capas, incluidos ceros,
-- una lectura posterior al corte y otro canal del mismo puerto.
INSERT INTO alturas_pna(id_externo,estacion,rio,pais,geom,registro,alerta,evacuacion,medido_en,emitido_en,fuente)
VALUES ('prueba-01','Rosario','Paraná','Argentina','SRID=4326;POINT(-60.66 -32.93)',5.15,5,6,
        now()-interval '1 hour',now()-interval '1 hour','pna_web'),
       ('prueba-01','Rosario','Paraná','Argentina','SRID=4326;POINT(-60.66 -32.93)',4.7,5,6,
        now()-interval '4 hours',now()-interval '4 hours','siname'),
       ('prueba-01','Rosario','Paraná','Argentina','SRID=4326;POINT(-60.66 -32.93)',99,5,6,
        now()+interval '1 day',now()+interval '1 day','pna_web'),
       ('prueba-02','Posadas','Paraná','Argentina','SRID=4326;POINT(-55.89 -27.37)',3,6,5,
        now()-interval '95 minutes',now()-interval '90 minutes','siname');
INSERT INTO niveles_rio(codigo_estacion,nombre_estacion,rio,geom,nivel_cm,medido_en)
VALUES ('ina:prueba','Rosario','Paraná','SRID=4326;POINT(-60.64 -32.95)',507,now()-interval '3 hours');
INSERT INTO sismos(fuente,id_externo,lugar,geom,magnitud,profundidad_km,ocurrido_en)
VALUES ('INPRES','prueba-sismo','Oeste de San Juan','SRID=4326;POINT(-69.1 -31.4)',4.2,68,now()-interval '2 hours');
INSERT INTO volcanes(nombre,geom,capa,nivel_alerta)
VALUES ('Lanín','SRID=4326;POINT(-71.5 -39.63)','Catálogo simulado','Verde');
INSERT INTO focos_calor(fuente,medido_en,lat,lon,geom,frp_mw,distancia_tramo_m)
VALUES ('VIIRS',now()-interval '50 minutes',-29.1,-58.2,'SRID=4326;POINT(-58.2 -29.1)',16,540);
INSERT INTO indices_peligro_fuego(fuente,codigo,estacion,lat,lon,geom,fecha,valido_en,dias_antelacion,
                                  es_pronostico,indice_de_peligro,indice_publicado,fwi)
VALUES ('FWI','prueba-03','Esquel',-42.9,-71.3,'SRID=4326;POINT(-71.3 -42.9)',
        (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,now(),0,false,3,3,18.5);
WITH p AS (
 INSERT INTO presas(nombre,geom,capa,rio)
 VALUES ('El Chocón','SRID=4326;POINT(-68.76 -39.28)','Catálogo simulado','Limay') RETURNING id
)
INSERT INTO niveles_presa(presa_id,medido_en,nivel_embalse_m)
SELECT id,now()-interval '2 hours',378.0 FROM p;
INSERT INTO weather_samples(lat,lon,fuente,medido_en,emitido_en,estacion,temperatura_c,
                            visibilidad_m,precipitacion_mm)
VALUES (-31.45,-64.16,'tiepre',now()-interval '1 hour',now()-interval '55 minutes',
        'Córdoba',21,5500,0);
WITH celda AS (
 INSERT INTO celdas_clima(i,j,paso,lat,lon,geom)
 VALUES (1,1,0.35,-33.31,-61.39,'SRID=4326;POINT(-61.39 -33.31)') RETURNING *
)
INSERT INTO weather_samples(lat,lon,fuente,medido_en,emitido_en,celda_id,precipitacion_mm,rafaga_kmh)
SELECT c.lat,c.lon,'clima',now()+make_interval(hours=>h),now()-interval '1 hour',
       c.id,CASE WHEN h<4 THEN 12 WHEN h<9 THEN 2 ELSE 0 END,65
  FROM celda c CROSS JOIN generate_series(1,24) h;
INSERT INTO tramo_celda_clima(tramo_id,celda_id,metros)
SELECT r.id,c.id,1800 FROM red_vial r CROSS JOIN celdas_clima c WHERE r.ruta='RN33';

INSERT INTO raw_documents(source_id,contenido_hash,contenido_texto,content_type)
SELECT id,'prueba-pasos-01',jsonb_build_object('type','FeatureCollection','features',jsonb_build_array(
    jsonb_build_object('properties',jsonb_build_object('nombre','Pino Hachado','estado_actual','Abierto',
         'nombre_provincia','Neuquén','pais_limitrofe','Chile','actualizacion',floor(extract(epoch FROM now()-interval '2 hours')*1000)),
        'geometry',jsonb_build_object('type','Point','coordinates',jsonb_build_array(-70.89,-38.66))),
    jsonb_build_object('properties',jsonb_build_object('nombre','Paso de prueba','estado_actual','Cerrado',
         'nombre_provincia','Mendoza','pais_limitrofe','Chile','actualizacion',floor(extract(epoch FROM now()-interval '11 days')*1000)),
        'geometry',jsonb_build_object('type','Point','coordinates',jsonb_build_array(-70.07,-32.83)))
))::text,'application/json' FROM sources WHERE clave='pasos_gna';

-- Si se cargó el catálogo de zonas, usa el polígono existente.
WITH horas AS (
 SELECT (date_trunc('day',now() AT TIME ZONE 'America/Argentina/Buenos_Aires') + interval '1 day')
     AT TIME ZONE 'America/Argentina/Buenos_Aires' AS inicio
), caso AS (
 INSERT INTO events(clave_estable,tipo,localidad,provincia,resumen,severidad,confianza,cantidad_fuentes,
                    estado,ocurrido_desde,ocurrido_hasta,naturaleza_ventana,geom)
 SELECT 'piloto-smn','viento_fuerte',nombre,'Córdoba','Alerta por viento en las sierras','alta',0.85,1,
        'activo',inicio,inicio+interval '1 day','pronosticada',geom
 FROM zonas_smn CROSS JOIN horas WHERE id_smn=816 RETURNING *
)
INSERT INTO observations(source_id,event_id,tipo,localidad,descripcion_original,severidad,geom,
                         ocurrido_desde,ocurrido_hasta,naturaleza_ventana,id_externo)
SELECT s.id,e.id,e.tipo,e.localidad,'Alerta por viento Naranja',e.severidad,e.geom,e.ocurrido_desde,
       e.ocurrido_hasta,e.naturaleza_ventana,'816:viento:'||
       (e.ocurrido_desde AT TIME ZONE 'America/Argentina/Buenos_Aires')::date
  FROM caso e CROSS JOIN sources s WHERE s.clave='smn_alertas';

SELECT match_geo_reconstruir();
COMMIT;
