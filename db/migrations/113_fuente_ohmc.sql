-- 113_fuente_ohmc.sql
--
-- Alta de `ohmc`: red de estaciones del Observatorio Hidro-Meteorológico de
-- Córdoba (UNC · FAMAF/FCEFyN, con la Provincia de Córdoba). Apareció en la 2ª
-- Mesa de Monitoreo Hidroclimática del 19/08/2026 como el único de los seis
-- organismos con cero presencia en el repo; 467 de sus 471 estaciones están a
-- menos de 25 km de un tramo de `red_vial`. Contrato verificado en
-- ingest/sources/ohmc/FUENTE.md.
--
-- Es MEDICIÓN, no hecho reportado: `extraer()` devuelve siempre `[]` y las
-- filas van a `weather_samples` desde `persistir_extra`. No genera
-- `observations` ni `events`, y no enciende ninguna señal nueva del motor: el
-- dato entra a una tabla que `core/probabilidad.py` ya consume.
--
-- Alcance de esta migración: SÓLO las variables meteorológicas que
-- `weather_samples` ya modela (precipitación, temperatura, viento, ráfaga).
-- Las 94 estaciones de nivel del agua, las 42 de embalses, las 34 de caudal y
-- las 59 de napa NO se ingieren: su tabla sería `niveles_rio` y el OHMC no
-- publica niveles de alerta/evacuación, así que una fila sin umbral es una
-- estación muda. Queda anotado como fase 2 en FUENTE.md.
--
-- Dedup contra el SMN: 40 de las 471 estaciones tienen `owner_nombre = 'SMN'`
-- y 32 están a menos de 5 km de una posición que ya guardamos como
-- `smn-tiepre`. Se excluyen por `owner_nombre`, gana `smn-tiepre`. Sin ese
-- filtro le daríamos a un tramo una "corroboración entre fuentes
-- independientes" que no existe — exactamente el +0,15 que premia
-- `core/confianza.py`. Las estaciones cercanas de OTRO dueño sí entran: un
-- sensor distinto no es un duplicado.
--
-- Cadencia 30 min contra los 10 min de la fuente: el dato es medición con
-- hueco declarado (334 de 471 traen `presenta_huecos_actualizacion: true`) y
-- el motor trabaja en ventanas de 6 h; pedir cada 10 min triplicaría las
-- llamadas sin cambiar ninguna inferencia.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas,
                     licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('ohmc',
     'OHMC - Estaciones meteorológicas (Córdoba)',
     'api', 'oficial',
     'https://estaciones-fe.ohmc.ar/api/v1/public',
     '{}', 30, true,
     'API pública sin token bajo /api/v1/public (no hay OpenAPI: las rutas se '
     'leyeron del bundle JS). Un GET a /mapa?page_size=2000 trae el catálogo '
     'completo más la última medición por variable. MEDICIÓN pura: extraer() '
     'siempre [], escribe en weather_samples con fuente = ''ohmc'' vía '
     'persistir_extra (persistir_extra_en_reproceso = True: upsert idempotente '
     'por la clave natural de la serie, no cierra ni muta ningún evento). '
     'Sólo variables meteorológicas; nivel/caudal/embalse/napa quedan como '
     'fase 2 y FWI no entra (ya existe sources/fwi). Se excluyen las '
     'estaciones con owner_nombre = ''SMN'' para no duplicar smn-tiepre. '
     'referencia_en viene siempre igual a valida_en, así que emitido_en se '
     'deriva como valida_en + la cadencia de 10 min de la red: sin ese desfase '
     'la columna generada es_pronostico marcaría como PRONÓSTICO un dato '
     'medido con instrumento (misma trampa que documenta sources/tiepre). '
     'Ver ingest/sources/ohmc/FUENTE.md.',
     -- `reuso_comercial`/`redistribucion` (migración 085) tienen DEFAULT
     -- 'desconocido' NOT NULL: se deja explícito acá, mismo criterio que la
     -- 086 y la 099. El sitio no publica términos de uso ni licencia, y ni la
     -- API ni sus cabeceras declaran nada (verificado 2026-08-19).
     -- 'desconocido' NO es 'permitido': no se anota nada en
     -- docs/licencias_fuentes.md hasta confirmarlo con el organismo, y la
     -- auditoría `pytest -m auditoria` ya lo lista.
     NULL, true, 'desconocido', 'desconocido')
ON CONFLICT (clave) DO NOTHING;
