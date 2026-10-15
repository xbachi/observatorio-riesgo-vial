"""Fixtures compartidas de los tests.

Casi todos los tests son puros. Los pocos que necesitan Postgres usan el
fixture `cursor`, que **siempre hace rollback**: nunca dejan filas escritas.
Si no hay base a mano el test se saltea en vez de fallar.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _sin_cli_claude_real(monkeypatch):
    """Ningún test lanza la CLI `claude` de verdad (gastaría cuota de la
    suscripción, que es el motor LLM por defecto, y tardaría minutos).

    Apunta `LLM_CLAUDE_CLI` a una ruta que no existe: `llm_disponible()` da
    `False` salvo que el test reemplace `shutil.which`, que es lo mismo que
    pasaba antes sin `ANTHROPIC_API_KEY` en el entorno de los tests.
    """
    monkeypatch.setenv("LLM_CLAUDE_CLI", "/ruta/inexistente/claude-de-los-tests")


@pytest.fixture
def cursor():
    psycopg = pytest.importorskip("psycopg")
    from core.db import obtener_conexion

    try:
        con = obtener_conexion()
    except psycopg.OperationalError as exc:
        pytest.skip(f"sin base de datos: {exc}")
    try:
        with con.cursor() as cur:
            yield cur
    finally:
        con.rollback()
        con.close()
