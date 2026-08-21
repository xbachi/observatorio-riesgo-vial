"""ina_pma: la lámina areal, la hora que no cierra y el FK que no se afloja.

Muestra REAL recortada del 2026-08-21 en `sources/ina_pma/muestras.json`
(3 de las 274 subcuencas: Paranaíba, una cabecera brasileña sin ruta argentina;
Salado cuenca media y alta, la más grande con red vial adentro; Gualeguaychú
RP 39, chica y con ruta en el nombre).

Lo que se prueba es lo que puede romper en silencio:

  * las claves de `valor` son hora ART aunque `timestart` diga `Z`, y
    `medido_en` es el CIERRE del día;
  * una lámina negativa se descarta y se cuenta (no resta lluvia);
  * una subcuenca sin polígono en `subcuencas_pma` NO se escribe y se cuenta:
    una lámina sin lugar no se puede llevar a ningún tramo, y en silencio se
    leería como "esa cuenca no llovió";
  * una segunda corrida no duplica filas.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sources.ina_pma.fuente import (
    ACUMULACION,
    MM_MAX,
    TZ_INA,
    Lamina,
    escribir,
    parsear,
)

MUESTRA = Path(__file__).resolve().parents[1] / "sources" / "ina_pma" / "muestras.json"


@pytest.fixture(scope="module")
def crudo() -> dict:
    return json.loads(MUESTRA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def parseo(crudo):
    return parsear(crudo)


# ------------------------------------------------------------------- parseo


def test_una_fila_por_subcuenca_y_por_dia(parseo, crudo):
    esperadas = sum(
        len(json.loads(f["properties"]["valor"])) for f in crudo["features"]
    )
    assert parseo.subcuencas == 3
    assert len(parseo.laminas) == esperadas
    assert not parseo.descartes


def test_medido_en_es_el_cierre_del_dia_en_art(parseo, crudo):
    """La clave `"2026-08-14 21:00:00"` es ART y `medido_en` le suma 24 h.

    Si alguien la leyera como UTC, toda la serie se correría 3 h y dejaría de
    alinear con cualquier otra cosa que midamos.
    """
    p = crudo["features"][0]["properties"]
    clave = sorted(json.loads(p["valor"]))[0]
    naive = datetime.fromisoformat(clave.replace("T", " ")[:19])
    esperado = (naive.replace(tzinfo=TZ_INA) + ACUMULACION).astimezone(timezone.utc)

    sitecode = int(p["area_id"])
    de_esa = sorted(l.medido_en for l in parseo.laminas if l.sitecode == sitecode)
    assert de_esa[0] == esperado
    # Y la ventana es diaria: 24 h entre un cierre y el siguiente.
    assert de_esa[1] - de_esa[0] == timedelta(hours=24)


def test_la_fuente_de_fondo_queda_escrita(parseo):
    """`fuente` no es decorativa: dice que la lluvia es un producto global."""
    assert {l.fuente for l in parseo.laminas} == {"cpc"}
    assert {l.variable for l in parseo.laminas} == {"precip_diaria_met"}


def test_el_area_viaja_con_el_dato(parseo):
    """40 mm sobre 2.000 km² y sobre 170.000 km² no son el mismo hecho."""
    assert all(l.area_km2 and l.area_km2 > 0 for l in parseo.laminas)


# ------------------------------------------------------------------ descartes


def _con_valor(crudo: dict, valores: dict) -> dict:
    copia = json.loads(json.dumps(crudo))
    copia["features"] = copia["features"][:1]
    copia["features"][0]["properties"]["valor"] = json.dumps(valores)
    return copia


def test_negativas_se_descartan_y_se_cuentan(crudo):
    p = parsear(_con_valor(crudo, {"2026-08-14 21:00:00": "-3.0"}))
    assert p.laminas == []
    assert p.descartes["negativas"] == 1


def test_fuera_de_banda_se_descarta(crudo):
    p = parsear(_con_valor(crudo, {"2026-08-14 21:00:00": str(MM_MAX + 1)}))
    assert p.laminas == []
    assert p.descartes["fuera_de_banda"] == 1


def test_sin_valor_se_cuenta(crudo):
    copia = json.loads(json.dumps(crudo))
    copia["features"] = copia["features"][:1]
    copia["features"][0]["properties"]["valor"] = None
    p = parsear(copia)
    assert p.laminas == []
    assert p.descartes["sin_valor"] == 1


# --------------------------------------------------------------- persistencia


def _lamina(sitecode: int, mm: float = 12.5) -> Lamina:
    return Lamina(
        sitecode=sitecode, nombre="prueba", area_km2=1000.0,
        fuente="cpc", variable="precip_diaria_met",
        medido_en=datetime(2026, 8, 15, 0, 0, tzinfo=timezone.utc),
        emitido_en=datetime(2026, 8, 20, 0, 0, tzinfo=timezone.utc),
        mm=mm,
    )


def _un_sitecode(cur) -> int:
    cur.execute("SELECT sitecode FROM subcuencas_pma ORDER BY sitecode LIMIT 1")
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("subcuencas_pma vacía: correr `cli.py subcuencas cargar`")
    return int(fila["sitecode"])


def test_sin_poligono_no_se_escribe_y_se_cuenta(cursor):
    """El FK no se elude: una lámina sin polígono no se puede llevar a un tramo."""
    escritas, nuevas, sin_poligono = escribir(cursor, [_lamina(-999)])
    assert (escritas, nuevas, sin_poligono) == (0, 0, 1)


def test_segunda_corrida_no_duplica(cursor):
    sitecode = _un_sitecode(cursor)
    l = _lamina(sitecode)
    assert escribir(cursor, [l]) == (1, 1, 0)
    # Misma clave, otro valor: actualiza, no inserta.
    assert escribir(cursor, [_lamina(sitecode, mm=20.0)]) == (1, 0, 0)
    cursor.execute(
        "SELECT count(*) c, max(lamina_mm) m FROM pma_subcuenca "
        "WHERE sitecode = %s AND medido_en = %s",
        (sitecode, l.medido_en),
    )
    fila = cursor.fetchone()
    assert fila["c"] == 1
    assert float(fila["m"]) == 20.0


def test_clave_repetida_en_el_mismo_documento_no_rompe(cursor):
    """Dos INSERT con la misma clave en la misma transacción reventarían el
    ON CONFLICT ("cannot affect row a second time")."""
    sitecode = _un_sitecode(cursor)
    escritas, _, _ = escribir(cursor, [_lamina(sitecode), _lamina(sitecode, mm=99.0)])
    assert escritas == 1
