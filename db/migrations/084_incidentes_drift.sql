-- 084_incidentes_drift.sql
--
-- LA COLA DE `parse_failures` (migración 079) NO TIENE SALIDA. ESTA MIGRACIÓN
-- LE DA UNA LECTURA AGRUPADA, NO UNA TABLA NUEVA.
--
-- `dlq.listar_pendientes` ya lee `parse_failures` fila por fila, pero eso es
-- un fallo por documento: si `ina` cambia de forma de payload y falla en 96
-- corridas por día (ver el docstring de la 079), un operador que mira esa
-- lista ve 96 filas casi idénticas y no "un incidente". `incidentes_drift`
-- agrupa por `(source_id, fingerprint_forma, version_parser)` — la MISMA
-- clave que compone la fila de `parse_failures`, salvo `raw_document_id` — y
-- expone cuántos documentos distintos cayeron con esa forma, desde cuándo
-- hasta cuándo, y si el conjunto entero ya está resuelto.
--
-- VISTA, NO TABLA (a diferencia de la app de referencia, que tenía
-- `schema_drift_incidents` como tabla propia)
-- ---------------------------------------------------------------------------
-- Acá el incidente ES el agrupamiento de fallos con la misma forma: no hay
-- ningún dato adicional que un incidente necesite guardar (no tiene estado
-- propio, no se abre ni se cierra a mano) que no viva ya en `parse_failures`.
-- Una tabla aparte obligaría a sincronizar dos fuentes de verdad — crear la
-- fila de incidente al primer fallo de una forma nueva, actualizarla en cada
-- fallo siguiente, cerrarla cuando se resuelve el último — para terminar
-- mostrando exactamente lo que este `GROUP BY` calcula al vuelo. Con el
-- volumen de esta tabla (cientos de filas, no millones) el costo de
-- recalcularla en cada lectura es nulo comparado con el de mantenerla
-- sincronizada.
--
-- QUÉ CUENTA COMO "RESUELTO"
-- ---------------------------------------------------------------------------
-- `bool_and(estado = 'resuelto')`: el incidente entero está resuelto sólo si
-- TODOS los fallos que comparten la forma lo están. Un solo documento
-- todavía pendiente con esa forma alcanza para que el incidente siga abierto
-- — es la lectura correcta: la forma del payload sigue rompiendo el parser
-- para al menos un documento.

CREATE OR REPLACE VIEW incidentes_drift AS
SELECT
    pf.source_id,
    s.clave                                AS fuente,
    pf.fingerprint_forma,
    pf.version_parser,
    min(pf.primera_vez_visto)              AS desde,
    max(pf.ultima_vez_visto)               AS hasta,
    count(*)                               AS documentos,
    sum(pf.intentos)                       AS intentos,
    bool_and(pf.estado = 'resuelto')       AS resuelto
FROM parse_failures pf
JOIN sources s ON s.id = pf.source_id
GROUP BY pf.source_id, s.clave, pf.fingerprint_forma, pf.version_parser;

COMMENT ON VIEW incidentes_drift IS
    'Fallos de `parse_failures` agrupados por forma de payload '
    '(source_id, fingerprint_forma, version_parser): un incidente de DRIFT es '
    'un cambio de forma que rompió el parser, no un documento suelto. VISTA y '
    'no tabla a propósito -- ver el comentario de esta migración -- porque el '
    'incidente es una agregación pura de `parse_failures`, sin estado propio '
    'que mantener sincronizado. `resuelto` exige que TODOS los documentos de '
    'esa forma estén resueltos, no sólo el último.';
