"""Tests del catálogo `peligros_geologicos` (inventario histórico de SEGEMAR).

Puros salvo el de upsert idempotente, que usa el fixture `cursor` (rollback
siempre) para probar que cargar dos veces no duplica filas.
"""

from __future__ import annotations

import json

import pytest

from sources.segemar.peligros import (
    SQL_UPSERT,
    _parsear_fecha,
    parsear_features,
)


# --------------------------------------------------------------------------
# Fechas: sólo d/m/YYYY completo cuenta como fecha real
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    ["//", "", None, "  ", "/7/2004", "7//2004", "//2006", "2004", "N/D"],
)
def test_fecha_basura_da_none(texto):
    assert _parsear_fecha(texto) is None


def test_fecha_valida_se_parsea():
    fecha = _parsear_fecha("15/12/2014")
    assert fecha is not None
    assert (fecha.year, fecha.month, fecha.day) == (2014, 12, 15)


def test_fecha_invalida_pero_con_forma_correcta_da_none():
    """31/2/2020 tiene la forma d/m/YYYY pero no es un día real: no se infiere
    ni se trunca, se descarta."""
    assert _parsear_fecha("31/2/2020") is None


def test_fecha_de_un_solo_digito_se_acepta():
    fecha = _parsear_fecha("4/7/2004")
    assert (fecha.year, fecha.month, fecha.day) == (2004, 7, 4)


# --------------------------------------------------------------------------
# parsear_features: lógica pura sobre una FeatureCollection armada a mano
# --------------------------------------------------------------------------


def _feature(id_, props, coords=(-65.2, -22.7)):
    return {
        "id": id_,
        "geometry": {"type": "Point", "coordinates": list(coords)},
        "properties": props,
    }


def test_movimientos_ladera_usa_tipo_movimiento_como_subtipo():
    coleccion = {
        "features": [
            _feature(
                "PeligrosidadMovimientosLadera.1",
                {
                    "id": 1,
                    "tipo": "Movimiento de ladera",
                    "tipo_movimiento": "Flujo de barro",
                    "provincia": "Salta",
                    "localidad": None,
                    "fecha_inicio": "15/12/2014",
                    "fecha_fin": "//",
                },
            )
        ]
    }
    filas = parsear_features(coleccion, "PeligrosidadMovimientosLadera")
    assert len(filas) == 1
    fila = filas[0]
    assert fila["capa"] == "PeligrosidadMovimientosLadera"
    assert fila["id_externo"] == "PeligrosidadMovimientosLadera.1"
    assert fila["tipo"] == "Movimiento de ladera"
    assert fila["subtipo"] == "Flujo de barro"
    assert fila["provincia"] == "Salta"
    assert fila["localidad"] is None
    assert fila["ocurrido_desde"].year == 2014
    assert fila["ocurrido_hasta"] is None
    assert fila["lat"] == -22.7
    assert fila["lon"] == -65.2
    # propiedades guarda TODO el dict crudo, sin curar
    assert fila["propiedades"]["fecha_inicio"] == "15/12/2014"


def test_erosion_usa_tipo_erosion_como_subtipo():
    coleccion = {
        "features": [
            _feature(
                "PeligroErosionHidrica.5",
                {
                    "tipo": "Erosión",
                    "tipo_erosion": "Costera, Hidrica",
                    "provincia": "Santa Cruz",
                    "localidad": None,
                    "fecha_inicio": "22/4/2003",
                    "fecha_fin": "24/4/2003",
                },
            )
        ]
    }
    filas = parsear_features(coleccion, "PeligroErosionHidrica")
    assert filas[0]["subtipo"] == "Costera, Hidrica"
    assert filas[0]["ocurrido_desde"].day == 22
    assert filas[0]["ocurrido_hasta"].day == 24


def test_sismos_y_inundaciones_no_tienen_subtipo():
    """PeligroSismos/PeligroInundaciones no tienen un campo específico de
    subtipo: queda None, no se inventa un valor."""
    coleccion = {
        "features": [
            _feature("PeligroSismos.1", {"tipo": "Sísmico", "provincia": "Jujuy"})
        ]
    }
    filas = parsear_features(coleccion, "PeligroSismos")
    assert filas[0]["subtipo"] is None


def test_feature_sin_geometria_de_punto_se_saltea_sin_romper():
    coleccion = {
        "features": [
            {"id": "x.1", "geometry": None, "properties": {"tipo": "Inundación"}},
            _feature("PeligroInundaciones.2", {"tipo": "Inundación", "provincia": "Chubut"}),
        ]
    }
    filas = parsear_features(coleccion, "PeligroInundaciones")
    assert len(filas) == 1
    assert filas[0]["id_externo"] == "PeligroInundaciones.2"


def test_feature_con_geometria_no_punto_se_saltea():
    coleccion = {
        "features": [
            {
                "id": "x.1",
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 0]]]},
                "properties": {"tipo": "Inundación"},
            }
        ]
    }
    assert parsear_features(coleccion, "PeligroInundaciones") == []


def test_feature_sin_id_se_saltea():
    """Sin `feature['id']` no hay id_externo posible: se saltea en vez de
    inventar una clave."""
    coleccion = {
        "features": [
            {
                "id": None,
                "geometry": {"type": "Point", "coordinates": [-65.2, -22.7]},
                "properties": {"tipo": "Inundación"},
            }
        ]
    }
    assert parsear_features(coleccion, "PeligroInundaciones") == []


def test_coleccion_vacia_no_rompe():
    assert parsear_features({"features": []}, "PeligroSismos") == []
    assert parsear_features({}, "PeligroSismos") == []


# --------------------------------------------------------------------------
# Upsert idempotente contra la base (rollback siempre)
# --------------------------------------------------------------------------


def _fila_de_prueba(id_externo="TEST.1", lon=-65.0, lat=-24.0):
    return {
        "capa": "PeligroSismos",
        "id_externo": id_externo,
        "tipo": "Sísmico",
        "subtipo": None,
        "provincia": "Jujuy",
        "localidad": None,
        "ocurrido_desde": None,
        "ocurrido_hasta": None,
        "propiedades": json.dumps({"magnitud": 5.0}, ensure_ascii=False),
        "lon": lon,
        "lat": lat,
    }


def test_upsert_idempotente_no_duplica(cursor):
    fila = _fila_de_prueba()

    cursor.execute(SQL_UPSERT, fila)
    insertado_1 = cursor.fetchone()["insertado"]

    cursor.execute("SELECT count(*) AS n FROM peligros_geologicos WHERE capa = 'PeligroSismos' AND id_externo = 'TEST.1'")
    assert cursor.fetchone()["n"] == 1

    # Recargar la MISMA fila (misma capa + id_externo): no debe insertar de
    # nuevo, sólo actualizar en su lugar.
    cursor.execute(SQL_UPSERT, fila)
    insertado_2 = cursor.fetchone()["insertado"]

    cursor.execute("SELECT count(*) AS n FROM peligros_geologicos WHERE capa = 'PeligroSismos' AND id_externo = 'TEST.1'")
    assert cursor.fetchone()["n"] == 1
    assert insertado_1 is True
    assert insertado_2 is False


def test_upsert_actualiza_propiedades_en_su_lugar(cursor):
    fila = _fila_de_prueba(id_externo="TEST.2")
    cursor.execute(SQL_UPSERT, fila)
    cursor.fetchone()

    fila_actualizada = {**fila, "provincia": "Salta"}
    cursor.execute(SQL_UPSERT, fila_actualizada)
    cursor.fetchone()

    cursor.execute(
        "SELECT provincia FROM peligros_geologicos WHERE capa = 'PeligroSismos' AND id_externo = 'TEST.2'"
    )
    assert cursor.fetchone()["provincia"] == "Salta"
