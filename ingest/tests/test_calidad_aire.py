"""calidad_aire: la forma del crudo, el orden que no se toca, y las bandas.

Lo que se prueba es lo que puede romper en silencio:

  * `contenido_snapshot` NO cambia la forma de la respuesta — envolverla en un
    FeatureCollection hacía que los 100 puntos se leyeran como uno solo y no
    saliera ni una lectura (pasó de verdad);
  * tampoco REORDENA: el orden es el único vínculo con las celdas pedidas,
    porque la API devuelve el punto de la grilla del modelo y no el pedido;
  * un negativo no es aire más limpio que el vacío;
  * un día sin incendios no produce nada y eso no es un fallo.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from sources.calidad_aire.fuente import (
    FUENTE,
    PM_MAX,
    ErrorCalidadAire,
    Lectura,
    contenido_snapshot,
    escribir,
    parsear,
)

BASE = datetime.fromisoformat("2026-08-21T00:00:00+00:00")


def _bloque(lat, lon, pm25, horas=3, **extra):
    tiempos = [(BASE + timedelta(hours=h)).isoformat() for h in range(horas)]
    return {
        "latitude": lat, "longitude": lon, "generationtime_ms": 0.04,
        "hourly": {"time": tiempos, "pm2_5": [pm25] * horas, **extra},
    }


# --------------------------------------------------------------- el snapshot


def test_no_cambia_la_forma_de_la_respuesta():
    """Envolverla en un FeatureCollection hacía que 100 puntos se leyeran como
    un solo bloque sin coordenadas."""
    crudo = json.dumps([_bloque(-24.3, -60.4, 54.1), _bloque(-32.7, -69.1, 43.7)])
    limpio = json.loads(contenido_snapshot(crudo))
    assert isinstance(limpio, list)
    assert len(limpio) == 2
    assert limpio[0]["latitude"] == -24.3


def test_un_solo_punto_sigue_siendo_un_dict():
    crudo = json.dumps(_bloque(-31.0, -60.0, 10.0))
    assert isinstance(json.loads(contenido_snapshot(crudo)), dict)


def test_no_reordena_los_bloques():
    """El orden es el único vínculo con `metadatos.celdas`: la API devuelve el
    punto de la grilla del modelo, no el pedido."""
    crudo = json.dumps([_bloque(-24.3, -60.4, 1.0), _bloque(-54.0, -68.0, 2.0)])
    limpio = json.loads(contenido_snapshot(crudo))
    assert [b["latitude"] for b in limpio] == [-24.3, -54.0]


def test_saca_lo_volatil_para_que_el_hash_sea_estable():
    a = contenido_snapshot(json.dumps([_bloque(-24.3, -60.4, 1.0)]))
    otro = _bloque(-24.3, -60.4, 1.0)
    otro["generationtime_ms"] = 99.9
    assert contenido_snapshot(json.dumps([otro])) == a


def test_un_crudo_ilegible_se_devuelve_tal_cual_en_vez_de_romper():
    assert contenido_snapshot("no soy json") == "no soy json"


# ------------------------------------------------------------------- parseo


def test_la_celda_pedida_se_aparea_por_posicion():
    crudo = json.dumps([_bloque(-24.3, -60.4, 54.1), _bloque(-32.7, -69.1, 43.7)])
    p = parsear(crudo, [{"id": 11}, {"id": 22}])
    por_lat = {l.lat: l.celda_id for l in p.lecturas}
    assert por_lat[-24.3] == 11
    assert por_lat[-32.7] == 22


def test_si_no_coinciden_los_conteos_se_pierde_la_celda_a_proposito():
    crudo = json.dumps([_bloque(-24.3, -60.4, 1.0)])
    p = parsear(crudo, [{"id": 1}, {"id": 2}])
    assert all(l.celda_id is None for l in p.lecturas)


def test_un_negativo_no_es_aire_mas_limpio_que_el_vacio():
    crudo = json.dumps([_bloque(-24.3, -60.4, -5.0)])
    p = parsear(crudo, None)
    assert p.lecturas == []
    assert p.descartes["fuera_de_banda_pm2_5"] == 3


def test_fuera_de_banda_se_descarta():
    crudo = json.dumps([_bloque(-24.3, -60.4, PM_MAX + 1)])
    p = parsear(crudo, None)
    assert p.lecturas == []


def test_el_aqi_no_tiene_banda_de_particulado():
    """Es un índice, no µg/m³: aplicarle el tope de PM sería confundir dos
    unidades."""
    crudo = json.dumps([_bloque(-24.3, -60.4, 10.0, european_aqi=[87, 87, 87])])
    p = parsear(crudo, None)
    assert p.lecturas[0].valores["aqi_europeo"] == 87


def test_json_invalido_es_error_no_silencio():
    with pytest.raises(ErrorCalidadAire):
        parsear("{", None)


# -------------------------------------------------------------- persistencia


LAT_TEST, LON_TEST = -0.9876, -0.1234


def _lectura(pm25: float, hora: int = 0) -> Lectura:
    return Lectura(lat=LAT_TEST, lon=LON_TEST, celda_id=None,
                   medido_en=BASE + timedelta(hours=hora),
                   valores={"pm2_5": pm25, "pm10": pm25 + 1})


def test_segunda_corrida_no_duplica(cursor):
    emitido = datetime.now(timezone.utc)
    assert escribir(cursor, [_lectura(10.0)], emitido) == (1, 1)
    assert escribir(cursor, [_lectura(20.0)], emitido) == (1, 0)
    cursor.execute(
        "SELECT count(*) c, min(pm2_5) v FROM calidad_aire "
        "WHERE fuente = %s AND lat_r = round(%s::numeric,4)",
        (FUENTE, LAT_TEST),
    )
    f = cursor.fetchone()
    assert f["c"] == 1
    assert float(f["v"]) == 20.0


def test_clave_repetida_en_el_mismo_documento_no_rompe(cursor):
    emitido = datetime.now(timezone.utc)
    escritas, _ = escribir(cursor, [_lectura(1.0, 5), _lectura(2.0, 5)], emitido)
    assert escritas == 1
