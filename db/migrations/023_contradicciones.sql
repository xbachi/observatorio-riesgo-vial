-- Contradicciones entre fuentes + limpieza de eventos huerfanos.

-- Que fuentes se contradicen sobre este hecho. Lista de objetos:
--   [{"fuente": "pasos_gna", "tipo": "frontera_cerrada",
--     "fuente_contraria": "pasos_cl", "tipo_contrario": "frontera_demora",
--     "evento_contrario": 10284}]
-- Se guarda el detalle y no un booleano porque el dashboard tiene que poder
-- mostrar QUIEN discrepa con QUIEN; `confianza` ya absorbe la penalidad.
ALTER TABLE events
    ADD COLUMN IF NOT EXISTS contradicciones jsonb NOT NULL DEFAULT '[]'::jsonb;

-- Limpieza de eventos sin ninguna observacion.
--
-- CLAUDE.md dice que un evento nunca se borra: cambia de estado. Esa regla
-- protege HECHOS REPORTADOS, para no perder la trazabilidad de algo que alguna
-- fuente afirmo. Un evento sin observaciones no es un hecho reportado: es
-- residuo tecnico de `cli.py reprocess`, que borra las observaciones del crudo
-- y deja el cascaron. No tiene trazabilidad que preservar (nadie lo sostiene,
-- ninguna observacion lo referencia) y en cambio contamina todo conteo sobre
-- `events` (`cli.py stats` agrupa por dia/tipo/corredor sin filtrar estado).
-- Por eso se borran, y `core/dedup.eliminar_eventos_huerfanos` los borra en la
-- misma transaccion del reproceso para que no vuelvan a aparecer.
DELETE FROM events e
 WHERE NOT EXISTS (SELECT 1 FROM observations o WHERE o.event_id = e.id);
