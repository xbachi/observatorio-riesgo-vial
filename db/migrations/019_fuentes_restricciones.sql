-- Fuentes de restricciones vehiculares anunciadas: `fadeeac` y `dvba`.
--
-- Son el tipo de evento que mas mueve la metrica del proyecto (porcentaje de
-- eventos vistos ANTES de que ocurran): se anuncian con dias de antelacion, asi
-- que casi todas sus observaciones nacen con `vigencia_desde > now()`.
--
-- 720 minutos las dos: son anuncios que cambian poco. FADEEAC reescribe una
-- unica pagina y la DVBA publica una noticia por feriado.
--
-- Reflejo de 010_seed_sources.sql (mismo criterio que 016 y 017): en una base
-- nueva quedan sembradas de una y esta migracion no hace nada.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    ('fadeeac', 'FADEEAC - Restricciones a la circulación', 'scraper', 'gremial',
     'https://www.fadeeac.org.ar/restricciones-a-la-circulacion/',
     ARRAY['c2','c3'], 720, true,
     'API de WordPress (wp/v2/pages?slug=restricciones-a-la-circulacion). Dos tablas '
     'HTML: fecha/horario/sentido y ruta/tramo; se emite una observacion por cada '
     'combinacion (ventana x ruta). El `modified` de WP va DENTRO del contenido '
     'hasheado porque la pagina se sobreescribe sin historial: sin eso, dos versiones '
     'con el mismo cuerpo colapsarian en un unico crudo. Parseo tolerante de meses con '
     'erratas del original ("15 de agsoto"); el año se deriva de `modified` y salta al '
     'siguiente si la fecha quedaria mas de 30 dias en el pasado. Si una fecha no se '
     'entiende, vigencia_desde queda NULL: nunca se inventa. Umbral de toneladas y las '
     '12 excepciones por tipo de carga se guardan en `causa`. Sin LLM. '
     'Ver ingest/sources/fadeeac/FUENTE.md.'),

    ('dvba', 'DVBA - Vialidad Provincia de Buenos Aires (noticias)', 'scraper', 'oficial',
     'https://www.vialidad.gba.gob.ar/noticiadvba.php',
     ARRAY['c2','c3'], 720, true,
     'Emisor OFICIAL de las mismas restricciones que republica `fadeeac`, con fecha de '
     'publicacion propia: permite medir la anticipacion real y, cuando coinciden, el '
     'evento sube a dos fuentes independientes. Indice '
     'indexprincipal.php?p=masnoticiasdvba (20 noticias con fecha, titulo y bajada); se '
     'filtran por palabra (restriccion / transito pesado / circulacion de camiones) y se '
     'baja el detalle solo de esas, con tope DVBA_MAX_NOTICIAS. NO se recorren ids a lo '
     'bruto. HTML iso-8859-1 decodificado explicito. Extraccion con reglas + '
     'claude-sonnet-4-6 usando prompts/extraer_restriccion.md (propio: el prompt general '
     'manda a conflicto_anunciado todo lo futuro y perderiamos restriccion_vehicular), '
     'con presupuesto DVBA_PRESUPUESTO_LLM_USD. '
     'Distinta de `vialidad_buenos_aires`, que sigue inactiva porque la DVBA no publica '
     'parte de transitabilidad. Ver ingest/sources/dvba/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;

-- Que quede explicito en la fuente vieja que no es un duplicado abandonado.
UPDATE sources SET
    notas = 'Ver ingest/sources/provincias/buenos_aires/FUENTE.md. NO confundir con la '
            'fuente `dvba` (019_fuentes_restricciones.sql): aquella ingiere las noticias '
            'de restricciones a la circulacion, que si existen; esta esperaba un parte de '
            'transitabilidad, que la DVBA no publica.'
WHERE clave = 'vialidad_buenos_aires';
