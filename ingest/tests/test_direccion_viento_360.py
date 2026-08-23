"""360 y 0 son el mismo rumbo, y la base sólo acepta uno.

EL BUG (2026-08-23, mío, y estuvo vivo unas horas)
La migración 138 agregó `weather_samples.direccion_viento_grados` con
`CHECK (BETWEEN 0 AND 359)`. Open-Meteo publica **360** para el viento del norte,
así que cada lote de `clima` que traía un punto con viento del norte reventaba
con `CheckViolation` y se iba entero al DLQ. Once ocurrencias antes de verlo, y
la más nueva era de hacía tres minutos.

Lo grave no es el rango: es que **no falló ruidosamente**. El DLQ se tragó los
lotes, la corrida terminó, y nada avisó --- que es la misma clase de silencio que
`core/salud_alertas.py` vino a romper el mismo día.

POR QUÉ SE NORMALIZA Y NO SE ENSANCHA EL CHECK
Aceptar [0,360] dejaría dos representaciones del mismo ángulo conviviendo en la
columna, y cualquier `GROUP BY direccion` o histograma partiría el norte en dos
grupos. Es la misma decisión que `red_vial.rumbo_grados`, que se normaliza a
[0,180) porque un tramo tiene orientación y no sentido.

Y se normaliza **en el SQL**, no en Python: `weather_samples` tiene cinco
escritores y el que se agregue el mes que viene no se va a acordar.
"""

from __future__ import annotations

import pathlib
import re

import pytest


ESCRITORES = {
    "sources/clima/fuente.py": "SQL_UPSERT",
    "sources/reanalisis/carga.py": "SQL_UPSERT",
}


def _fuente(ruta: str) -> str:
    return (pathlib.Path(__file__).parent.parent / ruta).read_text()


@pytest.mark.parametrize("ruta", sorted(ESCRITORES))
def test_todo_el_que_escribe_la_direccion_la_normaliza(ruta):
    """El barrido, como test.

    Si mañana alguien suma un tercer escritor de la columna, lo correcto es que
    lo agregue acá --- y si no lo hace, el que se rompe es él y no la ingesta en
    silencio. Este test no puede descubrirlo solo; lo que sí hace es que los dos
    que existen no se vuelvan a olvidar.
    """
    texto = _fuente(ruta)
    assert "direccion_viento_grados" in texto, "este archivo ya no escribe la columna"
    assert re.search(r"%s::int\s*%%\s*360", texto), (
        f"{ruta} escribe `direccion_viento_grados` sin normalizar: un 360 de "
        f"Open-Meteo va a violar el CHECK de la 138 y el lote entero se va al DLQ"
    )


def test_no_quedan_escritores_de_la_columna_fuera_de_la_lista():
    """Que la lista de arriba siga siendo la lista completa.

    Recorre `sources/` de verdad en vez de confiar en la memoria de quien
    escribió el test. Es barato y es lo único que convierte esto en un barrido
    en lugar de dos casos sueltos.
    """
    raiz = pathlib.Path(__file__).parent.parent / "sources"
    escriben = {
        str(f.relative_to(raiz.parent))
        for f in raiz.rglob("*.py")
        if "direccion_viento_grados" in f.read_text()
        and "INSERT INTO weather_samples" in f.read_text()
    }
    assert escriben == set(ESCRITORES), escriben


def test_la_base_acepta_360_y_lo_guarda_como_0(cursor):
    """La prueba de verdad, contra el CHECK real."""
    from sources.clima.fuente import SQL_UPSERT

    from datetime import datetime, timezone

    hora = datetime(2035, 3, 3, 6, tzinfo=timezone.utc)
    lat, lon = -13.1313, -47.4747
    cursor.execute(
        SQL_UPSERT,
        ("c1", 0, None, lat, lon, hora, hora, 0.0, 0.0, 0.0, 10000.0, 0.0, 20.0, 360),
    )
    cursor.execute(
        "SELECT direccion_viento_grados AS d FROM weather_samples "
        " WHERE lat = %s AND lon = %s AND medido_en = %s",
        (lat, lon, hora),
    )
    assert cursor.fetchone()["d"] == 0


def test_el_check_sigue_rechazando_un_angulo_que_no_existe(cursor):
    """Normalizar no es aflojar: 400 grados sigue siendo un dato roto."""
    cursor.execute("SAVEPOINT p")
    with pytest.raises(Exception) as exc:
        cursor.execute(
            "INSERT INTO weather_samples (lat, lon, medido_en, emitido_en, fuente, "
            "direccion_viento_grados) VALUES (-13.14, -47.48, now(), now(), 'test', 400)"
        )
    cursor.execute("ROLLBACK TO SAVEPOINT p")
    assert "weather_samples_direccion_valida" in str(exc.value)
