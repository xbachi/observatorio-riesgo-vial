"""El viento que cruza la calzada: la trigonometría y la sombra.

Lo que voltea un semirremolque con lona no es la velocidad de la ráfaga, es la
componente PERPENDICULAR al eje de la ruta. Estos tests fijan las dos cosas que
se pueden escribir mal sin que se note: la fórmula (seno por coseno, o sin el
valor absoluto) y que la señal no decida mientras esté en sombra.
"""

from __future__ import annotations

import pathlib

import pytest
import yaml

from core.probabilidad import Aporte, combinar_aportes, componente_transversal, senales_en_sombra

CFG = yaml.safe_load(
    (pathlib.Path(__file__).parent.parent / "config" / "reglas_probabilidad.yaml").read_text()
)


# --------------------------------------------------------------------------
# la trigonometría
# --------------------------------------------------------------------------


def test_viento_perpendicular_cruza_entero():
    """Tramo norte-sur (rumbo 0), viento del oeste (270): cruza todo."""
    assert componente_transversal(100, 270, 0) == pytest.approx(100, abs=0.01)


def test_viento_paralelo_no_cruza_nada():
    """El mismo viento a lo largo de la ruta no empuja de costado."""
    assert componente_transversal(100, 0, 0) == pytest.approx(0, abs=0.01)
    assert componente_transversal(100, 180, 0) == pytest.approx(0, abs=0.01)


def test_a_45_grados_cruza_la_raiz_de_dos_sobre_dos():
    assert componente_transversal(100, 45, 0) == pytest.approx(70.71, abs=0.01)


def test_el_valor_absoluto_no_es_cosmetico():
    """Un tramo tiene ORIENTACIÓN, no sentido.

    Sin el `abs()`, la misma ruta con el mismo viento daría "peligroso" viniendo
    del este y "nada" viniendo del oeste, que es físicamente absurdo. Es el error
    que no se nota hasta que alguien pregunta por qué la RN3 sólo se marca con
    viento del sur.
    """
    assert componente_transversal(100, 90, 0) == componente_transversal(100, 270, 0)
    assert componente_transversal(80, 30, 120) == pytest.approx(
        componente_transversal(80, 210, 120), abs=0.01
    )


def test_nunca_supera_la_rafaga():
    """|sin| <= 1, así que la componente es siempre una FRACCIÓN de la ráfaga.

    Tiene una consecuencia que hay que tener presente el día que se decida
    encenderla: como `combinar_aportes` toma el MÁXIMO dentro del fenómeno y
    esta señal es siempre <= `clima_rafaga`, sumarla nunca cambiaría nada.
    Encenderla significa REEMPLAZAR la ráfaga cruda, no agregarse a ella.
    """
    for direccion in range(0, 360, 7):
        for rumbo in range(0, 180, 11):
            assert componente_transversal(100, direccion, rumbo) <= 100.0 + 1e-9


@pytest.mark.parametrize("faltante", [
    (None, 270, 0),    # sin ráfaga
    (100, None, 0),    # sin dirección
    (100, 270, None),  # sin rumbo del tramo
])
def test_sin_alguno_de_los_tres_se_abstiene(faltante):
    """Devuelve None y NO 0.

    Un 0 afirmaría que el viento no cruza; `None` dice que no sabemos. Es el
    mismo criterio que `factor_nieve_por_altura` cuando falta la elevación: la
    abstención es la falla segura.
    """
    assert componente_transversal(*faltante) is None


# --------------------------------------------------------------------------
# la sombra
# --------------------------------------------------------------------------


def test_esta_declarada_en_sombra():
    assert "viento_transversal" in senales_en_sombra(CFG)


def test_en_sombra_no_mueve_la_probabilidad():
    """La prueba que importa: una sombra que vale MÁS que la señal que decide
    tiene que dejar el resultado intacto. Si mueve, está mal cableada."""
    rafaga = [Aporte("clima_rafaga", 0.40, {}, fenomeno="viento", rol="pronostico")]
    con_sombra = rafaga + [
        Aporte("viento_transversal", 0.90, {}, fenomeno="viento", rol="pronostico")
    ]

    p_sola, _ = combinar_aportes(rafaga, CFG)
    p_con, desglose = combinar_aportes(con_sombra, CFG)

    assert p_con == pytest.approx(p_sola)
    assert desglose["viento_sombra"]["en_sombra"] is True


def test_va_a_su_propio_grupo_y_no_al_del_fenomeno():
    """No es cosmético: adentro del grupo la combinación es el MÁXIMO, así que
    una sombra metida en `viento` decidiría cada vez que fuera la más alta."""
    _, desglose = combinar_aportes(
        [
            Aporte("clima_rafaga", 0.40, {}, fenomeno="viento", rol="pronostico"),
            Aporte("viento_transversal", 0.90, {}, fenomeno="viento", rol="pronostico"),
        ],
        CFG,
    )
    assert "viento_sombra" in desglose
    assert desglose["viento"]["base"] == pytest.approx(0.40)
