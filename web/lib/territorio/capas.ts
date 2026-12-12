import "server-only";
import { sql } from "@/lib/db";
import type { Capa, DatosDeCapa, FiltrosTerritoriales } from "@/data/territorio";
import { recuadro } from "./consulta";

/**
 * Los recortes temporales son de presentación. No conceden vigencia a las
 * señales del motor. El instante de la bandeja rige también las capas.
 * Cada selección devuelve columnas explícitas sin exponer los documentos.
 */
const lecturas = {
  pna: () => sql`
    WITH ultima AS (
      SELECT DISTINCT ON (id_externo) a.*
        FROM alturas_pna a, reloj t
       WHERE a.medido_en BETWEEN t.corte - interval '7 days' AND t.corte
         AND a.capturado_en <= t.corte AND a.emitido_en <= t.corte AND registro IS NOT NULL
       ORDER BY id_externo, medido_en DESC, capturado_en DESC, id DESC
    )
    SELECT id_externo AS id, concat_ws(' · ',estacion,rio) AS nombre, geom,
           CASE WHEN fuente='pna_web' THEN 'PNA · web' ELSE 'PNA · SINAME' END AS fuente,
           medido_en AS fecha,capturado_en AS captura, registro AS valor,'m' AS unidad,
           CASE WHEN alerta>evacuacion THEN 'Umbrales en conflicto'
                WHEN registro>=evacuacion THEN 'Umbral de evacuación'
                WHEN registro>=alerta THEN 'Umbral de alerta'
                WHEN alerta IS NULL AND evacuacion IS NULL THEN 'Sin umbrales'
                ELSE 'Bajo el umbral publicado' END AS estado,
           'medicion' AS tipo, jsonb_build_object('Alerta (m)',alerta,'Evacuación (m)',evacuacion,
                'Variación (m)',variacion,'Referencia','Cero local del puerto',
                'Estado publicado',estado_pna,'País',pais) AS detalle
      FROM ultima`,
  rios: () => sql`
    WITH ultima AS (
      SELECT DISTINCT ON (codigo_estacion) n.codigo_estacion,n.nombre_estacion,n.rio,n.geom,
             n.medido_en,n.capturado_en,n.nivel_cm,n.caudal_m3s,n.lluvia_mm
        FROM niveles_rio n, reloj t
       WHERE NOT n.es_historico AND n.medido_en BETWEEN t.corte - interval '7 days' AND t.corte
         AND n.capturado_en <= t.corte AND (n.emitido_en IS NULL OR n.emitido_en <= t.corte)
         AND coalesce(n.nivel_cm,n.caudal_m3s,n.lluvia_mm) IS NOT NULL
       ORDER BY n.codigo_estacion,n.medido_en DESC,n.id DESC
    )
    SELECT codigo_estacion AS id,concat_ws(' · ',coalesce(nombre_estacion,codigo_estacion),rio) AS nombre,
           geom, CASE WHEN codigo_estacion LIKE 'ina:%' THEN 'INA'
                      WHEN codigo_estacion ~ '^[0-9]+$' THEN 'ANA' ELSE 'Red hidrológica' END AS fuente,
           medido_en AS fecha,capturado_en AS captura,coalesce(nivel_cm,caudal_m3s,lluvia_mm) AS valor,
           CASE WHEN nivel_cm IS NOT NULL THEN 'cm' WHEN caudal_m3s IS NOT NULL THEN 'm³/s' ELSE 'mm' END AS unidad,
           NULL::text AS estado,'medicion' AS tipo,
           jsonb_build_object('Caudal (m³/s)',caudal_m3s,'Lluvia (mm)',lluvia_mm,'Nivel (cm)',nivel_cm) AS detalle
      FROM ultima`,
  embalses: () => sql`
    SELECT DISTINCT ON (p.id) p.id::text AS id,concat_ws(' · ',p.nombre,p.rio) AS nombre,
           p.geom,'ORSEP' AS fuente,n.medido_en AS fecha,n.capturado_en AS captura,
           coalesce(n.nivel_embalse_m,n.caudal_erogado_m3s,n.caudal_aporte_m3s) AS valor,
           CASE WHEN n.nivel_embalse_m IS NOT NULL THEN 'm' ELSE 'm³/s' END AS unidad,
           n.estado AS estado,'medicion' AS tipo,
           jsonb_build_object('Erogación (m³/s)',n.caudal_erogado_m3s,'Aporte (m³/s)',n.caudal_aporte_m3s,
                              'Tendencia',n.tendencia,'Nivel (m)',n.nivel_embalse_m) AS detalle
      FROM niveles_presa n JOIN presas p ON p.id=n.presa_id CROSS JOIN reloj t
     WHERE n.medido_en BETWEEN t.corte - interval '7 days' AND t.corte AND n.capturado_en<=t.corte
       AND coalesce(n.nivel_embalse_m,n.caudal_erogado_m3s,n.caudal_aporte_m3s) IS NOT NULL
     ORDER BY p.id,n.medido_en DESC,n.id DESC`,
  estaciones: () => sql`
    SELECT DISTINCT ON (w.fuente,w.lat_r,w.lon_r)
           concat_ws('-',w.fuente,w.lat_r,w.lon_r) AS id,coalesce(w.estacion,'Estación') AS nombre,
           ST_SetSRID(ST_Point(w.lon,w.lat),4326)::geography AS geom,w.fuente,
           medido_en AS fecha,capturado_en AS captura,
           coalesce(temperatura_c,visibilidad_m,rafaga_kmh,viento_kmh,precipitacion_mm) AS valor,
           CASE WHEN temperatura_c IS NOT NULL THEN '°C' WHEN visibilidad_m IS NOT NULL THEN 'm'
             WHEN coalesce(rafaga_kmh,viento_kmh) IS NOT NULL THEN 'km/h' ELSE 'mm' END AS unidad,
           estado_tiempo AS estado,'medicion' AS tipo,
           jsonb_build_object('Temperatura (°C)',temperatura_c,'Visibilidad (m)',visibilidad_m,
              'Ráfagas (km/h)',rafaga_kmh,'Viento (km/h)',viento_kmh,'Lluvia (mm)',precipitacion_mm) AS detalle
      FROM weather_samples w CROSS JOIN reloj t
     WHERE NOT es_pronostico AND NOT es_reanalisis
       AND medido_en BETWEEN t.corte - interval '12 hours' AND t.corte
       AND emitido_en<=t.corte AND capturado_en<=t.corte AND w.estacion IS NOT NULL
       AND coalesce(temperatura_c,visibilidad_m,rafaga_kmh,viento_kmh,precipitacion_mm) IS NOT NULL
       AND w.lat BETWEEN -90 AND 90 AND w.lon BETWEEN -180 AND 180
     ORDER BY w.fuente,w.lat_r,w.lon_r,medido_en DESC,emitido_en DESC,w.id DESC`,
  pronostico: () => sql`
    WITH horas AS (
      SELECT DISTINCT ON (w.celda_id,w.medido_en)
             w.celda_id,w.medido_en,w.emitido_en,w.capturado_en,w.fuente,w.precipitacion_mm,
             w.nieve_cm,w.temperatura_c,w.rafaga_kmh
        FROM weather_samples w, reloj t
       WHERE w.celda_id IS NOT NULL AND NOT w.es_reanalisis AND w.es_pronostico
         AND w.medido_en>=t.corte AND w.medido_en<t.fin
         AND w.emitido_en<=t.corte AND w.capturado_en<=t.corte
       ORDER BY w.celda_id,w.medido_en,w.emitido_en DESC,w.capturado_en DESC,w.id DESC
    ), celdas AS (
      SELECT celda_id,string_agg(DISTINCT fuente,', ') AS fuente,max(emitido_en) AS emision,
             min(emitido_en) AS primera_emision, max(capturado_en) AS captura,
             count(precipitacion_mm) AS validas, sum(precipitacion_mm) AS lluvia, max(rafaga_kmh) AS rafaga,
             sum(nieve_cm) AS nieve, min(temperatura_c) AS minima,max(medido_en) AS ultima
        FROM horas GROUP BY celda_id
    )
    SELECT a.celda_id::text AS id,'Celda '||a.celda_id AS nombre,c.geom,a.fuente,
           a.emision AS fecha,a.captura,a.lluvia AS valor,'mm' AS unidad,
           CASE WHEN a.validas=0 THEN 'Sin dato de lluvia' WHEN a.validas<t.horas THEN 'Lluvia parcial'
                ELSE 'Lluvia acumulada' END AS estado,'pronostico' AS tipo,
           jsonb_build_object('Horas con dato de lluvia',a.validas,'Horas pedidas',t.horas,
                'Ráfaga máxima (km/h)',a.rafaga,'Temperatura mínima (°C)',a.minima,'Nieve (cm)',a.nieve,
                'Varias emisiones',a.emision<>a.primera_emision,'Última hora',a.ultima) AS detalle
      FROM celdas a JOIN celdas_clima c ON c.id=a.celda_id CROSS JOIN reloj t
     WHERE c.vigente AND coalesce(a.lluvia,a.rafaga,a.minima,a.nieve) IS NOT NULL`,
  sismos: () => sql`
    SELECT id::text AS id,coalesce(lugar,'Sismo') AS nombre,geom,fuente,ocurrido_en AS fecha,
           capturado_en AS captura,magnitud AS valor,'magnitud' AS unidad,
           CASE WHEN sentido THEN 'Sentido' END AS estado,'medicion' AS tipo,
           jsonb_build_object('Profundidad (km)',profundidad_km) AS detalle
      FROM sismos, reloj t
     WHERE ocurrido_en BETWEEN t.inicio AND t.corte AND capturado_en<=t.corte`,
  volcanes: () => sql`
    SELECT id::text AS id,nombre,geom,coalesce(capa,'Catálogo de volcanes') AS fuente,
           NULL::timestamptz AS fecha,cargado_en AS captura,NULL::numeric AS valor,NULL::text AS unidad,
           'Referencia geográfica' AS estado,'catalogo' AS tipo,
           jsonb_build_object('Riesgo relativo',riesgo_relativo,'Nivel al cargar',nivel_alerta) AS detalle
      FROM volcanes, reloj t WHERE cargado_en<=t.corte`,
  focos: () => sql`
    SELECT id::text AS id,concat_ws(' · ','Foco térmico',satelite) AS nombre,geom,fuente,
           medido_en AS fecha,capturado_en AS captura,frp_mw AS valor,'MW' AS unidad,
           'Detección térmica' AS estado,'medicion' AS tipo,jsonb_build_object(
               'Confianza',confianza,'Distancia al tramo (m)',round(distancia_tramo_m::numeric)) AS detalle
      FROM focos_calor, reloj t
     WHERE medido_en BETWEEN t.inicio AND t.corte AND capturado_en<=t.corte`,
  fwi: () => sql`
    SELECT DISTINCT ON (i.fuente,i.codigo) concat_ws('-',i.fuente,i.codigo) AS id,
           coalesce(i.estacion,i.codigo) AS nombre,i.geom,i.fuente,i.valido_en AS fecha,
           i.capturado_en AS captura,i.fwi AS valor,'FWI' AS unidad,
           coalesce('Índice '||coalesce(i.indice_publicado,i.indice_de_peligro),'Sin categoría') AS estado,
           CASE WHEN i.es_pronostico THEN 'pronostico' ELSE 'medicion' END AS tipo,
           jsonb_build_object('Fecha local',i.fecha,'Escala',i.escala,'Oficial',i.dato_oficial,
                              'Días de anticipo',i.dias_antelacion) AS detalle
      FROM indices_peligro_fuego i CROSS JOIN reloj t
     WHERE i.capturado_en<=t.corte AND (i.calculado_en IS NULL OR i.calculado_en<=t.corte)
       AND (i.es_pronostico OR i.valido_en<=t.corte)
       AND i.fecha=(t.corte AT TIME ZONE 'America/Argentina/Buenos_Aires')::date
       AND coalesce(i.indice_publicado,i.indice_de_peligro,i.fwi) IS NOT NULL
     ORDER BY i.fuente,i.codigo,i.es_pronostico,i.capturado_en DESC,i.id DESC`,
  pasos: () => sql`
    WITH vigente AS (
      SELECT d.id, greatest(d.capturado_en,r.recibido_en) AS captura
        FROM sources s JOIN raw_documents d ON d.source_id=s.id CROSS JOIN reloj t
        LEFT JOIN LATERAL (
          SELECT recibido_en FROM recepciones_parte rp
           WHERE rp.raw_document_id=d.id AND rp.recibido_en<=t.corte ORDER BY recibido_en DESC LIMIT 1
        ) r ON true
       WHERE s.clave='pasos_gna' AND d.capturado_en<=t.corte AND d.contenido_texto IS NOT NULL
         AND NOT EXISTS (SELECT FROM parse_failures f WHERE f.raw_document_id=d.id AND f.resuelto_en IS NULL)
       ORDER BY captura DESC,d.id DESC LIMIT 1
    ), contenido AS MATERIALIZED (
      SELECT v.id, v.captura, CASE WHEN pg_input_is_valid(d.contenido_texto,'jsonb')
              THEN d.contenido_texto::jsonb->'features' END AS filas
        FROM vigente v JOIN raw_documents d ON d.id=v.id
    ), pasos AS (
      SELECT d.id AS documento, d.captura, f->'properties' AS p,
             f#>>'{geometry,coordinates,0}' AS x, f#>>'{geometry,coordinates,1}' AS y,
             CASE WHEN f#>>'{properties,actualizacion}' ~ '^[0-9]{12,13}$'
                  THEN to_timestamp((f#>>'{properties,actualizacion}')::float8/1000) END AS fecha, n
        FROM contenido d CROSS JOIN LATERAL jsonb_array_elements(
             CASE WHEN jsonb_typeof(d.filas)='array' THEN d.filas ELSE '[]' END) WITH ORDINALITY AS datos(f,n)
    )
    SELECT concat_ws('-',documento,n) AS id, coalesce(p->>'nombre','Paso sin nombre') AS nombre,
           CASE WHEN (CASE WHEN x ~ '^-?[0-9]{1,3}([.][0-9]+)?$' THEN x::float8 END) BETWEEN -80 AND -48
                 AND (CASE WHEN y ~ '^-?[0-9]{1,2}([.][0-9]+)?$' THEN y::float8 END) BETWEEN -57 AND -20
            THEN ST_SetSRID(ST_Point(x::float8,y::float8),4326)::geography END AS geom,
           'Gendarmería Nacional' AS fuente,fecha,captura,NULL::float8 AS valor,NULL::text AS unidad,
           CASE WHEN fecha IS NULL OR fecha>t.corte THEN 'Fecha sin confirmar'
                WHEN fecha<t.corte-interval '3 days' THEN 'Parte antiguo'
                ELSE coalesce(nullif(btrim(p->>'estado_actual'),''),'Sin estado') END AS estado,
           'parte' AS tipo,jsonb_build_object('Estado publicado',p->>'estado_actual',
              'Provincia',p->>'nombre_provincia','País limítrofe',p->>'pais_limitrofe','Documento',documento) AS detalle
      FROM pasos CROSS JOIN reloj t`,
  smn: () => sql`
    WITH ultimos AS (
      SELECT DISTINCT ON (o.id_externo)
             split_part(o.id_externo,':',1) AS zona,o.event_id,o.ocurrido_desde AS inicio,
             o.ocurrido_hasta AS fin,o.creado_en,o.severidad,
             left(split_part(o.descripcion_original,': ',1),200) AS titulo,
             'SMN' AS canal, false AS parciales, 1::bigint AS cantidad,o.naturaleza_ventana AS naturaleza
        FROM observations o JOIN sources s ON s.id=o.source_id AND s.clave='smn_alertas'
        CROSS JOIN reloj t
       WHERE o.id_externo IS NOT NULL AND o.creado_en<=t.corte
       ORDER BY o.id_externo,o.creado_en DESC,o.id DESC
    ), cap AS (
      -- Los canales CAP no traen id_smn. Solo se colorea una zona cuando
      -- su geometría corresponde de forma inequívoca al área del aviso.
      SELECT a.zona_id::text AS zona,o.event_id,o.ocurrido_desde AS inicio,
             o.ocurrido_hasta AS fin,max(o.creado_en) OVER w AS creado_en,o.severidad,
             coalesce(nullif(o.causa,''),'Aviso del SMN') AS titulo,'CAP' AS canal,
             bool_or(a.entrega_parcial IS TRUE) OVER w AS parciales,
             count(*) OVER w AS cantidad,o.naturaleza_ventana AS naturaleza,
             row_number() OVER w AS fila
        FROM avisos_cap_territorio a JOIN observations o ON o.id=a.observacion_id
        CROSS JOIN reloj t
       WHERE a.zona_id IS NOT NULL AND o.creado_en<=t.corte
      WINDOW w AS (
        PARTITION BY coalesce(a.coincidencia,to_jsonb(a.evento_id))
        ORDER BY a.evento_id
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
      )
    ), avisos AS (
      SELECT * FROM ultimos
      UNION ALL
      SELECT zona,event_id,inicio,fin,creado_en,severidad,titulo,canal,parciales,cantidad,naturaleza
        FROM cap WHERE fila=1
    ), partes AS (
      SELECT u.* FROM avisos u JOIN partes_en_seguimiento e ON e.id=u.event_id AND e.vigente
        CROSS JOIN reloj t
       WHERE u.fin>t.corte AND u.inicio<
             (date_trunc('day',t.corte AT TIME ZONE 'America/Argentina/Buenos_Aires') + interval '4 days')
              AT TIME ZONE 'America/Argentina/Buenos_Aires'
    ), niveles AS (
      SELECT zona,max(creado_en) AS ultima, max(severidad)::text AS nivel,
             jsonb_agg(jsonb_build_object(
               'dia',(inicio AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,
               'titulo',titulo,'nivel',severidad,'evento',event_id,'desde',inicio,'hasta',fin,
               'canal',canal,'parciales',parciales,'partes',cantidad,'naturaleza',naturaleza
             ) ORDER BY inicio,severidad DESC,event_id) AS avisos
        FROM partes GROUP BY zona
    )
    SELECT z.id_smn::text AS id, z.nombre,z.geom,'SMN' AS fuente,n.ultima AS fecha,
           n.ultima AS captura,NULL::float8 AS valor,NULL::text AS unidad,n.nivel AS estado,'parte' AS tipo,
           jsonb_build_object('Región',z.region,'Altitud',z.altitud,'Zona',z.id_smn) AS detalle,
           coalesce(n.avisos,'[]'::jsonb) AS avisos
      FROM zonas_smn z LEFT JOIN niveles n ON n.zona=z.id_smn::text
     WHERE ((SELECT zona FROM reloj) IS NULL OR z.id_smn=(SELECT zona FROM reloj))`,
  rutas: () => sql`
    SELECT r.id::text AS id,r.ruta AS nombre,r.geom,coalesce(r.origen,'Red vial') AS fuente,
           NULL::timestamptz AS fecha,r.cargado_en AS captura,NULL::float8 AS valor,NULL::text AS unidad,
           r.provincia AS estado,'catalogo' AS tipo,jsonb_build_object(
              'Km desde',r.km_desde,'Km hasta',r.km_hasta,'Progresiva oficial',r.km_oficial,
              'Tránsito diario',r.tmda,'Año de aforo',r.tmda_anio) AS detalle
      FROM red_vial r, reloj t WHERE r.cargado_en<=t.corte`,
};

export async function leerCapa(capa: Capa, filtros: FiltrosTerritoriales, corte: string | null) {
  const { zona, provincia, area, ventana } = filtros;
  const horas = ventana || (capa === "pronostico" ? 6 : 24);
  const limite = capa === "rutas" ? 25000 : 4000;
  const [fila] = await sql<{ datos: DatosDeCapa }[]>`
    WITH referencia AS (
      SELECT least(statement_timestamp(),coalesce(${corte}::text::timestamptz,statement_timestamp())) AS corte,
             ${horas}::int AS horas,${zona ?? null}::int AS zona,${provincia ?? null}::text AS provincia
    ), reloj AS (
      SELECT r.*, r.corte-make_interval(hours=>horas) AS inicio,
             r.corte+make_interval(hours=>horas) AS fin FROM referencia r
    ), serie AS (
      ${lecturas[capa]()}
    ), filtrados AS MATERIALIZED (
      SELECT l.* FROM serie l CROSS JOIN reloj t
       WHERE pertenece_territorio(l.geom,
           ${capa === "rutas" ? sql`l.estado` : capa === "pasos" ? sql`l.detalle->>'Provincia'` : sql`NULL`},
           t.provincia,t.zona,${recuadro(area)})
    ), pagina AS (
      SELECT l.* FROM filtrados l ORDER BY l.fecha DESC NULLS LAST,l.id LIMIT ${limite}
    )
    SELECT jsonb_build_object(
       'capa',${capa}::text,'corte',t.corte,'limite',${limite}::int,
       'total',(SELECT count(*) FROM filtrados),
       'sin_ubicacion',(SELECT count(*) FROM filtrados WHERE geom IS NULL),
       'filtro_sin_cartografia', t.provincia IS NOT NULL AND NOT EXISTS (
         SELECT FROM provincias p JOIN provincias_partes pp ON pp.in1=p.in1
          WHERE sin_acentos(p.nombre)=sin_acentos(t.provincia)
       ),
       'datos',coalesce((SELECT jsonb_agg((to_jsonb(l)-'geom') || jsonb_build_object('geom',
           ST_AsGeoJSON(ST_SimplifyPreserveTopology(l.geom::geometry,
             CASE WHEN ${capa}::text='smn' THEN 0.008 ELSE 0.0007 END),5)::jsonb)
           ORDER BY l.fecha DESC NULLS LAST,l.id) FROM pagina l),'[]'::jsonb)
    ) AS datos FROM reloj t
  `;
  return fila.datos;
}
