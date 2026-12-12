-- Las rutas se guardan normalizadas por la ingesta y por la carga manual.
-- AU y RN admiten el mismo código completo. Conservar sufijos y jurisdicción.
CREATE OR REPLACE FUNCTION codigo_via(ruta text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN starts_with(ruta,'AU') AND length(ruta)>2 THEN 'RN'||substr(ruta,3)
                ELSE nullif(ruta,'') END
$$;

CREATE OR REPLACE FUNCTION provincia_compatible(ruta text, a text, b text) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN starts_with(ruta,'RP') AND nullif(trim(a),'') IS NOT NULL
                                            AND nullif(trim(b),'') IS NOT NULL
                THEN sin_acentos(trim(a))=sin_acentos(trim(b))
                ELSE true END
$$;

-- La grilla oficial es semiabierta. Un punto justo en el límite pertenece
-- únicamente al tramo que empieza ahí. Admitir rangos en ambos sentidos.
CREATE OR REPLACE FUNCTION tramos_por_km(tolerancia numeric DEFAULT 0)
RETURNS TABLE(event_id bigint,tramo_id bigint)
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT e.id,r.id
      FROM events e JOIN red_vial r
        ON r.km_oficial AND codigo_via(r.ruta)=codigo_via(e.ruta)
       AND greatest(e.km_desde,e.km_hasta)>=r.km_desde-tolerancia
       AND least(e.km_desde,e.km_hasta)<r.km_hasta+tolerancia
       AND provincia_compatible(r.ruta,e.provincia,r.provincia)
     WHERE e.ruta IS NOT NULL AND e.km_desde IS NOT NULL
$$;

-- La ruta vecina sólo contribuye como señal de contexto, con la atenuación
-- del YAML. Nunca es prueba de cierre, antecedente ni impacto en esa vía.
-- Dentro de la misma vía, el km oficial tiene prioridad sobre el radio.
CREATE OR REPLACE VIEW tramos_por_geometria AS
SELECT et.event_id,et.tramo_id,
       (nullif(e.ruta,'') IS NULL OR codigo_via(e.ruta)=codigo_via(r.ruta)) AS misma_via,
       (r.km_oficial AND nullif(e.ruta,'') IS NOT NULL AND e.km_desde IS NOT NULL) AS con_km
  FROM evento_tramo et JOIN events e ON e.id=et.event_id
  JOIN red_vial r ON r.id=et.tramo_id
 WHERE nullif(e.ruta,'') IS NULL OR codigo_via(e.ruta)<>codigo_via(r.ruta)
    OR (provincia_compatible(r.ruta,e.provincia,r.provincia)
        AND (NOT r.km_oficial OR e.km_desde IS NULL OR
             (greatest(e.km_desde,e.km_hasta)>=r.km_desde
              AND least(e.km_desde,e.km_hasta)<r.km_hasta)));

-- Ramas disjuntas. Reutiliza el radio aplicado por el trigger de evento_tramo,
-- incluido el recupero de pasos fronterizos. Sin tolerancia para confirmar.
CREATE OR REPLACE VIEW tramos_del_hecho AS
SELECT event_id,tramo_id FROM tramos_por_geometria WHERE misma_via AND NOT con_km
UNION ALL
SELECT event_id,tramo_id FROM tramos_por_km();
