"""Ejes temporales (migracion 022): consolidacion y precedencia de naturaleza.

Ver `db/migrations/022_ejes_temporales.sql` y
`core/dedup.py::consolidar_ejes_temporales`.
"""

from datetime import datetime, timedelta, timezone

import pytest

from core.dedup import (
    PRECEDENCIA_NATURALEZA,
    consolidar_ejes_temporales,
    naturaleza_mas_fuerte,
    recalcular_evento,
)
from core.modelos import NaturalezaVentana

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


def fila(**kwargs) -> dict:
    base = {
        "ocurrido_desde": None,
        "ocurrido_hasta": None,
        "publicado_en": None,
        "naturaleza_ventana": "desconocida",
    }
    base.update(kwargs)
    return base


# --- precedencia de naturaleza ---------------------------------------------


def test_precedencia_cubre_los_cuatro_valores_del_enum():
    assert set(PRECEDENCIA_NATURALEZA) == {n.value for n in NaturalezaVentana}


def test_observada_le_gana_a_todo():
    assert naturaleza_mas_fuerte(
        ["desconocida", "pronosticada", "anunciada", "observada"]
    ) == "observada"


def test_anunciada_le_gana_a_pronosticada():
    assert naturaleza_mas_fuerte(["pronosticada", "anunciada"]) == "anunciada"


def test_pronosticada_le_gana_a_desconocida():
    assert naturaleza_mas_fuerte(["desconocida", "pronosticada"]) == "pronosticada"


def test_desconocida_nunca_le_gana_a_algo_informado():
    for informada in ("observada", "anunciada", "pronosticada"):
        assert naturaleza_mas_fuerte(["desconocida", informada]) == informada


def test_sin_naturalezas_es_desconocida():
    assert naturaleza_mas_fuerte([]) == "desconocida"


def test_none_y_valores_raros_cuentan_como_desconocida():
    assert naturaleza_mas_fuerte([None, "vaya_uno_a_saber"]) == "desconocida"
    assert naturaleza_mas_fuerte([None, "anunciada"]) == "anunciada"


def test_acepta_el_enum_del_modelo_y_no_solo_strings():
    assert naturaleza_mas_fuerte(
        [NaturalezaVentana.PRONOSTICADA, NaturalezaVentana.OBSERVADA]
    ) == "observada"


def test_el_orden_de_entrada_no_cambia_el_resultado():
    valores = ["anunciada", "desconocida", "observada", "pronosticada"]
    assert naturaleza_mas_fuerte(valores) == naturaleza_mas_fuerte(list(reversed(valores)))


# --- consolidacion de los ejes ---------------------------------------------


def test_ocurrido_desde_es_el_minimo():
    filas = [
        fila(ocurrido_desde=AHORA + timedelta(hours=5)),
        fila(ocurrido_desde=AHORA),
        fila(ocurrido_desde=AHORA + timedelta(hours=2)),
    ]
    assert consolidar_ejes_temporales(filas)["ocurrido_desde"] == AHORA


def test_ocurrido_hasta_es_el_maximo():
    filas = [
        fila(ocurrido_hasta=AHORA),
        fila(ocurrido_hasta=AHORA + timedelta(hours=8)),
    ]
    ejes = consolidar_ejes_temporales(filas)
    assert ejes["ocurrido_hasta"] == AHORA + timedelta(hours=8)


def test_publicado_en_es_la_publicacion_mas_temprana():
    filas = [
        fila(publicado_en=AHORA + timedelta(hours=3)),
        fila(publicado_en=AHORA - timedelta(hours=1)),
    ]
    ejes = consolidar_ejes_temporales(filas)
    assert ejes["publicado_en"] == AHORA - timedelta(hours=1)


def test_los_nulos_no_arrastran_el_minimo_ni_el_maximo():
    filas = [
        fila(ocurrido_desde=None, ocurrido_hasta=None),
        fila(ocurrido_desde=AHORA, ocurrido_hasta=AHORA + timedelta(hours=1)),
    ]
    ejes = consolidar_ejes_temporales(filas)
    assert ejes["ocurrido_desde"] == AHORA
    assert ejes["ocurrido_hasta"] == AHORA + timedelta(hours=1)


def test_sin_datos_todos_los_ejes_quedan_en_none():
    ejes = consolidar_ejes_temporales([fila(), fila()])
    assert ejes["ocurrido_desde"] is None
    assert ejes["ocurrido_hasta"] is None
    assert ejes["publicado_en"] is None
    assert ejes["naturaleza_ventana"] == "desconocida"


def test_los_ejes_no_se_mezclan_entre_si():
    """Una fuente de publicacion (Vialidad Nacional) y una de fenomeno (SMN)
    en el mismo evento: cada dato queda en su eje."""
    filas = [
        fila(publicado_en=AHORA - timedelta(hours=6)),  # parte de Vialidad
        fila(  # alerta del SMN para manana
            ocurrido_desde=AHORA + timedelta(hours=24),
            ocurrido_hasta=AHORA + timedelta(hours=36),
            naturaleza_ventana="pronosticada",
        ),
    ]
    ejes = consolidar_ejes_temporales(filas)
    assert ejes["publicado_en"] == AHORA - timedelta(hours=6)
    assert ejes["ocurrido_desde"] == AHORA + timedelta(hours=24)
    assert ejes["naturaleza_ventana"] == "pronosticada"


def test_tomtom_confirmando_una_alerta_deja_el_evento_como_observado():
    filas = [
        fila(ocurrido_desde=AHORA + timedelta(hours=24), naturaleza_ventana="pronosticada"),
        fila(ocurrido_desde=AHORA, naturaleza_ventana="observada"),
    ]
    ejes = consolidar_ejes_temporales(filas)
    assert ejes["naturaleza_ventana"] == "observada"
    # el minimo sigue siendo el minimo: la naturaleza no elige la fecha
    assert ejes["ocurrido_desde"] == AHORA


# --- persistencia (necesita base; hace rollback) ----------------------------


def _fuente_cualquiera(cur) -> int:
    cur.execute("SELECT id FROM sources ORDER BY id LIMIT 1")
    fila_src = cur.fetchone()
    if fila_src is None:
        pytest.skip("no hay sources cargadas")
    return fila_src["id"]


def test_recalcular_evento_persiste_los_ejes(cursor):
    source_id = _fuente_cualquiera(cursor)
    cursor.execute(
        """
        INSERT INTO events (tipo, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total', 'activo', now(), now()) RETURNING id
        """
    )
    event_id = cursor.fetchone()["id"]

    for ocurrido, hasta, publicado, naturaleza in (
        (AHORA + timedelta(hours=30), AHORA + timedelta(hours=40), None, "pronosticada"),
        (AHORA + timedelta(hours=24), None, AHORA - timedelta(hours=2), "anunciada"),
    ):
        cursor.execute(
            """
            INSERT INTO observations (
                source_id, event_id, tipo, descripcion_original,
                ocurrido_desde, ocurrido_hasta, publicado_en, naturaleza_ventana
            ) VALUES (%s, %s, 'corte_total', 'test ejes', %s, %s, %s, %s)
            """,
            (source_id, event_id, ocurrido, hasta, publicado, naturaleza),
        )

    recalcular_evento(cursor, event_id)

    cursor.execute(
        "SELECT ocurrido_desde, ocurrido_hasta, publicado_en, "
        "naturaleza_ventana::text AS naturaleza FROM events WHERE id = %s",
        (event_id,),
    )
    ev = cursor.fetchone()
    assert ev["ocurrido_desde"] == AHORA + timedelta(hours=24)
    assert ev["ocurrido_hasta"] == AHORA + timedelta(hours=40)
    assert ev["publicado_en"] == AHORA - timedelta(hours=2)
    assert ev["naturaleza"] == "anunciada"
