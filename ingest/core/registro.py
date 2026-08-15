"""Registro de fuentes implementadas.

Se completa a medida que se implementan las fuentes (etapas 3, 5, 6, 7, 8).
"""

from __future__ import annotations

from core.runner import FuenteBase
from sources.clima.fuente import FuenteClima
from sources.medios.fuente import FuenteMedios
from sources.provincias.cordoba.fuente import FuenteVialidadCordoba
from sources.rutas_ra.fuente import FuenteRutasRA
from sources.smn.fuente import FuenteSmnAlertas
from sources.tomtom.fuente import FuenteTomTom
from sources.vialidad_nacional.fuente import FuenteVialidadNacional


class FuenteNoImplementada(Exception):
    """La fuente existe en `sources` pero todavía no tiene scraper/cliente."""


FUENTES: dict[str, type[FuenteBase]] = {
    "clima": FuenteClima,
    "medios": FuenteMedios,
    "rutas_ra": FuenteRutasRA,
    "smn_alertas": FuenteSmnAlertas,
    "tomtom": FuenteTomTom,
    "vialidad_nacional": FuenteVialidadNacional,
    "vialidad_cordoba": FuenteVialidadCordoba,
}


def obtener_fuente(clave: str) -> type[FuenteBase]:
    clase = FUENTES.get(clave)
    if clase is None:
        raise FuenteNoImplementada(f"fuente no implementada: {clave}")
    return clase


def fuentes_implementadas() -> list[str]:
    return sorted(FUENTES)
