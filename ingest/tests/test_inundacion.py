"""Inundacion: la trampa de la grilla de GloFAS y el no-pisado del pronostico.

Los dos riesgos de esta fuente son:
  1. que la celda consultada deje de estar sobre el cauce y la API devuelva un
     numero plausible y falso, sin error ni null (ver FUENTE.md);
  2. que una corrida nueva pise el pronostico de la anterior para la misma
     fecha y se pierda el backtest (la leccion de la migracion 025).
Estos tests cubren las dos cosas.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from core.runner import DocumentoCrudo
from sources.inundacion.fuente import (
    SQL_UPSERT,
    ErrorInundacion,
    FuenteInundacion,
    cargar_config,
    emision_del_documento,
    es_sospechoso,
    factor_cordura,
    hora_de_emision,
    parsear,
    puntos_activos,
)

UTC = timezone.utc

# Valores REALES medidos el 2026-08-15 en la calibracion (ver FUENTE.md).
ROSARIO_NOMINAL = 0.20
ROSARIO_CALIBRADO = 13898.53


def _punto(clave="parana_rosario", lat=-32.9250, lon=-60.6750, ref=ROSARIO_CALIBRADO,
           factor=10.0):
    return {
        "clave": clave, "nombre": "Rosario", "rio": "Paraná",
        "lat": lat, "lon": lon,
        "caudal_referencia_m3s": ref, "factor_cordura": factor,
    }


def _respuesta(puntos, caudales_por_punto, dias=3):
    """JSON multi-punto de Open-Meteo, con el mismo shape que el real."""
    fechas = [f"2026-08-{15 + i:02d}" for i in range(dias)]
    bloques = []
    for punto, caudales in zip(puntos, caudales_por_punto):
        bloques.append({
            "latitude": punto["lat"] + 0.000004,  # la API devuelve el centro de celda
            "longitude": punto["lon"] - 0.000005,
            "daily_units": {"river_discharge": "m³/s"},
            "daily": {
                "time": fechas,
                "river_discharge": caudales,
                "river_discharge_mean": caudales,
                "river_discharge_median": caudales,
                "river_discharge_min": caudales,
                "river_discharge_max": caudales,
                "river_discharge_p25": caudales,
                "river_discharge_p75": caudales,
            },
        })
    return json.dumps(bloques)


def _documento(puntos, caudales, emitido="2026-08-15T22:00:00+00:00", dias=3):
    return DocumentoCrudo(
        url="https://flood-api.open-meteo.com/v1/flood?...",
        contenido_texto=_respuesta(puntos, caudales, dias),
        content_type="application/json",
        metadatos={"puntos": puntos, "dias_pronostico": dias, "emitido_en": emitido},
    )


# ------------------------------------------------- la trampa: cordura del caudal


def test_caudal_de_celda_vecina_es_sospechoso():
    """El caso medido: Rosario nominal daba 0,20 m3/s en vez de 13.898."""
    assert es_sospechoso(ROSARIO_NOMINAL, ROSARIO_CALIBRADO, 10.0) is True


def test_caudal_sobre_el_cauce_no_es_sospechoso():
    assert es_sospechoso(ROSARIO_CALIBRADO, ROSARIO_CALIBRADO, 10.0) is False


def test_crecida_y_bajante_reales_no_disparan_la_alarma():
    """El Parana va de ~6.000 (bajante 2021) a >40.000 m3/s: 0,5x a 3x."""
    assert es_sospechoso(6000.0, ROSARIO_CALIBRADO, 10.0) is False
    assert es_sospechoso(40000.0, ROSARIO_CALIBRADO, 10.0) is False


def test_un_orden_de_magnitud_es_el_limite():
    assert es_sospechoso(ROSARIO_CALIBRADO * 9.9, ROSARIO_CALIBRADO, 10.0) is False
    assert es_sospechoso(ROSARIO_CALIBRADO * 10.1, ROSARIO_CALIBRADO, 10.0) is True
    assert es_sospechoso(ROSARIO_CALIBRADO / 10.1, ROSARIO_CALIBRADO, 10.0) is True


def test_sin_referencia_es_sospechoso():
    """Un punto sin calibrar no tiene contra que compararse: no se confia."""
    assert es_sospechoso(1234.0, None, 10.0) is True
    assert es_sospechoso(1234.0, 0.0, 10.0) is True


def test_caudal_ausente_no_es_sospechoso():
    """Ausente no es falso: la fila se guarda con NULL, que es honesto."""
    assert es_sospechoso(None, ROSARIO_CALIBRADO, 10.0) is False


def test_factor_del_punto_pisa_al_global():
    config = {"factor_cordura": 10}
    assert factor_cordura({"factor_cordura": 30}, config) == 30.0
    assert factor_cordura({}, config) == 10.0
    assert factor_cordura({}, {}) == 10.0


def test_las_filas_sospechosas_se_marcan_y_se_guardan_igual():
    """No se descartan: si el modelo movio el cauce hay que poder verlo."""
    puntos = [_punto()]
    doc = _documento(puntos, [[ROSARIO_NOMINAL, ROSARIO_NOMINAL, ROSARIO_NOMINAL]])
    filas = FuenteInundacion.filas(FuenteInundacion.__new__(FuenteInundacion), doc)
    assert len(filas) == 3
    assert all(f[15] is True for f in filas)          # sospechoso
    assert all(f[7] == ROSARIO_NOMINAL for f in filas)  # el valor se conserva


# ------------------------------------------------------ emparejamiento punto/celda


def test_celda_muy_lejos_de_la_pedida_rompe_la_corrida():
    """Si el orden de la respuesta cambiara, escribiriamos el caudal del
    Uruguay bajo el nombre del Parana: eso tiene que fallar, no marcarse."""
    puntos = [_punto()]
    crudo = json.loads(_respuesta(puntos, [[100.0, 100.0, 100.0]]))
    crudo[0]["longitude"] = -58.0250  # celda de Concordia, no la de Rosario
    with pytest.raises(ErrorInundacion):
        parsear(json.dumps(crudo), puntos)


def test_cantidad_de_bloques_distinta_rompe_la_corrida():
    puntos = [_punto(), _punto("uruguay_concordia", -31.3750, -58.0250, 7193.49)]
    crudo = _respuesta(puntos[:1], [[1.0, 1.0, 1.0]])
    with pytest.raises(ErrorInundacion):
        parsear(crudo, puntos)


def test_cada_punto_recibe_su_propia_serie():
    puntos = [_punto(), _punto("uruguay_concordia", -31.3750, -58.0250, 7193.49)]
    doc = _documento(puntos, [[13898.53] * 3, [7193.49] * 3])
    filas = FuenteInundacion.filas(FuenteInundacion.__new__(FuenteInundacion), doc)
    por_punto = {}
    for f in filas:
        por_punto.setdefault(f[0], []).append(f[7])
    assert por_punto["parana_rosario"] == [13898.53] * 3
    assert por_punto["uruguay_concordia"] == [7193.49] * 3
    assert all(f[15] is False for f in filas)


# ------------------------------------- emitido_en: que una corrida no pise a otra


def test_emitido_en_se_trunca_al_minuto():
    momento = datetime(2026, 8, 15, 22, 19, 47, 123456, tzinfo=UTC)
    assert hora_de_emision(momento) == datetime(2026, 8, 15, 22, 19, tzinfo=UTC)


def test_emitido_en_sale_de_los_metadatos_para_que_el_reproceso_no_invente():
    doc = _documento([_punto()], [[13898.53] * 3], emitido="2026-08-15T20:00:00+00:00")
    assert emision_del_documento(doc.metadatos) == datetime(2026, 8, 15, 20, 0, tzinfo=UTC)


def test_emitido_en_es_igual_para_todas_las_filas_del_documento():
    puntos = [_punto(), _punto("uruguay_concordia", -31.3750, -58.0250, 7193.49)]
    doc = _documento(puntos, [[13898.53] * 3, [7193.49] * 3])
    filas = FuenteInundacion.filas(FuenteInundacion.__new__(FuenteInundacion), doc)
    assert len({f[6] for f in filas}) == 1


def test_la_clave_del_upsert_incluye_emitido_en():
    """Sin `emitido_en` en el ON CONFLICT, la corrida de mañana pisaria el
    pronostico de hoy para la misma fecha y no habria backtest posible."""
    assert "ON CONFLICT (punto, fecha, emitido_en)" in SQL_UPSERT


def test_dos_emisiones_del_mismo_dia_son_dos_filas(cursor):
    """Contra la base real: el mismo (punto, fecha) con dos emisiones convive."""
    fila = [
        "test_punto", "Punto de prueba", "Paraná", -32.9250, -60.6750,
        date(2026, 8, 20), datetime(2026, 8, 15, 6, 0, tzinfo=UTC),
        13898.53, None, None, None, None, None, None,
        13898.53, False, -60.6750, -32.9250,
    ]
    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is True

    fila[6] = datetime(2026, 8, 15, 18, 0, tzinfo=UTC)  # segunda emision
    fila[7] = 14500.00
    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is True  # fila NUEVA, no un update

    cursor.execute(
        "SELECT caudal_m3s, dias_antelacion FROM pronostico_caudal "
        "WHERE punto = 'test_punto' ORDER BY emitido_en"
    )
    filas = cursor.fetchall()
    assert [float(f["caudal_m3s"]) for f in filas] == [13898.53, 14500.00]
    assert [f["dias_antelacion"] for f in filas] == [5, 5]


def test_reemitir_la_misma_emision_actualiza_en_lugar_de_duplicar(cursor):
    fila = [
        "test_punto", "Punto de prueba", "Paraná", -32.9250, -60.6750,
        date(2026, 8, 20), datetime(2026, 8, 15, 6, 0, tzinfo=UTC),
        13898.53, None, None, None, None, None, None,
        13898.53, False, -60.6750, -32.9250,
    ]
    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is True
    cursor.execute(SQL_UPSERT, fila)
    assert cursor.fetchone()["insertada"] is False


# ------------------------------------------------------------- config calibrada


def test_todos_los_puntos_activos_estan_calibrados():
    """Un punto sin coordenada calibrada o sin referencia es exactamente el
    agujero por el que entra un caudal falso."""
    config = cargar_config()
    activos = puntos_activos(config)
    assert activos, "no hay puntos activos"
    for p in activos:
        assert p.get("lat") is not None and p.get("lon") is not None, p["clave"]
        assert p.get("lat_nominal") is not None, p["clave"]
        assert p.get("caudal_referencia_m3s"), p["clave"]
        assert p.get("rutas_afectadas"), p["clave"]
        # Centro de celda de la grilla de 0,05 grados: termina en 25 o en 75.
        assert round(abs(p["lat"]) % 0.05, 4) in (0.025, 0.0), p["clave"]
        assert round(abs(p["lon"]) % 0.05, 4) in (0.025, 0.0), p["clave"]


def test_las_claves_de_los_puntos_son_unicas():
    claves = [p["clave"] for p in cargar_config().get("puntos", [])]
    assert len(claves) == len(set(claves))


def test_el_caudal_de_referencia_tiene_el_orden_de_magnitud_del_rio():
    """Anti-regresion de la trampa: si alguien pega una coordenada de ciudad,
    la referencia que copie va a ser de decenas de m3/s, no de miles."""
    minimos = {"Paraná": 5000, "Uruguay": 2000, "Paraguay": 500, "Salado del Norte": 50}
    for p in puntos_activos(cargar_config()):
        piso = minimos.get(p["rio"])
        if piso is not None:
            assert p["caudal_referencia_m3s"] >= piso, p["clave"]
