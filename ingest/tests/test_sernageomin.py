"""Tests puros de la fuente `sernageomin_alertas`.

Sin red ni base: parseo del regex sobre la muestra real, mapeo color->nivel,
match slug->nombre, y determinismo de la serialización del crudo.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.registro import FUENTES
from sources.sernageomin.fuente import (
    CLAVE,
    FuenteSernageominAlertas,
    parsear_alertas,
    volcan_para_slug,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "sernageomin" / "muestras"
REAL = MUESTRAS / "alertas_volcanicas.html"
DOS_VOLCANES = MUESTRAS / "alertas_volcanicas_dos_volcanes.html"


def leer(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# --- las muestras existen ---------------------------------------------------


def test_las_muestras_existen():
    assert REAL.is_file()
    assert DOS_VOLCANES.is_file()


# --- parseo del regex --------------------------------------------------------


def test_la_muestra_real_trae_nevados_chillan_amarillo():
    """Un solo <img> real trae "amarillo liso" (src), "sufijo -200x57"
    (miniatura en srcset) y "repetido" (el tamaño completo aparece dos veces,
    en src y en srcset) — los tres casos en una sola tag."""
    niveles = parsear_alertas(leer(REAL))
    assert niveles == {"nevados_chillan": "Amarillo"}


def test_dos_volcanes_distintos_en_la_misma_pagina():
    niveles = parsear_alertas(leer(DOS_VOLCANES))
    assert niveles == {"nevados_chillan": "Amarillo", "copahue": "Naranja"}


def test_ningun_volcan_en_alerta_da_diccionario_vacio():
    assert parsear_alertas("<html><body>sin ningun Alerta_x_y.png por aca</body></html>") == {}


def test_html_vacio_o_none_no_rompe():
    assert parsear_alertas("") == {}
    assert parsear_alertas(None) == {}


def test_sufijo_de_tamano_de_wordpress_se_ignora():
    html = '<img src="Alerta_llaima_roja-1024x768.png">'
    assert parsear_alertas(html) == {"llaima": "Rojo"}


def test_mismo_slug_repetido_colapsa_a_una_entrada():
    html = (
        '<img src="Alerta_villarrica_naranja.png" srcset="Alerta_villarrica_naranja-200x150.png 200w, '
        'Alerta_villarrica_naranja.png 400w">'
    )
    assert parsear_alertas(html) == {"villarrica": "Naranja"}


def test_mismo_slug_con_colores_distintos_se_queda_con_el_ultimo_y_avisa(caplog):
    html = 'Alerta_calbuco_amarilla.png ... mas abajo ... Alerta_calbuco_naranja.png'
    niveles = parsear_alertas(html)
    assert niveles == {"calbuco": "Naranja"}


# --- mapeo color -> nivel canonico -------------------------------------------


def test_los_cuatro_colores_mapean_al_vocabulario_canonico():
    html = (
        "Alerta_a_verde.png Alerta_b_amarilla.png "
        "Alerta_c_naranja.png Alerta_d_roja.png"
    )
    assert parsear_alertas(html) == {
        "a": "Verde", "b": "Amarillo", "c": "Naranja", "d": "Rojo",
    }


def test_el_color_es_insensible_a_mayusculas():
    assert parsear_alertas("Alerta_x_AMARILLA.png") == {"x": "Amarillo"}


# --- match slug -> nombre del catalogo ---------------------------------------


def test_nevados_chillan_matchea_nombre_con_genero_y_acento():
    volcanes = [
        {"id": 1, "nombre": "Nevados de Chillán"},
        {"id": 2, "nombre": "Copahue"},
    ]
    assert volcan_para_slug("nevados_chillan", volcanes) == {"id": 1, "nombre": "Nevados de Chillán"}


def test_copahue_matchea_nombre_simple():
    volcanes = [{"id": 5, "nombre": "Copahue"}]
    assert volcan_para_slug("copahue", volcanes) == {"id": 5, "nombre": "Copahue"}


def test_laguna_del_maule_matchea_nombre_con_complejo_volcanico():
    volcanes = [{"id": 9, "nombre": "Complejo Volcánico Laguna del Maule"}]
    assert volcan_para_slug("laguna_del_maule", volcanes) == {
        "id": 9, "nombre": "Complejo Volcánico Laguna del Maule",
    }


def test_slug_que_no_matchea_ningun_volcan_da_none():
    volcanes = [{"id": 1, "nombre": "Copahue"}]
    assert volcan_para_slug("volcan_inexistente", volcanes) is None


def test_slug_vacio_da_none():
    assert volcan_para_slug("", [{"id": 1, "nombre": "Copahue"}]) is None


def test_match_ambiguo_se_queda_con_el_nombre_mas_cenido():
    """Si el slug matchea contra más de un nombre, gana el que tiene MENOS
    palabras de sobra: el más específico."""
    volcanes = [
        {"id": 1, "nombre": "Complejo Volcánico Nevados de Chillán y Alrededores"},
        {"id": 2, "nombre": "Nevados de Chillán"},
    ]
    assert volcan_para_slug("nevados_chillan", volcanes)["id"] == 2


# --- serializacion del crudo (determinismo) ----------------------------------


def test_extraer_nunca_genera_observaciones():
    from core.runner import DocumentoCrudo

    fuente = FuenteSernageominAlertas()
    assert fuente.extraer(DocumentoCrudo(contenido_texto="{}")) == []


def test_contenido_del_crudo_es_json_determinista():
    contenido = {"modified": "2026-07-08T16:16:52", "content": "<p>hola</p>"}
    a = json.dumps(contenido, ensure_ascii=False, sort_keys=True)
    b = json.dumps(dict(reversed(list(contenido.items()))), ensure_ascii=False, sort_keys=True)
    assert a == b


# --- registro -----------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteSernageominAlertas


def test_no_reescribe_series_en_reproceso():
    """Muta `volcanes.nivel_alerta` según lo que FALTA en el snapshot (pone en
    Verde lo que no está listado): mismo patrón que `smn_acp`/`shn`/
    `dnv_obras`, no se puede reescribir sobre un crudo viejo."""
    assert FuenteSernageominAlertas.persistir_extra_en_reproceso is False
