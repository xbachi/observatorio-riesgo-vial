"""Utilidades geograficas: corredores, bboxes, muestreo y distancias.

No usamos pyproj: las distancias se calculan con haversine y las
interpolaciones con una aproximacion metrica local (factor cos(lat)).
"""

from __future__ import annotations

import math
import os
import re
import unicodedata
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
    )
    [\s\-\.]*
    # "N", "N°", "N.º", "Nro", "N º": la abreviatura de "numero" puede venir con
    # punto Y simbolo de ordinal. El patron viejo era `n?[°º]?` y por eso
    # "RP N.º 2" no matcheaba (el punto quedaba en el medio) y caia al fallback,
    # devolviendo "RPN.º2(AUTOVIA2)" en vez de "RP2".
    (?: n (?: ro | º | ° )? [\s\.]* [°º]? [\s\.]* )?
    (\d{1,3})([a-z]?)\b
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


# Vias sin numero de ruta que cada fuente nombra distinto. Sin esta tabla el
# fallback de `normalizar_ruta` devolvia strings diferentes para la misma via
# ("AUTOPISTABS.AS.-LAPLATA" desde FADEEAC y "AUTOPISTABUENOSAIRES-LAPLATA"
# desde DVBA) y el dedup nunca cruzaba las dos fuentes en la Autopista
# Buenos Aires - La Plata. Las claves son el texto ya normalizado por
# `_clave_alias` (minusculas, sin tildes, puntuacion -> espacio); el lookup es
# exacto a proposito, para no matchear de mas.
_ALIAS_RUTAS = {
    "autopista bs as la plata": "AU BS.AS.-LA PLATA",
    "autopista buenos aires la plata": "AU BS.AS.-LA PLATA",
    "autopista la plata": "AU BS.AS.-LA PLATA",
    # idempotencia: normalizar el valor ya canonico devuelve el mismo valor
    "au bs as la plata": "AU BS.AS.-LA PLATA",
    # La "Autovia 2" es la RP2: lo dicen las dos fuentes ("RP N.º 2 (Autovia 2)"
    # en FADEEAC, "Ruta Provincial N º 2 (AUTOVIA 2)" en DVBA). Sin el alias,
    # un texto que la nombra solo por el apodo no cruzaba con la RP2.
    "autovia 2": "RP2",
    "autovia dos": "RP2",
}


def _clave_alias(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^0-9a-zA-Z]+", " ", plano).split()).lower()


def normalizar_ruta(texto: str | None) -> str | None:
    """'RN 9', 'Ruta Nacional 9', 'rn9' -> 'RN9'. Devuelve None si no matchea."""
    if not texto:
        return None
    alias = _ALIAS_RUTAS.get(_clave_alias(texto))
    if alias:
        return alias
    m = _RE_RUTA.search(texto)
    if not m:
        limpio = re.sub(r"\s+", "", texto).upper()
        return limpio or None
    prefijo = _PREFIJOS.get(m.group(1).lower().strip(), m.group(1).upper())
    numero = str(int(m.group(2)))
    sufijo = (m.group(3) or "").upper()
    return f"{prefijo}{numero}{sufijo}"


# --------------------------------------------------------------------------
# Mojones kilometricos (tabla `mojones_km`, ver db/migrations/014)
# --------------------------------------------------------------------------

# Distancia maxima, medida SOBRE LA RUTA (diferencia de progresivas), entre el
# km que informa la fuente y el mojon que usamos para ubicarlo.
#
# Solo se aplica FUERA del rango cubierto por la ruta (antes del primer mojon o
# despues del ultimo): ahi no hay nada que interpolar y extrapolar seria
# inventar. Dentro del rango, si el km cae entre dos mojones, se interpola
# linealmente entre ellos (ver `posicion_interpolada`): eso no es una
# aproximacion sino la posicion real sobre la traza, aunque la capa tenga un
# hueco. Caso tipico: la RN3 no trae mojones entre el km 677 y el 696 (acceso a
# Bahia Blanca) y el km 692 quedaba sin geolocalizar teniendo los dos extremos.
#
# Por que 3 km fuera de rango: en la capa de DNV los mojones estan cada 1 km en
# casi toda la red, asi que 3 km cubre el redondeo de las progresivas en las
# puntas sin mover el evento a otro lugar. Es ademas mucho menos que la
# tolerancia de dedup (+-15 km), asi que el error no cambia con que evento se
# agrupa la observacion. Mas lejos devolvemos None: preferimos un evento sin
# posicion antes que uno mal ubicado (ver CLAUDE.md, "nunca inferir").
UMBRAL_MOJON_KM = 3.0


def mojones_en_rango(mojones, km_desde: float, km_hasta: float) -> list[dict]:
    """Mojones con `km` dentro de [km_desde, km_hasta], ordenados por km.

    Logica pura (no toca la base) para poder testearla.
    """
    a, b = (km_desde, km_hasta) if km_desde <= km_hasta else (km_hasta, km_desde)
    dentro = [m for m in mojones if m.get("km") is not None and a <= float(m["km"]) <= b]
    return sorted(dentro, key=lambda m: float(m["km"]))


def elegir_mojon(mojones, km: float, umbral_km: float = UMBRAL_MOJON_KM) -> dict | None:
    """Mojon mas cercano a `km`, o None si el mas cercano esta a >= `umbral_km`.

    Logica pura (no toca la base) para poder testearla. Ante empate exacto
    (un mojon a `km - d` y otro a `km + d`) gana el de km menor, para que el
    resultado sea determinista.
    """
    candidatos = [m for m in mojones if m.get("km") is not None]
    if not candidatos:
        return None
    mejor = min(candidatos, key=lambda m: (abs(float(m["km"]) - km), float(m["km"])))
    if abs(float(mejor["km"]) - km) >= umbral_km:
        return None
    return mejor


def posicion_interpolada(
    mojones, km: float, umbral_km: float = UMBRAL_MOJON_KM
) -> tuple[float, float] | None:
    """(lon, lat) de `km` sobre la ruta a partir de `mojones`. None si no se puede.

    Logica pura (no toca la base) para poder testearla. `mojones` puede venir
    en cualquier orden.

    - Si hay un mojon anterior y otro posterior a `km` (o uno exacto), se
      interpola linealmente entre ambos: es la posicion real, no una
      aproximacion, y no depende de que la capa tenga el mojon exacto.
    - Si `km` cae fuera del rango cubierto (antes del primero o despues del
      ultimo) no hay nada que interpolar: se cae a `elegir_mojon` con
      `umbral_km`, y si el extremo esta mas lejos devuelve None.
    """
    candidatos = [m for m in mojones if m.get("km") is not None]
    if not candidatos:
        return None

    anteriores = [m for m in candidatos if float(m["km"]) <= km]
    posteriores = [m for m in candidatos if float(m["km"]) >= km]

    if anteriores and posteriores:
        antes = max(anteriores, key=lambda m: float(m["km"]))
        despues = min(posteriores, key=lambda m: float(m["km"]))
        km_antes, km_despues = float(antes["km"]), float(despues["km"])
        if km_despues == km_antes:  # mojon exacto
            return (float(antes["lon"]), float(antes["lat"]))
        frac = (km - km_antes) / (km_despues - km_antes)
        return _interpolar(
            (float(antes["lon"]), float(antes["lat"])),
            (float(despues["lon"]), float(despues["lat"])),
            frac,
        )

    mojon = elegir_mojon(candidatos, km, umbral_km)
    if mojon is None:
        return None
    return (float(mojon["lon"]), float(mojon["lat"]))


def _mojones_de_ruta(cur, ruta: str, km_desde: float, km_hasta: float) -> list[dict]:
    cur.execute(
        """
        SELECT km::float8 AS km,
               ST_X(geom::geometry) AS lon,
               ST_Y(geom::geometry) AS lat
          FROM mojones_km
         WHERE ruta = %s AND km BETWEEN %s AND %s
         ORDER BY km
        """,
        (ruta, km_desde, km_hasta),
    )
    return cur.fetchall()


def _mojones_vecinos(cur, ruta: str, km: float) -> list[dict]:
    """El mojon inmediatamente anterior y el inmediatamente posterior a `km`.

    Devuelve 0, 1 o 2 filas. Que falte uno de los dos significa que `km` cae
    fuera del rango cubierto por la ruta, no que la ventana de busqueda haya
    quedado corta: por eso se puede distinguir "interpolar" de "extrapolar".
    Ambas mitades usan `ix_mojones_km_ruta_km`.
    """
    cur.execute(
        """
        (SELECT km::float8 AS km,
                ST_X(geom::geometry) AS lon,
                ST_Y(geom::geometry) AS lat
           FROM mojones_km
          WHERE ruta = %s AND km <= %s
          ORDER BY km DESC
          LIMIT 1)
        UNION ALL
        (SELECT km::float8 AS km,
                ST_X(geom::geometry) AS lon,
                ST_Y(geom::geometry) AS lat
           FROM mojones_km
          WHERE ruta = %s AND km >= %s
          ORDER BY km ASC
          LIMIT 1)
        """,
        (ruta, km, ruta, km),
    )
    return cur.fetchall()


def geom_por_ruta_km(
    cur,
    ruta: str | None,
    km_desde: float | None,
    km_hasta: float | None = None,
    umbral_km: float = UMBRAL_MOJON_KM,
) -> str | None:
    """WKT de la posicion de `ruta` + km, usando `mojones_km`. None si no se puede.

    - Tramo (`km_hasta` distinto de `km_desde`) con dos o mas mojones dentro:
      `LINESTRING` con los mojones intermedios ordenados por km.
    - Un solo km (o un tramo sin mojones suficientes): `POINT` **interpolado**
      entre el mojon anterior y el posterior (ver `posicion_interpolada`). Si
      el km cae fuera del rango cubierto por la ruta se usa el mojon del
      extremo, y solo si esta a menos de `umbral_km` (ver `UMBRAL_MOJON_KM`).
      Si no, None: no inventamos posiciones.
    """
    ruta_normalizada = normalizar_ruta(ruta)
    if not ruta_normalizada or km_desde is None:
        return None

    desde = float(km_desde)
    hasta = float(km_hasta) if km_hasta is not None else desde
    if hasta < desde:
        desde, hasta = hasta, desde

    if hasta > desde:
        tramo = mojones_en_rango(_mojones_de_ruta(cur, ruta_normalizada, desde, hasta), desde, hasta)
        if len(tramo) >= 2:
            puntos = ", ".join(f"{m['lon']} {m['lat']}" for m in tramo)
            return f"LINESTRING({puntos})"

    # Punto: pedimos solo los dos mojones que encierran el km. Si falta alguno
    # es porque el km queda fuera del rango de la ruta, y ahi manda el umbral.
    posicion = posicion_interpolada(
        _mojones_vecinos(cur, ruta_normalizada, desde), desde, umbral_km
    )
    if posicion is None:
        return None
    return f"POINT({posicion[0]} {posicion[1]})"


# --------------------------------------------------------------------------
# Red vial en tramos (tabla `red_vial`, ver db/migrations/024)
# --------------------------------------------------------------------------

# Largo del tramo de red, en kilometros. Es LA decision de diseño de
# `red_vial` y la unica que no se puede cambiar sin perder el historico
# acumulado por tramo: la justificacion completa esta en
# db/migrations/024_red_vial.sql. Resumen: 10 km es menor que la tolerancia de
# dedup (+-15 km), asi que un evento nunca se escapa del tramo por el redondeo
# de la progresiva, y es lo bastante grande para que el tramo no quede vacio de
# eventos para siempre (1 km) ni mezcle realidades distintas (50 km).
#
# Configurable por entorno para poder probar otras granularidades sin tocar
# codigo; el valor efectivo tambien se puede pasar por CLI (`--largo-km`).
LARGO_TRAMO_KM = float(os.getenv("RED_VIAL_LARGO_KM") or 10.0)


def cortar_en_tramos(
    km_min: float, km_max: float, largo_km: float = LARGO_TRAMO_KM
) -> list[tuple[float, float]]:
    """Tramos de la grilla anclada al km 0 que cubren [km_min, km_max].

    Devuelve pares `(km_desde, km_hasta)` con `km_hasta` EXCLUSIVE. Los bordes
    son siempre multiplos de `largo_km`, no dependen de `km_min`/`km_max`: por
    eso el tramo es estable en el tiempo aunque cambie la cobertura de datos.
    Logica pura (no toca la base) para poder testearla.
    """
    if largo_km <= 0:
        raise ValueError("largo_km tiene que ser positivo")
    a, b = (km_min, km_max) if km_min <= km_max else (km_max, km_min)
    primero = math.floor(a / largo_km)
    ultimo = math.floor(b / largo_km)
    # `km_max` justo sobre un borde no abre un tramo nuevo: el rango es
    # semiabierto y ese km ya no pertenece al tramo anterior, pero tampoco hay
    # nada despues que cubrir.
    if ultimo > primero and math.isclose(b, ultimo * largo_km, abs_tol=1e-9):
        ultimo -= 1
    return [
        (round(i * largo_km, 6), round((i + 1) * largo_km, 6))
        for i in range(primero, ultimo + 1)
    ]


def partir_linea_por_km(
    coords, largo_km: float = LARGO_TRAMO_KM, km_inicial: float = 0.0
) -> list[tuple[float, float, list[tuple[float, float]]]]:
    """Parte una polilinea en pedazos de `largo_km` medidos SOBRE la traza.

    `coords` es una lista de (lon, lat). Devuelve
    `[(km_desde, km_hasta, [(lon, lat), ...]), ...]`, con los cortes
    interpolados sobre el segmento donde caen, de modo que los pedazos son
    contiguos y no se pierde ni se repite geometria. El ultimo pedazo puede ser
    mas corto que `largo_km`.

    Se usa para la red PROVINCIAL, que no tiene mojones: ahi el km es un
    desplazamiento medido sobre la traza desde `km_inicial`, no una progresiva
    oficial. Logica pura (no toca la base) para poder testearla.
    """
    if largo_km <= 0:
        raise ValueError("largo_km tiene que ser positivo")
    puntos = [(float(p[0]), float(p[1])) for p in coords]
    if len(puntos) < 2:
        return []

    tramos: list[tuple[float, float, list[tuple[float, float]]]] = []
    actual: list[tuple[float, float]] = [puntos[0]]
    km_desde = float(km_inicial)
    acumulado = 0.0  # recorrido dentro del tramo abierto

    for a, b in zip(puntos, puntos[1:]):
        largo = haversine_km(a[1], a[0], b[1], b[0])
        if largo <= 0:
            continue
        recorrido = 0.0
        while acumulado + (largo - recorrido) >= largo_km:
            recorrido += largo_km - acumulado
            corte = _interpolar(a, b, recorrido / largo)
            actual.append(corte)
            tramos.append((km_desde, km_desde + largo_km, actual))
            km_desde += largo_km
            actual = [corte]
            acumulado = 0.0
        acumulado += largo - recorrido
        if actual[-1] != b:
            actual.append(b)

    if len(actual) >= 2 and acumulado > 0:
        tramos.append((km_desde, km_desde + acumulado, actual))
    return tramos
