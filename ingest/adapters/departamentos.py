"""Departamentos del IGN (`ign:departamento`), capa publica sin credencial.

Mismo patron y mismo servidor que `sources/red_vial/provincias.py` (migracion
095): WFS del IGN, upsert por `in1` (codigo INDEC).

Hacen falta porque la fuente C de las bases historicas no tiene coordenada: su
unidad espacial ES el departamento, y sin el poligono no hay forma de decir
donde paso un evento de 1985 mas alla del nombre.

    uv run cli.py departamentos cargar [--dry-run]
"""

from __future__ import annotations

import json
import logging

from core.geoservicios import wfs_getfeature
from core.http import cliente

log = logging.getLogger(__name__)

URL_WFS = "https://wms.ign.gob.ar/geoserver/ows"
CAPA = "ign:departamento"

SQL_UPSERT = """
INSERT INTO departamentos (in1, nombre, provincia_in1, provincia_nombre, geom)
VALUES (%s, %s, %s, %s, ST_Multi(ST_GeomFromGeoJSON(%s))::geography)
ON CONFLICT (in1) DO UPDATE SET
    nombre = EXCLUDED.nombre,
    provincia_in1 = EXCLUDED.provincia_in1,
    provincia_nombre = EXCLUDED.provincia_nombre,
    geom = EXCLUDED.geom,
    cargado_en = now()
"""


def descargar() -> list[dict]:
    """Baja la capa entera. ~530 features. Reusa la politica HTTP de `red_vial`:
    es el MISMO servidor del IGN que ya usa `provincias`."""
    with cliente("red_vial") as cli:
        coleccion = wfs_getfeature(cli, URL_WFS, CAPA, srsName="EPSG:4326")
    rasgos = coleccion.get("features") or []
    log.info("departamentos: %d features de %s", len(rasgos), CAPA)
    return rasgos


def cargar(cur, features: list[dict], *, dry_run: bool = False) -> dict:
    """Escribe los poligonos. Descarta la feature sin geometria o sin `in1`.

    No se inventa el `in1` a partir del nombre: un departamento sin codigo es un
    departamento que no vamos a poder cruzar con nada, y meterlo con una clave
    fabricada lo hace parecer utilizable.
    """
    escritas = descartadas = 0
    motivos: dict[str, int] = {}
    cur.execute("SELECT in1, nombre FROM provincias")
    provincias = {r["in1"]: r["nombre"] for r in cur.fetchall()}

    def descartar(motivo: str) -> None:
        nonlocal descartadas
        descartadas += 1
        motivos[motivo] = motivos.get(motivo, 0) + 1

    for f in features:
        props = f.get("properties") or {}
        geom = f.get("geometry")
        if not geom:
            descartar("sin_geometria")
            continue
        in1 = str(props.get("in1") or props.get("IN1") or "").strip()
        if not in1:
            descartar("sin_in1")
            continue
        nombre = str(props.get("nam") or props.get("nombre") or "").strip()
        if not nombre:
            descartar("sin_nombre")
            continue
        # El `in1` del departamento es provincia(2) + departamento(3). La
        # provincia se resuelve contra la tabla `provincias` por ese prefijo y
        # NO con `fna`, que trae "Partido de Saladillo" -- el nombre del propio
        # departamento con su tratamiento, no el de la provincia.
        prov_in1 = in1[:2] if len(in1) >= 5 else None
        prov_nom = provincias.get(prov_in1)
        if prov_in1 and prov_nom is None:
            descartar("provincia_desconocida")
            continue
        if not dry_run:
            cur.execute(SQL_UPSERT, (in1, nombre, prov_in1, prov_nom, json.dumps(geom)))
        escritas += 1

    total = None
    if not dry_run:
        cur.execute("SELECT count(*) AS n FROM departamentos")
        total = cur.fetchone()["n"]
    return {
        "recibidas": len(features),
        "escritas": escritas,
        "descartadas": descartadas,
        "motivos": motivos,
        "en_tabla": total,
    }
