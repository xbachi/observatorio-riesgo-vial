"""Cliente HTTP de TomTom Traffic Incident Details v5.

Documentacion del contrato y del mapeo: ver MAPEO.md en esta misma carpeta.
"""

from __future__ import annotations

import logging
import os

import httpx

from core import http as http_pol

log = logging.getLogger(__name__)

URL_BASE = "https://api.tomtom.com/traffic/services/5/incidentDetails"

# Reintentos, backoff y timeout salen de `config/politicas_http.yaml` (clave
# `tomtom`), aplicados por `core.http.cliente`. La cuota mensual no se ve
# afectada: `fuente.py` reserva UNA llamada por bbox antes de invocar
# `pedir_incidentes`, sin importar cuantos intentos HTTP haga el transporte
# adentro.

# Campos pedidos a la API. Se manda tal cual (TomTom usa esta mini-sintaxis).
CAMPOS = (
    "{incidents{type,geometry{type,coordinates},properties{id,iconCategory,"
    "magnitudeOfDelay,events{description,code,iconCategory},startTime,endTime,"
    "from,to,length,delay,roadNumbers,probabilityOfOccurrence,lastReportTime}}}"
)

IDIOMA = "es-ES"
FILTRO_VALIDEZ = "present,future"


class ErrorTomTom(RuntimeError):
    """Error no recuperable de la API de TomTom.

    `clase_fallo` implementa el protocolo de `core.http.clasificar_fallo`.

    **Es el caso que motivó el cortacircuito y el que peor lo usaba.** El
    transporte con reintentos devuelve la respuesta en vez de levantar
    `HTTPStatusError`, así que un 401 llegaba envuelto en un `ErrorTomTom` sin
    `__cause__` y se clasificaba `UNKNOWN` — que está en `CLASES_TRANSITORIAS`.
    Resultado medido: 13 corridas seguidas con 401, ninguna pausa, y cada
    intento gastando cuota mensual de la API. Con `AUTH` recibe la pausa larga
    sin reintentos, que es lo que `CLAUDE.md` declara para este caso exacto.
    """

    def __init__(self, mensaje: str, clase_fallo: str | None = None):
        super().__init__(mensaje)
        self.clase_fallo = clase_fallo
        self.retry_after: str | None = None

    @classmethod
    def de_respuesta(cls, mensaje: str, status: int) -> "ErrorTomTom":
        """Construye el error clasificando por el status de la respuesta."""
        if status in (401, 403):
            clase = "AUTH"
        elif status == 429:
            clase = "RATE_LIMIT"
        elif 500 <= status < 600:
            clase = "PROVIDER"
        else:
            clase = None  # 4xx que no es de acceso: que decida `clasificar_fallo`
        return cls(mensaje, clase_fallo=clase)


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

    El reintento ante 5xx/timeout y el ritmo minimo entre bboxes los aplica
    `core.http.cliente("tomtom")` (ver `config/politicas_http.yaml`). Los 4xx
    no se reintentan: son errores de configuracion (key, cuota, bbox) y
    levantan `ErrorTomTom` directo.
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

    try:
        with http_pol.cliente("tomtom") as cliente:
            respuesta = cliente.get(URL_BASE, params=parametros)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise ErrorTomTom(f"TomTom sin respuesta en bbox {bbox_param}: {exc}") from exc

    if respuesta.status_code >= 400:
        error = ErrorTomTom.de_respuesta(_mensaje_error(respuesta), respuesta.status_code)
        if respuesta.status_code in (429, 503):
            error.retry_after = respuesta.headers.get("Retry-After")
        raise error
    return respuesta.text, url_sin_key(bbox_param)
