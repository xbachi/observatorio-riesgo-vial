-- Fuentes provinciales: Cordoba se activa, Santa Fe y Buenos Aires se
-- desactivan con motivo (ver ingest/sources/provincias/*/FUENTE.md).

UPDATE sources SET
    nombre = 'Córdoba - Policía Caminera (estado de las rutas)',
    activa = true,
    frecuencia_minutos = 120,
    url_base = 'https://www.policiacordoba.gov.ar/caminera/estado-de-las-rutas',
    categoria_confianza = 'oficial',
    motivo_desactivacion = NULL,
    notas = 'POST tipo_busqueda=1&comboRutas=0 (todas las rutas). HTML latin-1 sin '
            'charset declarado y mal formado (el <td> de ESTADO no cierra): se parsea '
            'con selectolax. Devuelve solo rutas con novedad; los paneles en '
            'CIRCULACION NORMAL se descartan. El sitio se actualiza cada 2 h, de ahi '
            'frecuencia_minutos=120. Sin km ni sentido publicados: no se infieren. '
            'Sin LLM (texto corto y estructurado). Es Policia Caminera, no la DPV.'
WHERE clave = 'vialidad_cordoba';

UPDATE sources SET
    activa = false,
    motivo_desactivacion = 'Sin fuente publica utilizable (investigado 2026-08-15). La APSV dejo '
                           'de publicar el parte en santafe.gob.ar despues de 2019: hoy sale solo '
                           'por Facebook (SeguridadVialSantaFe) y X (@redsegvial), y la DPV no '
                           'publica transitabilidad. Reactivar solo si aparece una URL oficial.',
    notas = 'Ver ingest/sources/provincias/santa_fe/FUENTE.md.'
WHERE clave = 'vialidad_santa_fe';

UPDATE sources SET
    activa = false,
    motivo_desactivacion = 'Sin fuente publica utilizable (investigado 2026-08-15). La DVBA no '
                           'publica parte de transitabilidad: su visor GIS es un sistema interno '
                           '(GeoServer :8443 cerrado a internet, API con login) y solo queda un '
                           'listado de noticias de obras. Reactivar solo si publican un parte.',
    notas = 'Ver ingest/sources/provincias/buenos_aires/FUENTE.md.'
WHERE clave = 'vialidad_buenos_aires';
