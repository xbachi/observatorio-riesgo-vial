"""Ausencia en el snapshot = fin del hecho (`FuenteBase.es_snapshot`).

Una fuente que publica el ESTADO COMPLETO de su dominio lo dice también por
omisión: lo que estaba y ya no está, terminó. El problema que esto arregla,
medido contra el portal de SINAME el 2026-08-20: **29 pasos fronterizos que
Gendarmería daba `abierto` figuraban como `frontera_cerrada` activos**, el más
viejo con 4 h 12 min de atraso, porque `pasos_gna` sólo emite observación por
paso CERRADO y reabrir no produce nada — el único que los cerraba era
`marcar_vencidos` con su regla de horas.

Lo que estos tests fijan no es el arreglo de esa fuente sino **las guardas**,
que son lo que hace que prender el flag no borre hechos vivos. Cada una está
acá porque sin ella el mecanismo miente en un caso concreto.

Contra Postgres de verdad, dentro del fixture `cursor` (rollback).
"""

from __future__ import annotations

from core.dedup import cerrar_ausentes_del_snapshot, consolidar_observacion
from core.modelos import Observacion, TipoEvento
from core.runner import DocumentoCrudo, _insertar_observacion


def _source_id(cur, clave: str) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


def _evento(cur, source_id: int, id_externo: str, url: str) -> int:
    doc = DocumentoCrudo(url=url, contenido_texto=id_externo)
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (source_id, doc.url, doc.hash(), doc.contenido_texto),
    )
    raw_id = cur.fetchone()["id"]
    obs = Observacion(
        tipo=TipoEvento.FRONTERA_CERRADA,
        descripcion_original=f"cierre de prueba {id_externo}",
        id_externo=id_externo,
    )
    obs_id = _insertar_observacion(cur, obs, raw_id, source_id)
    return consolidar_observacion(cur, obs_id)


def _estado(cur, event_id: int) -> str:
    cur.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    return cur.fetchone()["estado"]


def test_lo_que_salio_del_snapshot_se_cierra(cursor):
    sid = _source_id(cursor, "pasos_gna")
    sigue = _evento(cursor, sid, "test_snap_sigue", "http://test/snap-1")
    se_fue = _evento(cursor, sid, "test_snap_se_fue", "http://test/snap-2")

    cerrados = cerrar_ausentes_del_snapshot(
        cursor, source_id=sid, ids_vistos={"test_snap_sigue"}
    )

    assert se_fue in cerrados
    assert sigue not in cerrados
    assert _estado(cursor, se_fue) == "vencido"
    assert _estado(cursor, sigue) == "activo"


def test_un_snapshot_vacio_no_cierra_nada(cursor):
    """La guarda de servidor caído, generalizada.

    Un feed que vuelve vacío y un mundo sin novedades son indistinguibles desde
    acá, y confundirlos borra el tablero entero de un saque. Se paga con que un
    mundo genuinamente sin novedades caiga al vencimiento por cadencia, que es
    la falla segura.
    """
    sid = _source_id(cursor, "pasos_gna")
    vivo = _evento(cursor, sid, "test_snap_vacio", "http://test/snap-3")

    # Acá sí vale el `== []`: la función corta antes de tocar la base.
    assert cerrar_ausentes_del_snapshot(cursor, source_id=sid, ids_vistos=set()) == []
    assert _estado(cursor, vivo) == "activo"


def test_no_se_cierra_lo_que_otra_fuente_todavia_sostiene(cursor):
    """Si GNA calla pero Vialidad de Chile sigue diciendo que el paso está
    cerrado, el hecho no terminó: terminó lo que vemos por UN canal. Ese caso
    lo resuelve la contradicción o el vencimiento, no este cierre."""
    gna = _source_id(cursor, "pasos_gna")
    chile = _source_id(cursor, "pasos_cl")
    event_id = _evento(cursor, gna, "test_snap_dos_fuentes", "http://test/snap-4")

    # La otra fuente cuelga su propia evidencia del MISMO evento.
    doc = DocumentoCrudo(url="http://test/snap-4-cl", contenido_texto="cl")
    cursor.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (chile, doc.url, doc.hash(), doc.contenido_texto),
    )
    raw_cl = cursor.fetchone()["id"]
    obs_cl = _insertar_observacion(
        cursor,
        Observacion(
            tipo=TipoEvento.FRONTERA_CERRADA,
            descripcion_original="cierre de prueba, canal chileno",
            id_externo="test_snap_dos_fuentes_cl",
        ),
        raw_cl,
        chile,
    )
    cursor.execute(
        "UPDATE observations SET event_id = %s WHERE id = %s", (event_id, obs_cl)
    )

    # Se afirma sobre ESTE evento y no sobre la lista entera: el fixture corre
    # contra la base real, que tiene eventos de la misma fuente, y un `== []`
    # ataría el test a lo que el scheduler haya ingerido hace un minuto.
    cerrados = cerrar_ausentes_del_snapshot(cursor, source_id=gna, ids_vistos={"otro"})
    assert event_id not in cerrados
    assert _estado(cursor, event_id) == "activo"


def test_no_se_cierra_lo_que_todavia_no_ocurrio(cursor):
    """Salvaguarda innegociable, la misma de `marcar_vencidos`: un anuncio o un
    pronóstico con `ocurrido_desde` futuro no se cierra, o se borraría la
    evidencia que sostiene toda la métrica de anticipación."""
    sid = _source_id(cursor, "pasos_gna")
    futuro = _evento(cursor, sid, "test_snap_futuro", "http://test/snap-5")
    cursor.execute(
        "UPDATE events SET ocurrido_desde = now() + interval '2 days' WHERE id = %s",
        (futuro,),
    )

    cerrados = cerrar_ausentes_del_snapshot(cursor, source_id=sid, ids_vistos={"otro"})
    assert futuro not in cerrados
    assert _estado(cursor, futuro) == "activo"


def test_tomtom_declara_que_una_corrida_por_corredor_no_es_el_dominio():
    """`es_snapshot` es una propiedad de la FUENTE; `snapshot_completo`, de la
    CORRIDA. Confundirlas cierra hechos vivos: los 12 bboxes de TomTom están
    repartidos en 3 corredores y los eventos no respetan esa división (medido:
    94 de 280 eventos vivos están etiquetados `{c1,c2}`)."""
    from sources.tomtom.fuente import FuenteTomTom

    fuente = FuenteTomTom()
    assert fuente.es_snapshot is True
    assert fuente.snapshot_completo(None) is True
    assert fuente.snapshot_completo("c1") is False

    # Y el tope mensual corta la descarga a la mitad dejando la corrida en `ok`:
    # ahí la ausencia no dice que el incidente terminó, dice que dejamos de
    # mirar para no pasarnos de cuota.
    fuente._truncada_por_cuota = True
    assert fuente.snapshot_completo(None) is False
