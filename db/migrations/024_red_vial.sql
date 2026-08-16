-- red_vial: la UNIDAD ESPACIAL ESTABLE del observatorio.
--
-- Que problema resuelve: hoy no existe ninguna entidad "tramo de red". Los
-- eventos se ubican por (ruta, km) o por geometria suelta, asi que no hay
-- donde acumular frecuencias historicas ni a que emitir una probabilidad.
-- `red_vial` parte la red en tramos fijos y comparables: cada evento cae en un
-- tramo, y contando eventos por tramo a lo largo del tiempo sale la
-- probabilidad por segmento.
--
-- ---------------------------------------------------------------------------
-- LARGO DEL TRAMO: 10 km (configurable, ver ingest/core/geo.py LARGO_TRAMO_KM)
-- ---------------------------------------------------------------------------
-- Es la decision de diseño de esta tabla, y la mas cara de cambiar: si mañana
-- se cambia el largo, los tramos viejos dejan de existir y se pierde todo el
-- historico acumulado sobre ellos. Por eso queda documentada aca.
--
-- Por que 10 km y no 1:
--   * 1 km da ~40.000 filas para la red nacional, pero sobre todo da una
--     probabilidad ruidosa: las fuentes informan progresivas redondeadas
--     ("km 692") y el dedup ya considera el mismo hecho a +-15 km, asi que la
--     posicion real de un evento tiene una incertidumbre mucho mayor que 1 km.
--     Casi todos los tramos de 1 km quedarian con 0 eventos para siempre y los
--     pocos con eventos concentrarian por azar de redondeo.
--   * 10 km es MENOR que la tolerancia de dedup (+-15 km): un evento nunca
--     "se escapa" del tramo por redondeo de progresiva, y el tramo sigue
--     siendo homogeneo (no mezcla llano con cordillera).
--   * Los mojones de DNV estan cada ~1 km, asi que cada tramo se dibuja con
--     ~11 vertices reales: la geometria es fiel, no una recta entre puntas.
--   * ~4.000 filas para la red nacional: barato de indexar y de mapear.
-- Por que no 50 km: un tramo de 50 km mezcla realidades distintas (llano y
-- montaña, urbano y rural) y es mas largo que la incertidumbre de dedup, con
-- lo cual la probabilidad que emite no le sirve a nadie para decidir un viaje.
--
-- ESTABILIDAD: los bordes NO dependen de los datos. La grilla esta anclada al
-- km 0 de cada ruta: los tramos son siempre [0,10), [10,20), [20,30)... Si
-- mañana la capa de mojones agrega puntos o cambia el km minimo cubierto, los
-- tramos existentes no se mueven: solo aparecen tramos nuevos. La recarga es
-- un UPSERT sobre la misma clave, asi que los `id` sobreviven.
--
-- SEMANTICA DEL RANGO: semiabierto [km_desde, km_hasta). El km 10 pertenece al
-- tramo [10,20), no al [0,10). Un `BETWEEN km_desde AND km_hasta` devuelve dos
-- tramos justo en los multiplos exactos del largo; para asociar un evento a un
-- unico tramo usar `e.km >= r.km_desde AND e.km < r.km_hasta`.
CREATE TABLE IF NOT EXISTS red_vial (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ruta         text NOT NULL,
    km_desde     numeric NOT NULL,
    km_hasta     numeric NOT NULL,
    geom         geography(LINESTRING, 4326),
    jurisdiccion text,
    provincia    text,
    km_oficial   boolean NOT NULL DEFAULT false,
    origen       text NOT NULL,
    cargado_en   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT red_vial_km_ordenados CHECK (km_hasta > km_desde),
    CONSTRAINT red_vial_tramo_unico UNIQUE (ruta, km_desde, km_hasta, origen)
);

COMMENT ON TABLE red_vial IS
    'Tramos fijos de la red vial (10 km por defecto). Unidad estable para '
    'acumular frecuencias historicas y emitir probabilidad por segmento. Se '
    'carga con `cli.py red-vial cargar`.';
COMMENT ON COLUMN red_vial.ruta IS
    'Ruta en nuestra convencion (RN3, RP2...), normalizada con core.geo.normalizar_ruta.';
COMMENT ON COLUMN red_vial.km_desde IS
    'Progresiva de inicio, inclusive. Multiplo del largo del tramo: la grilla '
    'esta anclada al km 0 de la ruta para que los bordes no dependan de los datos.';
COMMENT ON COLUMN red_vial.km_hasta IS
    'Progresiva de fin, EXCLUSIVE. Ver la nota de semantica del rango en la migracion.';
COMMENT ON COLUMN red_vial.geom IS
    'Traza del tramo. NULL cuando no se pudo construir (menos de 2 mojones en '
    'el rango): la fila existe igual porque el tramo existe.';
COMMENT ON COLUMN red_vial.origen IS
    'De donde salio el tramo: `mojones_km` (red nacional, progresivas oficiales '
    'de DNV) o `rutas_ra:<fdc>` (red provincial, capa Rutas_RA del portal '
    'SINAME; <fdc> es el organismo que aporto la traza). Forma parte de la '
    'clave: dos rutas provinciales homonimas de provincias distintas conviven.';
COMMENT ON COLUMN red_vial.km_oficial IS
    'true si km_desde/km_hasta son PROGRESIVAS OFICIALES (red nacional, mojones '
    'de DNV) y por lo tanto se pueden comparar con el km que informa una fuente. '
    'false en la red provincial: ahi la capa no publica progresivas y el km es '
    'un desplazamiento medido sobre la traza. Asociar un evento por km SIN este '
    'filtro matchea de mas: "RP13 km 4" cae en el tramo 0-10 de la RP13 de cada '
    'provincia que publica una RP13.';
COMMENT ON COLUMN red_vial.provincia IS
    'Provincia cuando se puede deducir sin inventar (organismo que publica la '
    'traza provincial). NULL para la red nacional: los mojones traen `distrito` '
    'de DNV, que no es la provincia y ademas viene con la codificacion rota.';

CREATE INDEX IF NOT EXISTS ix_red_vial_ruta_km ON red_vial (ruta, km_desde, km_hasta);
CREATE INDEX IF NOT EXISTS ix_red_vial_geom ON red_vial USING GIST (geom);
