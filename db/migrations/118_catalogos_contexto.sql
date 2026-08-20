-- 118_catalogos_contexto.sql
--
-- Tres catálogos de CONTEXTO OPERATIVO, con el mismo estatuto que
-- `servicios_emergencia` (migración 110) y por la misma razón: **no entran al
-- motor**. Contestan qué hay sobre un tramo o al lado de él, no la probabilidad
-- de que ese tramo se corte. Mezclar los dos ejes ensucia la única métrica
-- calibrable que tiene el proyecto.
--
-- Los tres salen de capas que hasta hoy vivían en un Google Earth de escritorio:
--
-- * `cruces_agua` — capa del IGN mal llamada "puentes ffcc" en el archivo: no es
--   ferroviaria. Son 5.764 puntos donde una traza cruza agua, con su tipo
--   (4.080 PUENTE, 1.520 VADEO, 67 DIQUE, 44 MURO DE EMBALSE, 36 REPRESA, 7
--   BADEN, 5 PUENTE COLGANTE, 4 VIADUCTO FERREO), su material, qué obstáculo
--   cruza y su estado. **Un vado sobre un tramo es exposición a crecida**, y esa
--   es toda la razón por la que entra. No es señal: es contexto hasta que haya
--   `impactos` suficientes para calibrarlo. Distinto de `puentes_limitados`
--   (migración 093), que son los puentes de DNV con restricción de porte
--   declarada.
--
-- * `puertos_ign` — 160 puertos y muelles de la capa BB005 del IGN. Distinto de
--   `puertos_pna`, que es el catálogo de HIDRÓMETROS de Prefectura: uno dice
--   dónde se carga un barco, el otro dónde hay una regla que mide el río. Que
--   compartan la palabra "puerto" no los hace la misma tabla.
--
-- * `puntos_operativos` — 13 puntos CURADOS A MANO (8 retenes de nieve del
--   Neuquén, 5 paradas y aduanas del corredor Cristo Redentor). No hay
--   organismo que publique esto: es conocimiento de operación, y se declara
--   como tal en `origen`. Un punto sin fuente publicada es más útil declarado
--   que ausente, siempre que quede escrito que lo puso una persona.
--
-- Las tres `tramo_*` se pueblan con `ST_DWithin` sobre `geography` SIN cast (el
-- cast anula el índice GiST), desde `cli.py catalogos cargar`, NO por trigger:
-- catálogo fijo contra red fija se recalcula a demanda, igual que
-- `tramo_servicio` y `tramo_volcan`. Los radios son distintos a propósito y
-- cada uno responde a qué significa "cerca" para esa cosa:
--   500 m para un cruce de agua — o es de ESTE tramo o no es;
--   5 km para un puerto — lo que importa es qué ruta lo alimenta;
--   2 km para un punto operativo — un retén está SOBRE la ruta.

BEGIN;

-- ------------------------------------------------------------------ cruces_agua

CREATE TABLE IF NOT EXISTS cruces_agua (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- `UNION` de la capa del IGN. Único sobre los 5.764 puntos (verificado
    -- 2026-08-20: 0 duplicados, 0 vacíos), así que es la identidad estable
    -- entre versiones de la capa.
    union_id            text NOT NULL UNIQUE,
    tipo                text NOT NULL,
    material            text,
    obstaculo           text,
    estado              text,
    provincia_declarada text,
    provincia           text,
    provincia_origen    text NOT NULL DEFAULT 'declarada',
    pais                text,
    hoja                text,
    observaciones       text,
    geom                geography(POINT, 4326) NOT NULL,
    propiedades         jsonb NOT NULL DEFAULT '{}'::jsonb,
    cargado_en          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT cruces_agua_provincia_origen_valido
        CHECK (provincia_origen IN ('geom', 'declarada', 'sin_resolver'))
);

CREATE INDEX IF NOT EXISTS ix_cruces_agua_geom ON cruces_agua USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_cruces_agua_tipo ON cruces_agua (tipo);

COMMENT ON TABLE cruces_agua IS
    'CATÁLOGO DE CONTEXTO (no `sources`, no produce `events`, NO entra al '
    'motor): 5.764 puntos del IGN donde una traza cruza agua — puentes, vados, '
    'badenes, diques, represas. Un vado sobre un tramo es exposición a crecida, '
    'pero no es señal hasta que haya impactos que lo calibren. Se carga con '
    '`cli.py catalogos cargar --catalogo cruces_agua`.';
COMMENT ON COLUMN cruces_agua.tipo IS
    'VADEO / PUENTE / BADEN / DIQUE / REPRESA / MURO DE EMBALSE / PUENTE '
    'COLGANTE / VIADUCTO FERREO, tal cual la capa. El que importa para riesgo '
    'es VADEO: no es una obra sobre el agua sino un paso POR el agua.';
COMMENT ON COLUMN cruces_agua.estado IS
    'TRANSITABLE / NO TRANSITABLE / SIN DATO / SIN INFORMACION, tal cual la '
    'capa. `SIN DATO` (1.281 puntos) NO es `TRANSITABLE`: es una abstención del '
    'relevamiento y se guarda como tal.';
COMMENT ON COLUMN cruces_agua.provincia_origen IS
    'De dónde salió `provincia`: `geom` (contra el polígono de `provincias`, '
    'migración 095), `declarada` (el texto de la capa) o `sin_resolver`. Mismo '
    'criterio que `red_vial.provincia_origen` y `servicios_emergencia`.';
COMMENT ON COLUMN cruces_agua.propiedades IS
    'Todos los campos crudos del `<SchemaData>`: auditable contra el KML '
    'original sin volver a pedirlo.';

CREATE TABLE IF NOT EXISTS tramo_cruce_agua (
    cruce_id    bigint NOT NULL REFERENCES cruces_agua (id) ON DELETE CASCADE,
    tramo_id    bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m double precision NOT NULL,
    PRIMARY KEY (cruce_id, tramo_id)
);
CREATE INDEX IF NOT EXISTS ix_tramo_cruce_agua_tramo ON tramo_cruce_agua (tramo_id);

COMMENT ON TABLE tramo_cruce_agua IS
    'Tramos de `red_vial` a menos de 500 m de un cruce de agua. El radio es '
    'chico a propósito: un cruce o es de ESTE tramo o no es de ninguno, y '
    'ensancharlo le colgaría el vado de un tramo a la ruta paralela — la misma '
    'trampa que resuelve `radio_geom_m = 2000` en el match de eventos.';

-- ------------------------------------------------------------------ puertos_ign

CREATE TABLE IF NOT EXISTS puertos_ign (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    gid         text NOT NULL UNIQUE,
    nombre      text NOT NULL,
    tipo        text,
    nam         text,
    objeto      text,
    fdc         text,
    sag         text,
    geom        geography(POINT, 4326) NOT NULL,
    propiedades jsonb NOT NULL DEFAULT '{}'::jsonb,
    cargado_en  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_puertos_ign_geom ON puertos_ign USING GIST (geom);

COMMENT ON TABLE puertos_ign IS
    'CATÁLOGO DE CONTEXTO (no entra al motor): 160 puertos y muelles de la capa '
    'BB005 del IGN. NO es `puertos_pna`, que es el catálogo de hidrómetros de '
    'Prefectura: uno dice dónde se carga un barco, el otro dónde hay una regla '
    'que mide el río.';
COMMENT ON COLUMN puertos_ign.tipo IS
    '`gna` de la capa (Puerto, Muelle, ...). El nombre completo va en `nombre` '
    '(`fna`) y el corto en `nam`.';

CREATE TABLE IF NOT EXISTS tramo_puerto_ign (
    puerto_id   bigint NOT NULL REFERENCES puertos_ign (id) ON DELETE CASCADE,
    tramo_id    bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m double precision NOT NULL,
    PRIMARY KEY (puerto_id, tramo_id)
);
CREATE INDEX IF NOT EXISTS ix_tramo_puerto_ign_tramo ON tramo_puerto_ign (tramo_id);

COMMENT ON TABLE tramo_puerto_ign IS
    'Tramos de `red_vial` a menos de 5 km de un puerto o muelle del IGN. El '
    'radio es más grande que el de `tramo_cruce_agua` porque acá la pregunta no '
    'es sobre qué tramo ESTÁ el puerto sino qué rutas lo alimentan.';

-- ------------------------------------------------------------- puntos_operativos

CREATE TABLE IF NOT EXISTS puntos_operativos (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clave       text NOT NULL UNIQUE,
    tipo        text NOT NULL,
    nombre      text NOT NULL,
    ruta        text,
    -- De dónde salió el punto. Hoy siempre `curado`: lo puso una persona
    -- mirando un mapa, no un organismo. Se declara para que nadie lo lea como
    -- si fuera relevamiento oficial.
    origen      text NOT NULL DEFAULT 'curado',
    notas       text,
    geom        geography(POINT, 4326) NOT NULL,
    cargado_en  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT puntos_operativos_origen_valido
        CHECK (origen IN ('curado', 'oficial')),
    CONSTRAINT puntos_operativos_tipo_valido
        CHECK (tipo IN ('reten_nieve', 'parada_camiones', 'aduana'))
);

CREATE INDEX IF NOT EXISTS ix_puntos_operativos_geom ON puntos_operativos USING GIST (geom);

COMMENT ON TABLE puntos_operativos IS
    'CATÁLOGO DE CONTEXTO CURADO (no entra al motor): retenes de nieve, paradas '
    'de camiones y aduanas que hoy no publica ningún organismo. `origen` dice '
    'que lo puso una persona: un punto curado y uno relevado no son la misma '
    'afirmación, igual que `red_vial.provincia_origen`.';
COMMENT ON COLUMN puntos_operativos.tipo IS
    '`reten_nieve` (donde la autoridad detiene el tránsito por nieve), '
    '`parada_camiones` o `aduana`. La lista es cerrada por CHECK: sumar un tipo '
    'es una decisión, no un typo.';

CREATE TABLE IF NOT EXISTS tramo_punto_operativo (
    punto_id    bigint NOT NULL REFERENCES puntos_operativos (id) ON DELETE CASCADE,
    tramo_id    bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m double precision NOT NULL,
    PRIMARY KEY (punto_id, tramo_id)
);
CREATE INDEX IF NOT EXISTS ix_tramo_punto_operativo_tramo ON tramo_punto_operativo (tramo_id);

COMMENT ON TABLE tramo_punto_operativo IS
    'Tramos de `red_vial` a menos de 2 km de un punto operativo. Un retén está '
    'SOBRE la ruta: el radio sólo cubre el error de digitalización del punto.';

COMMIT;
