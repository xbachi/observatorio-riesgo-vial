-- 140_ventana_ordenada_events.sql
--
-- UN HECHO NO PUEDE TERMINAR ANTES DE EMPEZAR.
--
-- LO MEDIDO (2026-08-23, auditoria de integridad)
--
--     evento 131192 - agua_sobre_calzada - vencido
--       ocurrido_desde  2026-08-17 09:09:43
--       ocurrido_hasta  2026-08-17 08:59:59   <- diez minutos ANTES del inicio
--
-- Una fila sobre 1.421. Pero `events` no tenia nada que lo impidiera, asi que
-- puede volver a pasar --- y la fila estaba ahi hacia seis dias sin que nada
-- avisara.
--
-- POR QUE IMPORTA MAS DE LO QUE PARECE
-- La ventana `[ocurrido_desde, ocurrido_hasta]` es la que usa el backtest para
-- decidir si una amenaza aparea con un hecho, y la que usa `marcar_vencidos`
-- para cerrar. Con la ventana invertida, la duracion sale negativa y el lead
-- time tambien: no es un dato feo, es un dato que envenena una metrica.
-- `impactos` ya tiene este mismo CHECK (`impactos_ventana_ordenada`, migracion
-- 043); `events`, que es de donde `impactos` deriva, no lo tenia.
--
-- COMO SE CORRIGE LA FILA, Y POR QUE ASI
-- `ocurrido_hasta = NULL`, no `= ocurrido_desde`.
--
-- Igualarlos afirmaria que el hecho duro cero, que es un dato INVENTADO: nadie
-- reporto eso. `NULL` es lo que la tabla ya usa para "la fuente no dijo hasta
-- cuando", que es exactamente lo que sabemos --- el fin declarado no es
-- creible, asi que no hay fin declarado. Ademas deja el evento en manos de
-- `marcar_vencidos`, que es quien sabe cerrarlo por falta de reporte.
--
-- El UPDATE va ANTES del CHECK. Al reves la migracion falla con
-- `CheckViolation`, como paso hoy con `propagacion_rio`.

UPDATE events
   SET ocurrido_hasta = NULL
 WHERE ocurrido_desde IS NOT NULL
   AND ocurrido_hasta IS NOT NULL
   AND ocurrido_hasta < ocurrido_desde;

ALTER TABLE events
    ADD CONSTRAINT events_ventana_ordenada
    CHECK (
        ocurrido_desde IS NULL
        OR ocurrido_hasta IS NULL
        OR ocurrido_hasta >= ocurrido_desde
    );

COMMENT ON CONSTRAINT events_ventana_ordenada ON events IS
    'Un hecho no puede terminar antes de empezar. La ventana `ocurrido_*` la usa '
    'el backtest para aparear amenazas con hechos y `marcar_vencidos` para '
    'cerrar: invertida, la duracion y el lead time salen negativos. Es el mismo '
    'CHECK que `impactos` tiene desde la 043, y que a `events` --- de donde '
    '`impactos` deriva --- le faltaba.';
