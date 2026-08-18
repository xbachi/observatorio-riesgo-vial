-- 098_puertos_pna.sql
--
-- EL CATÁLOGO DE PUERTOS, SEPARADO DE LA MEDICIÓN.
--
-- ===========================================================================
-- QUÉ PROBLEMA RESUELVE
-- ===========================================================================
-- `alturas_pna` (migración 089) guarda en la misma fila dos cosas de naturaleza
-- distinta: **dónde está el puerto** (nombre, río, coordenadas, umbrales de
-- alerta y evacuación) y **cuánto midió** (registro, variación, estado, cuándo).
--
-- La segunda cambia cada hora. La primera no cambia casi nunca — y es la única
-- que hace falta para saber QUÉ tramos vigila cada puerto. Mezcladas, un corte
-- de la credencial SINAME se lleva las dos: la geografía queda irreconstruible
-- junto con las lecturas, cuando en realidad cabía en 14 kB de JSON.
--
-- Es la misma separación que `CLAUDE.md` exige entre medición, hecho reportado
-- e inferencia, aplicada un nivel más abajo: **el catálogo no es la medición**.
--
-- ===========================================================================
-- LO QUE SE GANA
-- ===========================================================================
-- El catálogo queda congelado en `ingest/config/catalogos/pna_puertos.json` y se
-- carga sin credencial (`cli.py catalogos cargar --catalogo pna_puertos`). Las
-- lecturas siguen necesitándola, y eso se dice sin adornarlo.
--
-- 90 puertos, 86 con umbral de alerta, los 90 con coordenadas — verificado al
-- congelarlo el 2026-08-18.
--
-- `alturas_pna` NO se toca: sigue guardando su copia de los campos del puerto
-- tal como los publica la capa en cada lectura. Borrar esas columnas sería
-- reescribir el crudo de lo que la fuente dijo, y eso no se hace.

CREATE TABLE IF NOT EXISTS puertos_pna (
    id_externo   text PRIMARY KEY,
    estacion     text NOT NULL,
    rio          text,
    pais         text NOT NULL DEFAULT 'AR',
    geom         geography(Point, 4326),
    -- Umbrales que publica la propia Prefectura por puerto. `NULL` es "no lo
    -- informa", que NO es lo mismo que cero: `sources/pna/umbrales.py` se
    -- abstiene cuando falta, en vez de suponer.
    alerta       numeric(10,3),
    evacuacion   numeric(10,3),
    cargado_en   timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE puertos_pna IS
    'CATALOGO de los 90 puertos de Prefectura: donde esta cada uno y con que '
    'umbrales. Separado de `alturas_pna`, que es la MEDICION y cambia cada hora. '
    'Se carga desde ingest/config/catalogos/pna_puertos.json SIN credencial '
    'SINAME. Ver migracion 098 y docs/independencia_siname.md.';

COMMENT ON COLUMN puertos_pna.alerta IS
    'Umbral de alerta en metros, tal cual lo publica Prefectura. NULL = no lo '
    'informa, y NULL no es cero.';

CREATE INDEX IF NOT EXISTS ix_puertos_pna_geom ON puertos_pna USING gist (geom);
