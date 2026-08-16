-- anclas_km: anclas progresiva <-> coordenada del GeoServer PROPIO de Vialidad
-- Nacional (https://sigvial.vialidad.gob.ar/geoserver/dnv/ows, WFS publico y
-- SIN token).
--
-- Que problema resuelve: 511 tramos nacionales de `red_vial` estaban sin
-- geometria porque la capa de mojones del portal SINAME tiene huecos de mas de
-- 100 km (la RN40 no traia ningun mojon entre el km 386 y el 935). Un tramo sin
-- geometria no puede recibir NINGUNA señal: todo el matcheo evento->tramo y
-- amenaza->tramo es geometrico.
--
-- Durante mucho tiempo se dio por cerrado que ninguna fuente publica argentina
-- publicaba progresiva. Es falso: el GeoServer de la DNV publica 19 capas y
-- TODAS traen `cod_ruta` + progresiva + geometria. Esta tabla guarda las de
-- PUNTO, que son las que sirven como ancla.
--
-- ---------------------------------------------------------------------------
-- POR QUE UNA TABLA NUEVA Y NO MAS FILAS EN `mojones_km`
-- ---------------------------------------------------------------------------
-- Se midieron las 24.381 claves (ruta, km) que existen en las dos capas. Los
-- dos conjuntos caen SOBRE el eje de la ruta (los postes de DNV son vertices
-- del eje: mediana 0 m; los mojones del espejo SINAME, mediana 0,8 m / p90
-- 4,9 m), asi que ninguno esta "mal ubicado". Pero la distancia entre el punto
-- que cada capa le asigna al MISMO km tiene mediana 19,6 m y p90 1.505 m, y en
-- cuatro rutas la diferencia es sistematica y de kilometros:
--
--     ruta    n      mediana    p90
--     RN38    507    2.078 m    4.198 m
--     RN60    339    1.484 m    2.928 m
--     RN152   273    1.057 m    3.166 m
--     RN34   1015    1.043 m    4.064 m
--
-- No es error de coordenada: es que las dos capas son de epocas distintas y el
-- MISMO numero de km apunta a puntos distintos del mismo camino (rebalizado /
-- variante). Meter las dos en `mojones_km` dejaria dos puntos validos para el
-- mismo (ruta, km) y `posicion_interpolada` elegiria uno cualquiera: una
-- ambiguedad de 2 km metida en la tabla que geolocaliza los eventos. Por eso
-- las anclas nuevas viven aparte y `mojones_km` no se toca.
--
-- La vista `anclas_ruta_km` las une SIN mezclar: para cada ruta manda DNV 2024
-- si la tiene, y `mojones_km` solo aporta las rutas que DNV no publica (hoy
-- RN231 y RN234). Asi se ganan las 12 rutas que DNV tiene de mas (RN142, RN149,
-- RN153, RN168, RN232, A007 y variantes) sin perder las 2 que le faltan.
--
-- ---------------------------------------------------------------------------
-- QUE CAPAS ENTRAN, Y POR QUE NO ENTRAN LAS MAS DENSAS
-- ---------------------------------------------------------------------------
-- Se midio el error de cada capa contra la posicion que dan los postes, mirando
-- SOLO las anclas encerradas por dos postes a <= 2 km (ahi la interpolacion es
-- confiable y el error medido es el de la capa, no el del metodo):
--
--     capa             evaluables   mediana   p99      > 2 km
--     drenajes             27.634     6,9 m   238 m     0,00 %
--     puentes               7.314    10,5 m   233 m     0,00 %
--     conteos                 174     0,0 m   109 m     0,00 %
--     tuneles                  24    63,8 m   736 m     0,00 %
--     ---------------------------------------------------------
--     señales              47.020    37,6 m  4.492 m    5,70 %
--     intersecciones        1.499    38,0 m  5.619 m    7,47 %
--     cruces_ffcc             205    83,3 m 14.322 m    6,34 %
--
-- Las tres ultimas son las mas densas (59.640 señales) y son las peores: la
-- progresiva de una señal suele ser la del hecho que anuncia, no la del cartel.
-- Y aportan poco: agregarlas sube el cierre del hueco de 448 a 456 tramos de
-- 511 (+1,5 pp) a cambio de meter un 6 % de anclas con mas de 2 km de error.
-- Una ancla mal ubicada es peor que ninguna (deforma el LINESTRING del tramo y
-- lo puede correr de ruta), asi que NO se cargan. Si alguna vez hacen falta,
-- el cargador ya tiene el catalogo: alcanza con marcarlas `usable = false` y
-- decidir en la consulta.
--
-- ELEVACION: las capas traen una tercera coordenada (altura en metros). Se
-- DESCARTA a proposito: `geom` es geography(POINT, 4326) como en `mojones_km` y
-- meter Z rompe la comparabilidad con el resto de la red. Queda anotado que el
-- dato EXISTE y es gratis de re-bajar: hoy no tenemos altimetria por ninguna
-- otra via y sirve para la trampa del puente y para deslizamientos.
CREATE TABLE IF NOT EXISTS anclas_km (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ruta        text NOT NULL,
    km          numeric NOT NULL,
    geom        geography(POINT, 4326) NOT NULL,
    capa        text NOT NULL,
    categoria   text NOT NULL,
    id_externo  text NOT NULL,
    cargado_en  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT anclas_km_categoria_valida CHECK (categoria IN ('oficial', 'estructura')),
    CONSTRAINT anclas_km_unica UNIQUE (capa, id_externo)
);

COMMENT ON TABLE anclas_km IS
    'Anclas progresiva<->coordenada del GeoServer de Vialidad Nacional '
    '(sigvial.vialidad.gob.ar, WFS publico sin token). Dato estatico: se carga '
    'con `uv run python -m sources.red_vial.sigvial cargar`.';
COMMENT ON COLUMN anclas_km.ruta IS
    'Ruta en nuestra convencion (RN3, RN9...), normalizada con el MISMO parser '
    'que usa la capa de SINAME (sources.siname.mojones.normalizar_cod_ruta): el '
    'campo `cod_ruta` de DNV viene con ceros a la izquierda (0001 = RN1) y los '
    'codigos no numericos (A007, 1V08, 24CI: accesos, variantes y ramales) se '
    'guardan tal cual y nunca matchean con lo que reportan las fuentes.';
COMMENT ON COLUMN anclas_km.km IS
    'Progresiva oficial de DNV en kilometros. En la capa de postes es entera; '
    'en las de estructura tiene decimales. El nombre del campo cambia por capa '
    '(progresiva, progresiva_i, Prog_inicial): lo resuelve el catalogo del cargador.';
COMMENT ON COLUMN anclas_km.capa IS
    'Capa WFS de origen, sin el prefijo dnv: y en minusculas (postes, drenajes, '
    'puentes, conteos, tuneles). Es la trazabilidad de cada ancla.';
COMMENT ON COLUMN anclas_km.categoria IS
    '`oficial` = poste kilometrico: el ancla ES la progresiva, medida y '
    'mantenida por DNV. `estructura` = alcantarilla, puente, tunel o punto de '
    'conteo: la progresiva es del activo, no del terreno, y por eso es una '
    'inferencia razonable y no un dato oficial de posicion. La diferencia se '
    'guarda porque sobrevive al uso: ante empate manda `oficial`.';
COMMENT ON COLUMN anclas_km.id_externo IS
    'Id de la capa (id_mojon, id_estructura, id_conteo, id_tunel). Junto con '
    '`capa` es la clave natural: por eso recargar es idempotente.';

CREATE INDEX IF NOT EXISTS ix_anclas_km_ruta_km ON anclas_km (ruta, km);
CREATE INDEX IF NOT EXISTS ix_anclas_km_geom ON anclas_km USING GIST (geom);

-- Union SIN mezclar referencias contradictorias: para cada ruta manda DNV 2024
-- si la publica, y `mojones_km` aporta unicamente las rutas que DNV no tiene.
-- Es la relacion que `core.geo.geom_por_ruta_km(..., relacion=...)` usa para
-- dibujar los tramos de `red_vial`. `mojones_km` sigue siendo el default de esa
-- funcion: cambiarlo moveria la posicion de los eventos ya geolocalizados en
-- las cuatro rutas donde las dos capas discrepan, y eso es una decision de
-- negocio aparte, no un efecto colateral de cerrar el hueco de geometria.
CREATE OR REPLACE VIEW anclas_ruta_km AS
    SELECT ruta, km, geom, capa, categoria
      FROM anclas_km
     UNION ALL
    SELECT m.ruta, m.km, m.geom, 'mojones_km'::text, 'oficial'::text
      FROM mojones_km m
     WHERE NOT EXISTS (SELECT 1 FROM anclas_km a WHERE a.ruta = m.ruta);

COMMENT ON VIEW anclas_ruta_km IS
    'Anclas para dibujar la red: DNV 2024 por ruta, y mojones_km solo en las '
    'rutas que DNV no publica. Nunca convive la progresiva de las dos capas '
    'sobre la misma ruta (ver la nota de la migracion 062).';

-- De donde salio la traza del tramo. NULL en los tramos que ya tenian geometria
-- de antes y en los que siguen sin ella; se completa al rellenar.
ALTER TABLE red_vial ADD COLUMN IF NOT EXISTS origen_geom text;

COMMENT ON COLUMN red_vial.origen_geom IS
    'Que anclas dibujaron la traza: `mojones_km` (capa vieja del portal SINAME) '
    'o `anclas_ruta_km` (GeoServer de DNV, migracion 062). NULL = geometria '
    'anterior a la 062 o tramo todavia sin traza.';
