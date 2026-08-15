"""Filtro barato (sin LLM) para notas de medios.

Descarta la mayoría de las notas antes de gastar un token: sólo las que
sobreviven van a Haiku y, eventualmente, a Sonnet.

Regla (documentada a propósito, se testea en `tests/test_filtro.py`):

    pasa si  (>= 1 palabra clave)  Y  ( >= 1 ruta  O  >= 2 palabras clave )

Es decir: una sola palabra clave genérica ("accidente") no alcanza; hace falta
que además se nombre una ruta del corredor ("RN9", "ruta 33", "panamericana")
o que aparezcan al menos dos palabras clave distintas ("corte" + "piquete").

Las comparaciones son sin tildes, en minúsculas y ancladas al comienzo de
palabra, así "anegad" matchea "anegada"/"anegados" y "manifestaci" matchea
"manifestación"/"manifestaciones". Los términos de ruta llevan además una
guarda de dígito final para que "ruta 9" no matchee "ruta 90".

Las listas viven en `ingest/config/medios.yaml` (clave `filtro:`), no en código.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# "RN9" / "RP 33" -> prefijo + número
_RE_RUTA_CANONICA = re.compile(r"^(RN|RP|AU)\s*(\d{1,3})([A-Za-z]?)$", re.IGNORECASE)

_PALABRA_POR_PREFIJO = {"RN": "ruta nacional", "RP": "ruta provincial", "AU": "autopista"}


def normalizar(texto: str | None) -> str:
    """Minúsculas, sin tildes y con espacios colapsados."""
    if not texto:
        return ""
    descompuesto = unicodedata.normalize("NFD", str(texto))
    sin_tildes = "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")
    return " ".join(sin_tildes.lower().split())


def terminos_de_ruta(ruta: str) -> list[str]:
    """'RN9' -> ['rn9', 'rn 9', 'ruta 9', 'ruta nacional 9']."""
    m = _RE_RUTA_CANONICA.match((ruta or "").strip())
    if not m:
        termino = normalizar(ruta)
        return [termino] if termino else []
    prefijo, numero, sufijo = m.group(1).upper(), m.group(2), (m.group(3) or "").lower()
    corto = f"{prefijo.lower()}{numero}{sufijo}"
    largo = _PALABRA_POR_PREFIJO.get(prefijo, "ruta")
    return [
        corto,
        f"{prefijo.lower()} {numero}{sufijo}",
        f"ruta {numero}{sufijo}",
        f"{largo} {numero}{sufijo}",
    ]


@lru_cache(maxsize=512)
def _patron(termino: str, es_ruta: bool) -> re.Pattern:
    cuerpo = r"\s+".join(re.escape(p) for p in termino.split())
    fin = r"(?!\d)" if es_ruta else ""
    return re.compile(rf"(?<![a-z0-9]){cuerpo}{fin}")


def pasa_filtro(
    titulo: str | None,
    texto: str | None,
    palabras: list[str],
    rutas: list[str],
) -> tuple[bool, list[str]]:
    """Devuelve (pasa, coincidencias) aplicando la regla del módulo."""
    cadena = normalizar(f"{titulo or ''} {texto or ''}")
    if not cadena:
        return False, []

    claves: list[str] = []
    for palabra in palabras:
        termino = normalizar(palabra)
        if termino and _patron(termino, False).search(cadena) and termino not in claves:
            claves.append(termino)

    encontradas_rutas: list[str] = []
    for ruta in rutas:
        termino = normalizar(ruta)
        if termino and _patron(termino, True).search(cadena) and termino not in encontradas_rutas:
            encontradas_rutas.append(termino)

    pasa = bool(claves) and (bool(encontradas_rutas) or len(claves) >= 2)
    return pasa, claves + encontradas_rutas
