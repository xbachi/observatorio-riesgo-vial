"""Cliente HTTP compartido: reintentos, politica por fuente, clasificacion de fallos.

Por que un modulo aparte y no "arreglar cada fuente a mano": hoy cada fuente
arma su propio `httpx.Client` y reintenta con un `for` suelto (ver
`sources/siname/cliente.py`, `sources/red_vial/sigvial.py`,
`sources/conae/fuente.py`, `sources/tomtom/cliente.py`), cada una con su propio
numero magico de reintentos y sin ningun criterio comun de que vale la pena
reintentar. La politica (cuantos intentos, cuanto backoff, que ritmo minimo)
tiene que vivir en `config/politicas_http.yaml`, no repetida en cada modulo:
asi ajustar el ritmo contra un organismo publico es cambiar una linea de YAML,
no salir a buscar el `for` correcto en seis archivos.

Adopcion es OPT-IN y GRADUAL: `cliente("clave")` es un reemplazo directo de
`httpx.Client(...)` para la fuente que quiera sumarse, una linea por fuente.
Las que no lo adopten siguen funcionando exactamente igual.

Que NUNCA se reintenta, y por que: un 401/403 no se arregla con backoff, la
key sigue siendo invalida en el segundo intento; un JSON invalido no se
arregla releyendo la misma respuesta. Ninguno de los dos es TRANSITORIO, que
es la unica propiedad que un reintento puede compensar.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import httpx
import yaml

USER_AGENT = (
    "ObservatorioRiesgoVial/1.0 "
    "(+https://github.com/xbachi/observatorio-riesgo-vial; contacto en FUENTE.md)"
)

RUTA_CONFIG = Path(__file__).resolve().parents[1] / "config" / "politicas_http.yaml"

# Status HTTP que vale la pena reintentar: timeouts del lado del servidor
# (408), respuestas que el propio protocolo marca como "reintentable con el
# mismo cuerpo" (425), limite de tasa (429) y 5xx. Nunca 4xx de autenticacion
# o de pedido mal formado: reintentarlos no cambia el resultado.
ESTADOS_REINTENTABLES = frozenset({408, 425, 429, 500, 502, 503, 504})

# Claves de nivel superior del YAML que NO son una politica por fuente. Hoy
# solo el cortacircuito (lo consume `core/salud_fuentes.py`, tarea siguiente);
# se ignora aca para no intentar construir un `PoliticaHttp` con sus campos.
_CLAVES_NO_POLITICA = frozenset({"cortacircuito"})


@dataclass(frozen=True)
class PoliticaHttp:
    """Cuantos intentos, cuanto backoff, que ritmo minimo y que timeout.

    `intervalo_min_s` es un PISO DE DURACION entre el inicio de dos requests
    de la misma clave (no una pausa fija despues de cada una): si el servidor
    responde rapido igual se espera el piso; si tarda mas que el piso, no se
    suma espera extra encima.
    """

    max_intentos: int = 3
    backoff_s: float = 0.25
    intervalo_min_s: float = 0.0
    timeout_s: float = 30.0
    # Un proveedor que limita un lote no debe recibir una solicitud por
    # cada enlace del mismo índice mientras siga aplicando el límite.
    reintentar_429: bool = True
    espera_min_429_s: float = 0.0


class ClaseFallo(StrEnum):
    """En que se clasifica un fallo de red o de fuente.

    Se van a guardar tal cual en `ingestion_runs.clase_fallo` (columna futura,
    ver YAML de cortacircuito): los valores quedan en MAYUSCULAS a proposito.
    """

    AUTH = "AUTH"
    RATE_LIMIT = "RATE_LIMIT"
    TIMEOUT = "TIMEOUT"
    SCHEMA = "SCHEMA"
    NETWORK = "NETWORK"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    PROVIDER = "PROVIDER"
    UNKNOWN = "UNKNOWN"


def _clasificar_directo(exc: BaseException) -> ClaseFallo | None:
    """Clasifica UNA excepcion sin mirar su cadena de causas.

    Devuelve `None` cuando el tipo no encaja en ninguna categoria especifica:
    `clasificar_fallo` interpreta eso como "seguir mirando `__cause__`" y solo
    al final cae en `UNKNOWN`.
    """
    # PROTOCOLO: una excepcion puede declarar su propia clase.
    #
    # `core` no importa de `sources` —seria invertir las capas—, asi que sin
    # esto una fuente no tiene forma de decir "esto es un problema de
    # credenciales". El caso medido: sin `SINAME_USUARIO`/`SINAME_PASSWORD`, las
    # 9 fuentes que usan el portal fallaban con `UNKNOWN`, y `UNKNOWN` esta en
    # `CLASES_TRANSITORIAS` (`salud_fuentes.py`), asi que el cortacircuito las
    # reintentaba CADA CICLO para siempre en vez de pausarlas. Lo mismo con los
    # 13x401 de tomtom que motivaron el cortacircuito.
    #
    # Se lee con `getattr` y se valida contra el enum: una excepcion que declare
    # cualquier otra cosa se ignora en vez de romper la clasificacion.
    declarada = getattr(exc, "clase_fallo", None)
    if isinstance(declarada, ClaseFallo):
        return declarada
    if isinstance(declarada, str):
        try:
            return ClaseFallo(declarada)
        except ValueError:
            pass

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (401, 403, 498, 499):
            return ClaseFallo.AUTH
        if status == 429:
            return ClaseFallo.RATE_LIMIT
        if 500 <= status < 600:
            return ClaseFallo.PROVIDER
        return None
    # TimeoutException es subclase de TransportError: se pregunta primero.
    if isinstance(exc, httpx.TimeoutException):
        return ClaseFallo.TIMEOUT
    # Errores de parseo (JSONDecodeError es subclase de ValueError).
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return ClaseFallo.SCHEMA
    if isinstance(exc, (httpx.TransportError, OSError, ConnectionError)):
        return ClaseFallo.NETWORK
    return None


def clasificar_fallo(exc: BaseException) -> ClaseFallo:
    """Clase de fallo de `exc`, siguiendo `__cause__` si hace falta.

    Sirve para excepciones envueltas (`raise ErrorDeFuente(...) from exc`):
    si la excepcion de mas afuera no dice nada por si sola, se mira la causa
    original antes de resignarse a `UNKNOWN`.
    """
    vistas: set[int] = set()
    actual: BaseException | None = exc
    while actual is not None and id(actual) not in vistas:
        vistas.add(id(actual))
        clase = _clasificar_directo(actual)
        if clase is not None:
            return clase
        actual = actual.__cause__
    return ClaseFallo.UNKNOWN


def es_reintentable(exc: BaseException) -> bool:
    """True solo para lo transitorio: status reintentable, timeout o conexion.

    Nunca 401/403 (no son transitorios) ni errores de parseo (`ValueError`,
    `KeyError`, `TypeError`): la respuesta ya esta en memoria, reintentar no
    la vuelve valida.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in ESTADOS_REINTENTABLES
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.TransportError):
        return True
    return False


def segundos_reintento(valor: str | None, ahora: datetime | None = None) -> float | None:
    """Retry-After admite segundos o una fecha HTTP expresada en GMT."""
    if not valor:
        return None
    valor = valor.strip()
    if valor.isascii() and valor.isdecimal():
        return float(valor)
    try:
        fecha = parsedate_to_datetime(valor)
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return max(0.0, (fecha - (ahora or datetime.now(timezone.utc))).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def pausa_indicada(exc: BaseException) -> datetime | None:
    """No guarda URL, token ni cuerpo del error. Sólo el fin de la espera."""
    causas: set[int] = set()
    while exc is not None and id(exc) not in causas:
        causas.add(id(exc))
        if isinstance(exc, httpx.HTTPStatusError):
            if exc.response.status_code not in (429, 503):
                return None
            valor = exc.response.headers.get("Retry-After")
        else:
            valor = getattr(exc, "retry_after", None)
        if valor:
            ahora = datetime.now(timezone.utc)
            segundos = segundos_reintento(valor, ahora)
            if segundos:
                try:
                    return ahora + timedelta(seconds=segundos)
                except OverflowError:  # no crear una pausa imposible de representar
                    return None
        exc = exc.__cause__
    return None


class TransporteConReintentos(httpx.BaseTransport):
    """Envuelve un `httpx.BaseTransport` y reintenta lo transitorio.

    Por defecto envuelve un `httpx.HTTPTransport` real; en tests se le puede
    pasar un `httpx.MockTransport` para no salir a la red.
    """

    def __init__(
        self,
        transporte: httpx.BaseTransport | None = None,
        *,
        politica: PoliticaHttp | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._transporte = transporte if transporte is not None else httpx.HTTPTransport()
        self._politica = politica or PoliticaHttp()
        self._dormir = dormir

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        max_intentos = max(1, self._politica.max_intentos)
        ultimo_error: Exception | None = None

        for intento in range(max_intentos):
            es_ultimo = intento == max_intentos - 1
            try:
                respuesta = self._transporte.handle_request(request)
            except Exception as exc:  # noqa: BLE001 - se reclasifica, nunca se traga
                if es_ultimo or not es_reintentable(exc):
                    raise
                ultimo_error = exc
                self._dormir(self._espera(intento, None))
                continue

            if (es_ultimo or respuesta.status_code not in ESTADOS_REINTENTABLES
                    or (respuesta.status_code == 429 and not self._politica.reintentar_429)):
                return respuesta

            espera = self._espera(intento, respuesta.headers.get("Retry-After"))
            if respuesta.status_code == 429:
                espera = max(self._politica.espera_min_429_s, espera)
            if espera > max(60, self._politica.espera_min_429_s):
                # Dejar que la corrida registre la pausa. Acortar una hora
                # a un backoff de 250 ms incumplía la indicación del servidor.
                return respuesta

            # Se cierra ANTES de reintentar: si no, la conexion queda abierta
            # esperando que alguien lea un cuerpo que nunca se va a leer.
            respuesta.close()
            self._dormir(espera)

        if ultimo_error is not None:  # pragma: no cover - inalcanzable en la practica
            raise ultimo_error
        raise RuntimeError("TransporteConReintentos: no se pudo completar el pedido")

    def _espera(self, intento: int, retry_after: str | None) -> float:
        segundos = segundos_reintento(retry_after)
        if segundos is not None:
            return segundos
        return self._politica.backoff_s * (2**intento)

    def close(self) -> None:
        self._transporte.close()


# --------------------------------------------------------------------------
# Ritmo minimo entre requests de una misma clave
# --------------------------------------------------------------------------

_LOCK_INTERVALOS = threading.Lock()
_ULTIMO_REQUEST_POR_CLAVE: dict[str, float] = {}


def _esperar_intervalo(
    clave: str,
    intervalo_min_s: float,
    dormir: Callable[[float], None],
    ahora: Callable[[], float] = time.monotonic,
) -> None:
    """Duerme lo que falte para respetar `intervalo_min_s` desde el ultimo
    request de `clave`. El "turno" se reserva bajo el lock ANTES de dormir,
    para que dos threads con la misma clave no calculen la misma espera.

    Sin request previo de `clave`, el piso es "listo ahora" (`listo_en =
    instante`), no `0.0 + intervalo_min_s`: con el reloj real (`time.monotonic`,
    que arranca en el uptime del proceso, siempre bien por encima de cualquier
    `intervalo_min_s` del YAML, que son sub-segundo) las dos formulas daban el
    mismo resultado observable y por eso el bug no se notaba; con un reloj
    inyectado que arranca cerca de 0 (como el de un test, o un proceso recien
    iniciado), la version vieja hacia esperar el PRIMER request de una clave
    nueva, que es exactamente lo que este piso no deberia hacer nunca.
    """
    with _LOCK_INTERVALOS:
        instante = ahora()
        anterior = _ULTIMO_REQUEST_POR_CLAVE.get(clave)
        listo_en = instante if anterior is None else max(instante, anterior + intervalo_min_s)
        _ULTIMO_REQUEST_POR_CLAVE[clave] = listo_en
    espera = listo_en - instante
    if espera > 0:
        dormir(espera)


# --------------------------------------------------------------------------
# Politica por fuente (YAML) y factory del cliente
# --------------------------------------------------------------------------


@lru_cache
def cargar_politicas(path: Path | str | None = None) -> dict[str, PoliticaHttp]:
    """Politica por fuente desde `config/politicas_http.yaml`, mergeada con `default`.

    Si el archivo no existe (entorno nuevo), devuelve solo `{"default": ...}`
    en vez de fallar: el modulo tiene que poder usarse antes de que exista el
    YAML.
    """
    ruta = Path(path) if path else RUTA_CONFIG
    crudo: dict = {}
    if ruta.exists():
        crudo = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}

    base = dict(crudo.get("default") or {})
    politicas: dict[str, PoliticaHttp] = {"default": PoliticaHttp(**base)}
    for clave, valores in crudo.items():
        if clave == "default" or clave in _CLAVES_NO_POLITICA:
            continue
        politicas[clave] = PoliticaHttp(**{**base, **(valores or {})})
    return politicas


def cliente(
    clave: str,
    *,
    politica: PoliticaHttp | None = None,
    dormir: Callable[[float], None] = time.sleep,
    ahora: Callable[[], float] = time.monotonic,
    **kwargs,
) -> httpx.Client:
    """`httpx.Client` con la politica de `clave` ya aplicada.

    Reemplazo de una linea para el `httpx.Client(...)` de una fuente: trae
    reintentos con backoff, User-Agent identificable, timeout de la politica y
    ritmo minimo entre requests (si `intervalo_min_s > 0`). `**kwargs` pasa
    tal cual a `httpx.Client` (por ejemplo `headers` o `event_hooks`
    adicionales, que se mergean en vez de pisarse); si viene `transport`, se
    usa como transporte SUBYACENTE envuelto por los reintentos, no como
    reemplazo de ellos. `ahora` es el reloj que usa el piso de ritmo minimo
    (`intervalo_min_s`); solo se inyecta en tests, en produccion es siempre
    `time.monotonic`.
    """
    pol = politica or cargar_politicas().get(clave) or cargar_politicas()["default"]

    encabezados = {"User-Agent": USER_AGENT}
    encabezados.update(kwargs.pop("headers", None) or {})

    subyacente = kwargs.pop("transport", None)
    transporte = TransporteConReintentos(subyacente, politica=pol, dormir=dormir)

    ganchos_pedidos = kwargs.pop("event_hooks", None) or {}
    ganchos = {evento: list(fns) for evento, fns in ganchos_pedidos.items()}
    if pol.intervalo_min_s > 0:

        def _respetar_ritmo(
            _request: httpx.Request, _c=clave, _p=pol, _d=dormir, _a=ahora
        ) -> None:
            _esperar_intervalo(_c, _p.intervalo_min_s, _d, _a)

        ganchos.setdefault("request", []).append(_respetar_ritmo)

    follow_redirects = kwargs.pop("follow_redirects", False)

    return httpx.Client(
        headers=encabezados,
        timeout=pol.timeout_s,
        transport=transporte,
        event_hooks=ganchos,
        follow_redirects=follow_redirects,
        **kwargs,
    )
