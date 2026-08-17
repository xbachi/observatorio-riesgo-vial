"""Carga del catálogo de presas (`presas` + `tramo_presa`), dato ESTÁTICO.

Ver FUENTE.md para el spike (por qué es catálogo + medición, no sólo
catálogo) y el contrato exacto de la capa `ORSEP_Presas`.

`presas`/`tramo_presa` son cotas de DISEÑO y geometría: no cambian corrida a
corrida, así que se cargan una sola vez con esta función, igual que
`sources/segemar/carga.py::cargar_volcanes` (mismo patrón, migración 087). El
estado OPERATIVO (caudal erogado, nivel de embalse, tendencia) es harina de
otro costal y vive en `niveles_presa`, poblada por `sources/orsep/fuente.py`
en cada corrida de la fuente `orsep`.

Sin subcomando CLI (no se toca `cli.py`): se invoca con

    uv run python -m sources.orsep.carga
"""

from __future__ import annotations

import json
import logging

from core.db import obtener_conexion
from sources.orsep.numeros import numero, texto
from sources.siname.cliente import ClienteSiname, consultar_geojson

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "ORSEP_Presas/FeatureServer/0"
)

# Radio de matcheo con `red_vial`, SIN dirección de flujo (ver comentario de
# `tramo_presa` en la migración 090): un tramo aguas arriba entra igual que
# uno aguas abajo. 20 km, tal como pide la tarea.
RADIO_TRAMO_PRESA_M = 20_000


def parsear_presas(featurecollection: dict) -> list[dict]:
    """`FeatureCollection` de `ORSEP_Presas` -> filas normalizadas para `presas`.

    Pura, sin red ni base: recibe el GeoJSON ya bajado (o una muestra de
    `muestras/orsep_presas.json`) y no asume nada de la conexión.
    """
    filas: list[dict] = []
    for feature in featurecollection.get("features") or []:
        props = feature.get("properties") or {}
        geometria = feature.get("geometry") or {}

        lat = lon = None
        if geometria.get("type") == "Point":
            coords = geometria.get("coordinates") or []
            if len(coords) >= 2:
                lon, lat = float(coords[0]), float(coords[1])
        if lat is None or lon is None:
            lat, lon = numero(props.get("lat")), numero(props.get("lon"))
        if lat is None or lon is None:
            log.warning("orsep: presa %r sin geometría ni lat/lon, se saltea",
                        props.get("nombre"))
            continue

        nombre = texto(props.get("nombre"))
        if not nombre:
            log.warning("orsep: fila sin nombre, se saltea: %r", props)
            continue

        propiedades = {
            "nivel_medio_mensual_ultimos_5_anios": texto(
                props.get("nivel_medio_mensual_últimos_5_a")
            ),
            "url": texto(props.get("url")),
        }

        filas.append({
            "nombre": nombre,
            "rio": texto(props.get("río")),
            "regional": texto(props.get("regional")),
            "lat": lat,
            "lon": lon,
            "nro_orsep": int(n) if (n := numero(props.get("nro"))) is not None else None,
            "nivel_maximo_normal_m": numero(props.get("nivel_máximo_normal__nmn_")),
            "nivel_maximo_extraordinario_m": numero(props.get("nivel_máximo_extraordinario__nm")),
            "nivel_cresta_vertedero_m": numero(props.get("nivel_de_cresta_de_vertedero__n")),
            "nivel_alerta_crecidas_m": numero(props.get("nivel_de_alerta_de_crecidas__na")),
            "caudal_alerta_crecidas_m3s": numero(props.get("caudal_de_alerta_de_crecidas")),
            "propiedades": propiedades,
        })
    return filas


SQL_UPSERT_PRESA = """
INSERT INTO presas (
    nombre, rio, regional, geom, nro_orsep,
    nivel_maximo_normal_m, nivel_maximo_extraordinario_m,
    nivel_cresta_vertedero_m, nivel_alerta_crecidas_m,
    caudal_alerta_crecidas_m3s, propiedades, capa
) VALUES (
    %(nombre)s, %(rio)s, %(regional)s,
    ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography,
    %(nro_orsep)s,
    %(nivel_maximo_normal_m)s, %(nivel_maximo_extraordinario_m)s,
    %(nivel_cresta_vertedero_m)s, %(nivel_alerta_crecidas_m)s,
    %(caudal_alerta_crecidas_m3s)s, %(propiedades)s::jsonb, %(capa)s
)
ON CONFLICT (nombre, geom) DO UPDATE SET
    rio                            = EXCLUDED.rio,
    regional                       = EXCLUDED.regional,
    nro_orsep                      = EXCLUDED.nro_orsep,
    nivel_maximo_normal_m          = EXCLUDED.nivel_maximo_normal_m,
    nivel_maximo_extraordinario_m  = EXCLUDED.nivel_maximo_extraordinario_m,
    nivel_cresta_vertedero_m       = EXCLUDED.nivel_cresta_vertedero_m,
    nivel_alerta_crecidas_m        = EXCLUDED.nivel_alerta_crecidas_m,
    caudal_alerta_crecidas_m3s     = EXCLUDED.caudal_alerta_crecidas_m3s,
    propiedades                    = EXCLUDED.propiedades,
    cargado_en                     = now()
RETURNING (xmax = 0) AS insertada
"""

SQL_TRAMO_PRESA = """
INSERT INTO tramo_presa (presa_id, tramo_id, distancia_m)
SELECT p.id, r.id, ST_Distance(p.geom, r.geom)
  FROM presas p
  JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(r.geom, p.geom, %(radio_m)s)
ON CONFLICT (presa_id, tramo_id) DO UPDATE SET distancia_m = EXCLUDED.distancia_m
"""


def descargar_capa(cliente: ClienteSiname | None = None) -> dict:
    propio = cliente is None
    cli = cliente or ClienteSiname()
    try:
        return consultar_geojson(cli, URL_CAPA, pagina=100)
    finally:
        if propio:
            cli.cerrar()


def cargar_presas(cur, *, radio_m: int = RADIO_TRAMO_PRESA_M, forzar: bool = False) -> dict:
    """Descarga (si hace falta) y carga `presas`, y siempre recalcula
    `tramo_presa`. Opera sobre un `cur` que YA está en una transacción: el
    llamador decide cuándo hacer commit (ver `__main__` más abajo).

    Idempotente igual que `cargar_volcanes`: si `presas` ya tiene filas y no
    se pide `forzar`, no vuelve a descargar, pero SÍ recalcula `tramo_presa`
    (barato: 21 presas x tramos de `red_vial` con `ST_DWithin` indexado).
    """
    cur.execute("SELECT count(*) AS n FROM presas")
    existentes = cur.fetchone()["n"]

    descargados = 0
    if not existentes or forzar:
        datos = descargar_capa()
        filas = parsear_presas(datos)
        for f in filas:
            cur.execute(SQL_UPSERT_PRESA, {**f, "propiedades": json.dumps(f["propiedades"], ensure_ascii=False), "capa": "ORSEP_Presas"})
        descargados = len(filas)

    cur.execute(SQL_TRAMO_PRESA, {"radio_m": radio_m})
    tramos_asociados = cur.rowcount

    cur.execute("SELECT count(*) AS n FROM presas")
    total = cur.fetchone()["n"]
    cur.execute("SELECT count(DISTINCT presa_id) AS n FROM tramo_presa")
    presas_con_tramo = cur.fetchone()["n"]

    return {
        "estado": "ya_cargada" if (existentes and not forzar) else "ok",
        "existentes": existentes,
        "descargados": descargados,
        "total": total,
        "tramos_asociados": tramos_asociados,
        "presas_con_tramo": presas_con_tramo,
        "radio_m": radio_m,
    }


if __name__ == "__main__":
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resultado = cargar_presas(cur)
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


__all__ = [
    "RADIO_TRAMO_PRESA_M",
    "URL_CAPA",
    "cargar_presas",
    "descargar_capa",
    "parsear_presas",
]
