"""`core/runner.ejecutar_fuente` guarda la clase del último fallo (migración 082).

Necesita DB porque `ejecutar_fuente` siempre lee `sources` para resolver la
fuente (aun en `--dry-run`): usa el fixture `cursor` sólo para leer la clave
de una fuente YA existente y saltearse si no hay base a mano, no para
escribir nada.
"""

from __future__ import annotations

import httpx

from core.runner import FuenteBase, ejecutar_fuente


class _FuenteQueFalla401(FuenteBase):
    """Simula una fuente cuya descarga se topa con una credencial rechazada."""

    def __init__(self, clave: str) -> None:
        self.clave = clave

    def descargar(self, corredor: str | None = None):
        request = httpx.Request("GET", "http://test/x")
        respuesta = httpx.Response(401, request=request)
        raise httpx.HTTPStatusError("401", request=request, response=respuesta)
        yield  # pragma: no cover - nunca se llega, marca a descargar como generador


def test_ejecutar_fuente_con_401_devuelve_clase_fallo_auth(cursor):
    cursor.execute("SELECT clave FROM sources ORDER BY id LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:
        import pytest

        pytest.skip("no hay ninguna fuente cargada en sources")
    clave_existente = fila["clave"]

    resultado = ejecutar_fuente(_FuenteQueFalla401(clave_existente), dry_run=True)

    assert resultado["estado"] == "error"
    assert resultado["clase_fallo"] == "AUTH"
