"""Tests de `orsep` (presas): catálogo (`sources/orsep/carga.py`) y medición
(`sources/orsep/fuente.py`).

Puros salvo los dos del final, que usan el fixture `cursor` (rollback
siempre) contra una presa SINTÉTICA (nombre y geometría que no colisionan
con las 21 reales ya cargadas en producción por `cargar_presas`).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.orsep.carga import RADIO_TRAMO_PRESA_M, parsear_presas
from sources.orsep.fuente import FuenteOrsep
from sources.orsep.numeros import numero, texto

MUESTRA = (
    Path(__file__).resolve().parents[1] / "sources" / "orsep" / "muestras" / "orsep_presas.json"
)


def _featurecollection() -> dict:
    return json.loads(MUESTRA.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- registro


def test_la_fuente_esta_registrada():
    assert FUENTES["orsep"] is FuenteOrsep


# ------------------------------------------------------------------- numeros.py


@pytest.mark.parametrize(
    "valor, esperado",
    [
        (None, None),
        (154.9, 154.9),
        (0, 0.0),
        ("220,26", 220.26),
        ("1100", 1100.0),
        ("S/D", None),
        ("s/d", None),
        ("N/C", None),
        ("n/c", None),
        ("", None),
        ("  ", None),
        ("no-es-numero", None),
        (True, None),   # bool no es número aunque sea instancia de int
    ],
)
def test_numero(valor, esperado):
    assert numero(valor) == esperado


def test_texto():
    assert texto(None) is None
    assert texto("") is None
    assert texto("  ") is None
    assert texto(" normal ") == "normal"


# -------------------------------------------------------------------- muestra


def test_la_muestra_existe_y_trae_21_presas():
    datos = _featurecollection()
    assert len(datos["features"]) == 21


def test_ninguna_presa_es_salto_grande_ni_yacyreta():
    """Confirma lo que ya sabía sources/orsep/FUENTE.md: son binacionales,
    no fiscalizadas por ORSEP, y siguen sin aparecer en esta capa."""
    nombres = {f["properties"]["nombre"].lower() for f in _featurecollection()["features"]}
    assert not any("salto grande" in n for n in nombres)
    assert not any("yacyret" in n for n in nombres)


def test_todas_las_filas_del_lote_comparten_fecha():
    """El hallazgo central del spike: un solo lote, no 21 lecturas
    independientes (ver migración 090)."""
    fechas = {f["properties"]["fecha"] for f in _featurecollection()["features"]}
    assert fechas == {1748746800000}


# --------------------------------------------------------------- parsear_presas


def test_parsear_presas_convierte_comas_y_centinelas():
    filas = parsear_presas(_featurecollection())
    assert len(filas) == 21
    por_nombre = {f["nombre"]: f for f in filas}

    ameghino = por_nombre["Florentino Ameghino"]
    assert ameghino["caudal_alerta_crecidas_m3s"] == 70.0
    assert ameghino["nivel_alerta_crecidas_m"] is None  # "N/C" en la fuente

    futaleufu = por_nombre["Futaleufú"]
    assert futaleufu["nivel_maximo_normal_m"] == 492.0
    assert futaleufu["caudal_alerta_crecidas_m3s"] == 1100.0
    assert futaleufu["lat"] == pytest.approx(-43.107526, abs=1e-5)
    assert futaleufu["lon"] == pytest.approx(-71.654145, abs=1e-5)


def test_parsear_presas_saltea_filas_sin_nombre():
    fc = {"features": [{"geometry": {"type": "Point", "coordinates": [-60.0, -30.0]},
                         "properties": {"nombre": ""}}]}
    assert parsear_presas(fc) == []


def test_parsear_presas_usa_lat_lon_si_falta_geometria():
    fc = {"features": [{"geometry": None,
                         "properties": {"nombre": "Sin geom", "lat": -30.0, "lon": -60.0}}]}
    filas = parsear_presas(fc)
    assert len(filas) == 1
    assert filas[0]["lat"] == -30.0 and filas[0]["lon"] == -60.0


def test_radio_de_matcheo_es_20km():
    assert RADIO_TRAMO_PRESA_M == 20_000


# -------------------------------------------------------------------- extraer


def test_extraer_nunca_devuelve_observaciones():
    fuente = FuenteOrsep()
    doc = DocumentoCrudo(url="x", contenido_texto=json.dumps(_featurecollection()["features"]))
    assert fuente.extraer(doc) == []


def test_filas_de_fuente_parsea_estado_y_medido_en():
    doc = DocumentoCrudo(url="x", contenido_texto=json.dumps(_featurecollection()["features"]))
    filas = FuenteOrsep.filas(doc)
    assert len(filas) == 21
    por_nombre = {f[0]: f for f in filas}
    futaleufu = por_nombre["Futaleufú"]
    # (nombre, estado, caudal_erogado, caudal_aporte, nivel_embalse, tendencia, medido_en)
    assert futaleufu[1] == "normal"
    assert futaleufu[2] == pytest.approx(220.26)
    assert futaleufu[5] == "crece"
    assert isinstance(futaleufu[6], datetime)
    assert futaleufu[6].tzinfo is not None


# ---------------------------------------------------------------- upsert (DB)


PRESA_SINTETICA = "Presa de prueba (no real, borrada al rollback)"


def _crear_presa_sintetica(cursor) -> int:
    cursor.execute(
        "INSERT INTO presas (nombre, geom, capa) VALUES "
        "(%s, ST_SetSRID(ST_MakePoint(-1.0, -1.0), 4326)::geography, 'test') "
        "RETURNING id",
        (PRESA_SINTETICA,),
    )
    return cursor.fetchone()["id"]


def _doc_medicion_sintetica() -> DocumentoCrudo:
    crudas = [{
        "type": "Feature",
        "properties": {
            "nombre": PRESA_SINTETICA,
            "estado": "normal",
            "caudal_erogado_total__qe_": "12,5",
            "caudal_de_aporte__qa_": "10",
            "nivel_de_embalse": "100,25",
            "tendencia": "crece",
            "fecha": 1748746800000,
        },
    }]
    return DocumentoCrudo(url="x", contenido_texto=json.dumps(crudas, ensure_ascii=False))


def test_persistir_extra_es_idempotente(cursor):
    presa_id = _crear_presa_sintetica(cursor)
    fuente = FuenteOrsep()
    doc = _doc_medicion_sintetica()

    primero = fuente.persistir_extra(cursor, doc)
    assert primero == {"encontrados": 1, "nuevos": 1, "actualizados": 0, "sin_cambios": 0}

    cursor.execute(
        "SELECT capturado_en FROM niveles_presa WHERE presa_id = %s", (presa_id,)
    )
    capturado_primero = cursor.fetchone()["capturado_en"]

    segundo = fuente.persistir_extra(cursor, doc)
    assert segundo == {"encontrados": 1, "nuevos": 0, "actualizados": 0, "sin_cambios": 1}

    cursor.execute("SELECT count(*) AS n FROM niveles_presa WHERE presa_id = %s", (presa_id,))
    assert cursor.fetchone()["n"] == 1

    # Idempotente de verdad: la segunda corrida no toca NADA, ni siquiera
    # `capturado_en`. El lote del ORSEP está congelado desde 2025-06 y la fuente
    # pollea cada 24 h, así que sin esto "cuándo lo vimos por primera vez" se
    # reescribiría todos los días.
    cursor.execute(
        "SELECT capturado_en FROM niveles_presa WHERE presa_id = %s", (presa_id,)
    )
    assert cursor.fetchone()["capturado_en"] == capturado_primero


def test_persistir_extra_no_escribe_una_presa_desconocida(cursor):
    """Si el catálogo todavía no conoce el nombre (no se corrió
    `cargar_presas`), la fila se cuenta y se saltea, no rompe la corrida."""
    fuente = FuenteOrsep()
    crudas = [{
        "type": "Feature",
        "properties": {
            "nombre": "Presa que no está en el catálogo (sintética)",
            "estado": "normal",
            "fecha": 1748746800000,
        },
    }]
    doc = DocumentoCrudo(url="x", contenido_texto=json.dumps(crudas))

    resultado = fuente.persistir_extra(cursor, doc)
    assert resultado == {"encontrados": 1, "nuevos": 0, "actualizados": 0, "sin_cambios": 0}
    assert fuente._sin_presa == 1


def test_persistir_extra_dry_run_no_necesita_cursor(capsys):
    fuente = FuenteOrsep()
    resultado = fuente.persistir_extra(None, _doc_medicion_sintetica())
    assert resultado == {"encontrados": 1, "nuevos": 0}
    assert "niveles_presa" in capsys.readouterr().out
