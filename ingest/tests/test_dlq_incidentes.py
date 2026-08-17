"""`incidentes_drift` (migración 084) y el tope de reintentos del DLQ.

Dos cosas puestas a prueba, las dos contra Postgres de verdad (fixture
`cursor`, siempre hace rollback):

1. La vista agrupa `parse_failures` por forma de payload: varios documentos
   con la MISMA `(source_id, fingerprint_forma, version_parser)` son UN
   incidente, no una fila por documento.
2. `core.dlq.alcanzo_tope_reintentos`, que `core/runner._procesar_documento`
   consulta antes de reintentar (salvo en dry-run: ver `test_runner_tope_dlq.py`).
"""

from __future__ import annotations

from core.dlq import alcanzo_tope_reintentos, registrar_fallo_parseo

# ---------------------------------------------------------------------------
# helpers (mismo patrón que tests/test_dlq.py)
# ---------------------------------------------------------------------------


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources LIMIT 1")
    fila = cur.fetchone()
    assert fila is not None, "la tabla `sources` está vacía: falta seed para correr este test"
    return fila["id"]


def _raw_document_id(cur, source_id: int, sufijo: str) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, 'x') RETURNING id
        """,
        (source_id, f"http://test/incidentes/{sufijo}", f"hash-incidentes-{sufijo}"),
    )
    return cur.fetchone()["id"]


# ---------------------------------------------------------------------------
# incidentes_drift
# ---------------------------------------------------------------------------


def test_tres_documentos_con_la_misma_forma_son_un_incidente(cursor):
    source_id = _source_id(cursor)
    forma = "forma-incidente-drift"

    for sufijo in ("a", "b", "c"):
        raw_id = _raw_document_id(cursor, source_id, f"drift-{sufijo}")
        registrar_fallo_parseo(
            cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
            version_parser="1", fingerprint_forma=forma, error=KeyError("features"),
        )

    cursor.execute(
        """
        SELECT documentos, intentos, resuelto FROM incidentes_drift
         WHERE source_id = %s AND fingerprint_forma = %s AND version_parser = '1'
        """,
        (source_id, forma),
    )
    filas = cursor.fetchall()
    assert len(filas) == 1  # UN incidente, no tres filas
    incidente = filas[0]
    assert incidente["documentos"] == 3
    assert incidente["intentos"] == 3  # un intento por documento, ninguno reintentado todavía
    assert incidente["resuelto"] is False


def test_incidente_no_esta_resuelto_si_queda_un_solo_documento_pendiente(cursor):
    from core.dlq import resolver_fallos_parseo

    source_id = _source_id(cursor)
    forma = "forma-parcialmente-resuelta"

    raw_resuelto = _raw_document_id(cursor, source_id, "parcial-resuelto")
    raw_pendiente = _raw_document_id(cursor, source_id, "parcial-pendiente")
    for raw_id in (raw_resuelto, raw_pendiente):
        registrar_fallo_parseo(
            cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
            version_parser="1", fingerprint_forma=forma, error=KeyError("features"),
        )
    resolver_fallos_parseo(cursor, raw_document_id=raw_resuelto)

    cursor.execute(
        """
        SELECT resuelto FROM incidentes_drift
         WHERE source_id = %s AND fingerprint_forma = %s AND version_parser = '1'
        """,
        (source_id, forma),
    )
    assert cursor.fetchone()["resuelto"] is False  # uno de los dos sigue pendiente


def test_una_version_de_parser_distinta_es_otro_incidente(cursor):
    source_id = _source_id(cursor)
    forma = "forma-dos-versiones"

    raw_v1 = _raw_document_id(cursor, source_id, "version-1")
    raw_v2 = _raw_document_id(cursor, source_id, "version-2")
    registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_v1, ingestion_run_id=None,
        version_parser="1", fingerprint_forma=forma, error=KeyError("features"),
    )
    registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_v2, ingestion_run_id=None,
        version_parser="2", fingerprint_forma=forma, error=KeyError("features"),
    )

    cursor.execute(
        """
        SELECT version_parser, documentos FROM incidentes_drift
         WHERE source_id = %s AND fingerprint_forma = %s
         ORDER BY version_parser
        """,
        (source_id, forma),
    )
    filas = cursor.fetchall()
    assert [f["version_parser"] for f in filas] == ["1", "2"]
    assert all(f["documentos"] == 1 for f in filas)


# ---------------------------------------------------------------------------
# alcanzo_tope_reintentos
# ---------------------------------------------------------------------------


def test_no_alcanza_el_tope_mientras_los_intentos_esten_por_debajo(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "tope-bajo")
    registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-tope", error=KeyError("features"),
    )
    assert alcanzo_tope_reintentos(
        cursor, raw_document_id=raw_id, version_parser="1", max_intentos=5
    ) is False


def test_alcanza_el_tope_cuando_los_intentos_lo_igualan_o_superan(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "tope-alto")
    for _ in range(3):
        registrar_fallo_parseo(
            cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
            version_parser="1", fingerprint_forma="forma-tope-alto", error=KeyError("features"),
        )
    assert alcanzo_tope_reintentos(
        cursor, raw_document_id=raw_id, version_parser="1", max_intentos=3
    ) is True


def test_una_version_de_parser_nueva_no_hereda_los_intentos_de_la_vieja(cursor):
    """El fix del parser merece un reintento limpio: el tope se cuenta por
    `version_parser`, no por `raw_document_id` a secas."""
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "tope-fix-parser")
    for _ in range(5):
        registrar_fallo_parseo(
            cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
            version_parser="1", fingerprint_forma="forma-vieja", error=KeyError("features"),
        )
    assert alcanzo_tope_reintentos(
        cursor, raw_document_id=raw_id, version_parser="1", max_intentos=5
    ) is True
    # Versión de parser nueva sobre el mismo documento: sin fallos registrados
    # todavía, no hay tope que alcanzar.
    assert alcanzo_tope_reintentos(
        cursor, raw_document_id=raw_id, version_parser="2", max_intentos=5
    ) is False


def test_sin_fallo_pendiente_no_hay_tope_que_alcanzar(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "sin-fallo")
    assert alcanzo_tope_reintentos(
        cursor, raw_document_id=raw_id, version_parser="1", max_intentos=1
    ) is False
