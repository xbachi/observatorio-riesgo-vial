"""Utilidades geograficas: corredores, bboxes, muestreo y distancias.

No usamos pyproj: las distancias se calculan con haversine y las
interpolaciones con una aproximacion metrica local (factor cos(lat)).
"""

from __future__ import annotations

import logging
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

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
# Jurisdiccion de una ruta
# --------------------------------------------------------------------------

# `events.jurisdiccion` / `observations.jurisdiccion` son TEXTO LIBRE sin CHECK,
# y se nota: medido el 2026-08-24 habia 9 filas con una localidad o un organismo
# adentro ('General Guemes', 'Rada Tilly', 'El Galpon', 'Vialidad Nacional',
# 'Departamento Aguirre'), y 331 de 725 eventos con ruta la tenian en NULL.
#
# El prefijo de la ruta YA lo dice, y no hace falta inferir nada: `RN9` es
# nacional por definicion del nombre. Verificado antes de escribir esto: sobre
# los 385 eventos donde existen a la vez el prefijo y una jurisdiccion declarada
# valida, hay **CERO contradicciones**. O sea que el prefijo no compite con lo
# declarado: lo completa.
#
# Lo que NO se hace, y es el punto: **`red_vial` no se usa para REFUTAR.** La
# tentacion es preguntarle si la ruta existe y, si no esta, concluir que no es
# nacional. No sirve: `red_vial` tiene 1.071 rutas pero **ninguna autopista** y
# solo 85 RN distintas, asi que la ausencia no prueba nada (`RN27`, `RN288` y
# todas las `AU*` no estan). Sirve para CONFIRMAR una nacional en una provincia
# concreta -- que es como se resolvieron 4 errores del set gold historico, ver
# `docs/auditoria_2026-08-24.md` 1.2 -- y para eso hay que ir a la base, asi que
# vive en `jurisdiccion_confirmada_por_red_vial`, no aca.
_PREFIJO_JURISDICCION = (
    # El orden importa: `RPA`/`RPS` empiezan con `RP`, y `RP` con `R`.
    ("RN", "nacional"),
    ("RP", "provincial"),
)


def jurisdiccion_de_ruta(ruta: str | None) -> str | None:
    """`'RN9'` -> `'nacional'`, `'RPS12'` -> `'provincial'`. `None` si no se sabe.

    Devuelve `None` -- y no un valor por defecto -- para las autopistas (`AU*`,
    61 eventos medidos) y para todo lo demas: una `AU` puede ser nacional,
    provincial o concesionada, y elegir una seria exactamente la clase de
    inferencia que este proyecto no hace. La abstencion es la falla segura.
    """
    if not ruta:
        return None
    limpio = re.sub(r"[^A-Z0-9]", "", str(ruta).upper())
    for prefijo, jurisdiccion in _PREFIJO_JURISDICCION:
        if limpio.startswith(prefijo):
            return jurisdiccion
    return None


# Vocabulario cerrado. Lo que no esta aca no es una jurisdiccion: es una
# localidad, un organismo o prosa que se colo por ser columna de texto libre.
JURISDICCIONES = ("nacional", "provincial", "municipal", "internacional")


def jurisdiccion_valida(valor: str | None) -> bool:
    return valor in JURISDICCIONES


def limpiar_jurisdiccion(valor: str | None, ruta: str | None = None) -> str | None:
    """Deja pasar lo valido; lo demas lo reemplaza por lo que dice el prefijo.

    No intenta interpretar el valor sucio. 'Vialidad Nacional' PARECE decir
    nacional, pero 'Departamento Aguirre' y 'Rada Tilly' no dicen nada, y una
    regla que lea prosa para adivinar jurisdiccion es el problema, no el
    arreglo. Si el prefijo tampoco resuelve, devuelve `None`.
    """
    if jurisdiccion_valida(valor):
        return valor
    return jurisdiccion_de_ruta(ruta)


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


# Relaciones de las que se pueden leer anclas (ruta, km, geom). El nombre se
# interpola en el SQL, asi que la lista blanca NO es decorativa: es lo que
# impide que llegue ahi un identificador arbitrario.
#
#   * `mojones_km`      capa del portal SINAME, 27.140 puntos / 107 rutas. Es el
#                       DEFAULT y lo sigue siendo a proposito: es la que
#                       geolocaliza los eventos, y cambiarla moveria eventos ya
#                       ubicados en las rutas donde las dos capas discrepan.
#   * `anclas_ruta_km`  vista de la migracion 062: anclas del GeoServer de DNV
#                       (75.956 puntos / 117 rutas) mas las rutas que DNV no
#                       publica. Es la que dibuja `red_vial`.
RELACIONES_ANCLAS = ("mojones_km", "anclas_ruta_km")


def _validar_relacion(relacion: str) -> str:
    if relacion not in RELACIONES_ANCLAS:
        raise ValueError(
            f"relacion de anclas desconocida: {relacion!r}. "
            f"Validas: {', '.join(RELACIONES_ANCLAS)}."
        )
    return relacion


def _mojones_de_ruta(
    cur, ruta: str, km_desde: float, km_hasta: float, relacion: str = "mojones_km"
) -> list[dict]:
    cur.execute(
        f"""
        SELECT km::float8 AS km,
               ST_X(geom::geometry) AS lon,
               ST_Y(geom::geometry) AS lat
          FROM {_validar_relacion(relacion)}
         WHERE ruta = %s AND km BETWEEN %s AND %s
         -- El desempate por coordenada NO es cosmetico: en `anclas_ruta_km`
         -- conviven varias capas y es normal que un poste y una alcantarilla
         -- caigan en el mismo km. Con `ORDER BY km` a secas el orden entre
         -- ellas lo elige el planner y el LINESTRING del tramo podia salir
         -- distinto en cada corrida (la recarga dejaba de ser idempotente).
         ORDER BY km, lon, lat
        """,
        (ruta, km_desde, km_hasta),
    )
    return cur.fetchall()


def _mojones_vecinos(cur, ruta: str, km: float, relacion: str = "mojones_km") -> list[dict]:
    """El mojon inmediatamente anterior y el inmediatamente posterior a `km`.

    Devuelve 0, 1 o 2 filas. Que falte uno de los dos significa que `km` cae
    fuera del rango cubierto por la ruta, no que la ventana de busqueda haya
    quedado corta: por eso se puede distinguir "interpolar" de "extrapolar".
    Ambas mitades usan `ix_mojones_km_ruta_km`.
    """
    tabla = _validar_relacion(relacion)
    cur.execute(
        f"""
        (SELECT km::float8 AS km,
                ST_X(geom::geometry) AS lon,
                ST_Y(geom::geometry) AS lat
           FROM {tabla}
          WHERE ruta = %s AND km <= %s
          ORDER BY km DESC
          LIMIT 1)
        UNION ALL
        (SELECT km::float8 AS km,
                ST_X(geom::geometry) AS lon,
                ST_Y(geom::geometry) AS lat
           FROM {tabla}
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
    relacion: str = "mojones_km",
) -> str | None:
    """WKT de la posicion de `ruta` + km, usando `mojones_km`. None si no se puede.

    - Tramo (`km_hasta` distinto de `km_desde`) con dos o mas mojones dentro:
      `LINESTRING` con los mojones intermedios ordenados por km.
    - Un solo km (o un tramo sin mojones suficientes): `POINT` **interpolado**
      entre el mojon anterior y el posterior (ver `posicion_interpolada`). Si
      el km cae fuera del rango cubierto por la ruta se usa el mojon del
      extremo, y solo si esta a menos de `umbral_km` (ver `UMBRAL_MOJON_KM`).
      Si no, None: no inventamos posiciones.

    `relacion` elige de que capa de anclas se lee (ver `RELACIONES_ANCLAS`). El
    default sigue siendo `mojones_km` para no mover la posicion de los eventos
    ya geolocalizados; `red_vial` se dibuja con `anclas_ruta_km`.
    """
    ruta_normalizada = normalizar_ruta(ruta)
    if not ruta_normalizada or km_desde is None:
        return None

    desde = float(km_desde)
    hasta = float(km_hasta) if km_hasta is not None else desde
    if hasta < desde:
        desde, hasta = hasta, desde

    if hasta > desde:
        tramo = mojones_en_rango(
            _mojones_de_ruta(cur, ruta_normalizada, desde, hasta, relacion), desde, hasta
        )
        if len(tramo) >= 2:
            puntos = ", ".join(f"{m['lon']} {m['lat']}" for m in tramo)
            return f"LINESTRING({puntos})"

    # Punto: pedimos solo los dos mojones que encierran el km. Si falta alguno
    # es porque el km queda fuera del rango de la ruta, y ahi manda el umbral.
    posicion = posicion_interpolada(
        _mojones_vecinos(cur, ruta_normalizada, desde, relacion), desde, umbral_km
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


# --------------------------------------------------------------------------
# Grilla de clima (tablas `celdas_clima` / `tramo_celda_clima`, migracion 040)
# --------------------------------------------------------------------------

# Paso de la grilla de muestreo del clima, en GRADOS. Es la decision de diseño
# de `celdas_clima` y la mas cara de cambiar: los centros de celda son la
# posicion (`lat_r`, `lon_r`) que identifica cada serie de `weather_samples`, y
# moverlos parte el historico en dos mitades que no se pueden empalmar. La
# justificacion completa esta en db/migrations/040_grilla_clima.sql. Resumen:
# 0,35 grados es el paso mas grueso cuya media diagonal (26,6 km en el extremo
# norte de la red) todavia entra en el `radio_weather_m` de 30 km del motor, y
# da 2.145 celdas sobre la red = 6.435 llamadas/dia a Open-Meteo con 3 corridas
# diarias (64 % del tope gratuito).
#
# Configurable por entorno solo para poder MEDIR otros pasos en una base de
# prueba. ⚠️ NO cambiarlo sobre la base real sin migrar: `refrescar_grilla_clima`
# aborta si la grilla ya tiene otro paso.
PASO_GRILLA_CLIMA = float(os.getenv("CLIMA_PASO_GRADOS") or 0.35)

# Decimales a los que se redondea `lat/paso` antes del floor, para que un punto
# justo sobre el borde de la grilla no se vaya a la celda de al lado por error
# de punto flotante. 9 decimales de grado son ~0,1 mm.
DECIMALES_CELDA = 9


def celda_de_punto(lat: float, lon: float, paso: float = PASO_GRILLA_CLIMA) -> tuple[int, int]:
    """Indices `(i, j)` de la celda que contiene el punto.

    La grilla esta anclada al origen (0, 0) del sistema de coordenadas, no a
    los datos: `i = floor(lat/paso)`, `j = floor(lon/paso)`. Por eso la celda de
    un punto es la misma corrida tras corrida y aunque cambie la red cargada.
    Rango semiabierto: un punto justo sobre el borde pertenece a la celda de
    arriba/derecha. Logica pura (no toca la base) para poder testearla.

    El cociente se redondea a `DECIMALES_CELDA` antes del floor porque en punto
    flotante un borde exacto no cae donde deberia: `-58.45 / 0.35` da
    `-167.00000000000003` y sin el redondeo ese punto quedaria en la celda -168.
    La misma correccion esta en `refrescar_grilla_clima()` (migracion 040), asi
    que Python y la base coinciden celda por celda. El error que se descarta es
    de micrones sobre el terreno.
    """
    if paso <= 0:
        raise ValueError("paso tiene que ser positivo")
    return (
        math.floor(round(lat / paso, DECIMALES_CELDA)),
        math.floor(round(lon / paso, DECIMALES_CELDA)),
    )


def centro_de_celda(i: int, j: int, paso: float = PASO_GRILLA_CLIMA) -> tuple[float, float]:
    """Centro `(lat, lon)` de la celda `(i, j)`, redondeado a 4 decimales.

    Es el punto que se le pide a Open-Meteo y el que forma la clave
    (`lat_r`, `lon_r`) de `weather_samples`, que es `numeric(7,4)`: se redondea
    aca para que el valor pedido y el valor guardado sean el mismo numero.
    """
    if paso <= 0:
        raise ValueError("paso tiene que ser positivo")
    return (round((i + 0.5) * paso, 4), round((j + 0.5) * paso, 4))


def media_diagonal_celda_km(lat: float, paso: float = PASO_GRILLA_CLIMA) -> float:
    """Peor distancia posible entre un punto de la celda de `lat` y su centro, en km.

    Es la cota que decide si el paso sirve: tiene que ser MENOR que el
    `radio_weather_m` del motor (30 km), o habra tramos sin clima por
    geometria, no por falta de datos.

    El ancho se mide sobre el borde de la celda mas cercano al ecuador, que es
    donde el grado de longitud es mas largo: ahi esta la esquina mas lejana al
    centro.
    """
    if paso <= 0:
        raise ValueError("paso tiene que ser positivo")
    i = math.floor(round(lat / paso, DECIMALES_CELDA))
    lat_mas_ancha = min(abs(i * paso), abs((i + 1) * paso))
    km_por_grado = math.pi * RADIO_TIERRA_KM / 180.0
    alto = paso * km_por_grado / 2.0
    ancho = paso * km_por_grado * math.cos(math.radians(lat_mas_ancha)) / 2.0
    return math.hypot(alto, ancho)


def refrescar_grilla_clima(cur, paso: float = PASO_GRILLA_CLIMA) -> dict:
    """Reconstruye `celdas_clima` y `tramo_celda_clima` (ver migracion 040).

    El `::numeric` NO es decorativo. La funcion se declaro
    `refrescar_grilla_clima(p_paso numeric)` (migracion 040) y `paso` es un float
    de Python, que psycopg manda como `double precision`. Postgres no resuelve
    float8 -> numeric en el despacho de funciones (el cast existe pero es de
    asignacion, no implicito), asi que la llamada moria con
    `UndefinedFunction: function refrescar_grilla_clima(double precision) does
    not exist`.

    Era un bug LATENTE y por eso pasó desapercibido: `celdas_de_red` solo llama
    aca cuando la grilla quedo desfasada de `red_vial`. Cuando eso paso —20.282
    tramos con geometria contra 19.834 mapeados— la fuente `clima` (Open-Meteo,
    que sostiene toda la rama meteorologica) quedo cayendo en cada corrida
    durante 35 h, y nada lo marco porque `cobertura_fuentes.atraso_ciclos` medía
    que el PROCESO habia corrido, no que hubiera traido datos (migracion 078).
    """
    cur.execute("SELECT * FROM refrescar_grilla_clima(%s::numeric)", (paso,))
    fila = cur.fetchone() or {}
    return {
        "celdas_nuevas": int(fila.get("celdas_nuevas") or 0),
        "celdas_vigentes": int(fila.get("celdas_vigentes") or 0),
        "tramos_mapeados": int(fila.get("tramos_mapeados") or 0),
    }


def celdas_de_red(cur, paso: float = PASO_GRILLA_CLIMA) -> list[dict]:
    """Celdas vigentes de la grilla, ordenadas de norte a sur.

    Si la grilla esta vacia o quedo desfasada de `red_vial` (tipico despues de
    `red-vial cargar`) se reconstruye antes de devolverla: el desfase se detecta
    comparando cuantos tramos con geometria hay contra cuantos estan mapeados.
    El orden es estable (por `i`, `j`) para que el reparto en lotes tambien lo
    sea y un lote siempre pida el mismo conjunto de puntos.
    """
    cur.execute(
        """
        SELECT (SELECT count(*) FROM red_vial WHERE geom IS NOT NULL) AS tramos,
               (SELECT count(*) FROM tramo_celda_clima)               AS mapeados
        """
    )
    estado = cur.fetchone()
    if int(estado["mapeados"]) != int(estado["tramos"]):
        log.info(
            "grilla de clima desfasada (%s tramos con geometria, %s mapeados): se recalcula",
            estado["tramos"], estado["mapeados"],
        )
        refrescar_grilla_clima(cur, paso)

    cur.execute(
        """
        SELECT id, i, j, lat, lon, tramos_cercanos
          FROM celdas_clima
         WHERE vigente AND paso = %s
         ORDER BY i DESC, j
        """,
        (paso,),
    )
    return [dict(f) for f in cur.fetchall()]
