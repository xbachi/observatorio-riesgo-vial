-- 051_fuente_shn_y_orsep.sql
--
-- Dos altas de fuente y una sola pregunta detras: **el agua que va a llegar**.
-- Una entra viva y la otra entra apagada, con el motivo escrito.
--
-- ===========================================================================
-- 1. `shn` — Servicio de Hidrografia Naval, avisos de crecida en CAP. VIVA.
-- ===========================================================================
-- Que tapa: la sudestada. El observatorio no tenia NINGUNA senal de que el Rio
-- de la Plata se venia encima de los accesos al AMBA ni de la costa atlantica.
-- `smn_alertas` avisa por viento y lluvia; el nivel del rio empujado por el
-- viento del sudeste es otro fenomeno y lo pronostica otro organismo.
--
-- Y trae algo que ninguna otra fuente nuestra tiene: **cancela sus propias
-- alertas**. Todo lo demas que ingerimos deja de reportar y nosotros lo
-- cerramos por silencio a las 6 h (`marcar_vencidos`, regla 2), que es una
-- estimacion. El SHN emite un CESE explicito. Una alerta cancelada que nos
-- queda viva es un falso positivo que dura horas justo cuando alguien mira el
-- tablero para decidir un viaje.
--
-- Dos endpoints, uno por zona:
--   https://www.hidro.gob.ar/cap/CapRP_xml.asp     (Rio de la Plata)
--   https://www.hidro.gob.ar/cap/CapCosta_xml.asp  (Costa Atlantica Bonaerense)
--
-- 30 min, igual que `smn_alertas`: es una alerta con horas de anticipacion y el
-- CESE hay que verlo pronto, que es la mitad del valor de la fuente. El
-- documento se dedupea por `contenido_hash`, asi que una corrida sin novedad no
-- escribe nada: el costo real de la frecuencia es un GET por zona.
--
-- Sin corredores: la franja costera del Rio de la Plata toca `c3` (accesos
-- AMBA), pero el evento se ubica por el POLIGONO del area, no por ruta ni km, y
-- `_corredores_del_evento` ya resuelve la pertenencia por geometria. Declarar
-- corredores serviria para que el scheduler itere, y esta fuente no itera
-- (`itera_corredores = False`): baja el mismo documento nacional siempre.
--
-- Categoria `oficial`: es el organismo del Estado que emite el aviso de crecida
-- para el Rio de la Plata. No hay segunda opinion sobre esto en el pais.
--
-- NO crea tabla. Es un hecho REPORTADO por una autoridad, no una medicion: va
-- por el pipeline normal (observations -> events), al reves de `ana`, `ina`,
-- `focos_viirs` y `weather_samples`, que son series y tienen tabla propia.
--
-- Tampoco crea indice. La unica consulta nueva es "el ultimo crudo de esta
-- zona" (`sources/shn/fuente.py`, SQL_ULTIMO_CRUDO), que filtra por
-- `source_id` y ordena por `capturado_en DESC`: la sirve el indice que ya
-- existe, `ix_raw_documents_source_fecha`. La fuente escribe 2 crudos por
-- corrida y solo cuando el boletin cambia, asi que el filtro extra por
-- `metadatos->>'zona'` recorre un punado de filas.
--
-- ===========================================================================
-- 2. `orsep` — Organismo Reg. de Seguridad de Presas. APAGADA, sin scraper.
-- ===========================================================================
-- Se da de alta APAGADA por el mismo criterio que `vialidad_santa_fe` y
-- `vialidad_buenos_aires` (ver 010_seed_sources.sql): la fila existe para que
-- el motivo quede en la base y no se vuelva a investigar desde cero, no porque
-- haya algo que correr.
--
-- Verificado el 2026-08-16, todo con UA de navegador:
--   * `orsep.gob.ar` y `www.orsep.gob.ar` resuelven los dos a 186.33.212.105,
--     que es infraestructura compartida de argentina.gob.ar. El certificado que
--     presenta es `CN=*.argentina.gob.ar` (Sectigo, valido), asi que NO valida
--     contra `orsep.gob.ar`: curl corta con exit 60. Ignorando el certificado
--     (`curl -k`), lo que hay detras es **503 Service Unavailable, "No server
--     is available to handle this request"**. O sea: el dominio se apago y se
--     redirigio a la infra del portal, y no quedo backend.
--   * `alerta.`, `datos.` y `sig.orsep.gob.ar` **no tienen registro DNS**.
--   * `https://www.argentina.gob.ar/orsep` responde 200, pero es una landing
--     institucional. Sus propias subpaginas regionales
--     (`/orsep/registro-de-presas-fiscalizadas/regional-{norte,cuyo-centro,
--     comahue,patagonia}`) devuelven **404**: la seccion esta rota, no solo
--     incompleta.
--   * `datos.gob.ar` (CKAN): `package_search?q=orsep` -> `count: 0`.
--     `q=presas` -> 1 dataset, cuatro PDFs de un libro de inventario de la
--     Secretaria de Energia. No hay caudal erogado.
--   * Tableau: el endpoint de busqueda de public.tableau.com devuelve 404 para
--     cualquier consulta y no se encontro ningun workbook publico de ORSEP.
--   * Wayback: 2.618 URLs archivadas de orsep.gob.ar, CERO con `tableau`,
--     `caudal`, `embalse`, `.json`, `.csv` o `api`. El sitio historico era un
--     CMS de noticias y PDFs. **ORSEP nunca publico el dato de operacion por
--     HTTP estructurado**, asi que no es una caida pasajera que haya que
--     esperar: es un dato que no existia en la web.
--
-- Y una correccion al supuesto que motivaba la fuente, que importa mas que la
-- caida: **Salto Grande y Yacyreta NO son presas fiscalizadas por ORSEP**. El
-- registro de presas fiscalizadas lista 31 presas, todas de concesion nacional
-- (Comahue, Cuyo, Norte, Patagonia: El Chocon, Alicura, Piedra del Aguila,
-- Futaleufu, Rio Hondo, Los Reyunos...) y ninguna de las dos binacionales, que
-- dependen de CTM Salto Grande y de la EBY. Es decir que un ORSEP funcionando
-- **tampoco** habria cubierto Concordia ni Posadas, que era el agujero que se
-- queria tapar. Ver ingest/sources/orsep/FUENTE.md.
--
-- No se implementa un scraper contra un 503, y no se deja preparado nada.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('shn',
     'SHN - Avisos de crecida del Rio de la Plata y la costa (CAP)',
     'api', 'oficial',
     'https://www.hidro.gob.ar/cap/',
     '{}', 30, true,
     'Common Alerting Protocol 1.2 sobre dos endpoints (Rio de la Plata y Costa '
     'Atlantica Bonaerense). UNICA fuente del observatorio que cancela sus '
     'propias alertas (CESE): el cese CIERRA el evento y no crea uno nuevo. '
     'OJO con tres cosas del formato, todas verificadas y todas mudas si se '
     'ignoran: (1) el endpoint exige HTTPS y User-Agent de navegador, si no '
     'devuelve 403 con una pagina de WAF; (2) el "no hay avisos vigentes" viene '
     'como un boletin con msgType=Cancel y fecha centinela 1899-12-30, tomarlo '
     'en serio cancelaria el episodio abierto en cada corrida tranquila; (3) el '
     'cap:identifier deriva de cap:sent y CAMBIA en cada boletin, asi que no es '
     'la identidad del episodio. Ver ingest/sources/shn/FUENTE.md.'),

    ('orsep',
     'ORSEP - Erogacion y nivel de embalse de presas fiscalizadas',
     'scraper', 'oficial',
     'https://www.argentina.gob.ar/orsep',
     '{}', 180, false,
     'APAGADA: no hay dato accesible. orsep.gob.ar esta caido (503 detras de un '
     'certificado de *.argentina.gob.ar que no valida) y la seccion del portal '
     'tiene sus subpaginas en 404. No hay dataset en datos.gob.ar ni workbook '
     'en Tableau, y el Wayback muestra que ORSEP nunca publico el dato de '
     'operacion por HTTP estructurado. Ademas Salto Grande y Yacyreta NO son '
     'fiscalizadas por ORSEP (son binacionales), asi que esta fuente tampoco '
     'habria cubierto Concordia ni Posadas. Ver ingest/sources/orsep/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
