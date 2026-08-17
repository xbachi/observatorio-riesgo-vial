-- 081_itinerarios.sql
--
-- ITINERARIOS: LA ENTIDAD QUE FALTA PARA "SALGO DE ROSARIO A CORDOBA POR LA RN9".
--
-- El observatorio infiere riesgo por TRAMO (`red_vial`, 20.345 tramos fijos de
-- 10 km) y no tenia ninguna entidad que represente una ruta en el sentido en
-- que la pediria un cliente. `corredores` (migracion 003) son 3 filas fijas
-- con `rutas text[]` y una `traza` -- pensadas como ETIQUETA para elegir que
-- monitorear (TomTom, clima), no como itinerario: no tienen orden ni offset
-- acumulado, y el 80 % de lo que se ingiere cae fuera de ellos igual
-- (CLAUDE.md). Sin una secuencia ORDENADA de tramos con km acumulado no se
-- puede contestar "esto lo cruzas a las 4 horas de salir", que es la
-- pregunta que el producto vende.
--
-- DISENO
-- ----------------------------------------------------------------------------
-- Un itinerario es una secuencia ordenada de tramos de `red_vial`, definida
-- por quien lo arma con una lista de (ruta, km_desde, km_hasta) -- NO por
-- origen/destino con ruteo. No hay grafo de calles cargado ni hace falta:
-- CLAUDE.md deja "GPS/TMS" fuera de alcance, y escribir Dijkstra para esto
-- seria construir un motor que nadie pidio.
--
-- La resolucion de una definicion a tramos concretos (orden, sentido, offset
-- acumulado, deteccion de huecos, la desambiguacion de rutas provinciales
-- homonimas) es LOGICA, no esquema: vive en `ingest/core/itinerarios.py`
-- (`resolver_definicion`), no en esta migracion. Esta migracion solo crea las
-- dos tablas donde esa resolucion se guarda.
--
-- `itinerario_tramo` es la tabla que importa: el orden (`orden`) y el offset
-- acumulado (`offset_desde_km`/`offset_hasta_km`) son la razon de ser de la
-- entidad -- sin ellos un itinerario es un conjunto de tramos, no un
-- itinerario. Se llenan UNA VEZ al resolver la definicion (no con un
-- trigger, a diferencia de `evento_tramo`/`event_revisiones`: ahi el trigger
-- existe porque `events`/`red_vial` cambian todo el tiempo y varios caminos
-- de escritura los tocan; un itinerario lo arma y reconstruye quien lo
-- define, con `core.itinerarios.guardar_itinerario(..., reemplazar=True)`).
--
-- TRAMOS PROVINCIALES: SI pueden entrar en un itinerario, declarando que ese
-- "km" no es progresiva oficial. `red_vial.km_oficial` ya distingue esto (la
-- red provincial no tiene progresiva: el km es un desplazamiento sobre la
-- traza, y ya esta medido -- CLAUDE.md -- que tratarlo como progresiva tiene
-- un error mediano de 311 km). `itinerario_tramo` no duplica esa columna:
-- se lee con un JOIN a `red_vial` (`core.itinerarios.tramos_de_itinerario`),
-- asi que nunca puede quedar desincronizada de lo que dice el tramo real.
--
-- CONTINUIDAD: se declara, no se arregla. `hueco_antes` es true cuando ESTE
-- tramo no toca geometricamente al anterior de la lista (o no se pudo
-- verificar por falta de geometria en alguno de los dos). Un itinerario con
-- un hueco no es invalido -- son datos reales de la red (la cordillera, los
-- ultimos tramos antes de un paso) o de como se armo la definicion (dos
-- rutas que convergen en el mismo lugar pero fueron digitalizadas por
-- separado) -- y el consumidor tiene que poder verlo, no que se lo escondan.
--
-- EL CONTRATO CON EL MOTOR DE PROBABILIDAD (fijado, no se toca aca)
-- ----------------------------------------------------------------------------
-- `core.itinerarios.tramos_de_itinerario(cur, itinerario_id)` devuelve la
-- lista ordenada de `tramo_id` (los ids de `red_vial` que otro modulo cruza
-- contra una ventana temporal) mas los metadatos de arriba. Es el UNICO
-- formato de salida: no se inventa otro.

CREATE TABLE IF NOT EXISTS itinerarios (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre       text NOT NULL,
    -- Corredor del que salio, si este itinerario sembro uno de los 3
    -- existentes (`core.itinerarios.sembrar_corredores`). NULL para un
    -- itinerario definido directamente, sin pasar por un corredor.
    corredor_id  text REFERENCES corredores(id),
    -- Quien lo definio: un usuario, o `seed:<funcion>` para los sembrados por
    -- codigo. Texto libre a proposito (no hay tabla de usuarios en el MVP).
    definido_por text NOT NULL CHECK (btrim(definido_por) <> ''),
    creado_en    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT itinerarios_nombre_unico UNIQUE (nombre)
);

COMMENT ON TABLE itinerarios IS
    'Secuencia ORDENADA de tramos de red_vial que un cliente reconoceria como '
    'una ruta ("Rosario a Cordoba por la RN9"). corredores sigue existiendo '
    'como etiqueta de monitoreo; esta es la entidad de itinerario real. Se '
    'arma con core.itinerarios.guardar_itinerario, no a mano por SQL.';
COMMENT ON COLUMN itinerarios.corredor_id IS
    'Corredor de origen si este itinerario sembro uno de los 3 existentes '
    '(ver core.itinerarios.SEEDS_CORREDORES). NULL si se definio directo.';
COMMENT ON COLUMN itinerarios.definido_por IS
    'Quien lo definio. "seed:<funcion>" para los que salen de codigo.';

CREATE TABLE IF NOT EXISTS itinerario_tramo (
    itinerario_id     bigint  NOT NULL REFERENCES itinerarios(id) ON DELETE CASCADE,
    -- Posicion en la secuencia, 0-based. Es la razon de ser de la tabla junto
    -- con el offset: sin orden esto es un conjunto de tramos.
    orden             integer NOT NULL CHECK (orden >= 0),
    tramo_id          bigint  NOT NULL REFERENCES red_vial(id) ON DELETE CASCADE,
    -- En que sentido se recorre ESTE tramo dentro del itinerario: 'creciente'
    -- si coincide con el sentido de la progresiva de red_vial (km_desde ->
    -- km_hasta), 'decreciente' si el itinerario lo atraviesa al reves (medido:
    -- la RN33 se recorre de Rosario, km 790, a Bahia Blanca, km 0). No cambia
    -- red_vial -- esa progresiva es fija -- es la lectura del itinerario.
    sentido           text    NOT NULL CHECK (sentido IN ('creciente', 'decreciente')),
    -- Km acumulados DESDE EL ORIGEN del itinerario. Con esto se contesta "a
    -- cuantos km/horas de salir cruzo tal tramo". offset_hasta - offset_desde
    -- es siempre el largo real del tramo (red_vial.km_hasta - km_desde), no
    -- un valor fijo: el ultimo tramo de un pedazo provincial suelto puede ser
    -- mas corto que largo_km (ver core.geo.partir_linea_por_km).
    offset_desde_km   numeric NOT NULL CHECK (offset_desde_km >= 0),
    offset_hasta_km   numeric NOT NULL CHECK (offset_hasta_km > offset_desde_km),
    -- true si este tramo no toca geometricamente al anterior de la lista (o
    -- no se pudo verificar porque a alguno de los dos le falta geometria).
    -- false en el primer tramo: no hay "antes" que comparar.
    hueco_antes       boolean NOT NULL DEFAULT false,
    -- Distancia medida al tramo anterior cuando hueco_antes es true Y ambos
    -- tienen geometria. NULL en cualquier otro caso -- incluido el hueco por
    -- falta de geometria, donde no hay nada que medir (ver motivo_hueco).
    distancia_hueco_m double precision CHECK (distancia_hueco_m IS NULL OR distancia_hueco_m >= 0),
    -- Por que se declaro el hueco: 'sin_geometria' o 'distancia <n> m'. NULL
    -- si no hay hueco. El CHECK impide que un hueco quede sin motivo escrito
    -- o que un motivo aparezca sin declarar el hueco -- la misma logica que
    -- paso_continuidad_vial.motivo (migracion 077): una declaracion sin razon
    -- no se puede auditar.
    motivo_hueco      text CHECK (
        (hueco_antes AND motivo_hueco IS NOT NULL) OR
        (NOT hueco_antes AND motivo_hueco IS NULL)
    ),
    PRIMARY KEY (itinerario_id, orden),
    -- Un tramo no se repite dentro del mismo itinerario: no hay caso de uso
    -- hoy (ida y vuelta, loops) y relajarlo despues es mas facil que angostarlo.
    UNIQUE (itinerario_id, tramo_id)
);

CREATE INDEX IF NOT EXISTS ix_itinerario_tramo_tramo ON itinerario_tramo (tramo_id);

COMMENT ON TABLE itinerario_tramo IS
    'Tramos de red_vial de un itinerario, EN ORDEN, con el km acumulado desde '
    'el origen y si hay un hueco declarado antes de cada uno. Se llena de una '
    'vez con core.itinerarios.guardar_itinerario, no incrementalmente.';
COMMENT ON COLUMN itinerario_tramo.offset_desde_km IS
    'Km acumulados desde el origen del itinerario hasta el INICIO de este '
    'tramo (recorriendolo en el sentido declarado). No es progresiva de ruta.';
COMMENT ON COLUMN itinerario_tramo.hueco_antes IS
    'true si este tramo no toca geometricamente al tramo anterior de la lista '
    '(o no se pudo verificar por falta de geometria). No invalida el '
    'itinerario: es un hueco DECLARADO, ver motivo_hueco y distancia_hueco_m.';
