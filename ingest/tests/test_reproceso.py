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


def _observacion(id_externo: str, vigencia_hasta: datetime | None = None) -> Observacion:
    return Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="corte de prueba de reproceso",
        id_externo=id_externo,
        vigencia_hasta=vigencia_hasta,
    )


def _estado(cur, event_id: int) -> str:
    cur.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    return cur.fetchone()["estado"]


def _confianza(cur, event_id: int) -> float:
    cur.execute("SELECT confianza FROM events WHERE id = %s", (event_id,))
    return float(cur.fetchone()["confianza"])


def _reinsertar(
    cur,
    raw_id: int,
    source_id: int,
    id_externo: str,
    creado_en=None,
    vigencia_hasta=None,
) -> int:
    """Lo que hace `reprocesar_raw_document`: borra y vuelve a consolidar."""
    cur.execute("DELETE FROM observations WHERE raw_document_id = %s", (raw_id,))
    obs_id = _insertar_observacion(
        cur,
        _observacion(id_externo, vigencia_hasta=vigencia_hasta),
        raw_id,
        source_id,
        creado_en=creado_en,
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


def test_una_ingesta_normal_no_reabre_si_la_evidencia_no_lo_sostiene(cursor):
    """El bug de `snmf`: una fuente de ventana rodante republica cada 6 h una
    ventana de 15 días de focos, la mayoría ya extinguidos (`fhfin` pasado).
    Que el DOCUMENTO llegue de nuevo no dice que ESTE hecho siga vigente. Sin
    `marcar_contexto` (ingesta normal) pero con `vigencia_hasta` en el pasado,
    la evidencia entrante no sostiene el evento y no se reabre."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "no-reabre-sin-sostener")

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-11")
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    ayer = datetime.now(timezone.utc) - timedelta(days=1)
    # sin `marcar_contexto`: es una corrida normal, y aun así no reabre
    assert (
        _reinsertar(cursor, raw_id, source_id, "reproc-11", vigencia_hasta=ayer)
        == event_id
    )
    assert _estado(cursor, event_id) == "vencido"


def test_una_ingesta_normal_reabre_si_el_fin_se_extendio_a_futuro(cursor):
    """El contraejemplo del test de arriba: si la evidencia nueva declara un
    fin en el futuro, sí sostiene el evento y la reapertura sigue andando."""
    source_id = _source_id(cursor)
    raw_id = _crudo(cursor, source_id, "reabre-fin-futuro")

    event_id = _reinsertar(cursor, raw_id, source_id, "reproc-12")
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (event_id,))

    manana = datetime.now(timezone.utc) + timedelta(days=1)
    assert (
        _reinsertar(cursor, raw_id, source_id, "reproc-12", vigencia_hasta=manana)
        == event_id
    )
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


# --------------------------------------------------------------------------
# 4. el reproceso reescribe las SERIES (`persistir_extra`), no solo observaciones
# --------------------------------------------------------------------------
#
# Bug medido: `reprocess --raw-document 5338` (conae, 145 celdas) releía el
# documento y no tocaba una sola fila de `condicion_antecedente`, porque
# `reprocesar_raw_document` sólo llamaba a `extraer`. Se prueba con `clima`
# de verdad contra `weather_samples`, dentro del fixture que revierte.


def _documento_clima(emision_utc: datetime) -> tuple[str, dict]:
    """JSON mínimo de Open-Meteo (1 punto, 4 horas alrededor de la emisión) y
    los metadatos con los que `clima` guarda el crudo, con `emitido_en` FIJO
    para que la fila no dependa de la hora de la corrida ni del reproceso."""
    import json

    horas = [emision_utc + timedelta(hours=h) for h in range(-2, 2)]
    contenido = json.dumps(
        {
            "latitude": -33.0,
            "longitude": -60.0,
            "utc_offset_seconds": 0,
            "hourly": {
                "time": [h.strftime("%Y-%m-%dT%H:%M") for h in horas],
                "precipitation": [1.0, 2.0, 3.0, 4.0],
                "wind_gusts_10m": [0.0] * 4,
                "wind_speed_10m": [0.0] * 4,
                "visibility": [10000.0] * 4,
                "snowfall": [0.0] * 4,
                "temperature_2m": [15.0] * 4,
            },
        }
    )
    metadatos = {
        "corredor": "c1",
        "puntos": [[-33.0, -60.0]],
        "emitido_en": emision_utc.isoformat(),
    }
    return contenido, metadatos


def _crudo_clima(cur, capturado_en: datetime, emision_utc: datetime) -> dict:
    """Inserta el crudo como lo dejaría una corrida normal y lo devuelve como
    lo lee `reprocesar_raw_document`."""
    import json

    from core.runner import _cargar_crudo

    contenido, metadatos = _documento_clima(emision_utc)
    source_id = _source_id(cur, "clima")
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto,
                                   content_type, metadatos, capturado_en)
        VALUES (%s, 'http://test/clima', %s, %s, 'application/json', %s, %s)
        RETURNING id
        """,
        (
            source_id, f"hash-reproceso-clima-{emision_utc.isoformat()}", contenido,
            json.dumps(metadatos), capturado_en,
        ),
    )
    return _cargar_crudo(cur, cur.fetchone()["id"])


def _muestras(cur, emision_utc: datetime) -> list[dict]:
    cur.execute(
        """
        SELECT medido_en, emitido_en, capturado_en, precipitacion_mm
          FROM weather_samples
         WHERE fuente = 'open-meteo' AND emitido_en = %s
           AND lat_r = round(-33.0::numeric, 2) AND lon_r = round(-60.0::numeric, 2)
         ORDER BY medido_en
        """,
        (emision_utc,),
    )
    return cur.fetchall()


# Una emisión que no puede chocar con filas reales: `emitido_en` forma la clave.
EMISION_TEST = datetime(2001, 1, 1, 12, 0, tzinfo=timezone.utc)
CAPTURA_TEST = datetime(2001, 1, 1, 12, 7, tzinfo=timezone.utc)


def test_el_reproceso_reescribe_las_series_con_la_fecha_real_de_captura(cursor):
    from core.runner import _reprocesar_crudo

    crudo = _crudo_clima(cursor, CAPTURA_TEST, EMISION_TEST)
    assert _muestras(cursor, EMISION_TEST) == []

    resultado = _reprocesar_crudo(cursor, crudo, dry_run=False)

    filas = _muestras(cursor, EMISION_TEST)
    assert len(filas) == 4
    assert resultado["extra"] == {"encontrados": 4, "nuevos": 4}
    # `emitido_en` sale del documento y `capturado_en` del crudo: releer hoy
    # un documento de 2001 no lo convierte en un dato de hoy.
    assert {f["emitido_en"] for f in filas} == {EMISION_TEST}
    assert {f["capturado_en"] for f in filas} == {CAPTURA_TEST}


def test_reprocesar_las_series_dos_veces_es_idempotente(cursor):
    """Ni duplica filas ni corre `emitido_en`/`capturado_en`; y si alguien pisó
    un valor, el reproceso lo vuelve a dejar como dice el documento."""
    from core.runner import _reprocesar_crudo

    crudo = _crudo_clima(cursor, CAPTURA_TEST, EMISION_TEST)
    _reprocesar_crudo(cursor, crudo, dry_run=False)
    cursor.execute(
        """
        UPDATE weather_samples SET precipitacion_mm = 999
         WHERE fuente = 'open-meteo' AND emitido_en = %s
        """,
        (EMISION_TEST,),
    )
    # y una fila purgada (como hace `purgar_pronosticos_weather`)
    cursor.execute(
        """
        DELETE FROM weather_samples
         WHERE fuente = 'open-meteo' AND emitido_en = %s AND medido_en = %s
        """,
        (EMISION_TEST, EMISION_TEST + timedelta(hours=1)),
    )

    resultado = _reprocesar_crudo(cursor, crudo, dry_run=False)

    filas = _muestras(cursor, EMISION_TEST)
    assert len(filas) == 4
    assert resultado["extra"] == {"encontrados": 4, "nuevos": 1}
    assert [f["precipitacion_mm"] for f in filas] == [1.0, 2.0, 3.0, 4.0]
    assert {f["emitido_en"] for f in filas} == {EMISION_TEST}
    assert {f["capturado_en"] for f in filas} == {CAPTURA_TEST}


def test_el_reproceso_en_dry_run_no_escribe_series(cursor):
    from core.runner import _reprocesar_crudo

    crudo = _crudo_clima(cursor, CAPTURA_TEST, EMISION_TEST)

    resultado = _reprocesar_crudo(cursor, crudo, dry_run=True)

    assert _muestras(cursor, EMISION_TEST) == []
    # el hook igual contó lo que HABRÍA escrito, como en `ejecutar_fuente`
    assert resultado["extra"] == {"encontrados": 4, "nuevos": 0}


def test_el_hook_corre_bajo_el_contexto_de_reproceso(cursor, monkeypatch):
    """Lo que escriba `persistir_extra` cae en la misma transacción marcada
    `reproceso` y con `capturado_en` del crudo (`SQL_CAPTURADO_EN`)."""
    import core.registro
    from core.revisiones import motivo_actual
    from core.runner import SQL_CAPTURADO_EN, FuenteBase, _reprocesar_crudo

    visto: dict = {}

    class FuenteEspia(FuenteBase):
        clave = "clima"

        def extraer(self, doc):
            return []

        def persistir_extra(self, cur, doc):
            visto["motivo"] = motivo_actual(cur)
            visto["doc_capturado_en"] = doc.capturado_en
            cur.execute(f"SELECT {SQL_CAPTURADO_EN} AS c")
            visto["sql_capturado_en"] = cur.fetchone()["c"]
            return {"encontrados": 1, "nuevos": 1}

    monkeypatch.setattr(core.registro, "obtener_fuente", lambda clave: FuenteEspia)
    crudo = _crudo_clima(cursor, CAPTURA_TEST, EMISION_TEST)

    resultado = _reprocesar_crudo(cursor, crudo, dry_run=False)

    assert resultado["extra"] == {"encontrados": 1, "nuevos": 1}
    assert visto == {
        "motivo": "reproceso",
        "doc_capturado_en": CAPTURA_TEST,
        "sql_capturado_en": CAPTURA_TEST,
    }


def test_un_hook_que_muta_eventos_no_corre_en_el_reproceso(cursor, monkeypatch):
    """`smn_acp`, `shn` (`persistir_extra_en_reproceso = False`) y `dnv_obras`
    cierran eventos según lo que falta en el snapshot: reprocesar un crudo
    viejo con ellos cerraría hoy lo que ese día no existía."""
    import core.registro
    from core.runner import FuenteBase, _reprocesar_crudo

    llamadas: list[str] = []

    def fuente_con(clave: str, bandera: bool):
        class Fuente(FuenteBase):
            def extraer(self, doc):
                return []

            def persistir_extra(self, cur, doc):
                llamadas.append(self.clave)
                return {"encontrados": 1, "nuevos": 1}

        Fuente.clave = clave
        Fuente.persistir_extra_en_reproceso = bandera
        return Fuente

    crudo = _crudo_clima(cursor, CAPTURA_TEST, EMISION_TEST)

    monkeypatch.setattr(core.registro, "obtener_fuente", lambda c: fuente_con("smn_acp", False))
    assert _reprocesar_crudo(cursor, crudo, dry_run=False)["extra"] is None
    monkeypatch.setattr(core.registro, "obtener_fuente", lambda c: fuente_con("dnv_obras", False))
    assert _reprocesar_crudo(cursor, crudo, dry_run=False)["extra"] is None
    monkeypatch.setattr(core.registro, "obtener_fuente", lambda c: fuente_con("clima", True))
    assert _reprocesar_crudo(cursor, crudo, dry_run=False)["extra"] == {"encontrados": 1, "nuevos": 1}

    assert llamadas == ["clima"]


def test_las_fuentes_que_cierran_eventos_lo_declaran():
    from sources.shn.fuente import FuenteShn
    from sources.smn_acp.fuente import FuenteSmnAcp

    assert FuenteShn.persistir_extra_en_reproceso is False
    assert FuenteSmnAcp.persistir_extra_en_reproceso is False


def test_las_fuentes_que_mutan_eventos_lo_declaran_en_su_clase():
    """La lista de fuentes cuyo `persistir_extra` cierra o reabre eventos vive en
    la CLASE (`persistir_extra_en_reproceso = False`), no en una lista aparte
    del runner que alguien olvide actualizar."""
    from sources.dnv_obras.fuente import FuenteDnvObras
    from sources.shn.fuente import FuenteShn
    from sources.smn_acp.fuente import FuenteSmnAcp

    for clase in (FuenteDnvObras, FuenteShn, FuenteSmnAcp):
        assert clase.persistir_extra_en_reproceso is False, clase.__name__
