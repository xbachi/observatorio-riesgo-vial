"""Resolucion de capas de la CONAE: nombre de capa -> dia que representa.

POR QUE ESTE MODULO EXISTE
--------------------------
Las capas de la CONAE terminan en `_1` .. `_7`. Ese sufijo NO es un
identificador: es una posicion en una ventana movil de los ultimos siete dias,
y ROTA todos los dias. `DSS_MSM_1` es el 14 de agosto hoy y va a ser el 15
mañana.

Y no rota parejo. Medido el 2026-08-16 en el GetCapabilities real:

    MHS_GPMIMERG_APIDIARIO_1   -> 2026-08-15   (el dia anterior, como se espera)
    MHS_GPMIMERG_CNDINAMICO_1  -> 2025-05-25   (¡quince meses atras!)
    MHS_GPMIMERG_CNDINAMICO_2  -> 2026-08-15   (el dia anterior)

O sea que en la capa de Numero de Curva el `_1` apunta a un mapa viejo y el dato
fresco esta en el `_2`. Cualquier codigo que asuma "el _1 es el mas nuevo"
guardaria un dato de hace mas de un año creyendo que es de ayer, y lo peor es
que no fallaria: guardaria un numero perfectamente plausible.

Por eso la fecha se lee SIEMPRE del `<Title>` de GetCapabilities y la capa se
elige por fecha, nunca por sufijo.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

log = logging.getLogger(__name__)

NS_WMS = {"wms": "http://www.opengis.net/wms"}

# Las fechas vienen en el titulo en ISO: "API Diario 2026-08-15",
# "Percentiles del API Semanal 2026-08-09 al 2026-08-15",
# "Humedad del Perfil de Suelo hasta 50cm krigeado 2026-08-14".
_FECHA = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


@dataclass(frozen=True)
class Capa:
    """Una capa WMS con el dia (o el rango de dias) que representa."""

    nombre: str
    titulo: str
    desde: date
    hasta: date

    @property
    def fecha(self) -> date:
        """El dia que representa la capa: el ultimo del rango."""
        return self.hasta


def parsear_capacidades(xml: str) -> list[Capa]:
    """Todas las capas con `Name` y al menos una fecha en el `Title`."""
    raiz = ET.fromstring(xml)
    capas: list[Capa] = []
    for nodo in raiz.iter():
        if not nodo.tag.endswith("}Layer"):
            continue
        nombre = nodo.find("wms:Name", NS_WMS)
        titulo = nodo.find("wms:Title", NS_WMS)
        if nombre is None or not nombre.text or titulo is None or not titulo.text:
            continue
        fechas = [
            date(int(a), int(m), int(d)) for a, m, d in _FECHA.findall(titulo.text)
        ]
        if not fechas:
            # Capas de agrupacion o capas sin fecha: no son productos diarios.
            continue
        capas.append(
            Capa(
                nombre=nombre.text,
                titulo=titulo.text,
                desde=min(fechas),
                hasta=max(fechas),
            )
        )
    return capas


def elegir(capas: list[Capa], patron: str, fecha: date | None = None) -> Capa | None:
    """La capa de la familia `patron` para `fecha` (o la mas reciente).

    `patron` es una expresion regular contra el NOMBRE de la capa. Se usa
    regex y no un prefijo literal porque el nombre de la familia de
    inundaciones lleva adentro el satelite y ESE CAMBIA: en el servicio
    conviven hoy `...GOES16_VIIRS-VIIRS-ABI_SND_*` (congelada en 2025-06) y
    `...GOES19_VIIRS-VIIRS-ABI_SND_*` (viva). Atarse al nombre completo seria
    atarse al satelite que la NOAA tenga operativo, y ya cambio una vez.
    """
    rx = re.compile(patron)
    candidatas = [c for c in capas if rx.search(c.nombre)]
    if not candidatas:
        return None
    if fecha is not None:
        exactas = [c for c in candidatas if c.fecha == fecha]
        return max(exactas, key=lambda c: c.nombre) if exactas else None
    return max(candidatas, key=lambda c: (c.fecha, c.nombre))
