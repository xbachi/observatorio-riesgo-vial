-- Mendoza: parte "ESTADO DE RUTAS DE MENDOZA" de la DPV (PDF fechado).
--
-- Cuarta fuente vial provincial. A diferencia de Neuquén no hay URL fija: el
-- nombre del archivo lleva la fecha (DDMMYY) y un sufijo de actualización
-- (ActN), así que la corrida descubre el PDF vigente desde la página del
-- reporte. Ver ingest/sources/provincias/mendoza/FUENTE.md.
--
-- En docs/fuentes_estado_rutas.md esta provincia figuraba como "no resuelve por
-- DNS": era falso y se corrigió en ese documento. La DPV sí publica, y el PDF
-- tiene texto extraíble (pdfplumber lee 5.756 caracteres y una tabla de 29x4):
-- no hace falta visión ni OCR.
--
-- 60 min: el parte es diario con varias actualizaciones por día cuando el
-- estado cambia; el `contenido_hash` descarta los repetidos sin costo, y un
-- documento idéntico REAFIRMA los eventos que sostiene, que es lo correcto para
-- una capa de estado.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores,
                     frecuencia_minutos, activa, linaje_raiz, notas)
VALUES (
    'vialidad_mendoza',
    'Mendoza - DPV (parte Estado de Rutas)',
    'scraper',
    'oficial',
    'https://www.mendoza.gob.ar/vialidad/reporte/',
    ARRAY[]::text[],
    60,
    true,
    -- Fuente propia: no cuelga de ningún portal intermediario.
    'vialidad_mendoza',
    'PDF fechado descubierto desde la página del reporte (no hay URL fija). '
    'Snapshot: la ausencia cierra. Sin LLM. El vocabulario de Estado es TEXTO '
    'LIBRE y el mapeo es PROVISIONAL: se midió sobre 3 partes y 76 celdas. '
    'Sin km: la ubicación es por lugares, no por progresiva. Las filas sin '
    'número de ruta (circuitos turísticos) NO producen observación.'
)
ON CONFLICT (clave) DO UPDATE
   SET nombre = EXCLUDED.nombre,
       url_base = EXCLUDED.url_base,
       frecuencia_minutos = EXCLUDED.frecuencia_minutos,
       notas = EXCLUDED.notas;

-- Licencia: sitio oficial sin términos publicados. `desconocido` NO es `permitido`
-- (migración 085); queda para el relevamiento de docs/licencias_fuentes.md.
UPDATE sources
   SET reuso_comercial = 'desconocido',
       redistribucion  = 'desconocido'
 WHERE clave = 'vialidad_mendoza';
