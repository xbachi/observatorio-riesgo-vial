"""El trigger `tr_amenazas_vigente` (migracion 128) mantiene el estado vigente.

Existe porque `_ultimas_amenazas` preguntaba "la ultima de cada tramo" con un
`DISTINCT ON` sobre la historia de `amenazas`, que no se puede purgar y crece
~168 k filas/dia: **7,1 s por ventana** (seq scan de 1,01 M filas + sort a
disco), ~35 s por ciclo contra un `statement_timeout` de 30 s. Leyendo la tabla
de estado son ~50 ms.

Todo corre dentro de la transaccion del fixture, que hace rollback.
"""

from datetime import datetime, timedelta, timezone

import pytest


def _un_tramo(cur) -> int:
    cur.execute("SELECT id FROM red_vial ORDER BY id LIMIT 1")
    fila = cur.fetchone()
    if not fila:
        pytest.skip("sin red_vial cargada")
    return fila["id"]


def _insertar(cur, tramo_id, ventana, calculado_en, estado="INFO", prob=0.1):
    cur.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, version_reglas)
        VALUES (%s, %s, %s, %s, %s, %s, %s::estado_amenaza, 'test')
        RETURNING id
        """,
        (tramo_id, ventana, calculado_en, calculado_en,
         calculado_en + timedelta(hours=ventana), prob, estado),
    )
    return cur.fetchone()["id"]


def _vigente(cur, tramo_id, ventana):
    cur.execute(
        "SELECT * FROM amenaza_vigente WHERE tramo_id = %s AND ventana_horas = %s",
        (tramo_id, ventana),
    )
    return cur.fetchone()


# Una ventana que el motor no usa (6/12/24/72/168), para no chocar con datos reales.
VENTANA = 999


def test_insertar_una_amenaza_crea_el_vigente(cursor):
    tramo = _un_tramo(cursor)
    ahora = datetime.now(timezone.utc)
    amenaza_id = _insertar(cursor, tramo, VENTANA, ahora, estado="WATCH", prob=0.4)
    fila = _vigente(cursor, tramo, VENTANA)
    assert fila is not None
    assert fila["amenaza_id"] == amenaza_id
    assert fila["estado"] == "WATCH"
    assert float(fila["probabilidad"]) == pytest.approx(0.4)


def test_una_amenaza_mas_nueva_pisa_a_la_anterior(cursor):
    tramo = _un_tramo(cursor)
    ahora = datetime.now(timezone.utc)
    _insertar(cursor, tramo, VENTANA, ahora - timedelta(hours=2), estado="INFO")
    nueva = _insertar(cursor, tramo, VENTANA, ahora, estado="CRITICAL", prob=0.9)
    fila = _vigente(cursor, tramo, VENTANA)
    assert fila["amenaza_id"] == nueva
    assert fila["estado"] == "CRITICAL"


def test_una_amenaza_mas_VIEJA_no_retrocede_el_vigente(cursor):
    """La guarda de orden. Sin ella, un backfill de historia vieja pisaría el
    estado actual con un valor del pasado."""
    tramo = _un_tramo(cursor)
    ahora = datetime.now(timezone.utc)
    reciente = _insertar(cursor, tramo, VENTANA, ahora, estado="CRITICAL", prob=0.9)
    _insertar(cursor, tramo, VENTANA, ahora - timedelta(days=3), estado="INFO", prob=0.01)
    fila = _vigente(cursor, tramo, VENTANA)
    assert fila["amenaza_id"] == reciente
    assert fila["estado"] == "CRITICAL"


def test_cada_ventana_lleva_su_propio_vigente(cursor):
    tramo = _un_tramo(cursor)
    ahora = datetime.now(timezone.utc)
    _insertar(cursor, tramo, VENTANA, ahora, estado="INFO")
    _insertar(cursor, tramo, VENTANA + 1, ahora, estado="CRITICAL")
    assert _vigente(cursor, tramo, VENTANA)["estado"] == "INFO"
    assert _vigente(cursor, tramo, VENTANA + 1)["estado"] == "CRITICAL"


def test_lo_que_lee_el_motor_coincide_con_lo_que_escribio_el_trigger(cursor):
    from core.probabilidad import _ultimas_amenazas

    tramo = _un_tramo(cursor)
    ahora = datetime.now(timezone.utc)
    _insertar(cursor, tramo, VENTANA, ahora, estado="WARNING", prob=0.7)
    leido = _ultimas_amenazas(cursor, VENTANA)
    assert leido[tramo]["estado"] == "WARNING"
    # `cobertura_degradada` viaja como texto para distinguir los tres casos.
    assert leido[tramo]["cobertura_degradada"] in (None, "true", "false")
