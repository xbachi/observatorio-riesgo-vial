"""Tests puros de la carga complementaria `sources/gvp/carga.py`.

Sin red: normalización de nombre (incluida la inversión de coma del GVP),
parseo de features de un `FeatureCollection` armado a mano.
"""

from __future__ import annotations

from sources.gvp.carga import CAPA, CAMPOS_PROPIEDADES, _normalizar_nombre, parsear_features


# --- normalizacion de nombre --------------------------------------------------


def test_invierte_la_coma_del_gvp():
    assert _normalizar_nombre("Chillan, Nevados de") == "nevados de chillan"


def test_coincide_con_el_nombre_de_segemar_sin_coma():
    assert _normalizar_nombre("Nevados de Chillán") == "nevados de chillan"
    assert _normalizar_nombre("Chillan, Nevados de") == _normalizar_nombre("Nevados de Chillán")


def test_nombre_simple_sin_coma_no_se_toca():
    assert _normalizar_nombre("Copahue") == "copahue"
    assert _normalizar_nombre("Lanin") == "lanin"


def test_espacios_de_sobra_colapsan():
    assert _normalizar_nombre("Blanco,   Cerro") == "cerro blanco"


def test_nombre_vacio_o_none_da_string_vacio():
    assert _normalizar_nombre("") == ""
    assert _normalizar_nombre(None) == ""


# --- parseo de features -------------------------------------------------------


def _feature(nombre="Peinado", lon=-68.116, lat=-26.623, numero=355200, country="Argentina"):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "Volcano_Number": numero,
            "Volcano_Name": nombre,
            "Country": country,
            "Region": "South America Volcanic Regions",
            "Elevation": 5741,
            "Geological_Summary": "texto largo que no se guarda" * 20,
        },
    }


def test_parsea_un_feature_valido():
    coleccion = {"type": "FeatureCollection", "features": [_feature()]}
    candidatos = parsear_features(coleccion)
    assert len(candidatos) == 1
    c = candidatos[0]
    assert c["nombre"] == "Peinado"
    assert c["lat"] == -26.623
    assert c["lon"] == -68.116
    assert c["nombre_normalizado"] == "peinado"
    assert c["propiedades"]["Country"] == "Argentina"
    assert c["propiedades"]["Volcano_Number"] == 355200


def test_no_guarda_el_resumen_geologico_largo():
    coleccion = {"type": "FeatureCollection", "features": [_feature()]}
    candidatos = parsear_features(coleccion)
    assert "Geological_Summary" not in candidatos[0]["propiedades"]
    assert set(candidatos[0]["propiedades"]) == set(CAMPOS_PROPIEDADES)


def test_nombre_con_coma_se_normaliza_para_matchear_segemar():
    coleccion = {
        "type": "FeatureCollection",
        "features": [_feature(nombre="Chillan, Nevados de", country="Chile")],
    }
    candidatos = parsear_features(coleccion)
    assert candidatos[0]["nombre"] == "Chillan, Nevados de"  # se muestra tal cual
    assert candidatos[0]["nombre_normalizado"] == "nevados de chillan"  # se matchea normalizado


def test_feature_sin_geometria_de_punto_se_saltea():
    coleccion = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": []},
             "properties": {"Volcano_Name": "Sin punto"}},
            _feature(),
        ],
    }
    candidatos = parsear_features(coleccion)
    assert len(candidatos) == 1
    assert candidatos[0]["nombre"] == "Peinado"


def test_sin_features_da_lista_vacia():
    assert parsear_features({"type": "FeatureCollection", "features": []}) == []
    assert parsear_features({}) == []


def test_volcano_name_ausente_usa_fallback_con_numero():
    coleccion = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-68.0, -26.0]},
                "properties": {"Volcano_Number": 999999},
            }
        ],
    }
    candidatos = parsear_features(coleccion)
    assert candidatos[0]["nombre"] == "volcán GVP 999999"


def test_capa_es_el_typename_completo():
    assert CAPA == "GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes"
