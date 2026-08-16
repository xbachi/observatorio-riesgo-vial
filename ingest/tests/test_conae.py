"""Tests de la fuente `conae` (condicion antecedente del suelo).

Todo lo que se testea aca es PURO: decodificacion de valores de pixel y
resolucion de capas contra un GetCapabilities de juguete. No hay red ni base.

Lo que se testea no es "que el codigo corra": es que NO se confunda un
CENTINELA con una MEDICION, que es la unica forma real de romper esta fuente.
Un raster servido como imagen no falla cuando te miente: te devuelve un 0
perfectamente plausible.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from sources.conae import valores
from sources.conae.capas import elegir, parsear_capacidades
from sources.conae.fuente import FuenteConae
from core.runner import DocumentoCrudo


# --------------------------------------------------------------------------
# Centinelas vs. mediciones
# --------------------------------------------------------------------------


def test_nodata_float_no_pasa_como_dato():
    """-3.4e38 es el nodata de los rasters float, no una medicion."""
    assert valores.api_mm(-3.3999999521443642e38) is None
    assert valores.api_percentil(-3.3999999521443642e38) is None
    assert valores.cn_dinamico(-3.3999999521443642e38) is None
    assert valores.agua(-3.3999999521443642e38) == (None, None)
    assert valores.humedad_suelo_pct(-3.3999999521443642e38) is None


def test_cn_sin_datos_es_negativo():
    """El SLD del Numero de Curva declara `-1 = Sin Datos`."""
    assert valores.cn_dinamico(-1) is None
    assert valores.cn_dinamico(75.0) == 75.0


def test_humedad_cero_es_nodata_y_no_suelo_seco():
    """El 0 del producto SAOCOM es "dato no valido", NO 0 % de humedad.

    Es la trampa cara de esta fuente: el 0 es lo que devuelve la mayor parte de
    la region pampeana en un dia cualquiera, y leerlo como una medicion
    convertiria un agujero del producto en el suelo mas seco del pais, que es
    exactamente la conclusion opuesta a la correcta.
    """
    assert valores.humedad_suelo_pct(0) is None
    assert valores.humedad_percentil(0) == (None, None)
    # 255 es "miscelanea": cuerpos de agua y ciudades, donde no se calcula.
    assert valores.humedad_suelo_pct(255) is None
    assert valores.humedad_percentil(255) == (None, None)
    # Y un valor legitimo si pasa.
    assert valores.humedad_suelo_pct(28) == 28.0


def test_api_negativo_no_existe():
    assert valores.api_mm(-5) is None
    assert valores.api_mm(10.39) == pytest.approx(10.39)


def test_percentil_fuera_de_escala_se_descarta():
    assert valores.api_percentil(101) is None
    assert valores.api_percentil(-0.5) is None
    assert valores.api_percentil(57.87) == pytest.approx(57.87)


# --------------------------------------------------------------------------
# Agua en superficie: la codificacion desplazada
# --------------------------------------------------------------------------


def test_agua_codigos_bajos_no_son_porcentajes():
    """0/1/2 son codigos, no fracciones. La fraccion vive en 100..200."""
    assert valores.agua(0) == ("sin_dato", None)
    assert valores.agua(1) == ("nubes", None)
    assert valores.agua(2) == ("agua_permanente", None)


def test_agua_fraccion_se_desplaza_cien():
    assert valores.agua(100) == ("fraccion", 0.0)
    assert valores.agua(140) == ("fraccion", 40.0)
    assert valores.agua(200) == ("fraccion", 100.0)


def test_agua_valor_intermedio_no_se_inventa():
    """Un 50 no es ni codigo ni fraccion: no se traduce a nada."""
    assert valores.agua(50) == (None, None)


def test_nubes_no_son_ausencia_de_agua():
    """`nubes` tiene que quedar distinguible de `sin_agua` para el motor.

    En un temporal es cuando mas nublado esta: si `nubes` se colapsara con "no
    hay agua", la capa diria "todo tranquilo" justo durante la inundacion.
    """
    clase, pct = valores.agua(1)
    assert clase == "nubes"
    assert pct is None


# --------------------------------------------------------------------------
# Clases oficiales de humedad
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "percentil, clase",
    [
        (1, "extremadamente_seco"),
        (2, "extremadamente_seco"),
        (3, "seco"),
        (16, "seco"),
        (17, "normal"),
        (83, "normal"),
        (84, "humedo"),
        (98, "humedo"),
        (99, "extremadamente_humedo"),
        (100, "extremadamente_humedo"),
    ],
)
def test_clases_humedad_son_las_de_la_conae(percentil, clase):
    """Cortes del SLD `estilo_DSS_PSM` / Tabla 1 del manual del producto."""
    assert valores.humedad_percentil(percentil) == (percentil, clase)


# --------------------------------------------------------------------------
# Resolucion de capas: el sufijo NO es la fecha
# --------------------------------------------------------------------------

CAPACIDADES_JUGUETE = """<?xml version="1.0"?>
<WMS_Capabilities xmlns="http://www.opengis.net/wms" version="1.3.0">
 <Capability><Layer>
  <Layer queryable="1"><Name>MHS_GPMIMERG_APIDIARIO_1</Name><Title>API Diario 2026-08-15</Title></Layer>
  <Layer queryable="1"><Name>MHS_GPMIMERG_APIDIARIO_2</Name><Title>API Diario 2026-08-14</Title></Layer>
  <Layer queryable="1"><Name>MHS_GPMIMERG_CNDINAMICO_1</Name><Title>Numero de Curva dinamico 2025-05-25</Title></Layer>
  <Layer queryable="1"><Name>MHS_GPMIMERG_CNDINAMICO_2</Name><Title>Numero de Curva dinamico 2026-08-15</Title></Layer>
  <Layer queryable="1"><Name>MHS_GPMIMERG_PCNTLAPI_1</Name><Title>Percentiles del API Semanal 2026-08-09 al 2026-08-15</Title></Layer>
  <Layer><Name>grupo_sin_fecha</Name><Title>Estatus Hidrico</Title></Layer>
 </Layer></Capability>
</WMS_Capabilities>"""


def test_capa_se_elige_por_fecha_y_no_por_sufijo():
    """El caso real del 2026-08-16: el `_1` del CN apuntaba a quince meses atras.

    Cualquier codigo que asumiera "el _1 es el mas nuevo" habria guardado un
    mapa de 2025-05-25 creyendo que era de ayer, y no habria fallado: habria
    guardado un numero plausible.
    """
    capas = parsear_capacidades(CAPACIDADES_JUGUETE)
    cn = elegir(capas, r"^MHS_GPMIMERG_CNDINAMICO_\d+$")
    assert cn.nombre == "MHS_GPMIMERG_CNDINAMICO_2"
    assert cn.fecha == date(2026, 8, 15)


def test_capa_sin_fecha_en_el_titulo_se_ignora():
    capas = parsear_capacidades(CAPACIDADES_JUGUETE)
    assert all(c.nombre != "grupo_sin_fecha" for c in capas)


def test_capa_semanal_conserva_el_rango():
    capas = parsear_capacidades(CAPACIDADES_JUGUETE)
    pct = elegir(capas, r"^MHS_GPMIMERG_PCNTLAPI_\d+$")
    assert (pct.desde, pct.hasta) == (date(2026, 8, 9), date(2026, 8, 15))


def test_elegir_por_fecha_exacta_no_sustituye_otro_dia():
    """Si no hay capa para ese dia se devuelve None, no la del dia de al lado."""
    capas = parsear_capacidades(CAPACIDADES_JUGUETE)
    assert elegir(capas, r"^MHS_GPMIMERG_APIDIARIO_\d+$", date(2026, 8, 15)) is not None
    assert elegir(capas, r"^MHS_GPMIMERG_APIDIARIO_\d+$", date(2026, 1, 1)) is None


# --------------------------------------------------------------------------
# filas(): del crudo a la fila
# --------------------------------------------------------------------------


def _documento(hidrico, suelo):
    cuerpo = {
        "fecha": "2026-08-15",
        "fecha_suelo": "2026-08-14",
        "percentil_desde": "2026-08-09",
        "percentil_hasta": "2026-08-15",
        "capas": {"api": "MHS_GPMIMERG_APIDIARIO_1"},
        "lote": 1,
        "lotes": 1,
        "medidas": [
            {"celda_id": 7, "lat": -32.95, "lon": -60.65, "hidrico": hidrico, "suelo": suelo}
        ],
    }
    return DocumentoCrudo(
        url="x", contenido_texto=json.dumps(cuerpo), content_type="application/json"
    )


def test_filas_decodifica_una_celda_completa():
    doc = _documento([10.39, 57.87, 74.0, 140], [28, 30, 90, 91])
    (fila,) = FuenteConae.filas(doc)
    (celda, lat, lon, fecha, api, pct, desde, hasta, cn, agua_pct, agua_clase,
     hum, hum_pct, hum_clase, hum_fecha, krigeada, _capas) = fila
    assert (celda, lat, lon) == (7, -32.95, -60.65)
    assert fecha == date(2026, 8, 15)
    assert api == pytest.approx(10.39)
    assert pct == pytest.approx(57.87)
    assert (desde, hasta) == (date(2026, 8, 9), date(2026, 8, 15))
    assert cn == 74.0
    assert (agua_clase, agua_pct) == ("fraccion", 40.0)
    # 90 cae en "humedo" (84-98) y NO en "extremadamente humedo" (99-100).
    assert (hum, hum_pct, hum_clase) == (28.0, 90, "humedo")
    assert hum_fecha == date(2026, 8, 14)
    assert krigeada is False


def test_filas_cae_al_krigeado_solo_si_el_crudo_no_trae_dato():
    """El krigeado es interpolacion: se usa de respaldo y queda marcado."""
    doc = _documento([1.0, 50.0, None, 0], [0, 33, 0, 40])
    (fila,) = FuenteConae.filas(doc)
    assert fila[11] == 33.0          # humedad_suelo_pct, del krigeado
    assert fila[12] == 40            # humedad_percentil, del krigeado
    assert fila[15] is True          # humedad_krigeada


def test_filas_sin_cobertura_de_suelo_deja_todo_en_null():
    """Fuera de la region pampeana no se consulta y no se inventa nada."""
    doc = _documento([5.0, 20.0, None, 1], [None, None, None, None])
    (fila,) = FuenteConae.filas(doc)
    assert fila[11] is None   # humedad_suelo_pct
    assert fila[12] is None   # humedad_percentil
    assert fila[13] is None   # humedad_clase
    assert fila[14] is None   # humedad_fecha: sin dato no hay fecha que declarar
    assert fila[15] is None   # humedad_krigeada
    assert fila[10] == "nubes"


def test_filas_es_reproducible():
    """Reprocesar el mismo crudo tiene que dar exactamente las mismas filas."""
    doc = _documento([10.39, 57.87, 74.0, 140], [28, 30, 90, 91])
    assert FuenteConae.filas(doc) == FuenteConae.filas(doc)


def test_conae_no_genera_observaciones():
    """Es medicion, no hecho reportado: no entra a observations ni a events."""
    doc = _documento([10.39, 57.87, 74.0, 140], [28, 30, 90, 91])
    assert FuenteConae().extraer(doc) == []


# --------------------------------------------------------------------------
# El apareo por nombre de propiedad: EL bug que costo una carga entera
# --------------------------------------------------------------------------
# GetFeatureInfo omite EN SILENCIO las capas cuyo bbox no cubre el punto:
# devuelve una lista mas corta, sin hueco ni aviso. Apareando por posicion,
# el valor del agua se leia como numero de curva y todo se corria un lugar.
# Medido en la primera carga real: 493 de 500 celdas con `api_mm` en NULL.

from sources.conae.fuente import aparear_por_propiedad

FAMILIAS_H = ["api", "percentil", "cn", "agua"]


def test_respuesta_completa_aparea_por_nombre():
    respuesta = [("APIDIARIO", 10.39), ("PCNTLAPI", 57.87), ("CNDinamico", 74.0), ("FLD", 1)]
    assert aparear_por_propiedad(respuesta, FAMILIAS_H) == [10.39, 57.87, 74.0, 1]


def test_capa_omitida_no_corre_los_valores():
    """El caso real de Rio Gallegos: sin CN, la lista viene con 3 features.

    El API y el percentil tienen que conservarse, el CN quedar None y el agua
    caer en SU lugar -- no en el del CN.
    """
    respuesta = [("APIDIARIO", 5.49), ("PCNTLAPI", 17.51), ("FLD", 0)]
    assert aparear_por_propiedad(respuesta, FAMILIAS_H) == [5.49, 17.51, None, 0]


def test_capa_omitida_en_el_medio_y_al_final():
    """Sur de -50: sin CN y sin agua. Solo API y percentil."""
    respuesta = [("APIDIARIO", 0.83), ("PCNTLAPI", 0.04)]
    assert aparear_por_propiedad(respuesta, FAMILIAS_H) == [0.83, 0.04, None, None]


def test_respuesta_vacia_da_todo_none():
    assert aparear_por_propiedad([], FAMILIAS_H) == [None, None, None, None]


def test_orden_de_respuesta_distinto_al_pedido_no_importa():
    """El apareo es por nombre: si el server reordenara, no cambia nada."""
    respuesta = [("FLD", 1), ("APIDIARIO", 10.0), ("CNDinamico", 70.0), ("PCNTLAPI", 50.0)]
    assert aparear_por_propiedad(respuesta, FAMILIAS_H) == [10.0, 50.0, 70.0, 1]


def test_suelo_crudo_y_krigeado_comparten_nombre_y_no_se_cruzan():
    """Las cuatro capas de suelo devuelven solo dos nombres, repetidos.

    Se reparten en el orden pedido: primera aparicion al crudo, segunda al
    krigeado. Es seguro solo porque comparten bbox exacto.
    """
    respuesta = [
        ("HUMEDAD_DE_SUELO", 28),
        ("HUMEDAD_DE_SUELO", 30),
        ("PERCENTIL_HUMEDAD_DE_SUELO", 90),
        ("PERCENTIL_HUMEDAD_DE_SUELO", 91),
    ]
    assert aparear_por_propiedad(respuesta, ["msm", "msm_kr", "psm", "psm_kr"]) == [28, 30, 90, 91]


def test_suelo_fuera_de_bbox_da_todo_none():
    assert aparear_por_propiedad([], ["msm", "msm_kr", "psm", "psm_kr"]) == [None] * 4


def test_camino_real_de_carga_no_corre_valores_con_capa_omitida(monkeypatch):
    """El bug de verdad, por el camino de verdad: `_recorrer` -> documento.

    Se simula el GeoServer devolviendo la lista CORTA (sin CN) para una celda
    patagonica y la completa para una pampeana, y se verifica que el crudo que
    queda en el documento tiene cada valor en SU posicion. Contra el codigo
    viejo (apareo posicional) la celda patagonica quedaba con `hidrico` todo
    None -- que es lo que produjo 493 de 500 celdas sin API.
    """
    from datetime import date as _date
    from sources.conae import fuente as F
    from sources.conae.capas import Capa

    def falso_consultar(cliente, url, capas, lat, lon):
        if url == F.WMS_HUMEDAD:
            return []  # fuera de la pampa no se consulta; si se consultara, vacio
        if lat < -50:  # sur: sin CN, sin agua -> lista de 2
            return [("APIDIARIO", 5.49), ("PCNTLAPI", 17.51)]
        return [("APIDIARIO", 10.39), ("PCNTLAPI", 57.87), ("CNDinamico", 74.0), ("FLD", 1)]

    monkeypatch.setattr(F, "consultar_punto", falso_consultar)
    monkeypatch.setattr(F, "SEGUNDOS_POR_CONSULTA", 0.0)

    d = _date(2026, 8, 15)
    capa = lambda n: Capa(nombre=n, titulo=n, desde=d, hasta=d)
    plan = {
        "fecha": d, "percentil_desde": d, "percentil_hasta": d, "fecha_suelo": None,
        "hidricas": [capa("API_1"), capa("PCT_1"), capa("CN_2"), capa("FLD_1")],
        "suelo": [None, None, None, None],
    }
    celdas = [
        {"id": 1, "lat": -51.62, "lon": -69.22},   # Rio Gallegos: sin CN
        {"id": 2, "lat": -32.95, "lon": -60.65},   # Rosario: completa
    ]
    docs = list(F.FuenteConae()._recorrer(cliente=None, celdas=celdas, plan=plan))
    assert len(docs) == 1
    medidas = json.loads(docs[0].contenido_texto)["medidas"]
    por_celda = {m["celda_id"]: m["hidrico"] for m in medidas}
    assert por_celda[1] == [5.49, 17.51, None, None]      # nada se corrio
    assert por_celda[2] == [10.39, 57.87, 74.0, 1]

    # Y del crudo a la fila: el API de la celda patagonica sobrevive.
    filas = F.FuenteConae.filas(docs[0])
    fila_sur = next(f for f in filas if f[0] == 1)
    assert fila_sur[4] == pytest.approx(5.49)   # api_mm
    assert fila_sur[8] is None                  # cn_dinamico
    assert fila_sur[10] is None                 # agua_clase (omitida, no 'sin_dato')
