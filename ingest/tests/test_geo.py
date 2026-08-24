import pytest
from shapely.geometry import LineString, Point

from core import geo
from core.geo import (
    UMBRAL_MOJON_KM,
    bbox_contiene,
    cargar_corredores,
    celda_de_punto,
    centro_de_celda,
    corredores_para_geom,
    corredores_para_punto,
    cortar_en_tramos,
    elegir_mojon,
    geom_por_ruta_km,
    haversine_km,
    media_diagonal_celda_km,
    mojones_en_rango,
    normalizar_ruta,
    partir_linea_por_km,
    posicion_interpolada,
    puntos_de_muestreo,
)

BBOX_C1 = {"lat_min": -33.30, "lat_max": -31.20, "lon_min": -64.50, "lon_max": -60.40}


def test_cargar_corredores_trae_los_configurados():
    # No comparamos la lista exacta: la cobertura pasa de 3 corredores a todo
    # el pais, asi que lo que importa es que los que ya existen sigan estando
    # y que todos vengan completos.
    corredores = cargar_corredores()
    ids = {c.id for c in corredores}
    assert {"c1", "c2", "c3"} <= ids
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
    # Ushuaia no cae en ninguno de los corredores del litoral/centro. No
    # exigimos lista vacía: cuando se sume Tierra del Fuego dejaría de serlo.
    assert not ({"c1", "c2", "c3"} & set(corredores_para_punto(-54.80, -68.30)))


def test_corredores_para_punto_rosario_es_c1_y_c2():
    ids = corredores_para_punto(-32.95, -60.64)
    assert "c1" in ids and "c2" in ids


def test_corredores_para_geom():
    linea = LineString([(-60.64, -32.95), (-64.18, -31.42)])
    assert "c1" in corredores_para_geom(linea)
    assert not ({"c1", "c2", "c3"} & set(corredores_para_geom(Point(-68.30, -54.80))))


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
# Accesos, variantes y complementarias (A0NN, 1VNN/VNNN/1SNN, NNCx)
# --------------------------------------------------------------------------
#
# DNV numera estas rutas SIN el prefijo "RN"/"RP": `mojones_km` (de donde sale
# el nombre que usa `red_vial` para la red nacional, ver
# `sources/red_vial/carga.tramos_nacionales`, que copia `mojones_km.ruta` tal
# cual) las guarda pelado: A002..A015 (accesos), 1V03..1V66/V143 (variantes),
# 1S40 (variante), 24CA/24CB/24CJ (complementarias). `_RE_RUTA` no las puede
# producir (exige digitos pegados al prefijo "RN"/"RP"/"AU"), asi que caen al
# fallback ("sacar espacios y pasar a mayusculas"), que para estas SI da el
# nombre correcto siempre y cuando nadie les haya pegado un prefijo "RN" antes
# de llamar a `normalizar_ruta`. El bug medido (ver `vialidad_nacional` y
# `vialidad_cordoba`) era exactamente eso: dos scrapers armaban `f"RN{codigo}"`
# a ciegas asumiendo que toda la columna era una ruta nacional numerada.
CODIGOS_MOJONES_KM = [
    # accesos
    "A002", "A003", "A004", "A005", "A008", "A009", "A010",
    "A011", "A012", "A014", "A015",
    # variantes
    "1V03", "1V09", "1V11", "1V26", "1V38", "1V66", "V143", "1S40",
    # complementarias
    "24CA", "24CB", "24CJ",
]


@pytest.mark.parametrize("codigo", CODIGOS_MOJONES_KM)
def test_normalizar_ruta_codigos_dnv_pelados(codigo):
    """El codigo tal cual lo escribe `mojones_km` ya normaliza a si mismo."""
    assert normalizar_ruta(codigo) == codigo


@pytest.mark.parametrize("codigo", CODIGOS_MOJONES_KM)
def test_normalizar_ruta_codigos_dnv_es_idempotente(codigo):
    assert normalizar_ruta(normalizar_ruta(codigo)) == codigo


def test_normalizar_ruta_no_alias_una_ruta_que_no_existe():
    """Rutas letradas ausentes de `mojones_km` (A017, A019: hueco de red, no
    de nombre) no se inventan: el fallback las deja tal cual, y el join
    contra `red_vial` sigue sin encontrar nada. Ver medicion en el commit que
    trajo este test: A017/A019 no estan en `mojones_km`.
    """
    for ausente in ("A017", "A019"):
        assert ausente not in CODIGOS_MOJONES_KM
        assert normalizar_ruta(ausente) == ausente  # no matchea nada, y no debe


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


# --------------------------------------------------------------------------
# Interpolacion entre mojones
# --------------------------------------------------------------------------

# Dos mojones separados por el hueco real de la RN3 (677 -> 696), con las
# coordenadas de la capa de DNV.
MOJON_677 = {"km": 677, "lon": -62.19615432, "lat": -38.75378493}
MOJON_696 = {"km": 696, "lon": -62.33526233, "lat": -38.70714413}


def test_posicion_interpolada_punto_medio():
    lon, lat = posicion_interpolada([{"km": 100, "lon": -60.0, "lat": -33.0},
                                     {"km": 102, "lon": -60.2, "lat": -33.4}], 101)
    assert lon == pytest.approx(-60.1)
    assert lat == pytest.approx(-33.2)


def test_posicion_interpolada_en_un_extremo_devuelve_el_mojon():
    mojones = [{"km": 100, "lon": -60.0, "lat": -33.0},
               {"km": 102, "lon": -60.2, "lat": -33.4}]
    assert posicion_interpolada(mojones, 100) == (-60.0, -33.0)
    assert posicion_interpolada(mojones, 102) == (-60.2, -33.4)


def test_posicion_interpolada_con_mojones_invertidos():
    directo = posicion_interpolada([MOJON_677, MOJON_696], 692)
    invertido = posicion_interpolada([MOJON_696, MOJON_677], 692)
    assert directo == invertido


def test_posicion_interpolada_rn3_692_cae_entre_los_dos_mojones():
    # El caso que motivo el cambio: el km 692 esta a 4 km del mojon mas cercano
    # (fuera del umbral) pero encerrado entre el 677 y el 696.
    lon, lat = posicion_interpolada([MOJON_677, MOJON_696], 692)
    frac = (692 - 677) / (696 - 677)
    assert lon == pytest.approx(MOJON_677["lon"] + (MOJON_696["lon"] - MOJON_677["lon"]) * frac)
    assert lat == pytest.approx(MOJON_677["lat"] + (MOJON_696["lat"] - MOJON_677["lat"]) * frac)
    assert MOJON_696["lon"] < lon < MOJON_677["lon"]
    assert MOJON_677["lat"] < lat < MOJON_696["lat"]


def test_posicion_interpolada_fuera_de_rango_es_none():
    mojones = [MOJON_677, MOJON_696]
    assert posicion_interpolada(mojones, 660) is None   # antes del primero
    assert posicion_interpolada(mojones, 710) is None   # despues del ultimo


def test_posicion_interpolada_fuera_de_rango_dentro_del_umbral_usa_el_extremo():
    mojones = [MOJON_677, MOJON_696]
    assert posicion_interpolada(mojones, 697) == (MOJON_696["lon"], MOJON_696["lat"])
    assert posicion_interpolada(mojones, 675.5) == (MOJON_677["lon"], MOJON_677["lat"])


def test_posicion_interpolada_sin_mojones():
    assert posicion_interpolada([], 500) is None
    assert posicion_interpolada([{"km": None}], 500) is None


# --------------------------------------------------------------------------
# Contra la base real (fixture `cursor` en conftest.py; se saltea si no hay)
# --------------------------------------------------------------------------


def test_geom_por_ruta_km_rn3_692_interpola(cursor):
    """RN3 km 692: la capa no tiene mojon (hueco 677-696) y antes daba None."""
    cursor.execute("SELECT count(*) AS n FROM mojones_km WHERE ruta = 'RN3'")
    if not cursor.fetchone()["n"]:
        pytest.skip("mojones_km sin datos de RN3 (correr `cli.py mojones cargar`)")

    wkt = geom_por_ruta_km(cursor, "RN3", 692)
    assert wkt is not None and wkt.startswith("POINT(")
    lon, lat = (float(v) for v in wkt[len("POINT("):-1].split())
    assert MOJON_696["lon"] < lon < MOJON_677["lon"]
    assert MOJON_677["lat"] < lat < MOJON_696["lat"]


# --------------------------------------------------------------------------
# red vial: corte en tramos
# --------------------------------------------------------------------------


def test_cortar_en_tramos_grilla_anclada_al_km_cero():
    # Los bordes no dependen de los datos: aunque la ruta arranque en el km 13
    # el primer tramo es el [10, 20) de la grilla.
    assert cortar_en_tramos(13, 42, 10) == [(10, 20), (20, 30), (30, 40), (40, 50)]


def test_cortar_en_tramos_es_estable_si_cambia_la_cobertura():
    # Que la capa agregue mojones (mas rango cubierto) no mueve los tramos que
    # ya existian: solo agrega tramos nuevos al final. Es la propiedad que
    # permite acumular historico por tramo.
    antes = cortar_en_tramos(13, 42, 10)
    despues = cortar_en_tramos(2, 61, 10)
    assert set(antes) <= set(despues)


def test_cortar_en_tramos_no_abre_tramo_vacio_en_el_borde():
    # El rango es semiabierto: si la ruta termina justo en el km 30, el 30 ya no
    # pertenece al tramo [20, 30) pero tampoco hay nada que cubrir despues.
    assert cortar_en_tramos(0, 30, 10) == [(0, 10), (10, 20), (20, 30)]


def test_cortar_en_tramos_ruta_mas_corta_que_el_tramo():
    assert cortar_en_tramos(3, 7, 10) == [(0, 10)]


def test_cortar_en_tramos_respeta_el_largo_configurado():
    assert cortar_en_tramos(0, 100, 50) == [(0, 50), (50, 100)]
    assert len(cortar_en_tramos(0, 100, 1)) == 100


def test_cortar_en_tramos_rechaza_largo_invalido():
    with pytest.raises(ValueError):
        cortar_en_tramos(0, 10, 0)


def _linea_horizontal(largo_km: float, pasos: int = 200):
    """Linea sobre el ecuador de aproximadamente `largo_km`."""
    grado_km = haversine_km(0, 0, 0, 1)
    total = largo_km / grado_km
    return [(total * i / pasos, 0.0) for i in range(pasos + 1)]


def test_partir_linea_por_km_corta_cada_largo():
    tramos = partir_linea_por_km(_linea_horizontal(25), largo_km=10)
    assert [round(d) for d, _, _ in tramos] == [0, 10, 20]
    # los dos primeros miden el largo pedido y el ultimo es el resto
    assert [round(h - d, 3) for d, h, _ in tramos] == [10.0, 10.0, pytest.approx(5.0, abs=0.05)]


def test_partir_linea_por_km_es_contigua_y_no_pierde_geometria():
    tramos = partir_linea_por_km(_linea_horizontal(25), largo_km=10)
    for anterior, siguiente in zip(tramos, tramos[1:]):
        # el punto de corte es el mismo objeto en los dos tramos: no hay hueco
        assert anterior[2][-1] == siguiente[0 + 2][0]
        assert anterior[1] == siguiente[0]


def test_partir_linea_por_km_arranca_donde_se_le_pide():
    tramos = partir_linea_por_km(_linea_horizontal(15), largo_km=10, km_inicial=40)
    assert [round(d) for d, _, _ in tramos] == [40, 50]


def test_partir_linea_por_km_ignora_lo_que_no_es_linea():
    assert partir_linea_por_km([(0.0, 0.0)]) == []
    assert partir_linea_por_km([]) == []


# --------------------------------------------------------------------------
# Grilla de clima (migracion 040)
# --------------------------------------------------------------------------


def test_la_celda_esta_anclada_al_origen_y_no_a_los_datos():
    """Es la propiedad que hace que la serie de weather_samples sobreviva."""
    assert celda_de_punto(-34.6, -58.4, 0.35) == (-99, -167)
    # mover el punto dentro de la misma celda no cambia la celda
    assert celda_de_punto(-34.61, -58.41, 0.35) == celda_de_punto(-34.6, -58.4, 0.35)
    # el borde pertenece a la celda de arriba (rango semiabierto)
    assert celda_de_punto(-34.65, -58.45, 0.35) == (-99, -167)
    assert celda_de_punto(-34.650001, -58.4, 0.35) == (-100, -167)


def test_el_centro_de_celda_es_estable_y_redondeado_a_la_clave():
    lat, lon = centro_de_celda(-99, -167, 0.35)
    # 4 decimales: es lo que guarda weather_samples.lat_r/lon_r (numeric(7,4)),
    # asi que el punto pedido y el punto guardado son el mismo numero
    assert (lat, lon) == (round(lat, 4), round(lon, 4))
    assert celda_de_punto(lat, lon, 0.35) == (-99, -167)


def test_todo_punto_de_su_celda_cae_dentro_de_la_media_diagonal():
    i, j, paso = -99, -167, 0.35
    lat_c, lon_c = centro_de_celda(i, j, paso)
    cota = media_diagonal_celda_km(lat_c, paso)
    esquinas = [
        (i * paso, j * paso),
        (i * paso, (j + 1) * paso),
        ((i + 1) * paso, j * paso),
        ((i + 1) * paso, (j + 1) * paso),
    ]
    for lat, lon in esquinas:
        assert haversine_km(lat, lon, lat_c, lon_c) <= cota + 1e-6


def test_el_paso_elegido_entra_en_el_radio_de_clima_en_toda_la_red():
    """0,35 grados: el peor caso (extremo norte) tiene que quedar bajo 30 km.

    Si esta assert se rompe, la señal de clima deja de existir para una parte
    de la red: no hay punto de clima dentro de `radio_weather_m`.
    """
    assert media_diagonal_celda_km(-21.86, 0.35) < 30.0
    # y 0,40 ya no entra: por eso el paso no es mas grueso
    assert media_diagonal_celda_km(-21.86, 0.40) > 30.0


def test_la_grilla_rechaza_un_paso_no_positivo():
    with pytest.raises(ValueError):
        celda_de_punto(-34.6, -58.4, 0)
    with pytest.raises(ValueError):
        centro_de_celda(0, 0, -1)


# --------------------------------------------------------------------------
# Jurisdiccion de una ruta
# --------------------------------------------------------------------------
def test_jurisdiccion_por_prefijo():
    assert geo.jurisdiccion_de_ruta("RN9") == "nacional"
    assert geo.jurisdiccion_de_ruta("RN 9") == "nacional"
    assert geo.jurisdiccion_de_ruta("rn9") == "nacional"
    assert geo.jurisdiccion_de_ruta("RN-A001") == "nacional"
    assert geo.jurisdiccion_de_ruta("RP11") == "provincial"
    assert geo.jurisdiccion_de_ruta("RPS12") == "provincial"
    assert geo.jurisdiccion_de_ruta("RPA5") == "provincial"


def test_jurisdiccion_se_abstiene_en_autopistas():
    """Una AU puede ser nacional, provincial o concesionada. No se elige."""
    for ruta in ("AU9", "AU BS.AS.-LA PLATA", "AU158"):
        assert geo.jurisdiccion_de_ruta(ruta) is None


def test_jurisdiccion_se_abstiene_sin_prefijo_conocido():
    for ruta in (None, "", "115", "V1", "Camino General Belgrano"):
        assert geo.jurisdiccion_de_ruta(ruta) is None


def test_limpiar_jurisdiccion_conserva_lo_valido():
    assert geo.limpiar_jurisdiccion("nacional", "RN9") == "nacional"
    assert geo.limpiar_jurisdiccion("provincial", "RP11") == "provincial"
    assert geo.limpiar_jurisdiccion("internacional", "RN7") == "internacional"


def test_limpiar_jurisdiccion_reemplaza_la_basura_por_el_prefijo():
    """Los 9 casos reales medidos el 2026-08-24 en `events`."""
    assert geo.limpiar_jurisdiccion("Vialidad Nacional", "RN151") == "nacional"
    assert geo.limpiar_jurisdiccion("Departamento Aguirre", "RN34") == "nacional"
    assert geo.limpiar_jurisdiccion("Rada Tilly", "RN3") == "nacional"
    assert geo.limpiar_jurisdiccion("General Güemes", "RN9") == "nacional"


def test_limpiar_jurisdiccion_no_lee_prosa_para_adivinar():
    """'Vialidad Nacional' PARECE decir nacional; no se lee el valor sucio.

    Si el prefijo no resuelve, se devuelve None aunque el texto sucio sugiera
    algo. Leer prosa para adivinar jurisdicción es el problema, no el arreglo.
    """
    assert geo.limpiar_jurisdiccion("Vialidad Nacional", "AU9") is None
    assert geo.limpiar_jurisdiccion("Vialidad Provincial", None) is None
