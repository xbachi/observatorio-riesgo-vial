"""Filtro barato (sin LLM) para notas de medios.

Descarta la mayoría de las notas antes de gastar un token: sólo las que
sobreviven van a Haiku y, eventualmente, a Sonnet.

Regla (documentada a propósito, se testea en `tests/test_filtro.py`):

    pasa si  (>= 1 palabra clave de hecho vial)  Y  (>= 1 término de ruta)

El término de ruta es **obligatorio**. Antes alcanzaba con dos palabras clave
genéricas y eso hacía que "choque" + "accidente" en una esquina de Mar del Plata
pagara una clasificación de Haiku: con 51 feeds de las 24 jurisdicciones ese era
~1 de cada 3 de los que pasaban. Un suceso urbano sin ruta nombrada no nos sirve.

"Palabra clave de hecho vial" = cualquiera de `filtro.palabras_clave` de
`medios.yaml` más las de `palabras_clave_extra` (formas verbales que faltaban:
"cortaron", "bloquean"...), **excepto** las de `palabras_neutras` ("ruta",
"autopista"...). Sin esa exclusión bastaba nombrar una ruta para pasar, porque
"ruta" es a la vez palabra clave y término de ruta: así entraban el remate de
hacienda al km 395 de la RN35 y la licitación de una cisterna sobre la RP9.

Qué cuenta como término de ruta (`rutas_en_texto`):

*   Formas explícitas, para cualquier número: "RN 40", "RN40", "R.N. 40",
    "ruta nacional 40", "ruta nacional n° 40", "ruta provincial 2", "RP 88",
    "autopista 25", "autovía 19", "AU 9".
*   Forma corta "ruta 40": sólo si el número es una ruta nacional que existe de
    verdad (`numeros_rn` en `config/alias_rutas.yaml`, sacado de `red_vial` +
    `mojones_km`) o una provincial nombrada como tal. Ojo: la RN2 no existe, así
    que "ruta 2" sólo entra escrita como "ruta provincial 2".
*   Forma débil "la 40": sólo si hay una palabra de contexto vial cerca
    ("ruta", "km", "peaje"...) y no hay un negativo pegado ("la 40 edición").
    Sin esa guarda, "la 40" es una edad, un colectivo o un precio.
*   Autopistas y accesos con nombre propio ("panamericana", "general paz").

Las comparaciones son sin tildes, en minúsculas y ancladas al comienzo de
palabra, así "anegad" matchea "anegada"/"anegados" y "manifestaci" matchea
"manifestación"/"manifestaciones". Los términos de ruta llevan además una
guarda de dígito final para que "ruta 9" no matchee "ruta 90".

Las palabras clave y los alias literales viven en `ingest/config/medios.yaml`
(clave `filtro:`); la red nacional vive en `ingest/config/alias_rutas.yaml`.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

# ingest/sources/medios/filtro.py -> medios -> sources -> ingest
DIR_CONFIG = Path(__file__).resolve().parents[2] / "config"
ARCHIVO_ALIAS = DIR_CONFIG / "alias_rutas.yaml"

# "RN9" / "RP 33" -> prefijo + número
_RE_RUTA_CANONICA = re.compile(r"^(RN|RP|AU)\s*(\d{1,3})([A-Za-z]?)$", re.IGNORECASE)

_PALABRA_POR_PREFIJO = {"RN": "ruta nacional", "RP": "ruta provincial", "AU": "autopista"}

# Ventana (en caracteres) donde se busca el contexto vial de un alias débil.
VENTANA_CONTEXTO = 80

# --------------------------------------------------------------------- regexes

_ORDINAL = r"(?:n[°º]?\s*)?"  # "ruta nacional n° 40"
_FIN = r"(?!\d)"
_INI = r"(?<![a-z0-9])"

# "rn9", "rn 9", "r.n. 9", "rn n° 9"
_RE_RN = re.compile(rf"{_INI}r\.?\s?n\.?\s*{_ORDINAL}(\d{{1,3}}){_FIN}")
_RE_RN_LARGA = re.compile(rf"{_INI}rutas?\s+nacional(?:es)?\s+{_ORDINAL}(\d{{1,3}}){_FIN}")
# "rp2", "rp 88", "r.p. 6", "ruta provincial 2"
_RE_RP = re.compile(rf"{_INI}r\.?\s?p\.?\s*{_ORDINAL}(\d{{1,3}}){_FIN}")
_RE_RP_LARGA = re.compile(rf"{_INI}rutas?\s+provincial(?:es)?\s+{_ORDINAL}(\d{{1,3}}){_FIN}")
# "au 9", "autopista 25", "autovia 19"
_RE_AU = re.compile(rf"{_INI}au\.?\s*{_ORDINAL}(\d{{1,3}}){_FIN}")
_RE_AUTOPISTA_N = re.compile(rf"{_INI}(?:autopistas?|autovias?)\s+{_ORDINAL}(\d{{1,3}}){_FIN}")
# forma corta "ruta 40" / "ruta n° 40"
_RE_RUTA_CORTA = re.compile(rf"{_INI}rutas?\s+{_ORDINAL}(\d{{1,3}}){_FIN}")
# forma débil "la 40"
_RE_LA_N = re.compile(rf"{_INI}la\s+(\d{{1,3}}){_FIN}")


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


# ------------------------------------------------------------------- alias yaml


@lru_cache(maxsize=1)
def cargar_alias() -> dict:
    """Lee `config/alias_rutas.yaml`. Si falta, devuelve listas vacías."""
    if not ARCHIVO_ALIAS.is_file():
        return {
            "numeros_rn": frozenset(),
            "autopistas": (),
            "contexto_vial": (),
            "negativos_la": (),
            "palabras_neutras": frozenset(),
            "palabras_clave_extra": (),
        }
    datos = yaml.safe_load(ARCHIVO_ALIAS.read_text(encoding="utf-8")) or {}

    def lista(clave: str) -> tuple[str, ...]:
        return tuple(normalizar(a) for a in (datos.get(clave) or []) if a)

    return {
        "numeros_rn": frozenset(str(n).strip() for n in (datos.get("numeros_rn") or [])),
        "autopistas": lista("autopistas"),
        "contexto_vial": lista("contexto_vial"),
        "negativos_la": lista("negativos_la"),
        "palabras_neutras": frozenset(lista("palabras_neutras")),
        "palabras_clave_extra": lista("palabras_clave_extra"),
    }


@lru_cache(maxsize=256)
def _patron_nombre(nombre: str) -> re.Pattern:
    """Nombre propio de autopista: espacios y guiones son intercambiables."""
    cuerpo = r"[\s\-]+".join(re.escape(p) for p in nombre.split())
    return re.compile(rf"{_INI}{cuerpo}(?![a-z0-9])")


@lru_cache(maxsize=512)
def _patron(termino: str, es_ruta: bool) -> re.Pattern:
    cuerpo = r"\s+".join(re.escape(p) for p in termino.split())
    fin = _FIN if es_ruta else ""
    return re.compile(rf"{_INI}{cuerpo}{fin}")


def _hay_contexto_vial(cadena: str, inicio: int, fin: int, alias: dict) -> bool:
    ventana = cadena[max(0, inicio - VENTANA_CONTEXTO) : fin + VENTANA_CONTEXTO]
    if any(_patron(neg, False).search(ventana) for neg in alias["negativos_la"]):
        return False
    return any(_patron(ctx, False).search(ventana) for ctx in alias["contexto_vial"])


def rutas_en_texto(cadena: str, alias: dict | None = None) -> list[str]:
    """Términos de ruta de la red nacional encontrados en `cadena` (ya normalizada)."""
    alias = alias or cargar_alias()
    encontradas: list[str] = []

    def agregar(etiqueta: str) -> None:
        if etiqueta not in encontradas:
            encontradas.append(etiqueta)

    for patron, plantilla in (
        (_RE_RN, "rn{}"),
        (_RE_RN_LARGA, "rn{}"),
        (_RE_RP, "rp{}"),
        (_RE_RP_LARGA, "rp{}"),
        (_RE_AU, "au{}"),
        (_RE_AUTOPISTA_N, "au{}"),
    ):
        for m in patron.finditer(cadena):
            agregar(plantilla.format(m.group(1)))

    # "ruta 40": sólo si el número es una ruta nacional que existe.
    for m in _RE_RUTA_CORTA.finditer(cadena):
        if m.group(1) in alias["numeros_rn"]:
            agregar(f"rn{m.group(1)}")

    # "la 40": además exige contexto vial cerca.
    for m in _RE_LA_N.finditer(cadena):
        numero = m.group(1)
        if numero in alias["numeros_rn"] and _hay_contexto_vial(
            cadena, m.start(), m.end(), alias
        ):
            agregar(f"rn{numero}")

    for nombre in alias["autopistas"]:
        if _patron_nombre(nombre).search(cadena):
            agregar(nombre)

    return encontradas


def pasa_filtro(
    titulo: str | None,
    texto: str | None,
    palabras: list[str],
    rutas: list[str],
    incluir_red_nacional: bool = True,
) -> tuple[bool, list[str]]:
    """Devuelve (pasa, coincidencias) aplicando la regla del módulo.

    `rutas` son los alias literales del yaml de medios (se siguen respetando).
    Con `incluir_red_nacional` se suman las rutas nacionales de todo el país
    detectadas por `rutas_en_texto`; ponerlo en False deja el comportamiento
    acotado a `rutas`, que es lo que usan algunos tests.
    """
    cadena = normalizar(f"{titulo or ''} {texto or ''}")
    if not cadena:
        return False, []

    alias = cargar_alias() if incluir_red_nacional else None
    candidatas = list(palabras)
    if alias:
        candidatas += list(alias["palabras_clave_extra"])

    claves: list[str] = []
    for palabra in candidatas:
        termino = normalizar(palabra)
        if termino and _patron(termino, False).search(cadena) and termino not in claves:
            claves.append(termino)

    encontradas_rutas: list[str] = []
    for ruta in rutas:
        termino = normalizar(ruta)
        if termino and _patron(termino, True).search(cadena) and termino not in encontradas_rutas:
            encontradas_rutas.append(termino)

    if alias:
        for termino in rutas_en_texto(cadena, alias):
            if termino not in encontradas_rutas:
                encontradas_rutas.append(termino)

    neutras = alias["palabras_neutras"] if alias else frozenset()
    hay_hecho = any(clave not in neutras for clave in claves)
    pasa = hay_hecho and bool(encontradas_rutas)
    return pasa, claves + encontradas_rutas
