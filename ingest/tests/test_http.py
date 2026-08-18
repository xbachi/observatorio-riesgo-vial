"""`core/http.py`: reintentos, clasificacion de fallos, politica por fuente.

Puro: nunca sale a la red. El transporte HTTP siempre es un
`httpx.MockTransport` envuelto por `TransporteConReintentos`, y `dormir` es
una funcion inyectada que solo acumula en una lista -- ningun test de este
archivo hace un sleep real.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

import core.http as http_mod
from core.http import (
    ClaseFallo,
    PoliticaHttp,
    TransporteConReintentos,
    cargar_politicas,
    clasificar_fallo,
)
from core.http import cliente as construir_cliente


@pytest.fixture(autouse=True)
def _sin_estado_de_ritmo_entre_tests():
    """El piso de ritmo minimo vive en un dict a nivel de modulo, por clave.

    Cada test que ejercita `intervalo_min_s` usa una clave unica (`_clave`),
    pero se limpia igual para no depender de eso.
    """
    http_mod._ULTIMO_REQUEST_POR_CLAVE.clear()
    yield
    http_mod._ULTIMO_REQUEST_POR_CLAVE.clear()


def _clave() -> str:
    return f"test-{uuid.uuid4().hex}"


# --------------------------------------------------------------------------
# (a)-(e): TransporteConReintentos contra un MockTransport
# --------------------------------------------------------------------------


def test_dos_503_y_al_tercero_200():
    llamadas: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        if len(llamadas) <= 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    dormidas: list[float] = []
    transporte = TransporteConReintentos(httpx.MockTransport(handler), dormir=dormidas.append)
    with httpx.Client(transport=transporte) as cliente:
        respuesta = cliente.get("http://test/x")

    assert respuesta.status_code == 200
    assert len(llamadas) == 3
    assert dormidas == [0.25, 0.5]


def test_401_no_reintenta_y_clasifica_auth():
    llamadas: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        return httpx.Response(401)

    dormidas: list[float] = []
    transporte = TransporteConReintentos(httpx.MockTransport(handler), dormir=dormidas.append)
    with httpx.Client(transport=transporte) as cliente:
        respuesta = cliente.get("http://test/x")

    assert respuesta.status_code == 401
    assert len(llamadas) == 1
    assert dormidas == []

    exc = httpx.HTTPStatusError("401", request=respuesta.request, response=respuesta)
    assert clasificar_fallo(exc) == ClaseFallo.AUTH


def test_429_respeta_el_retry_after_del_servidor():
    llamadas: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        if len(llamadas) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200)

    dormidas: list[float] = []
    transporte = TransporteConReintentos(httpx.MockTransport(handler), dormir=dormidas.append)
    with httpx.Client(transport=transporte) as cliente:
        respuesta = cliente.get("http://test/x")

    assert respuesta.status_code == 200
    assert dormidas == [2.0]


def test_connect_timeout_dos_veces_y_luego_200():
    llamadas: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        if len(llamadas) <= 2:
            raise httpx.ConnectTimeout("sin respuesta", request=request)
        return httpx.Response(200)

    dormidas: list[float] = []
    transporte = TransporteConReintentos(httpx.MockTransport(handler), dormir=dormidas.append)
    with httpx.Client(transport=transporte) as cliente:
        respuesta = cliente.get("http://test/x")

    assert respuesta.status_code == 200
    assert len(llamadas) == 3


def test_tres_503_devuelve_la_respuesta_sin_excepcion():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    dormidas: list[float] = []
    transporte = TransporteConReintentos(httpx.MockTransport(handler), dormir=dormidas.append)
    with httpx.Client(transport=transporte) as cliente:
        respuesta = cliente.get("http://test/x")

    assert respuesta.status_code == 503
    # 3 intentos en total (default `max_intentos=3`): duerme entre el 1-2 y
    # el 2-3, nunca despues del ultimo.
    assert len(dormidas) == 2


# --------------------------------------------------------------------------
# (f): User-Agent + headers del llamador, via `cliente()`
# --------------------------------------------------------------------------


def test_user_agent_propio_y_headers_del_llamador_se_conservan():
    capturados: dict[str, httpx.Headers] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        capturados["headers"] = request.headers
        return httpx.Response(200)

    with construir_cliente(
        _clave(), transport=httpx.MockTransport(handler), headers={"X-Foo": "1"}
    ) as cliente:
        cliente.get("http://test/x")

    encabezados = capturados["headers"]
    assert encabezados["user-agent"].startswith("ObservatorioRiesgoVial/1.0")
    assert encabezados["x-foo"] == "1"


# --------------------------------------------------------------------------
# (g): clasificar_fallo
# --------------------------------------------------------------------------


def test_clasificar_fallo_json_decode_error_es_schema():
    assert clasificar_fallo(json.JSONDecodeError("x", "", 0)) == ClaseFallo.SCHEMA


def test_clasificar_fallo_sigue_la_cadena_de_causas_hasta_un_403():
    request = httpx.Request("GET", "http://test/x")
    respuesta = httpx.Response(403, request=request)
    causa = httpx.HTTPStatusError("403", request=request, response=respuesta)

    class ErrorDeFuente(RuntimeError):
        """Excepcion propia de una fuente, que envuelve la de httpx."""

    try:
        try:
            raise causa
        except httpx.HTTPStatusError as exc:
            raise ErrorDeFuente("fallo al pedir el recurso") from exc
    except ErrorDeFuente as envuelto:
        assert envuelto.__cause__ is causa
        assert clasificar_fallo(envuelto) == ClaseFallo.AUTH


# --------------------------------------------------------------------------
# (h): cargar_politicas mergea default con el override de una fuente
# --------------------------------------------------------------------------


def test_cargar_politicas_mergea_tomtom_con_default():
    politicas = cargar_politicas()
    default = politicas["default"]
    tomtom = politicas["tomtom"]

    assert tomtom.intervalo_min_s == 0.25
    assert tomtom.timeout_s == 35
    assert tomtom.max_intentos == default.max_intentos == 3  # heredado, no pisado


def test_cargar_politicas_ignora_el_bloque_de_cortacircuito():
    """`cortacircuito` no es una politica HTTP: no tiene que romper el merge."""
    politicas = cargar_politicas()
    assert "cortacircuito" not in politicas


# --------------------------------------------------------------------------
# (i): ritmo minimo con reloj inyectado
# --------------------------------------------------------------------------


def test_intervalo_minimo_el_segundo_pedido_duerme_lo_que_falta():
    tiempos = iter([100.0, 100.1])

    def reloj() -> float:
        return next(tiempos)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    dormidas: list[float] = []
    with construir_cliente(
        _clave(),
        politica=PoliticaHttp(intervalo_min_s=0.5),
        transport=httpx.MockTransport(handler),
        dormir=dormidas.append,
        ahora=reloj,
    ) as cliente:
        cliente.get("http://test/1")
        cliente.get("http://test/2")

    assert dormidas == [pytest.approx(0.4)]


def test_el_primer_pedido_de_una_clave_nueva_nunca_espera():
    """Con un reloj que arranca cerca de 0, el primer pedido no debe esperar.

    Bug real: la version vieja usaba `0.0` como "ultimo request" de una clave
    sin historial, asi que un reloj inyectado que empieza en 0 (o cerca) hacia
    que el PRIMER pedido durmiera `intervalo_min_s`. Con `time.monotonic()` de
    verdad nunca se notaba (el uptime del proceso siempre es mucho mas grande
    que cualquier `intervalo_min_s` del YAML), pero es el mismo codigo.
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    dormidas: list[float] = []
    with construir_cliente(
        _clave(),
        politica=PoliticaHttp(intervalo_min_s=0.5),
        transport=httpx.MockTransport(handler),
        dormir=dormidas.append,
        ahora=lambda: 0.01,
    ) as cliente:
        cliente.get("http://test/1")

    assert dormidas == []


# ---------------------------------------------------------------------------
# El protocolo `clase_fallo`: una excepción declara qué clase de fallo es
# ---------------------------------------------------------------------------
#
# `core` no importa de `sources` —sería invertir las capas—, así que sin este
# protocolo una fuente no tiene forma de decir "esto es un problema de
# credenciales". El caso medido: sin `SINAME_USUARIO`/`SINAME_PASSWORD`, las 9
# fuentes que entran por el portal fallaban con `UNKNOWN`, y `UNKNOWN` está en
# `CLASES_TRANSITORIAS`, así que el cortacircuito las reintentaba CADA CICLO
# para siempre en vez de pausarlas.


class _ErrorQueSeDeclara(RuntimeError):
    def __init__(self, clase):
        super().__init__("x")
        self.clase_fallo = clase


def test_una_excepcion_puede_declarar_su_clase_como_enum():
    assert clasificar_fallo(_ErrorQueSeDeclara(ClaseFallo.AUTH)) is ClaseFallo.AUTH


def test_una_excepcion_puede_declarar_su_clase_como_texto():
    """Las fuentes la declaran como string para no importar el enum de `core`."""
    assert clasificar_fallo(_ErrorQueSeDeclara("AUTH")) is ClaseFallo.AUTH
    assert clasificar_fallo(_ErrorQueSeDeclara("RATE_LIMIT")) is ClaseFallo.RATE_LIMIT


def test_una_clase_declarada_que_no_existe_se_ignora_en_vez_de_romper():
    """Falla segura: una fuente que declara cualquier cosa no puede tumbar la
    clasificación de todas las demás."""
    assert clasificar_fallo(_ErrorQueSeDeclara("NO_EXISTE")) is ClaseFallo.UNKNOWN
    assert clasificar_fallo(_ErrorQueSeDeclara(42)) is ClaseFallo.UNKNOWN
    assert clasificar_fallo(_ErrorQueSeDeclara(None)) is ClaseFallo.UNKNOWN


def test_lo_declarado_gana_sobre_el_tipo():
    """Un `ValueError` se clasifica `SCHEMA` por tipo, pero si la fuente dice
    otra cosa manda la fuente: ella sabe qué pasó."""

    class _Raro(ValueError):
        clase_fallo = "AUTH"

    assert clasificar_fallo(_Raro("x")) is ClaseFallo.AUTH


def test_el_error_del_portal_siname_sin_credenciales_es_AUTH():
    """Sin `SINAME_USUARIO`/`SINAME_PASSWORD` el cliente levanta `ErrorSiname`
    sin código: es un problema de acceso, no de red."""
    from sources.siname.cliente import ErrorSiname

    assert clasificar_fallo(ErrorSiname("faltan credenciales")) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorSiname("token required", 499)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorSiname("sin permiso", 403)) is ClaseFallo.AUTH
    # Un 500 del portal SÍ es transitorio: no es la credencial.
    assert clasificar_fallo(ErrorSiname("se cayó", 500)) is ClaseFallo.PROVIDER


def test_el_401_de_tomtom_es_AUTH_y_no_UNKNOWN():
    """El caso que motivó el cortacircuito y el que peor lo usaba: 13 corridas
    seguidas con 401, ninguna pausa, y cada intento gastando cuota mensual.

    El transporte con reintentos devuelve la respuesta en vez de levantar
    `HTTPStatusError`, así que el 401 llegaba envuelto sin `__cause__`.
    """
    from sources.tomtom.cliente import ErrorTomTom

    assert clasificar_fallo(ErrorTomTom.de_respuesta("x", 401)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorTomTom.de_respuesta("x", 403)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorTomTom.de_respuesta("x", 429)) is ClaseFallo.RATE_LIMIT
    assert clasificar_fallo(ErrorTomTom.de_respuesta("x", 503)) is ClaseFallo.PROVIDER
