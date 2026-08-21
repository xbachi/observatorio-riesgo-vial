"""Catálogo de subcuencas pluviométricas del INA: los 274 polígonos.

    GET https://alerta.ina.gob.ar/geoserver/public2/ows
        ?service=WFS&version=2.0.0&request=GetFeature
        &typeNames=public2:areas_pluvio&outputFormat=application/json

Es un catálogo ESTÁTICO, como `volcanes` o `presas`: se carga a mano con
`cli.py subcuencas cargar` y no participa del scheduler.

POR QUÉ LA GEOMETRÍA SALE DE ACÁ Y NO DE `timeseries_areal`
===========================================================
La serie (`public2:timeseries_areal`, la que lee `sources/ina_pma/fuente.py`)
trae los mismos 274 polígonos EMBEBIDOS, así que en teoría alcanzaría con esa
capa. En la práctica no: pedida con geometría no termina (>300 s, medido
2026-08-21) y la vista **no acepta `startIndex`** (HTTP 400), así que tampoco se
puede paginar. `areas_pluvio` devuelve los mismos polígonos en 4 s y 17,7 MB.

El pegamento es `areas_pluvio.sitecode` = `timeseries_areal.area_id`, verificado
el 2026-08-21: cruzan **274 de 274**. NO es `id_anterior`, que cruza en 4.

LO QUE ESTE CATÁLOGO APORTA, Y ES LO ÚNICO ARGENTINO DE LA PMA
==============================================================
La lluvia que se promedia sobre estos polígonos es un producto GLOBAL (CPC de la
NOAA, ver `fuente.py`). Lo que no se puede replicar desde afuera es la división
en subcuencas operativas de la autoridad nacional: qué cuenta como "cuenca
media y alta del Salado" lo decide el INA, no un satélite.
"""

from __future__ import annotations

import json
import logging

from core.db import obtener_conexion
from core.geoservicios import wfs_getfeature
from core.http import cliente

log = logging.getLogger(__name__)

URL_WFS = "https://alerta.ina.gob.ar/geoserver/public2/ows"
CAPA_AREAS = "public2:areas_pluvio"


SQL_UPSERT = """
INSERT INTO subcuencas_pma (sitecode, nombre, area_km2, geom, actualizado_en)
VALUES (%(sitecode)s, %(nombre)s, %(area_km2)s,
        ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s::text), 4326))::geography,
        now())
ON CONFLICT (sitecode) DO UPDATE SET
    nombre         = EXCLUDED.nombre,
    area_km2       = EXCLUDED.area_km2,
    geom           = EXCLUDED.geom,
    actualizado_en = now()
RETURNING (xmax = 0) AS insertada
"""

# El cruce con la red. `ST_Intersects` sobre `geography` y SIN cast a
# `geometry`: el cast anula el índice GiST (ver CLAUDE.md; un cartesiano de
# 20.345 x 274 no termina). `principal` es la subcuenca con la que el tramo
# solapa más — un tramo de 10 km puede cruzar una divisoria de aguas.
#
# NO hay fallback por cercanía, al revés que `tramo_zona_smn`: un tramo fuera de
# toda subcuenca está fuera, y darle la más cercana afirmaría que la lluvia de
# la cuenca vecina le llega, que es lo que una divisoria de aguas niega.
SQL_TRAMOS = """
TRUNCATE tramo_subcuenca;

INSERT INTO tramo_subcuenca (tramo_id, sitecode, principal, calculado_en)
SELECT p.tramo_id, p.sitecode,
       p.sitecode = first_value(p.sitecode) OVER (
           PARTITION BY p.tramo_id ORDER BY p.solape DESC, p.sitecode
       ),
       now()
FROM (
    SELECT t.id AS tramo_id, s.sitecode,
           ST_Length(ST_Intersection(t.geom::geometry, s.geom::geometry)) AS solape
      FROM red_vial t
      JOIN subcuencas_pma s ON ST_Intersects(t.geom, s.geom)
) p
"""


def cargar_subcuencas(dry_run: bool = False) -> dict:
    """Baja los polígonos, los guarda y reconstruye el cruce con `red_vial`."""
    # WFS **1.0.0**, y no 2.0.0, por una razon medida: este GeoServer rechaza
    # `startIndex` con HTTP 400 en las dos capas de la PMA, y el dialecto 2.0.0
    # de `wfs_getfeature` lo manda SIEMPRE, tambien en la primera pagina. El
    # 1.0.0 pide `typeName`/`maxFeatures` de una sola vez, que es justo lo que
    # esta capa acepta: 274 poligonos, 17,7 MB, 3,2 s (medido 2026-08-21).
    # `maxFeatures` va holgado a proposito -- si algun dia son mas de 274, se
    # quiere que entren todas y no que se corte en silencio.
    with cliente("ina_pma") as cli:
        geojson = wfs_getfeature(cli, URL_WFS, CAPA_AREAS, version="1.0.0", pagina=5000)
    features = list(geojson.get("features") or [])
    log.info("subcuencas: %d polígonos en %s", len(features), CAPA_AREAS)

    filas = []
    sin_geom = 0
    for f in features:
        p = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom or p.get("sitecode") is None:
            sin_geom += 1
            continue
        filas.append({
            "sitecode": int(p["sitecode"]),
            "nombre": (p.get("nombre") or "").strip() or None,
            "area_km2": p.get("area_km2"),
            "geom": json.dumps(geom),
        })

    if dry_run:
        return {"features": len(features), "sin_geometria": sin_geom,
                "escritas": 0, "nuevas": 0, "tramos": 0, "dry_run": True}

    with obtener_conexion() as con, con.cursor() as cur:
        # El cruce contra los 20.345 tramos pasa del statement_timeout de 30 s
        # de la base. Es la misma excepción declarada que
        # `core.probabilidad.reconstruir_match`: se sube LOCAL, no global.
        cur.execute("SET LOCAL statement_timeout = '900s'")
        nuevas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                nuevas += 1
        cur.execute(SQL_TRAMOS)
        cur.execute("SELECT count(*) c, count(DISTINCT tramo_id) t FROM tramo_subcuenca")
        r = cur.fetchone()
        con.commit()

    return {"features": len(features), "sin_geometria": sin_geom,
            "escritas": len(filas), "nuevas": nuevas,
            "pares": r["c"], "tramos": r["t"], "dry_run": False}


__all__ = ["CAPA_AREAS", "URL_WFS", "cargar_subcuencas"]
