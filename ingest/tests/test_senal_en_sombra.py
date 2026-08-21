"""Señales en sombra: se calculan y se guardan, pero no deciden.

Existe para poder comparar una señal nueva contra la que ya decide, sobre las
MISMAS amenazas y sin cambiar lo que el tablero dice, hasta tener evidencia
escrita para encenderla. Antes había que elegir entre no calcularla —y entonces
no hay contra qué comparar— o encenderla a ciegas.

Lo que se prueba es lo que puede romper en silencio:

  * una señal en sombra NO cambia la probabilidad, ni siquiera si es la más alta;
  * pero SÍ queda en el desglose que se persiste, con su valor real;
  * va a su propio grupo y no al del fenómeno, porque adentro del grupo la
    combinación es el máximo y ahí decidiría igual;
  * sin declaración en el YAML, todo sigue como antes.
"""

from __future__ import annotations

import pytest

from core.probabilidad import Aporte, combinar_aportes, senales_en_sombra

CON_SOMBRA = {"correlacion": {"senales_en_sombra": ["clima_ensemble"]}}
SIN_SOMBRA: dict = {}


def _ap(senal: str, valor: float, fenomeno: str = "nieve") -> Aporte:
    return Aporte(senal, valor, {}, fenomeno=fenomeno, rol="pronostico")


# ------------------------------------------------------------------- declaración


def test_sin_declaracion_no_hay_sombras():
    assert senales_en_sombra(SIN_SOMBRA) == frozenset()


def test_lee_la_lista_del_yaml():
    assert senales_en_sombra(CON_SOMBRA) == frozenset({"clima_ensemble"})


# ------------------------------------------------------------- no decide


def test_una_sombra_no_cambia_la_probabilidad():
    real = _ap("clima_nieve", 0.50)
    sombra = _ap("clima_ensemble", 0.90)
    con, _ = combinar_aportes([real, sombra], CON_SOMBRA)
    solo_real, _ = combinar_aportes([real], CON_SOMBRA)
    assert con == pytest.approx(solo_real)


def test_no_decide_ni_siendo_la_mas_alta():
    """Es el caso que importa: si decidiera cuando gana, no estaría en sombra."""
    sombra = _ap("clima_ensemble", 0.99)
    baja = _ap("clima_nieve", 0.10)
    p, _ = combinar_aportes([baja, sombra], CON_SOMBRA)
    assert p == pytest.approx(0.10)


def test_una_sombra_sola_no_produce_probabilidad():
    p, desglose = combinar_aportes([_ap("clima_ensemble", 0.95)], CON_SOMBRA)
    assert p == pytest.approx(0.0)
    assert "nieve_sombra" in desglose


# ----------------------------------------------------------------- pero se guarda


def test_queda_en_el_desglose_con_su_valor_real():
    """Si no se guardara, no habría contra qué comparar y la sombra no serviría
    para nada."""
    _, desglose = combinar_aportes(
        [_ap("clima_nieve", 0.50), _ap("clima_ensemble", 0.90)], CON_SOMBRA
    )
    assert desglose["nieve"]["aporte"] == pytest.approx(0.50)
    sombra = desglose["nieve_sombra"]
    assert sombra["aporte"] == pytest.approx(0.90)
    assert sombra["en_sombra"] is True
    assert "nota_sombra" in sombra


def test_va_a_su_propio_grupo_y_no_al_del_fenomeno():
    """Adentro del grupo la combinación es el MÁXIMO: metida ahí decidiría cada
    vez que fuera la más alta."""
    _, desglose = combinar_aportes(
        [_ap("clima_nieve", 0.50), _ap("clima_ensemble", 0.90)], CON_SOMBRA
    )
    assert desglose["nieve"]["senales"] == ["clima_nieve"]
    assert desglose["nieve_sombra"]["senales"] == ["clima_ensemble"]


def test_sin_declarar_la_senal_decide_como_cualquier_otra():
    """La sombra es una decisión explícita, no un default."""
    p, desglose = combinar_aportes(
        [_ap("clima_nieve", 0.50), _ap("clima_ensemble", 0.90)], SIN_SOMBRA
    )
    assert p == pytest.approx(0.90)
    assert "nieve_sombra" not in desglose
    assert desglose["nieve"]["aporte"] == pytest.approx(0.90)


def test_dos_sombras_del_mismo_fenomeno_comparten_grupo():
    _, desglose = combinar_aportes(
        [Aporte("clima_ensemble", 0.4, {}, fenomeno="nieve", rol="pronostico"),
         Aporte("clima_ensemble", 0.7, {}, fenomeno="nieve", rol="observacion")],
        CON_SOMBRA,
    )
    assert desglose["nieve_sombra"]["veces"] == 2
    assert desglose["nieve_sombra"]["base"] == pytest.approx(0.7)
