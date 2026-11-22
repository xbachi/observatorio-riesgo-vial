-- 144_motor_corridas.sql
--
-- PRUEBA DE QUE EL MOTOR MIRO, AUNQUE NO HAYA ESCRITO NADA.
--
-- `amenazas` es un registro de cambios. Con el latido de los INFO subido de
-- 12 h a 48 h (`retencion.heartbeat_horas_info`, reglas v6), la ausencia de una
-- fila reciente deja de distinguir "no cambio" de "el motor no corrio" durante
-- dos dias. Esta tabla ligera (una fila por corrida, ~48 por dia) lo distingue.
CREATE TABLE IF NOT EXISTS motor_corridas (
    id                      bigserial PRIMARY KEY,
    iniciada_en             timestamptz NOT NULL,
    terminada_en            timestamptz NOT NULL,
    combinaciones_evaluadas integer     NOT NULL,
    filas_escritas          integer     NOT NULL,
    version_reglas          text
);

CREATE INDEX IF NOT EXISTS ix_motor_corridas_iniciada ON motor_corridas (iniciada_en DESC);

COMMENT ON TABLE motor_corridas IS
    'Una fila por corrida de `calcular_amenazas` (no dry-run): cuantas '
    'combinaciones (tramo, ventana) evaluo y cuantas filas escribio. Prueba que '
    'el motor miro aunque el gate no haya escrito nada.';
