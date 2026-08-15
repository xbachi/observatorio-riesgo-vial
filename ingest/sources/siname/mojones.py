"""Carga de la capa de mojones kilometricos de rutas nacionales.

Capa PUBLICA del portal ArcGIS del Ministerio de Seguridad (no pide token):
`Hosted/kmRutaNacionales/FeatureServer/0`, 27.143 puntos.

Es dato estatico (los mojones no se mueven): no es una `source` del pipeline ni
tiene corrida periodica. Se carga una vez con `uv run cli.py mojones cargar`.

Ver MOJONES.md en esta carpeta.
"""

from __future__ import annotations

import logging

import httpx

from core.db import obtener_conexion
from core.geo import normalizar_ruta

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "kmRutaNacionales/FeatureServer/0"
)
URL_QUERY = f"{URL_CAPA}/query"

# La capa declara `maxRecordCount = 2000`. Pedimos de a 2000 y respetamos
# `exceededTransferLimit` por si el servidor recorta antes.
PAGINA = 2000
TIMEOUT_S = 60.0
CAMPOS = "cod_ruta,progresiva,latitud,longitud,distrito,id_mojon"

# Argentina continental + islas: cualquier punto fuera de esta caja es basura.
LAT_MIN, LAT_MAX = -56.0, -21.0
LON_MIN, LON_MAX = -74.0, -53.0


def normalizar_cod_ruta(cod: str | None) -> str | None:
    """`'0003'` -> `'RN3'`.

    La capa usa el codigo de DNV con ceros a la izquierda. Los codigos que no
    son puramente numericos (`A002`, `1S40`, `V143`, `24CA`: accesos, variantes
    y ramales) no tienen equivalente en nuestra convencion: se guardan tal cual
    en mayusculas y simplemente nunca matchean con lo que reportan las fuentes.
    """
    limpio = (cod or "").strip().upper()
    if not limpio:
        return None
    if limpio.isdigit():
        return normalizar_ruta(f"RN {int(limpio)}")
    return limpio


def _coordenada_valida(lat, lon) -> bool:
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return False
    return LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX


def descargar_mojones(http: httpx.Client | None = None) -> list[dict]:
    """Baja la capa entera paginando con `resultOffset` / `resultRecordCount`."""
    propio = http is None
    cliente = http or httpx.Client(timeout=TIMEOUT_S)
    filas: list[dict] = []
    offset = 0
    try:
        while True:
            respuesta = cliente.get(
                URL_QUERY,
                params={
                    "where": "1=1",
                    "outFields": CAMPOS,
                    "returnGeometry": "false",
                    "orderByFields": "id_mojon",
                    "resultOffset": offset,
                    "resultRecordCount": PAGINA,
                    "f": "json",
                },
            )
            respuesta.raise_for_status()
            datos = respuesta.json()
            error = datos.get("error")
            if error:
                raise RuntimeError(f"kmRutaNacionales respondio error: {error}")
            lote = datos.get("features") or []
            filas.extend(f.get("attributes") or {} for f in lote)
            log.info("mojones: %d acumulados (offset %d)", len(filas), offset)
            if not datos.get("exceededTransferLimit") and len(lote) < PAGINA:
                break
            if not lote:
                break
            offset += len(lote)
    finally:
        if propio:
            cliente.close()
    return filas


def _a_registro(attrs: dict) -> tuple | None:
    ruta = normalizar_cod_ruta(attrs.get("cod_ruta"))
    km = attrs.get("progresiva")
    lat, lon = attrs.get("latitud"), attrs.get("longitud")
    if not ruta or not isinstance(km, (int, float)):
        return None
    if not _coordenada_valida(lat, lon):
        return None
    id_mojon = attrs.get("id_mojon")
    id_externo = str(id_mojon) if id_mojon is not None else f"{ruta}:{km}"
    return (ruta, float(km), float(lon), float(lat), attrs.get("distrito"), id_externo)


def cargar_mojones(forzar: bool = False) -> dict:
    """Descarga la capa y la inserta en `mojones_km`. Idempotente.

    Si la tabla ya tiene filas y `forzar` es False, no hace nada.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM mojones_km")
            existentes = cur.fetchone()["n"]
        if existentes and not forzar:
            return {"estado": "ya_cargada", "existentes": existentes}

        crudas = descargar_mojones()
        registros = [r for r in (_a_registro(a) for a in crudas) if r is not None]
        descartadas = len(crudas) - len(registros)

        with con.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO mojones_km (ruta, km, geom, distrito, id_externo)
                VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s)
                ON CONFLICT (ruta, km, id_externo) DO NOTHING
                """,
                registros,
            )
            cur.execute("SELECT count(*) AS n FROM mojones_km")
            total = cur.fetchone()["n"]
        con.commit()
        return {
            "estado": "ok",
            "descargados": len(crudas),
            "validos": len(registros),
            "descartados": descartadas,
            "insertados": total - existentes,
            "total": total,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
