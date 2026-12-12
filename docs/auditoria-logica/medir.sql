-- psql -X -v ON_ERROR_STOP=1 -f docs/auditoria-logica/medir.sql
-- Diagnósticos, no etiquetas de verdad. Usar una réplica o una copia cuando sea posible.
\set ON_ERROR_STOP on
\pset pager off
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '20s';
SET LOCAL lock_timeout = '2s';

\echo '1. Último intento y último éxito técnico. Cero requiere interpretación por fuente.'
SELECT c.clave, f.estado_salud AS panel, f.estado_datos, c.ultima_corrida_ok, r.estado AS intento,
       f.documentos_recibidos, f.lotes_esperados, f.registros_utiles,
       r.items_encontrados, r.items_nuevos, r.items_repetidos, f.ultimo_dato_nuevo_en AS ultima_obs,
       CASE WHEN c.ultima_corrida IS NULL THEN 'sin corridas'
            WHEN r.estado = 'ok' AND r.items_encontrados = 0 THEN 'verificar respuesta vacía'
            WHEN c.ultima_corrida_ok IS NULL THEN 'sin éxito técnico'
            WHEN c.atraso_ciclos_ok > 3 THEN 'más de 3 ciclos sin éxito'
            WHEN f.ultimo_dato_nuevo_en IS NULL THEN 'consultar tabla específica'
       END AS revisar
  FROM cobertura_fuentes c JOIN fuentes_nucleo f ON f.id = c.source_id
  LEFT JOIN LATERAL (
     SELECT estado, items_encontrados, items_nuevos, items_repetidos
       FROM ingestion_runs WHERE source_id = c.source_id AND NOT dry_run
      ORDER BY iniciada_en DESC, id DESC LIMIT 1
  ) r ON true
 WHERE c.activa ORDER BY c.clave;

\echo '2. Muestras futuras de precipitación por celda. Referencia para la red vinculada a Open-Meteo.'
-- Horas UTC completas desde la próxima hora. Se excluyen reanálisis y emisiones desconocidas al corte.
WITH corte AS (SELECT date_trunc('hour', now()) + interval '1 hour' AS inicio),
celdas AS (SELECT DISTINCT celda_id FROM tramo_celda_clima),
ultima AS (
    SELECT DISTINCT ON (w.celda_id, w.medido_en) w.celda_id,w.medido_en,w.precipitacion_mm
      FROM weather_samples w JOIN celdas c USING(celda_id) CROSS JOIN corte t
     WHERE w.medido_en >= t.inicio AND w.medido_en < t.inicio + interval '168 hours'
       AND w.emitido_en <= now() AND w.capturado_en <= now()
       AND w.es_pronostico AND NOT w.es_reanalisis
     ORDER BY w.celda_id, w.medido_en, w.emitido_en DESC, w.capturado_en DESC
), por_celda AS (
    SELECT h, c.celda_id,
           count(DISTINCT date_trunc('hour',u.medido_en)) FILTER (
             WHERE u.medido_en < t.inicio + h*interval '1 hour' AND u.precipitacion_mm IS NOT NULL
           ) AS horas
      FROM celdas c CROSS JOIN corte t CROSS JOIN unnest(ARRAY[6,12,24,72,168]) AS v(h)
      LEFT JOIN ultima u USING(celda_id)
     GROUP BY h, c.celda_id
)
SELECT h AS horizonte_h, count(*) AS celdas, count(*) FILTER (WHERE horas=h) AS completas,
       count(*) FILTER (WHERE horas=0) AS vacias, min(horas) AS min_h, max(horas) AS max_h
  FROM por_celda GROUP BY h ORDER BY h;

\echo '3. Ejecución global del motor frente a últimas filas escritas por horizonte.'
SELECT iniciada_en,terminada_en,combinaciones_evaluadas,filas_escritas,version_reglas
  FROM motor_corridas ORDER BY iniciada_en DESC LIMIT 5;
SELECT ventana_horas AS h, evaluado_en, finalizado_en, vigente_hasta,
       tramos_evaluados, con_resultado, escrituras, retiradas, version_reglas
  FROM ultima_evaluacion_ventana ORDER BY 1;
SELECT ventana_horas AS h, vigencia, count(*) AS tramos,
       count(*) FILTER (WHERE cobertura_degradada) AS degradados
  FROM estado_actual_tramo GROUP BY 1,2 ORDER BY 1,2;
SELECT v.ventana_horas AS h, count(*) AS pares_con_historia,
       count(*) FILTER (WHERE v.estado <> 'INFO') AS sobre_info,
       count(*) FILTER (WHERE v.estado <> 'INFO' AND v.calculado_en < now()-interval '24 hours')
          AS sobre_info_sin_cambio_24h,
       count(*) FILTER (WHERE v.estado <> 'INFO' AND a.hasta <= now()) AS sobre_info_horizonte_original_pasado,
       count(*) FILTER (WHERE a.procedencia ? 'cierre' AND a.estado='INFO') AS info_por_salida,
       count(*) FILTER (WHERE v.cobertura_degradada) AS degradadas,
       min(v.calculado_en) AS cambio_mas_antiguo, max(v.calculado_en) AS cambio_mas_reciente
  FROM amenaza_vigente v JOIN amenazas a ON a.id=v.amenaza_id GROUP BY 1 ORDER BY 1;

\echo '4. Cierres con evidencia a inspeccionar. La observación enlazada puede no ser la única.'
SELECT v.ventana_horas, v.amenaza_id, t.ruta, t.km_desde, t.provincia, ae.event_id,
       rev.tipo AS tipo_al_calcular, rev.contradicho, o.tipo AS parte_enlazado,
       o.ruta AS ruta_parte, s.clave, e.estado AS estado_actual, e.tipo AS tipo_actual
  FROM amenaza_vigente v JOIN amenazas a ON a.id=v.amenaza_id
  JOIN red_vial t ON t.id=v.tramo_id
  LEFT JOIN amenaza_evidencia ae ON ae.amenaza_id=v.amenaza_id AND ae.senal='cierre_confirmado'
  LEFT JOIN event_revisiones rev ON rev.id=ae.event_revision_id
  LEFT JOIN observations o ON o.id=ae.observation_id
  LEFT JOIN sources s ON s.id=o.source_id LEFT JOIN events e ON e.id=ae.event_id
 WHERE a.forzada_por_cierre AND (
       o.id IS NULL OR rev.id IS NULL OR o.tipo IS DISTINCT FROM rev.tipo OR rev.contradicho
       OR e.estado::text IS DISTINCT FROM 'activo' OR rev.tipo IS DISTINCT FROM e.tipo
       OR (t.ruta ~ '^R[NP]' AND o.ruta ~ '^R[NP]' AND left(t.ruta,2) <> left(o.ruta,2)))
 ORDER BY v.amenaza_id DESC LIMIT 100;

\echo '5. Estado de cada tramo de los avisos recientes y causas de omisión.'
SELECT a.vigencia, t.situacion, count(DISTINCT a.id) AS avisos, count(t.tramo_id) AS tramos
  FROM alertas_con_respuesta a LEFT JOIN estado_tramos_alerta t ON t.alerta_id=a.id
 WHERE a.emitida_en >= now()-interval '7 days'
 GROUP BY 1,2 ORDER BY 1,2;
SELECT motivo,count(*) AS omisiones FROM alertas_omisiones
 WHERE registrada_en >= now()-interval '7 days' GROUP BY 1 ORDER BY 2 DESC;
\echo 'Excepciones en el tramo líder.'
SELECT a.id AS aviso,a.ruta,a.tramos,a.ventana_horas,a.estado AS emitido,v.estado AS actual_lider,
       a.amenaza_id,v.amenaza_id AS actual_id,a.entrega,a.respondida,a.expira_en
  FROM alertas_con_respuesta a LEFT JOIN amenaza_vigente v USING(tramo_id,ventana_horas)
 WHERE a.vigencia='vigente' AND (v.estado IS DISTINCT FROM a.estado
       OR (a.forzada_por_cierre AND NOT EXISTS (
           SELECT FROM amenazas n WHERE n.id=v.amenaza_id AND n.forzada_por_cierre)))
 ORDER BY a.emitida_en DESC LIMIT 100;

\echo '6. Calidad de la evidencia humana enlazada a avisos. Un desfase pequeño puede partir la clave.'
SELECT count(*) AS respuestas_con_impacto,
       count(*) FILTER (WHERE i.observado_desde IS NULL) AS sin_hora_de_observacion,
       count(*) FILTER (WHERE i.inicio_confirmado) AS inicios_confirmados,
       count(*) FILTER (WHERE i.tramo_confirmado) AS tramos_confirmados,
       count(*) FILTER (WHERE jsonb_typeof(i.detalle) IS DISTINCT FROM 'object') AS detalle_no_objeto,
       count(*) FILTER (WHERE i.desde=a.desde) AS inicio_igual_al_aviso,
       count(*) FILTER (WHERE i.desde<a.desde AND i.desde>a.desde-interval '1 ms') AS truncados_posibles,
       count(*) FILTER (WHERE i.hasta<a.hasta AND i.consecuencia::text='sin_impacto') AS negativos_parciales
  FROM alertas_con_respuesta a JOIN impactos i ON i.id=a.impacto_id;
SELECT count(*) AS testimonios_por_revisar,
       count(*) FILTER (WHERE posible_duplicado) AS posibles_duplicados
  FROM testimonios_a_revisar;

\echo '7. Entrega de turno. Un vencimiento exige revisar el caso, incluso si se retiró la señal.'
SELECT count(*) FILTER (WHERE abierto) AS abiertos,
       count(*) FILTER (WHERE abierto AND vencido) AS vencidos,
       count(*) FILTER (WHERE abierto AND cambio) AS referencia_cambio,
       min(revisar_en) FILTER (WHERE abierto) AS primer_plazo
  FROM seguimiento_actual;
ROLLBACK;
