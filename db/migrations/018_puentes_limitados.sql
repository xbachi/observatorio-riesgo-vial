-- Puentes limitados de la red vial NACIONAL.
--
-- Origen: PDF "Listado de puentes limitados" que publica Vialidad Nacional y
-- que se linkea desde
-- https://www.argentina.gob.ar/transporte/vialidad-nacional/transporte-de-cargas/informacion-util
--
-- Es restriccion ESTRUCTURAL (cuanto peso soporta cada puente), no un evento:
-- no tiene vigencia ni cambia por dia. Por eso no es una `source` ni tiene
-- corrida periodica: se carga con `uv run cli.py puentes cargar`, igual que
-- `mojones_km`, y se vuelve a correr cuando la DNV publica una edicion nueva.
--
-- El nombre del archivo CAMBIA TODOS LOS MESES (hoy
-- `puentes_limitados_mayo2026_ok.pdf`), asi que el link se descubre desde la
-- pagina padre y nunca se hardcodea. Ver ingest/sources/vialidad_nacional/puentes.py.
--
-- Para que sirve: el evento que ya tenemos en la RN3 km 692 ES este puente (el
-- listado trae dos filas ahi: Canal Maldonado, Pte. Bailey ascendente con
-- maximo 45 t, y Pte. de hormigon descendente con 40 t y 11 t/eje). Esta tabla
-- explica POR QUE existe la restriccion y permite anticipar el resto de la red.
CREATE TABLE IF NOT EXISTS puentes_limitados (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    orden               integer,
    ruta                text NOT NULL,
    ruta_codigo         text NOT NULL,
    km                  numeric,
    distrito_dnv        text,
    provincia           text,
    nombre              text NOT NULL DEFAULT '',
    limitacion          text,
    limite_ton          numeric,
    limite_ton_por_eje  numeric,
    altura_m            numeric,
    clausurado          boolean NOT NULL DEFAULT false,
    sentido             sentido NOT NULL DEFAULT 'desconocido',
    geom                geography(POINT, 4326),
    geom_derivada       boolean NOT NULL DEFAULT false,
    url_origen          text,
    cargado_en          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (ruta, km, nombre)
);

COMMENT ON TABLE puentes_limitados IS
    'Puentes con limitacion de peso de la red vial nacional (PDF "Listado de '
    'puentes limitados" de la DNV). Dato estructural: se carga con '
    '`cli.py puentes cargar`. El nombre del PDF cambia por mes y se descubre '
    'desde la pagina padre.';
COMMENT ON COLUMN puentes_limitados.orden IS
    'Columna "Nº DE ORDEN" del PDF. Sirve para cotejar contra el original.';
COMMENT ON COLUMN puentes_limitados.ruta IS
    'Ruta en nuestra convencion (RN3, RN33...). Los codigos no numericos de DNV '
    '(1V08, 1V09, A001, A012, A014, PEPS: variantes, accesos y ramales) se '
    'guardan tal cual en mayusculas, igual que en mojones_km, y no matchean con '
    'lo que reportan las fuentes.';
COMMENT ON COLUMN puentes_limitados.ruta_codigo IS 'Codigo crudo de DNV, tal cual el PDF.';
COMMENT ON COLUMN puentes_limitados.km IS
    'Columna "UBICACION". El PDF usa punto de miles y coma decimal (1.243,03) '
    'pero tiene erratas con punto decimal (8.73): ambas se normalizan.';
COMMENT ON COLUMN puentes_limitados.limitacion IS
    'Celda "LIMITACION" tal cual el PDF: un numero de toneladas o "Clausurado".';
COMMENT ON COLUMN puentes_limitados.altura_m IS
    'Siempre NULL por ahora: la edicion de mayo 2026 SOLO publica limitacion de '
    'peso y de peso por eje, no hay ninguna columna de altura. La columna existe '
    'para no tener que migrar cuando la agreguen.';
COMMENT ON COLUMN puentes_limitados.sentido IS
    'Sale del nombre del puente cuando lo dice explicito ("(sentido ascendente)", '
    '"(Ambos)"). Si no lo dice, desconocido: no se infiere.';
COMMENT ON COLUMN puentes_limitados.geom_derivada IS
    'true si `geom` se completo con mojones_km (ruta + km) y no la trae el PDF. '
    'Siempre true hoy: el listado no publica coordenadas.';

CREATE INDEX IF NOT EXISTS ix_puentes_limitados_ruta_km ON puentes_limitados (ruta, km);
CREATE INDEX IF NOT EXISTS ix_puentes_limitados_geom ON puentes_limitados USING GIST (geom);
