-- 132_calidad_aire.sql
--
-- HUMO: LO UNICO QUE VERIA LA CENIZA LLEGAR A LA RUTA, Y POR QUE NO ENCIENDE
-- NADA TODAVIA.
--
-- EL HUECO REAL
-- El motor tiene senal de `fuego` (`foco_calor` de VIIRS a <=20 km, `indice_fuego`
-- del FWI) y senal de `visibilidad` (estaciones de superficie contra el umbral de
-- NIEBLA de la OMM, 1.000 m). Lo que NO tiene es nada que diga si el humo de ese
-- fuego esta llegando a la calzada.
--
-- Y no es un detalle argentino menor: las quemas del Delta del Parana cortaron la
-- RN168 y la RN174 por humo, no por fuego. El foco estaba a kilometros; lo que
-- corto la ruta fue la pluma.
--
-- POR QUE EL PRONOSTICO DE VISIBILIDAD NO ALCANZA
-- `clima_visibilidad` sale del campo `visibility` del modelo meteorologico, que
-- diagnostica niebla y nube. El humo de incendio NO entra en ese diagnostico: es
-- un aerosol que transporta otro modelo (CAMS). O sea que el pronostico de
-- visibilidad que ya tenemos es ciego justo al caso que mas importa.
--
-- QUE SE GUARDA
-- PM10, PM2,5, polvo y los dos indices publicados (`european_aqi` de la EEA y
-- `us_aqi` de la EPA), tal como los publica CAMS via Open-Meteo.
--
-- POR QUE **NO** ENCIENDE NINGUNA SENAL
-- Por dos caminos, y los dos se cierran:
--
--   1. Los indices AQI son OFICIALES pero son de SALUD, no de visibilidad vial.
--      Un AQI 150 dice que el aire hace mal a la gente, no que un camion no vea
--      la banquina. Usarlo como umbral de riesgo vial seria el mismo error de
--      categoria que este proyecto viene evitando capa por capa.
--   2. Convertir PM2,5 a METROS DE VISIBILIDAD -- que es la unidad en la que el
--      motor ya razona y donde SI hay umbral oficial (OMM, 1.000 m) -- se puede
--      con la ecuacion de Koschmieder, pero necesita una eficiencia de extincion
--      masica que varia con la humedad y el tipo de aerosol (~3 a 5 m2/g).
--      Elegir un valor de ese rango es elegir un numero nuestro, y ahi el umbral
--      dejaria de ser oficial aunque siguiera diciendo "1.000 m".
--
-- Asi que entra como MEDICION, igual que el caudal del INA y la PMA areal: no
-- produce `observations` ni `events`, no toca `amenazas`, y queda para calibrar
-- contra `impactos` el dia que haya corpus. Es la unica de las tres que ademas
-- tiene un camino concreto para encenderse: si alguna vez se mide la relacion
-- PM -> visibilidad observada con las estaciones que ya ingerimos, el
-- coeficiente deja de ser elegido y pasa a ser medido.

BEGIN;

CREATE TABLE IF NOT EXISTS calidad_aire (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente        text NOT NULL,
    lat           double precision NOT NULL,
    lon           double precision NOT NULL,
    lat_r         numeric(7,4) GENERATED ALWAYS AS (round(lat::numeric, 4)) STORED,
    lon_r         numeric(7,4) GENERATED ALWAYS AS (round(lon::numeric, 4)) STORED,
    -- La celda de `celdas_clima` por la que se pidio. Como en `ensemble_clima`
    -- (migracion 126) y `pronostico_pasado` (128): TODO endpoint de Open-Meteo
    -- devuelve el punto de la grilla DEL MODELO, no el pedido, y unir por la
    -- coordenada de la respuesta da CERO filas.
    celda_id      bigint REFERENCES celdas_clima(id) ON DELETE SET NULL,
    medido_en     timestamptz NOT NULL,
    emitido_en    timestamptz,
    pm10          numeric(8,2),
    pm2_5         numeric(8,2),
    polvo         numeric(8,2),
    aqi_europeo   smallint,
    aqi_eeuu      smallint,
    capturado_en  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fuente, lat_r, lon_r, medido_en)
);

CREATE INDEX IF NOT EXISTS ix_calidad_aire_celda
    ON calidad_aire (celda_id, medido_en DESC);
CREATE INDEX IF NOT EXISTS ix_calidad_aire_medido
    ON calidad_aire (medido_en DESC);

COMMENT ON TABLE calidad_aire IS
    'Aerosoles pronosticados por CAMS (via Open-Meteo) sobre la grilla de '
    '`celdas_clima`. MEDICION: no produce observations ni events y NO enciende '
    'ninguna senal del motor. Es lo unico que veria el humo de un incendio '
    'llegar a la calzada -- el campo `visibility` del modelo meteorologico no '
    've humo, solo niebla y nube. Ver el encabezado de la migracion 132 por que '
    'no se puede convertir todavia en riesgo vial.';
COMMENT ON COLUMN calidad_aire.pm2_5 IS
    'Material particulado fino, ug/m3. Es el que mas afecta la visibilidad, y '
    'el que habria que convertir a metros con Koschmieder el dia que la '
    'eficiencia de extincion se MIDA contra nuestras estaciones en vez de '
    'elegirse de un rango.';
COMMENT ON COLUMN calidad_aire.aqi_europeo IS
    'Indice de la Agencia Europea de Medio Ambiente. Es OFICIAL pero es de '
    'SALUD: dice que el aire hace mal a la gente, no que un camion no vea la '
    'banquina. No se usa como umbral vial.';
COMMENT ON COLUMN calidad_aire.polvo IS
    'Polvo mineral en suspension, ug/m3. Otro mecanismo distinto del humo y con '
    'el mismo efecto sobre la visibilidad; relevante en Cuyo y la Patagonia.';

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas,
                     licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('calidad_aire',
     'Open-Meteo / CAMS - Aerosoles (humo y polvo)',
     'api', 'oficial',
     'https://air-quality-api.open-meteo.com/v1/air-quality',
     '{}', 360, true,
     'MEDICION: extraer() siempre [], escribe en calidad_aire via '
     'persistir_extra. NO enciende ninguna senal: los indices AQI son oficiales '
     'pero de SALUD, y convertir PM2,5 a metros de visibilidad necesita una '
     'eficiencia de extincion que hoy habria que elegir de un rango. Corre solo '
     'sobre las celdas con foco de calor cerca, por el mismo criterio que '
     '`clima_ensemble`: sobre la grilla entera seria crudo por nada, y donde no '
     'hay fuego el aerosol no dice nada que el pronostico de visibilidad no diga '
     'ya. Comparte la cuota `open_meteo`. Ver '
     'ingest/sources/calidad_aire/FUENTE.md.',
     -- Mismo canal y mismo plan que `clima`: el dato de CAMS es abierto
     -- (Copernicus, sin clausula NC) pero el plan GRATUITO de Open-Meteo es de
     -- uso no comercial por contrato. Atribucion de CAMS obligatoria.
     'CC BY 4.0', true, 'prohibido', 'permitido')
ON CONFLICT (clave) DO NOTHING;

COMMIT;
