-- Seed de fuentes. Los corredores se cargan con `uv run cli.py corredores sync`
-- desde ingest/config/corredores.yaml (fuente de verdad editable).

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    ('tomtom', 'TomTom Traffic Incidents', 'api', 'tomtom',
     'https://api.tomtom.com/traffic/services/5/incidentDetails',
     -- 180 min: 12 cajas x 6 ciclos (ventana 05-21 ART) x 30 dias = 2.160/mes,
     -- por debajo del tope. Ver 011_tomtom_frecuencia.sql y tomtom/MAPEO.md.
     ARRAY['c1','c2','c3'], 180, true,
     'Consulta por tomtom_bboxes del corredor. Ventana 05-21 ART y tope mensual.'),

    ('vialidad_nacional', 'Vialidad Nacional', 'scraper', 'oficial',
     'https://www.argentina.gob.ar/vialidad-nacional',
     ARRAY['c1','c2','c3'], 30, true,
     'HTML/PDF crudo, reglas + LLM.'),

    -- Inactivas por falta de fuente publica; el motivo se carga en 012.
    ('vialidad_santa_fe', 'Vialidad Provincial Santa Fe', 'scraper', 'oficial',
     NULL, ARRAY['c1','c2'], 60, false,
     'Ver ingest/sources/provincias/santa_fe/FUENTE.md.'),

    -- 120 min: el sitio declara que actualiza el parte cada 2 horas.
    ('vialidad_cordoba', 'Córdoba - Policía Caminera (estado de las rutas)', 'scraper', 'oficial',
     'https://www.policiacordoba.gov.ar/caminera/estado-de-las-rutas',
     ARRAY['c1'], 120, true,
     'POST tipo_busqueda=1&comboRutas=0, HTML latin-1, solo rutas con novedad. Sin LLM.'),

    ('vialidad_buenos_aires', 'Vialidad Provincial Buenos Aires', 'scraper', 'oficial',
     NULL, ARRAY['c2','c3'], 60, false,
     'Ver ingest/sources/provincias/buenos_aires/FUENTE.md.'),

    ('medios', 'Medios (RSS)', 'rss', 'medio',
     NULL, ARRAY['c1','c2','c3'], 30, true,
     'Feeds definidos en ingest/config/medios.yaml. Filtro -> Haiku -> Sonnet.'),

    ('clima', 'Open-Meteo', 'api', 'oficial',
     'https://api.open-meteo.com/v1/forecast',
     ARRAY['c1','c2','c3'], 180, true,
     'Puntos de muestreo cada ~50 km sobre la traza del corredor.'),

    -- Portal GIS del Ministerio de Seguridad (SINAME), capas autenticadas.
    -- Reflejo de 016_fuente_smn.sql y 017_fuente_rutas_ra.sql: en una base
    -- nueva quedan sembradas de una y las migraciones no hacen nada.
    ('smn_alertas', 'SMN - Alertas y avisos (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SMN/FeatureServer/0',
     ARRAY['c1','c2','c3'], 30, true,
     'Alerta por zona meteorologica, no por ruta. Ver ingest/sources/smn/FUENTE.md.'),

    ('rutas_ra', 'Estado de Rutas RA (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0',
     ARRAY['c1','c2','c3'], 30, true,
     'Estado de rutas con traza del tramo. Ver ingest/sources/rutas_ra/FUENTE.md.'),

    -- Restricciones vehiculares anunciadas con dias de antelacion: el tipo de
    -- evento que mas mueve la metrica de anticipacion. 720 min, cambian poco.
    -- Reflejo de 019_fuentes_restricciones.sql.
    ('fadeeac', 'FADEEAC - Restricciones a la circulación', 'scraper', 'gremial',
     'https://www.fadeeac.org.ar/restricciones-a-la-circulacion/',
     ARRAY['c2','c3'], 720, true,
     'API de WordPress; dos tablas (ventana horaria x ruta). El `modified` va dentro '
     'del contenido hasheado: la pagina se sobreescribe sin historial. Sin LLM. '
     'Ver ingest/sources/fadeeac/FUENTE.md.'),

    ('dvba', 'DVBA - Vialidad Provincia de Buenos Aires (noticias)', 'scraper', 'oficial',
     'https://www.vialidad.gba.gob.ar/noticiadvba.php',
     ARRAY['c2','c3'], 720, true,
     'Emisor oficial de las restricciones que republica `fadeeac`. Indice de noticias '
     'filtrado por palabra + reglas y Sonnet con presupuesto en USD. Distinta de '
     '`vialidad_buenos_aires`. Ver ingest/sources/dvba/FUENTE.md.'),

    -- Telemetria de nivel de rio aguas arriba (Brasil). Anticipa DIAS, no horas.
    -- Sin corredores: las rutas que cubre (RN11, RN12, RN14) no son c1/c2/c3.
    -- Reflejo de 026_niveles_rio.sql: en una base nueva queda sembrada de una y
    -- la migracion 026 no hace nada.
    ('ana', 'ANA Brasil - Telemetria hidrologica (nivel de rio)', 'api', 'oficial',
     'https://telemetriaws1.ana.gov.br/ServiceANA.asmx',
     '{}', 60, true,
     'Estaciones aguas arriba en Brasil. Escribe en niveles_rio (mediciones, no '
     'eventos): no genera observations ni events. Servicio legacy con baja '
     'anunciada. Ver ingest/sources/ana/FUENTE.md.'),

    -- Pronostico de caudal a 15 dias sobre los cruces de rio de las rutas
    -- argentinas. Complementa a `ana` (que mide aguas arriba, en Brasil).
    -- Sin corredores por el mismo motivo; 720 min porque GloFAS corre 1 vez/dia
    -- y los 10 puntos entran en una sola llamada multi-punto.
    -- Reflejo de 027_pronostico_caudal.sql: en una base nueva queda sembrada de
    -- una y la migracion 027 no hace nada.
    ('inundacion', 'Open-Meteo Flood - Pronóstico de caudal (GloFAS v4)', 'api', 'oficial',
     'https://flood-api.open-meteo.com/v1/flood',
     '{}', 720, true,
     'Los 10 puntos calibrados en una llamada. Escribe en pronostico_caudal '
     '(pronosticos, no eventos): no genera observations ni events. Coordenadas '
     'calibradas a mano por la trampa de la grilla de 0,05 grados. '
     'Ver ingest/sources/inundacion/FUENTE.md y docs/glofas.md.')
ON CONFLICT (clave) DO NOTHING;
