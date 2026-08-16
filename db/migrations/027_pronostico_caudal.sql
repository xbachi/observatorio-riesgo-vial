-- pronostico_caudal: caudal PRONOSTICADO hasta 15 dias en los puntos donde los
-- rios grandes cruzan rutas argentinas (Parana, Uruguay, Paraguay, Salado).
--
-- POR QUE EXISTE
-- `niveles_rio` (migracion 026, fuente `ana`) trae nivel MEDIDO aguas arriba en
-- Brasil: es dato duro, pero de algo que ya paso, y ademas tiene un agujero
-- documentado —no hay ninguna estacion con telemetria en el Alto Parana cerca
-- de la frontera, ver ingest/sources/ana/FUENTE.md—. Esta tabla es lo
-- complementario: el pronostico hidrologico de GloFAS sobre puntos ARGENTINOS,
-- hasta 15 dias, incluido Posadas, que es hoy la unica anticipacion que
-- tenemos sobre la RN12. Las dos juntas son la anticipacion hidrologica del
-- sistema: `ana` mide lo que viene, esto estima lo que va a llegar.
--
-- ORIGEN
-- Open-Meteo Flood API (https://flood-api.open-meteo.com/v1/flood), que sirve
-- GloFAS v4 de Copernicus reempaquetado en JSON, sin API key ni dependencias
-- nuevas. Se llego aca despues de descartar la via directa de Copernicus
-- (EWDS): solo sirve GRIB2/NetCDF, no acepta lat/lon suelto y su API es
-- asincrona. El veredicto completo esta en docs/glofas.md.
-- Licencia CC BY 4.0 no comercial, con atribucion.
--
-- QUE **NO** ES
-- Estas filas NO son eventos ni observaciones, igual que `weather_samples` y
-- `niveles_rio`. Son PRONOSTICOS: un modelo dice que dentro de nueve dias por
-- el Parana en Rosario van a pasar 14.000 m3/s. Nadie reporto que la RN174
-- este cortada. No generan observations ni events, no tienen vigencia y no se
-- deduplican contra nada. Convertir un caudal en una probabilidad de corte es
-- trabajo del motor de probabilidad (otra etapa), que va a LEER esta tabla.
--
-- ---------------------------------------------------------------------------
-- `emitido_en` EN LA CLAVE (la leccion de la migracion 025)
-- ---------------------------------------------------------------------------
-- La clave es (punto, fecha, emitido_en) y no (punto, fecha). Sin `emitido_en`
-- cada corrida pisaria lo que la anterior habia pronosticado para la misma
-- fecha y se perderia lo unico que permite medir si el pronostico acierta: la
-- comparacion entre lo que se decia con 14 dias de antelacion y lo que se dice
-- con 1. Sin eso no hay backtest posible, que es exactamente el agujero que
-- tuvo `weather_samples` hasta la migracion 025.
--
-- Que ES `emitido_en`: el instante de NUESTRA corrida (truncado al minuto,
-- igual para todas las filas del documento). Es una aproximacion: Open-Meteo
-- no expone la hora de corrida del modelo GloFAS, asi que no sabemos cuando se
-- emitio realmente el pronostico, solo cuando lo pedimos. GloFAS corre una vez
-- por dia, la fuente consulta dos, asi que `emitido_en` puede adelantar hasta
-- ~12 h respecto de la emision real del modelo. Se trunca al MINUTO y no a la
-- hora (a diferencia de 025) porque aca cada corrida es una emision distinta y
-- no hay ninguna razon para fusionar dos corridas de la misma hora; truncar
-- igual mantiene idempotente el re-run inmediato y hace reproducible el
-- reproceso de un `raw_document` (el valor viaja en sus metadatos).
--
-- ---------------------------------------------------------------------------
-- `sospechoso`: la trampa de la grilla de 0,05 grados
-- ---------------------------------------------------------------------------
-- La red de drenaje de GloFAS no coincide con el cauce real: esta corrida unas
-- celdas al costado. Consultado con las coordenadas de la ciudad o del puente,
-- el servicio devuelve el caudal de la celda vecina —planicie, arroyo o nada—
-- SIN error, SIN null y SIN aviso. Medido el 2026-08-15: el Parana en Rosario
-- daba 0,20 m3/s en vez de 13.898, y en Gualeguaychu 38 m3/s en vez de 7.429.
-- Un numero plausible y falso es peor que ningun numero.
--
-- Contramedida en dos partes:
--   1. las coordenadas de cada punto estan CALIBRADAS a mano celda por celda
--      en ingest/config/puntos_hidro_pronostico.yaml (nominal y calibrada
--      conviven ahi, con el caudal de referencia observado al calibrar);
--   2. cada fila se compara contra ese caudal de referencia; si se aparta mas
--      de un factor configurable (10 por defecto, 30 en el Salado) la fila se
--      guarda con `sospechoso = true` y la fuente loguea WARNING.
-- La fila NO se descarta: si el modelo mueve el cauce, borrar la evidencia
-- impediria darse cuenta. Pero `sospechoso = true` equivale a dato ausente:
-- **toda consulta que use estos caudales tiene que filtrar `WHERE NOT
-- sospechoso`.**
--
-- ---------------------------------------------------------------------------
-- VOLUMEN
-- 10 puntos x 15 dias x 2 corridas/dia = 300 filas/dia, ~110 k al año. No se
-- purga: un pronostico viejo es justamente el insumo del backtest.

CREATE TABLE IF NOT EXISTS pronostico_caudal (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    punto         text NOT NULL,
    nombre_punto  text,
    rio           text,
    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    fecha         date NOT NULL,
    emitido_en    timestamptz NOT NULL,

    -- Caudal del control forecast y estadisticos del ensamble de 50 miembros.
    -- Vienen todos en la MISMA llamada, sin costo extra (809 bytes en vez de
    -- 587), asi que se guardan todos: la dispersion p25-p75 es la unica medida
    -- de incertidumbre que ofrece la API.
    caudal_m3s        numeric(12, 2),
    caudal_media_m3s  numeric(12, 2),
    caudal_mediana_m3s numeric(12, 2),
    caudal_min_m3s    numeric(12, 2),
    caudal_max_m3s    numeric(12, 2),
    caudal_p25_m3s    numeric(12, 2),
    caudal_p75_m3s    numeric(12, 2),

    caudal_referencia_m3s numeric(12, 2),
    sospechoso    boolean NOT NULL DEFAULT false,

    capturado_en  timestamptz NOT NULL DEFAULT now(),
    geom          geography(POINT, 4326),

    -- Antelacion en dias: la variable contra la que se mide el error del
    -- pronostico. Derivada, para que el codigo no pueda desincronizarla
    -- (misma idea que `es_pronostico` en la migracion 025). `AT TIME ZONE
    -- 'UTC'` la vuelve inmutable y por lo tanto indexable/almacenable.
    dias_antelacion integer
        GENERATED ALWAYS AS (fecha - (emitido_en AT TIME ZONE 'UTC')::date) STORED,

    UNIQUE (punto, fecha, emitido_en)
);

-- La consulta natural es "la curva de 15 dias del punto X segun la ultima
-- emision": punto + emision, ordenado por fecha.
CREATE INDEX IF NOT EXISTS ix_pronostico_caudal_punto_emision
    ON pronostico_caudal (punto, emitido_en DESC, fecha);

-- Para el backtest: todas las emisiones que hablaron del mismo dia, para ver
-- como fue cambiando el pronostico a medida que la fecha se acercaba.
CREATE INDEX IF NOT EXISTS ix_pronostico_caudal_punto_fecha
    ON pronostico_caudal (punto, fecha, dias_antelacion);

COMMENT ON TABLE pronostico_caudal IS
    'Caudal pronosticado (GloFAS v4 via Open-Meteo Flood API) en los cruces de '
    'rio de las rutas argentinas. Son PRONOSTICOS, no hechos: no generan '
    'observations ni events. Los lee el motor de probabilidad de crecida. '
    'Filtrar SIEMPRE por `NOT sospechoso`. Ver docs/glofas.md, '
    'ingest/sources/inundacion/FUENTE.md y config/puntos_hidro_pronostico.yaml.';

COMMENT ON COLUMN pronostico_caudal.punto IS
    'Clave estable del punto en config/puntos_hidro_pronostico.yaml '
    '(ej. parana_rosario). Es la identidad de la serie.';
COMMENT ON COLUMN pronostico_caudal.nombre_punto IS
    'Nombre legible, copiado del YAML. Redundante a proposito: evita un join y '
    'sobrevive si el punto se da de baja del YAML.';
COMMENT ON COLUMN pronostico_caudal.rio IS
    'Rio sobre el que se pronostica. La relacion punto -> rutas argentinas '
    'afectadas vive en el YAML, no aca.';
COMMENT ON COLUMN pronostico_caudal.lat IS
    'Latitud CALIBRADA (centro de celda de la grilla de 0,05 grados que '
    'efectivamente esta sobre el cauce), no la de la ciudad. La nominal queda '
    'solo en el YAML, como registro de la calibracion.';
COMMENT ON COLUMN pronostico_caudal.lon IS
    'Longitud CALIBRADA. Ver el comentario de `lat` y la seccion de la trampa '
    'de la grilla en esta migracion.';
COMMENT ON COLUMN pronostico_caudal.fecha IS
    'Dia pronosticado (fecha local del modelo, GMT). GloFAS es diario: no hay '
    'resolucion horaria.';
COMMENT ON COLUMN pronostico_caudal.emitido_en IS
    'Instante de la corrida que trajo la fila, truncado al minuto e igual para '
    'todas las filas del documento. Parte de la clave: el pronostico de hoy '
    'para el 25 y el de mañana para el 25 conviven como dos filas. NO es la '
    'hora de corrida del modelo GloFAS, que la API no expone.';
COMMENT ON COLUMN pronostico_caudal.caudal_m3s IS
    'Caudal medio diario del control forecast, en m3/s (variable '
    '`river_discharge` de Open-Meteo). Es el valor principal.';
COMMENT ON COLUMN pronostico_caudal.caudal_media_m3s IS
    'Media del ensamble de 50 miembros para ese dia (`river_discharge_mean`).';
COMMENT ON COLUMN pronostico_caudal.caudal_mediana_m3s IS
    'Mediana del ensamble (`river_discharge_median`).';
COMMENT ON COLUMN pronostico_caudal.caudal_min_m3s IS
    'Minimo del ensamble: el escenario mas seco (`river_discharge_min`).';
COMMENT ON COLUMN pronostico_caudal.caudal_max_m3s IS
    'Maximo del ensamble: el escenario mas humedo (`river_discharge_max`). Es '
    'lo mas parecido a un peor caso que ofrece esta API; NO es un periodo de '
    'retorno ni un umbral de inundacion, que Open-Meteo no publica.';
COMMENT ON COLUMN pronostico_caudal.caudal_p25_m3s IS
    'Percentil 25 del ensamble. Junto con p75 da la banda de incertidumbre, '
    'que se ensancha con los dias de antelacion.';
COMMENT ON COLUMN pronostico_caudal.caudal_p75_m3s IS
    'Percentil 75 del ensamble.';
COMMENT ON COLUMN pronostico_caudal.caudal_referencia_m3s IS
    'Caudal observado en esta celda el dia de la calibracion, copiado del '
    'YAML. Ancla de ORDEN DE MAGNITUD para la verificacion de cordura, NO una '
    'media historica ni un umbral de crecida.';
COMMENT ON COLUMN pronostico_caudal.sospechoso IS
    'true = el caudal se aparto mas de `factor_cordura` veces (10 por defecto) '
    'de `caudal_referencia_m3s`, o sea que la celda probablemente dejo de '
    'estar sobre el cauce. Equivale a DATO AUSENTE: filtrar `NOT sospechoso` '
    'en toda consulta. Se guarda igual para poder detectar que el modelo movio '
    'la red de drenaje.';
COMMENT ON COLUMN pronostico_caudal.dias_antelacion IS
    'Derivada: fecha - dia de emision (UTC). 0 = pronostico para hoy, 14 = a '
    'catorce dias. Es la variable contra la que se mide el error.';
COMMENT ON COLUMN pronostico_caudal.capturado_en IS
    'Instante exacto del INSERT/UPDATE. Auditoria: para identificar la corrida '
    'se usa emitido_en.';
COMMENT ON COLUMN pronostico_caudal.geom IS
    'Punto de la celda calibrada. Sirve para cruzar con la traza de las rutas '
    'y con `puentes_limitados` sin volver a leer el YAML.';

-- Alta de la fuente. Idempotente: en una base nueva ya la siembra
-- 010_seed_sources.sql y aca no hace nada (mismo patron que 016/017/026).
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('inundacion', 'Open-Meteo Flood - Pronóstico de caudal (GloFAS v4)', 'api', 'oficial',
     'https://flood-api.open-meteo.com/v1/flood',
     -- Sin corredores: salvo Rosario, los cruces de rio (RN11, RN12, RN14,
     -- RN136, RN168, RN174) estan fuera de c1/c2/c3. No itera corredores.
     -- 720 min: GloFAS se actualiza una vez por dia y los 10 puntos entran en
     -- UNA sola llamada multi-punto. Consultar mas seguido es desperdicio.
     '{}', 720, true,
     'Los 10 puntos calibrados en una llamada. Escribe en pronostico_caudal '
     '(pronosticos, no eventos): no genera observations ni events. Coordenadas '
     'calibradas a mano por la trampa de la grilla de 0,05 grados. '
     'Ver ingest/sources/inundacion/FUENTE.md y docs/glofas.md.')
ON CONFLICT (clave) DO NOTHING;
