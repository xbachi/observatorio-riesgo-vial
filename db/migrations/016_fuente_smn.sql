-- Fuente `smn_alertas`: alertas y avisos del SMN publicados en el portal GIS
-- del Ministerio de Seguridad (capa Hosted/Alertas_SMN/FeatureServer/0).
--
-- 30 minutos: la capa mueve `updated` cada pocos minutos, pero el contenido
-- util (los niveles por zona y ventana) cambia con la emision del SMN, que es
-- varias veces por dia. Media hora alcanza y no castiga al portal.
--
-- Es una fuente de CONTEXTO: la alerta es por zona meteorologica, no por ruta.
-- Sus observaciones nunca traen `ruta` ni `km`, asi que nunca se deduplican
-- contra un corte informado por Vialidad. Detalle en ingest/sources/smn/FUENTE.md.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    ('smn_alertas', 'SMN - Alertas y avisos (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SMN/FeatureServer/0',
     ARRAY['c1','c2','c3'], 30, true,
     'Capa autenticada (ClienteSiname). 168 poligonos de zona del SMN. Una '
     'observacion por (zona, fenomeno, ventana) con nivel distinto de 1. '
     'Fenomenos por codigo: 37 Lluvias, 39 Viento, 40 Advertencias, 41 '
     'Tormentas, 42 Nevadas, 47 Viento Zonda (campos max_level<N>_<cod> y '
     'desc<N>_<cod>, N=1..4 segun date1..date4); heatlevel/cold_level para '
     'temperaturas extremas, con escala corrida en uno. Sin ruta ni km: es '
     'contexto meteorologico, no un corte. Sin LLM.')
ON CONFLICT (clave) DO NOTHING;
