-- 099_fuente_sernageomin_alertas.sql
--
-- Alta de `sernageomin_alertas`: nivel de alerta VIVO de SERNAGEOMIN (Chile)
-- para los volcanes de la RNVV (43, chilenos + binacionales con Argentina).
-- Es MEDICIÓN, no hecho reportado: no genera `observations` ni `events`
-- (`extraer()` devuelve siempre `[]`). El nivel se escribe EN SU LUGAR en
-- `volcanes.nivel_alerta` (tabla y columna de la migración 087) vía
-- `persistir_extra`; no hay serie histórica de esta columna.
--
-- Por qué existe: `volcanes` (SEGEMAR, 087) tiene `nivel_alerta` NULL en las
-- 65 filas porque SEGEMAR nunca publicó una alerta viva, sólo una evaluación
-- de riesgo relativo fechada una vez (ver ingest/sources/segemar/FUENTE.md).
-- SINAME sí muestra un nivel vivo (`VolcanesArgSegemar2025`: 120 verdes / 1
-- amarillo — Nevados de Chillán, Chile, a 27 km de un tramo de RP45 en
-- Neuquén), pero consumirlo exige la credencial del portal MinSeg, que este
-- proyecto decidió no usar para esto. SERNAGEOMIN publica la misma alerta en
-- una página WordPress pública sin token, y coincide con SINAME el mismo
-- día (nevados_chillan → amarilla): paridad sin credencial. Contrato exacto,
-- regex y cobertura en ingest/sources/sernageomin/FUENTE.md.
--
-- Contrato en 3 líneas: GET a un endpoint wp-json fijo devuelve `modified` +
-- `content.rendered` (HTML); el nivel de cada volcán está codificado en el
-- nombre del archivo de imagen (`Alerta_<slug>_<color>.png`); la página SÓLO
-- lista los volcanes que NO están en verde, así que la ausencia de un slug
-- de la cobertura RNVV es 'Verde', no "sin dato" — lo resuelve
-- `persistir_extra`, no esta migración.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                      corredores, frecuencia_minutos, activa, notas,
                      licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('sernageomin_alertas',
     'SERNAGEOMIN (Chile) - Alerta volcánica viva (RNVV)',
     'api', 'oficial',
     'https://www.sernageomin.cl/wp-json/wp/v2/pages/2645',
     '{}', 720, true,
     'Endpoint wp-json de WordPress (página fija id 2645, slug '
     'alertas-volcanicas): devuelve modified + content.rendered (HTML). El '
     'nivel de cada volcán está codificado en el nombre de archivo de imagen '
     '(Alerta_<slug>_<color>.png); la página SÓLO lista lo que NO está en '
     'verde. MEDICIÓN pura: extraer() siempre [], escribe en '
     'volcanes.nivel_alerta vía persistir_extra (persistir_extra_en_reproceso '
     '= False: muta según lo que falta en el snapshot). '
     'Cobertura RNVV (43 volcanes chilenos/binacionales); no toca los '
     'volcanes puramente argentinos de SEGEMAR. TLS verificado sin cadena '
     'intermedia completa (deuda documentada, verificación desactivada SOLO '
     'para este host). Ver ingest/sources/sernageomin/FUENTE.md.',
     -- `reuso_comercial`/`redistribucion` (migración 085) tienen DEFAULT
     -- 'desconocido' NOT NULL: se deja explícito acá, mismo criterio que la
     -- 086 (`inpres`), porque no se encontró mención de licencia ni términos
     -- de reuso en sernageomin.cl (footer de la home ni de la página de
     -- alertas, verificado 2026-08-18). 'desconocido' NO es 'permitido'.
     NULL, true, 'desconocido', 'desconocido')
ON CONFLICT (clave) DO NOTHING;
