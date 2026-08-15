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

    ('vialidad_santa_fe', 'Vialidad Provincial Santa Fe', 'scraper', 'oficial',
     NULL, ARRAY['c1','c2'], 60, false,
     'Inactiva hasta implementar el scraper.'),

    ('vialidad_cordoba', 'Vialidad Provincial Cordoba', 'scraper', 'oficial',
     NULL, ARRAY['c1'], 60, false,
     'Inactiva hasta implementar el scraper.'),

    ('vialidad_buenos_aires', 'Vialidad Provincial Buenos Aires', 'scraper', 'oficial',
     NULL, ARRAY['c2','c3'], 60, false,
     'Inactiva hasta implementar el scraper.'),

    ('medios', 'Medios (RSS)', 'rss', 'medio',
     NULL, ARRAY['c1','c2','c3'], 30, true,
     'Feeds definidos en ingest/config/medios.yaml. Filtro -> Haiku -> Sonnet.'),

    ('clima', 'Open-Meteo', 'api', 'oficial',
     'https://api.open-meteo.com/v1/forecast',
     ARRAY['c1','c2','c3'], 180, true,
     'Puntos de muestreo cada ~50 km sobre la traza del corredor.')
ON CONFLICT (clave) DO NOTHING;
