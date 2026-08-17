-- 080_fuente_smn_cap.sql
--
-- Alta de `smn_cap`: feeds CAP públicos del SMN (ssl.smn.gob.ar), sin token.
--
-- ===========================================================================
-- POR QUÉ ESTA FUENTE, QUE NO ES LA RAZÓN OBVIA
-- ===========================================================================
-- El observatorio ya tiene el SMN por dos caminos (`smn_alertas`, 168 zonas
-- con niveles a 4 días; `smn_acp`, avisos de nowcasting), así que esta fuente
-- NO agrega información nueva: agrega RESILIENCIA. Hoy `smn_alertas`,
-- `smn_acp`, `rutas_ra`, `pasos_ar`, `pasos_gna`, `dnv_obras` (WFS, no auth) y
-- la carga de `red_vial`/`mojones_km` cuelgan de UN par de credenciales
-- (`ClienteSiname`, `sources/siname/cliente.py`) contra el portal GIS del
-- Ministerio de Seguridad. Si esa credencial se revoca o el portal cae, se
-- pierde TODO el SMN de una vez. Los feeds CAP de `ssl.smn.gob.ar` no piden
-- token: son el único camino a los avisos del SMN que no depende de esa
-- credencial, y por eso justifican existir aunque el contenido se solape.
--
-- ===========================================================================
-- LOS FEEDS (verificados en vivo el 2026-08-17, sin credencial; 2 ingeridos)
-- ===========================================================================
--   rss_alertaCAP_nuevo_2026.xml        -- INGERIDO. Alertas/avisos 24 h+, CAP
--   CAP/avisocortoplazo/rss_acpCAP.xml  -- INGERIDO. Avisos a corto plazo, CAP
--   avisocorto_GeoRSS.xml               -- NO ingerido: espejo GeoRSS del
--                                           anterior, sin envoltorio CAP y con
--                                           una fecha que no coincide con la
--                                           del CAP equivalente (medido sobre
--                                           un aviso real: 3 h de diferencia
--                                           entre `dc:date` y `sent`). Cero
--                                           cobertura nueva por un parser
--                                           entero; ver FUENTE.md.
--
-- El primero lista N items por corrida (58 medidos en frío) y cada uno apunta
-- a un documento CAP propio (segundo salto HTTP); el segundo es el mismo tipo
-- de índice para avisos a muy corto plazo y, sin avisos vigentes, es un
-- centinela sin CAP real detrás (`<link>https://www.smn.gob.ar/rss</link>`,
-- no un XML bajo `/feeds/CAP/`) — con un aviso vigente, en cambio, el link SÍ
-- apunta a un CAP real bajo `/feeds/CAP/avisocortoplazo/`, verificado con un
-- aviso real (tormentas fuertes, Entre Ríos) capturado en la misma sesión.
-- Ver `ingest/sources/smn_cap/FUENTE.md` para el detalle completo.
--
-- FRAGILIDAD ANOTADA: la URL del primer feed lleva el año adentro
-- (`_nuevo_2026`). No hay evidencia de una forma sin año; el 1° de enero se
-- puede romper si el SMN no publica antes la URL de 2027. Ver FUENTE.md.
--
-- ===========================================================================
-- LA DECISIÓN DE `linaje_raiz` (migración 067)
-- ===========================================================================
-- `smn_alertas` y `smn_cap` son el MISMO organismo describiendo el mismo tipo
-- de aviso (ventanas de horas a un día, con severidad Moderate/Severe/Extreme
-- del lado CAP y Amarillo/Naranja/Rojo del lado del portal GIS): no son dos
-- testigos independientes, son el mismo juicio meteorológico servido por dos
-- canales. Por eso `smn_cap.linaje_raiz = 'smn_alertas'`: si algún día un
-- evento llegara a tener observaciones de las dos fuentes sobre el mismo
-- tramo, `core/confianza.calcular_confianza` (vía
-- `core/dedup.confianza_de_filas`, que agrupa por `linaje_raiz`) las cuenta
-- como UN testigo y no suma `bonus_fuente_extra` por eco.
--
-- OJO — esto es una aproximación, documentada como tal: uno de los dos feeds
-- ingeridos (`rss_acpCAP.xml`) es estructuralmente el mismo producto que
-- `smn_acp` (avisos a muy corto plazo), no el de `smn_alertas`. `linaje_raiz`
-- vive en `sources`, una fila por FUENTE, no por observación, y las
-- observaciones de ese feed van a heredar igual `linaje_raiz = 'smn_alertas'`
-- en vez de `'smn_acp'`, que sería lo correcto. Medido contra un solo aviso
-- real (Entre Ríos, 2026-08-17): no hay volumen todavía para justificar
-- partir el linaje por feed. Queda anotado en FUENTE.md como fragilidad a
-- revisar con más muestra.
--
-- Precedente explícito que esto NO contradice: la migración 067 decidió NO
-- linkear `smn_alertas` con `smn_acp` porque son productos distintos del mismo
-- organismo (24 h vs. nowcasting). Acá el criterio es otro: `smn_cap` no es un
-- producto nuevo, es un CANAL alternativo del mismo producto de 24 h que ya
-- publica `smn_alertas`. Mismo organismo + mismo producto = un testigo. Mismo
-- organismo + productos distintos = testigos separados (eso sigue intacto).
--
-- ===========================================================================
-- LA PARTE QUE PODÍA ARRUINAR LA FUENTE: 59 REQUESTS POR CORRIDA
-- ===========================================================================
-- El feed grande lista 58 items y cada uno exige un segundo GET al CAP. Bajar
-- los 58 en cada corrida (más los que ya se bajaron en la corrida anterior,
-- porque el feed republica el estado vigente completo) sería el patrón que
-- este proyecto ya evitó en `smn_acp` y `medios`. Acá se resuelve leyendo
-- `raw_documents.url` (ya persistido por toda corrida real) antes de bajar
-- nada: la URL de cada documento CAP es estable y única por alerta (el propio
-- SMN la genera con timestamp a nivel de segundo + evento + región), así que
-- una URL ya vista en los últimos días no se vuelve a pedir. No hace falta
-- tabla nueva ni estado propio: `raw_documents` ya es la fuente de verdad de
-- "qué bajamos" y tiene el índice `(source_id, capturado_en DESC)` de la
-- migración 006 para que la consulta sea barata. Medido en régimen: con nada
-- nuevo en el feed, la corrida hace 2 GET (los dos índices ingeridos) y 0 al CAP.
--
-- ===========================================================================
-- NO CREA TABLA NI HOOK DE CIERRE
-- ===========================================================================
-- Es un hecho REPORTADO (pipeline normal `observations` -> `events`), como
-- `smn_alertas`, `smn_acp` y `shn`. A diferencia de esas dos, esta fuente NO
-- mantiene un snapshot de "todo lo vigente" que permita cerrar por ausencia
-- (`persistir_extra`): cada documento CAP es autocontenido y su identidad es
-- su propia URL, así que un aviso que ya no aparece en el feed simplemente
-- deja de generar observaciones nuevas y el evento vence por las reglas
-- generales (`vigencia_hasta` / silencio). Tampoco resuelve `msgType=Cancel`
-- contra el evento que abrió el aviso original (necesitaría seguir
-- `<references>` hasta la clave estable del CAP cancelado); un Cancel
-- simplemente no genera observación nueva. Las dos limitaciones están
-- documentadas en FUENTE.md.
--
-- ===========================================================================
-- SEVERIDAD: LA ESCALA DE CAP YA ES CASI LA NUESTRA
-- ===========================================================================
-- CAP 1.2 define `severity` en 5 valores con semántica publicada (amenaza a
-- vida/propiedad): Extreme > Severe > Moderate > Minor > Unknown. Nuestro
-- enum `severidad` (db/migrations/002_enums.sql) es baja|media|alta|critica,
-- un ordinal de 4 niveles + ausencia. El mapeo es la identidad ordinal directa
-- (Extreme->critica, Severe->alta, Moderate->media, Minor->baja,
-- Unknown->NULL) y no la tabla de la app vieja (BLOCKING/ATTENTION/WARNING/
-- INFO), que es una escala de IMPACTO EN LA CIRCULACIÓN y no de severidad
-- meteorológica: no hay isomorfismo honesto entre esa escala y la nuestra, y
-- forzarlo sería inventar una lectura vial que CAP no afirma. Medido hoy sobre
-- 58 alertas reales: 55 Moderate / 3 Severe (0 Extreme, 0 Minor, 0 Unknown).
--
-- Ver `ingest/sources/smn_cap/FUENTE.md` para el resto del relevamiento
-- (estructura del CAP real, `identifier` no es 1:1 con "una alerta",
-- `areaDesc` vacío en las 58 alertas de 24 h pero CON texto en el único aviso
-- real de corto plazo visto, licencia CC BY 4.0 declarada en el propio feed).

INSERT INTO sources (
    clave, nombre, tipo, categoria_confianza, url_base,
    corredores, frecuencia_minutos, activa, notas,
    linaje_raiz, licencia, requiere_atribucion
)
VALUES (
    'smn_cap',
    'SMN - Feeds CAP públicos (alertas + avisos a corto plazo, sin token)',
    'rss', 'oficial',
    'https://ssl.smn.gob.ar/feeds/CAP/rss_alertaCAP_nuevo_2026.xml',
    '{}', 15, true,
    'Camino de RESILIENCIA para el SMN: no agrega información sobre '
    '`smn_alertas`/`smn_acp`, agrega un canal que NO depende de la credencial '
    'del portal SINAME (`ClienteSiname`), de la que hoy cuelgan 7 fuentes más '
    'la carga de red_vial. Dos feeds CAP públicos ingeridos de ssl.smn.gob.ar '
    '(un tercero, GeoRSS, se releva pero no se ingiere: es un espejo sin CAP); '
    'el grande (rss_alertaCAP_nuevo_2026.xml, OJO con el año en la URL) lista '
    'avisos que exigen un segundo GET por item, dedupeado contra '
    'raw_documents.url para no pagar 59 requests por corrida. '
    'linaje_raiz = smn_alertas (mismo organismo, mismo producto de 24 h, '
    'canal distinto: no es un testigo independiente). '
    'Ver ingest/sources/smn_cap/FUENTE.md.',
    'smn_alertas',
    'CC BY 4.0',
    true
)
ON CONFLICT (clave) DO NOTHING;
