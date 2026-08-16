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
     'Ver ingest/sources/inundacion/FUENTE.md y docs/glofas.md.'),

    -- Unica fuente de visibilidad OBSERVADA de Argentina: 121 estaciones de
    -- superficie del SMN, cadencia horaria, sin credencial. Escribe en
    -- weather_samples (fuente = smn-tiepre, es_pronostico = false): no genera
    -- observations ni events. Sin corredores: es nacional.
    -- EL ARCHIVO SE BORRA AL DIA SIGUIENTE Y NO HAY BACKFILL.
    -- Reflejo de 042_tiepre.sql: en una base nueva queda sembrada de una y la
    -- migracion 042 no hace nada.
    ('tiepre', 'SMN - Estado del tiempo horario (121 estaciones)', 'api', 'oficial',
     'https://ssl.smn.gob.ar/dpd/descarga_opendata.php?file=observaciones/tiepre<YYYYMMDD>.txt',
     '{}', 60, true,
     'Unica fuente de visibilidad OBSERVADA del pais. El campo "estado del tiempo" '
     'trae niebla/neblina/humo/polvo en suspension: el mecanismo por el que un foco '
     'de calor o una tormenta cortan una ruta. Ver ingest/sources/tiepre/FUENTE.md.'),

    -- UNICA fuente del pais que publica el UMBRAL OFICIAL junto al dato de
    -- nivel de rio (nivel_alerta, nivel_evacuacion, nivel_aguas_bajas,
    -- cero_ign). Con eso la senal de crecida deja de ser relativa ("subio")
    -- y pasa a ser absoluta ("esta por encima del umbral oficial de Parana").
    -- Escribe en niveles_rio con pais = AR y carga = vivo: no genera
    -- observations ni events. Sin corredores (RN12/RN11/RN14/RN9 no son
    -- c1/c2/c3) y 180 min porque las 92 series entran en UNA sola llamada.
    -- Reflejo de 047_estaciones_hidro.sql: en una base nueva queda sembrada de
    -- una y la migracion 047 no hace nada.
    ('ina', 'INA Argentina - Alerta hidrologico a5 (nivel de rio + umbral oficial)',
     'api', 'oficial',
     'https://alerta.ina.gob.ar/a5',
     '{}', 180, true,
     'UNICA fuente del pais que publica el umbral oficial junto al dato. El '
     'catalogo se sincroniza con `cli.py ina catalogo` y la serie historica con '
     '`cli.py ina cargar`. Sin credencial. Ver ingest/sources/ina/FUENTE.md.'),

    -- MISMO organismo que `ina`, otro endpoint: la capa WFS de GeoServer
    -- devuelve 360 estaciones en UN GET anonimo. Fuente aparte y no variante de
    -- `ina` porque son dos contratos con dos costos, y si uno se cae hay que
    -- poder ver cual en `ingestion_runs`.
    -- OJO con el reflejo de "360 > 92": en UMBRAL OFICIAL, que es lo unico que
    -- esta fuente aporta, la capa es un SUBCONJUNTO de la API a5 (89 contra 96).
    -- Lo que agrega son 275 estaciones SIN umbral, senal relativa como `ana`,
    -- que triplican la cobertura vial (761 -> 2.978 tramos de red_vial a 15 km).
    -- Reflejo de 063_ina_wfs.sql: en una base nueva queda sembrada de una y la
    -- migracion 063 no hace nada.
    ('ina_wfs',
     'INA Argentina - Capa WFS de alturas (360 estaciones + serie de 7 dias)',
     'api', 'oficial',
     'https://alerta.ina.gob.ar/geoserver/public2/ows',
     '{}', 180, true,
     'Escribe en niveles_rio (mediciones, no eventos): no genera observations '
     'ni events. En vivo pide la capa SIN `timeseries` (189 kB contra 1,5 MB); '
     'el catalogo y el backfill de 7 dias van por '
     '`uv run python -m sources.ina.wfs sincronizar`. NO reemplaza a `ina`: se '
     'une. Sin credencial. Ver ingest/sources/ina/FUENTE.md.'),

    -- Sitio PRIVADO (no oficial): categoria `medio`, ver la justificacion en
    -- 049_fuente_ruta0.sql. Unica fuente disponible con estado vial por tramo
    -- Y traza; es el segundo ojo sobre la calzada que al observatorio le falta.
    -- Reflejo de 049_fuente_ruta0.sql: en una base nueva queda sembrada de una
    -- y la migracion 049 no hace nada.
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
     'para no fabricar corroboracion. Ver ingest/sources/ruta0/FUENTE.md.'),

    -- FUEGO. El 76 % de lo que el Estado registra como emergencia son
    -- incendios (4.947 de 6.492 eventos del SINAME) y el observatorio no tenia
    -- ninguna señal de fuego. Son DOS fuentes porque son dos clases de dato
    -- distintas; ver la justificacion larga en 050_snmf_incendios_y_focos.sql.
    -- Reflejo de 050: en una base nueva quedan sembradas de una y la migracion
    -- 050 no hace nada.
    ('snmf',
     'SNMF - Incendios reportados (formulario de eventos SINAME)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0',
     '{}', 360, true,
     'Incendios cargados por el sistema federal de manejo del fuego en el '
     'portal del Ministerio de Seguridad (mismo host y mismas credenciales que '
     'rutas_ra). Entra como tipo_evento = otro con causa = el subtipo '
     'publicado: sabemos que hubo fuego, no que efecto tuvo sobre la calzada. '
     'OJO: la capa `eventos_siname`, que es la que se suele encontrar primero, '
     'esta CONGELADA (ultima alta 2025-09-18); la viva es esta. '
     'Ver ingest/sources/snmf/FUENTE.md.'),

    ('focos_viirs',
     'VIIRS - Focos de calor (NASA FIRMS via ArcGIS publico)',
     'api', 'oficial',
     'https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0',
     '{}', 180, true,
     'Sin credencial. Escribe en focos_calor: NO genera observations ni events. '
     'Un foco es una medicion, no un hecho reportado, y no emite evento hasta '
     'que la visibilidad observada (tiepre) lo confirme. Solo se guardan los '
     'focos cercanos a red_vial (radio en ingest/config/focos_calor.yaml): sin '
     'ese filtro el 83 % de lo que cae en el bbox de Argentina es monte a mas '
     'de 20 km de cualquier ruta. Ver ingest/sources/snmf/FUENTE.md.'),

    -- AGUA QUE VIENE. Dos altas con la misma motivacion y distinto destino;
    -- la justificacion larga de las dos esta en 051_fuente_shn_y_orsep.sql.
    -- Reflejo de 051: en una base nueva quedan sembradas de una y la migracion
    -- 051 no hace nada.
    --
    -- `shn` es la UNICA fuente del observatorio que cancela sus propias
    -- alertas. Todo lo demas se cierra por silencio a las 6 h, que es una
    -- estimacion nuestra; el SHN emite un CESE explicito y ese cese CIERRA el
    -- evento (no crea uno nuevo). Tapa la sudestada, que hoy no tiene ninguna
    -- senal: `smn_alertas` avisa por viento y lluvia, no por nivel del rio.
    ('shn',
     'SHN - Avisos de crecida del Rio de la Plata y la costa (CAP)',
     'api', 'oficial',
     'https://www.hidro.gob.ar/cap/',
     '{}', 30, true,
     'Common Alerting Protocol 1.2 sobre dos endpoints (Rio de la Plata y Costa '
     'Atlantica Bonaerense). Tres trampas del formato, todas verificadas y todas '
     'MUDAS si se ignoran: (1) exige HTTPS y User-Agent de navegador, si no '
     'devuelve 403 con una pagina de WAF (por esto se lo dio por caido antes); '
     '(2) el "no hay avisos vigentes" viene como msgType=Cancel con fecha '
     'centinela 1899-12-30, y tomarlo en serio cancelaria el episodio abierto en '
     'cada corrida tranquila; (3) el cap:identifier deriva de cap:sent y CAMBIA '
     'en cada boletin, asi que no es la identidad del episodio. '
     'Ver ingest/sources/shn/FUENTE.md.'),

    -- FUEGO, TERCER ROL. `snmf` (arriba) es el `reporte` y `focos_viirs` la
    -- `observacion`; esto es el `pronostico`, y con el el fenomeno `fuego`
    -- queda siendo el primero del observatorio con los tres roles de la v3
    -- cubiertos por fuentes independientes. Reflejo de 052: en una base nueva
    -- queda sembrada de una y la migracion 052 no hace nada.
    ('fwi',
     'SNMF - Indice de peligro de incendio (FWI, capa indices_kriging)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/indices_kriging/FeatureServer/0',
     '{}', 720, true,
     'SIN TOKEN: es la unica capa del portal minseg que contesta anonima, y por '
     'eso no se cae si se cae la credencial institucional. 360 filas exactas '
     '(90 estaciones x hoy + 3 dias de pronostico). Escribe en '
     'indices_peligro_fuego: NO genera observations ni events, un indice de '
     'peligro es una condicion y no un hecho reportado. La clase 1..5 la '
     'publica el organismo y se usa tal cual; los cortes son POR ESTACION. '
     'OJO: 12 estaciones patagonicas publican clases que sus propios umbrales '
     'no reproducen (NEUQUEN AERO, clase 5 con FWI 2,56) y quedan marcadas con '
     'indice_reproducible = false. NO confundir con la capa indices_estaciones, '
     'que es el mismo indice con 1.100.091 filas de archivo. '
     'Ver ingest/sources/fwi/FUENTE.md.'),

    -- ANTICIPACION DE 1 A 3 HORAS. Es el unico producto de ese plazo que
    -- ingerimos: el resto del clima llega a 24 h (`smn_alertas`) o es medicion.
    -- La justificacion larga esta en 055_fuente_smn_acp.sql. Reflejo de 055: en
    -- una base nueva queda sembrada de una y la migracion 055 no hace nada.
    ('smn_acp',
     'SMN - Avisos a muy Corto Plazo (nowcasting 1-3 h)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer/0',
     '{}', 15, true,
     'Capa autenticada del portal minseg via ClienteSiname (sin token: 499). '
     'Tres cosas verificadas que hay que saber: (1) hay una capa homonima, '
     'SMN_Avisos_a_corto_plazo, que es una cascara de Collector sin campos de '
     'dato: la buena es SMN_aviso_corto_plazo; (2) el SMN NO puede cancelar ni '
     'actualizar un ACP en vigencia (Nota Tecnica SMN 2022-134), asi que el '
     'aviso es inmutable y su identidad es su contenido (emision + titulo + '
     'centroide) y NO la continuidad geometrica entre corridas, que habria '
     'fusionado avisos distintos; (3) la duracion (1, 2 o 3 h) la elige el '
     'pronosticador y no se publica: ocurrido_hasta queda NULL y el fin real lo '
     'da la desaparicion del aviso de la capa. '
     'Ver ingest/sources/smn_acp/FUENTE.md.'),

    -- Inactiva por falta de fuente publica, igual que las dos vialidades
    -- provinciales de mas arriba: la fila existe para que el motivo quede en la
    -- base. orsep.gob.ar responde 503 y el dato de erogacion nunca se publico
    -- por HTTP. Ver 051_fuente_shn_y_orsep.sql y ingest/sources/orsep/FUENTE.md.
    ('orsep',
     'ORSEP - Erogacion y nivel de embalse de presas fiscalizadas',
     'scraper', 'oficial',
     'https://www.argentina.gob.ar/orsep',
     '{}', 180, false,
     'APAGADA: no hay dato accesible. Ver ingest/sources/orsep/FUENTE.md.'),

    -- LA CONDICION ANTECEDENTE. El SMN define su criterio de alerta con tres
    -- parametros y el tercero se llama "factor adverso": una situacion no
    -- necesariamente meteorologica que aumenta el impacto. El primer ejemplo
    -- que cita el organismo es SUELO SATURADO, y hasta esta fuente el motor no
    -- tenia ninguna nocion de eso: 60 mm sobre suelo seco (que se absorben) y
    -- 60 mm sobre suelo saturado (que corren por arriba) entraban iguales.
    -- Reflejo de 064: en una base nueva queda sembrada de una y la migracion
    -- 064 no hace nada.
    ('conae',
     'CONAE - Condicion antecedente del suelo (estatus hidrico, geoservicios WMS)',
     'api', 'oficial',
     'https://geoservicios2.conae.gov.ar/geoserver/wms',
     '{}', 1440, true,
     'MEDICION, no hecho reportado: escribe en condicion_antecedente y NO genera '
     'observations ni events. Se usa como MODULADOR de las señales de lluvia y '
     'crecida, nunca como disparador propio: el suelo mojado no corta una ruta. '
     'Cuatro cosas verificadas: (1) WCS esta DESHABILITADO y WFS no expone '
     'ningun featureType, asi que NO hay via de datos masiva y el unico acceso '
     'al valor del pixel es GetFeatureInfo punto a punto; (2) GetMap con '
     'format=image/geotiff devuelve la imagen YA COLOREADA con el SLD (8 bits, '
     'paleta RGB), no los valores; (3) el endpoint GLOBAL /geoserver/wms cruza '
     'workspaces en una sola llamada con query_layers=a,b,c y feature_count>1, '
     'y eso baja el costo a 1 llamada por celda; (4) los sufijos _1.._7 son una '
     'ventana movil que ROTA a diario y se desincroniza entre capas (el '
     '2026-08-16 CNDINAMICO_1 apuntaba a 2025-05-25), asi que la capa se '
     'resuelve SIEMPRE por GetCapabilities y nunca por sufijo. Cobertura sobre '
     'las 2.145 celdas de celdas_clima: API diario 100 %, agua en superficie '
     '100 % (salvo al sur de -50), humedad de suelo SAOCOM 47 % por bbox y '
     '~28 % efectivo. Ver ingest/sources/conae/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
