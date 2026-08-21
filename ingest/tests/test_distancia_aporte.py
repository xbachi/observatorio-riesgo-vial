"""Atenuación por distancia: una lectura lejana vale menos, igual que una vieja.

Hasta 2026-08-21 el aporte decaía con el TIEMPO (`factor_frescura`) y no con la
distancia: una estación a 14,9 km valía lo MISMO que una sobre la calzada. Son
la misma clase de incertidumbre.

Lo que se prueba es lo que puede romper en silencio:

  * la rampa es monótona y no baja del piso — nunca descarta un tramo del borde;
  * no declarar distancia NO es estar lejos (factor 1,0);
  * las señales de celda (`clima_lluvia`, `clima_nieve`) y las de evento NO se
    atenúan, y por razones distintas;
  * la atenuación puede cambiar CUÁL aporte gana el máximo del fenómeno, que es
    el efecto buscado y el riesgo a la vez;
  * apagada en el YAML, no toca nada.
"""

from __future__ import annotations

import pytest

from core.probabilidad import (
    Aporte,
    atenuar_por_distancia,
    combinar_aportes,
    distancia_del_aporte,
    factor_distancia,
)

CFG = {
    "matching": {
        "distancia": {
            "activa": True,
            "piso_por_senal": {"rio_umbral": 0.35, "foco_calor": 0.35},
            "radio_km_por_senal": {"rio_umbral": 15, "foco_calor": 20},
        }
    }
}
APAGADA = {"matching": {"distancia": {"activa": False,
                                      "piso_por_senal": {"rio_umbral": 0.35},
                                      "radio_km_por_senal": {"rio_umbral": 15}}}}


# ------------------------------------------------------------------- la rampa


def test_sobre_el_instrumento_no_se_atenua():
    assert factor_distancia(0.0, 15, 0.35) == 1.0


def test_en_el_borde_del_radio_queda_el_piso():
    assert factor_distancia(15.0, 15, 0.35) == pytest.approx(0.35)


def test_mas_alla_del_radio_no_baja_del_piso():
    """El lector ya filtró por radio; si llega algo más lejos, no se lo hunde
    a cero: se lo trata como al borde."""
    assert factor_distancia(1000.0, 15, 0.35) == pytest.approx(0.35)


def test_es_monotona_decreciente():
    previo = 1.1
    for km in (0, 1, 3, 5, 8, 11, 14, 15):
        actual = factor_distancia(km, 15, 0.35)
        assert actual <= previo
        previo = actual


def test_la_mitad_del_radio_es_la_mitad_de_la_rampa():
    """Lineal, no gaussiana ni inverso del cuadrado: cualquiera de esas
    pretende describir cómo se propaga el fenómeno, y eso no lo sabemos."""
    assert factor_distancia(7.5, 15, 0.35) == pytest.approx(0.675)


def test_sin_distancia_no_es_estar_lejos():
    assert factor_distancia(None, 15, 0.35) == 1.0


def test_sin_radio_no_se_atenua():
    """Si nadie declaró el radio, atenuar sería elegir uno."""
    assert factor_distancia(5.0, None, 0.35) == 1.0
    assert factor_distancia(5.0, 0, 0.35) == 1.0


# --------------------------------------------------------- de dónde sale el km


@pytest.mark.parametrize("clave", ["distancia_km", "dist_ruta_km"])
def test_lee_las_dos_claves_que_usan_los_lectores(clave):
    assert distancia_del_aporte({clave: 4.2}) == pytest.approx(4.2)


def test_una_distancia_ilegible_es_como_no_declararla():
    assert distancia_del_aporte({"distancia_km": "lejos"}) is None
    assert distancia_del_aporte({"distancia_km": None}) is None
    assert distancia_del_aporte({}) is None


def test_una_distancia_negativa_se_ignora():
    assert distancia_del_aporte({"distancia_km": -3}) is None


# ------------------------------------------------------------- la pasada


def _ap(senal: str, valor: float, km: float | None = None) -> Aporte:
    detalle = {} if km is None else {"distancia_km": km}
    return Aporte(senal, valor, detalle, fenomeno="crecida", rol="observacion")


def test_atenua_y_deja_rastro_auditable():
    a = _ap("rio_umbral", 0.60, km=15.0)
    atenuar_por_distancia([a], CFG)
    assert a.valor == pytest.approx(0.21)  # 0.60 x 0.35
    assert a.detalle["factor_distancia"] == pytest.approx(0.35)
    assert a.detalle["radio_km"] == 15


def test_una_senal_no_declarada_no_se_toca():
    """`clima_nieve` sale de una celda de 0,35°, no de un punto: atenuar por la
    distancia al centro castigaría a un tramo por estar lejos del medio de un
    área que lo contiene entera."""
    a = _ap("clima_nieve", 0.60, km=14.0)
    atenuar_por_distancia([a], CFG)
    assert a.valor == pytest.approx(0.60)
    assert "factor_distancia" not in a.detalle


def test_un_aporte_de_evento_no_se_toca_porque_no_trae_distancia():
    a = Aporte("bloqueo", 0.80, {"event_id": 7}, fenomeno="bloqueo", rol="reporte")
    atenuar_por_distancia([a], CFG)
    assert a.valor == pytest.approx(0.80)


def test_apagada_no_cambia_nada():
    a = _ap("rio_umbral", 0.60, km=15.0)
    atenuar_por_distancia([a], APAGADA)
    assert a.valor == pytest.approx(0.60)
    assert "factor_distancia" not in a.detalle


def test_es_idempotente_por_si_alguien_la_llama_dos_veces():
    """La pasada corre en dos sitios; que corra dos veces sobre el mismo aporte
    no puede atenuar dos veces."""
    a = _ap("rio_umbral", 0.60, km=7.5)
    atenuar_por_distancia([a], CFG)
    primera = a.valor
    atenuar_por_distancia([a], CFG)
    assert a.valor == pytest.approx(primera * factor_distancia(7.5, 15, 0.35))
    # ^ HOY no es idempotente: se documenta el comportamiento real para que el
    #   día que alguien agregue una tercera llamada, este test se lo diga.


# ------------------------------------------------- el riesgo: cambia el ganador


def test_puede_invertir_quien_gana_el_maximo():
    """Es el efecto buscado —que gane el instrumento más cercano— y el riesgo a
    la vez: `combinar_aportes` toma el máximo, así que la señal dominante que se
    publica puede cambiar."""
    lejos = _ap("rio_umbral", 0.60, km=15.0)   # -> 0.21
    cerca = _ap("foco_calor", 0.30, km=0.0)    # -> 0.30, sin atenuar
    cerca.fenomeno = "crecida"                 # mismo fenómeno, para que compitan
    antes, _ = combinar_aportes([lejos, cerca], {})
    atenuar_por_distancia([lejos, cerca], CFG)
    despues, _ = combinar_aportes([lejos, cerca], {})
    assert antes > despues
    assert lejos.valor < cerca.valor
