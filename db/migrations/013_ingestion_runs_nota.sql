-- Nota libre sobre una corrida. Se agrega para que `cli.py reprocess` pueda
-- registrar su propia corrida (y su costo de LLM) sin ensuciar `error_mensaje`,
-- que es solo para errores y alimenta la tasa de error del dashboard.
ALTER TABLE ingestion_runs ADD COLUMN IF NOT EXISTS nota text;
