-- 045_reanalisis.sql
--
-- Reanálisis histórico (ERA5) en `weather_samples`, y la marca de esquema que
-- impide que un backtest lo confunda con dato que llegó en vivo.
--
-- ---------------------------------------------------------------------------
-- QUÉ PROBLEMA RESUELVE
-- ---------------------------------------------------------------------------
-- El catálogo de impactos (migración 043) vincula MAGNITUD con CONSECUENCIA.
-- La consecuencia la tenemos desde el primer día (`events` cerrados: hay hechos
-- desde 2026-05-12), pero la magnitud no: `weather_samples` arranca el
-- 2026-08-15, porque una API de pronóstico sólo devuelve las últimas horas. Un
-- hecho de mayo entra al catálogo como `sin_medicion` y no calibra nada.
--
-- Open-Meteo publica el MISMO dato horario desde 1940 en un endpoint distinto
-- (`archive-api.open-meteo.com/v1/archive`, reanálisis ERA5/ERA5-Land). O sea:
-- la mitad "condiciones" del catálogo es reconstruible hacia atrás. La mitad
-- "consecuencia" NO lo es (ver `ingest/sources/reanalisis/FUENTE.md`), así que
-- esto rinde exactamente hasta donde llegan nuestros propios `events`.
--
-- ---------------------------------------------------------------------------
-- LA DISTINCIÓN QUE ESTA MIGRACIÓN PONE EN EL ESQUEMA
-- ---------------------------------------------------------------------------
-- Hay dos usos del reanálisis y uno de los dos es fraude estadístico:
--
--   * CALIBRAR UMBRALES DE IMPACTO ("¿con cuántos mm se corta este tramo?").
--     Válido. Es lo que hizo el SMN para la Patagonia (Anaya et al., 2020) y la
--     razón por la que los umbrales patagónicos son los únicos del país
--     calibrados contra impacto en vez de contra percentil climatológico.
--
--   * MEDIR SI HABRÍAMOS AVISADO A TIEMPO. Inválido: fuga de información. El
--     reanálisis asimila observaciones POSTERIORES al hecho; sabe lo que pasó,
--     no lo que era sabible la noche anterior. Un backtest que lo mezcle va a
--     dar una habilidad de anticipación que el sistema no tiene.
--
-- Esa distinción no puede vivir en un comentario que alguien no lee dentro de
-- seis meses. Se pone en la fila, de dos formas independientes:
--
--   1. `es_reanalisis` (columna GENERADA por la base, no la escribe el código):
--      filtro explícito, `WHERE NOT es_reanalisis` y listo.
--
--   2. `emitido_en = medido_en + 5 días` (el retraso real de publicación de
--      ERA5T). Esto es más fuerte que la columna, porque hace que la protección
--      caiga sola de la semántica que la tabla YA tiene: `emitido_en` es "desde
--      cuándo este número estuvo disponible", y todo backtest honesto filtra
--      `emitido_en <= momento_de_la_decisión`. Con el lag adentro, una fila de
--      reanálisis de la hora H es invisible para cualquier decisión tomada
--      antes de H+5d — que es justo lo que tiene que pasar. La fuga deja de ser
--      un error posible y pasa a ser imposible de cometer por accidente.
--      Además `es_pronostico` (generada como `medido_en >= emitido_en`) queda
--      en `false` sola, que es lo correcto: el reanálisis no es predicción.
--
-- ---------------------------------------------------------------------------
-- POR QUÉ REUSA `weather_samples` Y NO UNA TABLA NUEVA
-- ---------------------------------------------------------------------------
-- Mismo criterio que la migración 042 con `smn-tiepre`: es exactamente la misma
-- clase de dato (serie horaria de variables meteorológicas en un punto de la
-- grilla), sobre las MISMAS celdas de `celdas_clima`, con las mismas columnas y
-- las mismas unidades. Una tabla aparte obligaría a `core/impactos.py` a
-- consultar dos veces y a unir dos esquemas idénticos, y a la pregunta que
-- importa —"¿el reanálisis y lo que medimos en vivo dicen lo mismo sobre la
-- misma celda y la misma hora?"— habría que contestarla con un JOIN entre dos
-- tablas gemelas en vez de un self-join sobre una.
--
-- La clave única `(fuente, lat_r, lon_r, medido_en, emitido_en)` de la 042 ya
-- separa las tres fuentes: `era5` no puede pisar ni a `open-meteo` ni a
-- `smn-tiepre`. Nada que cambiar ahí.

-- ---------------------------------------------------------------------------
-- 1. La marca de esquema
-- ---------------------------------------------------------------------------
-- GENERADA a propósito, igual que `es_pronostico`: el código no puede
-- desincronizarla ni "olvidarse" de setearla en un INSERT nuevo. Que sumar otra
-- fuente de reanálisis (MERRA-2, CERRA, ERA5-Ensemble) obligue a una migración
-- de una línea es una característica, no un costo: esa decisión tiene que ser
-- explícita y quedar versionada, no colarse en un string de Python.
ALTER TABLE weather_samples
    ADD COLUMN IF NOT EXISTS es_reanalisis boolean
        GENERATED ALWAYS AS (fuente = 'era5') STORED;

COMMENT ON COLUMN weather_samples.es_reanalisis IS
    'true = la fila la reconstruyó un reanálisis DESPUÉS del hecho; no estaba '
    'disponible cuando el hecho ocurrió. Sirve para CALIBRAR umbrales de '
    'impacto (magnitud -> consecuencia) y NO sirve para medir anticipación: '
    'el reanálisis asimila observaciones posteriores al hecho. Todo backtest '
    'de "¿habríamos avisado a tiempo?" tiene que filtrar NOT es_reanalisis '
    '(o, equivalente y más robusto, emitido_en <= el momento de la decisión). '
    'Ver db/migrations/045_reanalisis.sql.';

COMMENT ON COLUMN weather_samples.emitido_en IS
    'Instante desde el cual este valor estuvo disponible. En las fuentes en '
    'vivo (open-meteo, smn-tiepre) es la hora de la corrida. En el reanálisis '
    'es medido_en + el retraso de publicación de ERA5T (5 días): un dato del '
    'pasado que nadie pudo conocer antes. Filtrar por emitido_en es lo que '
    'evita la fuga de información en cualquier backtest.';

-- Un reanálisis nunca es pronóstico. Con `emitido_en = medido_en + 5 días`
-- `es_pronostico` sale `false` sola; este CHECK existe para que si alguien
-- cambia esa convención (por ejemplo poniendo `emitido_en = medido_en`) la
-- carga falle en vez de contaminar en silencio la serie de pronóstico y las
-- métricas de acierto que se calculan sobre ella.
ALTER TABLE weather_samples
    DROP CONSTRAINT IF EXISTS weather_samples_reanalisis_no_es_pronostico;
ALTER TABLE weather_samples
    ADD CONSTRAINT weather_samples_reanalisis_no_es_pronostico
    CHECK (NOT (es_reanalisis AND es_pronostico));

-- "¿cuánto reanálisis tengo y de cuándo?" y "traeme SÓLO lo vivo de esta
-- celda". Parcial porque las filas de reanálisis son una minoría deliberada
-- (se cargan a mano, sobre celdas elegidas) y un índice completo sobre un
-- boolean casi siempre falso no lo usaría ningún plan.
CREATE INDEX IF NOT EXISTS ix_weather_samples_reanalisis
    ON weather_samples (celda_id, medido_en)
    WHERE es_reanalisis;


-- ---------------------------------------------------------------------------
-- 2. La misma marca, propagada al catálogo
-- ---------------------------------------------------------------------------
-- `impactos.magnitud_fuente` ya guarda de dónde salió la magnitud, pero como
-- texto libre ('open-meteo', 'era5', 'era5+open-meteo' cuando la ventana toma
-- horas de las dos). Preguntarle a un texto libre es exactamente la clase de
-- filtro que alguien escribe mal una vez y nadie revisa: el día que aparezca
-- 'era5-land' o 'ERA5', un `= 'era5'` deja pasar filas históricas a un backtest
-- de anticipación y nadie se entera. La columna generada hace la pregunta
-- una sola vez y en un solo lugar.
ALTER TABLE impactos
    ADD COLUMN IF NOT EXISTS magnitud_de_reanalisis boolean
        GENERATED ALWAYS AS (strpos(coalesce(magnitud_fuente, ''), 'era5') > 0) STORED;

COMMENT ON COLUMN impactos.magnitud_de_reanalisis IS
    'true = la magnitud de esta fila se reconstruyó con reanálisis histórico. '
    'La fila SIRVE para calibrar el umbral (magnitud -> consecuencia) y NO '
    'sirve para medir anticipación. Ver weather_samples.es_reanalisis.';

CREATE INDEX IF NOT EXISTS ix_impactos_reanalisis
    ON impactos (fenomeno, consecuencia)
    WHERE magnitud_de_reanalisis;


-- ---------------------------------------------------------------------------
-- 3. Alta de la fuente
-- ---------------------------------------------------------------------------
-- `activa = false` y `frecuencia_minutos = 0` a propósito: NO es una fuente que
-- corra sola. El pasado no cambia, así que volver a bajarlo cada N minutos sólo
-- gastaría cuota para reescribir las mismas filas. Se corre a mano, sobre una
-- ventana y un conjunto de celdas elegidos, con `cli.py reanalisis cargar`.
-- Existe la fila para que aparezca en `sources list` y para que quede
-- registrado de dónde salieron esas filas de `weather_samples`.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'reanalisis', 'Open-Meteo Historical Weather API (reanálisis ERA5)', 'api', 'oficial',
    'https://archive-api.open-meteo.com/v1/archive',
    '{}', 0, false,
    'BACKFILL MANUAL, no la corre el scheduler. Escribe en weather_samples '
    '(fuente = era5, es_reanalisis = true, es_pronostico = false) sobre las '
    'mismas celdas de celdas_clima que la fuente clima. Reconstruye las '
    'CONDICIONES del pasado (1940 en adelante) para calibrar umbrales de '
    'impacto; NO sirve para medir anticipación (fuga de información). No trae '
    'visibilidad: ERA5 no la publica. Ver ingest/sources/reanalisis/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
