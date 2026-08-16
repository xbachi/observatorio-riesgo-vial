-- 042_tiepre.sql
--
-- `smn-tiepre`: observación de superficie del SMN en `weather_samples`.
--
-- Es la ÚNICA fuente de visibilidad OBSERVADA que existe en Argentina: 121
-- estaciones en 24 provincias, cadencia horaria, sin credencial. Lo que
-- destraba está medido: de 124 focos de calor detectados, 0 tenían un punto de
-- visibilidad a menos de 30 km (48 de 4.313 sobre 8 días, 1,1 %), así que la
-- regla "un foco no emite evento hasta que la visibilidad lo confirme" era
-- literalmente inevaluable.
--
-- ---------------------------------------------------------------------------
-- POR QUÉ REUSA weather_samples Y NO UNA TABLA NUEVA
-- ---------------------------------------------------------------------------
-- Son la misma clase de dato que ya vive ahí: una serie temporal de variables
-- meteorológicas en un punto, que NO es un evento ni una observación (mismo
-- criterio que `sources/clima` y que `niveles_rio`). La tabla ya tiene `lat`,
-- `lon`, `medido_en`, `emitido_en`, `visibilidad_m`, `temperatura_c`,
-- `viento_kmh` y `fuente`. Una tabla aparte sería una copia con las mismas
-- columnas, y la pregunta que importa —"¿qué dice el modelo y qué se ve desde
-- el piso, en el mismo lugar y a la misma hora?"— saldría de un JOIN entre dos
-- tablas idénticas en vez de un self-join sobre una.
--
-- Se agregan sólo dos columnas, las dos específicas de una estación en tierra:
--   * `estacion`       — qué estación lo midió. Open-Meteo mide en el centro de
--                        una celda de grilla y no tiene nombre; acá el nombre
--                        ES la identidad del punto y lo que permite reclamarle
--                        al SMN un dato raro.
--   * `estado_tiempo`  — el texto del observador ("Cubierto con neblina",
--                        "Algo nublado con polvo en suspensión", "Nublado con
--                        humo"). Es el campo por el que existe esta fuente: da
--                        el MECANISMO de la visibilidad baja, que ningún modelo
--                        numérico entrega. Se guarda crudo y sin clasificar; la
--                        clasificación es del motor, no del ingestor.
--
-- ---------------------------------------------------------------------------
-- LA CLAVE PASA A INCLUIR `fuente`
-- ---------------------------------------------------------------------------
-- La clave era `(lat_r, lon_r, medido_en, emitido_en)`. Con una sola fuente
-- escribiendo alcanzaba. Con dos, un choque de posición hace que el UPSERT de
-- una PISE la fila de la otra en silencio, y son cosas distintas: una es un
-- modelo global interpolado y la otra es un tipo mirando el horizonte. Todo el
-- valor de esta etapa está justamente en poder compararlas.
--
-- ¿Puede chocar hoy? Se verificó que NO, y además es demostrable: los centros
-- de `celdas_clima` están anclados al origen con paso 0,35, o sea
-- `(i + 0,5) * 0,35`, cuya parte fraccionaria es siempre un múltiplo IMPAR de
-- 0,025 (0,175 · 0,525 · 0,875 · …). Las estaciones vienen del catálogo del SMN
-- en grados y minutos enteros, así que su parte fraccionaria es `m/60`, que
-- redondeada a 4 decimales nunca cae en esos valores (0,175 · 60 = 10,5, no es
-- un minuto entero). Medido sobre la base: 0 colisiones entre las 2.145 celdas
-- vigentes y las 121 estaciones.
--
-- Entonces, ¿por qué cambiar la clave si hoy no choca? Porque la garantía
-- depende del paso de la grilla, que es configuración. Con paso 0,5 los centros
-- caerían en …,25 y …,75 — que SÍ son minutos enteros (15′ y 45′) — y el choque
-- pasaría a ser frecuente. Dejar la integridad de dos fuentes colgando de una
-- constante de otro archivo es exactamente el tipo de acople que rompe en
-- silencio seis meses después. `fuente` en la clave lo cierra de una vez.
--
-- Cuesta un cambio de una línea en `sources/clima/fuente.py` (el `ON CONFLICT`
-- tiene que nombrar las mismas columnas que el índice único, Postgres no
-- infiere con un prefijo).

ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS estacion      text,
    ADD COLUMN IF NOT EXISTS estado_tiempo text;

COMMENT ON COLUMN weather_samples.estacion IS
    'Nombre de la estación que midió, tal como lo publica el archivo horario '
    'del SMN. NULL en las fuentes de modelo (open-meteo mide en el centro de '
    'una celda de grilla, que no tiene nombre).';
COMMENT ON COLUMN weather_samples.estado_tiempo IS
    'Estado del tiempo en texto del observador de superficie ("Cubierto con '
    'neblina", "Nublado con humo"). Crudo, sin clasificar: da el MECANISMO de '
    'la visibilidad reducida, que ningún modelo numérico entrega. Sólo lo trae '
    'smn-tiepre.';

ALTER TABLE weather_samples
    DROP CONSTRAINT IF EXISTS weather_samples_posicion_hora_emision_key;

ALTER TABLE weather_samples
    ADD CONSTRAINT weather_samples_fuente_posicion_hora_emision_key
    UNIQUE (fuente, lat_r, lon_r, medido_en, emitido_en);

-- El self-join "pronóstico contra observación" y el índice que lo servía
-- (`ix_weather_samples_celda_hora`, migración 040) no cambian: la constraint
-- nueva arranca por `fuente`, así que ya no sirve como índice de posición para
-- una consulta que no filtre por fuente. Este lo cubre.
CREATE INDEX IF NOT EXISTS ix_weather_samples_posicion_hora
    ON weather_samples (lat_r, lon_r, medido_en, emitido_en DESC);

-- Serie de una estación en el tiempo (dashboard, y "¿qué se veía en Jáchal
-- anteayer a las 3?").
CREATE INDEX IF NOT EXISTS ix_weather_samples_estacion_hora
    ON weather_samples (estacion, medido_en DESC)
    WHERE estacion IS NOT NULL;


-- ---------------------------------------------------------------------------
-- `celda_id` queda en NULL a propósito
-- ---------------------------------------------------------------------------
-- Tentación obvia: colgarle a cada estación la celda de grilla más cercana para
-- que el motor la levante sin tocar nada. Sería un bug. `_muestras_clima()`
-- (core/probabilidad.py) hace
--     SELECT DISTINCT ON (celda_id, medido_en) … ORDER BY … emitido_en DESC
-- o sea que por celda y hora se queda con UNA sola fila, la de emisión más
-- reciente. Si una estación compartiera celda con Open-Meteo, la fila de tiepre
-- —que no trae precipitación ni ráfaga, porque el archivo no las publica—
-- ganaría por emisión y borraría la lluvia pronosticada de ese tramo. Se
-- perdería una señal que hoy funciona para ganar una que el motor todavía no
-- lee.
--
-- Dicho sin vueltas: **el motor NO toma esta fuente todavía.** Filtra
-- `celda_id IS NOT NULL` y sólo selecciona `precipitacion_mm`, `rafaga_kmh` y
-- `nieve_cm`; no hay ninguna señal que mire `visibilidad_m`. Que la fuente
-- escriba con `es_pronostico = false` la deja lista, no conectada. Conectarla
-- es una señal nueva en `reglas_probabilidad.yaml` más una lectura propia por
-- cercanía estación→tramo, y es trabajo aparte.


-- ---------------------------------------------------------------------------
-- Alta de la fuente
-- ---------------------------------------------------------------------------
-- 60 min porque la cadencia del archivo es horaria. Sin corredores: son 121
-- estaciones en todo el país, no una traza. Refleja
-- `db/migrations/010_seed_sources.sql`: en una base nueva queda sembrada de una
-- y este INSERT no hace nada.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'tiepre', 'SMN - Estado del tiempo horario (121 estaciones)', 'api', 'oficial',
    'https://ssl.smn.gob.ar/dpd/descarga_opendata.php?file=observaciones/tiepre<YYYYMMDD>.txt',
    '{}', 60, true,
    'Única fuente de visibilidad OBSERVADA del país. Escribe en weather_samples '
    '(fuente = smn-tiepre, es_pronostico = false): no genera observations ni '
    'events. EL ARCHIVO SE BORRA AL DÍA SIGUIENTE Y NO HAY BACKFILL: una hora '
    'que no se baja se pierde para siempre. Ver ingest/sources/tiepre/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
