ALTER TYPE motivo_alerta ADD VALUE IF NOT EXISTS 'corroboracion';
ALTER TYPE motivo_alerta ADD VALUE IF NOT EXISTS 'confirmacion';
ALTER TYPE motivo_alerta ADD VALUE IF NOT EXISTS 'nueva_evidencia';

-- Aun con dos vías de acceso el originador de las alturas es Prefectura.
UPDATE sources SET linaje_raiz = 'pna' WHERE clave = 'pna_web'
   AND (linaje_raiz IS NULL OR linaje_raiz = 'pna_web');

-- Permite explicar por qué falta un aviso sin enviar nada ni borrar el cálculo.
CREATE TABLE IF NOT EXISTS alertas_omisiones (
    amenaza_id bigint PRIMARY KEY REFERENCES amenazas(id) ON DELETE CASCADE,
    motivo text NOT NULL CHECK (motivo IN ('sin_corroborar','silencio','tope','superada','sin_cambio')),
    registrada_en timestamptz NOT NULL DEFAULT now()
);

-- La vigencia operativa se evalúa por integrante. El plazo para responder
-- y el contenido del aviso original son independientes de esta lectura.
CREATE OR REPLACE VIEW estado_tramos_alerta AS
SELECT a.id AS alerta_id, m.tramo_id, m.amenaza_id, v.amenaza_id AS actual_id,
       CASE
         WHEN a.expira_en <= statement_timestamp() OR a.hasta <= statement_timestamp() THEN 'expirada'
         WHEN v.vigencia IS NULL OR v.vigencia IN ('retirada','sin_senal','evidencia_superada')
              OR v.estado = 'INFO' THEN 'retirada'
         WHEN v.vigencia <> 'vigente' THEN 'desactualizada'
         WHEN v.estado <> a.estado OR v.forzada_por_cierre <> a.forzada_por_cierre
              THEN 'sustituida'
         WHEN v.amenaza_id <> m.amenaza_id AND (
             -- No reactivar un aviso antiguo al volver al mismo nivel más tarde.
             EXISTS (SELECT 1 FROM amenazas b
                      WHERE b.tramo_id = m.tramo_id AND b.ventana_horas = a.ventana_horas
                        AND b.calculado_en > a.calculado_en AND b.calculado_en <= v.calculado_en
                        AND (b.estado <> a.estado OR b.forzada_por_cierre <> a.forzada_por_cierre))
             OR EXISTS (SELECT 1 FROM alerta_amenaza aa JOIN alertas nueva ON nueva.id = aa.alerta_id
                         WHERE aa.tramo_id = m.tramo_id AND nueva.ventana_horas = a.ventana_horas
                           AND nueva.calculado_en > a.calculado_en)
             OR (cardinality(a.fenomenos) > 0 AND NOT EXISTS (
                 SELECT 1 FROM amenaza_evidencia ev
                  WHERE ev.amenaza_id = v.amenaza_id AND ev.aporte > 0
                    AND coalesce(ev.fenomeno, ev.senal) = ANY(a.fenomenos)
                    AND NOT coalesce((ev.detalle->>'en_sombra')::boolean,false)
             ))
             OR (a.corroborada AND a.estado = 'WATCH' AND NOT EXISTS (
                 SELECT 1 FROM amenazas b, LATERAL jsonb_each(b.senales) fen
                  WHERE b.id = v.amenaza_id AND fen.key = ANY(a.fenomenos)
                    AND fen.value @> '{"corroborada":true}'
             ))
         ) THEN 'sustituida'
         ELSE 'vigente'
       END AS situacion
  FROM alertas a
  JOIN LATERAL (
     SELECT aa.tramo_id, aa.amenaza_id FROM alerta_amenaza aa WHERE aa.alerta_id = a.id
     UNION ALL
     SELECT a.tramo_id, a.amenaza_id
      WHERE NOT EXISTS (SELECT 1 FROM alerta_amenaza aa WHERE aa.alerta_id = a.id)
  ) m ON true
  LEFT JOIN estado_actual_tramo v ON v.tramo_id = m.tramo_id AND v.ventana_horas = a.ventana_horas
    AND a.hasta > statement_timestamp() AND (a.expira_en IS NULL OR a.expira_en > statement_timestamp());

CREATE OR REPLACE VIEW alertas_con_respuesta AS
SELECT a.*, r.id AS respuesta_id, r.respondida_en, r.respondido_por,
       r.decision, r.que_paso, r.impacto_id, r.nota AS respuesta_nota,
       (r.id IS NOT NULL) AS respondida, (r.que_paso IS NOT NULL) AS con_verdad_de_campo,
       CASE
         WHEN a.expira_en <= statement_timestamp() OR a.hasta <= statement_timestamp() THEN 'expirada'
         WHEN v.vivos = 0 AND v.reemplazo THEN 'sustituida'
         WHEN v.vivos = 0 AND v.atrasada THEN 'desactualizada'
         WHEN v.vivos = 0 THEN 'retirada'
         WHEN v.vivos < a.tramos THEN 'parcial'
         WHEN a.expira_en IS NULL THEN 'sin_vencimiento'
         ELSE 'vigente'
       END AS vigencia,
       v.vivos AS tramos_vigentes, v.ids AS tramo_ids_vigentes
  FROM alertas a LEFT JOIN alerta_respuestas r ON r.alerta_id = a.id
 CROSS JOIN LATERAL (
     SELECT count(*) FILTER (WHERE e.situacion = 'vigente')::int AS vivos,
            coalesce(array_agg(e.tramo_id ORDER BY e.tramo_id)
                     FILTER (WHERE e.situacion = 'vigente'), '{}') AS ids,
            bool_or(e.situacion = 'sustituida') AS reemplazo,
            bool_or(e.situacion = 'desactualizada') AS atrasada
       FROM estado_tramos_alerta e WHERE e.alerta_id = a.id
         AND a.hasta > statement_timestamp() AND (a.expira_en IS NULL OR a.expira_en > statement_timestamp())
 ) v;

COMMENT ON VIEW alertas_con_respuesta IS
    'La respuesta y los tramos aún respaldados se conservan por separado. El historial admite respuestas incluso después de un retiro.';
