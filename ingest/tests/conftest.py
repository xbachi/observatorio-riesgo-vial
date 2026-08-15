"""Fixtures compartidas de los tests.

Casi todos los tests son puros. Los pocos que necesitan Postgres usan el
fixture `cursor`, que **siempre hace rollback**: nunca dejan filas escritas.
Si no hay base a mano el test se saltea en vez de fallar.
"""

from __future__ import annotations

import pytest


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
