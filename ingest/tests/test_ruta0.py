"""Tests de la fuente `ruta0`.

Son tests puros: no tocan la red. El HTML de ejemplo esta armado con la forma
real de la pagina (relevada el 2026-08-16), recortada a lo que la fuente lee.

El grueso de los tests no prueba que la fuente ande: prueba que **se rompa**.
`ruta0` es un sitio privado sin contrato cuyo color de polilinea es el tipo de
evento, asi que la falla peligrosa no es que deje de traer datos sino que traiga
datos mal tipados sin que nadie se entere. Ver `sources/ruta0/contrato.py`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from core.modelos import NaturalezaVentana, Severidad, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.ruta0.contrato import (
    EsquemaRuta0Cambiado,
    cargar_config,
    decodificar_polilinea,
    exigir_json,
    fecha_relativa,
    leer_leyenda,
    parsear_alertas_dnv,
    parsear_capas,
    provincia_de_url,
    verificar_capas,
    verificar_geometrias,
    verificar_leyenda,
    verificar_pasos,
    wkt_de_polilinea,
)
from sources.ruta0.fuente import CONFIANZA, FuenteRuta0, ruta_publicada

# --------------------------------------------------------------------------
# Fixtures de HTML/JSON con la forma real del sitio
# --------------------------------------------------------------------------

LEYENDA = (
    '<div class="map-legend-bar">'
    '<span class="leg-title">Estado de la ruta</span>'
    '<span class="leg-row"><span class="leg-swatch" style="background:#16a34a"></span>'
    "<span>Transitable</span></span>"
    '<span class="leg-row"><span class="leg-swatch" style="background:#d97706"></span>'
    "<span>Con precaución</span></span>"
    '<span class="leg-row"><span class="leg-swatch" style="background:#dc2626"></span>'
    "<span>Difícil / cortado</span></span>"
    '<span class="leg-row"><span class="leg-swatch" style="background:#94a3b8"></span>'
    "<span>Sin datos recientes</span></span>"
    "</div>"
)


def _capa(cid, color, ruta="RN 9", url="/estado-de-rutas/rn-9/tucuman/a--b.htm",
          desde="San Miguel de Tucumán", hasta="Tafí Viejo", src="Reporte de viajero",
          fecha="hace 5 dias"):
    return (
        f"capas[{cid}]={{dLat:-26.81759,dLon:-65.20757,hLat:-26.74858,hLon:-65.21841,"
        f"desde:'{desde}',hasta:'{hasta}',ruta:'{ruta}',color:'{color}',weight:8,"
        f"opacity:0.95,estadoSrc:'{src}',fechaRel:'{fecha}',conInfo:true,idd:1,"
        f"url:'{url}'}};"
    )


def html_de_prueba(capas: list[str], leyenda: str = LEYENDA) -> str:
    return f"<html><body>{leyenda}<script>var capas={{}};{''.join(capas)}</script></body></html>"


# 60 capas para pasar el piso de `minimos.capas` (50), con los cuatro colores.
CAPAS_OK = (
    [_capa(1, "#dc2626", ruta="RN 150", url="/estado-de-rutas/rn-150/san-juan/a--b.htm")]
    + [_capa(2, "#ea580c", ruta="RN 7", url="/estado-de-rutas/rn-7/mendoza/a--b.htm")]
    + [_capa(3, "#d97706", ruta="RP 6", url="/estado-de-rutas/rp-6/neuquen/a--b.htm")]
    + [_capa(4, "#dc2626", ruta=".", url="/estado-de-rutas/")]
    + [_capa(5, "#dc2626", ruta="115", url="/estado-de-rutas/ruta-115/talca--maule.htm")]
    + [_capa(100 + i, "#16a34a") for i in range(60)]
)
HTML_OK = html_de_prueba(CAPAS_OK)

PASOS_OK = [
    {
        "id": 29, "nom": "Gualeguaychú", "seo": "gualeguaychu", "lat": -33.0,
        "lon": -58.5, "estado": "ABIERTO", "color": "green", "horario": "24",
        "clima": "", "climaic": "", "temp": "", "viento": "", "obs": "RN 136",
    }
] * 12


# --------------------------------------------------------------------------
# Parseo
# --------------------------------------------------------------------------


def test_capas_se_parsean_con_sus_tipos():
    capas = parsear_capas(HTML_OK)
    assert len(capas) == 65
    uno = capas["1"]
    assert uno["ruta"] == "RN 150"
    assert uno["color"] == "#dc2626"
    assert uno["dLat"] == pytest.approx(-26.81759)
    assert uno["conInfo"] is True
    # Las entidades HTML se resuelven: el dedup compara texto, no markup.
    assert capas["100"]["desde"] == "San Miguel de Tucumán"


def test_la_leyenda_publicada_se_lee():
    assert leer_leyenda(HTML_OK)["#dc2626"] == "Difícil / cortado"


def test_provincia_sale_de_la_url_y_no_se_inventa():
    cfg = cargar_config()
    assert provincia_de_url("/estado-de-rutas/rn-9/tucuman/a--b.htm", cfg) == "Tucumán"
    # Grafia exacta: es la llave con la que fusiona contra `vialidad_nacional`.
    assert provincia_de_url("/estado-de-rutas/rn-23/rio-negro/a--b.htm", cfg) == "Río Negro"
    # Los tramos chilenos traen el numero de ruta donde va la provincia.
    assert provincia_de_url("/estado-de-rutas/ruta-115/talca--maule.htm", cfg) is None
    assert provincia_de_url("/estado-de-rutas/", cfg) is None
    assert provincia_de_url(None, cfg) is None


def test_ruta_sin_identidad_queda_en_null():
    # '.' normalizado matchearia con cualquier otro '.', fusionando tramos
    # sin relacion: mejor sin ruta.
    assert ruta_publicada(".") is None
    assert ruta_publicada("RN 9") == "RN9"
    assert ruta_publicada("RP 23") == "RP23"
    assert ruta_publicada("Gral. Paz") == "GRAL.PAZ"


def test_polilinea_se_decodifica_a_wkt():
    # Ejemplo canonico de Google (precision 5).
    puntos = decodificar_polilinea("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert puntos == [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    wkt = wkt_de_polilinea("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert wkt.startswith("LINESTRING(-120.200000 38.500000,")
    # Un solo punto no es una traza.
    assert wkt_de_polilinea("_p~iF~ps|U") is None
    assert wkt_de_polilinea("") is None


def test_fecha_relativa_se_decodifica_y_es_estable_dentro_de_la_hora():
    ahora = datetime(2026, 8, 16, 3, 40, 12, tzinfo=timezone.utc)
    assert fecha_relativa("hace 5 dias", ahora) == datetime(2026, 8, 11, 3, tzinfo=timezone.utc)
    assert fecha_relativa("ayer", ahora) == datetime(2026, 8, 15, 3, tzinfo=timezone.utc)
    assert fecha_relativa("hace 1 hora", ahora) == datetime(2026, 8, 16, 2, tzinfo=timezone.utc)
    # Dos corridas dentro de la misma hora dan lo mismo: si no, cada corrida
    # movia `publicado_en` y el evento parecia actualizarse solo.
    otro = datetime(2026, 8, 16, 3, 59, 59, tzinfo=timezone.utc)
    assert fecha_relativa("hace 3 horas", ahora) == fecha_relativa("hace 3 horas", otro)
    # Lo que no se entiende no se inventa.
    assert fecha_relativa("el martes pasado", ahora) is None
    assert fecha_relativa(None, ahora) is None


def test_alertas_de_vialidad_se_parsean_para_contraste():
    html = (
        '<div>Alertas Vialidad Nacional<span>13 tramos</span>'
        '<div><span style="flex-shrink:0">CORTE TOTAL</span><span>RN&nbsp;150</span>'
        "<span>San Juan</span><span>hace 19 horas</span>"
        "<div><span>Las Flores › Arrequintin</span><span>· 37,00 km</span></div></div>"
        "</div><footer></footer>"
    )
    filas = parsear_alertas_dnv(html)
    assert len(filas) == 1
    assert filas[0]["estado"] == "CORTE TOTAL"
    assert filas[0]["ruta"] == "RN 150"
    assert filas[0]["provincia"] == "San Juan"
    assert "Las Flores" in filas[0]["detalle"]


# --------------------------------------------------------------------------
# Monitor de esquema: todo esto TIENE que romper la corrida
# --------------------------------------------------------------------------


def test_campo_renombrado_falla_ruidosamente():
    """El caso que motiva el monitor: el sitio le cambia el nombre a un campo."""
    html = HTML_OK.replace("estadoSrc:", "origenDato:")
    capas = parsear_capas(html)
    with pytest.raises(EsquemaRuta0Cambiado, match="estadoSrc"):
        verificar_capas(capas)


def test_color_desconocido_falla_en_vez_de_caer_en_otro():
    html = html_de_prueba(CAPAS_OK + [_capa(999, "#7c3aed")])
    with pytest.raises(EsquemaRuta0Cambiado, match="colores desconocidos"):
        verificar_capas(parsear_capas(html))


def test_cambio_de_semantica_de_un_color_falla():
    """El chequeo mas importante: la forma queda igual y el sentido cambia."""
    leyenda = LEYENDA.replace("Difícil / cortado", "Obra programada")
    with pytest.raises(EsquemaRuta0Cambiado, match="significado"):
        verificar_leyenda(html_de_prueba(CAPAS_OK, leyenda))


def test_sin_leyenda_no_se_puede_verificar_y_falla():
    with pytest.raises(EsquemaRuta0Cambiado, match="leyenda"):
        verificar_leyenda(html_de_prueba(CAPAS_OK, leyenda=""))


def test_pagina_sin_capas_falla():
    with pytest.raises(EsquemaRuta0Cambiado, match="al menos"):
        verificar_capas(parsear_capas("<html><body>nada</body></html>"))


def test_endpoint_que_devuelve_html_con_200_falla():
    """La trampa que el proyecto ya se comio una vez."""
    with pytest.raises(EsquemaRuta0Cambiado, match="HTML en vez de JSON"):
        exigir_json("<!DOCTYPE html><html>404</html>", "application/json", "near_geo")


def test_json_ilegible_falla():
    with pytest.raises(EsquemaRuta0Cambiado, match="ilegible"):
        exigir_json("{roto", "application/json", "near_geo")


def test_near_geo_sin_trazas_falla():
    """Si deja de haber geometria la fuente pierde su razon de ser."""
    with pytest.raises(EsquemaRuta0Cambiado, match="near_geo"):
        verificar_geometrias(["1", "2", "3", "4"], {"1": "abc"})
    with pytest.raises(EsquemaRuta0Cambiado, match="objeto"):
        verificar_geometrias(["1"], [])


def test_pasos_con_forma_nueva_falla():
    with pytest.raises(EsquemaRuta0Cambiado, match="al menos"):
        verificar_pasos(PASOS_OK[:3])
    sin_estado = [{k: v for k, v in p.items() if k != "estado"} for p in PASOS_OK]
    with pytest.raises(EsquemaRuta0Cambiado, match="estado"):
        verificar_pasos(sin_estado)


# --------------------------------------------------------------------------
# Extraccion
# --------------------------------------------------------------------------


def _documento(capas: dict, geometria: dict | None = None) -> DocumentoCrudo:
    return DocumentoCrudo(
        url="https://www.ruta0.com/estado-de-rutas/",
        contenido_texto=json.dumps(
            {
                "capas": capas,
                "geometria": geometria or {},
                "pasos": PASOS_OK,
                "alertas_vialidad_nacional": [{"estado": "CORTE TOTAL", "ruta": "RN 150"}],
            },
            ensure_ascii=False,
        ),
        content_type="application/json",
    )


def _capas_con_novedad() -> dict:
    todas = parsear_capas(HTML_OK)
    cfg = cargar_config()
    return {cid: c for cid, c in todas.items() if cfg["colores"][c["color"]]["tipo"]}


def test_extraer_tipa_por_color_e_ignora_los_transitables():
    capas = _capas_con_novedad()
    # 3 rojos + 1 naranja + 1 ambar; los 60 verdes no son un hecho reportable.
    assert len(capas) == 5
    obs = FuenteRuta0().extraer(_documento(capas))
    assert len(obs) == 5
    tipos = sorted(str(o.tipo) for o in obs)
    assert tipos == [
        "corte_parcial", "corte_total", "corte_total", "corte_total", "otro",
    ]


def test_extraer_no_inventa_kilometros_ni_sentido():
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert all(o.km_desde is None and o.km_hasta is None for o in obs)
    assert all(o.probabilidad_ocurrencia is None for o in obs)


def test_la_ventana_es_observada_y_arranca_en_lo_publicado():
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    uno = next(o for o in obs if o.ruta == "RN150")
    assert uno.naturaleza_ventana is NaturalezaVentana.OBSERVADA
    assert uno.publicado_en is not None
    assert uno.ocurrido_desde == uno.publicado_en
    assert uno.ocurrido_hasta is None  # lo cierra `marcar_vencidos`


def test_la_traza_gana_al_punto_y_el_punto_es_el_que_publica_la_fuente():
    capas = _capas_con_novedad()
    geo = {"1": "_p~iF~ps|U_ulLnnqC_mqNvxq`@"}
    obs = FuenteRuta0().extraer(_documento(capas, geo))
    con_traza = next(o for o in obs if o.id_externo.startswith("1:"))
    assert con_traza.geom_wkt.startswith("LINESTRING(")
    assert con_traza.lat is None and con_traza.lon is None
    sin_traza = next(o for o in obs if o.id_externo.startswith("2:"))
    assert sin_traza.geom_wkt is None
    assert sin_traza.lat == pytest.approx(-26.81759)


def test_el_id_externo_lleva_el_tipo_adentro():
    """Si no, un tramo que pasa de parcial a total se cuelga del evento viejo.

    `clave_estable` es `<fuente>:<id_externo>` y `_evento_por_clave_estable` no
    compara tipo (ver `core/dedup.py`).
    """
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert {o.id_externo for o in obs} >= {"1:corte_total", "2:corte_parcial", "3:otro"}


def test_la_confianza_de_extraccion_admite_que_el_color_es_ambiguo():
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert all(o.confianza_extraccion == CONFIANZA for o in obs)
    assert CONFIANZA < 0.9  # `rutas_ra` lee un campo `estado`; aca leemos un color


def test_nunca_emite_severidad_critica():
    """`critica` es de quien puede cerrar la ruta. ruta0 no puede."""
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert all(o.severidad is not Severidad.CRITICA for o in obs)
    assert Severidad.ALTA in {o.severidad for o in obs}
    cfg = cargar_config()
    assert all(
        c["severidad"] != "critica" for c in cfg["colores"].values() if c["tipo"]
    )


def test_la_descripcion_declara_de_donde_salio_el_dato():
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert all("Procedencia declarada por ruta0" in o.descripcion_original for o in obs)


def test_los_pasos_y_las_alertas_de_vialidad_no_generan_observaciones():
    """Se bajan para contrastar, no para sumar una voz sobre lo que ya cubrimos."""
    obs = FuenteRuta0().extraer(_documento(_capas_con_novedad()))
    assert all(str(o.tipo) not in ("frontera_cerrada", "frontera_demora") for o in obs)
    assert len(obs) == 5  # las 12 entradas de pasos y la alerta DNV no aportan ninguna


def test_documento_vacio_no_rompe():
    assert FuenteRuta0().extraer(DocumentoCrudo(contenido_texto=None)) == []


# --------------------------------------------------------------------------
# Encuadre de la fuente
# --------------------------------------------------------------------------


def test_ruta0_esta_registrada():
    assert FUENTES["ruta0"] is FuenteRuta0
    assert FuenteRuta0.itera_corredores is False  # la pagina es nacional


def test_ruta0_no_es_autoridad_vial():
    """El atajo a CRITICAL sin pasar por el modelo es de las autoridades viales.

    `ruta0` es un sitio privado: no tiene la potestad de cerrar una ruta, asi
    que no puede confirmar un cierre por si sola. Este test existe para que
    agregarla ahi sea una decision explicita y no un descuido.
    """
    ruta = Path(__file__).resolve().parents[1] / "config" / "reglas_probabilidad.yaml"
    cfg = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    cierre = cfg.get("cierre_confirmado", {})
    assert "ruta0" not in (cierre.get("autoridades_viales") or [])
    assert "ruta0" not in (cierre.get("autoridades_frontera") or [])


def test_la_categoria_de_confianza_no_es_oficial(cursor):
    cursor.execute("SELECT categoria_confianza::text AS cat FROM sources WHERE clave = 'ruta0'")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("la fuente todavia no esta sembrada en esta base")
    assert fila["cat"] == "medio"
