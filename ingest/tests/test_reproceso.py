"""Un reproceso relee un documento; NO es un hecho nuevo en el mundo.

Tres defectos medidos que salían todos de confundir esas dos cosas, y que estos
tests fijan:

1. **Resucitaba muertos.** `cli.py reprocess --raw-document 25` pasó los eventos
   182, 439 y 441 de `vencido` a `activo`. Nadie volvió a reportar esos cortes:
   volvimos a parsear un JSON del día anterior. Quedó registrado en
   `event_revisiones` (revisiones 469-471, `motivo = 'reproceso'`,
   `campos_cambiados = {estado}`), que es como se detectó.
2. **Le reseteaba la frescura al evento.** Las observaciones se reinsertaban con
   `creado_en = now()`, así que la penalidad de −0,2 por más de 24 h sin
   actualizar desaparecía y la confianza saltaba 0,2 sin que nadie reportara
   nada.
3. La evidencia de una amenaza no anotaba QUÉ VERSIÓN del evento se usó
   (migración 054).

Contra Postgres de verdad donde hace falta, siempre dentro del fixture `cursor`,
que hace rollback: no queda una sola fila escrita.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.dedup import consolidar_observacion, evidencia_sostiene_el_evento
from core.modelos import Observacion, TipoEvento
from core.revisiones import evento_usado_por_evidencia, marcar_contexto
from core.runner import _insertar_observacion

AHORA = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)


# --------------------------------------------------------------------------
# el criterio: ¿esta evidencia sostiene el evento?
# --------------------------------------------------------------------------


def _obs(**campos) -> dict:
    base = {"creado_en": AHORA, "vigencia_hasta": None, "ocurrido_desde": None}
    base.update(campos)
    return base


def test_evidencia_recien_leida_sostiene_el_evento():
    assert evidencia_sostiene_el_evento(_obs(), AHORA)


def test_evidencia_sin_fin_declarado_caduca_a_las_6_horas():
    """Regla 2 de `marcar_vencidos`: sin fin declarado y sin reportes hace más
    de `horas_vencimiento_sin_fin`."""
    assert evidencia_sostiene_el_evento(_obs(creado_en=AHORA - timedelta(hours=5)), AHORA)
    assert not evidencia_sostiene_el_evento(
        _obs(creado_en=AHORA - timedelta(hours=7)), AHORA
    )


def test_un_fin_declarado_ya_pasado_no_sostiene_nada_aunque_el_documento_sea_de_recien():
    """El caso `snmf`: documento capturado hace una hora, focos cuya ventana
    terminó hace una semana. Es la prueba de que el criterio NO puede ser la
    antigüedad del documento sola."""
    assert not evidencia_sostiene_el_evento(
        _obs(vigencia_hasta=AHORA - timedelta(days=7)), AHORA
    )


def test_con_fin_declarado_en_el_futuro_aguanta_hasta_el_abandono():
    """Regla 3: 48 h sin que nadie lo mencione."""
    futuro = _obs(vigencia_hasta=AHORA + timedelta(days=30))
    assert evidencia_sostiene_el_evento(
        {**futuro, "creado_en": AHORA - timedelta(hours=40)}, AHORA
    )
    assert not evidencia_sostiene_el_evento(
        {**futuro, "creado_en": AHORA - timedelta(hours=60)}, AHORA
    )


def test_la_salvaguarda_de_ventana_futura_se_respeta():
    """Un feriado anunciado con dos semanas de anticipación se publica una vez.
    La regla 3 no se le aplica: es exactamente el hecho que el observatorio
    existe para anticipar."""
    assert evidencia_sostiene_el_evento(
        _obs(
            creado_en=AHORA - timedelta(hours=60),
            vigencia_hasta=AHORA + timedelta(days=14),
            ocurrido_desde=AHORA + timedelta(days=13),
        ),
        AHORA,
    )


def test_sin_observacion_no_se_reabre_nada():
    assert not evidencia_sostiene_el_evento(None, AHORA)


# --------------------------------------------------------------------------
# ayudas con base
# --------------------------------------------------------------------------


def _source_id(cur, clave: str = "smn_alertas") -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


def _crudo(cur, source_id: int, sufijo: str, capturado_en: datetime | None = None) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto,
                                   capturado_en)
        VALUES (%s, %s, %s, 'x', COALESCE(%s::timestamptz, now())) RETURNING id
        """,
        (source_id, f"http://test/{sufijo}", f"hash-reproceso-{sufijo}", capturado_en),
    )
    return cur.fetchone()["id"]


def _observacion(id_externo: str) -> Observacion:
    return Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte de prueba de reproceso",
        id_externo=id_externo,
    )


def _estado(cur, event_id: int) -> str:
    cur.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    return cur.fetchone()["estado"]


def _confianza(cur, event_id: int) -> float:
    cur.execute("SELECT confianza FROM events WHERE id = %s", (event_id,))
    return float(cur.fetchone()["confianza"])


def _reinsertar(cur, raw_id: int, source_id: int, id_externo: str, creado_en=None) -> int:
    """Lo que hace `reprocesar_raw_document`: borra y vuelve a consolidar."""
    cur.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
    obs_id = _insertar_observacion(
        cur, _observacion(id_externo), raw_id, source_id, creado_en=creado_en
    )
    return consolidar_observacion(cur, obs_id)


# --------------------------------------------------------------------------
# 1. el reproceso no resucita muertos
# --------------------------------------------------------------------------


def test_el_reproceso_no_reabre_un_evento_vencido_con_evidencia_vieja(cursor):
    """EL test del bug: eventos 182, 439 y 441 pasaron de `vencido` a `activo`
    por releer un JSON del día anterior."""
    source_id = _source_id(cursor)
    viejo = datetime.now(timezone.utc) - timedelta(days=3)
    raw_id = _crudo(cursor, source_id, "vencido-viejo", capturado_en=viejo)

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-1", creado_en=viejo)
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    marcar_contexto(cursor, motivo="reproceso")
    assert _reinsertar(cursor, raw_id, source_id, "reproc-1", creado_en=viejo) == event_id
    assert _estado(cursor, event_id) == "vencido"


def test_una_ingesta_normal_si_reabre(cursor):
    """La reapertura NO se rompe: sin la marca de reproceso, un reporte nuevo
    del mismo hecho revive el evento. Es lo que sostiene la identidad."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "vencido-ingesta")

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-2")
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    # sin `marcar_contexto`: es una corrida normal
    assert _reinsertar(cursor, raw_id, source_id, "reproc-2") == event_id
    assert _estado(cursor, event_id) == "activo"


def test_el_reproceso_de_un_documento_recien_leido_si_reabre(cursor):
    """El caso legítimo: si la evidencia releída todavía sostiene el hecho,
    reabrir no es resucitar. El criterio mira la EVIDENCIA, no el reloj de la
    corrida (que en un reproceso siempre dice "recién")."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "vencido-fresco")

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-3")
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    marcar_contexto(cursor, motivo="reproceso")
    assert _reinsertar(cursor, raw_id, source_id, "reproc-3") == event_id
    assert _estado(cursor, event_id) == "activo"


def test_un_evento_vencido_igual_se_reusa_aunque_no_se_reabra(cursor):
    """No reabrir no es lo mismo que perder la identidad: la observación se
    cuelga del mismo evento, que es lo que la migración 038 vino a garantizar."""
    source_id = _source_id(cursor)
    viejo = datetime.now(timezone.utc) - timedelta(days=3)
    raw_id = _crudo(cursor, source_id, "vencido-reusado", capturado_en=viejo)

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-4", creado_en=viejo)
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    marcar_contexto(cursor, motivo="reproceso")
    _reinsertar(cursor, raw_id, source_id, "reproc-4", creado_en=viejo)
    cursor.execute(
        "SELECT count(*) AS n FROM observations WHERE event_id = %s", (event_id,)
    )
    assert cursor.fetchone()["n"] == 1


# --------------------------------------------------------------------------
# 2. el reproceso no le devuelve la frescura al evento
# --------------------------------------------------------------------------


def test_el_reproceso_conserva_el_momento_real_de_lectura(cursor):
    """`creado_en` debe quedar en `raw_documents.capturado_en`. Sin esto,
    "cuándo leímos esto por primera vez" no es reconstruible: se pisaba en cada
    reproceso."""
    source_id = _source_id(cursor)
    viejo = datetime.now(timezone.utc) - timedelta(days=3)
    raw_id = _crudo(cursor, source_id, "frescura", capturado_en=viejo)

    _reinsertar(cursor, raw_id, source_id, "reproc-5", creado_en=viejo)
    cursor.execute(
        "SELECT creado_en FROM observations WHERE raw_document_id = %s", (raw_id,)
    )
    assert cursor.fetchone()["creado_en"] == viejo


def test_el_reproceso_no_le_regala_confianza_al_evento(cursor):
    """La penalidad de −0,2 por más de 24 h sin actualizar tiene que sobrevivir
    al reproceso. El contraejemplo (reinsertar con `now()`) está en el mismo
    test para que el número quede a la vista: son exactamente 0,2."""
    source_id = _source_id(cursor)
    viejo = datetime.now(timezone.utc) - timedelta(days=3)
    raw_id = _crudo(cursor, source_id, "confianza", capturado_en=viejo)

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-6", creado_en=viejo)
    penalizada = _confianza(cursor, event_id)

    marcar_contexto(cursor, motivo="reproceso")
    _reinsertar(cursor, raw_id, source_id, "reproc-6", creado_en=viejo)
    assert _confianza(cursor, event_id) == penalizada

    # Cómo se comportaba antes: `creado_en = now()`.
    _reinsertar(cursor, raw_id, source_id, "reproc-6", creado_en=None)
    assert round(_confianza(cursor, event_id) - penalizada, 6) == 0.2


# --------------------------------------------------------------------------
# 3. la evidencia anota qué versión del evento usó (migración 054)
# --------------------------------------------------------------------------


def _amenaza(cur, calculado_en: datetime | None = None) -> int:
    cur.execute("SELECT id FROM red_vial LIMIT 1")
    tramo = cur.fetchone()
    assert tramo is not None, "hace falta al menos un tramo en `red_vial`"
    cur.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, version_reglas)
        VALUES (%s, 6, COALESCE(%s::timestamptz, now()), now(),
                now() + interval '6 hours', 0.5, 'WATCH', 'test')
        RETURNING id
        """,
        (tramo["id"], calculado_en),
    )
    return cur.fetchone()["id"]


def _evidencia(cur, amenaza_id: int, event_id: int | None) -> int:
    cur.execute(
        "INSERT INTO amenaza_evidencia (amenaza_id, senal, event_id) "
        "VALUES (%s, 'evento', %s) RETURNING id",
        (amenaza_id, event_id),
    )
    return cur.fetchone()["id"]


def test_la_evidencia_anota_la_revision_del_evento(cursor):
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "evidencia-rev")
    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-7")

    evidencia_id = _evidencia(cursor, _amenaza(cursor), event_id)

    cursor.execute(
        "SELECT event_revision_id FROM amenaza_evidencia WHERE id = %s", (evidencia_id,)
    )
    revision_id = cursor.fetchone()["event_revision_id"]
    assert revision_id is not None

    cursor.execute(
        "SELECT id FROM event_revisiones WHERE event_id = %s AND conocido_hasta IS NULL",
        (event_id,),
    )
    assert cursor.fetchone()["id"] == revision_id


def test_la_evidencia_recupera_el_evento_como_se_veia_y_no_como_esta_hoy(cursor):
    """El punto entero de la columna. El evento cambia en su lugar; la evidencia
    tiene que seguir explicando la inferencia con los datos de ENTONCES."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "evidencia-vieja")
    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-8")
    cursor.execute(
        "UPDATE events SET severidad = 'baja' WHERE id = %s", (event_id,)
    )

    evidencia_id = _evidencia(cursor, _amenaza(cursor), event_id)

    # Pasa el tiempo y el hecho empeora (mismo truco que en test_revisiones.py:
    # se corre hacia atrás la revisión abierta).
    cursor.execute(
        """
        UPDATE event_revisiones SET conocido_desde = conocido_desde - interval '3 hours'
         WHERE event_id = %s AND conocido_hasta IS NULL
        """,
        (event_id,),
    )
    cursor.execute("UPDATE events SET severidad = 'alta' WHERE id = %s", (event_id,))

    usado = evento_usado_por_evidencia(cursor, evidencia_id)
    assert usado is not None
    assert usado["severidad"] == "baja", "leyó el evento de hoy, no la versión usada"

    cursor.execute("SELECT severidad::text AS s FROM events WHERE id = %s", (event_id,))
    assert cursor.fetchone()["s"] == "alta"


def test_la_revision_sobrevive_a_que_se_pierda_el_enlace_al_evento(cursor):
    """Las 47.845 filas con `event_id` en NULL son irrecuperables. Esto prueba
    que no vuelve a pasar: son dos FK distintas."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "evidencia-huerfana")
    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-9")
    evidencia_id = _evidencia(cursor, _amenaza(cursor), event_id)

    cursor.execute(
        "UPDATE amenaza_evidencia SET event_id = NULL WHERE id = %s", (evidencia_id,)
    )

    usado = evento_usado_por_evidencia(cursor, evidencia_id)
    assert usado is not None
    assert usado["event_id_hoy"] is None
    assert usado["event_id_usado"] == event_id


def test_una_senal_sin_evento_no_inventa_revision(cursor):
    """Clima, nivel de río y tasa base no nacen de un reporte: `event_id` es
    NULL por diseño (migración 030) y la revisión también."""
    evidencia_id = _evidencia(cursor, _amenaza(cursor), None)
    cursor.execute(
        "SELECT event_revision_id FROM amenaza_evidencia WHERE id = %s", (evidencia_id,)
    )
    assert cursor.fetchone()["event_revision_id"] is None
    assert evento_usado_por_evidencia(cursor, evidencia_id) is None


# --------------------------------------------------------------------------
# el historial no se llena de ruido
# --------------------------------------------------------------------------


def test_reprocesar_dos_veces_no_agrega_revisiones(cursor):
    source_id = _source_id(cursor)
    viejo = datetime.now(timezone.utc) - timedelta(days=3)
    raw_id = _crudo(cursor, source_id, "sin-ruido", capturado_en=viejo)
    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-10", creado_en=viejo)

    cursor.execute(
        "SELECT count(*) AS n FROM event_revisiones WHERE event_id = %s", (event_id,)
    )
    antes = cursor.fetchone()["n"]

    marcar_contexto(cursor, motivo="reproceso")
    for _ in range(2):
        _reinsertar(cursor, raw_id, source_id, "reproc-10", creado_en=viejo)

    cursor.execute(
        "SELECT count(*) AS n FROM event_revisiones WHERE event_id = %s", (event_id,)
    )
    assert cursor.fetchone()["n"] == antes
