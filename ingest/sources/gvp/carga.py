"""Carga complementaria del catálogo `volcanes` con el WFS público del GVP
(Global Volcanism Program, Smithsonian Institution).

Ver FUENTE.md para el spike. Es dato ESTÁTICO, igual que
`sources/segemar/carga.py`: no es una `source` del pipeline, se carga a
demanda con `uv run cli.py volcanes cargar --gvp`.

Por qué hace falta además de SEGEMAR: el WFS de SEGEMAR (087) sólo trae los
65 volcanes de Argentina (binacionales incluidos, pero NADA puramente
chileno). SINAME muestra en Amarillo a Nevados de Chillán, un volcán
enteramente en Chile a 27 km de un tramo de RP45 en Neuquén — relevante para
la red vial argentina y ausente de nuestro catálogo. El GVP es el catálogo
público más completo de volcanes con coordenadas (incluye Chile); esta carga
se queda sólo con los que caen cerca de `red_vial` y no duplica lo que
SEGEMAR ya trajo.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata

import httpx

from core.db import obtener_conexion
from core.geoservicios import wfs_getfeature
from sources.segemar.carga import RADIO_TRAMO_VOLCAN_M, SQL_TRAMO_VOLCAN

log = logging.getLogger(__name__)

URL_WFS = "https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows"
CAPA = "GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes"

# Arco volcánico andino sur (Chile/Argentina/Bolivia). Verificado 2026-08-18:
# 97 features en este bbox, cubre toda la cordillera patagónica y del NOA.
BBOX = "-75,-56,-62,-21,EPSG:4326"
SRS = "EPSG:4326"

TIMEOUT_S = 60.0
MAX_FEATURES = 400  # el bbox trae 97; con margen de sobra.

# Radio de relevancia vial: un volcán a más de esto de cualquier tramo de
# `red_vial` no aporta nada al motor de probabilidad (no es lo mismo que
# `RADIO_TRAMO_VOLCAN_M`, que es el radio con el que se arma el PAR
# volcán-tramo una vez que el volcán ya está en el catálogo).
RADIO_RELEVANCIA_M = 100_000

# Dos catálogos independientes pueden poner el mismo cráter a cientos de
# metros de distancia (proyecciones distintas, distinto punto de referencia
# del mismo edificio volcánico). Por debajo de esto se asume que es el mismo
# volcán aunque el nombre no matchee.
RADIO_MATCH_M = 5_000

# Campos del GVP que se guardan en `propiedades`. Deliberadamente NO se
# incluyen `Geological_Summary`/`Primary_Photo_*` (texto largo, no aporta a
# nada que este proyecto consuma) — ver FUENTE.md. `Country` se deja con el
# casing original del GVP a propósito: `sources/sernageomin/fuente.py` lo lee
# como `propiedades->>'Country'` para decidir la cobertura chilena, tal cual
# lee `propiedades->>'pais'` de SEGEMAR.
CAMPOS_PROPIEDADES = (
    "Volcano_Number", "Volcano_Name", "Volcanic_Landform", "Primary_Volcano_Type",
    "Last_Eruption_Year", "Country", "Region", "Subregion", "Elevation",
    "Tectonic_Setting", "Geologic_Epoch", "Evidence_Category", "Major_Rock_Type",
)


def descargar(http: httpx.Client | None = None) -> dict:
    """WFS 2.0.0 con bbox, sin paginar (97 features entran en un solo pedido).

    `sort_by="Volcano_Number"` es obligatorio, no cosmético: en 2.0.0
    `wfs_getfeature` siempre manda `startIndex` (aunque sea la primera
    página), y este GeoServer no tiene una clave primaria natural en la capa
    -- sin `sortBy` explícito devuelve
    `NoApplicableCode: Cannot do natural order without a primary key`
    (verificado 2026-08-18). `Volcano_Number` es el id numérico único del GVP.
    """
    propio = http is None
    cliente = http or httpx.Client(timeout=TIMEOUT_S)
    try:
        return wfs_getfeature(
            cliente, URL_WFS, CAPA,
            version="2.0.0", pagina=MAX_FEATURES,
            bbox=BBOX, srsName=SRS, sort_by="Volcano_Number",
        )
    finally:
        if propio:
            cliente.close()


def _normalizar_nombre(nombre: str | None) -> str:
    """Minúsculas, sin acentos, comas invertidas.

    El GVP escribe el nombre "apellido, nombre" (`"Chillan, Nevados de"`);
    SEGEMAR lo escribe en orden natural (`"Nevados de Chillán"`). Se invierte
    la coma ANTES de sacar acentos/minúsculas para que las dos formas
    normalicen al mismo string: "nevados de chillan" en los dos casos.
    """
    if not nombre:
        return ""
    texto = nombre.strip()
    if "," in texto:
        antes, _, despues = texto.partition(",")
        texto = f"{despues.strip()} {antes.strip()}"
    normalizado = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    colapsado = re.sub(r"\s+", " ", sin_acentos.lower()).strip()
    return colapsado


def _texto(props: dict, campo: str):
    valor = props.get(campo)
    if valor is None:
        return None
    if isinstance(valor, str):
        valor = valor.strip()
        return valor or None
    return valor


def parsear_features(coleccion: dict) -> list[dict]:
    """Features del WFS -> candidatos a `volcanes`. Lógica pura, sin red ni DB.

    Cada candidato trae `nombre`, `lat`, `lon`, `nombre_normalizado` (ver
    `_normalizar_nombre`) y `propiedades` (subconjunto curado, ver
    `CAMPOS_PROPIEDADES`). Un feature sin geometría de punto se saltea (y se
    loguea): no se inventa una coordenada.
    """
    candidatos: list[dict] = []
    for feature in coleccion.get("features") or []:
        props = feature.get("properties") or {}
        geometria = feature.get("geometry") or {}
        if geometria.get("type") != "Point":
            log.warning(
                "gvp: volcán %r sin geometría de punto, se saltea",
                props.get("Volcano_Name"),
            )
            continue
        coords = geometria.get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])

        nombre = _texto(props, "Volcano_Name") or f"volcán GVP {props.get('Volcano_Number')}"
        propiedades = {campo: _texto(props, campo) for campo in CAMPOS_PROPIEDADES}

        candidatos.append(
            {
                "nombre": nombre,
                "lat": lat,
                "lon": lon,
                "nombre_normalizado": _normalizar_nombre(nombre),
                "propiedades": propiedades,
            }
        )
    return candidatos


SQL_RELEVANTE = """
SELECT EXISTS (
    SELECT 1 FROM red_vial r
     WHERE r.geom IS NOT NULL
       AND ST_DWithin(r.geom, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(radio)s)
) AS relevante
"""

SQL_CERCANO = """
SELECT id, nombre,
       ST_Distance(geom, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography) AS distancia_m
  FROM volcanes
 WHERE ST_DWithin(geom, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(radio)s)
 ORDER BY distancia_m
 LIMIT 1
"""

SQL_INSERTAR = """
INSERT INTO volcanes (nombre, geom, riesgo_relativo, nivel_alerta, propiedades, capa)
VALUES (%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, NULL, NULL, %s::jsonb, %s)
ON CONFLICT (nombre, geom) DO NOTHING
RETURNING id
"""

SQL_COMPLETAR_GVP = """
UPDATE volcanes SET propiedades = propiedades || %s::jsonb WHERE id = %s
"""


def cargar_volcanes_gvp(radio_m: int = RADIO_RELEVANCIA_M, http: httpx.Client | None = None) -> dict:
    """Descarga el WFS del GVP, filtra por cercanía a `red_vial` y hace
    upsert en `volcanes` sin duplicar lo que ya cargó SEGEMAR.

    Idempotente: correrlo dos veces no inserta el mismo volcán dos veces
    (por nombre normalizado o por distancia ≤ `RADIO_MATCH_M` a uno ya
    existente). Recalcula `tramo_volcan` siempre al final, igual que
    `sources.segemar.carga.cargar_volcanes`.
    """
    coleccion = descargar(http)
    candidatos = parsear_features(coleccion)

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT id, nombre FROM volcanes")
            existentes_por_nombre = {
                _normalizar_nombre(f["nombre"]): f["id"] for f in cur.fetchall()
            }

            relevantes = 0
            ya_existian = 0
            insertados = 0

            for c in candidatos:
                cur.execute(SQL_RELEVANTE, {"lon": c["lon"], "lat": c["lat"], "radio": radio_m})
                if not cur.fetchone()["relevante"]:
                    continue
                relevantes += 1

                id_existente = existentes_por_nombre.get(c["nombre_normalizado"])
                if id_existente is None:
                    cur.execute(
                        SQL_CERCANO, {"lon": c["lon"], "lat": c["lat"], "radio": RADIO_MATCH_M}
                    )
                    fila = cur.fetchone()
                    if fila is not None:
                        id_existente = fila["id"]

                if id_existente is not None:
                    ya_existian += 1
                    numero = c["propiedades"].get("Volcano_Number")
                    if numero is not None:
                        cur.execute(
                            SQL_COMPLETAR_GVP,
                            (json.dumps({"gvp": {"Volcano_Number": numero}}), id_existente),
                        )
                    continue

                cur.execute(
                    SQL_INSERTAR,
                    (
                        c["nombre"], c["lon"], c["lat"],
                        json.dumps(c["propiedades"], ensure_ascii=False), CAPA,
                    ),
                )
                if cur.fetchone() is not None:
                    insertados += 1
                else:
                    # ON CONFLICT DO NOTHING: dos candidatos GVP con el mismo
                    # (nombre, geom) exacto en la misma corrida (no debería
                    # pasar, pero no es un error si pasa).
                    ya_existian += 1

            cur.execute(SQL_TRAMO_VOLCAN, {"radio_m": RADIO_TRAMO_VOLCAN_M})
            tramos_asociados = cur.rowcount

        con.commit()
        return {
            "vistos": len(candidatos),
            "relevantes": relevantes,
            "ya_existian": ya_existian,
            "insertados": insertados,
            "tramos_asociados": tramos_asociados,
            "radio_relevancia_m": radio_m,
            "radio_match_m": RADIO_MATCH_M,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
