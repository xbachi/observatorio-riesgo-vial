"""Cliente HTTP de TomTom Traffic Incident Details v5.

Documentacion del contrato y del mapeo: ver MAPEO.md en esta misma carpeta.
"""

from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger(__name__)

URL_BASE = "https://api.tomtom.com/traffic/services/5/incidentDetails"

TIMEOUT_S = 30.0
REINTENTOS = 1  # 1 reintento => hasta 2 llamadas HTTP, pero una sola unidad de cuota

# Campos pedidos a la API. Se manda tal cual (TomTom usa esta mini-sintaxis).
CAMPOS = (
    "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,"
    "magnitudeOfDelay,events{description,code,iconCategory},startTime,endTime,"
    "from,to,length,delay,roadNumbers,probabilityOfOccurrence,lastReportTime}}}"
)

IDIOMA = "es-ES"
FILTRO_VALIDEZ = "present,future"


class ErrorTomTom(RuntimeError):
    """Error no recuperable de la API de TomTom."""


def leer_api_key() -> str:
    clave = (os.getenv("TOMTOM_API_KEY") or "").strip()
    if not clave:
        raise ErrorTomTom(
            "Falta TOMTOM_API_KEY en el .env de la raiz del repo. "
            "Sin key no se puede consultar TomTom."
        )
    return clave


def bbox_a_parametro(bbox: dict) -> str:
    """dict del corredor -> 'minLon,minLat,maxLon,maxLat' que espera TomTom."""
    return (
        f"{bbox['lon_min']},{bbox['lat_min']},"
        f"{bbox['lon_max']},{bbox['lat_max']}"
    )


def url_sin_key(bbox_param: str) -> str:
    """URL de la consulta sin la key, para guardar en `raw_documents.url`."""
    consulta = httpx.QueryParams(
        {
            "bbox": bbox_param,
            "fields": CAMPOS,
            "language": IDIOMA,
            "timeValidityFilter": FILTRO_VALIDEZ,
        }
    )
    return f"{URL_BASE}?{consulta}"


def _mensaje_error(respuesta: httpx.Response) -> str:
    detalle = (respuesta.text or "")[:300]
    if respuesta.status_code == 403:
        return (
            "TomTom respondio 403: la API key es invalida, esta deshabilitada "
            f"o se agoto la cuota del plan. Detalle: {detalle}"
        )
    if respuesta.status_code == 400:
        return (
            "TomTom respondio 400: parametros invalidos (revisar que el bbox "
            f"no supere 10.000 km2). Detalle: {detalle}"
        )
    if respuesta.status_code == 429:
        return f"TomTom respondio 429: demasiadas consultas. Detalle: {detalle}"
    return f"TomTom respondio {respuesta.status_code}. Detalle: {detalle}"


def pedir_incidentes(bbox: dict, api_key: str | None = None) -> tuple[str, str]:
    """Consulta un bbox. Devuelve (json_crudo, url_sin_key).

    Reintenta UNA vez ante 5xx o timeout. Los 4xx no se reintentan: son
    errores de configuracion (key, cuota, bbox) y levantan `ErrorTomTom`.
    """
    clave = api_key or leer_api_key()
    bbox_param = bbox_a_parametro(bbox)
    parametros = {
        "key": clave,
        "bbox": bbox_param,
        "fields": CAMPOS,
        "language": IDIOMA,
        "timeValidityFilter": FILTRO_VALIDEZ,
    }

    ultimo_error: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(URL_BASE, params=parametros)
            if 400 <= respuesta.status_code < 500:
                raise ErrorTomTom(_mensaje_error(respuesta))
            if respuesta.status_code >= 500:
                ultimo_error = ErrorTomTom(_mensaje_error(respuesta))
                log.warning(
                    "TomTom %s en bbox %s (intento %d/%d)",
                    respuesta.status_code, bbox_param, intento + 1, REINTENTOS + 1,
                )
                continue
            return respuesta.text, url_sin_key(bbox_param)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo_error = exc
            log.warning(
                "TomTom sin respuesta en bbox %s (intento %d/%d): %s",
                bbox_param, intento + 1, REINTENTOS + 1, exc,
            )

    raise ErrorTomTom(f"TomTom fallo tras {REINTENTOS + 1} intentos: {ultimo_error}")
