"""Tests puros de la fuente `inpres` (últimos sismos del INPRES).

Sin red ni base: parseo de la muestra real y de fragmentos sintéticos.
"""

from __future__ import annotations

from datetime import timezone
from pathlib import Path

from core.registro import FUENTES
from sources.inpres.fuente import CLAVE, FuenteInpres, parsear_sismos

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "inpres" / "muestras"
ULTIMOS = MUESTRAS / "ultimos50.xml"


def leer(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_la_muestra_existe():
    assert ULTIMOS.is_file()


def test_la_muestra_real_se_parsea_con_al_menos_25_items():
    """El feed se llama "últimos 50" pero la ventana real observada trae 30,
    no 50 (ver FUENTE.md): el umbral queda con margen sobre lo observado, no
    en 50, para no ser un test frágil contra una ventana móvil que no
    controlamos."""
    filas = parsear_sismos(leer(ULTIMOS))
    assert len(filas) >= 25


def test_lat_lon_en_rango_de_argentina_y_alrededores():
    filas = parsear_sismos(leer(ULTIMOS))
    assert filas
    for f in filas:
        assert -90.0 <= f["lat"] <= 0.0, f
        assert -180.0 <= f["lon"] <= -30.0, f


def test_magnitudes_y_profundidades_son_numericas():
    filas = parsear_sismos(leer(ULTIMOS))
    for f in filas:
        assert isinstance(f["magnitud"], float)
        assert 0.0 < f["magnitud"] < 10.0, f
        assert isinstance(f["profundidad_km"], float)
        assert f["profundidad_km"] >= 0.0, f


def test_fechas_tienen_tz_y_son_utc():
    filas = parsear_sismos(leer(ULTIMOS))
    for f in filas:
        assert f["ocurrido_en"].tzinfo is not None
        assert f["ocurrido_en"].utcoffset().total_seconds() == 0


def test_id_externo_es_el_idsismo_del_feed():
    filas = parsear_sismos(leer(ULTIMOS))
    assert filas[0]["id_externo"] == "20260817141121"
    assert filas[0]["ocurrido_en"].isoformat() == "2026-08-17T14:11:21+00:00"


def test_sentido_mapea_color_link_rojo():
    xml = """<lista>
      <item>
        <idSismo>20260817083000</idSismo>
        <fecha>17/08</fecha><hora>05:30</hora>
        <latitud>-32.958</latitud><longitud>-68.902</longitud>
        <prof>20</prof><mg>4.5</mg><prov>MENDOZA</prov>
        <color_link>f00</color_link>
      </item>
      <item>
        <idSismo>20260817083100</idSismo>
        <fecha>17/08</fecha><hora>05:31</hora>
        <latitud>-32.958</latitud><longitud>-68.902</longitud>
        <prof>20</prof><mg>2.5</mg><prov>MENDOZA</prov>
        <color_link>000</color_link>
      </item>
    </lista>"""
    filas = parsear_sismos(xml)
    assert filas[0]["sentido"] is True
    assert filas[1]["sentido"] is False


# --------------------------------------------------------------------------
# Tolerancia a un ítem malformado: se saltea, no revienta la corrida
# --------------------------------------------------------------------------


def test_un_item_sin_idsismo_se_saltea_sin_romper_el_resto():
    xml = """<lista>
      <item>
        <fecha>17/08</fecha><hora>05:30</hora>
        <latitud>-32.958</latitud><longitud>-68.902</longitud>
        <prof>20</prof><mg>4.5</mg><prov>MENDOZA</prov>
      </item>
      <item>
        <idSismo>20260817083100</idSismo>
        <fecha>17/08</fecha><hora>05:31</hora>
        <latitud>-32.958</latitud><longitud>-68.902</longitud>
        <prof>20</prof><mg>2.5</mg><prov>MENDOZA</prov>
        <color_link>000</color_link>
      </item>
    </lista>"""
    filas = parsear_sismos(xml)
    assert len(filas) == 1
    assert filas[0]["id_externo"] == "20260817083100"


def test_un_idsismo_con_forma_invalida_se_saltea():
    xml = """<lista>
      <item>
        <idSismo>no-es-una-fecha</idSismo>
        <latitud>-32.9</latitud><longitud>-68.9</longitud>
        <mg>3.0</mg><prof>10</prof><prov>MENDOZA</prov>
      </item>
      <item>
        <idSismo>20260817083100</idSismo>
        <latitud>-32.9</latitud><longitud>-68.9</longitud>
        <mg>3.0</mg><prof>10</prof><prov>MENDOZA</prov>
      </item>
    </lista>"""
    filas = parsear_sismos(xml)
    assert len(filas) == 1


def test_coordenadas_fuera_de_rango_se_descartan_sin_romper_el_item():
    """La fila no se pierde entera: sólo lat/lon quedan en None (no se corrige
    ni se inventa un valor válido)."""
    xml = """<lista>
      <item>
        <idSismo>20260817083100</idSismo>
        <latitud>999.0</latitud><longitud>-68.9</longitud>
        <mg>3.0</mg><prof>10</prof><prov>MENDOZA</prov>
      </item>
    </lista>"""
    filas = parsear_sismos(xml)
    assert len(filas) == 1
    assert filas[0]["lat"] is None
    assert filas[0]["lon"] == -68.9


def test_xml_vacio_o_sin_items_no_rompe():
    assert parsear_sismos("") == []
    assert parsear_sismos("<lista></lista>") == []


# --------------------------------------------------------------------------
# La fuente no genera hechos: extraer() siempre []
# --------------------------------------------------------------------------


def test_extraer_nunca_genera_observaciones():
    from core.runner import DocumentoCrudo

    doc = DocumentoCrudo(contenido_texto=leer(ULTIMOS), content_type="application/xml")
    assert FuenteInpres().extraer(doc) == []


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteInpres
    assert FuenteInpres.clave == CLAVE
    assert FuenteInpres.itera_corredores is False
