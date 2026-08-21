-- San Juan: parte de rutas de la DPV, publicado en el portal provincial.
--
-- La fuente vial provincial MAS RICA de las relevadas: departamento, ruta,
-- tramo entre intersecciones, estado, causa Y desvio, en texto, con hora de
-- publicacion y una URL fechada por parte.
--
-- Casi se pierde por una afirmacion falsa: un relevamiento previo la descarto
-- por "bloqueo de bots" y se repitio sin probarla. Responde 200 con UA de
-- navegador. Ver docs/fuentes_estado_rutas.md e
-- ingest/sources/provincias/san_juan/FUENTE.md.
--
-- 120 min: el parte es diario en dias habiles; el runner busca el mas reciente
-- del indice y el contenido_hash descarta los repetidos.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores,
                     frecuencia_minutos, activa, linaje_raiz, notas)
VALUES (
    'vialidad_san_juan',
    'San Juan - DPV (parte de rutas)',
    'scraper',
    'oficial',
    'https://sisanjuan.gob.ar/23-servicios/parte-de-rutas',
    ARRAY[]::text[],
    120,
    true,
    'vialidad_san_juan',
    'HTML por fecha. Snapshot: la ausencia cierra. Sin LLM (vocabulario medido sobre 22 partes). '
    'NO se emiten "Estado general:" (resumen del departamento) ni "El resto de las rutas..." '
    '(conjunto sin enumerar). El parte ubica por interseccion, no por progresiva: km va NULL. '
    'PARTE_SJ_BACKFILL=N baja los N partes mas recientes.'
)
ON CONFLICT (clave) DO UPDATE
   SET nombre = EXCLUDED.nombre,
       url_base = EXCLUDED.url_base,
       frecuencia_minutos = EXCLUDED.frecuencia_minutos,
       notas = EXCLUDED.notas;

UPDATE sources
   SET reuso_comercial = 'desconocido',
       redistribucion  = 'desconocido'
 WHERE clave = 'vialidad_san_juan';
