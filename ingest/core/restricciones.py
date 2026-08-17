"""Extractor determinista de restricciones vehiculares explicitas (migracion
069): tonelaje maximo, exigencia de cadenas y clase de vehiculo alcanzada,
leidos de texto libre en castellano rioplatense.

Es el UNICO lugar del proyecto que produce estos tres datos por regex (ver el
docstring de `core.modelos.ClaseVehiculo`). Las fuentes que ya tienen su
propia extraccion mas fina sobre su propio vocabulario (por ejemplo
`sources.fadeeac.fuente.tonelaje_max_kg`, calibrada sobre la oracion exacta
de esa pagina) siguen usandola como primera fuente; este modulo es la red de
resguardo generica que corren TODAS las fuentes de restriccion sobre texto
libre (`vialidad_nacional`, `dvba`, y tambien `fadeeac` para el caso en que
la pagina cambie de redaccion).

QUE NO EXTRAE, Y POR QUE (ver `db/migrations/069_restriccion_vehicular.sql`)
------------------------------------------------------------------------------
Altura maxima, ancho maximo, "solo 4x4" y mercancias peligrosas NO tienen
columna en `observations`/`events`: la migracion 069 agrego exactamente tres
columnas (`restriccion_tonelaje_max_kg`, `restriccion_cadenas`,
`restriccion_clase_vehiculo`) por decision explicita de alcance ("se
estructura EL DATO y nada mas", ver el comentario de cabecera de esa
migracion). Este modulo no inventa columnas nuevas: si el texto habla de
altura o de 4x4, ese matiz sigue viviendo solo en `causa` (prosa), igual que
antes de la 069.

POR QUE `cadenas_obligatorias` ES `bool | None` PERO NUNCA VALE `False`
------------------------------------------------------------------------------
El campo de destino (`Observacion.restriccion_cadenas`) SI admite `False`
("la fuente dice explicitamente que no hacen falta"), pero esa afirmacion
negativa es rara y arriesgada de reconocer por regex (negaciones, alcance de
la oracion, dobles negaciones). Este extractor es deliberadamente
conservador: si encuentra una mencion afirmativa clara ("uso obligatorio de
cadenas", "cadenas obligatorias", "con cadenas") devuelve `True`; si no
encuentra nada, devuelve `None`. La ausencia de mencion NO es un permiso, asi
que jamas se devuelve `False` desde aca. Un `False` explicito, si alguna vez
hace falta, tiene que salir de una fuente que lo declare con la misma
literalidad que declara el `True` (hoy ninguna lo hace).

REGLA DURA DEL PROYECTO: NUNCA INFERIR
------------------------------------------------------------------------------
"camiones pesados circulan con precaucion" no es una restriccion (no hay
prohibicion ni tope declarado) y da `None`. Un tope de peso sin cifra
("camiones pesados" a secas) tambien da `None`: no se elige un umbral tipico.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from core.geo import normalizar_ruta
from core.modelos import ClaseVehiculo

KG_POR_TONELADA = 1000


@dataclass(frozen=True)
class RestriccionExplicita:
    """Lo que un texto declara de forma explicita sobre una restriccion
    vehicular. Cualquier campo en `None` significa "el texto no lo dice", no
    "la restriccion no aplica"."""

    tonelaje_max_kg: int | None = None
    cadenas_obligatorias: bool | None = None
    clase_vehiculo: ClaseVehiculo | None = None
    rutas: tuple[str, ...] = ()
    # Fragmentos de texto (normalizados: sin tildes, en minuscula) que
    # dispararon cada campo encontrado, en el orden tonelaje/cadenas/clase.
    # Sirve de auditoria minima sin tener que releer el texto original.
    evidencia: tuple[str, ...] = ()


def _normalizar(texto: str) -> str:
    """Sin tildes, minuscula, espacios colapsados. `core/texto.py` no tiene un
    helper de acentos (se lo busco antes de escribir este); el patron es el
    mismo que ya usan `sources/fadeeac/fuente.py:sin_acentos` y
    `core/geo.py:_clave_alias`."""
    plano = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(sin_tildes.split()).lower()


# ---------------------------------------------------------------------------
# Tonelaje: "peso/carga/tonelaje maximo/hasta/no mayor a N t|tn|ton|toneladas"
# ---------------------------------------------------------------------------
# El texto entre la palabra clave y el comparador, y entre el comparador y el
# numero, es deliberadamente laxo (`[^.\d]{0,N}?`, sin cruzar un punto ni un
# digito) para tolerar puntuacion variable ("maximo:", "maximo -") sin abrir
# un regex por cada fuente.
_RE_PESO = re.compile(
    r"""
    \b(?:peso(?:\s+bruto)?|carga|tonelaje)\b
    [^.\d]{0,20}?
    (?:maxim[oa]|no\s+mayor\s+a|mayor\s+a|superior\s+a|hasta)
    [^.\d]{0,15}?
    (\d{1,3}(?:[.,]\d+)?)\s*
    (?:toneladas?|tn|tons?|t)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# "uso obligatorio de cadenas" / "cadenas obligatorias" / "con cadenas".
# Deliberadamente NO reconoce negaciones ("no se requieren cadenas"): ver el
# docstring del modulo, este extractor nunca devuelve `False`, asi que una
# negacion mal leida en el peor caso se pierde como `None`, nunca se lee al
# reves como una obligacion.
_RE_CADENAS = re.compile(
    r"""
    (?:uso\s+)?obligatori[oa]s?\s+(?:el\s+uso\s+)?de\s+cadenas
    | cadenas\s+obligatorias?
    | con\s+cadenas\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# "solo/exclusivamente vehiculos livianos": la restriccion alcanza a lo
# pesado (el liviano es el unico habilitado). Ver `ClaseVehiculo.LIVIANO`.
_RE_LIVIANO = re.compile(
    r"(?:solo|solamente|exclusivamente|unicamente)\s+(?:para\s+)?vehiculos?\s+livianos?",
    re.IGNORECASE,
)

# "camiones/vehiculos pesados/transporte de cargas" + una prohibicion, en
# cualquier orden y a menos de 60 caracteres sin cruzar un punto. Las dos
# palabras sueltas ("camiones", "prohibido") por separado no alcanzan: son
# exactamente el caso negativo del proyecto ("camiones pesados circulan con
# precaucion" no es una restriccion).
_TERMINO_PESADO = r"(?:camiones?|vehiculos?\s+pesados?|transporte\s+de\s+cargas?)"
_PROHIBICION = r"(?:prohibid[oa]s?|no\s+pueden|no\s+podran|restringid[oa]s?|restriccion)"
_RE_PESADO = re.compile(
    rf"{_PROHIBICION}[^.]{{0,60}}?{_TERMINO_PESADO}"
    rf"|{_TERMINO_PESADO}[^.]{{0,60}}?{_PROHIBICION}",
    re.IGNORECASE,
)

# Mencion de ruta ("RN 7", "RP-5", "AU9"): se detecta con un patron acotado y
# la normalizacion la hace SIEMPRE `core.geo.normalizar_ruta` (no se inventa
# un segundo normalizador, ver CLAUDE.md y el handoff de esta tarea).
_RE_RUTA_MENCION = re.compile(r"\b(?:RN|RP|AU)\s*[-º°.]?\s*\d{1,4}[A-Za-z]?\b", re.IGNORECASE)


def _a_kg(valor: str) -> int:
    """'45,5' -> 45500. Convertir de toneladas a kilogramos es aritmetica
    sobre un numero que el texto ya declaro, no inferencia (mismo criterio
    que `sources/fadeeac/fuente.py:tonelaje_max_kg`)."""
    normalizado = valor.replace(".", "").replace(",", ".") if "," in valor else valor
    return round(float(normalizado) * KG_POR_TONELADA)


def _rutas_en_texto(texto: str) -> tuple[str, ...]:
    vistas: dict[str, None] = {}
    for m in _RE_RUTA_MENCION.finditer(texto):
        normalizada = normalizar_ruta(m.group(0))
        if normalizada:
            vistas.setdefault(normalizada, None)
    return tuple(vistas)


def restriccion_explicita(texto: str | None) -> RestriccionExplicita | None:
    """Restriccion vehicular explicita en `texto`, o `None` si no encontro nada.

    Cada campo se llena solo si el texto lo dice de forma inequivoca; nunca se
    infiere. Las rutas mencionadas se incluyen solo cuando el texto tambien
    declara algun dato de restriccion (tonelaje, cadenas o clase): un texto
    que solo nombra una ruta sin restringir nada no es una restriccion.
    """
    if not texto or not texto.strip():
        return None

    normalizado = _normalizar(texto)
    evidencia: list[str] = []

    tonelaje_max_kg: int | None = None
    m_peso = _RE_PESO.search(normalizado)
    if m_peso:
        tonelaje_max_kg = _a_kg(m_peso.group(1))
        evidencia.append(m_peso.group(0).strip())

    cadenas_obligatorias: bool | None = None
    m_cadenas = _RE_CADENAS.search(normalizado)
    if m_cadenas:
        cadenas_obligatorias = True
        evidencia.append(m_cadenas.group(0).strip())

    clase: ClaseVehiculo | None = None
    m_liviano = _RE_LIVIANO.search(normalizado)
    if m_liviano:
        clase = ClaseVehiculo.LIVIANO
        evidencia.append(m_liviano.group(0).strip())
    else:
        m_pesado = _RE_PESADO.search(normalizado)
        if m_pesado:
            clase = ClaseVehiculo.PESADO
            evidencia.append(m_pesado.group(0).strip())

    if tonelaje_max_kg is None and cadenas_obligatorias is None and clase is None:
        return None

    return RestriccionExplicita(
        tonelaje_max_kg=tonelaje_max_kg,
        cadenas_obligatorias=cadenas_obligatorias,
        clase_vehiculo=clase,
        rutas=_rutas_en_texto(texto),
        evidencia=tuple(evidencia),
    )
