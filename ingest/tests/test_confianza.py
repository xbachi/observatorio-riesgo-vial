from datetime import datetime, timedelta, timezone

import pytest

from core.confianza import (
    calcular_confianza,
    cargar_config_confianza,
    son_tipos_incompatibles,
)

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
        "horas_abandono_sin_reporte",
        "tolerancia_km",
        "tipos_incompatibles",
    ):
        assert clave in cfg


def test_la_lista_de_fuentes_con_probabilidad_ya_no_existe(cfg):
    """`observations.probabilidad_ocurrencia` (migracion 029) la reemplazo.

    Mientras las dos magnitudes compartian la columna `confianza_extraccion`
    hacia falta una lista para saber cual era cual. Con una columna por
    significado la lista sobra, y dejarla en el YAML invita a que alguien la
    lea de nuevo y vuelva a mezclarlas.
    """
    assert "fuentes_probabilidad_ocurrencia" not in cfg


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


# --- incompatibilidad operacional de tipos ---------------------------------
# Criterio: uno afirma transito imposible, el otro transito posible. La tabla
# esta en config/confianza.yaml.


def test_frontera_cerrada_contradice_frontera_demora(cfg):
    """El caso real: Gendarmeria da el paso cerrado y Chile con demora."""
    assert son_tipos_incompatibles("frontera_cerrada", "frontera_demora", cfg)


def test_la_incompatibilidad_es_simetrica(cfg):
    assert son_tipos_incompatibles("frontera_demora", "frontera_cerrada", cfg)
    assert son_tipos_incompatibles("corte_parcial", "corte_total", cfg)


def test_corte_total_contradice_transito_posible(cfg):
    assert son_tipos_incompatibles("corte_total", "corte_parcial", cfg)
    assert son_tipos_incompatibles("corte_total", "restriccion_vehicular", cfg)


def test_mismo_tipo_nunca_se_contradice(cfg):
    assert not son_tipos_incompatibles("corte_total", "corte_total", cfg)


def test_causa_y_fenomeno_no_contradicen(cfg):
    """`obra`, `accidente` o `nieve_hielo` describen la causa, no el estado del
    transito: pueden convivir con un corte total sin ser un desacuerdo."""
    assert not son_tipos_incompatibles("corte_total", "obra", cfg)
    assert not son_tipos_incompatibles("corte_total", "accidente", cfg)
    assert not son_tipos_incompatibles("corte_parcial", "nieve_hielo", cfg)


def test_dos_formas_de_cerrado_no_se_contradicen(cfg):
    assert not son_tipos_incompatibles("frontera_cerrada", "corte_total", cfg)


def test_tipo_nulo_o_desconocido_no_rompe(cfg):
    assert not son_tipos_incompatibles(None, "corte_total", cfg)
    assert not son_tipos_incompatibles("corte_total", None, cfg)
    assert not son_tipos_incompatibles("inventado", "corte_total", cfg)


# --- probabilidad de ocurrencia (TomTom) -----------------------------------


def test_probabilidad_multiplica_la_confianza(cfg):
    # tomtom base 0.60, probabilityOfOccurrence "risk_of" (0.6) => 0.36
    valor = calcular_confianza(
        ["tomtom"], AHORA, AHORA, False, cfg, probabilidad_ocurrencia=0.6
    )
    assert valor == pytest.approx(0.36)


def test_probabilidad_none_no_cambia_nada(cfg):
    assert calcular_confianza(
        ["tomtom"], AHORA, AHORA, False, cfg, probabilidad_ocurrencia=None
    ) == pytest.approx(0.60)


def test_probabilidad_uno_no_cambia_nada(cfg):
    assert calcular_confianza(
        ["tomtom"], AHORA, AHORA, False, cfg, probabilidad_ocurrencia=1.0
    ) == pytest.approx(0.60)


def test_probabilidad_se_aplica_despues_del_tope_y_antes_de_penalidades(cfg):
    vieja = AHORA - timedelta(hours=48)
    # tope 0.95 * 0.8 = 0.76, luego -0.20 por desactualizado
    valor = calcular_confianza(
        ["tomtom"] * 10, vieja, AHORA, False, cfg, probabilidad_ocurrencia=0.8
    )
    assert valor == pytest.approx(0.56)
