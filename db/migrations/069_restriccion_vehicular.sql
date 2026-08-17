-- 069_restriccion_vehicular.sql
--
-- Estructurar el dato de restricción vehicular que hoy se tira a prosa.
--
-- QUÉ PROBLEMA RESUELVE
-- ---------------------------------------------------------------------------
-- El tonelaje máximo, la exigencia de cadenas y la clase de vehículo alcanzada
-- son datos que la fuente **declara explícitamente** y que hasta hoy terminan
-- adentro de `observations.causa`, que es un campo de prosa. Ejemplo real
-- (FADEEAC, `raw_documents` 499):
--
--   "restricciones a la circulación de vehículos de transporte de cargas de
--    peso bruto mayor a 7 toneladas"
--
-- Eso se guardaba entero en `causa` y no se podía consultar ni agregar: no hay
-- forma de responder "cuántas restricciones activas tienen tope ≤ 10 t" sin un
-- `ILIKE '%tonelada%'` sobre texto libre, que es exactamente lo que un
-- observatorio no debería tener que hacer con un dato que la fuente ya le dio
-- estructurado en su propia oración.
--
-- ALCANCE: SE ESTRUCTURA EL DATO Y NADA MÁS
-- ---------------------------------------------------------------------------
-- Esto NO es el comienzo de un modelo de vehículo, de viaje ni de flota
-- (explícitamente fuera de alcance del proyecto, ver CLAUDE.md). Acá no hay ni
-- va a haber lógica que decida si un camión concreto puede pasar por un tramo:
-- eso requeriría conocer el vehículo, y el observatorio no conoce vehículos.
-- Estas tres columnas guardan lo que la fuente dijo, en un tipo consultable.
--
-- POR QUÉ `..._kg` Y NO TONELADAS
-- ---------------------------------------------------------------------------
-- Las fuentes mezclan unidades: FADEEAC dice "7 toneladas", el listado de
-- puentes limitados de la DNV dice "40 Tn" y "Máx. 55,50 ton." (y ahí sí hay
-- decimales). Un entero en kilogramos es exacto para todos esos casos, no
-- arrastra el error de coma flotante de `numeric(4,1)` y hace que dos fuentes
-- con unidades distintas se comparen sin convertir en cada consulta. Pasar de
-- toneladas a kilogramos es aritmética sobre un dato declarado, no inferencia.
--
-- POR QUÉ `boolean` NULLABLE Y NO `boolean NOT NULL DEFAULT false`
-- ---------------------------------------------------------------------------
-- `restriccion_cadenas` tiene TRES estados y el tercero importa: `true` = la
-- fuente exige cadenas, `false` = la fuente dice explícitamente que no hacen
-- falta, `NULL` = la fuente no dice nada. Un `DEFAULT false` convertiría el
-- silencio de la fuente en una afirmación nuestra ("no se exigen cadenas") que
-- nadie hizo. Es el mismo criterio que `probabilidad_ocurrencia` (migración
-- 029): NULL no es 0 ni 1, el dato simplemente no está.
--
-- EL VOCABULARIO CERRADO DE `clase_vehiculo`
-- ---------------------------------------------------------------------------
-- Tres valores, y la semántica es **a quién ALCANZA la restricción** (a quién
-- limita), no quién queda habilitado. Salió de mirar lo que dicen las fuentes
-- de restricción ya ingeridas, no de una taxonomía inventada:
--
--   `pesado`   FADEEAC: "vehículos de transporte de cargas de peso bruto mayor
--              a 7 toneladas". `pasos_cl` (Hua Hum): "habilitado para vehículos
--              livianos y buses" — lo que la restricción alcanza es lo pesado.
--   `liviano`  `pasos_cl` (Icalma, Pino Hachado): "habilitado para vehículos
--              pesados" — el liviano es el que no pasa.
--   `ambos`    `vialidad_nacional`: "Transitable con extrema precaución para
--              todo tipo de vehículos"; "Solo vehiculos 4x4 traccion simple con
--              cadenas" (alcanza a todas las clases; lo que la califica es
--              `restriccion_cadenas`, no la clase).
--
-- No entra `bus`, ni `4x4`, ni `bitrén`: cada valor que se agregue hay que
-- poder defenderlo con texto de fuente, y hoy esos aparecen como matiz dentro
-- de una oración cuyo respaldo completo sigue en `causa`. El vocabulario se
-- puede ampliar después (ADD VALUE sobre un enum es barato); lo que no se
-- puede es sacar un valor que ya se usó.
--
-- POR QUÉ UN ENUM Y NO UN `text` CON CHECK
-- ---------------------------------------------------------------------------
-- Mismo criterio que `sentido` y que `naturaleza_ventana`: un vocabulario
-- cerrado de tres valores que el código refleja en un `StrEnum` de Pydantic. El
-- enum lo hace imposible de ensuciar desde psql y lo documenta en el catálogo.
--
-- POR QUÉ EN `observations` **Y** EN `events`
-- ---------------------------------------------------------------------------
-- `observations` es lo que UNA fuente dijo; `events` es el hecho consolidado.
-- El dato viaja de una a otro por `dedup.recalcular_evento`, con el mismo
-- `COALESCE(nuevo, viejo)` con el que ya viaja `causa`: la primera fuente que
-- lo declara lo fija, y una fuente posterior que calla no lo borra.
--
-- QUÉ **NO** TOCA ESTA MIGRACIÓN
-- ---------------------------------------------------------------------------
-- `event_revisiones` (migración 053) NO agrega estas columnas y NO las vigila.
-- Están en la misma categoría que `causa`, `localidad` y `provincia`: describen
-- el hecho pero no son el eje que evalúa el backtest (tipo, severidad, estado,
-- posición, ejes temporales). Vigilarlas generaría revisiones por un cambio de
-- redacción de la fuente y ensuciaría la medida de volatilidad real. Su
-- contenido de cada momento sigue entero e inmutable en `raw_documents`.

DO $$ BEGIN
    -- A qué clase de vehículo ALCANZA la restricción (a quién limita), no cuál
    -- queda habilitada. `ambos` = alcanza a las dos clases.
    CREATE TYPE clase_vehiculo AS ENUM ('liviano', 'pesado', 'ambos');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

ALTER TABLE observations
    ADD COLUMN IF NOT EXISTS restriccion_tonelaje_max_kg integer,
    ADD COLUMN IF NOT EXISTS restriccion_cadenas         boolean,
    ADD COLUMN IF NOT EXISTS restriccion_clase_vehiculo  clase_vehiculo;

ALTER TABLE events
    ADD COLUMN IF NOT EXISTS restriccion_tonelaje_max_kg integer,
    ADD COLUMN IF NOT EXISTS restriccion_cadenas         boolean,
    ADD COLUMN IF NOT EXISTS restriccion_clase_vehiculo  clase_vehiculo;

-- Un tope de 0 kg (o negativo) no es una restricción, es un error de parseo: en
-- kilogramos, la fuente más baja que conocemos declara 7.000. Que reviente en
-- el INSERT y no seis meses después en una consulta.
DO $$ BEGIN
    ALTER TABLE observations
        ADD CONSTRAINT observations_tonelaje_positivo
        CHECK (restriccion_tonelaje_max_kg IS NULL OR restriccion_tonelaje_max_kg > 0);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    ALTER TABLE events
        ADD CONSTRAINT events_tonelaje_positivo
        CHECK (restriccion_tonelaje_max_kg IS NULL OR restriccion_tonelaje_max_kg > 0);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Parcial: la enorme mayoría de los eventos no son restricciones y no declaran
-- tope. El índice pesa lo que pesan las filas que sí lo tienen.
CREATE INDEX IF NOT EXISTS ix_events_restriccion_tonelaje
    ON events (restriccion_tonelaje_max_kg)
 WHERE restriccion_tonelaje_max_kg IS NOT NULL;

COMMENT ON COLUMN observations.restriccion_tonelaje_max_kg IS
    'Tope de peso que la fuente DECLARA, en kilogramos enteros ("mayor a 7 '
    'toneladas" => 7000). NULL = la fuente no da un número; "camiones pesados" '
    'sin cifra es NULL, nunca se infiere una cifra. El respaldo textual '
    'completo sigue en `causa`.';
COMMENT ON COLUMN observations.restriccion_cadenas IS
    'true = la fuente exige cadenas; false = dice explícitamente que no hacen '
    'falta; NULL = no dice nada. Los tres estados son distintos: NULL no es '
    'false.';
COMMENT ON COLUMN observations.restriccion_clase_vehiculo IS
    'Clase de vehículo ALCANZADA por la restricción (a quién limita), no la '
    'habilitada. Vocabulario cerrado de tres valores; NULL si el texto no '
    'permite reducirlo a ellos. No es un modelo de vehículo: el observatorio '
    'no conoce vehículos, sólo guarda lo que la fuente declaró.';

COMMENT ON COLUMN events.restriccion_tonelaje_max_kg IS
    'Consolidado de `observations.restriccion_tonelaje_max_kg` por '
    '`dedup.recalcular_evento` (COALESCE: lo fija la primera fuente que lo '
    'declara, una fuente posterior que calla no lo borra).';
COMMENT ON COLUMN events.restriccion_cadenas IS
    'Consolidado de `observations.restriccion_cadenas`. Tres estados: NULL no '
    'es false.';
COMMENT ON COLUMN events.restriccion_clase_vehiculo IS
    'Consolidado de `observations.restriccion_clase_vehiculo`. Clase ALCANZADA '
    'por la restricción.';

COMMENT ON TYPE clase_vehiculo IS
    'Vocabulario cerrado de la clase de vehículo alcanzada por una restricción '
    'declarada por la fuente: liviano | pesado | ambos. Derivado del texto real '
    'de FADEEAC, pasos_cl y vialidad_nacional (ver 069). Ampliable con ADD '
    'VALUE si aparece un texto de fuente que lo justifique.';
