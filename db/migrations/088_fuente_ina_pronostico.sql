-- 088_fuente_ina_pronostico.sql
--
-- CAPA MEDICIÓN (predicha): el pronóstico de nivel del propio INA.
--
-- ===========================================================================
-- QUÉ ES Y QUÉ NO ES
-- ===========================================================================
-- `sources/ina/FUENTE.md` lo dejó escrito en la sección "Límites" y en el
-- bloque `rio_umbral` de `reglas_probabilidad.yaml`: el observatorio tiene
-- nivel OBSERVADO del INA (`niveles_rio`, `pais = 'AR'`) contra su umbral
-- oficial, y tiene pronóstico de CAUDAL relativo de GloFAS (`pronostico_caudal`,
-- sin umbral). Lo que faltaba es el pronóstico OFICIAL del propio INA
-- (`/pub/datos/seriesProno` + `/datosProno`, modelos `tabprono_central`,
-- `regre_delta_vcons_snico`, etc.), que es la ÚNICA fuente que pronostica en
-- las mismas unidades que su propio umbral: no hace falta traducir m³/s a cm.
--
-- `pronostico_nivel` es MEDICIÓN, no hecho reportado ni inferencia (mismo
-- criterio que `weather_samples`, `niveles_rio` y `pronostico_caudal`): la
-- predicción y la observación conviven en tablas hermanas, nunca en la misma
-- fila, y esta tabla en particular es la mitad PREDICHA del nivel de río —
-- `niveles_rio` sigue siendo la mitad medida. No genera `observations` ni
-- `events`, no se dedupica y no se consolida: es una serie temporal más.
--
-- NO es GloFAS. `pronostico_caudal` pronostica CAUDAL (m³/s) sin umbral
-- posible y por eso su señal en el motor (`caudal`) es una RAZÓN relativa;
-- esta tabla pronostica NIVEL (m) en las mismas unidades que
-- `estaciones_hidro.nivel_alerta_cm`, así que la señal que la usa
-- (`rio_pronostico`, cableada en `core/probabilidad.py`) puede compararse
-- directo contra el umbral oficial, igual que `rio_umbral` con el dato
-- observado. Las dos series conviven sin mezclarse jamás.
--
-- ===========================================================================
-- LA TABLA
-- ===========================================================================
CREATE TABLE IF NOT EXISTS pronostico_nivel (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Identidad de la SERIE de pronóstico del INA (`seriesid` de
    -- `/pub/datos/seriesProno`). NO es `estaciones_hidro.serie_id`: ese es el
    -- id de la serie OBSERVADA (altura instantánea, catálogo `a5`); éste vive
    -- en un espacio de ids completamente distinto del catálogo de PRONÓSTICO
    -- (`/pub/gui`), verificado en vivo el 2026-08-17: la estación 19
    -- (Corrientes) tiene `estaciones_hidro.serie_id = 19` pero su serie de
    -- pronóstico es `seriesid = 1540`. Confundirlos rompería el join.
    serie_id      integer NOT NULL,

    -- Código de ESTACIÓN (`sitecode` de `seriesProno` = `estacion_id` del
    -- `responseHeader` de `datosProno`, verificados iguales en vivo), como
    -- TEXTO para que compare directo contra `estaciones_hidro.codigo`
    -- (`operador = 'ina'`). Es la clave real del join estación↔tramo: una
    -- serie de pronóstico no trae geometría propia, la estación sí.
    estacion      text,

    lat           double precision,
    lon           double precision,
    geom          geography(POINT, 4326),

    -- Cuándo se corrió el MODELO que produjo este pronóstico (`forecastdate`
    -- del catálogo o del `responseHeader` de `datosProno`; las dos fuentes
    -- coinciden). Mismo rol que `pronostico_caudal.emitido_en`: identifica la
    -- CORRIDA, no el instante al que se refiere el valor.
    emitido_en    timestamptz NOT NULL,

    -- El instante al que se refiere el valor pronosticado (`timestart` de
    -- `datosProno`; `timestart = timeend` en todo lo verificado: son puntos,
    -- no acumulados de un período).
    valido_en     timestamptz NOT NULL,

    -- Metros sobre el cero de la regla de la estación, MISMA unidad y MISMO
    -- cero que `estaciones_hidro.nivel_alerta_cm` (que se guarda en cm: la
    -- señal del motor hace la conversión, no esta tabla). Cuando `datosProno`
    -- trae más de un valor para el mismo `(serie_id, timestart)` -- ensamble
    -- de calibraciones, verificado en vivo: Corrientes trae 3 valores por
    -- semana pronosticada -- se guarda el MÁXIMO, mismo criterio conservador
    -- que `_leer_crecidas_pronosticadas` con el pico de GloFAS dentro de la
    -- ventana: para una señal que dispara sobre un umbral importa el peor
    -- escenario del ensamble, no el promedio.
    valor         numeric(8, 3) NOT NULL,

    unidad        text,

    -- `calId` de la calibración/modelo que produjo la serie (`regre_sfer`,
    -- `tabprono_central`, ...). Una misma `serie_id` puede tener más de un
    -- `cal_id` activo (verificado: San Nicolás y Ramallo publican DOS
    -- calibraciones distintas para la misma estación); no forma parte de la
    -- clave única a propósito -- ver más abajo por qué eso es una limitación
    -- conocida y no un descuido.
    cal_id        integer,

    capturado_en  timestamptz NOT NULL DEFAULT now(),

    -- Un valor por serie, por corrida del modelo y por instante pronosticado.
    -- LIMITACIÓN CONOCIDA (documentada en FUENTE.md): no incluye `cal_id`. Si
    -- dos calibraciones de la MISMA `serie_id` emitieran en el mismo
    -- `emitido_en` un valor para el mismo `valido_en`, la segunda pisaría a la
    -- primera. No se vio en la verificación en vivo (las calibraciones
    -- múltiples observadas emiten en momentos distintos), pero el hueco es
    -- real y queda anotado en vez de escondido.
    UNIQUE (serie_id, emitido_en, valido_en)
);

COMMENT ON TABLE pronostico_nivel IS
    'MEDICIÓN (capa predicha): nivel de río pronosticado por el propio INA '
    '(/pub/datos/seriesProno + /datosProno), en las mismas unidades que el '
    'umbral oficial de estaciones_hidro. Convive con niveles_rio (la mitad '
    'medida) sin mezclarse, mismo criterio que weather_samples. No genera '
    'observations ni events. Ver ingest/sources/ina_pronostico/FUENTE.md.';
COMMENT ON COLUMN pronostico_nivel.serie_id IS
    'Id de SERIE del catálogo de pronóstico del INA (`seriesid`). Espacio de '
    'ids DISTINTO de estaciones_hidro.serie_id (que es de la serie OBSERVADA, '
    'catálogo a5): verificado en vivo que no coinciden para la misma estación.';
COMMENT ON COLUMN pronostico_nivel.estacion IS
    'Código de ESTACIÓN (sitecode/estacion_id), como texto, para comparar '
    'directo contra estaciones_hidro.codigo (operador = ina). Es la clave del '
    'join estación↔tramo: la serie de pronóstico no trae geometría propia.';
COMMENT ON COLUMN pronostico_nivel.emitido_en IS
    'Cuándo se corrió el modelo (forecastdate). Identifica la CORRIDA, no el '
    'instante al que se refiere el valor (ver valido_en). Mismo rol que '
    'pronostico_caudal.emitido_en.';
COMMENT ON COLUMN pronostico_nivel.valido_en IS
    'Instante al que se refiere el valor pronosticado (timestart de '
    'datosProno). Puntual, no un acumulado de período.';
COMMENT ON COLUMN pronostico_nivel.valor IS
    'Metros sobre el cero de la regla, misma unidad y mismo cero que '
    'estaciones_hidro.nivel_alerta_cm/100. Cuando el origen trae un ensamble '
    'de calibraciones para el mismo instante, se guarda el MÁXIMO (criterio '
    'conservador, igual que el pico de pronostico_caudal dentro de la ventana).';

CREATE INDEX IF NOT EXISTS ix_pronostico_nivel_serie_valido
    ON pronostico_nivel (serie_id, valido_en);
CREATE INDEX IF NOT EXISTS ix_pronostico_nivel_geom
    ON pronostico_nivel USING GIST (geom);
-- Consulta natural del motor: "última corrida de cada serie, valores dentro
-- de la ventana de la amenaza". Parcial porque sólo importan las estaciones
-- que además tienen umbral (`rio_pronostico` las filtra por
-- estaciones_hidro.nivel_alerta_cm), pero eso no se puede expresar en un
-- índice de esta tabla: se deja el índice simple, ya cubierto arriba.

-- ===========================================================================
-- ALTA DE LA FUENTE
-- ===========================================================================
-- `ON CONFLICT DO NOTHING` porque el alta tiene que ser re-ejecutable, NO
-- porque esté reflejada en 010_seed_sources.sql: no lo está. Ese patrón
-- (sembrar también en la 010) existe para 016/017/026/042/045/047 y se dejó de
-- aplicar el 2026-08-16, así que `dnv_obras`, `ina_pluviometros` y las cinco
-- altas de hoy tampoco figuran ahí. En una base nueva la fuente nace acá.
--
-- 360 min (6 h): el modelo semanal (`tabprono_central`) no cambia más rápido
-- que eso y las calibraciones horarias (`regre_*`) igual se releen enteras en
-- cada corrida (upsert). Sin corredores: las estaciones que cubre (litoral del
-- Paraná/Paraguay/Uruguay) no son c1/c2/c3, mismo criterio que `ina`.
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES (
    'ina_pronostico',
    'INA Argentina - Pronóstico de niveles (datosProno)',
    'api', 'oficial',
    'https://alerta.ina.gob.ar/pub/datos',
    '{}', 360, true,
    'Pronóstico OFICIAL de nivel de río del INA (/pub/datos/seriesProno + '
    '/datosProno), en las mismas unidades que el umbral oficial de '
    'estaciones_hidro: a diferencia de GloFAS (pronostico_caudal, caudal sin '
    'umbral), esta serie se compara directo contra nivel_alerta/evacuacion. '
    'Escribe en pronostico_nivel (mediciones, no eventos): no genera '
    'observations ni events. Sin credencial. Filtrada a las estaciones de '
    'estaciones_hidro con umbral oficial (~18 de 92, ver FUENTE.md). Ver '
    'ingest/sources/ina_pronostico/FUENTE.md.'
)
ON CONFLICT (clave) DO NOTHING;
