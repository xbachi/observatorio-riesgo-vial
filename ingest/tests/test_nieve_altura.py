"""Nieve y altura: la celda no distingue el paso del valle, el nivel de 0° sí.

`clima_nieve` llega al tramo por una grilla de 0,35° con radio de 30 km. En la
cordillera esa celda cubre a la vez un paso a 3.500 m y un camino de valle a
1.200 m, y hasta hoy los dos recibían el mismo pronóstico.

Lo que se prueba es lo que puede romper en silencio:

  * el nivel de congelamiento sale de tres números que NO son nuestros
    (temperatura y elevación del modelo + gradiente estándar de 6,5 °C/km);
  * sin cualquiera de esos datos NO se corrige, y el aporte dice por qué —
    la abstención es la falla segura mientras la carga de elevación es parcial;
  * la transición es una rampa y no un escalón;
  * apagada en el YAML, no toca nada.
"""

from __future__ import annotations

import pytest

from core.probabilidad import (
    GRADIENTE_ESTANDAR_C_KM,
    factor_nieve_por_altura,
    nivel_de_congelamiento_m,
)

CFG = {"nieve": {"altura": {"activa": True, "banda_transicion_m": 300, "piso": 0.2}}}
APAGADA = {"nieve": {"altura": {"activa": False, "banda_transicion_m": 300, "piso": 0.2}}}


# ------------------------------------------------- el nivel de congelamiento


def test_el_gradiente_es_el_estandar_y_no_un_parametro():
    """6,5 °C/km es la definición de atmósfera estándar (ICAO), no un peso
    operativo que alguien pueda 'ajustar'."""
    assert GRADIENTE_ESTANDAR_C_KM == 6.5


def test_con_la_celda_bajo_cero_el_cero_esta_por_debajo():
    """Celda a 3.532 m y −5 °C: el 0 está 769 m más abajo."""
    h0 = nivel_de_congelamiento_m(-5.0, 3532.0)
    assert h0 == pytest.approx(3532 - 5 / 6.5 * 1000, abs=0.1)
    assert h0 < 3532


def test_con_la_celda_sobre_cero_el_cero_esta_por_encima():
    h0 = nivel_de_congelamiento_m(6.5, 1000.0)
    assert h0 == pytest.approx(2000.0)


def test_exactamente_en_cero_el_nivel_es_el_de_la_celda():
    assert nivel_de_congelamiento_m(0.0, 2500.0) == pytest.approx(2500.0)


@pytest.mark.parametrize("temp,elev", [(None, 3000.0), (-5.0, None), (None, None)])
def test_sin_datos_no_hay_nivel_en_vez_de_un_numero_inventado(temp, elev):
    assert nivel_de_congelamiento_m(temp, elev) is None


# ------------------------------------------------------------------ el factor


def test_el_paso_por_encima_del_cero_recibe_la_nieve_entera():
    f, d = factor_nieve_por_altura(3532.0, 3532.0, -5.0, CFG)
    assert f == 1.0
    assert d["metros_bajo_congelamiento"] == 0.0


def test_el_valle_muy_por_debajo_queda_en_el_piso():
    """No baja de ahí: que el modelo pronostique nieve en la celda sigue
    diciendo algo del valle —hay precipitación y frío cerca— aunque ahí caiga
    como lluvia."""
    f, _ = factor_nieve_por_altura(1200.0, 3532.0, -5.0, CFG)
    assert f == pytest.approx(0.2)


def test_dentro_de_la_banda_es_rampa_y_no_escalon():
    """Un escalón afirmaría que un metro de altura cambia el pronóstico."""
    h0 = nivel_de_congelamiento_m(-5.0, 3532.0)
    valores = [
        factor_nieve_por_altura(h0 - m, 3532.0, -5.0, CFG)[0]
        for m in (0, 75, 150, 225, 300)
    ]
    assert valores[0] == pytest.approx(1.0)
    assert valores[-1] == pytest.approx(0.2)
    # estrictamente decreciente, sin saltos
    for a, b in zip(valores, valores[1:]):
        assert a > b
    assert valores[2] == pytest.approx(0.6, abs=0.01)


def test_es_monotona_en_la_altura():
    previo = -1.0
    for elev in (1000, 2000, 2500, 2700, 2763, 3000, 3532):
        actual = factor_nieve_por_altura(float(elev), 3532.0, -5.0, CFG)[0]
        assert actual >= previo
        previo = actual


def test_una_celda_templada_no_atenua_un_tramo_alto():
    """Si el 0 está por encima del tramo pero el tramo está por encima del 0
    calculado, no hay nada que corregir."""
    f, _ = factor_nieve_por_altura(2500.0, 1000.0, -10.0, CFG)
    assert f == 1.0


# --------------------------------------------------- abstención y apagado


def test_sin_elevacion_del_tramo_no_se_corrige_y_se_dice_por_que():
    """La falla segura: mientras la carga de elevación es parcial, corregir a
    medias dejaría la mitad de los tramos atenuada y la otra no."""
    f, d = factor_nieve_por_altura(None, 3532.0, -5.0, CFG)
    assert f == 1.0
    assert "sin elevacion del tramo" in d["altura_sin_corregir"]


@pytest.mark.parametrize("celda,temp", [(None, -5.0), (3532.0, None)])
def test_sin_datos_del_modelo_tampoco_se_corrige(celda, temp):
    f, d = factor_nieve_por_altura(2000.0, celda, temp, CFG)
    assert f == 1.0
    assert "altura_sin_corregir" in d


def test_apagada_no_toca_nada_ni_deja_detalle():
    f, d = factor_nieve_por_altura(1200.0, 3532.0, -5.0, APAGADA)
    assert f == 1.0
    assert d == {}
