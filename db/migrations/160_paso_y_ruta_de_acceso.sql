-- Un cierre del paso describe el cruce. Su punto puede tocar rutas de acceso
-- que siguen abiertas. Mantener el original y la cercanía en evento_tramo.
-- Para llevarlo al motor por geometría se necesita una vía identificada o
-- continuidad terrestre documentada. La progresiva oficial conserva prioridad.
CREATE OR REPLACE VIEW tramos_por_geometria AS
SELECT et.event_id,et.tramo_id,
       (nullif(e.ruta,'') IS NULL OR codigo_via(e.ruta)=codigo_via(r.ruta)) AS misma_via,
       (r.km_oficial AND nullif(e.ruta,'') IS NOT NULL AND e.km_desde IS NOT NULL) AS con_km
  FROM evento_tramo et JOIN events e ON e.id=et.event_id
  JOIN red_vial r ON r.id=et.tramo_id
 WHERE (e.tipo NOT IN ('frontera_cerrada','frontera_demora')
        OR nullif(e.ruta,'') IS NOT NULL
        OR EXISTS (
             SELECT 1 FROM paso_continuidad_vial c
              WHERE c.localidad=paso_localidad_clave(e.localidad)
                AND c.continuidad='terrestre'))
   AND (nullif(e.ruta,'') IS NULL OR codigo_via(e.ruta)<>codigo_via(r.ruta)
        OR (provincia_compatible(r.ruta,e.provincia,r.provincia)
            AND (NOT r.km_oficial OR e.km_desde IS NULL OR
                 (greatest(e.km_desde,e.km_hasta)>=r.km_desde
                  AND least(e.km_desde,e.km_hasta)<r.km_hasta))));
