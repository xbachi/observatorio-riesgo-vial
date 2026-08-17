"""El tope de reintentos del DLQ, ejercitado desde `_procesar_documento`.

`core/dlq.alcanzo_tope_reintentos` existía desde la migración 084 y **nadie la
llamaba**: `runner._procesar_documento` reintentaba siempre que hubiera un fallo
pendiente, sin tope, que es justo el problema que la migración 079 documenta en
su propia motivación ("no hay backoff ni tope de intentos"). CLAUDE.md ya lo
enunciaba como hecho consumado, así que la afirmación era falsa.

Acá se fija la conducta de punta a punta, contra Postgres de verdad (fixture
`cursor`, siempre rollback), con una fuente que **nunca** anda: sin tope
reintentaría eternamente.

Y la mitad que importa tanto como el tope: **en dry-run no se aplica**. El flujo
natural después de tocar un parser es `run --source X --dry-run` para ver si
anda, y ahí salir por "repetido" imprimiría eso sin haber probado el arreglo ni
una vez.
"""

from __future__ import annotations

from core.modelos import Observacion, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase, _procesar_documento


class _FuenteQueSiempreRompe(FuenteBase):
    """Nunca extrae nada: cada corrida suma un intento a `parse_failures`."""

    clave = "test_tope_dlq"
    version_parser = "1"

    def __init__(self) -> None:
        self.llamadas = 0

    def descargar(self, corredor=None):
        return []

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        self.llamadas += 1
        raise KeyError("features")


class _FuenteArreglada(_FuenteQueSiempreRompe):
    """El mismo parser, arreglado y con la versión subida."""

    version_parser = "2"

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        self.llamadas += 1
        return [
            Observacion(
                tipo=TipoEvento.CORTE_TOTAL,
                descripcion_original="parser arreglado",
                id_externo=doc.url,
            )
        ]


def _source_id(cur) -> int:
    cur.execute("SELECT id FROM sources LIMIT 1")
    fila = cur.fetchone()
    assert fila is not None, "la tabla `sources` está vacía: falta seed para correr este test"
    return fila["id"]


def _max_intentos() -> int:
    from core.dlq import _leer_max_intentos

    return _leer_max_intentos()


def test_al_agotar_el_tope_deja_de_reintentar(cursor):
    tope = _max_intentos()
    fuente = _FuenteQueSiempreRompe()
    doc = DocumentoCrudo(url="http://test/tope-dlq", contenido_texto='{"a": 1}')
    source = {"id": _source_id(cursor)}

    for n in range(tope):
        resultado = _procesar_documento(cursor, fuente, source, None, doc, dry_run=False)
        assert resultado["resultado"] == "fallo_parseo", f"corrida {n + 1} de {tope}"
    raw_id = resultado["raw_document_id"]

    cursor.execute(
        "SELECT intentos FROM parse_failures WHERE raw_document_id = %s", (raw_id,)
    )
    assert cursor.fetchone()["intentos"] == tope
    assert fuente.llamadas == tope

    # La corrida siguiente ya no vuelve a llamar al parser roto.
    resultado_extra = _procesar_documento(cursor, fuente, source, None, doc, dry_run=False)
    assert resultado_extra["resultado"] == "repetido"
    assert resultado_extra["raw_document_id"] == raw_id
    assert fuente.llamadas == tope, "el parser no tendría que haberse llamado de nuevo"

    # Y el fallo sigue PENDIENTE: el tope frena el reintento, no cierra la cola.
    cursor.execute(
        "SELECT estado, intentos FROM parse_failures WHERE raw_document_id = %s", (raw_id,)
    )
    fila = cursor.fetchone()
    assert fila["estado"] == "pendiente"
    assert fila["intentos"] == tope, "una corrida bloqueada no suma intento"


def test_subir_la_version_del_parser_libera_el_reintento(cursor):
    """El tope es por `(crudo, version_parser)`: arreglar el parser y subir la
    versión merece un reintento limpio, no hereda el castigo de la rota."""
    tope = _max_intentos()
    rota = _FuenteQueSiempreRompe()
    doc = DocumentoCrudo(url="http://test/tope-dlq-version", contenido_texto='{"a": 1}')
    source = {"id": _source_id(cursor)}

    for _ in range(tope):
        resultado = _procesar_documento(cursor, rota, source, None, doc, dry_run=False)
    raw_id = resultado["raw_document_id"]
    assert _procesar_documento(cursor, rota, source, None, doc, dry_run=False)["resultado"] == "repetido"

    arreglada = _FuenteArreglada()
    resultado = _procesar_documento(cursor, arreglada, source, None, doc, dry_run=False)
    assert resultado["resultado"] == "nuevo"
    assert resultado["raw_document_id"] == raw_id
    assert arreglada.llamadas == 1


def test_el_dry_run_ignora_el_tope(cursor):
    """Si el tope aplicara en dry-run, probar un arreglo de parser sin subir la
    versión imprimiría "repetido" sin haber corrido el parser."""
    tope = _max_intentos()
    fuente = _FuenteQueSiempreRompe()
    doc = DocumentoCrudo(url="http://test/tope-dlq-dryrun", contenido_texto='{"a": 1}')
    source = {"id": _source_id(cursor)}

    for _ in range(tope):
        _procesar_documento(cursor, fuente, source, None, doc, dry_run=False)
    llamadas_reales = fuente.llamadas

    resultado = _procesar_documento(cursor, fuente, source, None, doc, dry_run=True)
    assert resultado["resultado"] != "repetido"
    assert fuente.llamadas == llamadas_reales + 1, "el dry-run tiene que haber corrido el parser"
