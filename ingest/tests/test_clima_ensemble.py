"""clima_ensemble: la coordenada que no vuelve igual, y la cuenta sobre miembros.

Lo que se prueba es lo que puede romper en silencio:

  * la API devuelve el punto de la grilla DEL MODELO, no el pedido: la celda de
    origen se aparea por POSICIÓN y nunca por coordenada;
  * si el número de bloques no coincide con el de pedidos, se pierde la celda de
    origen a propósito en vez de adivinarla;
  * el miembro de control (`precipitation`, sin sufijo) NO entra en la cuenta:
    contarlo le daría a un escenario el doble de peso;
  * un `None` en el medio de una serie es un hueco del modelo, no un 0;
  * `probabilidad_de_superar` es una frecuencia, no un peso elegido.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from sources.clima_ensemble.fuente import (
    MODELO,
    VENTANAS_HORAS,
    Acumulado,
    ErrorEnsemble,
    escribir,
    parsear,
)

BASE = datetime.fromisoformat("2026-08-21T13:00:00")


def _bloque(lat: float, lon: float, series: dict[str, list], horas: int = 168) -> dict:
    tiempos = [(BASE + timedelta(hours=h)).isoformat() for h in range(horas)]
    return {"latitude": lat, "longitude": lon,
            "hourly": {"time": tiempos, **series}}


def _serie(valor, horas: int = 168) -> list:
    return [valor] * horas


def _respuesta(*bloques: dict) -> str:
    return json.dumps(list(bloques))


# --------------------------------------------------- la coordenada que se corre


def test_la_celda_pedida_se_aparea_por_posicion_no_por_coordenada():
    """La API responde -54.75 cuando se pidió -54.775. Unir por coordenada da
    NULL en todas las filas, que es lo que pasó la primera vez que corrió."""
    crudo = _respuesta(
        _bloque(-54.75, -68.0, {"precipitation_member01": _serie(1.0)}),
        _bloque(-27.0, -65.5, {"precipitation_member01": _serie(2.0)}),
    )
    pedidos = [{"lat": -54.775, "lon": -68.075, "mm": 3.3},
               {"lat": -27.125, "lon": -65.625, "mm": 11.8}]
    p = parsear(crudo, pedidos)
    de24 = [a for a in p.acumulados if a.ventana_horas == 24]
    assert len(de24) == 2
    por_lat = {a.lat: a for a in de24}
    # La coordenada del dato es la del MODELO...
    assert por_lat[-54.75].lat == -54.75
    # ...y la celda de origen es la nuestra, sin mezclarse.
    assert por_lat[-54.75].lat_pedida == -54.775
    assert por_lat[-54.75].umbral_disparo_mm == 3.3
    assert por_lat[-27.0].lat_pedida == -27.125
    assert por_lat[-27.0].umbral_disparo_mm == 11.8


def test_si_no_coinciden_los_conteos_se_pierde_la_celda_a_proposito():
    """Adivinar por cercanía sería inventar: mejor NULL que una celda errada."""
    crudo = _respuesta(_bloque(-54.75, -68.0, {"precipitation_member01": _serie(1.0)}))
    p = parsear(crudo, [{"lat": -1.0, "lon": -1.0, "mm": 9.9},
                        {"lat": -2.0, "lon": -2.0, "mm": 8.8}])
    de24 = [a for a in p.acumulados if a.ventana_horas == 24]
    assert de24[0].lat_pedida is None
    assert de24[0].umbral_disparo_mm is None


def test_un_solo_punto_vuelve_como_dict_y_no_como_lista():
    crudo = json.dumps(_bloque(-31.0, -60.0, {"precipitation_member01": _serie(0.5)}))
    p = parsear(crudo, [{"lat": -31.0, "lon": -60.0, "mm": 5.0}])
    assert p.puntos == 1
    assert {a.ventana_horas for a in p.acumulados} == set(VENTANAS_HORAS)


# ------------------------------------------------------------ el control fuera


def test_el_miembro_de_control_no_entra_en_la_cuenta():
    """`precipitation` (sin sufijo) es una corrida determinista más. Contarla
    junto a los perturbados le daría a ese escenario el doble de peso."""
    crudo = _respuesta(_bloque(-31.0, -60.0, {
        "precipitation": _serie(100.0),           # el control, disparatado
        "precipitation_member01": _serie(1.0),
        "precipitation_member02": _serie(1.0),
    }))
    p = parsear(crudo, None)
    a = next(x for x in p.acumulados if x.ventana_horas == 24)
    assert a.n == 2
    assert max(a.miembros) == 24.0  # 1 mm x 24 h, el control no aparece


def test_sin_miembros_se_cuenta_y_no_se_inventa():
    crudo = _respuesta(_bloque(-31.0, -60.0, {"precipitation": _serie(1.0)}))
    p = parsear(crudo, None)
    assert p.acumulados == []
    assert p.descartes["sin_miembros"] == 1


# --------------------------------------------------------------- huecos y bandas


def test_un_hueco_no_es_un_cero():
    """Sumar un `None` como 0 subestimaría la lluvia de ese miembro."""
    serie = _serie(1.0)
    serie[5] = None
    crudo = _respuesta(_bloque(-31.0, -60.0, {"precipitation_member01": serie}))
    p = parsear(crudo, None)
    assert p.acumulados == []
    assert p.descartes["miembro_incompleto"] >= 1


def test_ventana_mas_larga_que_la_corrida_se_saltea():
    crudo = _respuesta(_bloque(-31.0, -60.0, {"precipitation_member01": _serie(1.0, 48)}, horas=48))
    p = parsear(crudo, None)
    ventanas = {a.ventana_horas for a in p.acumulados}
    assert ventanas == {6, 12, 24}
    assert p.descartes["ventana_72_incompleta"] == 1
    assert p.descartes["ventana_168_incompleta"] == 1


def test_json_invalido_es_error_no_silencio():
    with pytest.raises(ErrorEnsemble):
        parsear("no soy json", None)


# ----------------------------------------------------------------- la cuenta


# Coordenada que la grilla real NO puede producir: `celdas_clima` es una malla
# de 0,35° sobre `red_vial` y ECMWF devuelve múltiplos de 0,25°, así que ningún
# punto real cae en -0,1234. Sin esto el test compite con lo que el scheduler
# acaba de escribir — el mismo problema que documenta CLAUDE.md sobre mezclar
# tests de código con datos vivos.
LAT_TEST, LON_TEST = -0.1234, -0.5678


def _acum(miembros: list[float]) -> Acumulado:
    return Acumulado(
        lat=LAT_TEST, lon=LON_TEST, variable="precipitation", ventana_horas=24,
        emitido_en=BASE, desde=BASE, hasta=BASE + timedelta(hours=24),
        miembros=miembros,
    )


def test_probabilidad_de_superar_es_una_frecuencia():
    """Es LA razón de esta tabla: 12 de 50, no un peso elegido a mano."""
    a = _acum([0.0] * 38 + [25.0] * 12)
    assert a.probabilidad_de_superar(20.0) == pytest.approx(12 / 50)
    assert a.probabilidad_de_superar(0.0) == 1.0
    assert a.probabilidad_de_superar(1000.0) == 0.0


def test_percentil_devuelve_un_miembro_real():
    """Sin interpolar: un miembro ES un escenario coherente, y el promedio de
    dos escenarios es uno que ningún modelo produjo."""
    miembros = [float(i) for i in range(11)]
    a = _acum(miembros)
    for q in (0.0, 0.1, 0.5, 0.9, 1.0):
        assert a.percentil(q) in miembros
    assert a.percentil(0.0) == 0.0
    assert a.percentil(1.0) == 10.0
    assert a.percentil(0.5) == 5.0


# -------------------------------------------------------------- persistencia


def test_segunda_corrida_del_mismo_modelo_no_duplica(cursor):
    a = _acum([1.0, 2.0, 3.0])
    a.lat_pedida, a.lon_pedida, a.umbral_disparo_mm = -31.05, -60.05, 7.7
    assert escribir(cursor, [a]) == (1, 1)
    assert escribir(cursor, [a]) == (1, 0)
    cursor.execute(
        "SELECT count(*) c, min(n_miembros) n, min(lat_pedida) lp, "
        "       min(umbral_disparo_mm) ud "
        "FROM ensemble_clima "
        "WHERE modelo=%s AND emitido_en=%s AND ventana_horas=24 "
        "  AND lat_r = round(%s::numeric, 4) AND lon_r = round(%s::numeric, 4)",
        (MODELO, a.emitido_en, LAT_TEST, LON_TEST),
    )
    f = cursor.fetchone()
    assert f["c"] == 1
    assert f["n"] == 3
    assert float(f["lp"]) == -31.05
    assert float(f["ud"]) == 7.7


def test_los_miembros_se_guardan_enteros(cursor):
    """Con sólo percentiles no se puede recalcular la excedencia contra un
    umbral nuevo, y los del SMN son regionales y pueden cambiar."""
    a = _acum([0.0, 5.0, 30.0, 30.0])
    a.emitido_en = BASE + timedelta(hours=1)
    escribir(cursor, [a])
    cursor.execute(
        "SELECT miembros, n_miembros FROM ensemble_clima "
        "WHERE modelo=%s AND emitido_en=%s AND ventana_horas=24 "
        "  AND lat_r = round(%s::numeric, 4) AND lon_r = round(%s::numeric, 4)",
        (MODELO, a.emitido_en, LAT_TEST, LON_TEST),
    )
    f = cursor.fetchone()
    assert f["n_miembros"] == 4
    assert [float(x) for x in f["miembros"]] == [0.0, 5.0, 30.0, 30.0]
