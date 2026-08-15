"""Utilidades geograficas: corredores, bboxes, muestreo y distancias.

No usamos pyproj: las distancias se calculan con haversine y las
interpolaciones con una aproximacion metrica local (factor cos(lat)).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

RADIO_TIERRA_KM = 6371.0088

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_CORREDORES = DIR_CONFIG / "corredores.yaml"

# La API de TomTom rechaza bboxes de mas de 10.000 km2 (ver sources/tomtom/MAPEO.md).
AREA_MAX_BBOX_TOMTOM_KM2 = 10_000.0


@dataclass(frozen=True)
class Corredor:
    id: str
    nombre: str
    rutas: tuple[str, ...] = ()
    bboxes: tuple[dict, ...] = ()
    # cajas chicas (<= 10.000 km2) pegadas a la traza, para consultar TomTom
    tomtom_bboxes: tuple[dict, ...] = ()
    # lista de lineas; cada linea es una lista de (lon, lat)
    traza: tuple[tuple[tuple[float, float], ...], ...] = ()
    activo: bool = True


def area_bbox_km2(bbox: dict) -> float:
    """Area aproximada del bbox en km2 (alto x ancho medido con haversine)."""
    lat_media = (bbox["lat_min"] + bbox["lat_max"]) / 2
    alto = haversine_km(bbox["lat_min"], bbox["lon_min"], bbox["lat_max"], bbox["lon_min"])
    ancho = haversine_km(lat_media, bbox["lon_min"], lat_media, bbox["lon_max"])
    return alto * ancho


def cargar_corredores(ruta: Path | str | None = None) -> list[Corredor]:
    """Lee los corredores desde el yaml (fuente de verdad editable)."""
    archivo = Path(ruta) if ruta else RUTA_CORREDORES
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}
    corredores: list[Corredor] = []
    for item in datos.get("corredores", []):
        lineas = tuple(
            tuple((float(p[0]), float(p[1])) for p in linea)
            for linea in item.get("traza", [])
        )
        cajas_tomtom = tuple(item.get("tomtom_bboxes", []))
        for idx, caja in enumerate(cajas_tomtom):
            area = area_bbox_km2(caja)
            if area > AREA_MAX_BBOX_TOMTOM_KM2:
                raise ValueError(
                    f"corredor {item['id']}: tomtom_bboxes[{idx}] mide {area:.0f} km2 "
                    f"y TomTom rechaza mas de {AREA_MAX_BBOX_TOMTOM_KM2:.0f} km2. "
                    "Partila en cajas mas chicas en config/corredores.yaml."
                )
        corredores.append(
            Corredor(
                id=item["id"],
                nombre=item.get("nombre", item["id"]),
                rutas=tuple(item.get("rutas", [])),
                bboxes=tuple(item.get("bboxes", [])),
                tomtom_bboxes=cajas_tomtom,
                traza=lineas,
                activo=bool(item.get("activo", True)),
            )
        )
    return corredores


@lru_cache(maxsize=1)
def _corredores_cacheados() -> tuple[Corredor, ...]:
    return tuple(cargar_corredores())


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia sobre la esfera entre dos puntos, en kilometros."""
    rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
    dlat = rlat2 - rlat1
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2) ** 2
    return 2 * RADIO_TIERRA_KM * math.asin(min(1.0, math.sqrt(a)))


def bbox_contiene(bbox: dict, lat: float, lon: float) -> bool:
    """True si el punto cae dentro del bbox (limites inclusivos)."""
    return (
        bbox["lat_min"] <= lat <= bbox["lat_max"]
        and bbox["lon_min"] <= lon <= bbox["lon_max"]
    )


def corredores_para_punto(lat: float, lon: float, corredores=None) -> list[str]:
    """Ids de corredores cuyos bboxes contienen el punto."""
    lista = corredores if corredores is not None else _corredores_cacheados()
    return [c.id for c in lista if c.activo and any(bbox_contiene(b, lat, lon) for b in c.bboxes)]


def _bbox_a_caja(bbox: dict) -> tuple[float, float, float, float]:
    # (minx, miny, maxx, maxy) en (lon, lat)
    return (bbox["lon_min"], bbox["lat_min"], bbox["lon_max"], bbox["lat_max"])


def corredores_para_geom(geom, corredores=None) -> list[str]:
    """Ids de corredores cuyos bboxes intersectan la geometria shapely."""
    from shapely.geometry import box

    lista = corredores if corredores is not None else _corredores_cacheados()
    ids: list[str] = []
    for c in lista:
        if not c.activo:
            continue
        if any(geom.intersects(box(*_bbox_a_caja(b))) for b in c.bboxes):
            ids.append(c.id)
    return ids


def _interpolar(p1: tuple[float, float], p2: tuple[float, float], frac: float) -> tuple[float, float]:
    """Interpolacion lineal en (lon, lat). Valida a escala de decenas de km."""
    return (p1[0] + (p2[0] - p1[0]) * frac, p1[1] + (p2[1] - p1[1]) * frac)


def puntos_de_muestreo(traza, cada_km: float = 50.0) -> list[tuple[float, float]]:
    """Puntos (lat, lon) espaciados ~`cada_km` a lo largo de la traza.

    `traza` puede ser una linea (lista de [lon, lat]) o una lista de lineas.
    Siempre incluye el primer y el ultimo punto de cada linea.
    """
    if not traza:
        return []
    # normalizar a lista de lineas
    primero = traza[0]
    lineas = traza if isinstance(primero[0], (list, tuple)) else [traza]

    puntos: list[tuple[float, float]] = []
    for linea in lineas:
        vertices = [(float(p[0]), float(p[1])) for p in linea]
        if not vertices:
            continue
        puntos.append((vertices[0][1], vertices[0][0]))
        acumulado = 0.0
        for a, b in zip(vertices, vertices[1:]):
            tramo = haversine_km(a[1], a[0], b[1], b[0])
            if tramo <= 0:
                continue
            recorrido = 0.0
            while acumulado + (tramo - recorrido) >= cada_km:
                falta = cada_km - acumulado
                recorrido += falta
                frac = recorrido / tramo
                lon, lat = _interpolar(a, b, frac)
                puntos.append((lat, lon))
                acumulado = 0.0
            acumulado += tramo - recorrido
        ultimo = (vertices[-1][1], vertices[-1][0])
        if puntos[-1] != ultimo:
            puntos.append(ultimo)
    return puntos


_RE_RUTA = re.compile(
    r"""(?ix)
    \b(
        ruta\s+nacional | ruta\s+provincial | autopista |
        rn | rp | au | ruta
    )\s*[\-\.\s]*n?[°º]?\s*(\d{1,3})([a-z]?)\b
    """
)

_PREFIJOS = {
    "ruta nacional": "RN",
    "rn": "RN",
    "ruta provincial": "RP",
    "rp": "RP",
    "autopista": "AU",
    "au": "AU",
    # "Ruta 9" a secas se asume nacional
    "ruta": "RN",
}


def normalizar_ruta(texto: str | None) -> str | None:
    """'RN 9', 'Ruta Nacional 9', 'rn9' -> 'RN9'. Devuelve None si no matchea."""
    if not texto:
        return None
    m = _RE_RUTA.search(texto)
    if not m:
        limpio = re.sub(r"\s+", "", texto).upper()
        return limpio or None
    prefijo = _PREFIJOS.get(m.group(1).lower().strip(), m.group(1).upper())
    numero = str(int(m.group(2)))
    sufijo = (m.group(3) or "").upper()
    return f"{prefijo}{numero}{sufijo}"
