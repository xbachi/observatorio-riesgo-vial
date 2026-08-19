-- 101_peligros_geologicos.sql
--
-- Catálogo `peligros_geologicos` + `tramo_peligro`: MISMO PATRÓN que
-- `volcanes`/`tramo_volcan` (087) y `presas`/`tramo_presa` (090). Cuatro
-- capas del WFS público de SEGEMAR (mismo host que ya usa
-- `sources/segemar/carga.py`, sin token):
--
--   sigam:PeligrosidadMovimientosLadera  ( 321 features, deslizamientos/flujos)
--   sigam:PeligroInundaciones            ( 956 features)
--   sigam:PeligroSismos                  (  96 features)
--   sigam:PeligroErosionHidrica          (  84 features)
--
-- QUÉ ES Y QUÉ NO ES (verificado bajando las 4 capas completas, 2026-08-19):
-- son INVENTARIOS HISTÓRICOS DE EVENTOS OCURRIDOS -- fichas con
-- `fecha_inicio`/`fecha_fin`, `tipo_movimiento`/`tipos_mov_ladera`, `causas`,
-- `provincia`, `localidad`, `muertos`, `heridos`, `volumen`,
-- `velocidad_cualitativa`, etc. -- geolocalizados como PUNTOS. Ninguna capa
-- trae un campo de vigencia ni de "estado actual": el registro más viejo es
-- de 1939 (Mendoza, PeligroInundaciones) y el más nuevo no cambia entre
-- corridas, porque no hay corridas -- es un catálogo, no un feed. **NO son
-- superficies de susceptibilidad** (no delimitan un área de peligro, son un
-- punto por evento histórico) **ni una amenaza vigente**: por eso esto NO es
-- una `source` del pipeline (no hay `frecuencia_minutos` que tenga sentido)
-- y nada de lo que salga de acá puede terminar en `observations`/`events`.
-- Muchos `fecha_inicio`/`fecha_fin` vienen vacíos o como `"//"` -- el mismo
-- defecto que la capa equivalente de SINAME -- y se guardan NULL, nunca se
-- inventa una fecha (`sources/segemar/peligros.py::_parsear_fecha`).
--
-- PARA QUÉ SIRVE: como PRIOR ESTÁTICO por tramo -- "este tramo de `red_vial`
-- tuvo N deslizamientos/inundaciones/sismos/procesos de erosión históricos a
-- menos de X km" -- igual que `tramo_volcan` y `tramo_presa`. `tramo_peligro`
-- guarda la distancia real; la agregación por tipo queda para quien la
-- consuma. Fuera de alcance acá (a propósito, ver tarea): cablear esto como
-- señal de `core/probabilidad.py`. Un fenómeno nuevo en el motor exige
-- vocabulario cerrado, procedencia declarada y calibración contra
-- `impactos`; esto es sólo el catálogo. Ver
-- ingest/sources/segemar/FUENTE.md.
--
-- REEMPLAZA A SINAME EN "REMOCIÓN EN MASA": `docs/catalogo_siname.md` (§3)
-- tenía anotada `Peligro_RemocionenMasa` (467 registros, portal MinSeg, RES.
-- 225/2023, requiere token) como "candidata" para el mismo prior, con la
-- nota "preferir el WFS público de SEGEMAR si publica las mismas capas".
-- Sí las publica -- `sigam:PeligrosidadMovimientosLadera` es la misma
-- familia de datos (SEGEMAR es la fuente primaria; SINAME la reproduce) --
-- así que el sector "remoción en masa" deja de depender de la credencial de
-- SINAME. Los conteos no coinciden 1:1 (321 acá vs 467 en SINAME: distintas
-- capas -- SINAME junta `Peligro_RemocionenMasa` + `PeligroDeslizPlanar` +
-- `PeligroDeslizRotacional` + `Peligrosidad_Movimientos_de_Ladera` en un
-- registro más amplio, ver `docs/catalogo_siname.md` línea 82) y no se
-- concilian en esta migración: lo que importa es que el sector ya no
-- necesita el canal protegido para tener UN prior público de remoción en
-- masa.

CREATE TABLE IF NOT EXISTS peligros_geologicos (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Nombre corto de la capa SEGEMAR de origen (sin el prefijo `sigam:`,
    -- ver CAPAS en sources/segemar/peligros.py), p. ej.
    -- 'PeligrosidadMovimientosLadera'.
    capa             text NOT NULL,

    -- Id del feature GML tal cual lo devuelve el WFS (`feature["id"]`, p.
    -- ej. 'PeligroSismos.1' o 'PeligroInundaciones.fid-60e8e40d...'): es la
    -- única clave uniforme entre las 4 capas -- dos de ellas exponen
    -- `objectid`/`id` como propiedad y las otras dos no exponen NINGÚN
    -- campo de id en `properties` (tienen clave primaria interna del
    -- GeoServer, no publicada como atributo). El id de feature siempre
    -- existe y es único dentro de la capa.
    id_externo       text NOT NULL,

    -- `tipo`/`tipo_movimiento` (o `tipo_erosion` en PeligroErosionHidrica) de
    -- la ficha original, sin normalizar a un vocabulario cerrado: es
    -- catálogo, no señal del motor -- no hace falta un enum acá.
    tipo             text,
    subtipo          text,

    provincia        text,
    localidad        text,

    -- NULL cuando la ficha trae fecha vacía o basura ("//", "/7/2004" sin
    -- día). Nunca se infiere: regla dura del proyecto (ver CLAUDE.md, "LLM:
    -- ... Nunca inferir km ni horarios" -- mismo criterio para fechas acá).
    ocurrido_desde   timestamptz,
    ocurrido_hasta   timestamptz,

    -- Resto de los campos de la ficha (causas, muertos, heridos, volumen,
    -- velocidad_cualitativa, daños, etc.), sin normalizar: auditable contra
    -- el WFS original sin volver a pedirlo. Distinto por capa (cada una
    -- tiene su propio conjunto de columnas en SEGEMAR).
    propiedades      jsonb NOT NULL DEFAULT '{}'::jsonb,

    geom             geography(POINT, 4326) NOT NULL,
    cargado_en       timestamptz NOT NULL DEFAULT now(),

    UNIQUE (capa, id_externo)
);

CREATE INDEX IF NOT EXISTS ix_peligros_geologicos_geom
    ON peligros_geologicos USING GIST (geom);

COMMENT ON TABLE peligros_geologicos IS
    'Catálogo ESTÁTICO (no `sources`, no corrida periódica): inventario '
    'histórico de eventos geológicos de SEGEMAR (movimientos de ladera, '
    'inundaciones, sismos, erosión hídrica), 4 capas WFS públicas sin token. '
    'Es un registro de HECHOS PASADOS, no una amenaza vigente ni una '
    'superficie de susceptibilidad: nada de esto entra a `observations`/'
    '`events`. Se carga con `cli.py peligros cargar`, igual que '
    '`volcanes`/`presas`. Ver ingest/sources/segemar/FUENTE.md.';

COMMENT ON COLUMN peligros_geologicos.ocurrido_desde IS
    'Parseado de `fecha_inicio` sólo si es una fecha real (día/mes/año '
    'completos); "//", vacío o incompleto ("/7/2004") quedan NULL. Nunca se '
    'inventa un día o mes faltante.';

CREATE TABLE IF NOT EXISTS tramo_peligro (
    peligro_id   bigint NOT NULL REFERENCES peligros_geologicos (id) ON DELETE CASCADE,
    tramo_id     bigint NOT NULL REFERENCES red_vial (id) ON DELETE CASCADE,
    distancia_m  double precision NOT NULL,
    PRIMARY KEY (peligro_id, tramo_id)
);

CREATE INDEX IF NOT EXISTS ix_tramo_peligro_tramo ON tramo_peligro (tramo_id);

COMMENT ON TABLE tramo_peligro IS
    'Tramos de `red_vial` a menos de RADIO_TRAMO_PELIGRO_M (ver '
    'sources/segemar/peligros.py, medido por tipo de capa) de un evento del '
    'catálogo `peligros_geologicos`. Poblada por `cli.py peligros cargar` '
    'con ST_DWithin, no por trigger: catálogo estático contra red fija, se '
    'recalcula a demanda (p. ej. después de un `red-vial cargar`), no en '
    'cada corrida.';
