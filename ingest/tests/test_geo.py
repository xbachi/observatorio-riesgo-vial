from shapely.geometry import LineString, Point

from core.geo import (
    UMBRAL_MOJON_KM,
    bbox_contiene,
    cargar_corredores,
    corredores_para_geom,
    corredores_para_punto,
    elegir_mojon,
    haversine_km,
    mojones_en_rango,
    normalizar_ruta,
    puntos_de_muestreo,
)

BBOX_C1 = {"lat_min": -33.30, "lat_max": -31.20, "lon_min": -64.50, "lon_max": -60.40}


def test_cargar_corredores_trae_los_tres():
    corredores = cargar_corredores()
    ids = [c.id for c in corredores]
    assert ids == ["c1", "c2", "c3"]
    assert all(c.bboxes for c in corredores)
    assert all(c.traza for c in corredores)


def test_bbox_contiene():
    assert bbox_contiene(BBOX_C1, -32.95, -60.64)  # Rosario
    assert bbox_contiene(BBOX_C1, -31.42, -64.18)  # Córdoba
    assert not bbox_contiene(BBOX_C1, -38.72, -62.27)  # Bahía Blanca


def test_bbox_contiene_bordes_inclusivos():
    assert bbox_contiene(BBOX_C1, -33.30, -64.50)
    assert bbox_contiene(BBOX_C1, -31.20, -60.40)


def test_corredores_para_punto():
    assert "c1" in corredores_para_punto(-31.42, -64.18)      # Córdoba
    assert "c2" in corredores_para_punto(-38.72, -62.27)      # Bahía Blanca
    assert corredores_para_punto(-54.80, -68.30) == []        # Ushuaia


def test_corredores_para_punto_rosario_es_c1_y_c2():
    ids = corredores_para_punto(-32.95, -60.64)
    assert "c1" in ids and "c2" in ids


def test_corredores_para_geom():
    linea = LineString([(-60.64, -32.95), (-64.18, -31.42)])
    assert "c1" in corredores_para_geom(linea)
    assert corredores_para_geom(Point(-68.30, -54.80)) == []


def test_haversine_conocido():
    # Rosario - Córdoba, ~375 km en línea recta
    km = haversine_km(-32.947, -60.639, -31.417, -64.183)
    assert 350 < km < 400


def test_haversine_cero():
    assert haversine_km(-32.9, -60.6, -32.9, -60.6) == 0.0


def test_puntos_de_muestreo_incluye_extremos():
    linea = [[-60.639, -32.947], [-64.183, -31.417]]
    puntos = puntos_de_muestreo(linea, cada_km=50)
    assert puntos[0] == (-32.947, -60.639)
    assert puntos[-1] == (-31.417, -64.183)
    assert len(puntos) >= 7  # ~330 km / 50


def test_puntos_de_muestreo_espaciado_aproximado():
    linea = [[-60.639, -32.947], [-64.183, -31.417]]
    puntos = puntos_de_muestreo(linea, cada_km=50)
    for a, b in zip(puntos, puntos[1:]):
        assert haversine_km(a[0], a[1], b[0], b[1]) <= 55


def test_puntos_de_muestreo_multilinea():
    traza = [
        [[-60.639, -32.947], [-61.395, -32.816]],
        [[-62.269, -38.718], [-62.410, -37.606]],
    ]
    puntos = puntos_de_muestreo(traza, cada_km=50)
    assert (-32.947, -60.639) in puntos
    assert (-38.718, -62.269) in puntos


def test_puntos_de_muestreo_traza_vacia():
    assert puntos_de_muestreo([]) == []


def test_normalizar_ruta():
    assert normalizar_ruta("RN 9") == "RN9"
    assert normalizar_ruta("rn9") == "RN9"
    assert normalizar_ruta("Ruta Nacional 9") == "RN9"
    assert normalizar_ruta("Ruta Nacional N° 9") == "RN9"
    assert normalizar_ruta("Corte sobre la RN 33 a la altura de Firmat") == "RN33"
    assert normalizar_ruta("Ruta Provincial 21") == "RP21"
    assert normalizar_ruta("Autopista 9") == "AU9"


def test_normalizar_ruta_nulos():
    assert normalizar_ruta(None) is None
    assert normalizar_ruta("") is None


def test_normalizar_ruta_ceros_a_la_izquierda():
    assert normalizar_ruta("RN 007") == "RN7"


# --------------------------------------------------------------------------
# Mojones km (logica pura; la parte SQL se prueba a mano contra la base)
# --------------------------------------------------------------------------

MOJONES_RN3 = [
    {"km": 696, "lon": -62.335, "lat": -38.707},
    {"km": 677, "lon": -62.196, "lat": -38.754},
    {"km": 698, "lon": -62.355, "lat": -38.699},
    {"km": 699, "lon": -62.366, "lat": -38.695},
]


def test_elegir_mojon_dentro_del_umbral():
    elegido = elegir_mojon(MOJONES_RN3, 697)
    assert elegido["km"] == 696


def test_elegir_mojon_exacto():
    assert elegir_mojon(MOJONES_RN3, 698)["km"] == 698


def test_elegir_mojon_fuera_del_umbral_es_none():
    # RN3 km 692: el mojon mas cercano esta en el 696, a 4 km. La capa no tiene
    # mojones entre el 677 y el 696 (tramo urbano de Bahia Blanca): no ubicamos
    # el evento antes que ubicarlo mal.
    assert elegir_mojon(MOJONES_RN3, 692) is None


def test_elegir_mojon_umbral_es_estricto():
    # exactamente a UMBRAL_MOJON_KM no alcanza
    assert elegir_mojon(MOJONES_RN3, 696 - UMBRAL_MOJON_KM) is None
    assert elegir_mojon(MOJONES_RN3, 696 - UMBRAL_MOJON_KM + 0.1)["km"] == 696


def test_elegir_mojon_empate_gana_el_km_menor():
    mojones = [{"km": 100}, {"km": 102}]
    assert elegir_mojon(mojones, 101)["km"] == 100


def test_elegir_mojon_sin_mojones():
    assert elegir_mojon([], 500) is None
    assert elegir_mojon([{"km": None}], 500) is None


def test_elegir_mojon_umbral_configurable():
    assert elegir_mojon(MOJONES_RN3, 692, umbral_km=5.0)["km"] == 696


def test_mojones_en_rango_ordena_por_km():
    tramo = mojones_en_rango(MOJONES_RN3, 696, 699)
    assert [m["km"] for m in tramo] == [696, 698, 699]


def test_mojones_en_rango_acepta_extremos_invertidos():
    tramo = mojones_en_rango(MOJONES_RN3, 699, 696)
    assert [m["km"] for m in tramo] == [696, 698, 699]


def test_mojones_en_rango_vacio():
    assert mojones_en_rango(MOJONES_RN3, 100, 200) == []
