"""pronostico_pasado: el anticipo se guarda en días, y un hueco no es un cero.

Lo que se prueba es lo que puede romper en silencio:

  * el anticipo se guarda en DÍAS (la unidad que publica la API) y nunca se
    convierte a un `emitido_en` inventado;
  * `dias_de_anticipo = 0` es la mejor estimación, la vara de comparación;
  * un `None` en la serie es un hueco del archivo, no lluvia cero — escribirlo
    como 0 haría que un anticipo sin archivo pareciera un pronóstico de seco
    (pasó de verdad: `previous_day8` responde pero viene todo nulo);
  * la API devuelve el punto de la grilla DEL MODELO y no el pedido, así que
    el punto de origen se aparea por POSICIÓN y nunca por cercanía — sin eso el
    join con `weather_samples` da cero pares, que se ve igual que un pronóstico
    sin destreza;
  * `past_days` cuenta desde HOY, así que la respuesta arrastra días de más y
    hay que recortar por `desde`;
  * el rango se valida contra lo medido en vez de dejar que la API recorte en
    silencio.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from sources.pronostico_pasado.carga import (
    DIAS_MAX,
    ErrorPronosticoPasado,
    Fila,
    _campos,
    cargar,
    escribir,
    parsear,
    presupuestar,
)

BASE = datetime.fromisoformat("2026-08-14T00:00:00")


def _bloque(lat: float, lon: float, series: dict[str, list], horas: int = 48) -> dict:
    tiempos = [(BASE + timedelta(hours=h)).isoformat() for h in range(horas)]
    return {"latitude": lat, "longitude": lon, "hourly": {"time": tiempos, **series}}


# ------------------------------------------------------------------- campos


def test_los_campos_piden_el_actual_y_cada_anticipo():
    assert _campos(["precipitation"], 3) == [
        "precipitation",
        "precipitation_previous_day1",
        "precipitation_previous_day2",
        "precipitation_previous_day3",
    ]


def test_cero_anticipos_pide_solo_la_mejor_estimacion():
    assert _campos(["precipitation"], 0) == ["precipitation"]


# -------------------------------------------------------------------- parseo


def test_el_anticipo_queda_en_dias_no_en_un_timestamp():
    crudo = json.dumps(_bloque(-31.0, -60.0, {
        "precipitation": [1.0] * 48,
        "precipitation_previous_day1": [2.0] * 48,
        "precipitation_previous_day2": [3.0] * 48,
    }))
    p = parsear(crudo, ["precipitation"], 2)
    anticipos = {f.dias_de_anticipo for f in p.filas}
    assert anticipos == {0, 1, 2}
    # El valor de cada anticipo va con SU anticipo, sin correrse.
    por_anticipo = {f.dias_de_anticipo: f.valor for f in p.filas}
    assert por_anticipo == {0: 1.0, 1: 2.0, 2: 3.0}
    # Y `medido_en` es la hora PRONOSTICADA, la misma para los tres.
    assert len({f.medido_en for f in p.filas}) == 48


def test_un_hueco_no_se_escribe_como_cero():
    """`previous_day8` responde pero viene todo nulo. Escribirlo como 0 diría
    que el modelo pronosticó seco, que es lo contrario de no tener archivo."""
    crudo = json.dumps(_bloque(-31.0, -60.0, {
        "precipitation": [1.0] * 48,
        "precipitation_previous_day1": [None] * 48,
    }))
    p = parsear(crudo, ["precipitation"], 1)
    assert {f.dias_de_anticipo for f in p.filas} == {0}
    assert p.descartes["hueco"] == 48


def test_un_anticipo_que_no_viene_se_cuenta_y_no_rompe():
    crudo = json.dumps(_bloque(-31.0, -60.0, {"precipitation": [1.0] * 48}))
    p = parsear(crudo, ["precipitation"], 2)
    assert {f.dias_de_anticipo for f in p.filas} == {0}
    assert p.descartes["sin_precipitation_previous_day1"] == 1
    assert p.descartes["sin_precipitation_previous_day2"] == 1


def test_se_recorta_por_desde_porque_past_days_cuenta_desde_hoy():
    crudo = json.dumps(_bloque(-31.0, -60.0, {"precipitation": [1.0] * 48}))
    p = parsear(crudo, ["precipitation"], 0, desde=date(2026, 8, 15))
    assert p.filas
    assert min(f.medido_en for f in p.filas).date() >= date(2026, 8, 15)
    assert len(p.filas) == 24


def test_un_solo_punto_vuelve_como_dict():
    crudo = json.dumps(_bloque(-31.0, -60.0, {"precipitation": [0.5] * 48}))
    assert parsear(crudo, ["precipitation"], 0).puntos == 1


def test_json_invalido_es_error_no_silencio():
    with pytest.raises(ErrorPronosticoPasado):
        parsear("{no", ["precipitation"], 0)


# ------------------------------------------------- la coordenada que se corre


def test_el_punto_pedido_se_aparea_por_posicion():
    """Medido 2026-08-21: se pidió -51.6808,-72.0783 (un pluviómetro del INA) y
    la API respondió -51.704746,-72.131165."""
    crudo = json.dumps([
        _bloque(-51.704746, -72.131165, {"precipitation": [1.0] * 48}),
        _bloque(-31.0, -60.0, {"precipitation": [2.0] * 48}),
    ])
    pedidos = [(-51.6808, -72.0783), (-31.05, -60.05)]
    p = parsear(crudo, ["precipitation"], 0, pedidos=pedidos)
    por_valor = {f.valor: f for f in p.filas}
    # La coordenada del dato es la del MODELO...
    assert por_valor[1.0].lat == -51.704746
    # ...y la del pedido es la de la estación, que es la que une con
    # weather_samples.
    assert por_valor[1.0].lat_pedida == -51.6808
    assert por_valor[2.0].lat_pedida == -31.05


def test_si_no_coinciden_los_conteos_se_pierde_el_punto_a_proposito():
    """Aparear por cercanía sería adivinar, y con estaciones a pocos km
    adivinaría mal justo donde más importa."""
    crudo = json.dumps(_bloque(-31.0, -60.0, {"precipitation": [1.0] * 48}))
    p = parsear(crudo, ["precipitation"], 0, pedidos=[(-1.0, -1.0), (-2.0, -2.0)])
    assert p.filas
    assert all(f.lat_pedida is None for f in p.filas)


# ---------------------------------------------------------------- validaciones


HOY = date(2026, 8, 21)


def test_no_se_pide_el_futuro():
    """Lo que viene lo trae `clima` en vivo, con su `emitido_en` de verdad."""
    with pytest.raises(ValueError, match="no puede pasar de hoy"):
        cargar(date(2026, 8, 20), date(2026, 8, 25), hoy=HOY, dry_run=True)


def test_no_se_pide_mas_atras_de_lo_medido():
    """Pedir un rango que la API recorta en silencio deja huecos que nadie ve."""
    lejos = HOY - timedelta(days=DIAS_MAX + 1)
    with pytest.raises(ValueError, match="reanalisis"):
        cargar(lejos, HOY, hoy=HOY, dry_run=True)


def test_variable_desconocida_se_rechaza_antes_de_gastar_una_llamada():
    with pytest.raises(ValueError, match="no soportadas"):
        cargar(date(2026, 8, 20), HOY, variables=("humedad_del_alma",),
               hoy=HOY, dry_run=True)


def test_rango_invertido_se_rechaza():
    with pytest.raises(ValueError, match="anterior a --desde"):
        cargar(HOY, date(2026, 8, 1), hoy=HOY, dry_run=True)


# ---------------------------------------------------------------- presupuesto


def test_el_presupuesto_cuenta_una_llamada_por_celda():
    """El rango de fechas va en el MISMO pedido: no multiplica llamadas."""
    p = presupuestar(10, date(2026, 8, 14), date(2026, 8, 21), ["precipitation"], 8)
    assert p.llamadas == 10
    assert p.dias == 8
    assert p.filas == 10 * 8 * 24 * 1 * 9


# -------------------------------------------------------------- persistencia


LAT_TEST, LON_TEST = -0.4321, -0.8765


def _filas(anticipo: int, valor: float, n: int = 3) -> list[Fila]:
    return [Fila(lat=LAT_TEST, lon=LON_TEST, variable="precipitation",
                 medido_en=BASE + timedelta(hours=h),
                 dias_de_anticipo=anticipo, valor=valor,
                 lat_pedida=LAT_TEST + 0.01, lon_pedida=LON_TEST + 0.01)
            for h in range(n)]


def test_el_punto_pedido_se_persiste(cursor):
    """Es la columna por la que une la verificación: si no se escribe, el join
    da cero pares y parece que el pronóstico no acierta."""
    escribir(cursor, _filas(1, 4.0, n=1))
    cursor.execute(
        "SELECT lat_pedida, lon_pedida FROM pronostico_pasado "
        "WHERE lat_r = round(%s::numeric,4) AND lon_r = round(%s::numeric,4) "
        "  AND dias_de_anticipo = 1",
        (LAT_TEST, LON_TEST),
    )
    f = cursor.fetchone()
    assert float(f["lat_pedida"]) == pytest.approx(LAT_TEST + 0.01)
    assert float(f["lon_pedida"]) == pytest.approx(LON_TEST + 0.01)


def test_segunda_corrida_no_duplica(cursor):
    filas = _filas(1, 5.0)
    assert escribir(cursor, filas) == (3, 3)
    assert escribir(cursor, _filas(1, 9.0)) == (3, 0)
    cursor.execute(
        "SELECT count(*) c, min(valor) v FROM pronostico_pasado "
        "WHERE lat_r = round(%s::numeric,4) AND lon_r = round(%s::numeric,4) "
        "  AND dias_de_anticipo = 1",
        (LAT_TEST, LON_TEST),
    )
    f = cursor.fetchone()
    assert f["c"] == 3
    assert float(f["v"]) == 9.0


def test_anticipos_distintos_no_se_pisan(cursor):
    """Son la misma hora y el mismo punto: lo único que los separa es el
    anticipo, y si no estuviera en la clave se perdería la serie entera."""
    escribir(cursor, _filas(0, 1.0) + _filas(1, 2.0) + _filas(2, 3.0))
    cursor.execute(
        "SELECT dias_de_anticipo, min(valor) v FROM pronostico_pasado "
        "WHERE lat_r = round(%s::numeric,4) AND lon_r = round(%s::numeric,4) "
        "GROUP BY 1 ORDER BY 1",
        (LAT_TEST, LON_TEST),
    )
    assert [(r["dias_de_anticipo"], float(r["v"])) for r in cursor.fetchall()] == [
        (0, 1.0), (1, 2.0), (2, 3.0)
    ]


def test_clave_repetida_en_el_mismo_lote_no_rompe_el_on_conflict(cursor):
    dobles = _filas(3, 1.0, n=2) + _filas(3, 7.0, n=2)
    escritas, _ = escribir(cursor, dobles)
    assert escritas == 2
    cursor.execute(
        "SELECT count(*) c, min(valor) v FROM pronostico_pasado "
        "WHERE lat_r = round(%s::numeric,4) AND lon_r = round(%s::numeric,4) "
        "  AND dias_de_anticipo = 3",
        (LAT_TEST, LON_TEST),
    )
    f = cursor.fetchone()
    assert f["c"] == 2
    assert float(f["v"]) == 7.0
