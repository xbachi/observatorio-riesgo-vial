"""Acceso a Postgres con psycopg 3 y SQL directo (sin ORM)."""

from __future__ import annotations

import logging
import os
import re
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


ARCHIVO_RESERVADOS = DIR_MIGRACIONES / "NUMEROS_RESERVADOS.md"

_RE_NUMERO_MIGRACION = re.compile(r"^(\d+)_")
_RE_FILA_RESERVADO = re.compile(r"^\|\s*(\d{3})\s*\|")


def numeros_reservados() -> dict[str, str]:
    """Los huecos DECLARADOS de la secuencia, con su motivo.

    Un hueco sin declarar es ambiguo —un número que se saltó, o una migración
    borrada del árbol después de aplicarla en algún lado— y las dos cosas se ven
    igual desde afuera. `revisar_migraciones` falla ante los no declarados.
    """
    if not ARCHIVO_RESERVADOS.is_file():
        return {}
    reservados: dict[str, str] = {}
    for linea in ARCHIVO_RESERVADOS.read_text(encoding="utf-8").splitlines():
        m = _RE_FILA_RESERVADO.match(linea.strip())
        if not m:
            continue
        partes = [p.strip() for p in linea.strip().strip("|").split("|")]
        reservados[m.group(1)] = partes[1] if len(partes) > 1 else ""
    return reservados


def problemas_de_secuencia(
    nombres_en_disco: list[str],
    aplicadas: set[str],
    reservados: dict[str, str],
) -> list[str]:
    """La parte pura de `revisar_migraciones`: sin disco y sin base.

    Separada para poder fijarla con tests que no dependan ni del árbol real ni
    de una base con datos: la revisión es la que va a decidir si un release sale
    o no, así que tiene que estar probada contra casos armados, no contra el
    estado que casualmente tiene esta máquina.
    """
    problemas: list[str] = []

    por_numero: dict[str, list[str]] = {}
    for nombre in nombres_en_disco:
        m = _RE_NUMERO_MIGRACION.match(nombre)
        if not m:
            problemas.append(f"nombre sin numero al principio: {nombre}")
            continue
        por_numero.setdefault(m.group(1), []).append(nombre)

    for numero, nombres in sorted(por_numero.items()):
        if len(nombres) > 1:
            problemas.append(f"numero {numero} repetido: {', '.join(sorted(nombres))}")

    if por_numero:
        presentes = {int(n) for n in por_numero}
        for n in range(min(presentes), max(presentes) + 1):
            clave = f"{n:03d}"
            if clave in por_numero or clave in reservados:
                continue
            problemas.append(
                f"hueco no declarado en la secuencia: {clave} "
                f"(declararlo en {ARCHIVO_RESERVADOS.name} si es a proposito)"
            )

    en_disco = set(nombres_en_disco)
    for nombre in sorted(en_disco - aplicadas):
        problemas.append(f"sin aplicar en esta base: {nombre}")
    for nombre in sorted(aplicadas - en_disco):
        problemas.append(f"aplicada pero sin archivo en el arbol: {nombre}")

    return problemas


def revisar_migraciones() -> list[str]:
    """Los problemas de la secuencia de migraciones, sin aplicar ninguna.

    Es el modo `--check`, pensado para `ops/release-check.sh`: contesta si esta
    copia del árbol puede levantar una base nueva, que es una pregunta distinta
    de "¿anda mi base?". Devuelve la lista de problemas ([] = todo bien):

    * **archivo sin aplicar** — hay una migración en disco que esta base no
      tiene. El caso normal (correr `db migrate`), pero en un release es un
      bloqueo: el código que se sube asume un esquema que no está.
    * **número repetido** — dos archivos con el mismo prefijo. Se aplican los
      dos, en orden alfabético del nombre completo, y cuál gana depende del
      resto del nombre. Es la falla que produce un merge de dos ramas que
      numeraron a la vez.
    * **hueco no declarado** — ver `numeros_reservados()`.
    * **aplicada sin archivo** — `schema_migrations` tiene un nombre que ya no
      existe en disco. La base sabe algo que el árbol no puede reproducir.
    """
    con = obtener_conexion()
    try:
        _crear_tabla_migraciones(con)
        aplicadas = migraciones_aplicadas(con)
    finally:
        con.close()
    return problemas_de_secuencia(
        [a.name for a in migraciones_disponibles()],
        aplicadas,
        numeros_reservados(),
    )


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
