"""Traduccion del vocabulario de TomTom al modelo del observatorio.

La tabla completa y el porque de cada decision estan en MAPEO.md.
"""

from __future__ import annotations

import logging
import re
import unicodedata

from core.modelos import Severidad, TipoEvento

log = logging.getLogger(__name__)

# iconCategory -> tipo de evento del observatorio.
# Ojo: 6 (Jam / congestion) NO es un corte: es demora, se registra como `otro`.
TIPO_POR_ICONO: dict[int, TipoEvento] = {
    0: TipoEvento.OTRO,                    # Unknown
    1: TipoEvento.ACCIDENTE,               # Accident
    2: TipoEvento.VISIBILIDAD_REDUCIDA,    # Fog
    3: TipoEvento.OTRO,                    # Dangerous Conditions
    4: TipoEvento.OTRO,                    # Rain (lluvia, no agua sobre calzada)
    5: TipoEvento.NIEVE_HIELO,             # Ice
    6: TipoEvento.OTRO,                    # Jam (congestion)
    7: TipoEvento.CORTE_PARCIAL,           # Lane Closed
    8: TipoEvento.CORTE_TOTAL,             # Road Closed
    9: TipoEvento.OBRA,                    # Road Works
    10: TipoEvento.VIENTO_FUERTE,          # Wind
    11: TipoEvento.AGUA_SOBRE_CALZADA,     # Flooding
    14: TipoEvento.OTRO,                   # Broken Down Vehicle
}

# Causa que agregamos cuando el tipo por si solo pierde informacion.
CAUSA_POR_ICONO: dict[int, str] = {
    0: "desconocido",
    3: "condiciones peligrosas",
    4: "lluvia",
    6: "congestion",
    14: "vehiculo averiado",
}

# magnitudeOfDelay -> severidad. 4 = "Undefined": hay demora pero TomTom no la
# cuantifica, asi que le damos el valor del medio en vez de la minima.
SEVERIDAD_POR_MAGNITUD: dict[int, Severidad] = {
    0: Severidad.BAJA,    # Unknown
    1: Severidad.BAJA,    # Minor
    2: Severidad.MEDIA,   # Moderate
    3: Severidad.ALTA,    # Major
    4: Severidad.MEDIA,   # Undefined
}

# probabilityOfOccurrence -> probabilidad de ocurrencia en [0, 1].
# Las cuatro etiquetas son el vocabulario cerrado de la API. No hay entrada para
# "ausente" a proposito: ausencia de dato no es una probabilidad (ver
# `mapear_probabilidad_ocurrencia`).
PROBABILIDAD_POR_ETIQUETA: dict[str, float] = {
    "certain": 1.0,
    "probable": 0.8,
    "risk_of": 0.6,
    "improbable": 0.4,
}

_ORDEN_SEVERIDAD = [Severidad.BAJA, Severidad.MEDIA, Severidad.ALTA, Severidad.CRITICA]

# Palabras que convierten "lluvia" (icono 4) en agua sobre la calzada.
_RE_INUNDACION = re.compile(r"inundac|anegam|anegad|agua\s+sobre|calzada\s+inundada")


def _sin_tildes(texto: str) -> str:
    normal = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in normal if unicodedata.category(c) != "Mn")


def mapear_tipo(icon_category: int | None, descripcion: str | None = None) -> TipoEvento:
    """iconCategory -> `tipo_evento`.

    Unico caso donde miramos el texto: el icono 4 (lluvia) pasa a
    `agua_sobre_calzada` solo si la descripcion habla de inundacion o
    anegamiento. Sin esa evidencia, la lluvia no es un evento de calzada.
    """
    try:
        icono = int(icon_category)
    except (TypeError, ValueError):
        icono = 0
    if icono == 4 and descripcion and _RE_INUNDACION.search(_sin_tildes(descripcion)):
        return TipoEvento.AGUA_SOBRE_CALZADA
    return TIPO_POR_ICONO.get(icono, TipoEvento.OTRO)


def mapear_severidad(magnitude_of_delay: int | None, tipo: TipoEvento) -> Severidad:
    """magnitudeOfDelay -> `severidad`, con piso `alta` para los cortes totales.

    `critica` no se asigna nunca automaticamente: la reservamos para revision
    humana o para el cruce con otras fuentes.
    """
    try:
        magnitud = int(magnitude_of_delay)
    except (TypeError, ValueError):
        magnitud = 0
    severidad = SEVERIDAD_POR_MAGNITUD.get(magnitud, Severidad.BAJA)
    if tipo == TipoEvento.CORTE_TOTAL:
        severidad = max(severidad, Severidad.ALTA, key=_ORDEN_SEVERIDAD.index)
    return severidad


def mapear_probabilidad_ocurrencia(probability_of_occurrence: str | None) -> float | None:
    """`probabilityOfOccurrence` -> probabilidad en [0, 1]. `None` si no viene.

    **No es la confianza de la extraccion.** Es la probabilidad de que el hecho
    ocurra y entra al calculo de confianza del evento como FACTOR
    MULTIPLICATIVO (`core/confianza.calcular_confianza`, habilitado por la lista
    `fuentes_probabilidad_ocurrencia` de `config/confianza.yaml`). Hoy viaja en
    `observations.confianza_extraccion` por falta de campo propio.

    Por eso el campo ausente devuelve `None` y no un valor del medio: si la API
    no manda `probabilityOfOccurrence` no sabemos nada, y devolver 0.6 le comia
    un 40% de confianza a un evento que TomTom nunca puso en duda (caso real:
    obs 1141 "Ruta cerrada por anegamiento" -> evento 982 con 0.36 en vez de
    0.60). Ausencia de dato != probabilidad media; campo ausente => `null`
    (regla de CLAUDE.md) y la multiplicacion no se aplica.

    Una etiqueta fuera del vocabulario tampoco se convierte en 0.6, por el mismo
    motivo: se loguea y va a `null`.
    """
    if not probability_of_occurrence:
        return None
    etiqueta = str(probability_of_occurrence).strip().lower()
    valor = PROBABILIDAD_POR_ETIQUETA.get(etiqueta)
    if valor is None:
        log.warning(
            "tomtom: probabilityOfOccurrence desconocido %r, queda en null",
            probability_of_occurrence,
        )
    return valor


def causa_por_icono(icon_category: int | None) -> str | None:
    """Causa fija por icono, para los que caen en `otro` y perderian el detalle."""
    try:
        return CAUSA_POR_ICONO.get(int(icon_category))
    except (TypeError, ValueError):
        return CAUSA_POR_ICONO.get(0)
