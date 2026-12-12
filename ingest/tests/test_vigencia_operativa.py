"""Una evaluación sin cambios extiende sólo los tramos efectivamente cubiertos."""

from datetime import datetime, timedelta, timezone

import pytest

from core import probabilidad as motor
from core.alcance import _rangos, registrar_ventana

VENTANA = 911
H = timedelta(hours=1)
REGLAS = motor.reglas_por_defecto()


def _tramo(cur):
    cur.execute("SELECT id FROM red_vial ORDER BY id LIMIT 1")
    fila = cur.fetchone()
    if not fila:
        pytest.skip("sin tramos")
    return fila["id"]


def _escribir(cur, tramo, fecha, pico, cfg=REGLAS):
    ap = motor.Aporte("clima_lluvia", .45, {"pico_en": pico}, fenomeno="lluvia", rol="pronostico")
    a = motor.Amenaza(tramo, VENTANA, fecha, fecha + VENTANA * H, .45, "WATCH", False, [ap])
    return motor._persistir(cur, [a], fecha, cfg["version"], motor.hash_reglas_contenido(cfg),
                            cfg, VENTANA)


def _evaluar(cur, fecha, ids, con_resultado):
    registrar_ventana(
        cur, VENTANA, fecha, ids, con_resultado, {},
        {"escritas": 0, "cerradas_por_ausencia": 0},
        {"version_reglas": REGLAS["version"], "hash_reglas": motor.hash_reglas_contenido(REGLAS)},
        REGLAS,
    )


def _actual(cur, tramo):
    cur.execute("SELECT * FROM estado_actual_tramo WHERE tramo_id=%s AND ventana_horas=%s",
                (tramo, VENTANA))
    return cur.fetchone()


def test_rangos_no_incluyen_huecos():
    assert _rangos([]) == "{}"
    assert _rangos([8, 3, 5, 3, 4, 9]) == "{[3,6),[8,10)}"


def test_repeticion_sin_escritura_acredita_la_evaluacion_del_tramo(cursor):
    t = _tramo(cursor)
    ahora = datetime.now(timezone.utc)
    primera = ahora - 3 * H
    assert _escribir(cursor, t, primera, ahora) == 1
    assert _actual(cursor, t)["vigencia"] == "desactualizada"
    assert _escribir(cursor, t, ahora, ahora) == 0
    _evaluar(cursor, ahora, [t], [t])
    fila = _actual(cursor, t)
    assert fila["vigencia"] == "vigente"
    assert fila["calculado_en"] == primera and fila["evaluado_en"] == ahora
    assert fila["vigente_hasta"] == ahora + timedelta(minutes=90)
    cursor.execute("SELECT desde,hasta FROM amenazas_vigentes WHERE id=%s", (fila["amenaza_id"],))
    assert cursor.fetchone() == {"desde": ahora, "hasta": ahora + VENTANA * H}


def test_evaluar_otro_tramo_no_renueva_un_caso_omitido(cursor):
    t = _tramo(cursor)
    ahora = datetime.now(timezone.utc)
    _escribir(cursor, t, ahora - 36 * H, ahora)
    _evaluar(cursor, ahora, [t + 1], [t + 1])
    assert _actual(cursor, t)["vigencia"] == "sin_senal"
    assert _actual(cursor, t)["evaluado_en"] == ahora - 36 * H
    cursor.execute("SELECT 1 FROM amenazas_vigentes WHERE tramo_id=%s AND ventana_horas=%s",
                   (t, VENTANA))
    assert cursor.fetchone() is None


def test_cambio_de_pico_o_regla_con_mismo_estado_renueva_la_explicacion(cursor):
    t = _tramo(cursor)
    ahora = datetime.now(timezone.utc)
    assert _escribir(cursor, t, ahora - H, ahora) == 1
    assert _escribir(cursor, t, ahora - H / 2, ahora + H) == 1
    assert _escribir(cursor, t, ahora, ahora + H, REGLAS | {"version": "prueba"}) == 1
    assert _escribir(cursor, t, ahora, ahora + 2 * H) == 0
    cursor.execute("SELECT count(*) n FROM amenazas WHERE tramo_id=%s AND ventana_horas=%s",
                   (t, VENTANA))
    assert cursor.fetchone()["n"] == 3
