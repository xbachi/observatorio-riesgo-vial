"""Carga del inventario de volcanes de SEGEMAR (dato estático).

Ver FUENTE.md para el spike (por qué es catálogo y no `sources`) y el
contrato exacto de las dos capas WFS que se combinan.

Es dato estático (una evaluación fechada, no una alerta viva): no es una
`source` del pipeline ni tiene corrida periódica. Se carga una vez con
`uv run cli.py volcanes cargar`, igual que `mojones`/`red-vial`/`puentes`.
"""

from __future__ import annotations

import json
import logging

import httpx

from core.db import obtener_conexion
from core.geoservicios import wfs_getfeature

log = logging.getLogger(__name__)

URL_WFS = "https://sigam.segemar.gov.ar/geoserver217/ows"

# Capa primaria: identidad, ubicación y clasificación estructural del volcán
# (65 filas). `codigo` es la clave que comparte con el resto de las capas del
# mismo inventario.
CAPA_INVENTARIO = "e2.5M.VolcanesInventario"

# Capa de evaluación de riesgo relativo (mismas 65 filas, mismo `codigo`,
# misma geometría — verificado 2026-08-17: las dos capas comparten el 100% de
# los códigos y coordenadas idénticas). Trae `nivel_de_peligrosidad` y
# `nivel_de_exposicion`, que `VolcanesEvaluacionPeligrosidad` repite como
# subconjunto: no hace falta bajar esa tercera capa aparte.
CAPA_RIESGO = "e2.5M.VolcanesRiesgoRelativo"

TIMEOUT_S = 60.0
MAX_FEATURES = 200  # el inventario entero son 65; con margen de sobra.


def descargar_capa(capa: str, http: httpx.Client | None = None) -> dict:
    """WFS 1.0.0, sin paginar (la capa entera entra en un solo `GetFeature`)."""
    propio = http is None
    cliente = http or httpx.Client(timeout=TIMEOUT_S)
    try:
        return wfs_getfeature(
            cliente, URL_WFS, capa,
            version="1.0.0", pagina=MAX_FEATURES,
        )
    finally:
        if propio:
            cliente.close()


def _texto(props: dict, campo: str) -> str | None:
    valor = props.get(campo)
    if valor is None:
        return None
    valor = str(valor).strip()
    return valor or None


def combinar(inventario: dict, riesgo: dict) -> list[dict]:
    """Features de las dos capas (mismo `codigo`) -> filas para `volcanes`.

    Lógica pura, testeable sin red. La capa de riesgo puede no traer un
    `codigo` de la de inventario (evaluación incompleta) sin que eso rompa
    nada: ese volcán simplemente queda con `riesgo_relativo = NULL`.
    """
    por_codigo_riesgo = {
        f["properties"].get("codigo"): f["properties"]
        for f in (riesgo.get("features") or [])
        if f.get("properties", {}).get("codigo") is not None
    }

    filas: list[dict] = []
    for feature in inventario.get("features") or []:
        props = feature.get("properties") or {}
        geometria = feature.get("geometry") or {}
        if geometria.get("type") != "Point":
            log.warning(
                "segemar: volcán %r sin geometría de punto, se saltea",
                props.get("nombre"),
            )
            continue
        coords = geometria.get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])

        codigo = props.get("codigo")
        props_riesgo = por_codigo_riesgo.get(codigo, {})

        propiedades = {
            "codigo": codigo,
            "sigla": _texto(props, "sigla"),
            "pais": _texto(props, "pais"),
            "provincia": _texto(props, "provincia"),
            "region1": _texto(props, "region1"),
            "region2": _texto(props, "region2"),
            "elevacion": _texto(props, "elevacion"),
            "tipo": _texto(props, "tipo"),
            "estado": _texto(props, "estado"),
            "global_volcan_program": _texto(props, "global_volcan_program"),
            "referencia": _texto(props, "referencia"),
            "nivel_de_peligrosidad": _texto(props_riesgo, "nivel_de_peligrosidad"),
            "nivel_de_exposicion": _texto(props_riesgo, "nivel_de_exposicion"),
            "riesgo_relativo_aviacion": _texto(props_riesgo, "riesgo_relativo_aviacion"),
            "unrest": _texto(props_riesgo, "unrest"),
            "fecha_evaluacion": _texto(props_riesgo, "fecha"),
        }

        filas.append(
            {
                "nombre": _texto(props, "nombre") or f"volcán {codigo}",
                "lat": lat,
                "lon": lon,
                "riesgo_relativo": _texto(props_riesgo, "nivel_de_riesgo"),
                # No hay campo de alerta VIVA en ninguna de las dos capas (ver
                # FUENTE.md): siempre NULL. Queda la columna para el día que
                # SEGEMAR publique un boletín de alerta real.
                "nivel_alerta": None,
                "propiedades": propiedades,
                "capa": CAPA_INVENTARIO,
            }
        )
    return filas


SQL_UPSERT = """
INSERT INTO volcanes (nombre, geom, riesgo_relativo, nivel_alerta, propiedades, capa)
VALUES (%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s, %s::jsonb, %s)
ON CONFLICT (nombre, geom) DO UPDATE SET
    riesgo_relativo = EXCLUDED.riesgo_relativo,
    nivel_alerta     = EXCLUDED.nivel_alerta,
    propiedades      = EXCLUDED.propiedades,
    capa             = EXCLUDED.capa,
    cargado_en       = now()
RETURNING (xmax = 0) AS insertado
"""

SQL_TRAMO_VOLCAN = """
INSERT INTO tramo_volcan (volcan_id, tramo_id, distancia_m)
SELECT v.id, r.id, ST_Distance(v.geom, r.geom)
  FROM volcanes v
  JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(r.geom, v.geom, %(radio_m)s)
ON CONFLICT (volcan_id, tramo_id) DO UPDATE SET distancia_m = EXCLUDED.distancia_m
"""

RADIO_TRAMO_VOLCAN_M = 30_000


def cargar_volcanes(forzar: bool = False, radio_m: int = RADIO_TRAMO_VOLCAN_M) -> dict:
    """Descarga las dos capas, las combina y las inserta en `volcanes`.
    Recalcula `tramo_volcan` siempre (es barato: 65 volcanes x 20.345 tramos
    con `ST_DWithin` indexado). Idempotente: si `volcanes` ya tiene filas y
    no se pide `--forzar`, no vuelve a descargar (pero SÍ recalcula
    `tramo_volcan`, por si `red_vial` cambió desde la última carga).
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM volcanes")
            existentes = cur.fetchone()["n"]

            if not existentes or forzar:
                with httpx.Client(timeout=TIMEOUT_S) as http:
                    inventario = descargar_capa(CAPA_INVENTARIO, http)
                    riesgo = descargar_capa(CAPA_RIESGO, http)
                filas = combinar(inventario, riesgo)
                for f in filas:
                    cur.execute(
                        SQL_UPSERT,
                        (
                            f["nombre"], f["lon"], f["lat"], f["riesgo_relativo"],
                            f["nivel_alerta"], _a_json(f["propiedades"]), f["capa"],
                        ),
                    )
                descargados = len(filas)
            else:
                descargados = 0

            cur.execute(SQL_TRAMO_VOLCAN, {"radio_m": radio_m})
            tramos_asociados = cur.rowcount

            cur.execute("SELECT count(*) AS n FROM volcanes")
            total = cur.fetchone()["n"]
            cur.execute("SELECT count(DISTINCT volcan_id) AS n FROM tramo_volcan")
            volcanes_con_tramo = cur.fetchone()["n"]

        con.commit()
        return {
            "estado": "ya_cargada" if (existentes and not forzar) else "ok",
            "existentes": existentes,
            "descargados": descargados,
            "total": total,
            "tramos_asociados": tramos_asociados,
            "volcanes_con_tramo": volcanes_con_tramo,
            "radio_m": radio_m,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _a_json(propiedades: dict) -> str:
    return json.dumps(propiedades, ensure_ascii=False)
