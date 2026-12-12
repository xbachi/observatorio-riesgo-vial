"""Tests de las dos fuentes del portal GIS del Ministerio de Seguridad.

Son tests puros: no tocan la red ni la base. Los GeoJSON de ejemplo estan
armados a partir del esquema real de las capas (relevado el 2026-08-15).
"""

from __future__ import annotations

import json

from core.modelos import Severidad, Sentido, TipoEvento
from core.runner import DocumentoCrudo
from sources.rutas_ra.fuente import FuenteRutasRA, mapear_estado
from sources.smn.fuente import (
    FuenteSmnAlertas,
    clave_de_ventana,
    tipo_de_alerta,
    ventana_del_dia,
)

# --------------------------------------------------------------------------
# rutas_ra
# --------------------------------------------------------------------------

OBS_RN3 = (
    "Restricción de peso para la circulación sobre el puente ubicado en el "
    "kilómetro 692 de la Ruta Nacional 3.  SENTIDO DESCENDENTE (sobre el puente "
    "de hormigón existente): Peso máximo de 40 Tn."
)

RUTAS_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {
                "fid": 1584, "objectid": 1521, "tipo": "Ruta Nacional",
                "nro": 3, "nrotext": "3", "estado": "corte parcial",
                "observaciones": OBS_RN3, "last_edited_date": 1785869294280,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": [[-62.31, -38.72], [-62.30, -38.71]],
            },
        },
        {
            "type": "Feature",
            "properties": {
                "fid": 2297, "objectid": 2297, "tipo": "Ruta Nacional",
                "nro": 40, "nrotext": "40", "estado": "Intransitable",
                "observaciones": "RN- 40 EL SOSNEADO-PAREDITAS Intransitable",
                "last_edited_date": 1786370847051,
            },
            "geometry": {
                "type": "MultiLineString",
                "coordinates": [[[-69.1, -34.9], [-69.2, -35.0]]],
            },
        },
        {
            "type": "Feature",
            "properties": {
                "fid": 27, "objectid": 27, "tipo": "Ruta Nacional",
                "nro": 40, "nrotext": "40", "estado": "Transitable con precaución",
                "observaciones": "Acumulacion de nieve y baja visibilidad.",
                "last_edited_date": 1786372221860,
            },
            "geometry": {"type": "LineString", "coordinates": [[-71.0, -49.0], [-71.1, -49.1]]},
        },
    ],
}


def _observaciones_rutas():
    doc = DocumentoCrudo(contenido_texto=json.dumps(RUTAS_GEOJSON))
    return FuenteRutasRA(cliente=object()).extraer(doc)


def test_estado_es_case_insensitive_y_sin_acentos():
    assert mapear_estado("corte parcial", "") == (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA)
    assert mapear_estado("CORTE PARCIAL", "") == (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA)
    assert mapear_estado("Transitable con precaución", "") == (TipoEvento.OTRO, Severidad.BAJA)
    assert mapear_estado("transitable con precaucion", "") == (TipoEvento.OTRO, Severidad.BAJA)


def test_intransitable_es_corte_total():
    """No estaba en el diseño previo pero la capa real lo usa."""
    assert mapear_estado("Intransitable", "") == (TipoEvento.CORTE_TOTAL, Severidad.ALTA)


def test_estado_desconocido_no_se_descarta():
    tipo, severidad = mapear_estado("Ruta anegada por marcianos", "")
    assert tipo == TipoEvento.OTRO and severidad == Severidad.BAJA


def test_transitable_con_precaucion_toma_el_tipo_del_texto():
    tipo, severidad = mapear_estado("Transitable con precaución", "acumulacion de nieve")
    assert tipo == TipoEvento.NIEVE_HIELO
    assert severidad == Severidad.BAJA  # la severidad la fija el estado, no el texto


def test_extraer_una_observacion_por_tramo():
    assert len(_observaciones_rutas()) == 3


def test_geometria_es_linea_no_punto():
    for obs in _observaciones_rutas():
        assert obs.geom_wkt.startswith(("LINESTRING", "MULTILINESTRING"))
        assert obs.lat is None and obs.lon is None


def test_rn3_km_y_sentido_salen_del_texto():
    rn3 = _observaciones_rutas()[0]
    assert rn3.ruta == "RN3"
    assert rn3.jurisdiccion == "nacional"
    assert (rn3.km_desde, rn3.km_hasta) == (692.0, 692.0)
    assert rn3.sentido == Sentido.DESCENDENTE
    assert rn3.tipo == TipoEvento.CORTE_PARCIAL


def test_id_externo_es_fid_y_no_objectid():
    """`objectid` se repite entre tramos distintos; `fid` es el OID real."""
    rn3 = _observaciones_rutas()[0]
    assert rn3.id_externo == "1584"


def test_vigencia_desde_es_el_epoch_ms_de_la_capa():
    rn3 = _observaciones_rutas()[0]
    assert rn3.vigencia_desde is not None
    assert int(rn3.vigencia_desde.timestamp() * 1000) == 1785869294280
    assert rn3.vigencia_hasta is None


# --------------------------------------------------------------------------
# smn_alertas
# --------------------------------------------------------------------------

DESC_NEVADA = (
    "El área será afectada por nevadas persistentes de variada intensidad. Se "
    "esperan valores de nieve acumulada entre 10 y 30 cm."
)

# Campos que la capa trae siempre; se rellenan en 1 ("sin alerta") salvo los
# que el test quiere activar.
def _zona(nombre: str, id_zona: int, **cambios) -> dict:
    props = {
        "id": id_zona, "name": nombre, "objectid": id_zona,
        "date1": "2026-08-15", "date2": "2026-08-16",
        "date3": "2026-08-17", "date4": "2026-08-18",
        "event_id": "", "heatlevel": "1", "cold_level": "1",
    }
    for cod in ("37", "39", "40", "41", "42", "47"):
        for n in (1, 2, 3, 4):
            props[f"max_level{n}_{cod}"] = "1"
            props[f"desc{n}_{cod}"] = "Sin datos"
    props.update(cambios)
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[-70.0, -36.0], [-69.0, -36.0], [-69.0, -37.0],
                             [-70.0, -37.0], [-70.0, -36.0]]],
        },
    }


SMN_GEOJSON = {
    "type": "FeatureCollection",
    "features": [
        # Nevada naranja hoy + nevada amarilla sin texto pasado mañana.
        _zona("CORDILLERA NEUQUEN NORTE", 827,
              max_level1_42="4", desc1_42=DESC_NEVADA,
              max_level3_42="3", desc3_42="Sin datos"),
        # Zona sin ninguna alerta: no aporta observaciones.
        _zona("MAR DEL PLATA", 100),
        # Bajas temperaturas (escala corrida en uno).
        _zona("CORDILLERA SANTA CRUZ NORTE", 55, cold_level="2"),
    ],
}


def _observaciones_smn():
    doc = DocumentoCrudo(contenido_texto=json.dumps(SMN_GEOJSON))
    return FuenteSmnAlertas(cliente=object()).extraer(doc)


def test_solo_se_ingieren_las_alertas_activas():
    obs = _observaciones_smn()
    assert len(obs) == 3  # 2 nevadas + 1 de frio; la zona sin alerta no aporta
    assert all(o.ruta is None and o.km_desde is None for o in obs)


def test_nevada_naranja():
    naranja = _observaciones_smn()[0]
    assert naranja.tipo == TipoEvento.NIEVE_HIELO
    assert naranja.severidad == Severidad.ALTA
    # La llave lleva el DIA de la ventana, no el indice 1..4 (ver clave_de_ventana).
    assert naranja.id_externo == "827:42:2026-08-15"
    assert naranja.localidad == "CORDILLERA NEUQUEN NORTE"
    assert naranja.provincia is None
    assert naranja.geom_wkt.startswith("POLYGON")
    assert naranja.causa == DESC_NEVADA


def test_nivel_manda_sobre_sin_datos():
    """Nivel 3 con `desc = 'Sin datos'`: hay alerta, falta el texto."""
    amarilla = _observaciones_smn()[1]
    assert amarilla.id_externo == "827:42:2026-08-17"
    assert amarilla.severidad == Severidad.MEDIA
    assert amarilla.causa is None
    assert amarilla.vigencia_desde.date().isoformat() == "2026-08-17"


def test_temperaturas_usan_su_propia_escala():
    frio = _observaciones_smn()[2]
    assert frio.id_externo == "55:cold:2026-08-15"
    assert frio.severidad == Severidad.MEDIA  # cold_level 2 = Amarillo
    assert frio.tipo == TipoEvento.OTRO


def test_ventana_es_de_00_a_24_hora_argentina():
    inicio, fin = ventana_del_dia("2026-08-15")
    assert inicio.isoformat() == "2026-08-15T00:00:00-03:00"
    assert fin.isoformat() == "2026-08-16T00:00:00-03:00"
    assert ventana_del_dia(None) is None


def test_la_llave_de_la_alerta_sigue_a_la_ventana_y_no_a_su_posicion():
    """Dos corridas en dias consecutivos sobre la MISMA alerta de dos dias.

    El SMN corre las ventanas: lo que hoy es `date1` mañana es... nada, y lo que
    hoy es `date2` mañana es `date1`. Con el indice en la llave, `zona:39:1`
    apuntaba al 15 en la primera corrida y al 16 en la segunda, y como
    `core/dedup._evento_por_id_externo` empareja por `id_externo` (unica señal
    disponible: la alerta no tiene ruta), el evento del 15 se quedaba con la
    observacion del 16, se le corria el `vigencia_hasta` un dia mas y no vencia
    nunca; ademas el aviso del 16 quedaba duplicado, porque ayer habia entrado
    como `zona:39:2`.

    Con la fecha en la llave, la ventana del 16 tiene la MISMA llave las dos
    veces y la del 15 no reaparece.
    """
    hoy = _zona("SUR DE BUENOS AIRES", 900,
                date1="2026-08-15", date2="2026-08-16",
                max_level1_39="4", max_level2_39="4")
    mañana = _zona("SUR DE BUENOS AIRES", 900,
                   date1="2026-08-16", date2="2026-08-17",
                   max_level1_39="4", max_level2_39="4")

    def llaves(zona):
        doc = DocumentoCrudo(
            contenido_texto=json.dumps({"type": "FeatureCollection", "features": [zona]})
        )
        obs = FuenteSmnAlertas(cliente=object()).extraer(doc)
        return {o.vigencia_desde.date().isoformat(): o.id_externo for o in obs}

    corrida_1, corrida_2 = llaves(hoy), llaves(mañana)

    assert set(corrida_1) == {"2026-08-15", "2026-08-16"}
    assert set(corrida_2) == {"2026-08-16", "2026-08-17"}
    # El aviso del 16 conserva su identidad entre corridas.
    assert corrida_1["2026-08-16"] == corrida_2["2026-08-16"]
    # Y ninguna llave de la corrida vieja se reutiliza para otro dia.
    assert corrida_1["2026-08-15"] not in corrida_2.values()
    assert corrida_2["2026-08-17"] not in corrida_1.values()


def test_alerta_sin_fecha_legible_no_inventa_llave():
    """Sin `dateN` no se puede identificar la ventana: `id_externo` va en null."""
    assert clave_de_ventana(827, "42", "2026-08-15") == "827:42:2026-08-15"
    assert clave_de_ventana(827, "42", "2026-08-15 00:00:00") == "827:42:2026-08-15"
    assert clave_de_ventana(827, "42", None) is None
    assert clave_de_ventana(827, "42", "proximamente") is None

    sin_fecha = _zona("ZONA RARA", 901, date1="", max_level1_39="4")
    doc = DocumentoCrudo(
        contenido_texto=json.dumps({"type": "FeatureCollection", "features": [sin_fecha]})
    )
    obs = FuenteSmnAlertas(cliente=object()).extraer(doc)
    assert len(obs) == 1  # la alerta no se pierde
    assert obs[0].id_externo is None


def test_la_lluvia_y_la_tormenta_conservan_su_fenomeno():
    assert tipo_de_alerta("41", "Se esperan tormentas fuertes") == TipoEvento.TORMENTA
    assert tipo_de_alerta("41", "valores acumulados de 50 mm") == TipoEvento.TORMENTA
    assert tipo_de_alerta("37", "Se esperan anegamientos") == TipoEvento.LLUVIA
    assert tipo_de_alerta("37", None) == TipoEvento.LLUVIA
    assert tipo_de_alerta("40", "Se espera niebla densa") == TipoEvento.VISIBILIDAD_REDUCIDA
    assert tipo_de_alerta("47", None) == TipoEvento.VIENTO_FUERTE
