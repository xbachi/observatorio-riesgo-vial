"""Límites esquemáticos de Natural Earth para el piloto aislado, sin descargar el WFS."""
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from core.db import obtener_conexion, url_base_datos
from sources.red_vial.provincias import construir_partes


def anillos(camino):
    # Formato cerrado de ops/cartografia.py, con pares de deltas en milésimas.
    for parte in camino.split("Z"):
        if not parte:
            continue
        if not re.fullmatch(r"M-?\d+ -?\d+l-?\d+ -?\d+( -?\d+ -?\d+)*", parte):
            raise ValueError("Cambió el formato del fondo cartográfico")
        valores = iter(map(int, re.findall(r"-?\d+", parte)))
        x = y = 0
        puntos = []
        for dx, dy in zip(valores, valores):
            x += dx
            y += dy
            puntos.append([x / 1000 - 80, -y / 1000 - 20])
        if puntos[0] != puntos[-1]:
            raise ValueError("Contorno abierto")
        yield puntos


def main():
    origen = urlparse(url_base_datos())
    if (origen.hostname != "127.0.0.1" or origen.path != "/observatorio_piloto"
            or origen.query or origen.fragment):
        raise SystemExit("Sólo se permite la base local del piloto")
    fondo = Path(__file__).resolve().parents[1] / "web/public/cartografia/referencia-v1.json"
    provincias = json.loads(fondo.read_text())["provincias"]
    if len(provincias) != 24:
        raise ValueError("Se necesitan los 24 distritos del fondo de referencia")
    with obtener_conexion() as con, con.cursor() as cur:
        cur.execute("""SELECT current_database()='observatorio_piloto'
                   AND NOT EXISTS (SELECT FROM provincias)
                   AND NOT EXISTS (SELECT FROM provincias_partes)
                   AND EXISTS (SELECT FROM sources WHERE clave='demo_piloto') AS piloto""")
        if not cur.fetchone()["piloto"]:
            raise SystemExit("Se necesita el piloto recién inicializado")
        for indice, (nombre, camino) in enumerate(provincias.items()):
            # Las claves sintéticas impiden confundir esta muestra con el catálogo del IGN.
            geojson = json.dumps({"type": "MultiLineString", "coordinates": list(anillos(camino))})
            cur.execute("""
                INSERT INTO provincias (in1, nombre, geom)
                VALUES (%s, %s, ST_Multi(ST_BuildArea(ST_Node(ST_GeomFromGeoJSON(%s))))::geography)
            """, (f"demo-{indice}", nombre, geojson))
        construir_partes(cur)
        cur.execute("""SELECT count(DISTINCT in1) AS n FROM provincias_partes""")
        if cur.fetchone()["n"] != 24:
            raise ValueError("Faltan contornos de la simulación")


if __name__ == "__main__":
    main()
