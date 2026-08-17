"""Cola de fallos de parseo (DLQ) y fingerprint de forma del payload.

Tres capas, de la más pura a la más integrada:

1. `fingerprint_forma_payload` / `redactar_detalle_error` — funciones puras,
   sin base.
2. `registrar_fallo_parseo` / `resolver_fallos_parseo` — el upsert contra
   Postgres de verdad, con el fixture `cursor` (siempre hace rollback).
3. `_procesar_documento` — el gancho de reintento completo, con una fuente
   fabricada que falla la primera vez y anda la segunda: es la demostración
   de que el DLQ funciona de punta a punta, no una espera de que una fuente
   real se rompa.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from core.dlq import (
    fingerprint_forma_payload,
    redactar_detalle_error,
    registrar_fallo_parseo,
    resolver_fallos_parseo,
    tiene_fallo_pendiente,
)
from core.modelos import Observacion, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase, _procesar_documento

# ---------------------------------------------------------------------------
# fingerprint_forma_payload — funciones puras
# ---------------------------------------------------------------------------


def _doc_json(texto: str, content_type: str = "application/json") -> DocumentoCrudo:
    return DocumentoCrudo(url="http://test/x", contenido_texto=texto, content_type=content_type)


def test_fingerprint_estable_ante_reordenamiento_de_claves():
    a = _doc_json('{"a": 1, "b": 2, "c": 3}')
    b = _doc_json('{"c": 3, "a": 1, "b": 2}')
    assert fingerprint_forma_payload(a) == fingerprint_forma_payload(b)


def test_fingerprint_cambia_ante_una_clave_nueva():
    original = _doc_json('{"a": 1, "b": 2}')
    con_clave_nueva = _doc_json('{"a": 1, "b": 2, "c": 3}')
    assert fingerprint_forma_payload(original) != fingerprint_forma_payload(con_clave_nueva)


def test_fingerprint_ignora_el_contenido_de_los_valores():
    """La forma es de CLAVES, no de datos: dos payloads con las mismas claves
    y valores completamente distintos tienen el mismo fingerprint."""
    a = _doc_json('{"ruta": "RN9", "km": 123}')
    b = _doc_json('{"ruta": "RN40", "km": 9999}')
    assert fingerprint_forma_payload(a) == fingerprint_forma_payload(b)


def test_fingerprint_usa_claves_del_primer_elemento_de_listas_de_objetos():
    a = _doc_json('{"items": [{"x": 1, "y": 2}]}')
    b = _doc_json('{"items": [{"x": 9, "y": 9}, {"x": 1}]}')
    # Mismas claves en el primer elemento -> mismo fingerprint aunque el resto
    # de la lista difiera.
    assert fingerprint_forma_payload(a) == fingerprint_forma_payload(b)

    c = _doc_json('{"items": [{"x": 1, "z": 2}]}')
    assert fingerprint_forma_payload(a) != fingerprint_forma_payload(c)


def test_fingerprint_de_payload_no_dict_cae_a_content_type_y_tipo_payload():
    """HTML (o cualquier texto que no sea JSON) no es un dict: dos documentos
    con contenido distinto pero el mismo `content_type` agrupan igual."""
    html_a = DocumentoCrudo(contenido_texto="<html>viejo</html>", content_type="text/html")
    html_b = DocumentoCrudo(contenido_texto="<html>completamente distinto</html>", content_type="text/html")
    assert fingerprint_forma_payload(html_a) == fingerprint_forma_payload(html_b)

    # Pero un `content_type` distinto sí cambia el grupo.
    pdf = DocumentoCrudo(contenido_bytes=b"%PDF-1.4", content_type="application/pdf")
    assert fingerprint_forma_payload(html_a) != fingerprint_forma_payload(pdf)


def test_fingerprint_de_documento_vacio_no_explota():
    vacio = DocumentoCrudo()
    assert isinstance(fingerprint_forma_payload(vacio), str)


# ---------------------------------------------------------------------------
# redactar_detalle_error — funciones puras
# ---------------------------------------------------------------------------


def test_redactar_detalle_error_oculta_bearer_token():
    detalle = redactar_detalle_error(RuntimeError("HTTP 401: Authorization: Bearer abc.def.ghi123"))
    assert "abc.def.ghi123" not in detalle
    assert "[redactado]" in detalle


def test_redactar_detalle_error_oculta_api_key_en_query_string():
    detalle = redactar_detalle_error(
        RuntimeError("GET https://api.example.com/v1/rutas?api_key=SECRETO123&formato=json falló")
    )
    assert "SECRETO123" not in detalle
    assert "formato=json" in detalle  # el resto del mensaje sigue legible


def test_redactar_detalle_error_topea_a_1000_caracteres():
    detalle = redactar_detalle_error(RuntimeError("x" * 5000))
    assert len(detalle) == 1000


def test_redactar_detalle_error_usa_nombre_de_clase_si_el_mensaje_esta_vacio():
    class ErrorMudo(Exception):
        pass

    assert redactar_detalle_error(ErrorMudo()) == "ErrorMudo"


def test_redactar_detalle_error_no_toca_un_mensaje_sin_secretos():
    detalle = redactar_detalle_error(KeyError("features"))
    assert "features" in detalle


# ---------------------------------------------------------------------------
# registrar_fallo_parseo / resolver_fallos_parseo — contra Postgres de verdad
# ---------------------------------------------------------------------------


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources LIMIT 1")
    fila = cur.fetchone()
    assert fila is not None, "la tabla `sources` está vacía: falta seed para correr este test"
    return fila["id"]


def _raw_document_id(cur, source_id: int, sufijo: str) -> int:
    """Inserta un `raw_document` de prueba con un hash sintético (no
    derivado de ningún `DocumentoCrudo`): sirve para los tests que ejercitan
    `registrar_fallo_parseo`/`resolver_fallos_parseo` directamente por id, sin
    pasar por la búsqueda por hash de `_procesar_documento`."""
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, 'x') RETURNING id
        """,
        (source_id, f"http://test/dlq/{sufijo}", f"hash-dlq-{sufijo}"),
    )
    return cur.fetchone()["id"]


def _insertar_raw_de(cur, source_id: int, doc: DocumentoCrudo) -> int:
    """Inserta un `raw_document` con el hash REAL de `doc` (`doc.hash()`),
    para los tests que necesitan que `_procesar_documento` lo encuentre por
    la misma búsqueda que usaría una corrida real."""
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (source_id, doc.url, doc.hash(), doc.contenido_texto),
    )
    return cur.fetchone()["id"]


def test_upsert_incrementa_intentos_sin_perder_primera_vez_visto(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "upsert")

    id_1 = registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-x", error=KeyError("features"),
    )
    cursor.execute("SELECT intentos, primera_vez_visto, estado FROM parse_failures WHERE id = %s", (id_1,))
    primero = cursor.fetchone()
    assert primero["intentos"] == 1
    assert primero["estado"] == "pendiente"

    id_2 = registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-x", error=KeyError("features"),
    )
    assert id_2 == id_1  # mismo `(raw_document_id, version_parser, fingerprint_forma)`: la MISMA fila

    cursor.execute(
        "SELECT intentos, primera_vez_visto, ultima_vez_visto FROM parse_failures WHERE id = %s", (id_1,)
    )
    segundo = cursor.fetchone()
    assert segundo["intentos"] == 2
    assert segundo["primera_vez_visto"] == primero["primera_vez_visto"]
    assert segundo["ultima_vez_visto"] >= primero["primera_vez_visto"]


def test_un_fix_de_parser_genera_fila_nueva_y_no_pisa_la_vieja(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "fix-parser")

    id_v1 = registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-x", error=KeyError("features"),
    )
    id_v2 = registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="2", fingerprint_forma="forma-x", error=KeyError("features"),
    )
    assert id_v1 != id_v2

    cursor.execute(
        "SELECT version_parser, estado FROM parse_failures WHERE id = ANY(%s) ORDER BY version_parser",
        ([id_v1, id_v2],),
    )
    filas = cursor.fetchall()
    assert [f["version_parser"] for f in filas] == ["1", "2"]
    # La fila vieja NO se tocó: sigue pendiente, tal cual quedó.
    assert all(f["estado"] == "pendiente" for f in filas)


def test_resolver_fallos_parseo_marca_resuelto_y_es_idempotente(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "resolver")
    registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-x", error=KeyError("features"),
    )

    resueltos = resolver_fallos_parseo(cursor, raw_document_id=raw_id)
    assert resueltos == 1

    cursor.execute("SELECT estado, resuelto_en FROM parse_failures WHERE raw_document_id = %s", (raw_id,))
    fila = cursor.fetchone()
    assert fila["estado"] == "resuelto"
    assert fila["resuelto_en"] is not None

    # Nada pendiente: una segunda llamada no encuentra nada que resolver.
    assert resolver_fallos_parseo(cursor, raw_document_id=raw_id) == 0


def test_registrar_fallo_parseo_redacta_el_detalle_antes_de_guardarlo(cursor):
    source_id = _source_id(cursor)
    raw_id = _raw_document_id(cursor, source_id, "redaccion")
    registrar_fallo_parseo(
        cursor, source_id=source_id, raw_document_id=raw_id, ingestion_run_id=None,
        version_parser="1", fingerprint_forma="forma-x",
        error=RuntimeError("falló con Authorization: Bearer sh-secreto-real"),
    )
    cursor.execute("SELECT detalle_error FROM parse_failures WHERE raw_document_id = %s", (raw_id,))
    detalle = cursor.fetchone()["detalle_error"]
    assert "sh-secreto-real" not in detalle
    assert "[redactado]" in detalle


# ---------------------------------------------------------------------------
# El gancho de reintento, de punta a punta — un fallo de parseo FABRICADO
# ---------------------------------------------------------------------------


class _FuenteFragil(FuenteBase):
    """Falla `extraer()` la primera vez (simula un cambio de forma en la
    fuente real) y anda la segunda (simula que alguien arregló el parser, o
    que la fuente volvió a andar sola)."""

    clave = "test_dlq_fragil"

    def __init__(self) -> None:
        self.llamadas = 0

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        self.llamadas += 1
        if self.llamadas == 1:
            raise KeyError("features")  # el fallo de parseo fabricado
        return [Observacion(tipo=TipoEvento.CORTE_TOTAL, descripcion_original="reintento ok", id_externo=doc.url)]


def test_gancho_de_reintento_completo(cursor):
    """Un `raw_document` sin observaciones se reintenta en la corrida
    siguiente; si sale bien, el fallo queda `resuelto` y la observación se
    inserta. Todo dentro de la misma transacción con rollback del fixture:
    no queda una fila escrita fuera de este test."""
    source_id = _source_id(cursor)
    fuente = _FuenteFragil()
    doc = DocumentoCrudo(url="http://test/gancho", contenido_texto='{"a": 1}')
    source = {"id": source_id}

    # Corrida 1: falla. El crudo queda persistido igual (razón de ser del DLQ).
    resultado_1 = _procesar_documento(cursor, fuente, source, None, doc, dry_run=False)
    assert resultado_1["resultado"] == "fallo_parseo"
    raw_id = resultado_1["raw_document_id"]
    assert raw_id is not None

    cursor.execute("SELECT contenido_texto FROM raw_documents WHERE id = %s", (raw_id,))
    assert cursor.fetchone()["contenido_texto"] == '{"a": 1}'

    cursor.execute(
        "SELECT estado, intentos FROM parse_failures WHERE raw_document_id = %s", (raw_id,)
    )
    fallo = cursor.fetchone()
    assert fallo["estado"] == "pendiente"
    assert fallo["intentos"] == 1

    cursor.execute("SELECT count(*) AS n FROM observations WHERE raw_document_id = %s", (raw_id,))
    assert cursor.fetchone()["n"] == 0

    # Corrida 2 (mismo `doc`, mismo hash): el gancho detecta el raw sin
    # observaciones y reintenta.
    resultado_2 = _procesar_documento(cursor, fuente, source, None, doc, dry_run=False)
    assert resultado_2["resultado"] == "nuevo"
    assert resultado_2["raw_document_id"] == raw_id  # el MISMO crudo, no uno nuevo
    assert len(resultado_2["observaciones"]) == 1

    cursor.execute("SELECT estado, resuelto_en FROM parse_failures WHERE raw_document_id = %s", (raw_id,))
    fallo_resuelto = cursor.fetchone()
    assert fallo_resuelto["estado"] == "resuelto"
    assert fallo_resuelto["resuelto_en"] is not None

    cursor.execute("SELECT count(*) AS n FROM observations WHERE raw_document_id = %s", (raw_id,))
    assert cursor.fetchone()["n"] == 1

    # Sólo hubo UN raw_document para las dos corridas: el reintento no volvió
    # a bajar ni a archivar nada.
    cursor.execute("SELECT count(*) AS n FROM raw_documents WHERE url = %s", (doc.url,))
    assert cursor.fetchone()["n"] == 1


class _FuenteQueNoDeberiaLlamarse(FuenteBase):
    clave = "test_dlq_no_deberia_llamarse"

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc):
        raise AssertionError("no debería volver a llamar a extraer() sobre este documento")


def test_un_raw_con_observaciones_no_se_reintenta(cursor):
    """Si el raw YA tiene observaciones, es un documento repetido de verdad
    (se procesó bien la vez pasada): no hay que volver a llamar `extraer()`."""
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/dlq/no-reintenta", contenido_texto="x")
    raw_id = _insertar_raw_de(cursor, source_id, doc)
    cursor.execute(
        """
        INSERT INTO observations (raw_document_id, source_id, tipo, descripcion_original, creado_en)
        VALUES (%s, %s, 'corte_total', 'ya procesado', now())
        """,
        (raw_id, source_id),
    )

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"
    assert resultado["raw_document_id"] == raw_id


def test_un_raw_sin_observaciones_y_sin_fallo_pendiente_no_se_reintenta(cursor):
    """EL CASO QUE DECIDE LA CONDICIÓN DEL GANCHO, y no es un borde.

    Un crudo sin observaciones no significa "el parseo falló". Casi siempre
    significa lo contrario: el parser corrió bien y no había nada que reportar.
    Medido sobre la base: **5.336 de 5.519 crudos (96,7 %) no tienen ninguna
    observación**, y 5.042 de ellos son de `medios`, donde el clasificador leyó el
    artículo y decidió que no era relevante.

    Si el gancho se disparara con "no tiene observaciones", cada vez que el RSS de
    `medios` vuelve a listar el mismo artículo se llamaría de nuevo a `extraer()`,
    que en esa fuente **cuesta una llamada de LLM**. Se pagaría en cada ciclo,
    para siempre, por una decisión ya tomada.

    `_FuenteQueNoDeberiaLlamarse` revienta si la llaman, así que este test falla
    ruidosamente si alguien vuelve a la condición vieja.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/dlq/sin-obs-sin-fallo", contenido_texto="x")
    raw_id = _insertar_raw_de(cursor, source_id, doc)

    # Sin observaciones y sin fila en `parse_failures`: es el caso `medios`.
    cursor.execute(
        "SELECT count(*) AS n FROM observations WHERE raw_document_id = %s", (raw_id,)
    )
    assert cursor.fetchone()["n"] == 0
    assert not tiene_fallo_pendiente(cursor, raw_document_id=raw_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"


def test_un_fallo_ya_resuelto_no_vuelve_a_reintentarse(cursor):
    """`resuelto` es final: si ya se pudo parsear, no se reintenta de nuevo.

    Sin esto, un crudo que falló una vez quedaría reintentándose para siempre
    aunque el reintento ya hubiera funcionado — el mismo costo que el caso de
    arriba, por otro camino.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/dlq/ya-resuelto", contenido_texto="x")
    raw_id = _insertar_raw_de(cursor, source_id, doc)
    registrar_fallo_parseo(
        cursor,
        source_id=source_id,
        raw_document_id=raw_id,
        ingestion_run_id=None,
        version_parser="1",
        fingerprint_forma="deadbeef",
        error=ValueError("reventó una vez"),
    )
    assert tiene_fallo_pendiente(cursor, raw_document_id=raw_id)
    resolver_fallos_parseo(cursor, raw_document_id=raw_id)
    assert not tiene_fallo_pendiente(cursor, raw_document_id=raw_id)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "repetido"


def test_dry_run_no_reintenta_ni_persiste(cursor):
    """El dry-run preserva su invariante de siempre: un hash repetido se
    saltea sin tocar la base, incluso si ese raw no tiene observaciones."""
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/dlq/dry-run", contenido_texto="x")
    raw_id = _insertar_raw_de(cursor, source_id, doc)

    resultado = _procesar_documento(
        cursor, _FuenteQueNoDeberiaLlamarse(), {"id": source_id}, None, doc, dry_run=True
    )
    assert resultado["resultado"] == "repetido"

    cursor.execute("SELECT count(*) AS n FROM parse_failures WHERE raw_document_id = %s", (raw_id,))
    assert cursor.fetchone()["n"] == 0


# ---------------------------------------------------------------------------
# UN REINTENTO ES UNA RELECTURA, NO UN HECHO NUEVO
# ---------------------------------------------------------------------------
# Los tres tests de acá abajo fijan la invariante más importante del gancho, y la
# que el DLQ violaba al principio. `CLAUDE.md` lo dice de `reprocess` y vale
# igual acá: **relee un documento; no es un hecho nuevo en el mundo**. Un
# reintento se dispara porque alguien arregló el parser, no porque la fuente haya
# publicado algo.


class _FuenteQueSiempreAnda(FuenteBase):
    """Anda siempre, y ADEMÁS registra si la transacción estaba marcada como
    reproceso cuando la llamaron.

    `persistir_extra` recibe el cursor, así que es el único lugar desde donde un
    test puede observar el GUC que `marcar_contexto` dejó — que es el mecanismo
    que habilita la guarda de `dedup.evidencia_sostiene_el_evento`.
    """

    clave = "test_dlq_anda"

    def __init__(self) -> None:
        self.llamadas = 0
        self.vio_reproceso: list[bool] = []

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        self.llamadas += 1
        return [Observacion(tipo=TipoEvento.CORTE_TOTAL, descripcion_original="anda", id_externo=doc.url)]

    def persistir_extra(self, cur, doc):
        if cur is not None:
            from core.revisiones import es_reproceso

            self.vio_reproceso.append(es_reproceso(cur))
        return None


def _crudo_viejo_con_fallo(cur, source_id: int, doc: DocumentoCrudo, dias: int = 5) -> int:
    """El estado real del que parte un reintento: un crudo ya bajado hace días,
    con un fallo de parseo sin resolver.

    Se construye insertando el crudo con `capturado_en` viejo, y NO envejeciendo
    uno nuevo: `raw_documents` es inmutable por trigger
    (`impedir_modificacion_raw_documents`), que es exactamente la invariante que
    hace que este camino importe.
    """
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto,
                                   capturado_en)
        VALUES (%s, %s, %s, %s, now() - make_interval(days => %s)) RETURNING id
        """,
        (source_id, doc.url, doc.hash(), doc.contenido_texto, dias),
    )
    raw_id = cur.fetchone()["id"]
    registrar_fallo_parseo(
        cur,
        source_id=source_id,
        raw_document_id=raw_id,
        ingestion_run_id=None,
        version_parser="1",
        fingerprint_forma="forma-vieja",
        error=KeyError("features"),
    )
    return raw_id


def test_un_reintento_no_le_devuelve_la_frescura_al_evento(cursor):
    """`creado_en` sale de `raw_documents.capturado_en`, no de `now()`.

    Es la consecuencia (b) de las tres que el proyecto midió: con `now()` el
    evento recupera la frescura y **gana +0,2 de confianza** al perder la
    penalidad por desactualización, por un documento que bajamos hace días.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reintento-frescura", contenido_texto='{"a": 1}')
    raw_id = _crudo_viejo_con_fallo(cursor, source_id, doc)

    resultado = _procesar_documento(
        cursor, _FuenteQueSiempreAnda(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "nuevo"

    cursor.execute(
        "SELECT now() - creado_en AS antiguedad FROM observations WHERE raw_document_id = %s",
        (raw_id,),
    )
    fila = cursor.fetchone()
    assert fila is not None, "el reintento tenía que insertar la observación"
    assert fila["antiguedad"] > timedelta(days=4), (
        "la observación quedó con la fecha del reintento y no la del documento: "
        "eso le devuelve la frescura al evento y con ella +0,2 de confianza"
    )


def test_un_reintento_corre_bajo_contexto_de_reproceso(cursor):
    """Consecuencia (a): la marca de reproceso es lo que habilita la guarda.

    `dedup._evento_por_clave_estable` sólo aplica
    `evidencia_sostiene_el_evento` antes de reabrir un `vencido` cuando
    `es_reproceso(cur)` es verdadero. Sin la marca, el reintento reabre sin
    condición — el caso medido del `raw_document` 25, que resucitaba los eventos
    182, 439 y 441.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reintento-guarda", contenido_texto='{"a": 1}')
    _crudo_viejo_con_fallo(cursor, source_id, doc)

    fuente = _FuenteQueSiempreAnda()
    _procesar_documento(cursor, fuente, {"id": source_id}, None, doc, dry_run=False)
    assert fuente.vio_reproceso == [True], (
        "el reintento corrió como ingesta normal: reabriría un vencido sin pasar "
        "por la guarda"
    )


def test_un_documento_nuevo_NO_corre_como_reproceso(cursor):
    """El par del test de arriba, y hace falta: si `es_reproceso` fuera siempre
    verdadero, una ingesta de verdad dejaría de reabrir un `vencido` cuando la
    llegada del documento SÍ es la novedad."""
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/documento-nuevo", contenido_texto='{"b": 2}')

    fuente = _FuenteQueSiempreAnda()
    resultado = _procesar_documento(
        cursor, fuente, {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "nuevo"
    assert fuente.vio_reproceso == [False]

    cursor.execute(
        "SELECT now() - creado_en AS antiguedad FROM observations WHERE raw_document_id = %s",
        (resultado["raw_document_id"],),
    )
    assert cursor.fetchone()["antiguedad"] < timedelta(minutes=5), (
        "un documento nuevo se lee AHORA: su observación no puede nacer vieja"
    )


def test_un_reintento_que_descubre_un_evento_nuevo_deja_un_alta(cursor):
    """Consecuencia (c), y con el matiz que importa: `reproceso` aplica a los
    UPDATE, no al nacimiento de un evento.

    El trigger de `event_revisiones` escribe `'alta'` sin condición cuando el
    evento se INSERTA (migración 053, la rama de evento nuevo), y está bien: un
    reintento que descubre un hecho que nadie tenía registrado **sí** es un
    evento nuevo, aunque lo estemos aprendiendo tarde. Lo que no puede pasar es
    que un reintento deje un `cambio` sobre un evento que ya existía —eso sería
    volatilidad nuestra contada como volatilidad del mundo— y eso lo garantiza el
    contexto de reproceso, que el test de arriba comprueba directamente.

    Este test queda para fijar la mitad que sí es un `alta` legítimo: si alguien
    "corrigiera" el trigger para marcar `reproceso` también en el INSERT, se
    perdería la fecha de nacimiento de los eventos que entran por esta vía.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/reintento-motivo", contenido_texto='{"a": 1}')
    raw_id = _crudo_viejo_con_fallo(cursor, source_id, doc)

    _procesar_documento(
        cursor, _FuenteQueSiempreAnda(), {"id": source_id}, None, doc, dry_run=False
    )

    cursor.execute(
        """
        SELECT DISTINCT r.motivo
          FROM event_revisiones r
          JOIN observations o ON o.event_id = r.event_id
         WHERE o.raw_document_id = %s
        """,
        (raw_id,),
    )
    motivos = {f["motivo"] for f in cursor.fetchall()}
    assert motivos == {"alta"}, (
        f"se esperaba sólo el alta del evento nuevo y salió {motivos}"
    )
    assert "cambio" not in motivos


def test_el_dry_run_ejercita_el_reintento_y_no_escribe(cursor):
    """El flujo natural después de arreglar un parser es `run --dry-run`.

    Si el dry-run saliera por "repetido", ese comando imprimiría "repetido" sin
    haber llamado a `extraer()` ni una vez — o sea sin probar el arreglo, que es
    exactamente para lo que se corre.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/dry-run-reintento", contenido_texto='{"a": 1}')
    raw_id = _crudo_viejo_con_fallo(cursor, source_id, doc)

    fuente = _FuenteQueSiempreAnda()
    resultado = _procesar_documento(
        cursor, fuente, {"id": source_id}, None, doc, dry_run=True
    )
    assert resultado["resultado"] == "nuevo", "el dry-run tiene que probar el arreglo"
    assert fuente.llamadas == 1, "no llamó a extraer()"

    # Y no escribió nada: ni observaciones, ni resolvió el fallo.
    cursor.execute("SELECT count(*) AS n FROM observations WHERE raw_document_id = %s", (raw_id,))
    assert cursor.fetchone()["n"] == 0
    assert tiene_fallo_pendiente(cursor, raw_document_id=raw_id)


# ---------------------------------------------------------------------------
# `persistir_extra` también está cubierto: es donde parsean ocho fuentes
# ---------------------------------------------------------------------------


class _FuenteQueRevientaEnLasSeries(FuenteBase):
    """`extraer()` devuelve `[]` y el parseo real vive en `persistir_extra`.

    Es el contrato de `clima`, `conae`, `ina`, `ana`, `tiepre`, `fwi`,
    `inundacion` y `snmf`: no producen observaciones, producen series.
    """

    clave = "test_dlq_series"

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        return []

    def persistir_extra(self, cur, doc):
        if cur is None:
            return None
        # Escribe ANTES de fallar: es lo que deja la transacción abortada si no
        # hay savepoint, y por eso el savepoint no es una precaución sino un
        # requisito.
        cur.execute("SELECT 1")
        raise KeyError("timeSeries")


def test_un_fallo_en_persistir_extra_no_se_lleva_el_crudo(cursor):
    """La promesa de la migración 079 tiene que valer para la capa de medición.

    Para ocho fuentes `extraer()` devuelve `[]` por contrato y todo el parseo
    está en `persistir_extra`. Si un cambio de forma de Open-Meteo, ANA o GloFAS
    saliera de ahí sin cobertura del DLQ, el rollback por documento se llevaría
    el INSERT del crudo — la pérdida exacta que el DLQ existe para evitar. Y
    `tiepre` no tiene backfill posible.
    """
    source_id = _source_id(cursor)
    doc = DocumentoCrudo(url="http://test/series-revientan", contenido_texto='{"t": []}')

    resultado = _procesar_documento(
        cursor, _FuenteQueRevientaEnLasSeries(), {"id": source_id}, None, doc, dry_run=False
    )
    assert resultado["resultado"] == "fallo_parseo"
    raw_id = resultado["raw_document_id"]
    assert raw_id is not None

    # El crudo sobrevive, con su texto.
    cursor.execute("SELECT contenido_texto FROM raw_documents WHERE id = %s", (raw_id,))
    assert cursor.fetchone()["contenido_texto"] == '{"t": []}'
    # Y quedó el rastro del fallo, que es lo que el savepoint hace posible.
    assert tiene_fallo_pendiente(cursor, raw_document_id=raw_id)
    cursor.execute(
        "SELECT tipo_error FROM parse_failures WHERE raw_document_id = %s", (raw_id,)
    )
    assert cursor.fetchone()["tipo_error"] == "KeyError"
