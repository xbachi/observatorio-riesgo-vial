"""Parseo numérico compartido por `sources/orsep` (catálogo + medición).

La capa `ORSEP_Presas` mezcla, en el MISMO campo, números planos (`154.9`),
strings con coma decimal (`"220,26"`) y dos centinelas de ausencia de dato
(`"S/D"` = sin dato, `"N/C"` = no corresponde) -- verificado 2026-08-17 sobre
las 21 filas reales. Puro, sin red ni base.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Centinelas de ausencia de dato observados en la capa. Ninguno de los dos es
# `0` ni una lectura real: se traducen a `None`, igual que un campo ausente.
CENTINELAS = {"s/d", "n/c", ""}


def numero(valor) -> float | None:
    """`154.9` / `"220,26"` / `"S/D"` / `"N/C"` / `None` -> `float | None`.

    No se distingue "sin dato" (`S/D`) de "no corresponde" (`N/C`) en el
    número: la distinción categórica se conserva aparte, en el campo `estado`
    de `niveles_presa` (texto crudo), que sí guarda el centinela tal cual.
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip()
    if texto.lower() in CENTINELAS:
        return None
    try:
        return float(texto.replace(",", "."))
    except ValueError:
        log.warning("orsep: valor numérico ilegible %r", valor)
        return None


def texto(valor) -> str | None:
    if valor is None:
        return None
    valor = str(valor).strip()
    return valor or None


__all__ = ["CENTINELAS", "numero", "texto"]
