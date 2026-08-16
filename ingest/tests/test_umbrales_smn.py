"""Los umbrales del SMN, contra la doctrina que el propio SMN publica.

Que se verifica aca, y por que no es un test tautologico
--------------------------------------------------------
Un test que leyera `umbrales_smn.yaml` y comprobara que dice lo que dice no
sirve para nada. Estos tests atacan la tabla desde afuera:

 1. **Valores transcritos del PDF a mano, otra vez** (`UMBRALES_DEL_PDF`). Es
    una segunda lectura independiente del mismo documento. Si el YAML tiene un
    digito cambiado, no coinciden.
 2. **Invariantes de forma**: toda escala tiene que crecer (amarillo < naranja
    < rojo) y el orden entre regiones tiene que respetar la climatologia
    argentina (el Litoral es el que mas llueve y el que tiene los umbrales mas
    altos; la Patagonia sur, los mas bajos). Una fila pegada en la region
    equivocada rompe esto.
 3. **LA DOCTRINA PUBLICADA** (`test_distribucion_reproduce_la_declarada`). El
    SMN declara en PreguntasFrecuentes.pdf, pregunta 4, como se reparten sus
    propios alertas: amarillo > 90 %, naranja < 10 %, rojo ~1 % o menos.
    Corremos NUESTRA codificacion sobre las alertas REALES del SMN --
    extrayendo la magnitud del texto que el propio SMN escribio y clasificando
    con nuestra tabla, sin mirar el color que el SMN le puso -- y tiene que dar
    esa distribucion Y ademas coincidir alerta por alerta. Es un test contra
    una afirmacion publicada, no contra nuestra intuicion.
 4. **El test 3 tiene su propio control** (`test_una_tabla_mal_cargada_falla`):
    se corrompe la tabla a proposito y se verifica que la reproduccion se
    rompe. Si no se rompiera, el test 3 no estaria midiendo nada.

El corpus de alertas reales esta embebido (78 combinaciones distintas, 159
alertas de dos corridas) para que el test sea hermetico: es una foto de la capa
`Alertas_SMN` del 2026-08-15/16. `test_zonas_smn.py` tiene, ademas, la version
que verifica la cobertura contra la base.
"""

from __future__ import annotations

import copy

import pytest

from sources.smn.umbrales import (
    NIVELES,
    SinUmbral,
    cargar_umbrales,
    clasificar,
    clasificar_nieve,
    clasificar_viento,
    horas_equivalente_agua,
    magnitudes_de_texto,
    nivel_maximo,
    zona_de_nombre,
)

TEXTOS = {
    "T1": (
        "La zona cordillerana será afectada por vientos del sector oeste con velocidades "
        "entre 60 y 80 km/h, con ráfagas que pueden alcanzar los 130 km/h."
    ),
    "T2": (
        "La zona cordillerana será afectada por vientos del sector oeste con velocidades "
        "entre 60 y 80 km/h, con ráfagas que pueden superar los 120 km/h."
    ),
    "T3": (
        "El área puede ser afectada por viento Zonda con velocidades entre 30 y 45 km/h, "
        "con ráfagas que pueden superar los 70 km/h. Este fenómeno puede provocar "
        "reducción de la visibilidad, un repentino aumento de temperaturas y condiciones "
        "muy secas."
    ),
    "T4": (
        "El área será afectada por lluvias y tormentas intermitentes de variada "
        "intensidad, algunas fuertes. Las mismas podrán estar acompañadas por abundantes "
        "precipitaciones en cortos períodos, ráfagas intensas, granizo localizado y "
        "actividad eléctrica frecuente. Se esperan valores de precipitación acumulada "
        "entre 60 y 80 mm, que pueden ser superados de forma puntual, especialmente en el "
        "este de Entre Ríos y el sur de Corrientes."
    ),
    "T5": (
        "El área será afectada por nevadas persistentes de variada intensidad. Se esperan "
        "valores de nieve acumulada entre 10 y 30 cm, pudiendo ser superados en forma "
        "puntual. No se descarta que, por momentos, la precipitación se presente en forma "
        "de lluvia y nieve mezclada."
    ),
    "T6": (
        "El área será afectada por lluvias y tormentas intermitentes de variada "
        "intensidad, algunas fuertes. Las mismas podrán estar acompañadas por abundantes "
        "precipitaciones en cortos períodos, ráfagas intensas, granizo localizado y "
        "actividad eléctrica frecuente. Se esperan valores de precipitación acumulada "
        "entre 30 y 80 mm, que pueden ser superados de forma puntual, especialmente en el "
        "este de Entre Ríos y sudeste de Corrientes."
    ),
    "T7": (
        "El área será afectada por nevadas persistentes de variada intensidad. Se prevén "
        "valores de nieve acumulada entre 60 y 100 centímetros en todo el periodo bajo "
        "alerta, que pueden ser superados de forma puntual. La situación estará "
        "acompañada por vientos que pueden provocar reducción de visibilidad y nieve en "
        "suspensión."
    ),
    "T8": (
        "El área será afectada por nevadas persistentes. En la zona cordillerana, se "
        "esperan valores de nieve acumulada entre 30 y 60 centímetros, que pueden ser "
        "superados de forma puntual y provocar reducción de visibilidad por posible nieve "
        "en suspensión. Mientras que en el resto del área de alerta, se esperan valores "
        "de nieve acumulada entre 5 y 10 centímetros. No se descarta que la precipitación "
        "sea en forma de lluvia y nieve mezclada y forma de lluvia en las zonas de menor "
        "elevación."
    ),
    "T9": (
        "El área será afectada por nevadas persistentes. Se esperan valores de nieve "
        "acumulada entre 30 y 60 centímetros, que pueden ser superados de forma puntual. "
        "La situación estará acompañada por vientos que pueden provocar reducción de "
        "visibilidad y posible nieve en suspensión."
    ),
}

# (zona, fenomeno, nivel declarado por el SMN, cuantas alertas, clave del texto)
ALERTAS_REALES = [
    ("ANTOFAGASTA DE LA SIERRA", "Viento", "amarillo", 3, "T1"),
    ("ANTOFAGASTA DE LA SIERRA", "Viento", "amarillo", 4, "T2"),
    ("CACHI", "Viento Zonda", "amarillo", 6, "T3"),
    ("CERES", "Tormentas", "amarillo", 1, "T4"),
    ("CHILECITO", "Viento", "amarillo", 1, "T2"),
    ("CHILECITO", "Viento Zonda", "amarillo", 1, "T3"),
    ("CHOS MALAL", "Nevadas", "amarillo", 2, "T5"),
    ("COMANDANTE LUIS PIEDRABUENA", "Nevadas", "amarillo", 1, "T5"),
    ("CONCORDIA", "Tormentas", "amarillo", 2, "T6"),
    ("CONCORDIA", "Tormentas", "amarillo", 3, "T4"),
    ("CORDILLERA CATAMARCA", "Viento", "amarillo", 3, "T1"),
    ("CORDILLERA CATAMARCA", "Viento", "amarillo", 4, "T2"),
    ("CORDILLERA JUJUY", "Viento", "amarillo", 3, "T1"),
    ("CORDILLERA JUJUY", "Viento", "amarillo", 4, "T2"),
    ("CORDILLERA LA RIOJA", "Viento", "amarillo", 3, "T1"),
    ("CORDILLERA LA RIOJA", "Viento", "amarillo", 3, "T2"),
    ("CORDILLERA MENDOZA CENTRO", "Nevadas", "naranja", 1, "T7"),
    ("CORDILLERA MENDOZA NORTE", "Nevadas", "amarillo", 1, "T8"),
    ("CORDILLERA MENDOZA NORTE", "Nevadas", "naranja", 1, "T7"),
    ("CORDILLERA MENDOZA SUR", "Nevadas", "amarillo", 1, None),
    ("CORDILLERA MENDOZA SUR", "Nevadas", "amarillo", 1, "T8"),
    ("CORDILLERA MENDOZA SUR", "Nevadas", "naranja", 1, "T7"),
    ("CORDILLERA NEUQUEN NORTE", "Nevadas", "amarillo", 3, "T5"),
    ("CORDILLERA SALTA", "Viento", "amarillo", 3, "T1"),
    ("CORDILLERA SALTA", "Viento", "amarillo", 4, "T2"),
    ("CORDILLERA SAN JUAN NORTE", "Nevadas", "amarillo", 1, "T9"),
    ("CORDILLERA SAN JUAN NORTE", "Viento", "amarillo", 2, "T1"),
    ("CORDILLERA SAN JUAN NORTE", "Viento", "amarillo", 3, "T2"),
    ("CORDILLERA SAN JUAN SUR", "Nevadas", "amarillo", 1, "T8"),
    ("CORDILLERA SAN JUAN SUR", "Nevadas", "naranja", 1, "T7"),
    ("CORDILLERA SANTA CRUZ NORTE", "Bajas temperaturas", "amarillo", 2, None),
    ("CORDILLERA SANTA CRUZ SUR", "Bajas temperaturas", "amarillo", 2, None),
    ("CORDILLERA SANTA CRUZ SUR", "Nevadas", "amarillo", 1, "T5"),
    ("CUMBRES CALCHAQUIES", "Viento Zonda", "amarillo", 1, "T3"),
    ("GOBERNADOR GREGORES", "Bajas temperaturas", "amarillo", 2, None),
    ("GOYA", "Tormentas", "amarillo", 2, "T6"),
    ("GOYA", "Tormentas", "amarillo", 3, "T4"),
    ("GUALEGUAYCHU", "Tormentas", "amarillo", 1, "T6"),
    ("GUALEGUAYCHU", "Tormentas", "amarillo", 3, "T4"),
    ("HUMAHUACA", "Viento", "amarillo", 1, "T2"),
    ("HUMAHUACA", "Viento Zonda", "amarillo", 2, "T3"),
    ("JACHAL", "Viento", "amarillo", 1, "T2"),
    ("JACHAL", "Viento Zonda", "amarillo", 1, "T3"),
    ("LA QUIACA", "Viento", "amarillo", 3, "T1"),
    ("LA QUIACA", "Viento", "amarillo", 3, "T2"),
    ("MALARGUE", "Nevadas", "amarillo", 1, "T8"),
    ("MALARGUE", "Nevadas", "amarillo", 2, "T9"),
    ("MALARGUE", "Nevadas", "naranja", 1, "T8"),
    ("MERCEDES", "Tormentas", "amarillo", 2, "T6"),
    ("MERCEDES", "Tormentas", "amarillo", 3, "T4"),
    ("MONTE CASEROS", "Tormentas", "amarillo", 2, "T6"),
    ("MONTE CASEROS", "Tormentas", "amarillo", 3, "T4"),
    ("PARANA", "Tormentas", "amarillo", 1, "T6"),
    ("PARANA", "Tormentas", "amarillo", 3, "T4"),
    ("PASO DE LOS LIBRES", "Tormentas", "amarillo", 1, "T6"),
    ("PASO DE LOS LIBRES", "Tormentas", "amarillo", 1, "T4"),
    ("PUERTO SANTA CRUZ", "Nevadas", "amarillo", 1, "T5"),
    ("RECONQUISTA", "Tormentas", "amarillo", 2, "T6"),
    ("RECONQUISTA", "Tormentas", "amarillo", 3, "T4"),
    ("RIO GALLEGOS", "Nevadas", "amarillo", 2, "T5"),
    ("SAN ANTONIO DE LOS COBRES", "Viento", "amarillo", 3, "T1"),
    ("SAN ANTONIO DE LOS COBRES", "Viento", "amarillo", 4, "T2"),
    ("SAN CARLOS", "Nevadas", "amarillo", 1, "T8"),
    ("SAN CARLOS", "Nevadas", "amarillo", 2, "T9"),
    ("SAN CARLOS", "Nevadas", "naranja", 1, "T8"),
    ("SAN RAFAEL", "Nevadas", "amarillo", 1, "T8"),
    ("SAN RAFAEL", "Nevadas", "amarillo", 2, "T9"),
    ("SAN RAFAEL", "Nevadas", "naranja", 1, "T8"),
    ("SANTA FE", "Tormentas", "amarillo", 1, "T6"),
    ("SANTA FE", "Tormentas", "amarillo", 3, "T4"),
    ("SANTA MARIA", "Viento Zonda", "amarillo", 3, "T3"),
    ("SUNCHALES", "Tormentas", "amarillo", 1, "T4"),
    ("SUSQUES", "Viento", "amarillo", 3, "T1"),
    ("SUSQUES", "Viento", "amarillo", 4, "T2"),
    ("TINOGASTA", "Viento Zonda", "amarillo", 2, "T3"),
    ("USPALLATA", "Nevadas", "amarillo", 1, "T8"),
    ("USPALLATA", "Nevadas", "amarillo", 1, "T9"),
    ("VICTORIA", "Tormentas", "amarillo", 1, "T4"),
]


# ---------------------------------------------------------------------------
# 1. Segunda transcripcion, a mano, del PDF del SMN
# ---------------------------------------------------------------------------
# Umbrales.pdf, 2da edicion julio 2024, pagina por pagina. Si el YAML no
# coincide con esto, uno de los dos esta mal cargado.

# pag. 4: (12 h amarillo, 12 h naranja, 24 h rojo)
LLUVIA_DEL_PDF = {
    "nea": (40, 80, 200),
    "litoral_misiones": (50, 90, 225),
    "centro_buenos_aires": (40, 80, 200),
    "pampeana_sur": (40, 70, 175),
    "cuyo": (30, 60, 125),
    "cordillera": (30, 50, 100),
}
# pag. 4, las dos regiones que publican las DOS ventanas: (12 h, 24 h) x nivel
LLUVIA_PATAGONIA_DEL_PDF = {
    "patagonia_norte": {"12h": (15, 30, 60), "24h": (30, 60, 90)},
    "patagonia_sur": {"12h": (10, 40, 60), "24h": (15, 50, 80)},
}
# pag. 6: (sostenido, rafaga) x (amarillo, naranja, rojo)
VIENTO_DEL_PDF = {
    "cordillera": {"sostenido_kmh": (65, 110, 150), "rafaga_kmh": (110, 150, 185)},
    "llanura": {"sostenido_kmh": (55, 75, 90), "rafaga_kmh": (65, 90, 110)},
    "patagonia": {"sostenido_kmh": (65, 90, 110), "rafaga_kmh": (80, 110, 140)},
}
# pag. 8: equivalente en agua (mm) y nieve acumulada (cm)
NIEVE_DEL_PDF = {
    "cordillera": {"mm": (30, 60, 120), "horas": 12, "cm": (50, 100, 200)},
    "patagonia_norte": {"mm": (30, 60, 120), "horas": 24, "cm": (20, 50, 80)},
    "patagonia_sur": {"mm": (15, 50, 80), "horas": 24, "cm": (10, 40, 70)},
    "sierras": {"mm": None, "horas": None, "cm": (4, 8, 20)},
    "llanura": {"mm": None, "horas": None, "cm": (1, 5, 10)},
}


def _escala(tabla, *claves):
    for c in claves:
        tabla = tabla[c]
    return tuple(tabla[n] for n in NIVELES[1:])


def test_lluvia_coincide_con_el_pdf():
    tabla = cargar_umbrales()
    for region, (amarillo, naranja, rojo) in LLUVIA_DEL_PDF.items():
        assert _escala(tabla, "lluvia", region, "12h") == (amarillo, naranja, None), region
        assert _escala(tabla, "lluvia", region, "24h") == (None, None, rojo), region


def test_lluvia_patagonica_publica_las_dos_ventanas():
    # Es la unica region donde el SMN publica 12 h Y 24 h para los tres
    # niveles, porque es la unica calibrada contra impacto.
    tabla = cargar_umbrales()
    for region, ventanas in LLUVIA_PATAGONIA_DEL_PDF.items():
        for ventana, esperado in ventanas.items():
            assert _escala(tabla, "lluvia", region, ventana) == esperado, (region, ventana)


def test_viento_coincide_con_el_pdf():
    tabla = cargar_umbrales()
    for perfil, variables in VIENTO_DEL_PDF.items():
        for variable, esperado in variables.items():
            assert _escala(tabla, "viento", perfil, variable) == esperado, (perfil, variable)


def test_zonda_es_el_criterio_ianigla():
    # Z1 amarillo (< 65), Z2 naranja (65-90), Z3/Z4 rojo (> 90).
    assert _escala(cargar_umbrales(), "zonda", "rafaga_kmh") == (0, 65, 90)


def test_nieve_coincide_con_el_pdf():
    tabla = cargar_umbrales()
    for perfil, esperado in NIEVE_DEL_PDF.items():
        assert _escala(tabla, "nieve", perfil, "cm_24h") == esperado["cm"], perfil
        if esperado["mm"] is None:
            assert "mm_equivalente" not in tabla["nieve"][perfil], perfil
        else:
            assert _escala(tabla, "nieve", perfil, "mm_equivalente") == esperado["mm"], perfil


def test_la_ventana_del_equivalente_en_agua_no_es_la_misma_en_todas_partes():
    # Es el error facil de la tabla de nevadas: en cordillera el equivalente en
    # agua se mide sobre 12 h y en Patagonia sobre 24 h. Si el motor acumula la
    # ventana equivocada, el umbral se cruza al doble de rapido.
    assert horas_equivalente_agua("cordillera", "cordillera") == 12
    assert horas_equivalente_agua("patagonia_norte", "cordillera") == 24
    assert horas_equivalente_agua("patagonia_sur", "llanura") == 24
    # Sierras y llanura no publican equivalente en agua, solo centimetros.
    assert horas_equivalente_agua("centro_buenos_aires", "llanura") is None


# ---------------------------------------------------------------------------
# 2. Invariantes de forma
# ---------------------------------------------------------------------------


def _todas_las_escalas():
    tabla = cargar_umbrales()
    for region, ventanas in tabla["lluvia"].items():
        for ventana in ("12h", "24h"):
            yield f"lluvia/{region}/{ventana}", ventanas[ventana]
    for perfil, variables in tabla["viento"].items():
        for variable in ("sostenido_kmh", "rafaga_kmh"):
            yield f"viento/{perfil}/{variable}", variables[variable]
    yield "zonda/rafaga_kmh", tabla["zonda"]["rafaga_kmh"]
    for perfil, campos in tabla["nieve"].items():
        for variable in ("cm_24h", "cm_24h_max", "mm_equivalente"):
            if variable in campos:
                yield f"nieve/{perfil}/{variable}", campos[variable]


def test_toda_escala_crece():
    for nombre, escala in _todas_las_escalas():
        valores = [escala[n] for n in NIVELES[1:] if escala.get(n) is not None]
        assert valores == sorted(valores), nombre
        assert len(set(valores)) == len(valores), f"{nombre}: dos niveles con el mismo umbral"


def test_el_orden_entre_regiones_respeta_la_climatologia():
    # No es decoracion: si una fila se pega en la region equivocada, esto se
    # cae. El Litoral es lo que mas llueve del pais y por eso tiene el umbral
    # mas alto; la Patagonia sur, el mas bajo.
    tabla = cargar_umbrales()["lluvia"]
    amarillo = {r: v["12h"]["amarillo"] for r, v in tabla.items()}
    assert amarillo["litoral_misiones"] == max(amarillo.values())
    assert amarillo["patagonia_sur"] == min(amarillo.values())
    assert amarillo["patagonia_sur"] < amarillo["patagonia_norte"] < amarillo["cuyo"]
    assert amarillo["cordillera"] < amarillo["nea"]
    rojo = {r: v["24h"]["rojo"] for r, v in tabla.items()}
    assert rojo["litoral_misiones"] == max(rojo.values())
    assert rojo["patagonia_sur"] == min(rojo.values())


def test_en_altura_el_viento_fuerte_es_lo_normal():
    # El umbral cordillerano tiene que estar POR ENCIMA del de llanura en todos
    # los niveles: en la cordillera 80 km/h es un martes.
    viento = cargar_umbrales()["viento"]
    for nivel in NIVELES[1:]:
        for variable in ("sostenido_kmh", "rafaga_kmh"):
            assert viento["cordillera"][variable][nivel] > viento["llanura"][variable][nivel]
            assert viento["patagonia"][variable][nivel] >= viento["llanura"][variable][nivel]


def test_un_centimetro_de_nieve_en_la_pampa_ya_es_alerta():
    # La distancia entre los dos extremos de la tabla de nevadas es de dos
    # ordenes de magnitud, y es correcta: 50 cm en la cordillera es un invierno
    # normal, 1 cm en la pampa es una ruta sin una sola maquina quitanieves.
    nieve = cargar_umbrales()["nieve"]
    assert nieve["llanura"]["cm_24h"]["amarillo"] == 1
    assert nieve["cordillera"]["cm_24h"]["amarillo"] == 50


# ---------------------------------------------------------------------------
# 3. Comportamiento de `clasificar`
# ---------------------------------------------------------------------------


def test_el_umbral_es_el_valor_minimo_que_dispara_el_nivel():
    # Umbrales.pdf, pag. 3: "los umbrales representan el valor minimo de una
    # variable que debe pronosticarse para generar un alerta". Justo en el
    # numero ya es alerta.
    assert clasificar("lluvia", 39.9, "nea") == "verde"
    assert clasificar("lluvia", 40, "nea") == "amarillo"
    assert clasificar("lluvia", 79.9, "nea") == "amarillo"
    assert clasificar("lluvia", 80, "nea") == "naranja"


def test_fuera_de_patagonia_no_hay_rojo_en_doce_horas():
    # El SMN publica el rojo SOLO sobre 24 h fuera de la Patagonia. Con la
    # ventana de 12 h el maximo alcanzable es naranja: no se reescala.
    assert clasificar("lluvia", 500, "nea", horas=12) == "naranja"
    assert clasificar("lluvia", 200, "nea", horas=24) == "rojo"
    # En Patagonia si, porque ahi el estudio de impacto dio las dos ventanas.
    assert clasificar("lluvia", 60, "patagonia_norte", horas=12) == "rojo"


def test_una_ventana_que_el_smn_no_publica_es_un_error():
    with pytest.raises(ValueError):
        clasificar("lluvia", 40, "nea", horas=6)


def test_sin_region_no_devuelve_verde_sino_que_falla():
    # Es la decision de diseño: un tramo sin region es un tramo SIN UMBRAL.
    # Devolver "verde" seria afirmar que no hay riesgo cuando lo que pasa es
    # que no lo sabemos medir.
    with pytest.raises(SinUmbral):
        clasificar("lluvia", 300, None)
    with pytest.raises(SinUmbral):
        clasificar("lluvia", 300, "region_inventada")


def test_la_advertencia_es_violeta_y_no_tiene_nivel():
    # Niebla, ceniza volcanica, polvo en suspension y humo: las cuatro son
    # reduccion de visibilidad y el SMN les da categoria propia, sin escala.
    assert clasificar("advertencia", None, None) == "violeta"
    fenomenos = cargar_umbrales()["advertencias"]["fenomenos"]
    assert set(fenomenos) == {"niebla", "ceniza_volcanica", "polvo_en_suspension", "humo"}


def test_el_viento_alerta_por_sostenido_o_por_rafaga():
    # Llanura: sostenido 60 no llega (amarillo = 55 -> si llega), rafaga 100
    # ya es naranja (90). Gana el mas alto de los dos.
    assert clasificar_viento("nea", sostenido_kmh=60, rafaga_kmh=None) == "amarillo"
    assert clasificar_viento("nea", sostenido_kmh=60, rafaga_kmh=100) == "naranja"
    assert clasificar_viento("nea", sostenido_kmh=None, rafaga_kmh=50) == "verde"


def test_el_zonda_se_clasifica_solo_por_rafaga():
    # El criterio IANIGLA no tiene umbral de viento sostenido: la tabla del PDF
    # deja esa columna con la palabra "Zonda".
    assert clasificar_viento("cuyo", "cordillera", rafaga_kmh=60, zonda=True) == "amarillo"
    assert clasificar_viento("cuyo", "cordillera", rafaga_kmh=70, zonda=True) == "naranja"
    assert clasificar_viento("cuyo", "cordillera", rafaga_kmh=95, zonda=True) == "rojo"
    with pytest.raises(SinUmbral):
        clasificar_viento("cuyo", "cordillera", sostenido_kmh=120, zonda=True)


def test_la_misma_provincia_puede_tener_dos_umbrales_de_nieve():
    # Es la razon de ser del segundo eje. 30 cm de nieve en la cordillera de
    # Mendoza no llegan a amarillo; los mismos 30 cm en la llanura mendocina
    # son rojo.
    assert clasificar_nieve("cuyo", "cordillera", cm_24h=30) == "verde"
    assert clasificar_nieve("cuyo", "llanura", cm_24h=30) == "rojo"


def test_en_patagonia_manda_la_region_aunque_la_zona_sea_cordillerana():
    # Verificado contra la capa real: a CORDILLERA NEUQUEN NORTE y a
    # CORDILLERA SANTA CRUZ SUR el SMN les manda el texto patagonico de
    # 10-30 cm, no el andino de 50 cm.
    assert clasificar_nieve("patagonia_norte", "cordillera", cm_24h=30) == "amarillo"
    assert clasificar_nieve("patagonia_sur", "cordillera", cm_24h=30) == "amarillo"
    # La misma magnitud en la cordillera seca no llega a amarillo.
    assert clasificar_nieve("cordillera", "cordillera", cm_24h=30) == "verde"


def test_la_nieve_alerta_por_centimetros_o_por_equivalente_en_agua():
    assert clasificar_nieve("cordillera", "cordillera", cm_24h=10, mm_equivalente=70) == "naranja"
    # Los perfiles que no publican equivalente en agua no se caen si hay cm.
    assert clasificar_nieve("nea", "llanura", cm_24h=2, mm_equivalente=90) == "amarillo"


def test_nivel_maximo():
    assert nivel_maximo("amarillo", None, "rojo", "verde") == "rojo"
    assert nivel_maximo(None, None) == "verde"


# ---------------------------------------------------------------------------
# 4. Lectura de los textos del SMN
# ---------------------------------------------------------------------------


def test_el_rango_pronosticado_y_la_salvedad_no_se_mezclan():
    # "entre A y B" es el pronostico; "pueden superar los X" es una salvedad.
    # Mezclarlos es lo que rompe la reproduccion de la distribucion (ver el
    # test de doctrina), asi que se devuelven por separado.
    m = magnitudes_de_texto(
        "vientos del sector oeste con velocidades entre 60 y 80 km/h, "
        "con rafagas que pueden superar los 120 km/h."
    )
    assert m["rango"]["kmh"] == (60.0, 80.0)
    assert m["piso"]["kmh"] == 120.0

    m = magnitudes_de_texto("valores de nieve acumulada entre 60 y 100 centímetros")
    assert m["rango"]["cm"] == (60.0, 100.0)
    assert m["piso"] == {}

    assert magnitudes_de_texto(None) == {"rango": {}, "piso": {}}
    assert magnitudes_de_texto("Sin datos") == {"rango": {}, "piso": {}}


# ---------------------------------------------------------------------------
# 5. EL TEST CONTRA DOCTRINA PUBLICADA
# ---------------------------------------------------------------------------
# PreguntasFrecuentes.pdf, pregunta 4, textual:
#   amarillo -> "este sera el nivel de alerta mas comun y es de esperar que
#                surja en mas del 90 % de los alerta emitidos"
#   naranja  -> "es esperable que menos del 10 % de los niveles de alerta que
#                se emitan sean de este color"
#   rojo     -> "esperamos que a este nivel de alerta surja en el 1 % de los
#                casos o menos"
#
# Corremos NUESTRA tabla sobre las alertas REALES del SMN. El clasificador no
# ve el color declarado: ve el nombre de la zona (de ahi saca region y
# altitud), el fenomeno y la magnitud que el propio SMN escribio en el texto.

# Nombre del fenomeno en la capa -> fenomeno de la tabla de umbrales.
# Las temperaturas extremas no estan: el SMN no las resuelve con umbrales
# publicados sino con percentiles climatologicos P90/P10 calculados sobre
# 1961-2010 (PreguntasFrecuentes.pdf, pregunta 23). No hay tabla que codificar.
FENOMENO_DE_LA_CAPA = {
    "Lluvias": "lluvia",
    "Tormentas": "lluvia",
    "Viento": "viento",
    "Viento Zonda": "zonda",
    "Nevadas": "nieve",
    "Advertencias": "advertencia",
}


def _nivel_de_una_alerta(zona, fenomeno, texto, umbrales):
    """Clasifica un aviso del SMN. Devuelve None si no hay magnitud usable.

    Usa SOLO el rango pronosticado ("entre A y B"), nunca la salvedad
    ("pueden superar los X"): ver `test_la_salvedad_no_es_el_pronostico`.
    """
    rango = magnitudes_de_texto(texto)["rango"]
    region, altitud = zona.region, zona.altitud
    if fenomeno == "advertencia":
        return "violeta"
    if fenomeno == "lluvia" and "mm" in rango:
        return clasificar("lluvia", rango["mm"][1], region, altitud,
                          horas=12, umbrales=umbrales)
    if fenomeno == "nieve" and "cm" in rango:
        return clasificar_nieve(region, altitud, cm_24h=rango["cm"][1], umbrales=umbrales)
    if fenomeno == "viento" and "kmh" in rango:
        return clasificar_viento(region, altitud, sostenido_kmh=rango["kmh"][1],
                                 umbrales=umbrales)
    # El Zonda se define solo por rafaga y el texto del SMN da el sostenido:
    # queda sin clasificar a proposito, no se asume que el sostenido sirva.
    return None


def _clasificar_corpus(umbrales=None):
    """(nuestros niveles, niveles del SMN, discordancias), por alerta."""
    tabla = umbrales or cargar_umbrales()
    nuestros, del_smn, discordancias = [], [], []
    for nombre_zona, fenomeno_capa, declarado, cuantas, clave in ALERTAS_REALES:
        zona = zona_de_nombre(nombre_zona)
        assert zona is not None, f"{nombre_zona} no esta en zonas_smn.yaml"
        fenomeno = FENOMENO_DE_LA_CAPA.get(fenomeno_capa)
        if fenomeno is None:
            continue
        nivel = _nivel_de_una_alerta(zona, fenomeno, TEXTOS.get(clave), tabla)
        if nivel is None:
            continue
        nuestros += [nivel] * cuantas
        del_smn += [declarado] * cuantas
        if nivel != declarado:
            discordancias += [(nombre_zona, fenomeno_capa, declarado, nivel)] * cuantas
    return nuestros, del_smn, discordancias


def _proporciones(niveles):
    total = len(niveles)
    return {n: niveles.count(n) / total for n in set(niveles)}


def test_distribucion_reproduce_la_declarada():
    nuestros, del_smn, _ = _clasificar_corpus()
    assert len(nuestros) >= 60, "el corpus se quedo sin alertas clasificables"
    proporcion = _proporciones(nuestros)
    assert proporcion["amarillo"] > 0.90, proporcion
    assert proporcion.get("naranja", 0) < 0.10, proporcion
    assert proporcion.get("rojo", 0) <= 0.01, proporcion
    # Y el SMN, sobre las mismas alertas, se reparte igual: la muestra no es
    # atipica.
    assert _proporciones(del_smn)["amarillo"] > 0.90


# La UNICA discordancia conocida del corpus, con su explicacion. Se declara
# aca en vez de relajar el test: cualquier discordancia NUEVA lo hace fallar.
#
# Que pasa: el SMN emitio NARANJA para estas tres zonas con este texto:
#   "En la zona cordillerana, se esperan valores de nieve acumulada entre 30 y
#    60 centimetros [...]. Mientras que en el resto del area de alerta, se
#    esperan valores de nieve acumulada entre 5 y 10 centimetros."
# Los 60 cm cordilleranos son amarillo (el naranja andino esta en 100 cm). El
# naranja no lo dispara la cordillera: lo dispara la PARTE BAJA de la zona,
# donde 10 cm de nieve ya son naranja.
#
# O sea que el SMN clasifica por sub-area y se queda con el maximo, y estas
# tres zonas de Mendoza contienen las dos cosas. Nuestro modelo le asigna UNA
# altitud a cada zona (ver `zonas_smn.yaml`), asi que ve solo la mitad
# cordillerana. Es un limite real del modelo, no un umbral mal cargado: con la
# tabla de sierras, esos 10 cm dan naranja, que es exactamente lo que emitio el
# SMN.
DISCORDANCIAS_CONOCIDAS = {
    ("MALARGUE", "Nevadas", "naranja", "amarillo"),
    ("SAN CARLOS", "Nevadas", "naranja", "amarillo"),
    ("SAN RAFAEL", "Nevadas", "naranja", "amarillo"),
}


def test_coincide_alerta_por_alerta_con_el_nivel_que_puso_el_smn():
    # Mas fuerte que la distribucion: no solo el reparto global coincide, sino
    # cada alerta, clasificada sin ver el color declarado. Son 4 fenomenos, 7
    # regiones y los 3 perfiles de altitud.
    nuestros, del_smn, discordancias = _clasificar_corpus()
    assert set(discordancias) <= DISCORDANCIAS_CONOCIDAS, sorted(set(discordancias))
    coinciden = len(nuestros) - len(discordancias)
    assert coinciden / len(nuestros) > 0.97, f"{coinciden}/{len(nuestros)}"


def test_la_salvedad_no_es_el_pronostico():
    # Control de la decision de lectura. Si se tomara "rafagas que pueden
    # superar los 70 km/h" como la magnitud pronosticada, las 16 alertas de
    # Zonda del corpus (declaradas AMARILLAS por el SMN) darian naranja por el
    # criterio IANIGLA y la distribucion se iria al 13 % de naranjas, contra el
    # "< 10 %" que el propio SMN declara. Este test fija esa lectura.
    texto, = [t for t in TEXTOS.values() if "viento Zonda" in t]
    piso = magnitudes_de_texto(texto)["piso"]["kmh"]
    assert piso == 70.0
    assert clasificar_viento("cuyo", "cordillera", rafaga_kmh=piso, zonda=True) == "naranja"
    # ...y sin embargo el SMN emitio amarillo para ese mismo texto.
    zondas = [a for a in ALERTAS_REALES if a[1] == "Viento Zonda"]
    assert zondas and all(a[2] == "amarillo" for a in zondas)


# --- control de que el test de arriba mide algo ----------------------------


def _tabla_corrompida(camino, factor):
    tabla = copy.deepcopy(cargar_umbrales())
    nodo = tabla
    for clave in camino[:-1]:
        nodo = nodo[clave]
    escala = nodo[camino[-1]]
    nodo[camino[-1]] = {
        n: (v * factor if isinstance(v, (int, float)) else v) for n, v in escala.items()
    }
    return tabla


@pytest.mark.parametrize(
    "camino, factor, motivo",
    [
        # La tabla andina de nevadas cargada con los numeros de la de llanura:
        # 60 cm en la cordillera pasarian de naranja a rojo.
        (("nieve", "cordillera", "cm_24h"), 0.1, "nevadas de cordillera divididas por 10"),
        # Umbral de viento de llanura puesto en el perfil de cordillera: los
        # 80 km/h cordilleranos saltarian a naranja.
        (("viento", "cordillera", "sostenido_kmh"), 0.5, "viento de cordillera a la mitad"),
        # El Litoral cargado con los numeros del NEA: los 80 mm de la alerta
        # real de tormentas pasarian de amarillo a naranja.
        (("lluvia", "litoral_misiones", "12h"), 0.8, "lluvia del Litoral bajada un 20 %"),
    ],
)
def test_una_tabla_mal_cargada_falla(camino, factor, motivo):
    """Si esto pasara con la tabla rota, el test de doctrina no mediria nada."""
    mala = _tabla_corrompida(camino, factor)
    nuestros, _, discordancias = _clasificar_corpus(mala)
    proporcion = _proporciones(nuestros)
    # Ojo: `bool(discordancias)` NO sirve como criterio, porque el corpus ya
    # tiene 3 discordancias conocidas con la tabla buena. Lo que tiene que
    # aparecer son discordancias NUEVAS.
    nuevas = set(discordancias) - DISCORDANCIAS_CONOCIDAS
    roto = bool(nuevas) or proporcion["amarillo"] <= 0.90
    assert roto, f"{motivo}: la tabla corrompida paso el test igual ({proporcion})"
