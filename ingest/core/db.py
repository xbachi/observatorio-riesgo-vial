"""Acceso a Postgres con psycopg 3 y SQL directo (sin ORM)."""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from core.config_guard import validar_arranque

log = logging.getLogger(__name__)

# ingest/core/db.py -> ingest/core -> ingest -> raiz del repo
RAIZ_REPO = Path(__file__).resolve().parents[2]
DIR_MIGRACIONES = RAIZ_REPO / "db" / "migrations"
DIR_INGEST = RAIZ_REPO / "ingest"

load_dotenv(RAIZ_REPO / ".env")


# PostGIS está en postgresql@17 (puerto 5433), no en el 14.
URL_POR_DEFECTO = "postgresql://localhost:5433/observatorio"


def url_base_datos() -> str:
    return os.getenv("DATABASE_URL") or URL_POR_DEFECTO


# Falla ANTES de que el CLI o el scheduler lleguen a abrir una conexión: se
# llama al IMPORTAR este módulo (el más fundacional del proyecto: lo importan
# `cli.py`, `scheduler.py` y prácticamente todo `core/` y `sources/`), no en
# un hook de arranque. Ver `core/config_guard.py` para las tres decisiones de
# diseño que sostienen esto y por qué el `.env` local de este equipo sigue
# arrancando sin tocar nada.
validar_arranque(database_url=url_base_datos())


def obtener_conexion() -> psycopg.Connection:
    """Conexion con autocommit apagado y filas como dict."""
    return psycopg.connect(url_base_datos(), autocommit=False, row_factory=dict_row)


@contextmanager
def conexion():
    """Context manager: commitea al salir bien, hace rollback ante excepcion."""
    con = obtener_conexion()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def migraciones_disponibles() -> list[Path]:
    if not DIR_MIGRACIONES.is_dir():
        return []
    return sorted(DIR_MIGRACIONES.glob("*.sql"), key=lambda p: p.name)


def _crear_tabla_migraciones(con: psycopg.Connection) -> None:
    with con.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                nombre text PRIMARY KEY,
                aplicada_en timestamptz NOT NULL DEFAULT now()
            )
            """
        )
    con.commit()


def migraciones_aplicadas(con: psycopg.Connection) -> set[str]:
    with con.cursor() as cur:
        cur.execute("SELECT nombre FROM schema_migrations")
        return {fila["nombre"] for fila in cur.fetchall()}


def aplicar_migraciones() -> list[str]:
    """Aplica las migraciones faltantes, cada una en su propia transaccion."""
    aplicadas_ahora: list[str] = []
    con = obtener_conexion()
    try:
        _crear_tabla_migraciones(con)
        ya = migraciones_aplicadas(con)
        for archivo in migraciones_disponibles():
            if archivo.name in ya:
                continue
            sql = archivo.read_text(encoding="utf-8")
            try:
                with con.cursor() as cur:
                    cur.execute(sql)
                    cur.execute(
                        "INSERT INTO schema_migrations (nombre) VALUES (%s) "
                        "ON CONFLICT (nombre) DO NOTHING",
                        (archivo.name,),
                    )
                con.commit()
            except Exception:
                con.rollback()
                log.error("Falló la migración %s", archivo.name)
                raise
            aplicadas_ahora.append(archivo.name)
            log.info("Migración aplicada: %s", archivo.name)
    finally:
        con.close()
    return aplicadas_ahora
