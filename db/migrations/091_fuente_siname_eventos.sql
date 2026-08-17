-- 091_fuente_siname_eventos.sql
--
-- ALTA DE LA FUENTE `siname_eventos`: complemento vial del Formulario de
-- Eventos SINAME v2 que ya consume `snmf` (incendios, migración 050) --
-- MISMA capa (`service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0`),
-- mismas credenciales (`ClienteSiname`), esta vez con `nivel1 = 'Transporte'
-- OR danio_transporte IS NOT NULL` en vez de `nivel1 = 'Incendio'`.
--
-- ===========================================================================
-- QUÉ ES Y QUÉ NO ES (medido, no estimado -- ver sources/siname_eventos/
-- fuente.py y FUENTE.md para el detalle completo)
-- ===========================================================================
-- Genera OBSERVATIONS/EVENTS (hecho reportado), no mediciones ni inferencia.
-- Filtrada a eventos con `status` NO terminado (`Extinguido`/`Terminado` son
-- los dos únicos valores inequívocamente cerrados de los 5 vistos en 24
-- meses de histórico): en la práctica esto casi siempre devuelve CERO filas
-- -- de los 34 eventos de Transporte de los últimos 12 meses, NINGUNO estaba
-- activo. No es una fuente rota: el valor está en agarrar, alguna vez, un
-- corte vial EN CURSO antes de que se cierre (docs/catalogo_siname.md ya lo
-- marcaba como candidata de bajo caudal y alta confianza).
--
-- ===========================================================================
-- ALTA
-- ===========================================================================
-- 60 min: la capa se actualiza a mano (Survey123, carga de Defensa Civil /
-- GNA / bomberos / policías provinciales) y con `status` casi siempre vacío
-- de novedad, consultarla más seguido no aporta nada -- mismo orden de
-- magnitud que `pasos_gna` (180 min) y más rápido porque ACÁ sí importa
-- agarrar un corte mientras sigue `Activo`.
--
-- `reuso_comercial`/`redistribucion` = 'requiere_autorizacion' (mismo
-- criterio que el resto del lote SINAME: `smn_alertas`, `smn_acp`,
-- `rutas_ra`, `pasos_gna`, `fwi`, `snmf`, `aparcaderos`, migración 085 -- "el
-- acceso institucional para el fin por el que se otorgó no es un permiso de
-- reuso comercial ni de redistribución"). `requiere_atribucion = true` por
-- instrucción explícita del handoff, aunque `licencia` queda en NULL (no hay
-- una línea de licencia relevada para esta capa puntual, mismo estado que
-- `rutas_ra`/`snmf` en la migración 071).
INSERT INTO sources (
    clave, nombre, tipo, categoria_confianza, url_base,
    corredores, frecuencia_minutos, activa,
    reuso_comercial, redistribucion, requiere_atribucion,
    notas
)
VALUES (
    'siname_eventos',
    'SINAME - Formulario de Eventos v2 (Transporte)',
    'api', 'oficial',
    'https://gis.minseg.gob.ar/server/rest/services/Hosted/'
    'service_acc7554b29a44efb81ebb5425155bd8f/FeatureServer/0',
    '{}', 60, true,
    'requiere_autorizacion', 'requiere_autorizacion', true,
    'Formulario de Eventos SINAME v2, filtrado a nivel1=''Transporte'' OR '
    'danio_transporte IS NOT NULL (misma capa que `snmf`, ver '
    'sources/snmf/incendios.py). Sólo status NO terminado: en la práctica '
    'devuelve casi siempre 0 filas -- medido, no un bug (ver FUENTE.md). '
    'id_externo = globalid (id_evento está siempre vacío en la práctica). '
    'Ver ingest/sources/siname_eventos/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
