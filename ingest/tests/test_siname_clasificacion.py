"""Un fallo de RED que atraviesa el cliente SINAME no es un problema de credenciales.

`ErrorSiname.__init__` cae a `AUTH` cuando no hay codigo de ArcGIS, y el sitio
que levanta el error de red usa `from None` (higiene del token), asi que
`clasificar_fallo` no puede recuperar la causa siguiendo `__cause__`. Sin
declarar la clase en el raise, un DNS caido se cobraba la pausa larga sin
reintentos que corresponde a una credencial rechazada.

Medido el 2026-08-21: `[Errno 8] nodename nor servname provided` contra
gis.minseg.gob.ar dejo `pasos_gna` pausada 6 h con el motivo "credencial
rechazada; revisar .env", mientras `siname_eventos` y `smn_alertas` corrian
`ok` con LAS MISMAS credenciales.
"""

import httpx
import pytest

from core.http import ClaseFallo, clasificar_fallo
from sources.siname.cliente import URL_TOKEN, ErrorSiname, generar_token


def test_un_error_de_red_es_network_y_no_auth():
    assert clasificar_fallo(ErrorSiname("x", clase_fallo="NETWORK")) is ClaseFallo.NETWORK


def test_un_timeout_es_timeout_y_no_auth():
    assert clasificar_fallo(ErrorSiname("x", clase_fallo="TIMEOUT")) is ClaseFallo.TIMEOUT


def test_sin_credenciales_sigue_siendo_auth():
    # El default NO se toca: sin codigo y sin causa de red, es acceso.
    assert clasificar_fallo(ErrorSiname("faltan credenciales")) is ClaseFallo.AUTH


def test_los_codigos_de_arcgis_no_cambian():
    assert clasificar_fallo(ErrorSiname("x", codigo=403)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorSiname("x", codigo=498)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorSiname("x", codigo=499)) is ClaseFallo.AUTH
    assert clasificar_fallo(ErrorSiname("x", codigo=500)) is ClaseFallo.PROVIDER


@pytest.mark.parametrize(
    "excepcion, esperada",
    [
        (httpx.ConnectError("nodename nor servname provided"), ClaseFallo.NETWORK),
        (httpx.ReadError("conexion cortada"), ClaseFallo.NETWORK),
        (httpx.ConnectTimeout("timeout"), ClaseFallo.TIMEOUT),
    ],
)
def test_generar_token_declara_la_clase_del_fallo_real(monkeypatch, excepcion, esperada):
    """El camino completo: lo que el cliente levanta ante un fallo de transporte."""

    class _ClienteQueFalla:
        def post(self, *a, **k):
            raise excepcion

        def close(self):
            return None

    with pytest.raises(ErrorSiname) as capturado:
        generar_token("usuario", "clave", cliente_http=_ClienteQueFalla())
    assert clasificar_fallo(capturado.value) is esperada
    # El mensaje sigue nombrando el endpoint, que es lo que sirve para diagnosticar.
    assert URL_TOKEN in str(capturado.value)


def test_el_token_no_viaja_en_la_cadena_de_causas(monkeypatch):
    """`from None` se mantiene: la causa no se encadena (higiene del token)."""

    class _ClienteQueFalla:
        def post(self, *a, **k):
            raise httpx.ConnectError("x")

        def close(self):
            return None

    with pytest.raises(ErrorSiname) as capturado:
        generar_token("usuario", "clave", cliente_http=_ClienteQueFalla())
    assert capturado.value.__cause__ is None
