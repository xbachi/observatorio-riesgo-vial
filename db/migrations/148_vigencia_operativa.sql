-- Un mapa de alcance puede servir a muchas corridas y horizontes.
-- Los rangos de ids contiguos se almacenan una sola vez (PostgreSQL 14+).
CREATE TABLE IF NOT EXISTS motor_alcances (
    huella text PRIMARY KEY,
    evaluados int8multirange NOT NULL,
    con_resultado int8multirange NOT NULL,
    con_clima int8multirange NOT NULL,
    clima_completo int8multirange NOT NULL,
    CHECK (evaluados @> con_resultado AND evaluados @> con_clima AND con_clima @> clima_completo)
);

CREATE TABLE IF NOT EXISTS motor_ventanas (
    ventana_horas integer NOT NULL CHECK (ventana_horas > 0),
    evaluado_en timestamptz NOT NULL,
    finalizado_en timestamptz NOT NULL DEFAULT clock_timestamp(),
    vigente_hasta timestamptz NOT NULL,
    version_reglas text NOT NULL,
    hash_reglas text NOT NULL,
    alcance text NOT NULL REFERENCES motor_alcances(huella),
    tramos_evaluados integer NOT NULL,
    con_resultado integer NOT NULL,
    escrituras integer NOT NULL,
    retiradas integer NOT NULL,
    PRIMARY KEY (ventana_horas, evaluado_en)
);
CREATE INDEX IF NOT EXISTS ix_motor_ventanas_recientes
    ON motor_ventanas(ventana_horas, evaluado_en DESC);

ALTER TABLE amenazas ADD COLUMN IF NOT EXISTS huella_evidencia text;
ALTER TABLE amenaza_vigente
    ADD COLUMN IF NOT EXISTS huella_evidencia text,
    ADD COLUMN IF NOT EXISTS hash_reglas text,
    ADD COLUMN IF NOT EXISTS es_retiro boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS forzada_por_cierre boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS hasta timestamptz;

UPDATE amenaza_vigente v
   SET es_retiro = coalesce(a.procedencia ? 'cierre', false),
       hash_reglas = a.hash_reglas, huella_evidencia = a.huella_evidencia,
       forzada_por_cierre = a.forzada_por_cierre, hasta = a.hasta
  FROM amenazas a WHERE a.id = v.amenaza_id AND v.hasta IS NULL;

CREATE OR REPLACE FUNCTION amenazas_vigente_trigger() RETURNS trigger AS $$
BEGIN
    INSERT INTO amenaza_vigente (
        tramo_id, ventana_horas, amenaza_id, estado, probabilidad, calculado_en,
        riesgo, composicion, cobertura_degradada, huella_evidencia, hash_reglas,
        es_retiro, forzada_por_cierre, hasta
    )
    VALUES (
        NEW.tramo_id, NEW.ventana_horas, NEW.id, NEW.estado, NEW.probabilidad,
        NEW.calculado_en, NEW.riesgo, NEW.composicion, NEW.cobertura_degradada,
        NEW.huella_evidencia, NEW.hash_reglas, coalesce(NEW.procedencia ? 'cierre', false),
        NEW.forzada_por_cierre, NEW.hasta
    )
    ON CONFLICT (tramo_id, ventana_horas) DO UPDATE SET
        amenaza_id = EXCLUDED.amenaza_id, estado = EXCLUDED.estado,
        probabilidad = EXCLUDED.probabilidad, calculado_en = EXCLUDED.calculado_en,
        riesgo = EXCLUDED.riesgo, composicion = EXCLUDED.composicion,
        cobertura_degradada = EXCLUDED.cobertura_degradada,
        huella_evidencia = EXCLUDED.huella_evidencia, hash_reglas = EXCLUDED.hash_reglas,
        es_retiro = EXCLUDED.es_retiro, forzada_por_cierre = EXCLUDED.forzada_por_cierre,
        hasta = EXCLUDED.hasta
    WHERE EXCLUDED.calculado_en > amenaza_vigente.calculado_en;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE VIEW ultima_evaluacion_ventana AS
SELECT DISTINCT ON (ventana_horas) *
  FROM motor_ventanas
 WHERE evaluado_en <= statement_timestamp()
 ORDER BY ventana_horas, evaluado_en DESC;

CREATE INDEX IF NOT EXISTS ix_evidencia_evento_actual
    ON amenaza_evidencia(amenaza_id, event_id) WHERE event_id IS NOT NULL AND aporte > 0;

-- Descartar o corregir un parte debe retirar su conclusión de la vista en
-- vivo incluso entre corridas. La fila y la evidencia histórica se conservan.
CREATE OR REPLACE VIEW estado_actual_tramo AS
SELECT v.tramo_id, v.ventana_horas, v.amenaza_id, v.estado, v.probabilidad,
       v.calculado_en, v.riesgo, v.cobertura_degradada, v.forzada_por_cierre,
       CASE WHEN m.evaluado_en >= v.calculado_en AND h.evaluados @> v.tramo_id
            THEN m.evaluado_en ELSE v.calculado_en END AS evaluado_en,
       t.vigente_hasta,
       CASE WHEN m.evaluado_en >= v.calculado_en AND h.con_resultado @> v.tramo_id
            THEN m.evaluado_en + make_interval(hours => v.ventana_horas)
            ELSE v.hasta END AS horizonte_hasta,
       CASE
         WHEN v.calculado_en > statement_timestamp() THEN 'futura'
         WHEN v.es_retiro THEN 'retirada'
         WHEN m.evaluado_en >= v.calculado_en AND NOT h.con_resultado @> v.tramo_id
              THEN 'sin_senal'
         WHEN t.vigente_hasta <= statement_timestamp() THEN 'desactualizada'
         WHEN EXISTS (
             SELECT 1
               FROM amenaza_evidencia ae
               JOIN events e ON e.id = ae.event_id
              WHERE ae.amenaza_id = v.amenaza_id AND ae.event_id IS NOT NULL AND ae.aporte > 0
                AND (e.estado NOT IN ('activo','dudoso')
                  OR coalesce(e.ocurrido_hasta, e.vigencia_hasta) <= statement_timestamp()
                  OR e.revisado_en > greatest(v.calculado_en, m.evaluado_en)
                  OR EXISTS (SELECT 1 FROM revision_partes rp
                              WHERE rp.event_id = e.id AND rp.resuelta_en IS NULL
                                AND (v.forzada_por_cierre
                                     OR rp.abierta_en > greatest(v.calculado_en, m.evaluado_en))))
         ) THEN 'evidencia_superada'
         ELSE 'vigente'
       END AS vigencia
  FROM amenaza_vigente v
  LEFT JOIN ultima_evaluacion_ventana m USING (ventana_horas)
  LEFT JOIN motor_alcances h ON h.huella = m.alcance
 CROSS JOIN LATERAL (
     SELECT CASE WHEN m.evaluado_en >= v.calculado_en THEN m.vigente_hasta
                 ELSE least(v.hasta, v.calculado_en + interval '90 minutes') END AS vigente_hasta
 ) t;

-- Se preservan las columnas originales y se añade la evaluación del tramo.
-- "calculado_en" sigue siendo el momento en que cambió la fila guardada.
CREATE OR REPLACE VIEW amenazas_vigentes AS
SELECT a.id, a.tramo_id, a.ventana_horas, a.calculado_en,
       v.evaluado_en AS desde, v.horizonte_hasta AS hasta,
       a.probabilidad, a.estado, a.forzada_por_cierre, a.senales, a.version_reglas,
       a.exposicion, a.vulnerabilidad, a.riesgo, a.riesgo_detalle, a.composicion,
       a.procedencia, a.cobertura_degradada, a.senales_nombres,
       v.evaluado_en, v.vigente_hasta, a.hash_reglas
  FROM estado_actual_tramo v JOIN amenazas a ON a.id = v.amenaza_id
 WHERE v.vigencia = 'vigente';
