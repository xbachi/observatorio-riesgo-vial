-- 145_compresion_lz4_amenazas.sql
--
-- Las columnas jsonb grandes de `amenazas` y `amenaza_evidencia` pasan a lz4
-- (PG14+). Mas rapido que el pglz por defecto y comprime parecido en jsonb
-- repetitivo como `senales`/`procedencia`.
--
-- SET COMPRESSION NO reescribe la tabla ni toca las filas existentes: solo
-- aplica a las filas que se inserten (o se reescriban por UPDATE) desde ahora.
-- Es instantaneo y no necesita subir el `statement_timeout`.
ALTER TABLE amenazas
    ALTER COLUMN senales        SET COMPRESSION lz4,
    ALTER COLUMN procedencia    SET COMPRESSION lz4,
    ALTER COLUMN riesgo_detalle SET COMPRESSION lz4;

ALTER TABLE amenaza_evidencia
    ALTER COLUMN detalle SET COMPRESSION lz4;
