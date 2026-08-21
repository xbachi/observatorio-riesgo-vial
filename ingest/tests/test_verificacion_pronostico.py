"""verificacion: la comparación tiene que estar alineada o no vale.

Lo que se prueba es lo que puede romper en silencio:

  * una serie HORARIA no se puede comparar contra 24 h de pronóstico, y el
    error tiene que ser explícito y no un número malo;
  * POD, FAR, CSI y sesgo salen de la tabla de contingencia y no de otra cosa;
  * `suficiente` distingue "es una tasa" de "son tres episodios".
"""

from __future__ import annotations

from datetime import date

import pytest

from sources.pronostico_pasado.verificacion import (
    ACUMULADO_24H,
    CASOS_MINIMOS,
    ObservacionNoComparable,
    Tabla,
    verificar,
)


# ------------------------------------------------- la comparación mal alineada


@pytest.mark.parametrize("horaria", ["ohmc", "ina-pluviometro", "smn-tiepre"])
def test_una_serie_horaria_no_se_compara_contra_24_h(horaria):
    """Medido: `ohmc` tiene 11.597 filas en 180 días y ninguna llega a 5 mm,
    justamente porque son horarias. Compararlas daría FAR = 1 para todo, y eso
    se leería como "el pronóstico no sirve"."""
    with pytest.raises(ObservacionNoComparable, match="HORARIA"):
        verificar(date(2026, 8, 10), date(2026, 8, 21), fuente_observacion=horaria)


def test_una_fuente_desconocida_tampoco_pasa():
    with pytest.raises(ObservacionNoComparable, match="lista"):
        verificar(date(2026, 8, 10), date(2026, 8, 21), fuente_observacion="inventada")


def test_la_lista_blanca_no_esta_vacia():
    """Si alguien la vacía, el comando deja de servir sin fallar ningún test."""
    assert "ina-pluviometro-diario" in ACUMULADO_24H


# ------------------------------------------------------------ la contingencia


def _tabla(aciertos=0, falsas=0, fallos=0, correctos=0) -> Tabla:
    t = Tabla(dias_de_anticipo=1, aciertos=aciertos, falsas_alarmas=falsas,
              fallos=fallos, correctos=correctos)
    t.n = aciertos + falsas + fallos + correctos
    return t


def test_pod_es_de_lo_que_paso_cuanto_se_aviso():
    t = _tabla(aciertos=6, fallos=4)
    assert t.observados == 10
    assert t.pod == pytest.approx(0.6)


def test_far_es_de_lo_que_se_aviso_cuanto_no_paso():
    t = _tabla(aciertos=6, falsas=14)
    assert t.avisados == 20
    assert t.far == pytest.approx(0.7)


def test_csi_ignora_los_negativos_correctos():
    """En lluvia los negativos correctos son casi todo: contarlos haría que
    cualquier cosa parezca buena."""
    pocos = _tabla(aciertos=1, falsas=1, fallos=1, correctos=10)
    muchos = _tabla(aciertos=1, falsas=1, fallos=1, correctos=10_000)
    assert pocos.csi == muchos.csi == pytest.approx(1 / 3)


def test_sesgo_de_frecuencia_separa_exagerar_de_quedarse_corto():
    assert _tabla(aciertos=5, falsas=5, fallos=0).sesgo_frecuencia == pytest.approx(2.0)
    assert _tabla(aciertos=5, falsas=0, fallos=5).sesgo_frecuencia == pytest.approx(0.5)


def test_sin_observados_no_hay_pod_ni_sesgo_en_vez_de_cero():
    """Un `None` dice "no hay denominador"; un 0 diría "no acertó nunca", que es
    una afirmación que nadie hizo."""
    t = _tabla(falsas=3, correctos=10)
    assert t.pod is None
    assert t.sesgo_frecuencia is None
    assert t.far == pytest.approx(1.0)


def test_sin_avisos_no_hay_far():
    t = _tabla(fallos=3, correctos=10)
    assert t.far is None
    assert t.pod == pytest.approx(0.0)


# ---------------------------------------------------------------- suficiencia


def test_suficiente_cuenta_observados_y_no_pares():
    """Con 940 pares y 15 casos por encima del umbral, POD es 15 episodios. El
    tamaño de la muestra que importa es el de los POSITIVOS."""
    t = _tabla(aciertos=2, fallos=13, correctos=925)
    assert t.n == 940
    assert t.observados == 15
    assert not t.suficiente

    justo = _tabla(aciertos=10, fallos=CASOS_MINIMOS - 10, correctos=900)
    assert justo.observados == CASOS_MINIMOS
    assert justo.suficiente
