"""Un error del INA que llega como `UNKNOWN` hace que el breaker no pause nunca.

MECANISMO (el mismo que `ErrorSiname` ya había pagado)
`core.http.clasificar_fallo` SÍ sabe seguir `__cause__`. Lo que faltaba era
cadena que seguir: los `raise` de resumen del INA —«tras N intentos: {ultimo}»—
metían la excepción en el TEXTO del mensaje y la descartaban como objeto, así que
el timeout original se perdía. `ina/pluviometros` hacía lo mismo guardando
`str(exc)` en un dict.

POR QUÉ NO ES COSMÉTICO
`UNKNOWN` está en `CLASES_TRANSITORIAS` (`core/salud_fuentes.py`): el
cortacircuito lo trata como algo pasajero y **reintenta para siempre** en vez de
pausar. Un 400 de GeoServer diciendo que los nombres de campo no existen no se
arregla reintentando.

MEDIDO el 2026-08-23, últimas 24 h:
    ina_pluviometros  4 errores / 15 corridas (27 %)  clase_fallo UNKNOWN
    ina_wfs           2 errores /  7 corridas (29 %)  clase_fallo UNKNOWN
Ninguna de las dos estaba pausada, y ninguna llegó nunca a errores consecutivos.
"""

from __future__ import annotations

import ast
import pathlib

import httpx
import pytest

from core.http import ClaseFallo, clasificar_fallo
from sources.ina.catalogo import ErrorIna


def test_la_clase_declarada_gana():
    """El protocolo: la excepción declara qué es, porque `core` no puede
    importar de `sources` sin invertir las capas."""
    assert clasificar_fallo(ErrorIna("400", clase_fallo="SCHEMA")) is ClaseFallo.SCHEMA
    assert clasificar_fallo(ErrorIna("503", clase_fallo="PROVIDER")) is ClaseFallo.PROVIDER


def test_un_timeout_encadenado_llega_como_timeout():
    """Lo que el `raise` de resumen rompía."""
    try:
        try:
            raise httpx.ReadTimeout("se colgó")
        except httpx.ReadTimeout as exc:
            raise ErrorIna("INA falló tras 3 intentos") from exc
    except ErrorIna as exc:
        assert clasificar_fallo(exc) is ClaseFallo.TIMEOUT


def test_sin_causa_ni_clase_sigue_siendo_unknown():
    """No se inventa una clase. `UNKNOWN` es la respuesta honesta cuando no hay
    nada que mirar; el arreglo es que ahora casi siempre hay algo."""
    assert clasificar_fallo(ErrorIna("vaya a saber")) is ClaseFallo.UNKNOWN


def test_el_400_de_geoserver_es_SCHEMA_y_no_algo_reintentable():
    """GeoServer contesta 400 cuando los nombres de campo pedidos no existen.

    Eso es drift de esquema: reintentarlo es gastar corridas contra un error que
    no se va a ir solo. `SCHEMA` además no pausa la fuente (es del DLQ), que es
    el trato correcto: el problema es del parser, no del upstream.
    """
    import inspect

    from sources.ina import wfs

    fuente = inspect.getsource(wfs.pedir_capa)
    assert 'clase_fallo="SCHEMA" if respuesta.status_code == 400 else "PROVIDER"' in fuente


def test_ningun_raise_de_resumen_del_ina_descarta_la_causa():
    """El barrido, como test.

    Busca en `sources/ina/` los `raise ErrorIna(...)` que estén FUERA de un
    `except` (los de resumen, después de agotar reintentos) y exige que lleven
    `from`: sin eso la cadena se corta y vuelve el `UNKNOWN`.
    """
    faltan = []
    for f in sorted(pathlib.Path(__file__).parent.parent.joinpath("sources/ina").glob("*.py")):
        arbol = ast.parse(f.read_text())
        dentro_de_except = {
            id(h)
            for nodo in ast.walk(arbol)
            if isinstance(nodo, ast.ExceptHandler)
            for h in ast.walk(nodo)
            if isinstance(h, ast.Raise)
        }
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.Raise) or id(nodo) in dentro_de_except:
                continue
            exc = nodo.exc
            if not (isinstance(exc, ast.Call) and getattr(exc.func, "id", None) == "ErrorIna"):
                continue
            # Sólo los de resumen: los que citan a `ultimo` en el mensaje.
            texto = ast.unparse(exc)
            if "ultimo" in texto and nodo.cause is None:
                faltan.append(f"{f.name}:{nodo.lineno}")
    assert not faltan, f"raise de resumen sin `from`: {faltan}"
