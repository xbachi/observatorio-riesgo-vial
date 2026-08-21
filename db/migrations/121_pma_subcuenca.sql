-- 121_pma_subcuenca.sql
--
-- PRECIPITACION MEDIA AREAL (PMA): lluvia promediada sobre una SUBCUENCA, no
-- medida en un punto. Tres tablas: el catalogo de poligonos, la union
-- materializada con `red_vial`, y la serie.
--
-- QUE ES, Y QUE NO ES
-- Es MEDICION, como `weather_samples` y `niveles_rio`: no produce
-- `observations` ni `events`, y NO enciende ninguna senal del motor. Ver mas
-- abajo por que no.
--
-- POR QUE UNA TABLA APARTE Y NO `weather_samples`
-- `weather_samples` tiene clave `(fuente, lat_r, lon_r, medido_en, emitido_en)`:
-- es una serie POR PUNTO. Una lamina areal no tiene punto -- tiene poligono y
-- superficie -- y meterla ahi obligaria a inventarle un centroide. Un centroide
-- de la cuenca del Salado (118.694 km2) no es un lugar donde llovio: es el
-- promedio de una superficie mas grande que varias provincias, disfrazado de
-- estacion. El motor suma `precipitacion_mm` por `(fuente, estacion)` en 12 h y
-- 24 h, y esa suma no significa nada sobre una lamina areal.
--
-- POR QUE SIRVE IGUAL
-- Es OTRA cantidad, no una version peor de la lluvia puntual. Un pluviometro
-- dice cuanto llovio sobre el pluviometro; la lamina areal dice cuanta agua
-- entro a la cuenca, que es lo que despues baja por el rio y llega a la ruta.
-- Es el forzante de la crecida, no el del agua sobre la calzada.
--
-- LA FUENTE DE FONDO NO ES ARGENTINA, Y ESO HAY QUE DECIRLO
-- La vista `public2:timeseries_areal` publica hoy UNA sola variable
-- (`precip_diaria_met`, "precipitación diaria 12Z") y su `fuentes_nombre` es
-- `cpc`: el analisis global de precipitacion de la NOAA
-- (ftp://ftp.cdc.noaa.gov/Datasets/cpc_global_precip), reagregado por el INA
-- sobre SUS poligonos de subcuenca. O sea: lo argentino y no replicable es el
-- POLIGONO -- la division en subcuencas operativas de la autoridad nacional --,
-- no la lluvia. Presentar esto como "dato local que los satelites globales no
-- tienen" seria falso: la lluvia SALE de un producto global.
--
-- Y llega con ~2 dias de atraso (medido 2026-08-21: el ultimo dia disponible
-- era el 2026-08-19). Un dato de anteayer no anticipa nada a 6-72 h. Sirve como
-- CONDICION ANTECEDENTE -- cuanta agua venia entrando a la cuenca antes del
-- evento --, que es un rol real y distinto.
--
-- POR ESO NO ENCIENDE UNA SENAL
-- Encenderla pediria un umbral de lamina areal por cuenca, y no lo publica
-- nadie: habria que inventarlo. Es la misma razon por la que el caudal
-- observado del INA entra como serie y no como senal (ver
-- ingest/sources/ina/FUENTE.md). Queda guardada para calibrar contra `impactos`
-- el dia que haya corpus.
--
-- COBERTURA MEDIDA (2026-08-21)
-- 274 subcuencas en la capa. 118 intersectan `red_vial` y cubren 9.063 de los
-- 20.345 tramos (44,5 %). Las 156 restantes son cabeceras de Brasil y Paraguay
-- sin ruta argentina adentro: NO son basura, son el mismo rol de aguas arriba
-- que `niveles_rio` (ANA), y por eso se guardan igual.

BEGIN;

-- ------------------------------------------------------------ el catalogo

CREATE TABLE IF NOT EXISTS subcuencas_pma (
    -- `sitecode` de `public2:areas_pluvio`, que es el MISMO numero que
    -- `timeseries_areal.area_id` (verificado 2026-08-21: 274 de 274 cruzan).
    -- No es `id_anterior`, que solo cruza en 4 casos.
    sitecode      integer PRIMARY KEY,
    nombre        text,
    area_km2      double precision,
    geom          geography(MULTIPOLYGON, 4326) NOT NULL,
    actualizado_en timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_subcuencas_pma_geom ON subcuencas_pma USING gist (geom);

COMMENT ON TABLE subcuencas_pma IS
    'Poligonos de subcuenca pluviometrica del INA (capa public2:areas_pluvio). '
    'Catalogo estatico, se recarga con `cli.py subcuencas cargar`. Es la parte '
    'argentina y no replicable de la PMA: la division en cuencas operativas de '
    'la autoridad nacional. La lluvia que se promedia sobre ellos es un '
    'producto global (CPC/NOAA), ver el comentario de pma_subcuenca.fuente.';
COMMENT ON COLUMN subcuencas_pma.area_km2 IS
    'Superficie declarada por la fuente. Va junto al dato a proposito: una '
    'lamina de 40 mm sobre 2.000 km2 y una sobre 170.000 km2 no son el mismo '
    'hecho hidrologico, y sin la superficie el numero no se puede leer.';

-- ------------------------------------------- la union materializada con la red

-- Mismo criterio que `tramo_zona_smn` (041) y `tramo_celda_clima`: `red_vial`
-- es fija y los poligonos son un catalogo estatico, asi que el cruce es funcion
-- pura de las dos geometrias y no tiene por que recalcularse en cada lectura.
CREATE TABLE IF NOT EXISTS tramo_subcuenca (
    tramo_id     bigint  NOT NULL REFERENCES red_vial(id)        ON DELETE CASCADE,
    sitecode     integer NOT NULL REFERENCES subcuencas_pma(sitecode) ON DELETE CASCADE,
    -- true = la subcuenca con la que el tramo tiene mayor solape. Un tramo de
    -- 10 km puede cruzar una divisoria de aguas, y ahi las dos son ciertas.
    principal    boolean NOT NULL DEFAULT false,
    calculado_en timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tramo_id, sitecode)
);

CREATE INDEX IF NOT EXISTS ix_tramo_subcuenca_sitecode ON tramo_subcuenca (sitecode);
CREATE INDEX IF NOT EXISTS ix_tramo_subcuenca_principal
    ON tramo_subcuenca (tramo_id) WHERE principal;

COMMENT ON TABLE tramo_subcuenca IS
    'Que tramos de red_vial caen en que subcuenca. NO hay fallback por '
    'cercania, al reves que tramo_zona_smn: un tramo fuera de toda subcuenca '
    'esta fuera de toda subcuenca, y asignarle la mas cercana afirmaria que la '
    'lluvia de una cuenca vecina le llega, que es justo lo que una divisoria '
    'de aguas niega. 9.063 de 20.345 tramos tienen fila (medido 2026-08-21).';

-- ------------------------------------------------------------------ la serie

CREATE TABLE IF NOT EXISTS pma_subcuenca (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sitecode     integer NOT NULL REFERENCES subcuencas_pma(sitecode) ON DELETE CASCADE,
    fuente       text NOT NULL,
    variable     text NOT NULL,
    lamina_mm    numeric(8, 2) NOT NULL,
    medido_en    timestamptz NOT NULL,
    emitido_en   timestamptz,
    capturado_en timestamptz NOT NULL DEFAULT now(),
    -- `fuente` entra a la clave por la misma razon que en `alturas_pna`
    -- (migracion 117): hoy la capa publica una sola (`cpc`), pero el dia que
    -- publique dos, la que corra segunda pisaria a la primera y se perderia
    -- quien estaba mirando. Que dos productos discrepen sobre la misma cuenca
    -- y el mismo dia es dato, no ruido.
    UNIQUE (fuente, sitecode, variable, medido_en)
);

CREATE INDEX IF NOT EXISTS ix_pma_subcuenca_serie
    ON pma_subcuenca (sitecode, medido_en DESC);

COMMENT ON TABLE pma_subcuenca IS
    'Lamina de precipitacion media areal por subcuenca y por dia. MEDICION: no '
    'produce observations ni events y no enciende ninguna senal del motor. Ver '
    'el encabezado de la migracion 121 y ingest/sources/ina_pma/FUENTE.md.';
COMMENT ON COLUMN pma_subcuenca.fuente IS
    'Producto del que sale la lluvia, tal como lo declara la capa '
    '(`fuentes_nombre`). Hoy siempre `cpc`: el analisis global de la NOAA. La '
    'parte argentina de esta tabla es el POLIGONO, no la lluvia, y esta '
    'columna existe para que eso no se pueda olvidar leyendo la tabla.';
COMMENT ON COLUMN pma_subcuenca.medido_en IS
    'Cierre del dia de acumulacion. ATENCION: la capa rotula la variable como '
    '"precipitación diaria 12Z" pero estampa las claves de `valor` a las 21:00, '
    'y las dos cosas no cierran (12Z serian las 09:00 ART). Se interpretan como '
    'hora ART, que es la convencion VERIFICADA de este mismo GeoServer para los '
    'dicts `valor` (ver sources/ina/pluviometros.py), pero la ventana exacta de '
    'acumulacion quedo SIN RESOLVER: el valor es un total diario con una '
    'ambiguedad de horas en el borde. Para condicion antecedente alcanza; para '
    'cualquier cosa que dependa de la hora, no.';
COMMENT ON COLUMN pma_subcuenca.lamina_mm IS
    'Milimetros promediados sobre TODA la superficie de la subcuenca. No es lo '
    'que marco un pluviometro: es lamina areal, y se lee junto a '
    'subcuencas_pma.area_km2.';

-- ------------------------------------------------------------------- la fuente

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas,
                     licencia, requiere_atribucion, reuso_comercial, redistribucion)
VALUES
    ('ina_pma',
     'INA - Precipitacion media areal por subcuenca (WFS timeseries_areal)',
     'api', 'oficial',
     'https://alerta.ina.gob.ar/geoserver/public2/ows',
     '{}', 720, true,
     'MEDICION: extraer() siempre [], escribe en pma_subcuenca via '
     'persistir_extra (persistir_extra_en_reproceso = True: upsert idempotente '
     'por (fuente, sitecode, variable, medido_en), no toca ningun evento). NO '
     'enciende ninguna senal del motor: no hay umbral de lamina areal publicado '
     'y habria que inventarlo. Cadencia 720 min porque el dato es DIARIO y '
     'ademas llega con ~2 dias de atraso (medido 2026-08-21), asi que pedirlo '
     'mas seguido reescribe lo mismo. La geometria NO viene por aca: el '
     'catalogo de poligonos se carga aparte con `cli.py subcuencas cargar` '
     'desde public2:areas_pluvio, porque pedir timeseries_areal CON geometria '
     'no termina (>300 s) y la capa no acepta startIndex (HTTP 400). Ver '
     'ingest/sources/ina_pma/FUENTE.md.',
     -- Mismo organismo y mismo endpoint anonimo que `ina_wfs`, que ya esta
     -- relevado. El sitio no publica terminos de uso propios: `desconocido` NO
     -- es `permitido` (migracion 085).
     NULL, true, 'desconocido', 'desconocido')
ON CONFLICT (clave) DO NOTHING;

COMMIT;
