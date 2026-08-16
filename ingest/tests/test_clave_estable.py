"""Identidad estable de eventos (`events.clave_estable`, migración 038).

El bug que estos tests fijan es el más caro que tuvo el proyecto: `events`
llegó a tener ids hasta 37.038 con 281 filas vivas, y 28.385 de 30.536 filas de
`amenaza_evidencia` perdieron el enlace a su evento.

La causa, reproducida entera: hasta la migración 038 la identidad del evento
vivía en `observations.id_externo`, y `reprocesar_raw_document` **borra las
observaciones antes de reconsolidar**. O sea, el reproceso destruía la llave de
búsqueda justo antes de necesitarla. Medido sobre el crudo 493 (`smn_alertas`,
83 observaciones): un solo `reprocess` regeneraba los 83 eventos, ids
36.956-37.038 → 43.377-43.459.

El test que faltaba y que explica todo es `test_reprocesar_dos_veces_da_el_mismo_evento`.
"""

from __future__ import annotations

from datetime import datetime, timezone

from core.dedup import (
    clave_estable_de_observacion,
    consolidar_observacion,
    eliminar_eventos_huerfanos,
)
from core.modelos import Observacion, TipoEvento
from core.runner import _insertar_observacion

AHORA = datetime(2026, 8, 15, 23, 30, tzinfo=timezone.utc)


def obs(**kwargs) -> dict:
    base = {
        "src_clave": "tomtom",
        "id_externo": None,
        "tipo": "corte_total",
        "ruta": None,
        "km_desde": None,
        "localidad": None,
        "ocurrido_desde": None,
        "vigencia_desde": None,
        "publicado_en": None,
    }
    base.update(kwargs)
    return base


# --- formato de la clave ---------------------------------------------------


def test_id_externo_gana_sobre_todo_lo_demas():
    """Es la llave más fuerte: es el identificador que la fuente misma le puso al
    hecho, y hoy cubre las 281 filas vivas."""
    clave = clave_estable_de_observacion(
        obs(id_externo="abc123", ruta="RN9", km_desde=100)
    )
    assert clave == "tomtom:abc123"


def test_paso_fronterizo_usa_la_localidad():
    """Un paso es un LUGAR, no una progresiva: ninguna de las tres fuentes
    publica ruta ni km."""
    clave = clave_estable_de_observacion(
        obs(tipo="frontera_cerrada", localidad="  Paso  Pino   Hachado ")
    )
    assert clave == "frontera_cerrada:paso pino hachado"


def test_hecho_de_ruta_usa_tipo_ruta_decena_y_dia():
    clave = clave_estable_de_observacion(
        obs(ruta="Ruta Nacional 9", km_desde=137.4, ocurrido_desde=AHORA)
    )
    # 137,4 cae en la decena 130; 23:30 UTC del 15 son las 20:30 ART del 15.
    assert clave == "corte_total:RN9:130:2026-08-15"


def test_el_dia_es_el_argentino_no_el_utc():
    """23:30 ART del 15 son las 02:30 UTC del 16. El día del hecho es el que lee
    quien mira el dashboard, no el de UTC."""
    momento = datetime(2026, 8, 16, 2, 30, tzinfo=timezone.utc)
    clave = clave_estable_de_observacion(
        obs(ruta="RN9", km_desde=10, ocurrido_desde=momento)
    )
    assert clave.endswith(":2026-08-15")


def test_sin_ocurrido_desde_cae_a_vigencia_y_despues_a_publicado():
    solo_vigencia = clave_estable_de_observacion(
        obs(ruta="RN9", km_desde=10, vigencia_desde=AHORA)
    )
    solo_publicado = clave_estable_de_observacion(
        obs(ruta="RN9", km_desde=10, publicado_en=AHORA)
    )
    assert solo_vigencia == solo_publicado == "corte_total:RN9:10:2026-08-15"


def test_sin_ninguna_fecha_la_clave_dice_sin_fecha_y_no_inventa():
    clave = clave_estable_de_observacion(obs(ruta="RN9", km_desde=10))
    assert clave == "corte_total:RN9:10:sin-fecha"


def test_sin_llave_honesta_devuelve_none():
    """Sin id propio, sin localidad de paso y sin ruta+km no hay clave. Se
    prefiere `None` (y caer en la dedup geométrica) antes que inventar una
    llave con campos que cambian."""
    assert clave_estable_de_observacion(obs()) is None
    assert clave_estable_de_observacion(obs(ruta="RN9")) is None


def test_la_clave_no_depende_de_nuestro_reloj():
    """LA propiedad que hace que esto funcione. Si la clave dependiera de
    `creado_en` o `primera_vez_visto`, cada corrida crearía un evento nuevo:
    exactamente el bug que se está arreglando."""
    momento_a = datetime(2026, 8, 15, 8, 0, tzinfo=timezone.utc)
    momento_b = datetime(2026, 8, 15, 20, 0, tzinfo=timezone.utc)
    base = dict(ruta="RN9", km_desde=100, ocurrido_desde=AHORA)
    a = clave_estable_de_observacion(obs(creado_en=momento_a, **base))
    b = clave_estable_de_observacion(obs(creado_en=momento_b, **base))
    assert a == b


def test_la_clave_es_estable_ante_km_que_se_mueve_dentro_de_la_decena():
    a = clave_estable_de_observacion(obs(ruta="RN9", km_desde=131, ocurrido_desde=AHORA))
    b = clave_estable_de_observacion(obs(ruta="RN9", km_desde=139, ocurrido_desde=AHORA))
    assert a == b


# --- contra Postgres -------------------------------------------------------


def _source_id(cur, clave: str) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


def _crudo_de_prueba(cur, source_id: int, sufijo: str) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (source_id, f"http://test/{sufijo}", f"hash-test-{sufijo}", "x"),
    )
    return cur.fetchone()["id"]


def _observacion(id_externo: str) -> Observacion:
    return Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte de prueba de identidad estable",
        id_externo=id_externo,
    )


def test_reprocesar_dos_veces_da_el_mismo_evento(cursor):
    """EL test que faltaba.

    Simula lo que hace `reprocesar_raw_document`: borra las observaciones del
    crudo y las vuelve a consolidar. Antes de la clave estable esto creaba un
    evento nuevo cada vez, porque la única identidad (`observations.id_externo`)
    se borraba en el DELETE de la línea anterior.
    """
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "identidad")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-42"), raw_id, source_id)
    primero = consolidar_observacion(cursor, obs_id)

    for _ in range(2):
        cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
        obs_id = _insertar_observacion(
            cursor, _observacion("alerta-42"), raw_id, source_id
        )
        assert consolidar_observacion(cursor, obs_id) == primero

    cursor.execute("SELECT clave_estable FROM events WHERE id = %s", (primero,))
    assert cursor.fetchone()["clave_estable"] == "smn_alertas:alerta-42"


def test_el_reproceso_no_quema_ids_de_events(cursor):
    """La consecuencia medible: la secuencia no avanza al reprocesar.

    `max(id)/count(*)` valía 132 justamente porque cada reproceso consumía un id
    nuevo por observación y tiraba el viejo.
    """
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "sin-quemar")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-99"), raw_id, source_id)
    consolidar_observacion(cursor, obs_id)

    cursor.execute("SELECT last_value FROM events_id_seq")
    antes = cursor.fetchone()["last_value"]

    for _ in range(3):
        cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
        obs_id = _insertar_observacion(
            cursor, _observacion("alerta-99"), raw_id, source_id
        )
        consolidar_observacion(cursor, obs_id)

    cursor.execute("SELECT last_value FROM events_id_seq")
    assert cursor.fetchone()["last_value"] == antes


def test_evento_vencido_con_la_misma_clave_se_reabre(cursor):
    """Si el hecho vuelve a reportarse con la misma llave es EL MISMO hecho.

    Crear un gemelo sería volver al problema que la clave resuelve — y además la
    columna es UNIQUE, así que no hay gemelo posible.
    """
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "reapertura")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-77"), raw_id, source_id)
    event_id = consolidar_observacion(cursor, obs_id)

    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))
    cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))

    obs_id = _insertar_observacion(cursor, _observacion("alerta-77"), raw_id, source_id)
    assert consolidar_observacion(cursor, obs_id) == event_id

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "activo"


def test_evento_desmentido_no_se_reabre(cursor):
    """Un veredicto humano no lo revierte una observación más."""
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "desmentido")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-66"), raw_id, source_id)
    event_id = consolidar_observacion(cursor, obs_id)

    cursor.execute("UPDATE events SET estado = 'desmentido' WHERE id = %s", (event_id,))
    cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))

    obs_id = _insertar_observacion(cursor, _observacion("alerta-66"), raw_id, source_id)
    assert consolidar_observacion(cursor, obs_id) == event_id

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["estado"] == "desmentido"


# --- huérfanos con evidencia colgada ---------------------------------------


def test_huerfano_con_evidencia_se_cierra_en_vez_de_borrarse(cursor):
    """Borrar el evento pone en NULL el `event_id` de `amenaza_evidencia`
    (migración 035) y la inferencia deja de ser auditable. Ya pasó con 28.385
    filas: es el activo más caro del proyecto."""
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "huerfano-con-evidencia")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-55"), raw_id, source_id)
    event_id = consolidar_observacion(cursor, obs_id)

    cursor.execute("SELECT id FROM red_vial LIMIT 1")
    tramo = cursor.fetchone()
    assert tramo is not None, "hace falta al menos un tramo en `red_vial`"
    cursor.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, desde, hasta, probabilidad,
                              estado, version_reglas)
        VALUES (%s, 6, now(), now() + interval '6 hours', 0.5, 'WATCH', 'test')
        RETURNING id
        """,
        (tramo["id"],),
    )
    amenaza_id = cursor.fetchone()["id"]
    cursor.execute(
        "INSERT INTO amenaza_evidencia (amenaza_id, senal, event_id) VALUES (%s, %s, %s)",
        (amenaza_id, "evento", event_id),
    )

    cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
    eliminar_eventos_huerfanos(cursor, [event_id])

    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    fila = cursor.fetchone()
    assert fila is not None, "el evento se borró y arrastró el enlace de la evidencia"
    assert fila["estado"] == "vencido"

    cursor.execute(
        "SELECT event_id FROM amenaza_evidencia WHERE amenaza_id = %s", (amenaza_id,)
    )
    assert cursor.fetchone()["event_id"] == event_id


def test_huerfano_sin_evidencia_si_se_borra(cursor):
    """Sin nadie que lo mire es residuo técnico puro: la evidencia de fondo sigue
    en `raw_documents`, que es inmutable."""
    source_id = _source_id(cursor, "smn_alertas")
    raw_id = _crudo_de_prueba(cursor, source_id, "huerfano-solo")

    obs_id = _insertar_observacion(cursor, _observacion("alerta-44"), raw_id, source_id)
    event_id = consolidar_observacion(cursor, obs_id)

    cursor.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
    assert eliminar_eventos_huerfanos(cursor, [event_id]) == 1

    cursor.execute("SELECT 1 FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone() is None
