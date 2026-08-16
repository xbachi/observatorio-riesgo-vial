"""Registro de fuentes implementadas.

Se completa a medida que se implementan las fuentes (etapas 3, 5, 6, 7, 8).
"""

from __future__ import annotations

from core.runner import FuenteBase
from sources.ana.fuente import FuenteAna
from sources.aparcaderos.fuente import FuenteAparcaderos
from sources.clima.fuente import FuenteClima
from sources.dvba.fuente import FuenteDvba
from sources.fadeeac.fuente import FuenteFadeeac
from sources.ina.fuente import FuenteIna
from sources.inundacion.fuente import FuenteInundacion
from sources.medios.fuente import FuenteMedios
from sources.pasos.ar import FuentePasosAr
from sources.pasos.cl import FuentePasosCl
from sources.pasos.gna import FuentePasosGna
from sources.provincias.cordoba.fuente import FuenteVialidadCordoba
from sources.ruta0.fuente import FuenteRuta0
from sources.rutas_ra.fuente import FuenteRutasRA
from sources.shn.fuente import FuenteShn
from sources.smn.fuente import FuenteSmnAlertas
from sources.snmf.focos import FuenteFocosViirs
from sources.snmf.incendios import FuenteSnmf
from sources.tiepre.fuente import FuenteTiepre
from sources.tomtom.fuente import FuenteTomTom
from sources.vialidad_nacional.fuente import FuenteVialidadNacional


class FuenteNoImplementada(Exception):
    """La fuente existe en `sources` pero todavía no tiene scraper/cliente."""


FUENTES: dict[str, type[FuenteBase]] = {
    "ana": FuenteAna,
    "aparcaderos": FuenteAparcaderos,
    "clima": FuenteClima,
    "dvba": FuenteDvba,
    "fadeeac": FuenteFadeeac,
    "ina": FuenteIna,
    "inundacion": FuenteInundacion,
    "medios": FuenteMedios,
    "pasos_ar": FuentePasosAr,
    "pasos_cl": FuentePasosCl,
    "pasos_gna": FuentePasosGna,
    "ruta0": FuenteRuta0,
    "rutas_ra": FuenteRutasRA,
    # Unica fuente que CANCELA sus propias alertas: el CESE de CAP cierra el
    # evento en vez de dejarlo vencer por silencio (ver sources/shn/FUENTE.md).
    "shn": FuenteShn,
    "smn_alertas": FuenteSmnAlertas,
    # Fuego (ver sources/snmf/FUENTE.md): `snmf` son incendios REPORTADOS y
    # generan eventos; `focos_viirs` son MEDICIONES satelitales y solo escriben
    # en `focos_calor`.
    "focos_viirs": FuenteFocosViirs,
    "snmf": FuenteSnmf,
    "tiepre": FuenteTiepre,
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
