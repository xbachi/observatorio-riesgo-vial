"""Tests del parser de San Juan. Afirman sobre CÓDIGO: los fragmentos son fijos."""

from datetime import datetime
from zoneinfo import ZoneInfo

from core.modelos import Severidad, TipoEvento
from sources.provincias.san_juan.fuente import (
    FuenteVialidadSanJuan,
    bloques,
    publicado_de,
    ruta_de,
    tipo_y_severidad,
)

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
SELLO = datetime(2026, 8, 6, 8, 34, tzinfo=TZ)

# Formato NUEVO: una ruta por <li>, desvío en <li> anidado.
NUEVO = """<p>Pocito</p><ul>
<li><b>RP 159:</b> calle 6, intersección con <b>RP 64</b>. <b>Intransitable</b> por hundimiento de losa.</li>
<ul><li><b>Desvío:</b> circular por calle Chacabuco hasta la <b>RP 155</b>.</li></ul></ul>"""

# Formato VIEJO: varias rutas dentro de un mismo <li>, separadas por <br /> •
VIEJO = """<p><strong>Valle Fértil</strong></p>
<p><strong>Estado general:</strong> transitables con precaución, con sectores intransitables.</p>
<ul><li><strong>RP 529 – Circuito Ischigualasto:</strong> transitable con precaución.<br /> •
<strong>RP 510 – Las Tuscás a Marayes:</strong> transitable con precaución. Equipos trabajando.<br /> •
<strong>RP 503 – Baldes de Astica:</strong> transitable con precaución. Equipos trabajando.</li></ul>"""


def test_publicado_sale_del_texto_del_parte():
    assert publicado_de("Jueves, 06 Agosto 2026 08:34") == SELLO


def test_sin_fecha_no_se_inventa():
    assert publicado_de("Parte de rutas") is None


def test_ruta_normalizada():
    assert ruta_de("RP 159: calle 6") == "RP159"
    assert ruta_de("R.P. Nº 12 – tramo") == "RP12"
    assert ruta_de("Camino Sierra de Elizondo") is None


def test_varias_rutas_en_un_solo_li_no_se_pierden():
    # El bug real: la primera versión devolvía 1 entrada de las 3.
    entradas = bloques(VIEJO)
    assert [ruta_de(e["texto"]) for e in entradas] == ["RP529", "RP510", "RP503"]
    assert all(e["departamento"] == "Valle Fértil" for e in entradas)


def test_estado_general_es_resumen_y_no_genera_observacion():
    # "Estado general: ... con sectores intransitables" resume lo de abajo:
    # emitirlo contaría el mismo hecho dos veces.
    assert all("Estado general" not in e["texto"] for e in bloques(VIEJO))


def test_el_resto_de_las_rutas_no_genera_observaciones():
    cuerpo = "<p>El resto de las rutas provinciales se encuentran transitables con precaución.</p>"
    assert bloques(cuerpo) == []


def test_el_desvio_se_pega_al_corte_y_no_es_un_hecho_nuevo():
    entradas = bloques(NUEVO)
    assert len(entradas) == 1
    assert entradas[0]["desvio"].startswith("Desvío:")
    obs = FuenteVialidadSanJuan._observacion(entradas[0], SELLO)
    assert "Chacabuco" in obs.descripcion_original


def test_intransitable_es_corte_total_y_alta():
    assert tipo_y_severidad("RP 159. Intransitable por hundimiento de losa.") == (
        TipoEvento.CORTE_TOTAL, Severidad.ALTA)


def test_corte_parcial_gana_sobre_el_transitable_que_lo_sigue():
    # El parte escribe "Corte parcial. Transitable con precaución por obra":
    # quedarse con el segundo perdería el corte.
    tipo, sev = tipo_y_severidad("RP 113. Corte parcial. Transitable con precaución por repavimentación.")
    assert (tipo, sev) == (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA)


def test_sin_estado_reconocible_no_se_asume_transitable():
    assert tipo_y_severidad("RP 40 pasa por la localidad.") is None
    entrada = {"departamento": "Iglesia", "texto": "RP 40 pasa por la localidad.", "desvio": None}
    assert FuenteVialidadSanJuan._observacion(entrada, SELLO) is None


def test_camino_sin_numero_de_ruta_se_descarta_en_vez_de_atarse_a_otra():
    entrada = {"departamento": "Valle Fértil",
               "texto": "Camino Sierra de Elizondo: INTRANSITABLE. Equipos trabajando.",
               "desvio": None}
    assert FuenteVialidadSanJuan._observacion(entrada, SELLO) is None


def test_no_se_inventan_kilometros():
    obs = FuenteVialidadSanJuan._observacion(bloques(NUEVO)[0], SELLO)
    assert obs.km_desde is None and obs.km_hasta is None
    assert obs.localidad == "Pocito"
    assert obs.provincia == "San Juan"
