"""Calculo de confianza de un evento consolidado (funcion pura + config)."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path

import yaml

RUTA_CONFIG = Path(__file__).resolve().parents[1] / "config" / "confianza.yaml"


def cargar_config_confianza(ruta: Path | str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_CONFIG
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=1)
def config_por_defecto() -> dict:
    return cargar_config_confianza()


def calcular_confianza(
    categorias_fuentes: list[str],
    ultima_actualizacion: datetime | None,
    ahora: datetime | None,
    contradicha: bool,
    config: dict | None = None,
) -> float:
    """Confianza en [0, 1].

    - base = max de las bases de las categorias presentes
    - +bonus_fuente_extra por cada fuente independiente adicional (se cuenta por
      cantidad de fuentes, no por categoria distinta), con tope
    - -penalidad_desactualizado si pasaron mas de umbral_horas sin actualizar
    - -penalidad_contradiccion si otra fuente contradice
    """
    cfg = config if config is not None else config_por_defecto()
    bases = cfg.get("base", {})

    if not categorias_fuentes:
        return 0.0

    valor = max(float(bases.get(c, 0.0)) for c in categorias_fuentes)

    extras = len(categorias_fuentes) - 1
    if extras > 0:
        valor += extras * float(cfg.get("bonus_fuente_extra", 0.0))

    tope = float(cfg.get("tope", 0.95))
    valor = min(valor, tope)

    if ultima_actualizacion is not None and ahora is not None:
        horas = (ahora - ultima_actualizacion).total_seconds() / 3600.0
        if horas > float(cfg.get("umbral_horas", 24)):
            valor -= float(cfg.get("penalidad_desactualizado", 0.0))

    if contradicha:
        valor -= float(cfg.get("penalidad_contradiccion", 0.0))

    return max(0.0, min(1.0, round(valor, 4)))
