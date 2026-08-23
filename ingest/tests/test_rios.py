"""El catálogo de propagación: que no invente un desfase que no existe.

Se prueba el criterio de aceptación sobre curvas armadas a mano, no la consulta
(necesita 30 años de serie real). El criterio es todo: un desfase inventado le
daría al motor una anticipación que no tiene.
"""

from __future__ import annotations

import pytest

from core.rios import (
    CORRELACION_MINIMA,
    DIAS_EN_COMUN_MINIMOS,
    GANANCIA_MINIMA,
    Desfase,
    medir_par,
)


class CursorFalso:
    """Devuelve una curva de correlación fija, sin tocar la base."""

    def __init__(self, curva: list[tuple[int, float]], n: int = 11_000):
        self._filas = [{"dias": d, "r": r, "n": n} for d, r in curva]

    def execute(self, *_a, **_k):
        return None

    def fetchall(self):
        return self._filas


#: La curva REAL de Puerto Iguazú -> Corrientes, medida sobre 11.130 días.
#: Sube monótona desde el día 0, hace pico a los 4 días y baja.
CURVA_IGUAZU_CORRIENTES = [
    (0, 0.8401), (1, 0.8597), (2, 0.8776), (3, 0.8898),
    (4, 0.8950), (5, 0.8942), (6, 0.8900), (7, 0.8850),
]


def test_reproduce_el_par_verificado_a_mano():
    """El caso que da sentido a todo el catálogo: 4 días de anticipación."""
    d = medir_par(CursorFalso(CURVA_IGUAZU_CORRIENTES), "ina:9", "ina:19", maximo=7)
    assert d is not None
    assert d.dias == 4
    assert round(d.correlacion, 4) == 0.8950
    assert d.guardable, f"no debería descartarse: {d.motivo_descarte}"


def test_el_criterio_viejo_lo_habria_descartado():
    """Deja constancia de por qué el criterio cambió (migración 137).

    Pedir margen sobre el VECINO castigaba justo lo que un río grande hace: la
    onda de crecida es ancha y la correlación cambia despacio entre un día y el
    siguiente. Acá le gana al vecino por 0,0008 --- y el par es real.
    """
    d = medir_par(CursorFalso(CURVA_IGUAZU_CORRIENTES), "a", "b", maximo=7)
    vecino = max(r for dias, r in CURVA_IGUAZU_CORRIENTES if abs(dias - d.dias) == 1)
    assert d.correlacion - vecino < 0.002      # el criterio viejo lo mataba
    assert d.ganancia_vs_0 > GANANCIA_MINIMA   # el nuevo lo acepta


def test_curva_plana_no_ofrece_anticipacion():
    """Dos series que suben juntas correlacionan altísimo y no avisan nada."""
    # Plana DE VERDAD: el máximo tiene que caer adentro, no en el borde, o se
    # descarta por censura antes de llegar al criterio de ganancia.
    plana = [(0, 0.9500), (1, 0.9502), (2, 0.9504), (3, 0.9505),
             (4, 0.9503), (5, 0.9501), (6, 0.9499), (7, 0.9497)]
    d = medir_par(CursorFalso(plana), "a", "b", maximo=7)
    assert d.motivo_descarte == "sin_ganancia_sobre_el_dia_0"
    assert not d.guardable


def test_correlacion_baja_no_entra():
    """Dos ríos distintos con estacionalidad parecida no describen la misma agua."""
    floja = [(d, 0.10 + d * 0.03) for d in range(8)]
    d = medir_par(CursorFalso(floja), "a", "b", maximo=7)
    assert d.motivo_descarte == "correlacion_baja"
    assert max(r for _, r in floja) < CORRELACION_MINIMA


def test_pocos_dias_en_comun_no_entra():
    """Dos puntos cualesquiera correlacionan perfecto.

    Sin este filtro entraban pares con **2 días en común y r = 1,0000**: el
    mínimo de 365 días mira el total de cada estación por separado, no el
    solapamiento.
    """
    d = medir_par(CursorFalso([(0, 0.5), (1, 0.9), (2, 1.0)], n=2), "a", "b", maximo=2)
    assert d.motivo_descarte == "pocos_dias_en_comun"
    assert DIAS_EN_COMUN_MINIMOS > 2


def test_maximo_en_el_borde_es_censura():
    """Si el mejor desfase es el último que probamos, el verdadero puede estar
    más allá y no lo sabríamos. Es la misma censura que invalidó el primer
    cálculo de anticipación del 2026-08-22."""
    creciente = [(d, 0.70 + d * 0.02) for d in range(8)]
    d = medir_par(CursorFalso(creciente), "a", "b", maximo=7)
    assert d.dias == 7
    assert d.motivo_descarte == "maximo_en_el_borde"


def test_desfase_cero_es_un_resultado_legitimo_pero_no_se_guarda():
    """Dos estaciones que se mueven juntas: el dato es correcto y no sirve para
    anticipar, así que no entra al catálogo."""
    d = medir_par(CursorFalso([(0, 0.99), (1, 0.98), (2, 0.97)]), "a", "b", maximo=2)
    assert d.dias == 0
    assert not d.guardable


def test_sin_curva_no_se_inventa_nada():
    assert medir_par(CursorFalso([(0, 0.9)]), "a", "b", maximo=7) is None


@pytest.mark.parametrize("motivo", [
    "pocos_dias_en_comun", "correlacion_baja",
    "maximo_en_el_borde", "sin_ganancia_sobre_el_dia_0",
])
def test_todo_descarte_tiene_nombre_propio(motivo):
    """Cada motivo se arregla en otro lado: más serie, otro par, más rango, o
    aceptar que no hay anticipación. Agruparlos escondería cuál es cuál."""
    assert not Desfase("a", "b", None, 1, 0.9, 0.1, 999, motivo).guardable
