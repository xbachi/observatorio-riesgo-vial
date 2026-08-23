"""El techo de la inferencia, separado del atajo de cierre confirmado.

Medido el 2026-08-23 sobre 1.089.458 amenazas no forzadas con reglas v4: sólo
1.687 (0,15 %) alcanzan WARNING y NUEVE en total alcanzan CRITICAL. En la
ventana de 24 h de ese día, los 194 CRITICAL eran TODOS forzados por cierre.

O sea que CRITICAL, en la práctica, no significa «el modelo cree que se va a
cortar» sino «una autoridad ya lo cerró». Estos tests fijan que las dos cosas se
cuenten por separado, que es lo único que hace visible la diferencia.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.probabilidad import _techo_del_modelo

CFG = {"umbrales": {"watch": 0.40, "warning": 0.65, "critical": 0.85}}


@dataclass
class AmenazaFalsa:
    probabilidad: float
    forzada_por_cierre: bool = False


def test_el_cierre_forzado_no_cuenta_como_techo():
    """El caso real: un CRITICAL de probabilidad 1,0 que el modelo no infirió.

    Si se contara, el resumen diría «techo 1,000» y quien lo lea entendería que
    el motor llegó a la certeza, cuando lo único que pasó es que una vialidad
    publicó que la ruta está cerrada.
    """
    r = _techo_del_modelo(
        [AmenazaFalsa(1.0, forzada_por_cierre=True), AmenazaFalsa(0.51)], CFG
    )
    assert r["techo"] == 0.51
    assert r["critical"] == 0
    assert r["n"] == 1


def test_cuenta_las_bandas_sobre_lo_inferido():
    r = _techo_del_modelo(
        [
            AmenazaFalsa(0.42), AmenazaFalsa(0.66), AmenazaFalsa(0.90),
            AmenazaFalsa(1.0, forzada_por_cierre=True),
        ],
        CFG,
    )
    assert r["n"] == 3
    assert r["warning"] == 2      # 0,66 y 0,90
    assert r["critical"] == 1     # sólo 0,90
    assert r["techo"] == 0.90


def test_todo_forzado_no_deja_techo_que_publicar():
    """Si TODO lo que hay es relay, el modelo no dijo nada y hay que decirlo
    así --- no publicar el techo del relay como si fuera propio."""
    r = _techo_del_modelo([AmenazaFalsa(1.0, forzada_por_cierre=True)], CFG)
    assert r == {"n": 0, "techo": None, "warning": 0, "critical": 0}


def test_sin_amenazas_no_inventa():
    assert _techo_del_modelo([], CFG)["techo"] is None


def test_lee_los_umbrales_de_la_config_y_no_los_fija():
    """Si alguien mueve WARNING en el YAML, el conteo tiene que moverse con él.

    Hardcodear 0,65 acá haría que el resumen y el tablero discutieran, que es el
    problema que el proyecto ya tuvo con el `82,7 %` escrito a mano en el JSX.
    """
    amenazas = [AmenazaFalsa(0.50)]
    assert _techo_del_modelo(amenazas, {"umbrales": {"warning": 0.45}})["warning"] == 1
    assert _techo_del_modelo(amenazas, {"umbrales": {"warning": 0.95}})["warning"] == 0


def test_con_config_vacia_usa_los_umbrales_de_hoy():
    """Un default sensato en vez de reventar: esto corre en cada corrida."""
    r = _techo_del_modelo([AmenazaFalsa(0.70)], {})
    assert r["warning"] == 1 and r["critical"] == 0
