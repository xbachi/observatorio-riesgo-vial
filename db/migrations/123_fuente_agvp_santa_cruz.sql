-- Santa Cruz: parte de transitabilidad de la AGVP, vía la API del visor.
--
-- Primera fuente vial PROVINCIAL que publica la TRAZA del tramo afectado
-- (LineString por tramo), así que su match contra `red_vial` no depende de
-- adivinar km ni de geocodificar nombres de paraje: lo resuelve el trigger
-- `tr_observations_match_*` con ST_DWithin sobre geography.
--
-- Se ingiere la API y NO los PDF de agvp.gob.ar: medido el 2026-08-21, los PDF
-- servían el parte del 09/08 (12 días viejo) mientras la API daba el de las
-- 08:53 de ese mismo día. Ver ingest/sources/provincias/santa_cruz/FUENTE.md.
--
-- `vialidad_santa_fe` (clave parecida, migración 010) es OTRA fuente y sigue
-- inactiva; esta no la toca.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores,
                     frecuencia_minutos, activa, linaje_raiz, notas)
VALUES (
    'vialidad_santa_cruz_agvp',
    'Santa Cruz - AGVP (transitabilidad, API del visor)',
    'scraper',
    'oficial',
    'https://transitabilidad.agvp.gob.ar/api.php',
    ARRAY[]::text[],
    60,
    true,
    'vialidad_santa_cruz_agvp',
    'JSON con LineString por tramo. Snapshot: la ausencia cierra. Sin LLM. '
    '"Sin Datos" NO produce observación (abstención, no estado del camino). '
    'El campo km es la LONGITUD del tramo, no la progresiva: km_desde/km_hasta van NULL. '
    'El histórico (admin/partes) existe pero pide sesión: 401.'
)
ON CONFLICT (clave) DO UPDATE
   SET nombre = EXCLUDED.nombre,
       url_base = EXCLUDED.url_base,
       frecuencia_minutos = EXCLUDED.frecuencia_minutos,
       notas = EXCLUDED.notas;

UPDATE sources
   SET reuso_comercial = 'desconocido',
       redistribucion  = 'desconocido'
 WHERE clave = 'vialidad_santa_cruz_agvp';
