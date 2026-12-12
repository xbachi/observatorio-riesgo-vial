"""Regenera el mapa base de referencia con el entorno de ingest y sin red.

Usa los GeoJSON de https://github.com/nvkelso/natural-earth-vector/tree/master/geojson
en el directorio indicado, con el nombre ne_10m_<capa>.geojson. Natural Earth
es de dominio público. Este fondo esquemático sirve para orientarse. La base
operativa resuelve la pertenencia a provincia y zona con IGN y SMN.
"""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from shapely import box, make_valid, unary_union
from shapely.geometry import shape

SALIDA = Path(__file__).resolve().parents[1] / "web/public/cartografia/referencia-v1.json"
MARCO = box(-106, -66, -22, -9)
AREA = box(-78, -57, -49, -19)
PAISES = {"ARG", "BOL", "BRA", "CHL", "PRY", "PER", "URY", "FLK"}
FIRMAS = {
    "admin_1_states_provinces": "22d0e3ad85eb3e27",
    "bathymetry_K_200": "5c6c182da8608153",
    "bathymetry_J_1000": "fa30219901dd4de3",
    "glaciated_areas": "04fd2303d5f0ece2",
    "lakes": "2d036f53dedec578",
    "populated_places_simple": "fd3fa867a320cbd5",
    "rivers_lake_centerlines": "bb854a900ecbd3b4",
    "roads": "66a0c7b438e92fd1",
}


def elementos(raiz, capa):
    datos = (raiz / f"ne_10m_{capa}.geojson").read_bytes()
    if not hashlib.sha256(datos).hexdigest().startswith(FIRMAS[capa]):
        raise ValueError(f"El archivo {capa} cambió de edición. Revisar la capa.")
    for f in json.loads(datos)["features"]:
        p = f["properties"]
        if capa in ("admin_1_states_provinces", "populated_places_simple") and p["adm0_a3"] not in PAISES:
            continue
        if capa == "roads" and p["continent"] != "South America":
            continue
        g = shape(f["geometry"])
        if g.is_empty or not MARCO.intersects(g):
            continue
        if not g.is_valid:
            g = make_valid(g)
        yield p, g.intersection(MARCO)


def linea(coords, cerrar=False):
    """Milésimas de grado relativas a 80° O, 20° S. SVG con deltas enteros."""
    pares = iter((round((x + 80) * 1000), round((-y - 20) * 1000)) for x, y in coords)
    x, y = next(pares)
    partes = [f"M{x} {y}l"]
    for a, b in pares:
        if (a, b) != (x, y):
            partes.append(f"{a - x} {b - y}")
        x, y = a, b
    if len(partes) == 1:
        return ""
    return partes[0] + " ".join(partes[1:]) + ("Z" if cerrar else "")


def camino(g):
    if g.is_empty:
        return ""
    if g.geom_type == "Polygon":
        if g.area < 0.0003:
            return ""
        return linea(g.exterior.coords, True) + "".join(linea(c.coords, True) for c in g.interiors)
    if g.geom_type == "LineString":
        return linea(g.coords)
    return "".join(camino(x) for x in getattr(g, "geoms", []))


def generar(raiz):
    provincias, estados, vecinos = {}, defaultdict(list), []
    for p, g in elementos(raiz, "admin_1_states_provinces"):
        iso = p["adm0_a3"]
        estados[iso].append(g)
        if iso == "ARG":
            nombre = {
                "AR-C": "Ciudad Autónoma de Buenos Aires",
                "AR-V": "Tierra del Fuego, Antártida e Islas del Atlántico Sur",
            }.get(p["iso_3166_2"], p["name_es"])
            provincias[nombre] = camino(g.simplify(0.008))
        elif g.intersects(AREA):
            vecinos.append(camino(g.boundary.simplify(0.025)))
    if len(provincias) != 24:
        raise ValueError("Incompleto el catálogo de provincias")
    paises = {k: camino(unary_union(v).simplify(0.009 if k in {"ARG", "CHL", "FLK"} else 0.018))
              for k, v in estados.items()}
    rutas, secundarias, rios, afluentes = [], [], [], []
    for capa, mayores, menores in (("roads", rutas, secundarias), ("rivers_lake_centerlines", rios, afluentes)):
        for p, g in elementos(raiz, capa):
            if p["scalerank"] <= 4:
                mayores.append(camino(g.simplify(0.012 if g.intersects(AREA) else 0.05)))
            elif g.intersects(AREA):
                menores.append(camino(g.simplify(0.018)))
    ciudades = []
    for p, g in elementos(raiz, "populated_places_simple"):
        if (g.intersects(AREA) or p["min_zoom"] <= 4) and p["adm0_a3"] != "FLK":
            ciudades.append([p["name"], round(g.x, 4), round(g.y, 4), p["min_zoom"], p["pop_max"], p["adm0_a3"]])
    ciudades.sort(key=lambda ciudad: (-ciudad[4], ciudad[0]))

    def fondo(capa, tolerancia):
        return "".join(camino(g.simplify(tolerancia)) for _, g in elementos(raiz, capa))

    return dict(paises=paises, provincias=provincias, vecinos="".join(vecinos), ciudades=ciudades,
                rutas="".join(rutas), secundarias="".join(secundarias),
                rios="".join(rios), afluentes="".join(afluentes),
                hielos=fondo("glaciated_areas", 0.025), lagos=fondo("lakes", 0.012),
                plataforma=fondo("bathymetry_K_200", 0.06), profundo=fondo("bathymetry_J_1000", 0.06))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directorio", type=Path)
    opciones = parser.parse_args()
    base = generar(opciones.directorio)
    SALIDA.parent.mkdir(exist_ok=True, parents=True)
    SALIDA.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(SALIDA, SALIDA.stat().st_size, "bytes")
