"""Tests de exposicion, vulnerabilidad y riesgo (`Riesgo = A x E x V`, OMM).

EL TEST QUE JUSTIFICA EL ARCHIVO ENTERO es
`test_la_exposicion_no_mueve_ni_la_probabilidad_ni_el_estado`. `amenazas.
probabilidad` significa P(tramo no transitable) y es la unica magnitud del
sistema que algun dia se puede verificar contra la realidad (para eso existe el
catalogo `impactos`). Si la exposicion se filtrara adentro de esa cuenta, el
numero dejaria de significar eso y el backtest se volveria imposible para
siempre, porque el historico ya escrito quedaria mezclando dos magnitudes.

Lo demas de este archivo protege la otra decision que se puede romper sin que
se note: un tramo sin dato de transito tiene exposicion **desconocida**, no
cero. Con exposicion cero el modelo multiplicativo manda a riesgo cero a los
16.727 tramos provinciales, que es exactamente lo contrario de lo que dice el
dato ("no sabemos", no "no pasa nadie").

Todos puros: no tocan Postgres.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from core.probabilidad import (
    anotar_riesgo,
    calcular_riesgo,
    cargar_reglas,
    estado_por_probabilidad,
    evaluar_tramo,
    factor_vulnerabilidad,
)

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def cfg():
    return cargar_reglas()


def evento(**kwargs) -> dict:
    base = {
        "id": 1,
        "tipo": "nieve_hielo",
        "severidad": "alta",
        "ruta": "RN9",
        "resumen": "nieve",
        "confianza": 0.70,
        "probabilidad_ocurrencia": None,
        "ocurrido_desde": AHORA,
        "ocurrido_hasta": None,
        "ultima_actualizacion": AHORA,
        "naturaleza_ventana": "observada",
        "contradicciones": None,
        "fuentes": ["vialidad_nacional"],
        "observaciones": [10],
        "ultima_observacion": 10,
    }
    return base | kwargs


def evaluar(exposicion, **kwargs):
    base = dict(
        tramo_id=1,
        eventos=[evento()],
        clima=None,
        subida_rio=None,
        tasa_base=(0, 0.0),
        tiene_puente=False,
        ventana_horas=24,
        desde=AHORA,
        ahora=AHORA,
        ruta_tramo="RN9",
        exposicion=exposicion,
    )
    return base | kwargs


# ---------------------------------------------------------------------------
# LA INVARIANTE: la exposicion no puede tocar la probabilidad ni el estado
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("exposicion", [None, 0.0, 0.01, 0.5, 1.0])
def test_la_exposicion_no_mueve_ni_la_probabilidad_ni_el_estado(cfg, exposicion):
    """El mismo tramo con cinco exposiciones distintas da la MISMA probabilidad.

    Si esto falla, la exposicion se filtro al calculo y el backtest murio.
    """
    referencia = evaluar_tramo(cfg=cfg, **evaluar(None))
    otra = evaluar_tramo(cfg=cfg, **evaluar(exposicion))
    assert referencia is not None and otra is not None
    assert otra.probabilidad == referencia.probabilidad
    assert otra.estado == referencia.estado
    assert otra.senales == referencia.senales
    # Y el estado sigue saliendo de la probabilidad y de nada mas.
    assert otra.estado == estado_por_probabilidad(otra.probabilidad, cfg)


def test_la_exposicion_tampoco_mueve_el_cierre_confirmado(cfg):
    """El camino del bloqueo duro tambien recibe riesgo, sin cambiar el estado."""
    cierre = evento(tipo="corte_total", fuentes=["vialidad_nacional"])
    con = evaluar_tramo(cfg=cfg, **evaluar(0.9, eventos=[cierre]))
    sin = evaluar_tramo(cfg=cfg, **evaluar(None, eventos=[cierre]))
    assert con is not None and sin is not None
    assert con.forzada_por_cierre and sin.forzada_por_cierre
    assert con.estado == sin.estado == "CRITICAL"
    assert con.probabilidad == sin.probabilidad == 1.0
    # Lo que si cambia es el riesgo: 26 cierres con la misma probabilidad 1,00
    # no son 26 problemas del mismo tamaño.
    assert con.riesgo is not None
    assert sin.riesgo is None


# ---------------------------------------------------------------------------
# "SIN DATO" NO ES "CERO"
# ---------------------------------------------------------------------------


def test_sin_exposicion_el_riesgo_es_nulo_y_no_cero(cfg):
    assert calcular_riesgo(0.9, None, 1.0, cfg) is None


def test_la_amenaza_sin_exposicion_dice_que_no_sabe(cfg):
    amenaza = evaluar_tramo(cfg=cfg, **evaluar(None))
    assert amenaza is not None
    assert amenaza.exposicion is None
    assert amenaza.riesgo is None
    assert amenaza.riesgo_detalle["exposicion_desconocida"] is True
    # Pero la vulnerabilidad SI se calcula: no depende del TMDA.
    assert amenaza.vulnerabilidad == 1.0


def test_el_riesgo_es_el_producto(cfg):
    assert calcular_riesgo(0.5, 0.4, 1.0, cfg) == pytest.approx(0.2)
    assert calcular_riesgo(0.5, 0.4, 1.2, cfg) == pytest.approx(0.24)


def test_el_riesgo_esta_topeado(cfg):
    tope = float((cfg.get("riesgo") or {}).get("tope", 1.0))
    assert calcular_riesgo(1.0, 1.0, 99.0, cfg) == pytest.approx(tope)


def test_dos_tramos_con_la_misma_probabilidad_pueden_tener_distinto_riesgo(cfg):
    """Es lo unico que justifica toda la etapa: si esto no pasa, no sirve."""
    troncal = evaluar_tramo(cfg=cfg, **evaluar(0.95, tramo_id=1))
    desierto = evaluar_tramo(cfg=cfg, **evaluar(0.05, tramo_id=2))
    assert troncal is not None and desierto is not None
    assert troncal.probabilidad == desierto.probabilidad
    assert troncal.estado == desierto.estado
    assert troncal.riesgo > desierto.riesgo


# ---------------------------------------------------------------------------
# VULNERABILIDAD
# ---------------------------------------------------------------------------


def test_sin_ningun_motivo_la_vulnerabilidad_es_la_base(cfg):
    factor, detalle = factor_vulnerabilidad(False, None, cfg)
    assert factor == float(cfg["vulnerabilidad"]["base"])
    assert detalle["motivos"] == []
    assert detalle["sobre_la_base"] is False


def test_el_puente_limitado_sube_la_vulnerabilidad(cfg):
    factor, detalle = factor_vulnerabilidad(True, None, cfg)
    assert factor == pytest.approx(
        cfg["vulnerabilidad"]["base"] + cfg["vulnerabilidad"]["puente_limitado"]
    )
    assert [m["motivo"] for m in detalle["motivos"]] == ["puente_limitado"]
    assert detalle["sobre_la_base"] is True


def test_la_tasa_base_de_crecida_sube_la_vulnerabilidad_por_rampa(cfg):
    p = cfg["vulnerabilidad"]["prior_crecida"]
    base = float(cfg["vulnerabilidad"]["base"])
    # Por debajo del piso de la rampa no aporta: "pasa alguna vez" no es fragil.
    flojo, _ = factor_vulnerabilidad(False, {"tasa_diaria": p["tasa_min"] / 2}, cfg)
    assert flojo == base
    # En el techo aporta el incremento entero.
    fuerte, detalle = factor_vulnerabilidad(False, {"tasa_diaria": p["tasa_max"] * 2}, cfg)
    assert fuerte == pytest.approx(base + p["incremento_max"])
    assert [m["motivo"] for m in detalle["motivos"]] == ["prior_crecida"]


def test_la_vulnerabilidad_esta_topeada(cfg):
    p = cfg["vulnerabilidad"]["prior_crecida"]
    factor, detalle = factor_vulnerabilidad(True, {"tasa_diaria": p["tasa_max"] * 10}, cfg)
    assert factor == pytest.approx(float(cfg["vulnerabilidad"]["tope"]))
    assert len(detalle["motivos"]) == 2


def test_la_vulnerabilidad_nunca_baja_de_la_base(cfg):
    """No hay motivo que haga a un tramo MENOS vulnerable: no medimos eso."""
    for puente in (False, True):
        for tasa in (None, 0.0, 0.001, 0.5):
            prior = None if tasa is None else {"tasa_diaria": tasa}
            factor, _ = factor_vulnerabilidad(puente, prior, cfg)
            assert factor >= float(cfg["vulnerabilidad"]["base"])


def test_anotar_riesgo_no_toca_la_probabilidad(cfg):
    amenaza = evaluar_tramo(cfg=cfg, **evaluar(None))
    assert amenaza is not None
    antes = (amenaza.probabilidad, amenaza.estado, dict(amenaza.senales))
    anotar_riesgo(amenaza, 0.8, True, {"tasa_diaria": 0.5}, cfg)
    assert (amenaza.probabilidad, amenaza.estado, dict(amenaza.senales)) == antes
    assert amenaza.riesgo == pytest.approx(
        amenaza.probabilidad * 0.8 * amenaza.vulnerabilidad, abs=1e-4
    )
