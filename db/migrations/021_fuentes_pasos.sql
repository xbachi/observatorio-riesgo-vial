-- Pasos fronterizos: tres fuentes complementarias sobre el mismo hecho.
--
-- El valor no esta en ninguna de las tres por separado sino en el cruce: un
-- paso que Argentina reporta abierto y Chile reporta con transito restringido
-- es una discordancia que hoy nadie detecta. El 2026-08-15, con datos reales:
-- Pino Hachado figuraba ABIERTO en el listado del Ministerio, Cerrado en la
-- capa de Gendarmeria y "TRANSITO CON RESTRICCION - habilitado solo VEHICULOS
-- PESADOS" del lado chileno.
--
-- Los tres reportes se unen en un solo evento por el nombre canonico del paso
-- (`observations.localidad`), normalizado con ingest/config/pasos_fronterizos.yaml.
-- Ver la regla en core/dedup.py y el detalle en ingest/sources/pasos/FUENTE.md.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base, corredores, frecuencia_minutos, activa, notas)
VALUES
    -- 30 min: es la mas fresca de las tres. Los pasos con parte operativo
    -- (`detalle_consolidado`) se actualizan varias veces por hora.
    ('pasos_ar', 'Pasos internacionales - Ministerio de Seguridad', 'api', 'oficial',
     'https://www.argentina.gob.ar/seguridad/pasosinternacionales',
     ARRAY[]::text[], 30, true,
     'Endpoints internos del mapa Poncho: /listado (155 pasos) y '
     '/detalle_consolidado/{id} (57, siempre los mismos: el {id} se ignora del '
     'lado del servidor). OJO: `listado.id` NO es unico (49 repetidos), la '
     'clave es (origen, id). `detalle_consolidado` cubre solo los pasos de '
     'origen=1 (fluviales del Litoral): NINGUN paso cordillerano tiene demoras '
     'ni marca sub-horaria. Los CERRADO de origen=0 y los estacionales (token '
     '`off` en fecha_schema) no generan evento. `estado_vialidad` es constante '
     'HABILITADA: no se usa. Sin auth, sin LLM.'),

    -- 180 min: la capa viene con dias de atraso, consultarla seguido no aporta.
    ('pasos_gna', 'Pasos fronterizos GNA (portal GIS Min. Seguridad)', 'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/Pasos_Fronterizos_GNA/FeatureServer/1',
     ARRAY[]::text[], 180, true,
     'Capa autenticada (ClienteSiname), 99 pasos con coordenadas. Solo sirve '
     '`estado_actual`: motivo_cierre, cierre_motivo y observaciones vienen '
     'NULL en los 99. FRESCURA MALA: el 2026-08-15 la marca `actualizacion` '
     'mas reciente era del 2026-08-05 (10 dias) y habia 20 registros de '
     '2021-2022. Se guarda `actualizacion` como vigencia_desde para que la '
     'antiguedad quede a la vista. Sin LLM.'),

    -- 60 min: la metadata dice "diario" pero en la practica se mueve seguido.
    ('pasos_cl', 'Pasos fronterizos - Vialidad MOP Chile', 'api', 'oficial',
     'https://rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/Pasos_Fronterizos/MapServer/0',
     ARRAY[]::text[], 60, true,
     'ArcGIS publico (sin auth), 31 pasos. Es la unica fuente que distingue '
     'abierto de abierto-con-restriccion, y la unica que publica estado de '
     'calzada, clima y habilitacion por tipo de vehiculo. Solo se ingiere '
     'ESTADOINFORME=ACTUAL (los HISTORICO traen partes de hasta 25 dias). '
     '`CADENAS` NO se usa como senal: vale "PORTE OBLIGADO DE CADENAS" en 30 '
     'de 31 pasos. `provincia` queda NULL a proposito: REGION es una region '
     'chilena y pisaria a la provincia argentina en el evento. Sin LLM.')
ON CONFLICT (clave) DO NOTHING;
