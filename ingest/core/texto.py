"""Extraccion conservadora de km y sentido desde texto libre.

Regla dura del proyecto (ver CLAUDE.md): **nunca inferir kilometros**. Estas
funciones solo devuelven algo cuando el texto lo dice explicitamente; ante la
duda devuelven None.
"""

from __future__ import annotations

import re

from core.modelos import Sentido

# "km", "km.", "Km", "kilometro", "kilómetros"
_KM = r"(?:km\.?|kil[oó]metros?)"
_NUM = r"(\d{1,4}(?:[.,]\d+)?)"

# "km 95 al km 107", "kilómetro 40 a 55", "km 12 y km 18"
_RE_RANGO_KM = re.compile(
    rf"{_KM}\s*{_NUM}\s*(?:a|al|hasta|y)\s+(?:{_KM}\s*)?{_NUM}",
    re.IGNORECASE,
)
# "kilómetro 692"
_RE_KM = re.compile(rf"{_KM}\s*{_NUM}", re.IGNORECASE)

_RE_SENTIDO = re.compile(r"SENTIDO\s+(ASCENDENTE|DESCENDENTE|AMBOS)", re.IGNORECASE)

_SENTIDOS = {
    "ASCENDENTE": Sentido.ASCENDENTE,
    "DESCENDENTE": Sentido.DESCENDENTE,
    "AMBOS": Sentido.AMBOS,
}


def _a_float(valor: str) -> float:
    return float(valor.replace(".", "").replace(",", ".") if "," in valor else valor)


def kms_en_texto(texto: str | None) -> tuple[float | None, float | None]:
    """(km_desde, km_hasta) si el texto los dice; si no, (None, None).

    Un km suelto devuelve el mismo valor en ambos extremos. Si el rango viene
    al reves se ordena, para no violar la validacion de `Observacion`.
    """
    if not texto:
        return None, None

    m = _RE_RANGO_KM.search(texto)
    if m:
        desde, hasta = _a_float(m.group(1)), _a_float(m.group(2))
        return (desde, hasta) if desde <= hasta else (hasta, desde)

    m = _RE_KM.search(texto)
    if m:
        unico = _a_float(m.group(1))
        return unico, unico

    return None, None


def sentido_en_texto(texto: str | None) -> Sentido:
    """`SENTIDO DESCENDENTE` -> Sentido.DESCENDENTE. Si no aparece, DESCONOCIDO."""
    if texto:
        m = _RE_SENTIDO.search(texto)
        if m:
            return _SENTIDOS[m.group(1).upper()]
    return Sentido.DESCONOCIDO


def sin_html(valor: str | None) -> str:
    """Saca tags HTML y normaliza espacios. Devuelve '' si no hay nada."""
    if not valor:
        return ""
    return " ".join(re.sub(r"<[^>]+>", " ", valor).split())
