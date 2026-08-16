-- 055_fuente_smn_acp.sql
--
-- Alta de `smn_acp`: Avisos a muy Corto Plazo (ACP) del SMN.
--
-- ===========================================================================
-- QUE TAPA
-- ===========================================================================
-- Es la unica anticipacion de 1 a 3 HORAS que va a tener el observatorio. El
-- piso de hoy son las alertas del SMN a 24 h (`smn_alertas`), que dicen "va a
-- haber tormentas manana en el NEA". Un ACP dice "esta celda esta sobre esta
-- area y en las proximas horas la tapa". Para una decision de viaje son dos
-- productos distintos, no dos versiones del mismo.
--
-- Capa: `Hosted/SMN_aviso_corto_plazo/FeatureServer/0` del portal GIS del
-- Ministerio de Seguridad, poligonos, 8 campos
-- (`objectid, title, link, descriptio, dc_date, SHAPE__*, globalid`).
--
-- ===========================================================================
-- POR QUE ESA CAPA Y NO OTRA (verificado el 2026-08-16)
-- ===========================================================================
-- Hay CUATRO items en el portal con nombre parecido y solo uno sirve:
--
--   * `SMN_aviso_corto_plazo` (item 15fb30b5…) — **este**. `lastEditDate` del
--     mismo dia (2026-08-16 10:33), 8 campos con datos, el webmap oficial lo
--     trae con `refreshInterval: 5` (minutos) y un popup que muestra
--     `{descriptio}`.
--   * `SMN_Avisos_a_corto_plazo` (item 81f2b332…) — **cascara vacia**. Es un
--     "Feature Service Template" de Collector: sus unicos campos son
--     `objectid, globalid, created_user, created_date, last_edited_user,
--     last_edited_date`. Ni un campo de dato. 0 filas y sin editar desde el
--     2026-04-21. Nunca tuvo avisos.
--   * `SMN Avisos a corto plazo` (item f22c7b97…) y `SMN Aviso a Corto Plazo
--     (PNA)` (item ca1bd403…) — proxies viejos del mismo servicio, de 2022 y
--     2024; los dos responden `error 500: Error invoking service (Error
--     generating token)`.
--
-- Y NO hay via anonima:
--   * la capa sin token responde `{"error":{"code":499,"message":"Token
--     Required"}}`, tanto en `/FeatureServer/0?f=json` como en `/query`. Al
--     reves que `indices_kriging` (fuente `fwi`), que si es anonima.
--   * el origen que el propio item declara es
--     `https://api-test.smn.gob.ar/v1/warning/shortterm`. Contesto **200 con
--     `[]` una sola vez** y despues `401 Unauthorized` en todas las llamadas
--     siguientes (y algun `522` de Cloudflare). El resto de `/v1/*` da 401
--     siempre. No es una via confiable y no se usa.
--
-- ===========================================================================
-- FRECUENCIA: 15 MINUTOS (y por que no 5 ni 60)
-- ===========================================================================
-- El origen refresca cada 5 min, pero no hace falta seguirle el paso:
--   * a 60 min se desperdicia el producto. Un ACP dura 1, 2 o 3 h: con una
--     consulta por hora se lo puede ver cuando le quedan 10 minutos, o no
--     verlo nunca si duro una hora y cayo entre dos consultas.
--   * a 15 min el peor caso agrega 15 min de latencia sobre una ventana de 60
--     a 180 min, y ningun ACP de 1 h se puede perder entero.
--   * a 5 min se triplican los pedidos para ganar 10 minutos sobre un
--     fenomeno cuyo poligono, a la escala de un tramo de ruta, no cambia en
--     ese rato (la tolerancia de dedup del proyecto es +/-15 km).
-- Son 2 GET por corrida (metadata de la capa + query) x 96 corridas = 192
-- pedidos por dia, y el runner dedupea por `contenido_hash`: una corrida sin
-- novedad no escribe ni una fila.
--
-- ===========================================================================
-- NO CREA TABLA
-- ===========================================================================
-- Un ACP es un hecho REPORTADO por una autoridad, asi que va por el pipeline
-- normal (`observations` -> `events`), igual que `shn` y `smn_alertas` y al
-- reves de `ana`, `ina`, `focos_viirs` o `weather_samples`, que son mediciones
-- con tabla propia. La ventana es **`pronosticada`**: el ACP es nowcasting, el
-- fenomeno todavia no paso.
--
-- Tampoco crea indice. El cierre por ausencia consulta
-- `events.clave_estable LIKE 'smn_acp:%'` con `estado = 'activo'`, sobre una
-- tabla de cientos de filas vivas y con `clave_estable` ya UNIQUE por la
-- migracion 038.
--
-- ===========================================================================
-- LA PARTE QUE PODIA ARRUINAR LA FUENTE: LA IDENTIDAD
-- ===========================================================================
-- Con un refresco de 5 minutos, un error de identidad genera cientos de
-- eventos duplicados por dia. La respuesta esta en la doctrina publicada del
-- propio SMN (Nota Tecnica SMN 2022-134, "Caracterizacion de los Avisos
-- meteorologicos a muy Corto Plazo en el Periodo 2014-2021"):
--
--   "El origen de este problema reside en parte en la actual imposibilidad de
--    cancelar un ACP en vigencia y/o de actualizar la forma del mismo."
--
-- El ACP es INMUTABLE. No se re-emite con la ventana extendida, no se corrige
-- y no se cancela. Entonces su identidad es su contenido, y es exactamente la
-- que el SMN usa para desduplicar su propio archivo historico en esa misma
-- Nota Tecnica: "Cuando la fecha, hora y titulo del ACP eran iguales, se
-- eliminaron las filas duplicadas dejando solo una entrada por cada ACP".
--
--   `id_externo   = <emision ISO en ART>|<titulo normalizado>|<centroide 0,1°>`
--   `clave_estable = smn_acp:<id_externo>`
--
-- El centroide redondeado a 0,1 grados (~11 km) es el unico agregado: separa
-- dos ACP simultaneos con el mismo titulo en provincias distintas, y es lo
-- bastante grueso como para no moverse si el ETL reescribe el poligono con
-- otra precision.
--
-- Lo que NO se hizo, y por que: la primera idea era reconstruir la identidad
-- por continuidad geometrica entre corridas (como `shn` reconstruye el hilo
-- del episodio). Habria estado mal. La misma Nota Tecnica describe el
-- solapamiento de un ACP nuevo con el perimetro de otro ya vigente como un
-- problema conocido del producto: dos poligonos que se pisan son DOS avisos
-- distintos, y el matcheo geometrico los habria fusionado en uno.
--
-- ===========================================================================
-- EL FIN DEL AVISO: NO SE PUBLICA
-- ===========================================================================
-- Desde el 17/11/2021 el plazo de validez es "1, 2 o 3 horas a partir del
-- momento de la emision (la eleccion queda a criterio del pronosticador)"
-- (Tabla II de la Nota Tecnica). **Cual de las tres eligio no esta en ningun
-- campo de la capa.** Por eso:
--   * `ocurrido_hasta` queda en NULL. Inventarlo seria inferir horarios.
--   * `vigencia_hasta` (columna deprecada, pero la que usa `marcar_vencidos`
--     como regla 1) se carga con la COTA publicada: emision + 3 h. No es la
--     duracion del aviso, es el maximo que el organismo declara.
--   * el fin real lo da la DESAPARICION del aviso de la capa, que es la unica
--     senal que existe porque el SMN no puede cancelar un ACP. La fuente
--     cierra en `persistir_extra` los eventos activos cuya clave no esta en el
--     snapshot. Es reversible: como la clave se deriva del contenido, si el
--     aviso reaparece se reabre EL MISMO evento (dedup._evento_por_clave_estable).
--
-- ===========================================================================
-- TIPO Y SEVERIDAD SALEN DE LA TABLA OFICIAL DE TITULOS
-- ===========================================================================
-- Tabla A.II de la Nota Tecnica, umbrales textuales del SMN:
--   TORMENTAS FUERTES -> rafagas 60-90 km/h | 20-40 mm en 1 h | granizo 0,1-2 cm
--   TORMENTAS SEVERAS -> rafagas >90 km/h   | >40 mm en 1 h   | granizo >2 cm
--                        | posible formacion de tornados F1 o superior
-- El adjetivo es la escala ("la categoria 'tormenta fuerte' o 'tormenta
-- severa' indica el nivel de intensidad de los fenomenos"): fuertes -> alta,
-- severas -> critica, y sin adjetivo -> NULL (la opcion 14 del SMN es texto
-- libre y ahi el organismo no declara intensidad).
-- El tipo se resuelve por impacto vial: rafagas -> `viento_fuerte`, lluvias
-- intensas -> `agua_sobre_calzada` (el titulo YA afirma el acumulado), el
-- resto -> `otro` con la causa cargada. Mismo criterio que `smn_alertas` y
-- `shn`: el fenomeno mapea a un tipo vial solo cuando la fuente afirma el
-- mecanismo.
--
-- Ver ingest/sources/smn_acp/FUENTE.md.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('smn_acp',
     'SMN - Avisos a muy Corto Plazo (nowcasting 1-3 h)',
     'api', 'oficial',
     'https://gis.minseg.gob.ar/server/rest/services/Hosted/SMN_aviso_corto_plazo/FeatureServer/0',
     '{}', 15, true,
     'UNICA fuente del observatorio con anticipacion de 1 a 3 HORAS (el resto '
     'del clima llega a 24 h o es medicion). Capa autenticada del portal '
     'minseg via ClienteSiname: SIN TOKEN devuelve 499. OJO con tres cosas, '
     'todas verificadas: (1) hay otra capa homonima, SMN_Avisos_a_corto_plazo, '
     'que es una cascara de Collector sin campos de dato y sin trafico: la '
     'buena es SMN_aviso_corto_plazo; (2) el SMN NO puede cancelar ni '
     'actualizar un ACP en vigencia (Nota Tecnica SMN 2022-134), asi que el '
     'aviso es inmutable y su identidad es su contenido: emision + titulo + '
     'centroide. Reconstruir la identidad por continuidad geometrica entre '
     'corridas habria FUSIONADO dos avisos distintos, porque el solapamiento '
     'de poligonos entre ACPs es un problema conocido del producto; (3) la '
     'duracion (1, 2 o 3 h) la elige el pronosticador y no se publica: '
     'ocurrido_hasta queda NULL, vigencia_hasta lleva la cota de 3 h y el fin '
     'real lo da la desaparicion del aviso de la capa. '
     'Ver ingest/sources/smn_acp/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
