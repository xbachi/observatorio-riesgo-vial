"""Tests del parseo del TMDA de la DNV (`sources/red_vial/tmda.py`).

Puros: no bajan nada. Lo que protegen son las tres cosas que, si se rompen en
silencio, meten un número inventado en la exposición y por lo tanto en el orden
de todo el tablero:

  1. **El código de ruta.** `'0009'` tiene que dar `RN9` y `'A001'` tiene que
     quedar `A001`. Si se le sacara el cero a los códigos no numéricos dejarían
     de matchear con `mojones_km` y por lo tanto con `red_vial`.
  2. **La coma decimal.** `'20,93'` son 20,93 km. Leerlo como 2093 movería el
     aforo 2.000 km sobre la traza.
  3. **La sección sin aforo.** `''` y `'s/d'` tienen que dar `None` y la fila
     tiene que DESCARTARSE. Un cero ahí se propaga hasta una exposición baja
     sobre un tramo que puede ser troncal.
"""

from __future__ import annotations

import pytest

from sources.red_vial.tmda import (
    limpiar,
    normalizar_ruta_dnv,
    numero,
    parsear_ruta,
    rutas_del_indice,
)

# Recorte real de `html_rutas/0009.html` (2025), con los acentos ya como los
# manda el servidor y una fila sin TMDA agregada al final.
HTML = """
<table><thead><tr>
<th>N&uacute;mero</th><th>Distrito</th><th>L&iacute;mites del Tramo</th>
<th>Inicio</th><th>Fin</th><th>TMDA</th><th>Detalle</th><th>Observaciones</th>
</tr></thead><tbody>
<tr>
<td class="FILA0">1</td>
<td class="FILA1">Buenos Aires</td>
<td class="FILA2">AV.GRAL.PAZ (A001) - INT.R.N.A003 (B/N R.P.4)      </td>
<td class="FILA3">12</td>
<td class="FILA4">20,11</td>
<td class="FILA5">206805</td>
<td class="FILA6"><a href='javascript:cambiarcont("html_tramos/9292.html");'>ver</a></td>
<td class="FILA7">Permanente</td>
</tr>
<tr>
<td class="FILA0">1</td><td class="FILA1">Buenos Aires</td>
<td class="FILA2">A/N EX R.N.202 - INT.R.N.8 (I)</td>
<td class="FILA3">25,88</td><td class="FILA4">32,52</td><td class="FILA5">185400</td>
<td class="FILA6">&nbsp;</td><td class="FILA7">Cobertura</td>
</tr>
<tr>
<td class="FILA0">1</td><td class="FILA1">Buenos Aires</td>
<td class="FILA2">PZA.CONGRESO - CALLE BRASIL (FIN INT.)</td>
<td class="FILA3">0</td><td class="FILA4">4</td><td class="FILA5">&nbsp;</td>
<td class="FILA6">&nbsp;</td><td class="FILA7">Interrumpido</td>
</tr>
<tr>
<td class="FILA0">1</td><td class="FILA1">Buenos Aires</td>
<td class="FILA2">TRAMO SIN AFORO</td>
<td class="FILA3">40</td><td class="FILA4">50</td><td class="FILA5">s/d</td>
<td class="FILA6">&nbsp;</td><td class="FILA7">Cobertura</td>
</tr>
</tbody></table>
"""


def test_el_codigo_de_ruta_numerico_se_vuelve_rn():
    assert normalizar_ruta_dnv("0009") == "RN9"
    assert normalizar_ruta_dnv("0001") == "RN1"
    assert normalizar_ruta_dnv("0150") == "RN150"


def test_los_codigos_no_numericos_de_dnv_quedan_tal_cual():
    """Es lo que hay en `mojones_km` y por lo tanto en `red_vial`."""
    for codigo in ("A001", "1V03", "24CA", "1S40", "APAL", "V143", "A01P"):
        assert normalizar_ruta_dnv(codigo) == codigo


def test_ruta_vacia_devuelve_none():
    assert normalizar_ruta_dnv(None) is None
    assert normalizar_ruta_dnv("   ") is None


def test_la_coma_es_decimal():
    assert numero("20,93") == pytest.approx(20.93)
    assert numero("0") == 0.0
    assert numero("242258") == 242258.0


def test_sin_aforo_es_none_y_no_cero():
    """`s/d` y vacío NO son cero: son 'la DNV no midió acá'."""
    for texto in ("", "   ", "s/d", "S/D", "-", None):
        assert numero(texto) is None


def test_texto_no_numerico_devuelve_none_en_vez_de_adivinar():
    assert numero("mucho") is None
    assert numero("1.234,5x") is None


def test_limpiar_saca_tags_y_entidades():
    assert limpiar("<td>L&iacute;mites del Tramo   </td>") == "Límites del Tramo"
    assert limpiar("&nbsp;") == ""


def test_rutas_del_indice():
    html = """<a href="html_rutas/0009.html">9</a> <a href='html_rutas/A001.html'>A1</a>"""
    assert rutas_del_indice(html) == ["0009", "A001"]


def test_parsear_ruta_descarta_las_filas_sin_tmda():
    filas = parsear_ruta(HTML, 2025, "0009")
    assert len(filas) == 2, "las dos filas sin aforo tienen que quedar afuera"
    assert all(f["ruta"] == "RN9" for f in filas)
    assert all(f["tmda"] > 0 for f in filas)


def test_parsear_ruta_lee_los_km_con_coma():
    primera = parsear_ruta(HTML, 2025, "0009")[0]
    assert primera["km_desde"] == pytest.approx(12.0)
    assert primera["km_hasta"] == pytest.approx(20.11)
    assert primera["tmda"] == 206805
    assert primera["provincia"] == "Buenos Aires"
    assert primera["seccion"].startswith("AV.GRAL.PAZ")
    assert primera["detalle"]["id_tramo_selce"] == "9292"
    assert primera["detalle"]["observaciones"] == "Permanente"


def test_parsear_ruta_sin_link_de_detalle_no_rompe():
    segunda = parsear_ruta(HTML, 2025, "0009")[1]
    assert segunda["detalle"]["id_tramo_selce"] is None
    assert segunda["tmda"] == 185400


def test_html_vacio_no_rompe():
    assert parsear_ruta("", 2025, "0009") == []
    assert parsear_ruta("<html></html>", 2025, "0009") == []
