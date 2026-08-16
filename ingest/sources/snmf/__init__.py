"""Fuego: incendios reportados por el SNMF y focos de calor satelitales.

Dos fuentes en la misma carpeta porque son el mismo tema y comparten config,
pero NO son la misma clase de dato (ver `FUENTE.md`):

- `snmf` (`incendios.FuenteSnmf`): un incendio que alguien del sistema federal
  de manejo del fuego reporto. Es un HECHO: pipeline normal.
- `focos_viirs` (`focos.FuenteFocosViirs`): un pixel caliente que vio un
  satelite. Es una MEDICION: va a `focos_calor` y no genera observaciones.

Mismo precedente que `sources/pasos`, que agrupa `pasos_ar`, `pasos_gna` y
`pasos_cl`.
"""

from sources.snmf.config import cargar_config
from sources.snmf.focos import FuenteFocosViirs
from sources.snmf.incendios import FuenteSnmf

__all__ = ["FuenteFocosViirs", "FuenteSnmf", "cargar_config"]
