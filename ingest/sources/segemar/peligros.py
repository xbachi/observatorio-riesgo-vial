"""Carga del inventario de peligros geológicos históricos de SEGEMAR (dato
estático).

Ver FUENTE.md (sección "peligros_geologicos") para el spike: por qué esto es
un catálogo de eventos PASADOS y no una amenaza vigente ni una superficie de
susceptibilidad, y por qué nada de acá puede terminar en `observations`/
`events`. Mismo patrón que `sources/segemar/carga.py` (volcanes, 087) y
`sources/orsep/carga.py` (presas, 090): catálogo estático + tabla de match
`tramo_peligro`, sin `sources` ni corrida periódica. Se carga una vez con
`uv run cli.py peligros cargar`.

Cuatro capas WFS 2.0.0 del mismo GeoServer que ya usa `carga.py`
(`sigam.segemar.gov.ar`), sin token. Dos de las cuatro NO tienen clave
primaria natural expuesta como propiedad consultable y GeoServer responde
`NoApplicableCode: Cannot do natural order without a primary key` en cuanto
`wfs_getfeature` manda `startIndex` (siempre lo manda, aunque sea la
primera página -- mismo problema que ya resolvió `sources/gvp/carga.py`):
para esas dos hace falta `sortBy` explícito. Las otras dos SÍ tienen PK
interna del GeoServer (no publicada como propiedad) y responden 400 ante
CUALQUIER `sortBy` que no sea esa PK oculta -- para ellas no se manda
`sortBy` (verificado 2026-08-19 contra las 4 capas reales, una por una).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from core.db import obtener_conexion
from core.geoservicios import wfs_getfeature
from sources.segemar.carga import URL_WFS

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

TIMEOUT_S = 60.0

# Cada capa entera entra en una sola página (321/956/96/84 << MAX_FEATURES),
# pero igual hay que pedir con margen: `wfs_getfeature` sigue paginando
# mientras la página devuelta venga completa.
MAX_FEATURES = 2000

# capa (sin prefijo `sigam:`) -> (campo de tipo, campo de subtipo o None,
# sortBy o None). Ver spike en el docstring del módulo: PeligroInundaciones y
# PeligrosidadMovimientosLadera exigen `sortBy` explícito; PeligroSismos y
# PeligroErosionHidrica lo RECHAZAN (400) porque ya tienen PK interna.
CAPAS: dict[str, dict[str, str | None]] = {
    "PeligrosidadMovimientosLadera": {
        "campo_tipo": "tipo",
        "campo_subtipo": "tipo_movimiento",
        "sort_by": "id",
    },
    "PeligroInundaciones": {
        "campo_tipo": "tipo",
        "campo_subtipo": None,
        "sort_by": "objectid",
    },
    "PeligroSismos": {
        "campo_tipo": "tipo",
        "campo_subtipo": None,
        "sort_by": None,
    },
    "PeligroErosionHidrica": {
        "campo_tipo": "tipo",
        "campo_subtipo": "tipo_erosion",
        "sort_by": None,
    },
}

# Medido 2026-08-19 contra las 1.457 filas reales y los 20.345 tramos de
# `red_vial` (ver FUENTE.md, sección "radio de tramo_peligro"):
#   5 km  ->  6.744 pares, 2.348 tramos, 1.329/1.457 peligros (91 %) con algún tramo cerca
#   10 km -> 15.896 pares, 3.948 tramos, 1.394/1.457 peligros (96 %)
#   20 km -> 39.101 pares, 6.496 tramos, 1.434/1.457 peligros (98 %)
# El salto de 5 a 10 km casi DUPLICA los pares (6.744 -> 15.896) pero suma
# apenas 65 peligros nuevos al catálogo cubierto (1.329 -> 1.394): la
# diferencia es sobre todo el mismo punto histórico alcanzando MÁS tramos,
# no más peligros encontrando el primero -- ensanchar el radio no agrega
# cobertura real, diluye la específicidad de cada match. Y un
# deslizamiento/inundación/sismo puntual es un fenómeno de mucho menor
# alcance físico que una erupción volcánica (30 km, `RADIO_TRAMO_VOLCAN_M`,
# pero sobre sólo 35 volcanes) o una presa (20 km, `RADIO_TRAMO_PRESA_M`,
# 21 presas): acá hay 1.457 puntos, así que un radio grande no hace falta
# para tener cobertura -- 5 km ya deja 91 % del catálogo con al menos un
# tramo cerca. Se elige 5 km.
RADIO_TRAMO_PELIGRO_M = 5_000


def descargar_capa(
    capa: str, sort_by: str | None, http: httpx.Client | None = None
) -> dict:
    """WFS 2.0.0 de una capa `sigam:<capa>`, sin paginar de verdad (la capa
    entera entra en una página)."""
    propio = http is None
    cliente = http or httpx.Client(timeout=TIMEOUT_S)
    try:
        return wfs_getfeature(
            cliente, URL_WFS, f"sigam:{capa}",
            version="2.0.0", pagina=MAX_FEATURES,
            srsName="EPSG:4326", sort_by=sort_by,
        )
    finally:
        if propio:
            cliente.close()


_RE_FECHA = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$")


def _parsear_fecha(texto: str | None) -> datetime | None:
    """`fecha_inicio`/`fecha_fin` de SEGEMAR -> `datetime` tz-aware, o `None`.

    Sólo se acepta `d/m/YYYY` con los tres componentes presentes y una fecha
    real (`datetime` valida rango de día/mes). Todo lo demás -- `"//"`
    (vacío), `"/7/2004"` (falta el día), texto suelto, o `None` -- da `None`.
    Nunca se inventa un componente faltante: regla dura del proyecto.
    """
    if not texto:
        return None
    m = _RE_FECHA.match(texto)
    if not m:
        return None
    dia, mes, anio = (int(x) for x in m.groups())
    try:
        return datetime(anio, mes, dia, tzinfo=TZ_ART)
    except ValueError:
        return None


def _texto(props: dict, campo: str | None) -> str | None:
    if campo is None:
        return None
    valor = props.get(campo)
    if valor is None:
        return None
    valor = str(valor).strip()
    return valor or None


def parsear_features(coleccion: dict, capa: str) -> list[dict]:
    """Features de una capa WFS -> filas para `peligros_geologicos`.

    Lógica pura, testeable sin red ni DB. Un feature sin geometría de punto
    se saltea (con warning), igual que `sources/segemar/carga.py::combinar`.
    """
    config = CAPAS[capa]
    filas: list[dict] = []
    for feature in coleccion.get("features") or []:
        props = feature.get("properties") or {}
        geometria = feature.get("geometry") or {}
        if geometria.get("type") != "Point":
            log.warning(
                "segemar/peligros: feature %r de %s sin geometría de punto, se saltea",
                feature.get("id"), capa,
            )
            continue
        coords = geometria.get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])

        id_externo = feature.get("id")
        if not id_externo:
            log.warning(
                "segemar/peligros: feature de %s sin id de feature, se saltea", capa
            )
            continue

        filas.append(
            {
                "capa": capa,
                "id_externo": str(id_externo),
                "tipo": _texto(props, config["campo_tipo"]),
                "subtipo": _texto(props, config["campo_subtipo"]),
                "provincia": _texto(props, "provincia"),
                "localidad": _texto(props, "localidad"),
                "ocurrido_desde": _parsear_fecha(_texto(props, "fecha_inicio")),
                "ocurrido_hasta": _parsear_fecha(_texto(props, "fecha_fin")),
                "propiedades": props,
                "lat": lat,
                "lon": lon,
            }
        )
    return filas


SQL_UPSERT = """
INSERT INTO peligros_geologicos
    (capa, id_externo, tipo, subtipo, provincia, localidad,
     ocurrido_desde, ocurrido_hasta, propiedades, geom)
VALUES
    (%(capa)s, %(id_externo)s, %(tipo)s, %(subtipo)s, %(provincia)s, %(localidad)s,
     %(ocurrido_desde)s, %(ocurrido_hasta)s, %(propiedades)s::jsonb,
     ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography)
ON CONFLICT (capa, id_externo) DO UPDATE SET
    tipo            = EXCLUDED.tipo,
    subtipo         = EXCLUDED.subtipo,
    provincia       = EXCLUDED.provincia,
    localidad       = EXCLUDED.localidad,
    ocurrido_desde  = EXCLUDED.ocurrido_desde,
    ocurrido_hasta  = EXCLUDED.ocurrido_hasta,
    propiedades     = EXCLUDED.propiedades,
    geom            = EXCLUDED.geom,
    cargado_en      = now()
RETURNING (xmax = 0) AS insertado
"""

SQL_TRAMO_PELIGRO = """
INSERT INTO tramo_peligro (peligro_id, tramo_id, distancia_m)
SELECT p.id, r.id, ST_Distance(p.geom, r.geom)
  FROM peligros_geologicos p
  JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(r.geom, p.geom, %(radio_m)s)
ON CONFLICT (peligro_id, tramo_id) DO UPDATE SET distancia_m = EXCLUDED.distancia_m
"""

# A diferencia de `SQL_TRAMO_VOLCAN`/`SQL_TRAMO_PRESA` (que sólo insertan/
# actualizan, nunca borran), acá SÍ se limpia la tabla entera antes de
# reinsertar. Motivo: el radio de este catálogo se midió y puede volver a
# ajustarse (ver RADIO_TRAMO_PELIGRO_M) -- sin el DELETE, achicar el radio
# dejaría pares viejos "de más" que el INSERT ... ON CONFLICT nunca visita
# (no hay ON CONFLICT DO NOTHING para "esto ya no debería estar"). Barato:
# unos pocos miles de filas.
SQL_LIMPIAR_TRAMO_PELIGRO = "DELETE FROM tramo_peligro"


def _upsertear_fila(cur, fila: dict) -> None:
    cur.execute(
        SQL_UPSERT,
        {**fila, "propiedades": json.dumps(fila["propiedades"], ensure_ascii=False)},
    )


def cargar_peligros(forzar: bool = False, radio_m: int = RADIO_TRAMO_PELIGRO_M) -> dict:
    """Descarga las 4 capas de SEGEMAR, normaliza y hace upsert en
    `peligros_geologicos`. Recalcula `tramo_peligro` siempre (barato:
    ~1.450 peligros x 20.345 tramos con `ST_DWithin` indexado), igual que
    `cargar_volcanes`.

    Idempotente por `(capa, id_externo)`: correr esto dos veces no duplica
    filas (el `ON CONFLICT` actualiza en su lugar). Si `peligros_geologicos`
    ya tiene filas y no se pide `--forzar`, no vuelve a descargar el WFS
    (pero SÍ recalcula `tramo_peligro`, por si `red_vial` cambió).
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM peligros_geologicos")
            existentes = cur.fetchone()["n"]

            descargados_por_capa: dict[str, int] = {}
            if not existentes or forzar:
                with httpx.Client(timeout=TIMEOUT_S) as http:
                    for capa, config in CAPAS.items():
                        coleccion = descargar_capa(capa, config["sort_by"], http)
                        filas = parsear_features(coleccion, capa)
                        for f in filas:
                            _upsertear_fila(cur, f)
                        descargados_por_capa[capa] = len(filas)

            cur.execute(SQL_LIMPIAR_TRAMO_PELIGRO)
            cur.execute(SQL_TRAMO_PELIGRO, {"radio_m": radio_m})
            tramos_asociados = cur.rowcount

            cur.execute("SELECT count(*) AS n FROM peligros_geologicos")
            total = cur.fetchone()["n"]
            cur.execute("SELECT count(DISTINCT peligro_id) AS n FROM tramo_peligro")
            peligros_con_tramo = cur.fetchone()["n"]
            cur.execute("SELECT count(DISTINCT tramo_id) AS n FROM tramo_peligro")
            tramos_con_peligro = cur.fetchone()["n"]

        con.commit()
        return {
            "estado": "ya_cargada" if (existentes and not forzar) else "ok",
            "existentes": existentes,
            "descargados_por_capa": descargados_por_capa,
            "descargados": sum(descargados_por_capa.values()),
            "total": total,
            "tramos_asociados": tramos_asociados,
            "peligros_con_tramo": peligros_con_tramo,
            "tramos_con_peligro": tramos_con_peligro,
            "radio_m": radio_m,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
