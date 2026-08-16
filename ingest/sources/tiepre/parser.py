"""Parseo del CSV horario `tiepre` del SMN.

Formato real, verificado el 2026-08-16 (10 campos separados por `;`, sin
encabezado, encoding latin-1):

    Pehuajó;15-agosto-2026;21:00;Cubierto con lluvia;300 mts;13;No se calcula; 97;Noreste  5;1002.5 /

     1 estación        6 temperatura °C
     2 fecha           7 sensación térmica (`No se calcula` en el 75 % de las filas)
     3 hora ART        8 humedad relativa %
     4 estado del tiempo (texto)   9 viento: `Dirección  velocidad` en km/h
     5 visibilidad (unidades MIXTAS)   10 presión hPa, cerrada con ` / `

Lo que importa de acá y no existe en ninguna otra fuente argentina:

* **Campo 4**, el estado del tiempo, trae `niebla`, `neblina`, `humo`,
  `polvo en suspensión`, `nevada` y `ventisca baja`: el mecanismo físico
  concreto por el que un foco de calor o una tormenta terminan cortando una
  ruta.
* **Campo 5**, la visibilidad, es la única visibilidad OBSERVADA del país.

Las dos trampas del formato:

* La visibilidad viene en **metros o kilómetros según la fila** (`300 mts`,
  `1.0 km`, `45 km`) y además con la forma `Menor a 100 mts`. Asumir una unidad
  convierte 300 m de niebla cerrada en 300 km de visibilidad perfecta, que es
  el peor error posible: invierte el signo de la señal.
* El viento es `Dirección  velocidad` con dos casos sin número: `Calma` (que es
  0 km/h, no un dato ausente) y `Direcciones Variables`.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from sources.tiepre.cliente import parsear_momento

log = logging.getLogger(__name__)

CAMPOS = 10

# Visibilidad. `Menor a 100 mts` se toma como 100: es una COTA SUPERIOR (la real
# es menor), así que cualquier umbral del tipo "visibilidad < X" se dispara
# igual. El texto original no se pierde: el archivo entero queda en
# `raw_documents`.
PATRON_VISIBILIDAD = re.compile(
    r"^(?:menor\s+a\s+)?([\d.,]+)\s*(km|kms|mts?|m)\.?$", re.IGNORECASE
)

# Viento: dirección (una o más palabras) y opcionalmente la velocidad.
PATRON_VIENTO = re.compile(r"^(.*?)\s*(\d+(?:[.,]\d+)?)?$")

CALMA = "calma"

# Fenómenos del campo 4 que reducen la visibilidad. Se normaliza sin acentos
# para no depender del encoding ni de cómo escriba el SMN "suspensión".
FENOMENOS_VISIBILIDAD = {
    "niebla": "niebla",
    "neblina": "neblina",
    "humo": "humo",
    "polvo en suspension": "polvo",
    "polvo": "polvo",
    "ventisca": "ventisca",
    "nevada": "nevada",
    "cielo invisible": "cielo_invisible",
}


@dataclass
class Medicion:
    """Una fila del archivo, ya normalizada. Sin coordenadas todavía."""

    estacion: str
    medido_en: datetime
    estado_tiempo: str
    visibilidad_m: float | None
    temperatura_c: float | None
    humedad_pct: float | None
    viento_kmh: float | None
    viento_direccion: str | None
    presion_hpa: float | None

    @property
    def fenomenos(self) -> list[str]:
        """Fenómenos de visibilidad nombrados en el estado del tiempo."""
        plano = sin_acentos(self.estado_tiempo).lower()
        vistos = []
        for aguja, etiqueta in FENOMENOS_VISIBILIDAD.items():
            if aguja in plano and etiqueta not in vistos:
                vistos.append(etiqueta)
        return vistos


def sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _numero(bruto: str) -> float | None:
    texto = (bruto or "").strip().replace(",", ".")
    if not texto:
        return None
    try:
        return float(texto)
    except ValueError:
        return None


def parsear_visibilidad(bruto: str) -> float | None:
    """`'300 mts'`, `'1.0 km'`, `'Menor a 100 mts'` -> metros."""
    texto = (bruto or "").strip()
    if not texto:
        return None
    m = PATRON_VISIBILIDAD.match(texto)
    if m is None:
        log.warning("tiepre: visibilidad que no se entiende: %r", texto)
        return None
    valor = _numero(m.group(1))
    if valor is None:
        return None
    unidad = m.group(2).lower()
    return round(valor * 1000.0, 1) if unidad.startswith("km") else round(valor, 1)


def parsear_viento(bruto: str) -> tuple[float | None, str | None]:
    """`'Noreste  5'` -> (5.0, 'Noreste'); `'Calma'` -> (0.0, 'Calma')."""
    texto = " ".join((bruto or "").split())
    if not texto:
        return None, None
    if sin_acentos(texto).lower().startswith(CALMA):
        # Calma es un dato, no un hueco: 0 km/h medidos.
        return 0.0, "Calma"
    m = PATRON_VIENTO.match(texto)
    if m is None:
        return None, texto
    direccion = (m.group(1) or "").strip() or None
    return _numero(m.group(2) or ""), direccion


def parsear_linea(linea: str) -> Medicion | None:
    """Una línea del archivo -> `Medicion`. `None` si la línea no sirve."""
    cruda = linea.strip()
    if not cruda:
        return None
    # El último campo cierra con ` / `: es un separador de fin de registro del
    # SMN, no parte de la presión.
    cruda = cruda.rstrip("/ ").rstrip()
    partes = [p.strip() for p in cruda.split(";")]
    if len(partes) < CAMPOS - 1:
        log.warning("tiepre: línea con %d campos, se saltea: %r", len(partes), linea[:80])
        return None

    estacion = partes[0]
    if not estacion:
        return None
    try:
        medido_en = parsear_momento(partes[1], partes[2])
    except ValueError as exc:
        log.warning("tiepre: %s (estación %s), se saltea", exc, estacion)
        return None

    viento_kmh, direccion = parsear_viento(partes[8] if len(partes) > 8 else "")
    return Medicion(
        estacion=estacion,
        medido_en=medido_en,
        estado_tiempo=partes[3],
        visibilidad_m=parsear_visibilidad(partes[4]),
        temperatura_c=_numero(partes[5]),
        humedad_pct=_numero(partes[7]) if len(partes) > 7 else None,
        viento_kmh=viento_kmh,
        viento_direccion=direccion,
        presion_hpa=_numero(partes[9]) if len(partes) > 9 else None,
    )


def parsear_archivo(texto: str) -> list[Medicion]:
    mediciones = []
    for linea in (texto or "").splitlines():
        medicion = parsear_linea(linea)
        if medicion is not None:
            mediciones.append(medicion)
    return mediciones
