-- Fuente `rutas_ra`: estado oficial de rutas con geometria de tramo, del portal
-- GIS del Ministerio de Seguridad (capa Hosted/Rutas_RA/FeatureServer/0).
--
-- 30 minutos, igual que vialidad_nacional: es la misma novedad cargada por los
-- distritos de la DNV y las vialidades provinciales, geolocalizada.
--
-- Es la unica fuente que publica la TRAZA del tramo afectado (polilinea), no un
-- punto. Detalle en ingest/sources/rutas_ra/FUENTE.md.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    ('rutas_ra', 'Estado de Rutas RA (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0',
     ARRAY['c1','c2','c3'], 30, true,
     'Capa autenticada (ClienteSiname), 15.731 tramos de los que solo se piden '
     'los que tienen estado cargado (where estado IS NOT NULL). Estados reales: '
     'Corte Total, Corte Parcial, Transitable con precaucion, Intransitable '
     '(mayusculas y acentos inconsistentes: se normalizan). Geometria '
     'LINESTRING/MULTILINESTRING tal cual la publica el portal. km y sentido '
     'solo si el texto de `observaciones` los dice. id_externo = fid (el '
     '`objectid` de esta capa NO es unico). Sin LLM.')
ON CONFLICT (clave) DO NOTHING;
