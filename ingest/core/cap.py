"""Helpers CAP 1.2 compartidos por `sources/shn/cap.py` y `sources/smn_cap/fuente.py`.

Solo lo que las dos fuentes hacen IGUAL: el polígono `"lat,lon lat,lon ..."`
de `<cap:polygon>` (CAP publica lat,lon; WKT/GeoJSON quieren lon,lat -- el
error clásico de esta conversión es no invertir el par, y no se ve: un
polígono con los ejes al revés cae en el océano Índico y el evento
simplemente nunca intersecta una ruta, sin ningún error) y el parseo de una
fecha ISO 8601 con offset.

Todo lo que es ESPECIFICO de cada organismo (vocabulario de `msgType`,
detección del centinela del SHN, `certainty`/`severity` del SMN, RFC 822
para el `pubDate` del RSS) se queda en cada fuente: no hay ganancia en
mezclarlo acá, y forzarlo sería inventar una capa de indirección que ninguna
de las dos necesita.
"""

from __future__ import annotations

from datetime import datetime

# CAP 1.2 (OASIS). Ninguna de las dos fuentes ata el parseo a este namespace
# a propósito -- los boletines reales vienen con prefijos y hojas de estilo
# que varían, así que el parseo es namespace-agnóstico por nombre local (ver
# `sources/shn/cap.py:_local` y `sources/smn_cap/fuente.py:_nombre_local`).
# Queda documentado acá como referencia del estándar que se está leyendo.
NS_CAP_1_2 = "urn:oasis:names:tc:emergency:cap:1.2"


def poligono_cap_a_geojson(texto: str | None) -> dict | None:
    """`<cap:polygon>` (`"lat,lon lat,lon ..."`) -> GeoJSON `Polygon`, o `None`.

    **Fail-closed a propósito** (regla del proyecto: nunca inferir
    ubicación): con menos de 3 puntos, una coordenada no numérica o fuera de
    rango (`-90..90` / `-180..180`) devuelve `None` en vez de un polígono
    recortado o un punto solo. CAP exige el anillo cerrado (primer punto ==
    último); si viene abierto se cierra acá, que es determinista y no
    inventa información.
    """
    if not texto or not texto.strip():
        return None

    puntos: list[tuple[float, float]] = []
    for par in texto.split():
        trozos = par.split(",")
        if len(trozos) != 2:
            return None
        try:
            lat, lon = float(trozos[0]), float(trozos[1])
        except ValueError:
            return None
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return None
        puntos.append((lon, lat))

    # Se cierra ANTES de contar: un anillo necesita 3 vértices distintos más
    # el cierre, y un triángulo abierto (3 puntos) es válido, solo le falta
    # el punto de cierre que se agrega acá mismo.
    if len(puntos) < 3:
        return None
    if puntos[0] != puntos[-1]:
        puntos.append(puntos[0])

    return {"type": "Polygon", "coordinates": [[[lon, lat] for lon, lat in puntos]]}


def poligono_cap_a_wkt(texto: str | None) -> str | None:
    """`poligono_cap_a_geojson` -> WKT `POLYGON((lon lat, ...))`, o `None`."""
    geojson = poligono_cap_a_geojson(texto)
    if geojson is None:
        return None
    anillo = geojson["coordinates"][0]
    interior = ", ".join(f"{lon:.6f} {lat:.6f}" for lon, lat in anillo)
    return f"POLYGON(({interior}))"


def fecha_cap(valor: str | None) -> datetime | None:
    """ISO 8601 con offset (lo que CAP exige para `sent`/`onset`/`expires`).

    Devuelve `None` ante cualquier cosa que no parsee, sin loguear: cada
    fuente decide si eso es una anomalía que hay que avisar (`shn`, cuyo
    `sent` no tiene otro formato posible) o un paso esperado de una cascada
    más amplia (`smn_cap`, que después intenta RFC 822 para el `pubDate`
    del RSS).
    """
    if not valor:
        return None
    limpio = " ".join(str(valor).split()).strip()
    if not limpio:
        return None
    try:
        return datetime.fromisoformat(limpio.replace("Z", "+00:00"))
    except ValueError:
        return None


__all__ = [
    "NS_CAP_1_2",
    "fecha_cap",
    "poligono_cap_a_geojson",
    "poligono_cap_a_wkt",
]
