"""Lectura de `ingest/config/focos_calor.yaml`.

Modulo aparte y no una constante en cada fuente porque las dos lo leen y porque
el radio de cercania a la red vial es una decision de producto (cuanto disco se
paga por cuanta cobertura), no un detalle del scraper.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from core.db import DIR_INGEST

ARCHIVO = DIR_INGEST / "config" / "focos_calor.yaml"


class ConfigFocosInvalida(ValueError):
    """El YAML existe pero le falta algo que el scraper necesita.

    Se falla fuerte a proposito: un radio ausente que degrade a un default
    escondido en el codigo significaria guardar (o tirar) focos por un motivo
    que no esta escrito en ningun lado.
    """


CLAVES_FOCOS = (
    "bbox",
    "radio_red_vial_m",
    "ventana_inicial_horas",
    "ventana_maxima_horas",
    "solape_horas",
    "max_paginas",
)
CLAVES_BBOX = ("lon_min", "lat_min", "lon_max", "lat_max")


def cargar_config(archivo: Path | None = None) -> dict:
    """Devuelve el YAML validado. Levanta `ConfigFocosInvalida` si falta algo."""
    ruta = archivo or ARCHIVO
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}

    focos = datos.get("focos")
    if not isinstance(focos, dict):
        raise ConfigFocosInvalida(f"{ruta}: falta la seccion `focos`")
    faltantes = [c for c in CLAVES_FOCOS if focos.get(c) is None]
    if faltantes:
        raise ConfigFocosInvalida(f"{ruta}: faltan claves en `focos`: {', '.join(faltantes)}")
    bbox = focos["bbox"]
    if not isinstance(bbox, dict) or any(bbox.get(c) is None for c in CLAVES_BBOX):
        raise ConfigFocosInvalida(f"{ruta}: `focos.bbox` necesita {', '.join(CLAVES_BBOX)}")

    incendios = datos.get("incendios")
    if not isinstance(incendios, dict) or incendios.get("ventana_dias") is None:
        raise ConfigFocosInvalida(f"{ruta}: falta `incendios.ventana_dias`")

    return datos
