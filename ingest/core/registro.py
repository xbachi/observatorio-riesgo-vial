"""Registro de fuentes implementadas.

Se completa a medida que se implementan las fuentes (etapas 3, 5, 6, 7, 8).
"""

from __future__ import annotations

from core.runner import FuenteBase
from sources.tomtom.fuente import FuenteTomTom


class FuenteNoImplementada(Exception):
    """La fuente existe en `sources` pero todavía no tiene scraper/cliente."""


FUENTES: dict[str, type[FuenteBase]] = {
    "tomtom": FuenteTomTom,
}


def obtener_fuente(clave: str) -> type[FuenteBase]:
    clase = FUENTES.get(clave)
    if clase is None:
        raise FuenteNoImplementada(f"fuente no implementada: {clave}")
    return clase


def fuentes_implementadas() -> list[str]:
    return sorted(FUENTES)
