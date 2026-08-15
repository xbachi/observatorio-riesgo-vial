-- TomTom pasa de 60 a 180 minutos.
--
-- Motivo: el plan gratuito tiene tope mensual (TOMTOM_TOPE_MENSUAL, 2300 por
-- defecto) y la API rechaza bboxes de mas de 10.000 km2, asi que los 3
-- corredores se consultan con 12 cajas chicas (c1=3, c2=7, c3=2).
-- Con la ventana 05-21 ART, 180 min da 6 ciclos por dia:
--     12 cajas x 6 ciclos x 30 dias = 2.160 llamadas/mes  (<= 2.300)
-- A 60 min serian 12 x 16 x 30 = 5.760 llamadas/mes, muy por encima del tope.
-- Detalle del calculo en ingest/sources/tomtom/MAPEO.md.

UPDATE sources SET frecuencia_minutos = 180 WHERE clave = 'tomtom';
