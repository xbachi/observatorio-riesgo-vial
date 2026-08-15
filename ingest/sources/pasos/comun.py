"""Piezas compartidas por las tres fuentes de pasos fronterizos.

Lo unico que hace falta para que el dedup una los tres reportes en un solo
evento es que las tres fuentes llamen igual al mismo paso. Eso es
`normalizar_nombre_paso`, con la tabla editable en
`ingest/config/pasos_fronterizos.yaml`.

Los endpoints de `pasos_ar` son internos y no documentados: `revisar_forma`
loguea WARNING si el JSON deja de traer un campo esperado, en vez de romper.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

RUTA_CONFIG = Path(__file__).resolve().parents[2] / "config" / "pasos_fronterizos.yaml"

# Las tres fuentes son organismos oficiales, pero el nombre del paso lo
# escribe cada una a su manera y el mapeo puede fallar: no es 1.0.
CONFIANZA = 0.9


@lru_cache(maxsize=1)
def cargar_config(ruta: str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_CONFIG
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}
    return {
        "ignorar": {str(p).lower() for p in datos.get("ignorar", [])},
        "alias": {str(k): str(v) for k, v in (datos.get("alias") or {}).items()},
        "nombres": {str(k): str(v) for k, v in (datos.get("nombres") or {}).items()},
    }


def sin_acentos(texto: str | None) -> str:
    """'Samoré' -> 'samore'."""
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in plano if not unicodedata.combining(c)).lower()


def normalizar_nombre_paso(nombre: str | None, config: dict | None = None) -> str | None:
    """Nombre publicado -> id canonico del paso. None si el nombre viene vacio.

    'Sistema Cristo Redentor', 'Cristo Redentor' y 'Paso Fronterizo Cristo
    Redentor' dan los tres `cristo_redentor`. Lo que el algoritmo no resuelve
    (el lado chileno escribe 'Aguas Negras' donde Argentina escribe 'Agua
    Negra') sale de la tabla `alias` del YAML.
    """
    if not nombre or not nombre.strip():
        return None
    cfg = config or cargar_config()
    # Lo que va entre parentesis es una aclaracion, no parte del nombre:
    # "Hua Hum (Fluvial)" y "Hua Hum" son el mismo paso.
    limpio = re.sub(r"\(.*?\)", " ", nombre)
    palabras = [p for p in re.split(r"[^a-z0-9]+", sin_acentos(limpio)) if p]
    utiles = [p for p in palabras if p not in cfg["ignorar"]]
    # Si TODAS las palabras eran de relleno nos quedamos con el nombre entero:
    # preferimos una clave fea a ninguna.
    clave = "_".join(utiles or palabras)
    if not clave:
        return None
    return cfg["alias"].get(clave, clave)


def nombre_canonico(clave: str | None, config: dict | None = None) -> str | None:
    """Id canonico -> nombre para mostrar. 'agua_negra' -> 'Agua Negra'.

    Es el texto que las tres fuentes escriben en `observations.localidad`, y
    por lo tanto lo que el dedup compara para unir los reportes (ver
    `core/dedup.py`). Tiene que salir identico en las tres.
    """
    if not clave:
        return None
    cfg = config or cargar_config()
    if clave in cfg["nombres"]:
        return cfg["nombres"][clave]
    return " ".join(p.capitalize() for p in clave.split("_"))


def revisar_forma(registros, esperados, etiqueta: str) -> set[str]:
    """Avisa por log si el JSON dejo de traer campos esperados. Nunca rompe.

    `pasos_ar` consume endpoints internos de un componente de mapa Drupal, sin
    documentar ni versionar: pueden cambiar de forma sin aviso. Preferimos
    ingerir lo que haya y enterarnos por el log antes que fallar la corrida
    entera (y quedarnos sin el dato de los pasos que si vinieron bien).
    """
    faltantes: set[str] = set()
    for registro in registros:
        if isinstance(registro, dict):
            faltantes |= {campo for campo in esperados if campo not in registro}
    if faltantes:
        log.warning(
            "%s: el JSON no trae %s (endpoint interno, puede haber cambiado); "
            "sigo con los campos que si estan",
            etiqueta, sorted(faltantes),
        )
    return faltantes


def fecha_epoch_ms(valor, etiqueta: str = "") -> datetime | None:
    """Epoch en milisegundos -> datetime UTC. None si no es un numero usable."""
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("%s: fecha epoch ilegible %r", etiqueta or "pasos", valor)
        return None


def fecha_iso(valor, etiqueta: str = "") -> datetime | None:
    """'2026-08-14T18:03:11' (hora local argentina, sin zona) -> datetime UTC.

    El portal publica la marca sin offset. Es hora de Argentina (UTC-3): se la
    ponemos explicitamente para no correr el dato tres horas.
    """
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        crudo = datetime.fromisoformat(valor.strip())
    except ValueError:
        log.warning("%s: fecha ISO ilegible %r", etiqueta or "pasos", valor)
        return None
    if crudo.tzinfo is None:
        from zoneinfo import ZoneInfo

        crudo = crudo.replace(tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))
    return crudo.astimezone(timezone.utc)


def minutos_de_demora(texto: str | None) -> int | None:
    """'30minutos' -> 30. None si el campo viene vacio o no se entiende."""
    if not texto:
        return None
    m = re.search(r"(\d{1,4})", str(texto))
    return int(m.group(1)) if m else None
