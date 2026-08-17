"""Reglas de umbral de `pna`, puras y sin red ni base.

La capa `DSIG_Altura_Rios` publica el umbral OFICIAL (`alerta`, `evacuacion`)
embebido en la misma fila que el registro, a diferencia de `estaciones_hidro`
donde el umbral vive en un catálogo aparte de la medición. Estas funciones son
la única lectura que hace el observatorio de ese umbral: `sources/pna/fuente.py`
sólo persiste los números crudos en `alturas_pna`, nunca clasifica.

Documentadas para el motor (futuro consumidor), no cableadas todavía en
`core/probabilidad.py`.
"""

from __future__ import annotations

from typing import Literal

NivelPna = Literal["evacuacion", "alerta", "normal", "contradicha"]
Tendencia = Literal["crece", "baja", "permanece"]


def clasificar_nivel(
    registro: float | None,
    alerta: float | None,
    evacuacion: float | None,
) -> NivelPna | None:
    """Clasifica un `registro` contra su umbral de puerto.

    Reglas, en este orden:
    - `alerta > evacuacion` -> `"contradicha"`. El umbral del puerto es
      inconsistente (evacuación por debajo de alerta): no se elige uno de
      los dos, se avisa. Se chequea PRIMERO y sin mirar `registro`, porque
      un umbral contradictorio no deja de serlo según dónde caiga el dato.
    - `registro >= evacuacion` -> `"evacuacion"`.
    - `registro >= alerta` -> `"alerta"`.
    - si no, `"normal"`.

    `None` si falta `registro` (sin lectura no hay nada que clasificar; que
    falte alerta/evacuacion sí se puede clasificar con lo que haya: un puerto
    sin `evacuacion` publicada todavía puede compararse contra `alerta`).
    """
    if registro is None:
        return None
    if alerta is not None and evacuacion is not None and alerta > evacuacion:
        return "contradicha"
    if evacuacion is not None and registro >= evacuacion:
        return "evacuacion"
    if alerta is not None and registro >= alerta:
        return "alerta"
    return "normal"


def tendencia(registro: float | None, registro_precedente: float | None) -> Tendencia | None:
    """Signo de `registro - registro_precedente`.

    Se informa APARTE del `estado` que ya publica PNA (CRECE/BAJA/ESTAC./S/E.,
    guardado tal cual en `alturas_pna.estado_pna`): es una segunda lectura
    independiente, no una traducción de la primera. `None` si falta cualquiera
    de los dos valores.
    """
    if registro is None or registro_precedente is None:
        return None
    diferencia = registro - registro_precedente
    if diferencia > 0:
        return "crece"
    if diferencia < 0:
        return "baja"
    return "permanece"


__all__ = ["NivelPna", "Tendencia", "clasificar_nivel", "tendencia"]
