"""Tests de la fuente `pna` (alturas de río, Prefectura Naval Argentina).

Puros salvo el último, que usa el fixture `cursor` (rollback siempre) porque
el upsert idempotente es SQL contra `alturas_pna`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.pna.fuente import FuentePna, es_pais_brasil
from sources.pna.umbrales import clasificar_nivel, tendencia

MUESTRA = (
    Path(__file__).resolve().parents[1] / "sources" / "pna" / "muestras" / "dsig_altura_rios.json"
)


def _crudas() -> list[dict]:
    return json.loads(MUESTRA.read_text(encoding="utf-8"))


def _doc() -> DocumentoCrudo:
    crudas = _crudas()
    return DocumentoCrudo(
        url="x",
        contenido_texto=json.dumps(crudas, ensure_ascii=False),
        content_type="application/json",
        metadatos={"filas": len(crudas)},
    )


# --------------------------------------------------------------------- registro


def test_la_fuente_esta_registrada():
    assert FUENTES["pna"] is FuentePna


# ---------------------------------------------------------------------- muestra


def test_la_muestra_existe_y_trae_12_puertos():
    crudas = _crudas()
    assert len(crudas) == 12


def test_cuatro_puertos_son_brasilenos_sin_umbral():
    crudas = _crudas()
    brasilenos = [c for c in crudas if es_pais_brasil(c["puerto"])]
    assert len(brasilenos) == 4
    for c in brasilenos:
        assert c["alerta"] is None
        assert c["evacuacion"] is None
        assert c["tiempo"] == 24


def test_puertos_argentinos_traen_umbral_y_reportan_cada_12h():
    crudas = _crudas()
    argentinos = [c for c in crudas if not es_pais_brasil(c["puerto"])]
    assert len(argentinos) == 8
    for c in argentinos:
        assert c["alerta"] is not None
        assert c["evacuacion"] is not None
        assert c["tiempo"] == 12


def test_es_pais_brasil_reconoce_la_marca_del_nombre():
    assert es_pais_brasil("CAXIA (BRASIL)") is True
    assert es_pais_brasil("REPRESA ITAIPU (BRASIL)") is True
    assert es_pais_brasil("POSADAS") is False
    assert es_pais_brasil(None) is False


# -------------------------------------------------------------------- umbrales


@pytest.mark.parametrize(
    "registro, alerta, evacuacion, esperado",
    [
        (None, 25, 28, None),
        (11.9, 25, 28, "normal"),
        (25.0, 25, 28, "alerta"),
        (28.0, 25, 28, "evacuacion"),
        (30.0, 25, 28, "evacuacion"),
        (5.0, None, None, "normal"),
        (5.0, None, 10, "normal"),
        (12.0, None, 10, "evacuacion"),
        (10.0, 12, 8, "contradicha"),   # alerta > evacuacion: no elige
        (999.0, 12, 8, "contradicha"),  # sigue contradicha sin importar el registro
    ],
)
def test_clasificar_nivel(registro, alerta, evacuacion, esperado):
    assert clasificar_nivel(registro, alerta, evacuacion) == esperado


@pytest.mark.parametrize(
    "registro, precedente, esperado",
    [
        (None, 1.0, None),
        (1.0, None, None),
        (5.0, 4.0, "crece"),
        (4.0, 5.0, "baja"),
        (4.0, 4.0, "permanece"),
    ],
)
def test_tendencia(registro, precedente, esperado):
    assert tendencia(registro, precedente) == esperado


def test_la_muestra_real_no_tiene_ningun_puerto_sobre_su_alerta():
    """Documenta el estado del snapshot verificado: los casos alerta/
    evacuacion/contradicha se prueban sintéticos arriba, no con la muestra."""
    crudas = _crudas()
    for c in crudas:
        clasificado = clasificar_nivel(c["registro"], c["alerta"], c["evacuacion"])
        assert clasificado in ("normal", None)


# --------------------------------------------------------------------- extraer


def test_extraer_nunca_devuelve_observaciones():
    fuente = FuentePna()
    assert fuente.extraer(_doc()) == []


def test_filas_produce_una_tupla_por_puerto_con_medido_en_utc():
    filas = FuentePna.filas(_doc())
    assert len(filas) == 12
    for fila in filas:
        id_externo, estacion, rio, pais = fila[0], fila[1], fila[2], fila[3]
        assert isinstance(id_externo, str) and id_externo
        assert estacion
        assert pais in ("AR", "BR")
        medido_en = fila[-2]  # penúltimo: medido_en (último es emitido_en)
        assert isinstance(medido_en, datetime)
        assert medido_en.tzinfo is not None
        assert medido_en.utcoffset() == timezone.utc.utcoffset(None)


def test_filas_no_repite_clave_dentro_del_documento():
    crudas = _crudas()
    duplicada = crudas + [crudas[0]]
    doc = DocumentoCrudo(
        url="x", contenido_texto=json.dumps(duplicada, ensure_ascii=False),
        content_type="application/json",
    )
    filas = FuentePna.filas(doc)
    assert len(filas) == len(crudas)


def test_fila_sin_cod_puerto_se_saltea():
    crudas = [{"puerto": "X", "fecha_utc": 1786978800000}]  # sin cod_puerto
    doc = DocumentoCrudo(url="x", contenido_texto=json.dumps(crudas))
    assert FuentePna.filas(doc) == []


# ---------------------------------------------------------------- upsert (DB)


def _doc_sintetico() -> DocumentoCrudo:
    """Misma muestra, con `cod_puerto` corrido +900000: la fuente `pna` ya
    corre en producción y la muestra es un recorte de datos REALES, así que
    sin este corrimiento el `cursor` (rollback siempre, pero contra la MISMA
    tabla que ya tiene filas COMMITEADAS de una corrida real) chocaría contra
    un `(id_externo, medido_en)` que ya existe y el primer upsert de este
    test resultaría en un UPDATE, no un INSERT."""
    crudas = [dict(c, cod_puerto=c["cod_puerto"] + 900_000) for c in _crudas()]
    return DocumentoCrudo(
        url="x", contenido_texto=json.dumps(crudas, ensure_ascii=False),
        content_type="application/json",
    )


def test_upsert_es_idempotente(cursor):
    fuente = FuentePna()
    doc = _doc_sintetico()

    ids = [str(c["cod_puerto"] + 900_000) for c in _crudas()]

    primero = fuente.persistir_extra(cursor, doc)
    assert primero == {"encontrados": 12, "nuevos": 12, "actualizados": 0, "sin_cambios": 0}

    cursor.execute(
        "SELECT id_externo, capturado_en FROM alturas_pna WHERE id_externo = ANY(%s)",
        (ids,),
    )
    capturado_primero = {f["id_externo"]: f["capturado_en"] for f in cursor.fetchall()}

    segundo = fuente.persistir_extra(cursor, doc)
    assert segundo == {"encontrados": 12, "nuevos": 0, "actualizados": 0, "sin_cambios": 12}

    cursor.execute(
        "SELECT count(*) AS n FROM alturas_pna WHERE id_externo = ANY(%s)",
        (ids,),
    )
    assert cursor.fetchone()["n"] == 12

    # Idempotente de verdad: la relectura de la misma medición no reescribe
    # `capturado_en`, o "cuándo la vimos por primera vez" se perdería en cada
    # corrida.
    cursor.execute(
        "SELECT id_externo, capturado_en FROM alturas_pna WHERE id_externo = ANY(%s)",
        (ids,),
    )
    assert {f["id_externo"]: f["capturado_en"] for f in cursor.fetchall()} == capturado_primero
