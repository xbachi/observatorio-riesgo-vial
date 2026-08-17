"""Tests puros del diff `pasos-ign` (cli.py) y de `descargar_pasos` (ign.py).

Nunca tocan `config/pasos_fronterizos.yaml` ni la base: el diff es sólo para
imprimir/reportar, un humano decide qué hacer con el resultado.
"""

from __future__ import annotations

from cli import (
    UMBRAL_PASOS_IGN_KM,
    _pasos_ign_continuidad_de,
    _pasos_ign_diff,
    _pasos_ign_filas,
    _pasos_ign_markdown,
)
from sources.red_vial.ign import CAPA_PASOS, descargar_capa, descargar_pasos

FEATURE_CRISTO_REDENTOR = {
    "type": "Feature",
    "properties": {
        "gid": 1,
        "nom_pfi": "Sistema Cristo Redentor",
        "prov": "MENDOZA",
        "cruce_pfi": "TERRESTRE",
    },
    "geometry": {"type": "Point", "coordinates": [-70.0, -32.8]},
}

FEATURE_SIN_YAML = {
    "type": "Feature",
    "properties": {
        "gid": 2,
        "nom_pfi": "Paso Inventado Del Test",
        "prov": "NEUQUEN",
        "cruce_pfi": "FLUVIAL",
    },
    "geometry": {"type": "Point", "coordinates": [-71.0, -39.0]},
}

FEATURE_SIN_GEOMETRIA = {
    "type": "Feature",
    "properties": {"gid": 3, "nom_pfi": "Sin Geometria", "prov": "X", "cruce_pfi": None},
    "geometry": None,
}

FEATURE_SIN_NOMBRE = {
    "type": "Feature",
    "properties": {"gid": 4, "nom_pfi": "  ", "prov": "X", "cruce_pfi": "TERRESTRE"},
    "geometry": {"type": "Point", "coordinates": [-71.0, -39.0]},
}


# --------------------------------------------------------------------------
# descargar_pasos reusa descargar_capa (misma capa que la tarea pide)
# --------------------------------------------------------------------------


def test_descargar_pasos_usa_la_capa_correcta(monkeypatch):
    llamados = {}

    def _falso_descargar_capa(capa, timeout=300.0):
        llamados["capa"] = capa
        llamados["timeout"] = timeout
        return {"type": "FeatureCollection", "features": []}

    monkeypatch.setattr("sources.red_vial.ign.descargar_capa", _falso_descargar_capa)
    descargar_pasos()
    assert llamados["capa"] == CAPA_PASOS == "ign:pasos_de_fronteras_internacionales"


# --------------------------------------------------------------------------
# _pasos_ign_filas: parseo puro de features
# --------------------------------------------------------------------------


def test_filas_extrae_lat_lon_nombre_prov_cruce():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])
    assert len(filas) == 1
    f = filas[0]
    assert f["nombre"] == "Sistema Cristo Redentor"
    assert f["prov"] == "MENDOZA"
    assert f["lat"] == -32.8
    assert f["lon"] == -70.0
    assert f["cruce_pfi"] == "TERRESTRE"


def test_filas_ignora_features_sin_geometria_de_punto_o_sin_nombre():
    filas = _pasos_ign_filas(
        [FEATURE_CRISTO_REDENTOR, FEATURE_SIN_GEOMETRIA, FEATURE_SIN_NOMBRE]
    )
    assert len(filas) == 1
    assert filas[0]["nombre"] == "Sistema Cristo Redentor"


def test_filas_con_lista_vacia_o_none():
    assert _pasos_ign_filas([]) == []
    assert _pasos_ign_filas(None) == []


# --------------------------------------------------------------------------
# _pasos_ign_continuidad_de: cruce_pfi -> continuidad_vial
# --------------------------------------------------------------------------


def test_continuidad_de_terrestre_y_fluvial():
    assert _pasos_ign_continuidad_de("TERRESTRE") == "terrestre"
    assert _pasos_ign_continuidad_de("FLUVIAL") == "fluvial"
    assert _pasos_ign_continuidad_de("LACUSTRE") == "fluvial"


def test_continuidad_de_combinado_es_ambiguo_y_no_se_traduce():
    assert _pasos_ign_continuidad_de("TERRESTRE, FLUVIAL") is None


def test_continuidad_de_vacio():
    assert _pasos_ign_continuidad_de(None) is None
    assert _pasos_ign_continuidad_de("") is None


# --------------------------------------------------------------------------
# _pasos_ign_diff: el diff en sí, sin red ni base
# --------------------------------------------------------------------------


CFG = {
    "ignorar": {"sistema"},
    "nombres": {"cristo_redentor": "Sistema Cristo Redentor"},
    "alias": {},
    "regimen": {"cristo_redentor": "operativo"},
}


def test_pasos_que_faltan_en_el_yaml():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR, FEATURE_SIN_YAML])
    diff = _pasos_ign_diff(filas, CFG, {}, {})
    faltantes = {f["canonico"] for f in diff["faltantes"]}
    assert "paso_inventado_del_test" in faltantes
    assert "cristo_redentor" not in faltantes


def test_coordenadas_dentro_del_umbral_no_se_reportan():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])
    # Referencia a ~200 m (0.002 grados de latitud): dentro de los 2 km.
    coords = {"cristo_redentor": (-32.802, -70.0)}
    diff = _pasos_ign_diff(filas, CFG, coords, {})
    assert diff["coordenadas_distintas"] == []


def test_coordenadas_fuera_del_umbral_se_reportan():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])
    # Referencia a ~1 grado (~111 km): muy por encima del umbral de 2 km.
    coords = {"cristo_redentor": (-31.8, -70.0)}
    diff = _pasos_ign_diff(filas, CFG, coords, {})
    assert len(diff["coordenadas_distintas"]) == 1
    fila = diff["coordenadas_distintas"][0]
    assert fila["canonico"] == "cristo_redentor"
    assert fila["distancia_km"] > UMBRAL_PASOS_IGN_KM


def test_sin_referencia_no_compara_contra_nada():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])
    diff = _pasos_ign_diff(filas, CFG, {}, {})
    assert diff["coordenadas_distintas"] == []
    assert len(diff["sin_referencia"]) == 1
    assert diff["sin_referencia"][0]["canonico"] == "cristo_redentor"


def test_continuidad_distinta_del_catalogo_se_reporta():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])  # IGN dice TERRESTRE
    diff = _pasos_ign_diff(filas, CFG, {}, {"cristo_redentor": "fluvial"})
    assert len(diff["continuidad_distinta"]) == 1
    fila = diff["continuidad_distinta"][0]
    assert fila["continuidad_ign"] == "terrestre"
    assert fila["continuidad_catalogo"] == "fluvial"


def test_continuidad_igual_no_se_reporta():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR])
    diff = _pasos_ign_diff(filas, CFG, {}, {"cristo_redentor": "terrestre"})
    assert diff["continuidad_distinta"] == []


def test_paso_desconocido_para_normalizar_nombre_paso_no_rompe():
    """Un `nom_pfi` vacío tras normalizar (todo palabras de `ignorar`, sin
    ninguna tabla) no debería llegar nunca por `_pasos_ign_filas`, pero el
    diff igual tiene que tolerar un canónico `None` sin reventar."""
    filas = [{"gid": 9, "nombre": "", "prov": "X", "lat": 0.0, "lon": 0.0, "cruce_pfi": None}]
    diff = _pasos_ign_diff(filas, CFG, {}, {})
    assert diff == {
        "faltantes": [], "coordenadas_distintas": [],
        "continuidad_distinta": [], "sin_referencia": [],
    }


# --------------------------------------------------------------------------
# El reporte markdown no revienta con listas vacías o con datos reales
# --------------------------------------------------------------------------


def test_markdown_con_diff_vacio():
    vacio = {"faltantes": [], "coordenadas_distintas": [], "continuidad_distinta": [],
              "sin_referencia": []}
    texto = _pasos_ign_markdown(vacio, total_ign=0)
    assert "# Diff pasos del IGN" in texto


def test_markdown_incluye_las_filas_del_diff():
    filas = _pasos_ign_filas([FEATURE_CRISTO_REDENTOR, FEATURE_SIN_YAML])
    diff = _pasos_ign_diff(filas, CFG, {}, {"cristo_redentor": "fluvial"})
    texto = _pasos_ign_markdown(diff, total_ign=len(filas))
    assert "paso_inventado_del_test" in texto
    assert "cristo_redentor" in texto
    # La tabla de continuidad muestra el cruce_pfi CRUDO del IGN (auditable
    # contra la fuente), no la traducción: "TERRESTRE" en mayúsculas.
    assert "TERRESTRE" in texto and "fluvial" in texto
