"""ina_wfs, capa de caudal: la corrección de zona y el upsert que no pisa la altura.

Muestra REAL recortada del 2026-08-21 en `sources/ina/muestras/caudales_2026-08-21.json`
(3 de las 21 estaciones: Santa Fe y Confluencia, diarias de Prefectura, y
Luján, telemétrica `sat2`). Los tests puros no tocan la base.

Lo que se prueba es lo que puede romper en silencio:

  * la serie embebida viene en hora ART con un `Z` mentiroso y hay que
    corregirla; el desfase se VERIFICA contra `fecha`, no se asume;
  * una serie que no se puede verificar se descarta entera en vez de entrar
    corrida;
  * la tolerancia es relativa, porque GeoServer redondea a cifras
    significativas (Confluencia: 12798.334 -> "12798.3");
  * escribir el caudal NO borra el `nivel_cm` que la misma corrida dejó en la
    misma fila.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sources.ina.wfs import (
    CAUDAL_MAX_M3S,
    _tolerancia_caudal,
    CaudalWfs,
    _corregir_serie,
    caudal_plausible,
    escribir_caudales,
    parsear_caudales,
)

MUESTRA = (
    Path(__file__).resolve().parents[1]
    / "sources" / "ina" / "muestras" / "caudales_2026-08-21.json"
)


@pytest.fixture(scope="module")
def caudales() -> list[CaudalWfs]:
    return parsear_caudales(json.loads(MUESTRA.read_text(encoding="utf-8")))


def _por_codigo(caudales: list[CaudalWfs], codigo: str) -> CaudalWfs:
    return next(c for c in caudales if c.codigo == codigo)


# --------------------------------------------------------------- zona horaria


def test_la_serie_queda_alineada_con_fecha(caudales):
    """El último punto de la serie corregida ES `medido_en`, no 3 h antes."""
    for c in caudales:
        assert c.serie_verificada, c.codigo
        assert c.serie[-1][0] == c.medido_en
        # La misma tolerancia que usa la verificación, no una elegida a
        # mano: GeoServer redondea a CIFRAS significativas y Luján (6.2965317
        # -> "6.3") tiene un error relativo de 5e-4, cien veces el de Santa Fe.
        assert abs(c.serie[-1][1] - c.valor_m3s) <= _tolerancia_caudal(c.valor_m3s)


def test_la_muestra_trae_el_desfase_de_tres_horas(caudales):
    """Si el INA arreglara la vista, este test avisa: hoy la serie es ART."""
    crudo = json.loads(MUESTRA.read_text(encoding="utf-8"))
    for f in crudo["features"]:
        p = f["properties"]
        fecha = datetime.fromisoformat(p["fecha"].replace("Z", "+00:00"))
        ultimo = datetime.fromisoformat(json.loads(p["timeseries"])[-1][0].replace("Z", "+00:00"))
        assert fecha - ultimo == timedelta(hours=3)


def test_confluencia_se_verifica_pese_al_redondeo(caudales):
    """12798.334 contra "12798.3": redondeo, no desfase. Una tolerancia fija
    de 0,02 la descartaba."""
    c = _por_codigo(caudales, "93")
    assert c.serie_verificada
    assert c.serie


# ------------------------------------------------------- la serie que no cierra


def _serie(valores: list[tuple[str, float]]) -> list[tuple[datetime, float]]:
    return [(datetime.fromisoformat(m), v) for m, v in valores]


FECHA = datetime(2026, 8, 20, 3, 0, tzinfo=timezone.utc)
SERIE_OK = _serie([
    ("2026-08-19T00:00:00+00:00", 11686.1),
    ("2026-08-20T00:00:00+00:00", 12798.3),
])


def test_serie_valida_se_corre_entera():
    serie, ok = _corregir_serie(SERIE_OK, FECHA, 12798.334)
    assert ok
    assert [m for m, _ in serie] == [
        datetime(2026, 8, 19, 3, 0, tzinfo=timezone.utc),
        FECHA,
    ]


def test_valor_distinto_descarta_la_serie_entera():
    """No se escribe una serie a medias: o se sabe alinear, o no va."""
    serie, ok = _corregir_serie(SERIE_OK, FECHA, 9999.0)
    assert not ok
    assert serie == []


def test_desfase_absurdo_descarta_la_serie():
    lejos = datetime(2026, 8, 25, 3, 0, tzinfo=timezone.utc)
    serie, ok = _corregir_serie(SERIE_OK, lejos, 12798.3)
    assert not ok
    assert serie == []


def test_sin_fecha_no_hay_con_que_verificar():
    assert _corregir_serie(SERIE_OK, None, 12798.3) == ([], False)
    assert _corregir_serie([], FECHA, 12798.3) == ([], False)


# ----------------------------------------------------------------- plausibilidad


@pytest.mark.parametrize("valor,vale", [
    (0.0, True), (17420.41, True), (CAUDAL_MAX_M3S, True),
    (-1.0, False), (CAUDAL_MAX_M3S + 1, False),
])
def test_banda_de_plausibilidad(valor, vale):
    assert caudal_plausible(valor) is vale


# -------------------------------------------------------------- no pisa la altura


def test_el_caudal_no_borra_el_nivel_de_la_misma_fila(cursor, caudales):
    """El upsert de caudal toca `caudal_m3s` y nada más.

    Es la razón por la que hay un SQL propio y no se reusa `SQL_UPSERT_NIVEL`:
    en la misma corrida la capa de alturas escribe `nivel_cm` para la misma
    `(codigo_estacion, medido_en)`.
    """
    c = _por_codigo(caudales, "30")
    cursor.execute(
        """
        INSERT INTO niveles_rio (codigo_estacion, nombre_estacion, pais,
                                 nivel_cm, medido_en, emitido_en, carga)
        VALUES ('ina:test-caudal', 'Santa Fe', 'AR', 310, %s, now(), 'vivo')
        """,
        (c.medido_en,),
    )
    suplantada = CaudalWfs(
        codigo="test-caudal", serie_id=None, nombre="Santa Fe", tabla=None,
        lat=c.lat, lon=c.lon, valor_m3s=c.valor_m3s, valor_precedente_m3s=None,
        medido_en=c.medido_en, tendencia=None, serie=[], serie_verificada=False,
    )
    escritas, nuevas, fuera = escribir_caudales(cursor, [suplantada])
    assert (escritas, nuevas, fuera) == (1, 0, 0)

    cursor.execute(
        "SELECT nivel_cm, caudal_m3s FROM niveles_rio "
        "WHERE codigo_estacion = 'ina:test-caudal' AND medido_en = %s",
        (c.medido_en,),
    )
    fila = cursor.fetchone()
    assert float(fila["nivel_cm"]) == 310.0
    assert float(fila["caudal_m3s"]) == pytest.approx(c.valor_m3s, rel=1e-4)


def test_fuera_de_banda_no_se_escribe_y_se_cuenta(cursor, caudales):
    c = _por_codigo(caudales, "30")
    roto = CaudalWfs(
        codigo="test-roto", serie_id=None, nombre="Rota", tabla=None,
        lat=c.lat, lon=c.lon, valor_m3s=-5.0, valor_precedente_m3s=None,
        medido_en=c.medido_en, tendencia=None, serie=[], serie_verificada=False,
    )
    assert escribir_caudales(cursor, [roto]) == (0, 0, 1)
