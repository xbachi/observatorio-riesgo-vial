"""Purgar la explicación de un INFO no puede tocar la predicción.

La migración 141 vacía `senales`/`composicion`/`procedencia` de las amenazas INFO
viejas: eran 2,36 GB de los 3,4 GB de `amenazas` --- el 69 % de la tabla ---
explicando tramos donde no pasaba nada, y se escribían 206.433 INFO por día,
acelerando.

El riesgo del cambio no es el espacio: es que `solo_medicion` y `senales_nombres`
eran columnas GENERADAS desde `senales`, así que vaciarlo las habría vaciado
también --- y ésas sí se leen (toda la pantalla de amenazas usa
`senales_nombres`, y `solo_medicion` es la métrica de cuánto de lo que decimos es
propio). Pasaron a mantenerse por trigger, con una guarda explícita para el caso
purgado. Estos tests fijan las dos mitades.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

AHORA = datetime.now(timezone.utc)
SENALES = (
    '{"nieve": {"base": 0.31, "aporte": 0.31, "senales": ["evento_nieve_hielo"],'
    ' "detalles": [{"senal": "evento_nieve_hielo", "aporte": 0.31}]}}'
)


def _insertar(cur, estado: str, antiguedad_dias: int) -> int:
    cur.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, senales, version_reglas, hash_reglas)
        SELECT id, 998, %s, %s, %s, %s, %s::estado_amenaza, %s::jsonb, 'test', 'test'
          FROM red_vial LIMIT 1
        RETURNING id
        """,
        (
            AHORA - timedelta(days=antiguedad_dias),
            AHORA - timedelta(days=antiguedad_dias),
            AHORA - timedelta(days=antiguedad_dias) + timedelta(hours=12),
            0.10 if estado == "INFO" else 0.50,
            estado,
            SENALES,
        ),
    )
    return cur.fetchone()["id"]


def _leer(cur, id_: int) -> dict:
    cur.execute(
        "SELECT senales, senales_nombres, solo_medicion, probabilidad, estado::text "
        "AS estado, composicion, procedencia FROM amenazas WHERE id = %s",
        (id_,),
    )
    return cur.fetchone()


@pytest.mark.auditoria
def test_el_trigger_deriva_los_nombres_al_insertar(cursor):
    """Sin esto, cada fila nueva entraría con `senales_nombres` vacío y la
    pantalla de amenazas dejaría de mostrar de qué está hecha cada una."""
    fila = _leer(cursor, _insertar(cursor, "INFO", 0))
    assert fila["senales_nombres"] == ["nieve"]
    assert fila["solo_medicion"] is False


@pytest.mark.auditoria
def test_la_purga_conserva_los_nombres_y_la_prediccion(cursor):
    """La prueba que importa: lo que se borra es el párrafo, no el número."""
    id_ = _insertar(cursor, "INFO", 30)
    antes = _leer(cursor, id_)

    cursor.execute("SELECT purgar_senales_info(14, 1000)")

    despues = _leer(cursor, id_)
    assert despues["senales"] == {}
    assert despues["composicion"] is None
    # `procedencia` es NOT NULL: va a `{}` y no a NULL --- "de ningún aporte",
    # que es lo que queda, y no "no lo sabemos".
    assert despues["procedencia"] == {}
    # Y lo que NO se puede perder:
    assert despues["senales_nombres"] == antes["senales_nombres"] == ["nieve"]
    assert despues["solo_medicion"] == antes["solo_medicion"]
    assert despues["probabilidad"] == antes["probabilidad"]
    assert despues["estado"] == antes["estado"]


@pytest.mark.auditoria
def test_nunca_toca_una_amenaza_que_haya_avisado(cursor):
    """WATCH o peor NO se purga jamás: ésa es la que hay que poder auditar.

    Es la misma política que la purga de evidencia de la migración 034, y por la
    misma razón: nadie audita por qué un tramo estaba tranquilo hace un mes, pero
    sí por qué se avisó.
    """
    # Antigüedad distinta por estado: la clave única es
    # `(tramo_id, ventana_horas, calculado_en)` y los tres van al mismo tramo.
    for dias, estado in ((60, "WATCH"), (61, "WARNING"), (62, "CRITICAL")):
        id_ = _insertar(cursor, estado, dias)
        cursor.execute("SELECT purgar_senales_info(14, 1000)")
        assert _leer(cursor, id_)["senales"] != {}, estado


@pytest.mark.auditoria
def test_no_purga_lo_reciente(cursor):
    id_ = _insertar(cursor, "INFO", 2)
    cursor.execute("SELECT purgar_senales_info(14, 1000)")
    assert _leer(cursor, id_)["senales"] != {}


@pytest.mark.auditoria
def test_purgar_dos_veces_no_rompe_los_nombres(cursor):
    """La guarda del trigger: con `senales = '{}'` NO recalcula las derivadas.

    Sin ella, el segundo pase (o cualquier UPDATE posterior sobre la fila) le
    pasaría el objeto vacío a `nombres_senales()` y se comería justo las dos
    columnas que la migración existe para salvar.
    """
    id_ = _insertar(cursor, "INFO", 30)
    cursor.execute("SELECT purgar_senales_info(14, 1000)")
    cursor.execute("UPDATE amenazas SET senales = '{}'::jsonb WHERE id = %s", (id_,))
    assert _leer(cursor, id_)["senales_nombres"] == ["nieve"]
