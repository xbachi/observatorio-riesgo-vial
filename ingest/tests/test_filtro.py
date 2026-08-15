"""Tests del filtro barato de notas de medios (funcion pura, sin red ni LLM)."""

from __future__ import annotations

from sources.medios.filtro import normalizar, pasa_filtro, terminos_de_ruta

PALABRAS = ["corte", "piquete", "ruta", "accidente", "anegad", "manifestaci", "autopista"]
RUTAS = terminos_de_ruta("RN9") + terminos_de_ruta("RN33") + ["panamericana"]


def _pasa(titulo: str, texto: str = "") -> bool:
    return pasa_filtro(titulo, texto, PALABRAS, RUTAS)[0]


def test_ruta_mas_palabra_clave_pasa():
    assert _pasa("Corte total en la RN9 a la altura de Cañada de Gómez")


def test_dos_palabras_clave_sin_ruta_pasan():
    assert _pasa("Piquete y corte de tránsito frente al municipio")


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
    # Igual pasa por "accidente" + "ruta", que es la regla de dos palabras clave.
    assert pasa


def test_el_cuerpo_tambien_cuenta():
    assert _pasa("Reclamo de productores", "Cortaron la RN 33 con un piquete desde la mañana")
