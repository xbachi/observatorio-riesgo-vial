-- 110_servicios_emergencia.sql
--
-- Hospitales, comisarías y cuarteles de bomberos del CIPET: CATÁLOGO ESTÁTICO,
-- no `sources`. Ver ingest/sources/cipet/FUENTE.md para el spike completo.
--
-- Por qué no es una fila de `sources`, aunque el archivo llegue TODOS LOS DÍAS:
-- el dato tiene tres años. La `fecha_de_a` (actualización del registro) más
-- nueva de los tres KMZ es de 2023 —1 hospital y 211 bomberos en 2023, todo el
-- resto en 2021-2022, medido 2026-08-19—, así que la cadencia diaria es del
-- ENVÍO y no del contenido. `frecuencia_minutos` no significaría nada: no hay
-- nada que cambie entre corridas. Es el mismo criterio que `volcanes` (087) y
-- `presas` (090).
--
-- Para qué sirve: CONTEXTO OPERATIVO (verlos en el mapa, y parado sobre un
-- evento contestar "qué hay cerca"). NO entra al motor de riesgo: la
-- probabilidad de que un tramo se corte y la capacidad de respuesta si se corta
-- son dos ejes distintos, y mezclarlos ensucia la única métrica que el
-- observatorio sabe calibrar.

CREATE TYPE categoria_servicio AS ENUM ('hospital', 'comisaria', 'bomberos');

CREATE TABLE IF NOT EXISTS servicios_emergencia (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria           categoria_servicio NOT NULL,
    fuente_id           text NOT NULL,
    nombre              text NOT NULL,
    geom                geography(POINT, 4326) NOT NULL,
    provincia_declarada text,
    provincia           text,
    provincia_origen    text NOT NULL DEFAULT 'declarada',
    localidad           text,
    partido             text,
    direccion           text,
    telefono            text,
    camas               int,
    autobombas          int,
    ambulancias         int,
    atencion_24h        boolean,
    relevado_en         date,
    actualizado_en      date,
    propiedades         jsonb NOT NULL DEFAULT '{}'::jsonb,
    visto_desde         timestamptz NOT NULL DEFAULT now(),
    visto_hasta         timestamptz,
    CONSTRAINT servicios_emergencia_identidad UNIQUE (categoria, fuente_id),
    CONSTRAINT servicios_emergencia_provincia_origen_valido
        CHECK (provincia_origen IN ('geom', 'declarada', 'sin_resolver'))
);

CREATE INDEX IF NOT EXISTS ix_servicios_emergencia_geom
    ON servicios_emergencia USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_servicios_emergencia_categoria
    ON servicios_emergencia (categoria) WHERE visto_hasta IS NULL;

COMMENT ON TABLE servicios_emergencia IS
    'Catálogo ESTÁTICO (no `sources`, no produce `events`): hospitales, '
    'comisarías y bomberos del CIPET, 4.893 puntos nacionales. Se carga con '
    '`cli.py servicios cargar`. Ver ingest/sources/cipet/FUENTE.md.';

COMMENT ON COLUMN servicios_emergencia.fuente_id IS
    '`cartodb_id` del CIPET. Único dentro de cada archivo (verificado: 0 '
    'duplicados en los tres), así que con `categoria` forma la identidad '
    'estable entre entregas.';

COMMENT ON COLUMN servicios_emergencia.geom IS
    'SIEMPRE de `<Point><coordinates>` del KML, NUNCA de los atributos '
    '`x_coord`/`y_coord`, que son basura: valen 0 en 345 hospitales y 80 '
    'comisarías, y cuando no valen 0 difieren del punto real (hasta ~800 m). '
    'Las 4.893 geometrías, en cambio, caen todas dentro del bbox argentino y '
    'son todas distintas. Mismo caso que `siname_eventos`, donde '
    '`properties.latitud/longitud` vienen invertidas y la geometría está bien.';

COMMENT ON COLUMN servicios_emergencia.provincia_declarada IS
    'La provincia tal cual la escribe el archivo, sin normalizar ("Cordoba", '
    '"Sgo. Del Estero"). No es confiable: hay registros que se contradicen a sí '
    'mismos (HOSPITAL MUNICIPAL DE SAN CARLOS - SALTA con provincia "Buenos '
    'Aires" y localidad "Capitan Sarmiento"). Se guarda igual para poder '
    'auditar la discrepancia en vez de taparla.';

COMMENT ON COLUMN servicios_emergencia.provincia_origen IS
    'De dónde salió `provincia`: `geom` (calculada contra el polígono de '
    '`provincias`, migración 095), `declarada` (el punto no cayó en ningún '
    'polígono y se usó el texto del archivo) o `sin_resolver` (ninguna de las '
    'dos). Mismo criterio que `red_vial.provincia_origen`: una provincia '
    'deducida de un campo de texto y una calculada contra el polígono no son la '
    'misma afirmación.';

COMMENT ON COLUMN servicios_emergencia.actualizado_en IS
    '`fecha_de_a` del CIPET. La más nueva de los tres archivos es de 2023: '
    'SIEMPRE mostrarla junto al registro en cualquier pantalla, porque un dato '
    'de 2022 presentado sin fecha se lee como si fuera de hoy.';

COMMENT ON COLUMN servicios_emergencia.propiedades IS
    'Todos los campos crudos del `<SchemaData>`, incluidos `x_coord`/`y_coord`: '
    'auditable contra el KMZ original sin tener que volver a pedirlo.';

COMMENT ON COLUMN servicios_emergencia.visto_hasta IS
    'NULL = el registro sigue viniendo en la última entrega. Un registro que '
    'deja de venir NO SE BORRA: se le pone la fecha acá. Un servicio que '
    'desaparece del archivo no es un servicio que dejó de existir, puede ser un '
    'error de la entrega. Si vuelve, se reabre (NULL de nuevo).';

CREATE TABLE IF NOT EXISTS tramo_servicio (
    servicio_id bigint NOT NULL REFERENCES servicios_emergencia (id) ON DELETE CASCADE,
    tramo_id    bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m double precision NOT NULL,
    PRIMARY KEY (servicio_id, tramo_id)
);

CREATE INDEX IF NOT EXISTS ix_tramo_servicio_tramo ON tramo_servicio (tramo_id);

COMMENT ON TABLE tramo_servicio IS
    'Tramos de `red_vial` a menos de 25 km (RADIO_TRAMO_SERVICIO_M en '
    'sources/cipet/carga.py) de un servicio de emergencia. Poblada por '
    '`cli.py servicios cargar` con ST_DWithin sobre `geography` SIN cast, no '
    'por trigger: catálogo fijo contra red fija, se recalcula a demanda (por '
    'ejemplo después de un `red-vial cargar`), igual que `tramo_volcan`. El '
    'radio es menor que el de volcanes (30 km, alcance de ceniza) porque acá lo '
    'que importa es tiempo de respuesta: a más de 25 km el servicio ya no es el '
    'que llega primero.';

CREATE TABLE IF NOT EXISTS servicios_cargas (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria      categoria_servicio NOT NULL,
    archivo        text NOT NULL,
    contenido_hash text NOT NULL,
    filas          int NOT NULL,
    altas          int NOT NULL DEFAULT 0,
    cambios        int NOT NULL DEFAULT 0,
    bajas          int NOT NULL DEFAULT 0,
    descartadas    int NOT NULL DEFAULT 0,
    sin_novedad    boolean NOT NULL DEFAULT false,
    cargado_en     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_servicios_cargas_categoria
    ON servicios_cargas (categoria, cargado_en DESC);

COMMENT ON TABLE servicios_cargas IS
    'Una fila por entrega procesada. Es lo que contesta la pregunta que motivó '
    'todo esto: el archivo llega todos los días, ¿alguna vez cambia? Nunca se '
    'borra.';

COMMENT ON COLUMN servicios_cargas.contenido_hash IS
    'sha256 CANÓNICO: sobre las filas normalizadas y ordenadas por `fuente_id`, '
    'NUNCA sobre los bytes del archivo. Los KML los exporta Google Earth Pro y '
    'el orden de los `<Placemark>` no es estable (los `cartodb_id` vienen '
    'desordenados), así que un hash del archivo diría "cambió" todos los días. '
    'Es el mismo problema que dejó a `rutas_ra` 68 h "sin novedad" con 25 '
    'cortes activos y que resolvió `core.geoservicios.serializar_estable`.';

COMMENT ON COLUMN servicios_cargas.descartadas IS
    'Placemarks sin punto válido o fuera del bbox argentino. Se cuentan, no se '
    'silencian: un descarte que sube de golpe es la señal de que el formato '
    'cambió.';
