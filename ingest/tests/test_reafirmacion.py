"""Un documento que vuelve idéntico (mismo `contenido_hash`) reafirma los
eventos que sostiene.

El problema que esto arregla: la rama "repetido" de `_procesar_documento` no
tocaba `events.ultima_actualizacion`, así que `marcar_vencidos` (regla 2, sin
fin declarado y sin reportes hace >6 h) cerraba cortes que la fuente seguía
publicando idénticos. `core.dedup.reafirmar_eventos_del_crudo` adelanta esa
marca cuando el documento repite y el evento sigue vivo, sin tocar
`observations.creado_en` (la confianza no gana frescura de gratis) ni dejar
revisión (la migración 053 excluye `ultima_actualizacion` del trigger).

Contra Postgres de verdad, siempre dentro del fixture `cursor` (rollback): no
queda una sola fila escrita.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.dedup import consolidar_observacion
from core.modelos import Observacion, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase, _insertar_observacion, _procesar_documento


def _source_id(cur, clave: str = "smn_alertas") -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


class _FuenteQueNoDeberiaLlamarse(FuenteBase):
    """Un repetido sin fallo de parseo pendiente nunca vuelve a llamar
    `extraer()`: si algún test cae en esa rama, esto lo hace fallar ruidoso."""

    clave = "test_reafirmacion_no_deberia_llamarse"

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc):
        raise AssertionError("un repetido sin fallo pendiente no debería llamar a extraer()")


class _FuenteQueNoReafirma(_FuenteQueNoDeberiaLlamarse):
    clave = "test_reafirmacion_desactivada"
    repetido_reafirma = False


def _crear_evento(cur, source_id: int, doc: DocumentoCrudo, estado: str = "activo") -> tuple[int, int]:
    """Inserta el `raw_document` con el hash REAL de `doc` (para que
    `_procesar_documento` lo encuentre por la misma búsqueda que una corrida
    real), una observación y consolida. Devuelve `(raw_id, event_id)`."""
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (source_id, doc.url, doc.hash(), doc.contenido_texto),
    )
    raw_id = cur.fetchone()["id"]
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte de prueba de reafirmacion",
        id_externo=doc.url,
    )
    obs_id = _insertar_observacion(cur, obs, raw_id, source_id)
    event_id = consolidar_observacion(cur, obs_id)
    if estado != "activo":
        cur.execute("UPDATE events SET estado = %s WHERE id = %s", (estado, event_id))
    return raw_id, event_id


def _envejecer(cur, event_id: int, horas: int = 5) -> None:
    cur.execute(
        "UPDATE events SET ultima_actualizacion = now() - make_interval(hours => %s) WHERE id = %s",
        (horas, event_id),
    )


def _ultima_actualizacion(cur, event_id: int) -> datetime:
    cur.execute("SELECT ultima_actualizacion FROM events WHERE id = %s", (event_id,))
    return cur.fetchone()["ultima_actualizacion"]


def test_un_repetido_reafirma_ultima_actualizacion_del_evento(cursor):
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reafirma-1", contenido_texto="x")
    raw_id, event_id = _crear_evento(cursor, source_id, doc)
    _envejecer(cursor, event_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"
    assert resultado["raw_document_id"] == raw_id

    antiguedad = datetime.now(timezone.utc) - _ultima_actualizacion(cursor, event_id)
    assert antiguedad < timedelta(minutes=1)


def test_un_repetido_no_reafirma_en_dry_run(cursor):
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reafirma-2", contenido_texto="x")
    _raw_id, event_id = _crear_evento(cursor, source_id, doc)
    _envejecer(cursor, event_id)
    vieja = _ultima_actualizacion(cursor, event_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=True
    )
    assert resultado["resultado"] == "repetido"
    assert _ultima_actualizacion(cursor, event_id) == vieja


def test_un_repetido_no_reafirma_un_evento_vencido(cursor):
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reafirma-3", contenido_texto="x")
    _raw_id, event_id = _crear_evento(cursor, source_id, doc, estado="vencido")
    _envejecer(cursor, event_id)
    vieja = _ultima_actualizacion(cursor, event_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"
    assert _ultima_actualizacion(cursor, event_id) == vieja


def test_un_repetido_no_deja_revision(cursor):
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reafirma-4", contenido_texto="x")
    _raw_id, event_id = _crear_evento(cursor, source_id, doc)
    _envejecer(cursor, event_id)

    cursor.execute(
        "SELECT count(*) AS n FROM event_revisiones WHERE event_id = %s", (event_id,)
    )
    antes = cursor.fetchone()["n"]

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"

    cursor.execute(
        "SELECT count(*) AS n FROM event_revisiones WHERE event_id = %s", (event_id,)
    )
    assert cursor.fetchone()["n"] == antes


def test_un_repetido_no_reafirma_si_la_fuente_lo_desactiva(cursor):
    """`medios` (y cualquier fuente con `repetido_reafirma = False`): que el RSS
    vuelva a listar la misma nota no dice que el hecho siga vigente."""
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reafirma-5", contenido_texto="x")
    _raw_id, event_id = _crear_evento(cursor, source_id, doc)
    _envejecer(cursor, event_id)
    vieja = _ultima_actualizacion(cursor, event_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoReafirma(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"
    assert _ultima_actualizacion(cursor, event_id) == vieja
