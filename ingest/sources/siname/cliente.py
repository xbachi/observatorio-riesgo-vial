"""Cliente HTTP del portal ArcGIS Enterprise del Ministerio de Seguridad (SINAME).

Acceso autenticado con usuario institucional. Ver FUENTE.md en esta carpeta.

Reglas duras de este módulo:
- El token y la password NUNCA se loguean ni se imprimen (en logs va `<token oculto>`).
- Las credenciales se leen del `.env` de la raíz; no hay defaults ni valores hardcodeados.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

from core.geoservicios import arcgis_geojson
from core.http import clasificar_fallo

log = logging.getLogger(__name__)

# El token viaja como query param: httpx loguea la URL completa en INFO, así que
# el token terminaba en los logs en texto plano. Se silencia a WARNING.
logging.getLogger("httpx").setLevel(logging.WARNING)

# ingest/sources/siname/cliente.py -> siname -> sources -> ingest -> raiz del repo
RAIZ_REPO = Path(__file__).resolve().parents[3]
load_dotenv(RAIZ_REPO / ".env")

HOST = "gis.minseg.gob.ar"
PORTAL = f"https://{HOST}/portal"
SERVER = f"https://{HOST}/server"
URL_TOKEN = f"{PORTAL}/sharing/rest/generateToken"
REFERER = "https://gis.minseg.gob.ar"

TIMEOUT_S = 30.0
REINTENTOS = 1
MARGEN_RENOVACION = timedelta(minutes=5)

# Códigos de ArcGIS para token ausente / inválido / expirado.
CODIGOS_TOKEN = {498, 499}

TOKEN_OCULTO = "<token oculto>"


class ErrorSiname(RuntimeError):
    """Error del portal SINAME (credenciales, permisos, red).

    `codigo` es el código de error de ArcGIS cuando la respuesta lo trae.

    `clase_fallo` implementa el protocolo de `core.http.clasificar_fallo`: la
    excepción declara qué clase de fallo es, porque `core` no puede importar de
    `sources` sin invertir las capas.

    **Por qué importa.** Sin `SINAME_USUARIO`/`SINAME_PASSWORD`, las 9 fuentes
    que entran por el portal fallaban con `clase_fallo = UNKNOWN`, y `UNKNOWN`
    está en `CLASES_TRANSITORIAS` (`core/salud_fuentes.py`): el cortacircuito
    las trataba como un problema pasajero y las **reintentaba cada ciclo, para
    siempre**, en vez de pausarlas. Con `AUTH` reciben la pausa larga sin
    reintentos que `CLAUDE.md` ya declaraba como la regla.
    """

    #: Códigos de ArcGIS que son un problema de credencial y no de red.
    CODIGOS_AUTH = frozenset({401, 403, 498, 499})

    def __init__(self, mensaje: str, codigo: int | None = None,
                 clase_fallo: str | None = None):
        super().__init__(mensaje)
        self.codigo = codigo
        # Sin código (credenciales ausentes, token que no se pudo generar) el
        # default es AUTH: este error sólo lo levanta el cliente del portal, y
        # lo que no es un código de ArcGIS es un problema de acceso.
        self.retry_after: str | None = None
        self.clase_fallo = clase_fallo or (
            "RATE_LIMIT" if codigo == 429 else
            "AUTH" if codigo is None or codigo in self.CODIGOS_AUTH else "PROVIDER"
        )


def leer_credenciales() -> tuple[str, str]:
    """Devuelve (usuario, password) del entorno. Falla con instrucciones si faltan."""
    usuario = (os.getenv("SINAME_USUARIO") or "").strip()
    password = os.getenv("SINAME_PASSWORD") or ""
    faltantes = [
        nombre
        for nombre, valor in (("SINAME_USUARIO", usuario), ("SINAME_PASSWORD", password))
        if not valor
    ]
    if faltantes:
        raise ErrorSiname(
            f"Faltan credenciales de SINAME: {', '.join(faltantes)}.\n"
            f"Agregá estas dos líneas al archivo {RAIZ_REPO / '.env'} y volvé a correr:\n"
            "  SINAME_USUARIO=<tu usuario del portal gis.minseg.gob.ar>\n"
            "  SINAME_PASSWORD=<tu password>\n"
            "Son las credenciales del usuario institucional otorgado a la entidad; "
            "no se commitean ni se comparten."
        )
    return usuario, password


def es_del_portal(url: str) -> bool:
    """True si la URL es del host del Ministerio.

    El token SÓLO se manda a `gis.minseg.gob.ar`. Los webmaps del portal
    referencian capas de Esri (`tiles.arcgis.com`, `sentinel.arcgis.com`, …):
    mandarles nuestro token sería filtrar la credencial a terceros.
    """
    anfitrion = (httpx.URL(url).host or "").lower()
    return anfitrion == HOST or anfitrion.endswith("." + HOST)


def _revisar_error(datos: dict) -> None:
    """ArcGIS devuelve HTTP 200 con un objeto `error`: hay que mirar el cuerpo."""
    error = datos.get("error") if isinstance(datos, dict) else None
    if not isinstance(error, dict):
        return
    codigo = error.get("code")
    if isinstance(codigo, str) and codigo.isdecimal() and len(codigo) <= 3:
        codigo = int(codigo)
    detalles = error.get("details") or []
    if isinstance(detalles, str):
        detalles = [detalles]
    mensaje = error.get("message") or "error sin mensaje"
    if detalles:
        mensaje = f"{mensaje} ({'; '.join(str(d) for d in detalles)})"
    raise ErrorSiname(
        f"El portal respondió error {codigo}: {mensaje}",
        codigo=codigo if isinstance(codigo, int) else None,
        clase_fallo=("AUTH" if codigo == 400 and "invalid username or password" in mensaje.lower()
                     else "SCHEMA" if not isinstance(codigo, int) else None),
    )


def _fallo_http(respuesta: httpx.Response, etiqueta: str) -> ErrorSiname:
    # No conservar la URL de la petición con sus parámetros ni el cuerpo.
    status = respuesta.status_code
    error = ErrorSiname(f"HTTP {status} en {etiqueta}", codigo=status)
    if status in (429, 503):
        error.retry_after = respuesta.headers.get("Retry-After")
    return error


def _json(respuesta: httpx.Response) -> dict:
    try:
        datos = respuesta.json()
    except ValueError:
        raise ErrorSiname(
            f"El portal respondió {respuesta.status_code} con contenido no-JSON",
            clase_fallo="SCHEMA",
        ) from None
    if not isinstance(datos, dict):
        return {"_lista": datos}
    return datos


def generar_token(
    usuario: str,
    password: str,
    *,
    expiracion_min: int = 60,
    cliente_http: httpx.Client | None = None,
) -> tuple[str, datetime]:
    """Pide un token al portal. Devuelve (token, vencimiento en UTC).

    ArcGIS contesta **HTTP 200 con un objeto `error`** cuando las credenciales
    fallan, así que el código HTTP no alcanza: hay que mirar el cuerpo.
    """
    formulario = {
        "username": usuario,
        "password": password,
        "client": "referer",
        "referer": REFERER,
        "expiration": str(expiracion_min),
        "f": "json",
    }
    propio = cliente_http is None
    http = cliente_http or httpx.Client(timeout=TIMEOUT_S)
    try:
        try:
            respuesta = http.post(URL_TOKEN, data=formulario)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            # LA CLASE VIAJA EXPLICITA, Y NO ES `AUTH`.
            #
            # Sin esto, `ErrorSiname.__init__` cae a su default (`AUTH` cuando
            # no hay codigo de ArcGIS) y un problema de RED se cobra la pausa
            # larga sin reintentos que corresponde a una credencial rechazada.
            # Medido el 2026-08-21: un `[Errno 8] nodename nor servname
            # provided` —o sea, DNS— dejo `pasos_gna` pausada 6 h con el motivo
            # "credencial rechazada; revisar .env", mientras `siname_eventos` y
            # `smn_alertas` corrian `ok` con LAS MISMAS credenciales. Se mandaba
            # a revisar el `.env`, donde no estaba el problema.
            #
            # `from None` se mantiene (esta por higiene del token: la cadena de
            # causas puede arrastrar la URL con el token en texto plano), y por
            # eso la clase tiene que declararse acá: `clasificar_fallo` no puede
            # recuperarla siguiendo `__cause__` si `__cause__` no existe.
            clase = "TIMEOUT" if isinstance(exc, httpx.TimeoutException) else "NETWORK"
            raise ErrorSiname(
                f"No se pudo contactar {URL_TOKEN} ({type(exc).__name__})", clase_fallo=clase
            ) from None
    finally:
        if propio:
            http.close()

    if respuesta.status_code >= 400:
        raise _fallo_http(respuesta, "la solicitud de token de SINAME")
    datos = _json(respuesta)
    _revisar_error(datos)
    token = datos.get("token")
    if not token:
        raise ErrorSiname(
            "El portal no devolvió token ni error reconocible "
            f"(claves: {sorted(datos)[:10]})", clase_fallo="SCHEMA",
        )
    # `expires` viene en epoch milisegundos.
    expira_ms = datos.get("expires")
    if isinstance(expira_ms, (int, float)):
        expira = datetime.fromtimestamp(expira_ms / 1000, tz=timezone.utc)
    else:
        expira = datetime.now(timezone.utc) + timedelta(minutes=expiracion_min)
    log.info("Token SINAME obtenido (%s), vence %s", TOKEN_OCULTO, expira.isoformat())
    return token, expira


class ClienteSiname:
    """Cliente con token cacheado en memoria y renovación automática."""

    def __init__(
        self,
        usuario: str | None = None,
        password: str | None = None,
        *,
        expiracion_min: int = 60,
    ):
        if usuario is None or password is None:
            usuario, password = leer_credenciales()
        self._usuario = usuario
        self._password = password
        self._expiracion_min = expiracion_min
        self._token: str | None = None
        self._expira: datetime | None = None
        self._http = httpx.Client(timeout=TIMEOUT_S)

    # -- ciclo de vida -----------------------------------------------------

    def __enter__(self) -> "ClienteSiname":
        return self

    def __exit__(self, *_exc) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        self._http.close()

    def __repr__(self) -> str:  # que un repr accidental no filtre nada
        return f"<ClienteSiname usuario={self._usuario!r} token={TOKEN_OCULTO}>"

    # -- token -------------------------------------------------------------

    def _token_vigente(self) -> bool:
        if not self._token or self._expira is None:
            return False
        return datetime.now(timezone.utc) + MARGEN_RENOVACION < self._expira

    def token(self, *, forzar: bool = False) -> str:
        """Token vigente; lo renueva si falta o si le quedan <5 minutos."""
        if forzar or not self._token_vigente():
            self._token, self._expira = generar_token(
                self._usuario,
                self._password,
                expiracion_min=self._expiracion_min,
                cliente_http=self._http,
            )
        return self._token

    @property
    def expira(self) -> datetime | None:
        return self._expira

    # -- consultas ---------------------------------------------------------

    def get(self, url: str, params: dict | None = None) -> dict:
        """GET autenticado con `f=json`. Devuelve el JSON ya parseado.

        Reintenta una vez ante timeout/5xx y otra vez ante error 498/499
        (token vencido o inválido), renovando el token.
        """
        base = dict(params or {})
        base.setdefault("f", "json")

        if not es_del_portal(url):
            log.debug("URL de otro host (%s): se consulta sin token", url)
            return self.get_sin_token(url, base)

        for renovado in (False, True):
            consulta = dict(base, token=self.token(forzar=renovado))
            datos = self._get_crudo(url, consulta, etiqueta=url)
            error = datos.get("error") if isinstance(datos, dict) else None
            if isinstance(error, dict) and error.get("code") in CODIGOS_TOKEN and not renovado:
                log.info("Token rechazado (%s) en %s: renuevo y reintento", TOKEN_OCULTO, url)
                continue
            _revisar_error(datos)
            return datos
        raise ErrorSiname(f"No se pudo consultar {url} ni renovando el token")

    def get_sin_token(self, url: str, params: dict | None = None) -> dict:
        """GET anónimo, para comparar qué responde el portal sin credenciales."""
        consulta = dict(params or {})
        consulta.setdefault("f", "json")
        return self._get_crudo(url, consulta, etiqueta=url)

    def _get_crudo(self, url: str, params: dict, etiqueta: str) -> dict:
        for intento in range(REINTENTOS + 1):
            try:
                respuesta = self._http.get(url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                clase = clasificar_fallo(exc).value
                if intento == REINTENTOS:
                    raise ErrorSiname(
                        f"Falló {etiqueta} tras {intento + 1} intentos ({clase})",
                        clase_fallo=clase,
                    ) from None
                log.warning("Sin respuesta de %s (%s), reintento", etiqueta, clase)
                continue
            if respuesta.status_code >= 400:
                error = _fallo_http(respuesta, etiqueta)
                if intento == REINTENTOS or respuesta.status_code < 500 or error.retry_after:
                    raise error
                log.warning("%s, reintento", error)
                continue
            return _json(respuesta)


# --------------------------------------------------------------------------
# Consulta paginada de capas (compartida por las fuentes del portal)
# --------------------------------------------------------------------------

# Las capas del portal declaran `maxRecordCount = 2000`. Pedimos de a 2000 y
# seguimos paginando mientras el servidor avise `exceededTransferLimit`.
PAGINA_CAPA = 2000
# Freno duro: una capa que siempre conteste `exceededTransferLimit` no puede
# hacernos martillar el portal para siempre.
MAX_PAGINAS = 20


def consultar_geojson(
    cliente: "ClienteSiname",
    url_capa: str,
    *,
    where: str = "1=1",
    campos: str = "*",
    pagina: int = PAGINA_CAPA,
) -> dict:
    """Query paginada a una capa, en GeoJSON y SRID 4326.

    Devuelve un unico `FeatureCollection` con todas las paginas concatenadas.
    Pide `returnGeometry=true` y `outSR=4326`: las fuentes guardan la geometria
    tal cual la publica el portal, sin reproyectar a mano.

    La paginacion y el manejo de `exceededTransferLimit` viven en
    `core.geoservicios.arcgis_geojson` (compartido con los servicios ArcGIS
    publicos, que no tienen token): esta funcion solo fija los parametros que
    son propios de este portal.
    """
    return arcgis_geojson(
        cliente.get,
        url_capa,
        where=where,
        campos=campos,
        pagina=pagina,
        max_paginas=MAX_PAGINAS,
    )
