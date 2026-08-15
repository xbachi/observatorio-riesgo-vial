from datetime import datetime, timedelta, timezone

import pytest

from core.confianza import calcular_confianza, cargar_config_confianza

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def cfg():
    return cargar_config_confianza()


def test_config_tiene_las_claves(cfg):
    for clave in (
        "base",
        "bonus_fuente_extra",
        "tope",
        "penalidad_desactualizado",
        "umbral_horas",
        "penalidad_contradiccion",
        "horas_vencimiento_sin_fin",
        "tolerancia_km",
    ):
        assert clave in cfg


def test_sin_fuentes_da_cero(cfg):
    assert calcular_confianza([], AHORA, AHORA, False, cfg) == 0.0


def test_base_por_categoria(cfg):
    assert calcular_confianza(["oficial"], AHORA, AHORA, False, cfg) == 0.70
    assert calcular_confianza(["tomtom"], AHORA, AHORA, False, cfg) == 0.60
    assert calcular_confianza(["gremial"], AHORA, AHORA, False, cfg) == 0.50
    assert calcular_confianza(["medio"], AHORA, AHORA, False, cfg) == 0.40


def test_base_es_el_maximo_de_las_categorias(cfg):
    assert calcular_confianza(["medio", "oficial"], AHORA, AHORA, False, cfg) == pytest.approx(0.85)


def test_bonus_por_fuente_extra(cfg):
    # dos fuentes medio: 0.40 + 0.15
    assert calcular_confianza(["medio", "medio"], AHORA, AHORA, False, cfg) == pytest.approx(0.55)
    # tres fuentes medio: 0.40 + 0.30
    assert calcular_confianza(["medio"] * 3, AHORA, AHORA, False, cfg) == pytest.approx(0.70)


def test_bonus_cuenta_fuentes_no_categorias(cfg):
    una = calcular_confianza(["oficial"], AHORA, AHORA, False, cfg)
    dos = calcular_confianza(["oficial", "oficial"], AHORA, AHORA, False, cfg)
    assert dos > una


def test_tope(cfg):
    assert calcular_confianza(["oficial"] * 10, AHORA, AHORA, False, cfg) == 0.95


def test_penalidad_desactualizado(cfg):
    vieja = AHORA - timedelta(hours=25)
    assert calcular_confianza(["oficial"], vieja, AHORA, False, cfg) == pytest.approx(0.50)


def test_sin_penalidad_dentro_del_umbral(cfg):
    reciente = AHORA - timedelta(hours=23)
    assert calcular_confianza(["oficial"], reciente, AHORA, False, cfg) == pytest.approx(0.70)


def test_penalidad_contradiccion(cfg):
    assert calcular_confianza(["oficial"], AHORA, AHORA, True, cfg) == pytest.approx(0.40)


def test_penalidades_acumulan(cfg):
    vieja = AHORA - timedelta(hours=48)
    assert calcular_confianza(["oficial"], vieja, AHORA, True, cfg) == pytest.approx(0.20)


def test_clamp_inferior(cfg):
    vieja = AHORA - timedelta(hours=48)
    assert calcular_confianza(["medio"], vieja, AHORA, True, cfg) == 0.0


def test_tope_antes_de_penalidades(cfg):
    vieja = AHORA - timedelta(hours=48)
    # tope 0.95, luego -0.2
    assert calcular_confianza(["oficial"] * 10, vieja, AHORA, False, cfg) == pytest.approx(0.75)


def test_sin_fechas_no_penaliza(cfg):
    assert calcular_confianza(["oficial"], None, None, False, cfg) == pytest.approx(0.70)


def test_categoria_desconocida_no_rompe(cfg):
    assert calcular_confianza(["inventada"], AHORA, AHORA, False, cfg) == 0.0
