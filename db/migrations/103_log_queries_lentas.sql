-- 103 — registrar las queries que tardan más de 10 s.
--
-- Complemento de la 102 (`statement_timeout = 30s`). La 102 corta lo patológico,
-- pero no avisa nada mientras algo se ACERCA al límite: `/cobertura` venía
-- tardando 21-23 s desde hacía días —está escrito en un comentario de
-- `ops/release-check.sh`— y nadie se enteró hasta que cruzó los 30 y la pantalla
-- empezó a dar error. `log_min_duration_statement` estaba en -1 (apagado) y el
-- log tenía CERO queries registradas por duración.
--
-- 10 s es un tercio del timeout: da margen para ver algo degradándose antes de
-- que falle, y es lo bastante alto como para no ensuciar el log — en operación
-- normal casi ninguna query lo alcanza.
--
-- Esto NO reemplaza a `pg_stat_statements` (que no está instalado y daría
-- agregados históricos); es lo más barato que convierte "se rompió" en "se venía
-- degradando", que es la diferencia entre enterarse y descubrirlo.
--
-- Para leerlo:
--   grep "duration:" /opt/homebrew/var/log/postgresql@17.log

DO $$
BEGIN
  EXECUTE format(
    'ALTER DATABASE %I SET log_min_duration_statement = %L',
    current_database(), '10s'
  );
END
$$;
