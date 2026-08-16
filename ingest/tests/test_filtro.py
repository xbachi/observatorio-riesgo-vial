"""Tests del filtro barato de notas de medios (funcion pura, sin red ni LLM)."""

from __future__ import annotations

from sources.medios.filtro import (
    cargar_alias,
    normalizar,
    pasa_filtro,
    rutas_en_texto,
    terminos_de_ruta,
)

# Las palabras clave y los alias literales son los de `config/medios.yaml`
# (recortados). La red nacional entra sola desde `config/alias_rutas.yaml`.
PALABRAS = ["corte", "piquete", "ruta", "accidente", "anegad", "manifestaci", "autopista",
            "vuelco", "choque"]
RUTAS = terminos_de_ruta("RN9") + terminos_de_ruta("RN33") + ["panamericana"]


def _pasa(titulo: str, texto: str = "") -> bool:
    return pasa_filtro(titulo, texto, PALABRAS, RUTAS)[0]


def _rutas(texto: str) -> list[str]:
    return rutas_en_texto(normalizar(texto))


# --------------------------------------------------------------- regla general


def test_ruta_mas_palabra_clave_pasa():
    assert _pasa("Corte total en la RN9 a la altura de Cañada de Gómez")


def test_dos_palabras_clave_sin_ruta_no_pasan():
    # Antes alcanzaba con dos palabras clave. Ya no: sin ruta no se paga Haiku.
    assert not _pasa("Piquete y corte de tránsito frente al municipio")


def test_una_sola_palabra_clave_generica_no_pasa():
    assert not _pasa("Un accidente doméstico dejó a un vecino internado")


def test_sin_palabras_clave_no_pasa():
    assert not _pasa("El municipio inauguró la nueva plaza del barrio Alberdi")


def test_normaliza_tildes_y_mayusculas():
    # "MANIFESTACIÓN" -> prefijo "manifestaci"; "Anegada" -> "anegad".
    assert _pasa("MANIFESTACIÓN en la Panamericana", "La traza quedó anegada")
    assert normalizar("  Córdoba   ROSARIO ") == "cordoba rosario"


def test_ruta_9_no_matchea_ruta_90():
    # Sin la guarda de digito final, "ruta 90" activaria el termino "ruta 9".
    pasa, coincidencias = pasa_filtro("Accidente en la ruta 90", "", PALABRAS, RUTAS)
    assert "ruta 9" not in coincidencias
    # Y la RN90 no existe, asi que tampoco entra por la red nacional.
    assert not pasa


def test_el_cuerpo_tambien_cuenta():
    assert _pasa("Reclamo de productores", "Cortaron la RN 33 con un piquete desde la mañana")


# ---------------------------------------------- ruido urbano que antes se pagaba


def test_choque_mas_accidente_en_esquina_urbana_no_pasa():
    assert not _pasa(
        "Accidente en barrio Sur: una mujer fue trasladada tras un choque entre una moto y un auto"
    )


def test_cortes_de_calles_por_un_evento_no_pasan():
    assert not _pasa("Fin de semana largo: todos los cortes de calles, desvíos y cambios")


def test_mencion_de_ruta_sin_hecho_vial_no_pasa():
    # "ruta" es palabra clave y termino de ruta a la vez: sola no alcanza.
    assert not _pasa("Don Cesario subastará más de 200 animales",
                     "La cabaña está en el kilómetro 395,5 de la ruta nacional 35")


# ------------------------------------- red nacional: lo que el filtro viejo perdía
# La lista vieja solo conocia RN9, RN33, RN35, RN8, RN7 y RN3. Estos casos tienen
# una sola palabra clave, asi que tampoco entraban por la rama de dos palabras.


def test_vuelco_en_rn12_pasa():
    assert _pasa("Vuelco de un camión cargado con soja en la RN12")


def test_derrumbe_en_la_ruta_40_pasa():
    assert _pasa("Derrumbe sobre la ruta 40 en la Cuesta de Miranda")


def test_nieve_obliga_a_cerrar_la_rn40_pasa():
    assert _pasa("Nieve y hielo obligan a cerrar la RN 40 al sur de Bariloche")


def test_ruta_nacional_14_pasa():
    assert _pasa("Bloquean la Ruta Nacional 14 a la altura de Gualeguaychú")


def test_rutas_nacionales_del_pais_se_reconocen():
    for texto, esperada in (
        ("corte en la RN40", "rn40"),
        ("corte en la ruta 14", "rn14"),
        ("corte en la Ruta Nacional N° 12", "rn12"),
        ("corte en la ruta 34", "rn34"),
        ("corte en la R.N. 22", "rn22"),
        ("corte en la ruta nacional 226", "rn226"),
        ("corte en la ruta 237", "rn237"),
    ):
        assert esperada in _rutas(texto), texto


def test_la_red_nacional_del_yaml_sale_de_la_base():
    numeros = cargar_alias()["numeros_rn"]
    # 85 rutas nacionales en red_vial + mojones_km; la RN2 no existe.
    assert len(numeros) == 85
    assert "40" in numeros and "14" in numeros and "237" in numeros
    assert "2" not in numeros


# ------------------------------------------------- falsos positivos del alias corto


def test_ruta_2_no_es_ruta_nacional():
    # La RN2 no existe. Solo entra escrita como provincial.
    assert _rutas("choque en la ruta 2") == []
    assert "rp2" in _rutas("choque en la ruta provincial 2")


def test_la_40_como_linea_de_colectivo_no_es_ruta():
    assert _rutas("Choque de la línea 40 en pleno centro de la ciudad") == []


def test_la_40_como_edicion_no_es_ruta():
    assert _rutas("Se viene la 40 edición de la fiesta del pueblo") == []


def test_la_40_con_contexto_vial_si_es_ruta():
    assert "rn40" in _rutas("Hay un corte en la 40, a la altura del km 2.300")


def test_numero_suelto_no_dispara():
    assert _rutas("El precio subió a 40 pesos y la asistencia fue de 12 personas") == []
    assert not _pasa("Accidente laboral: cayó de un andamio de 12 metros")


# ------------------------------------------------------ formas de escribir la ruta


def test_variantes_de_escritura_de_la_misma_ruta():
    for texto in ("RN 40", "RN40", "R.N. 40", "ruta nacional 40", "Ruta Nacional N° 40", "ruta 40"):
        assert "rn40" in _rutas(f"corte en la {texto} por obras"), texto


def test_autopistas_con_nombre_propio():
    assert "general paz" in _rutas("Choque en la General Paz a la altura de Liniers")
    assert "autopista a cordoba" in _rutas("Mal estado de la autopista a Córdoba")
    assert "panamericana" in _rutas("Demoras en la Panamericana ramal Pilar")


def test_autovia_con_numero():
    assert "au19" in _rutas("Tragedia en la autovía 19")


def test_incluir_red_nacional_false_vuelve_al_alcance_de_la_lista():
    pasa, _ = pasa_filtro("Vuelco en la RN12", "", PALABRAS, RUTAS, incluir_red_nacional=False)
    assert not pasa
