-- Fuente `ruta0`: estado de tramos viales con traza, de un sitio privado.
--
-- POR QUE SE INTEGRA
-- ------------------
-- El motor de probabilidad implementa corroboracion entre fuentes
-- independientes y hoy da cero en todo el pais sobre la calzada: de los
-- eventos con dos o mas fuentes, la corroboracion vive practicamente toda en
-- pasos fronterizos. El motivo es que el observatorio tiene UN SOLO OJO por
-- fenomeno: sabe lo que se pronostica (SMN, Open-Meteo) pero casi no tiene
-- fuentes que reporten lo que efectivamente paso sobre el pavimento.
-- `ruta0` es la unica fuente disponible que publica estado vial con
-- granularidad de tramo Y con traza.
--
-- POR QUE `medio` Y NO `oficial`
-- ------------------------------
-- Las categorias existentes son oficial 0,70 / tomtom 0,60 / gremial 0,50 /
-- medio 0,40 (`ingest/config/confianza.yaml`). `ruta0` es:
--   * privada: no tiene potestad sobre ninguna ruta ni responsabilidad por lo
--     que publica, asi que `oficial` esta descartado de entrada;
--   * un INTERMEDIARIO que republica: su propia pagina declara "Datos de
--     Vialidad Nacional + reportes de viajeros", pero no dice, dato por dato,
--     de que parte salio cada tramo mas alla de una etiqueta gruesa;
--   * no instrumentada: `tomtom` mide con flota y publica su propia
--     probabilidad de ocurrencia; aca no hay nada de eso;
--   * sin el vinculo con un emisor identificable que justifica `gremial`:
--     FADEEAC republica a la DVBA, con nombre y apellido del emisor, y
--     responde ante sus asociados. `ruta0` no responde ante nadie.
-- Lo que queda es exactamente lo que describe `medio`: un publicador privado
-- que reproduce material de terceros y produce material propio de calidad
-- desigual. 0,40 de base, y con la penalidad de desactualizacion (-0,20 pasadas
-- 24 h) la mayoria de sus reportes queda cerca de 0,20, que es lo que valen.
-- Si algun dia se agrega una categoria `comunidad` para contenido generado por
-- usuarios, tiene que quedar POR DEBAJO de `medio`, no por encima.
--
-- QUE NO SE HACE (a proposito)
-- ----------------------------
-- 1. NO se agrega a `cierre_confirmado.autoridades_viales`
--    (`ingest/config/reglas_probabilidad.yaml`). El atajo a CRITICAL sin pasar
--    por el modelo esta reservado a quien tiene la potestad de cerrar la ruta.
--    `ruta0` no la tiene. Hay un test que lo verifica
--    (`ingest/tests/test_ruta0.py::test_ruta0_no_es_autoridad_vial`).
-- 2. NO ingiere los pasos fronterizos como observaciones, aunque los baja.
--    `pasos_ar`, `pasos_gna` y `pasos_cl` ya los cubren y ruta0 los republica:
--    contarla como una cuarta voz sobre lo unico que YA esta corroborado seria
--    inflar la confianza sin agregar informacion.
-- 3. NO ingiere el panel "Alertas Vialidad Nacional" que republica. Ese parte
--    ya lo bajamos nosotros con la fuente `vialidad_nacional`. Se guarda en los
--    metadatos del crudo para poder contrastar las dos lecturas.
--
-- 180 minutos: es un servicio de terceros sin contrato y son 3 llamadas HTTP
-- por corrida (pagina + near_geo + pasos), o sea 24 llamadas por dia. Ademas no
-- tiene sentido pedir mas seguido: la propia pagina declara su ultima
-- actualizacion en horas y buena parte de sus reportes tienen dias.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('ruta0', 'Ruta0.com - Estado de rutas (sitio privado)', 'scraper', 'medio',
     'https://www.ruta0.com/estado-de-rutas/',
     ARRAY['c1','c2','c3'], 180, true,
     'Sitio privado, sin API ni contrato. El estado sale de bloques `capas[...]` '
     'inline en el HTML y las trazas del endpoint AJAX interno `ajax=near_geo`. '
     'EL COLOR DE LA POLILINEA ES EL TIPO DE EVENTO: por eso la fuente tiene un '
     'monitor de esquema duro que falla la corrida ante un cambio de forma o de '
     'semantica (`sources/ruta0/contrato.py`), en vez de degradar en silencio. '
     'Republica a Vialidad Nacional y a las autoridades de pasos, que ya '
     'ingerimos por separado: esa parte se baja pero NO genera observaciones, '
     'para no fabricar corroboracion. Lo que si aporta es el reporte de '
     'viajeros, que es la unica evidencia de calzada observada e independiente '
     'que tiene el observatorio. Ver ingest/sources/ruta0/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
