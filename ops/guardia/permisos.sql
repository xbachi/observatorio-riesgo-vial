-- Sólo para la base aislada de la guardia, después de las migraciones.
-- Crear antes obs_web, obs_ingesta y obs_copia como roles LOGIN sin privilegios.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'observatorio_guardia' OR
       EXISTS (SELECT 1 FROM sources WHERE clave IN ('demo_piloto','demo_parte'))
    THEN RAISE EXCEPTION 'Se requiere una base independiente de guardia'; END IF;
END $$;
REVOKE CONNECT ON DATABASE observatorio_guardia FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE observatorio_guardia TO obs_web, obs_ingesta, obs_copia;
GRANT pg_read_all_data TO obs_copia;
GRANT USAGE ON SCHEMA public TO obs_web, obs_ingesta;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO obs_web, obs_ingesta;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO obs_web, obs_ingesta;
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO obs_ingesta;
REVOKE INSERT, UPDATE, DELETE ON schema_migrations, spatial_ref_sys FROM obs_ingesta;
GRANT INSERT ON raw_documents, intervenciones_evento, historial_respuesta_alerta,
  seguimiento_cambios TO obs_web;
GRANT INSERT, UPDATE ON events, observations, event_revisiones, impactos,
  alerta_respuestas, revision_partes, eventos_unificados TO obs_web;
-- La validación de la versión elegida bloquea la alerta con SELECT FOR UPDATE.
GRANT UPDATE (id) ON alertas TO obs_web;
GRANT INSERT, UPDATE, DELETE ON capas_usuario, evento_tramo, evento_match, observacion_match TO obs_web;
ALTER ROLE obs_web IN DATABASE observatorio_guardia SET statement_timeout = '55s';
ALTER ROLE obs_web IN DATABASE observatorio_guardia SET idle_in_transaction_session_timeout = '1min';
ALTER ROLE obs_ingesta IN DATABASE observatorio_guardia SET statement_timeout = '15min';
ALTER ROLE obs_ingesta IN DATABASE observatorio_guardia SET idle_in_transaction_session_timeout = '45min';
COMMIT;
