-- 066_ina_pluviometros.sql
--
-- `ina_pluviometros`: precipitación MEDIDA por los pluviómetros del INA, en
-- `weather_samples`. Es el rol `observacion` del fenómeno `lluvia` que el motor
-- ya tenía cableado (`lluvia_observada`, `core/probabilidad.py`) sin ninguna
-- fuente que lo alimentara: `lluvia_observada.fuentes = [ina-pluviometro]` en
-- `reglas_probabilidad.yaml` era el contrato, y esto es la fuente que lo cumple.
--
-- Mismo GeoServer que `ina_wfs` (`public2`), tres vistas más:
--   * `precip_horario_view`  — 39 estaciones, las últimas 24 h horarias.
--     LA VISTA SÓLO RETIENE 24 H y no hay backfill (la API `a5` no expone
--     estas series con permiso público): cada hora que el scheduler no corre
--     se pierde, como con `tiepre`.
--   * `precip_3horario_view` — 0 features el 2026-08-16; se pide igual.
--   * `precip_diarias_view`  — 399 estaciones, los últimos 7 días (09→09 ART).
--
-- POR QUÉ UNA FILA DE `sources` PROPIA Y NO `ina_wfs`
-- ----------------------------------------------------------------------------
-- El mismo criterio que `snmf` / `focos_viirs`: `sources` es la unidad de
-- corrida, de frecuencia, de nota y de cobertura. `ina_wfs` escribe
-- `niveles_rio` cada 180 min; esto escribe `weather_samples` y tiene que correr
-- cada 60 min (ver abajo). Mezclarlos haría que la frecuencia de uno sea la del
-- otro y que un fallo de la capa de alturas tape el de la de lluvia.
--
-- POR QUÉ 60 MINUTOS Y NO 360
-- ----------------------------------------------------------------------------
-- El motor exige que la ÚLTIMA lectura horaria tenga menos de
-- `lluvia_observada.vigencia_horas` (3 h). La vista ya llega con ~2 a 3 h de
-- atraso respecto de la hora actual (medido el 2026-08-16: a las 20:28 ART la
-- última hora cerrada era las 18:00). Con una corrida cada 6 h la señal
-- estaría viva unos minutos por ciclo; con una por hora, siempre que la vista
-- se refresque. Los tres GET suman ~370 kB, y `raw_documents` deduplica por
-- hash, así que la diaria (que cambia una vez al día) no se reescribe.
--
-- TRES ACUMULADOS, TRES `weather_samples.fuente`
-- ----------------------------------------------------------------------------
-- `precipitacion_mm` no tiene columna de período: en toda la tabla es el
-- acumulado de UNA hora cerrado en `medido_en`, y el motor lo SUMA por
-- `(fuente, estacion)` en 12 h y 24 h. Si la diaria compartiera `fuente` con la
-- horaria, la misma lluvia contaría dos veces. Por eso:
--   `ina-pluviometro`         horaria (1 h)  — la que lee el motor
--   `ina-pluviometro-3h`      3-horaria      — no la lee el motor
--   `ina-pluviometro-diario`  diaria (24 h)  — no la lee el motor
-- Ninguna consulta que agrupe por `fuente` las mezcla, y `precipitacion_mm`
-- deja de ser "siempre 1 h": el COMMENT de abajo lo deja escrito.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'ina_pluviometros', 'INA Argentina - Pluviómetros (precipitación horaria y diaria, GeoServer public2)',
    'api', 'oficial',
    'https://alerta.ina.gob.ar/geoserver/public2/ows',
    '{}', 60, true,
    'MEDICIÓN, no hecho reportado: escribe en `weather_samples` con '
    '`fuente` = ina-pluviometro (horaria, 39 estaciones, la que lee el motor '
    'como rol `observacion` de `lluvia`), ina-pluviometro-3h (vacía hoy) e '
    'ina-pluviometro-diario (399 estaciones, 7 días). No genera observations '
    'ni events. La vista horaria retiene sólo 24 h y no tiene backfill: cada '
    'hora sin correr se pierde. Las claves de `valor` son hora ART aunque '
    '`timestart` diga Z (verificado contra la API a5). `medido_en` es el '
    'CIERRE del intervalo de acumulación y `emitido_en = medido_en + 1 h` '
    '(convención de tiepre): la fila queda como observación y la clave depende '
    'del dato, no de la corrida. NO afirma lluvia sobre la calzada: es lluvia '
    'sobre la estación; llevarla al tramo (25 km) es del motor.'
)
ON CONFLICT (clave) DO UPDATE SET
    nombre = EXCLUDED.nombre,
    url_base = EXCLUDED.url_base,
    frecuencia_minutos = EXCLUDED.frecuencia_minutos,
    activa = EXCLUDED.activa,
    notas = EXCLUDED.notas;

COMMENT ON COLUMN weather_samples.precipitacion_mm IS
    'Precipitación acumulada en mm, cerrada en `medido_en`. El PERÍODO depende '
    'de la `fuente`: 1 h en open-meteo, era5, smn-tiepre e ina-pluviometro; '
    '3 h en ina-pluviometro-3h; 24 h en ina-pluviometro-diario. Nunca sumar '
    'entre fuentes distintas: la misma lluvia estaría contada dos veces.';
