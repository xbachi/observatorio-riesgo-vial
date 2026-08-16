"""Clasificacion de magnitudes meteorologicas segun los umbrales OFICIALES del SMN.

Funcion pura, sin base de datos y sin estado: dada una magnitud, un fenomeno y
la region (mas la altitud, que es el segundo eje), devuelve el nivel de alerta
del Sistema de Alerta Temprana del SMN: ``verde | amarillo | naranja | rojo``,
o ``violeta`` para las advertencias, que no tienen escala.

La tabla de umbrales esta en ``ingest/config/umbrales_smn.yaml`` (transcrita del
PDF del SMN, con la cita de cada valor) y el mapeo zona -> region en
``ingest/config/zonas_smn.yaml``. Este modulo NO decide nada: aplica esa tabla.

Vive aca y no en ``core/probabilidad.py`` a proposito: el cableado con el motor
lo hace otra etapa. Lo que se importa desde afuera es ``clasificar`` (o los dos
envoltorios ``clasificar_viento`` / ``clasificar_nieve``, que resuelven el "o"
del criterio del SMN: alerta por sostenido O por rafaga, por centimetros O por
equivalente en agua).

Convencion de comparacion: el umbral del SMN es "el valor minimo de una
variable que debe pronosticarse para generar un alerta" (Umbrales.pdf, pag. 3),
asi que la comparacion es siempre ``magnitud >= umbral``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DIR_CONFIG = Path(__file__).resolve().parents[2] / "config"
RUTA_UMBRALES = DIR_CONFIG / "umbrales_smn.yaml"
RUTA_ZONAS = DIR_CONFIG / "zonas_smn.yaml"

VERDE, AMARILLO, NARANJA, ROJO, VIOLETA = (
    "verde", "amarillo", "naranja", "rojo", "violeta",
)
# De menor a mayor. `nivel_maximo` usa este orden.
NIVELES = (VERDE, AMARILLO, NARANJA, ROJO)

ALTITUDES = ("cordillera", "sierra", "llanura")

# Variables validas por fenomeno. Cada una es una columna de la tabla del PDF.
VARIABLES = {
    "lluvia": ("mm",),
    "viento": ("sostenido_kmh", "rafaga_kmh"),
    "zonda": ("rafaga_kmh",),
    "nieve": ("cm_24h", "mm_equivalente"),
}


class SinUmbral(LookupError):
    """No hay umbral aplicable: falta la region, o la region no esta en la tabla.

    Es una excepcion y no un ``verde`` silencioso por decision explicita: un
    tramo sin region es un tramo SIN UMBRAL, y devolver "verde" seria afirmar
    que no hay riesgo cuando lo que pasa es que no sabemos medirlo.
    """


@dataclass(frozen=True)
class Zona:
    """Como queda una zona del SMN despues de leer ``zonas_smn.yaml``."""

    nombre: str
    region: str
    altitud: str = "llanura"
    zonda: bool = False


# --------------------------------------------------------------------- config


@lru_cache(maxsize=4)
def cargar_umbrales(ruta: str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_UMBRALES
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=4)
def cargar_zonas(ruta: str | None = None) -> dict[str, Zona]:
    """Nombre de zona del SMN -> `Zona`. Una zona en dos regiones es un error."""
    archivo = Path(ruta) if ruta else RUTA_ZONAS
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}

    altitudes: dict[str, str] = {}
    for clave, campo in (("cordillera", "cordillera"), ("sierras", "sierra")):
        for nombre in datos.get("altitud", {}).get(clave, []) or []:
            altitudes[nombre] = campo
    con_zonda = set(datos.get("zonda") or [])

    zonas: dict[str, Zona] = {}
    for region, nombres in (datos.get("regiones") or {}).items():
        for nombre in nombres or []:
            if nombre in zonas:
                raise ValueError(
                    f"zonas_smn.yaml: {nombre!r} esta en dos regiones "
                    f"({zonas[nombre].region} y {region})"
                )
            zonas[nombre] = Zona(
                nombre=nombre,
                region=region,
                altitud=altitudes.get(nombre, "llanura"),
                zonda=nombre in con_zonda,
            )
    return zonas


def zona_de_nombre(nombre: str | None) -> Zona | None:
    if not nombre:
        return None
    return cargar_zonas().get(nombre.strip().upper())


# --------------------------------------------------------------------- perfiles


def _perfil(reglas: list[dict], region: str | None, altitud: str) -> str:
    """Primera regla de la lista cuyas condiciones se cumplen.

    Las reglas (`viento_perfil_por_zona`, `nieve_perfil_por_zona`) estan en el
    YAML y no en el codigo porque son parte del criterio del SMN, no de la
    implementacion: en Patagonia manda la region aunque la zona sea
    cordillerana, y eso puede cambiar si el SMN rezonifica.
    """
    for regla in reglas:
        if "si_region" in regla and regla["si_region"] != region:
            continue
        if "si_altitud" in regla and regla["si_altitud"] != altitud:
            continue
        return regla["perfil"]
    raise SinUmbral(f"ninguna regla de perfil aplica a region={region!r} altitud={altitud!r}")


def perfil_viento(region: str | None, altitud: str = "llanura", umbrales: dict | None = None) -> str:
    tabla = umbrales or cargar_umbrales()
    return _perfil(tabla["viento_perfil_por_zona"], region, altitud)


def perfil_nieve(region: str | None, altitud: str = "llanura", umbrales: dict | None = None) -> str:
    tabla = umbrales or cargar_umbrales()
    return _perfil(tabla["nieve_perfil_por_zona"], region, altitud)


# ----------------------------------------------------------------- clasificar


def _nivel_por_escala(magnitud: float, escala: dict) -> str:
    """`{amarillo: 40, naranja: 80, rojo: 200}` + magnitud -> nivel.

    Recorre de mayor a menor: el nivel es el mas alto cuyo umbral se cruza.
    Un umbral `null` significa que el SMN no publica ese nivel para esa ventana
    (pasa con `rojo` en 12 h fuera de Patagonia) y se saltea.
    """
    for nivel in reversed(NIVELES[1:]):  # rojo, naranja, amarillo
        umbral = escala.get(nivel)
        if umbral is not None and magnitud >= umbral:
            return nivel
    return VERDE


def clasificar(
    fenomeno: str,
    magnitud: float | None,
    region: str | None,
    altitud: str = "llanura",
    *,
    variable: str | None = None,
    horas: int = 12,
    umbrales: dict | None = None,
) -> str:
    """Nivel del SAT-SMN para `magnitud` de `fenomeno` en `region`.

    - `fenomeno`: ``lluvia`` | ``viento`` | ``zonda`` | ``nieve`` | ``advertencia``.
    - `variable`: que columna de la tabla se esta midiendo. Ver ``VARIABLES``.
      Se puede omitir cuando el fenomeno tiene una sola.
    - `horas`: solo para lluvia. 12 o 24, que son las dos ventanas que publica
      el SMN. NO se interpola ni se reescala entre ventanas.
    - `altitud`: segundo eje (``cordillera`` | ``sierra`` | ``llanura``).

    Levanta `SinUmbral` si no hay tabla para esa region: ver la nota de la
    excepcion sobre por que no devuelve ``verde``.
    """
    if fenomeno == "advertencia":
        # Niebla, ceniza volcanica, polvo en suspension y humo. No tienen
        # escala de intensidad: hay advertencia o no la hay.
        return VIOLETA

    if magnitud is None:
        raise SinUmbral(f"{fenomeno}: no hay magnitud que clasificar")
    if altitud not in ALTITUDES:
        raise ValueError(f"altitud invalida: {altitud!r} (esperaba {ALTITUDES})")

    tabla = umbrales or cargar_umbrales()
    posibles = VARIABLES.get(fenomeno)
    if posibles is None:
        raise ValueError(f"fenomeno desconocido: {fenomeno!r}")
    if variable is None:
        if len(posibles) > 1:
            raise ValueError(f"{fenomeno}: hay que decir que variable ({posibles})")
        variable = posibles[0]
    if variable not in posibles:
        raise ValueError(f"{fenomeno}: variable invalida {variable!r} (esperaba {posibles})")

    if fenomeno == "lluvia":
        if horas not in (12, 24):
            raise ValueError(
                f"lluvia: el SMN solo publica umbrales de 12 h y 24 h, no de {horas} h"
            )
        por_region = tabla["lluvia"].get(region)
        if por_region is None:
            raise SinUmbral(f"lluvia: no hay umbral para la region {region!r}")
        return _nivel_por_escala(magnitud, por_region[f"{horas}h"])

    if fenomeno == "zonda":
        return _nivel_por_escala(magnitud, tabla["zonda"]["rafaga_kmh"])

    if fenomeno == "viento":
        perfil = tabla["viento"][perfil_viento(region, altitud, tabla)]
        return _nivel_por_escala(magnitud, perfil[variable])

    # nieve
    perfil = tabla["nieve"][perfil_nieve(region, altitud, tabla)]
    escala = perfil.get(variable)
    if escala is None:
        # Los perfiles de sierras y de llanura no tienen equivalente en agua:
        # el SMN publica solo centimetros.
        raise SinUmbral(
            f"nieve: el perfil {perfil_nieve(region, altitud, tabla)!r} no publica {variable!r}"
        )
    return _nivel_por_escala(magnitud, escala)


def nivel_maximo(*niveles: str | None) -> str:
    """El mas alto de varios niveles. `None` y `verde` no aportan."""
    orden = {n: i for i, n in enumerate(NIVELES)}
    mejor = VERDE
    for nivel in niveles:
        if nivel and orden.get(nivel, 0) > orden[mejor]:
            mejor = nivel
    return mejor


def clasificar_viento(
    region: str | None,
    altitud: str = "llanura",
    *,
    sostenido_kmh: float | None = None,
    rafaga_kmh: float | None = None,
    zonda: bool = False,
    umbrales: dict | None = None,
) -> str:
    """El SMN alerta por viento sostenido O por rafaga: gana el mas alto.

    "Un alerta por viento se emite ante un pronostico de vientos sostenidos o
    de rafagas superiores al umbral correspondiente para la region"
    (Umbrales.pdf, pag. 7).

    Con `zonda=True` se aplica el criterio IANIGLA, que se define SOLO por
    rafaga: el viento sostenido no tiene umbral y se ignora.
    """
    if zonda:
        if rafaga_kmh is None:
            raise SinUmbral("zonda: el criterio IANIGLA es por rafaga y no hay rafaga")
        return clasificar("zonda", rafaga_kmh, region, altitud, umbrales=umbrales)
    niveles = []
    if sostenido_kmh is not None:
        niveles.append(clasificar("viento", sostenido_kmh, region, altitud,
                                  variable="sostenido_kmh", umbrales=umbrales))
    if rafaga_kmh is not None:
        niveles.append(clasificar("viento", rafaga_kmh, region, altitud,
                                  variable="rafaga_kmh", umbrales=umbrales))
    if not niveles:
        raise SinUmbral("viento: no hay ni sostenido ni rafaga")
    return nivel_maximo(*niveles)


def clasificar_nieve(
    region: str | None,
    altitud: str = "llanura",
    *,
    cm_24h: float | None = None,
    mm_equivalente: float | None = None,
    umbrales: dict | None = None,
) -> str:
    """Doble umbral del SMN: centimetros acumulados O equivalente en agua.

    "Los alertas por nevadas se emiten teniendo en cuenta dos tipos de
    umbrales: la altura (cm) de nieve acumulada en el suelo o el volumen (mm)
    de la lluvia que se obtendria si se derritiera toda esa nieve"
    (Umbrales.pdf, pag. 9). Gana el mas alto de los dos.

    Ojo con la ventana del equivalente en agua: 12 h en cordillera, 24 h en
    Patagonia. Esta en `nieve.<perfil>.mm_equivalente_horas`.
    """
    niveles = []
    if cm_24h is not None:
        niveles.append(clasificar("nieve", cm_24h, region, altitud,
                                  variable="cm_24h", umbrales=umbrales))
    if mm_equivalente is not None:
        try:
            niveles.append(clasificar("nieve", mm_equivalente, region, altitud,
                                      variable="mm_equivalente", umbrales=umbrales))
        except SinUmbral:
            # Sierras y llanura no publican equivalente en agua: no es un error
            # si ya tenemos los centimetros.
            if not niveles:
                raise
    if not niveles:
        raise SinUmbral("nieve: no hay ni centimetros ni equivalente en agua")
    return nivel_maximo(*niveles)


def horas_equivalente_agua(region: str | None, altitud: str = "llanura") -> int | None:
    """Ventana del umbral de equivalente en agua de nieve (12 h o 24 h).

    Se expone porque es el error facil de cometer: la cordillera lo mide sobre
    12 h y la Patagonia sobre 24 h, y el motor tiene que acumular la serie de
    `weather_samples` sobre la ventana correcta.
    """
    tabla = cargar_umbrales()
    return tabla["nieve"][perfil_nieve(region, altitud, tabla)].get("mm_equivalente_horas")


# ------------------------------------------------- lectura de los textos del SMN

# El SMN escribe la magnitud pronosticada de dos formas distintas y NO
# significan lo mismo:
#
#   "valores de nieve acumulada entre 30 y 60 centimetros"  -> RANGO pronosticado
#   "con rafagas que pueden superar los 120 km/h"           -> PISO, una hedge
#
# La diferencia importa y esta medida: si se toma el piso como si fuera el
# pronostico, las 10 alertas de Zonda de la muestra real (rafagas "que pueden
# superar los 70 km/h", declaradas AMARILLAS por el SMN) se clasifican naranja
# por el criterio IANIGLA y la distribucion se va al 17 % de naranjas, contra
# el "< 10 %" que el propio SMN declara. Con el rango, no.
_RANGO = re.compile(
    r"entre\s+(\d+(?:[.,]\d+)?)\s*(?:y|a)\s+(\d+(?:[.,]\d+)?)\s*"
    r"(mm|mil[ií]metros|cm|cent[ií]metros|km\s*/\s*h)",
    re.IGNORECASE,
)
_PISO = re.compile(
    r"(?:superar|superiores\s+a|mayores\s+a|de\s+hasta)\s+(?:los\s+|las\s+)?"
    r"(\d+(?:[.,]\d+)?)\s*(mm|mil[ií]metros|cm|cent[ií]metros|km\s*/\s*h)",
    re.IGNORECASE,
)

_UNIDADES = {
    "mm": "mm", "milimetros": "mm", "milímetros": "mm",
    "cm": "cm", "centimetros": "cm", "centímetros": "cm",
}


def _unidad(texto: str) -> str:
    plano = " ".join(texto.lower().split()).replace(" ", "")
    return _UNIDADES.get(plano, "kmh")


def magnitudes_de_texto(texto: str | None) -> dict:
    """Extrae del texto de un aviso del SMN lo que el SMN dice que va a pasar.

    Devuelve ``{"rango": {unidad: (min, max)}, "piso": {unidad: valor}}``, con
    unidades ``mm`` | ``cm`` | ``kmh``. Se devuelven por separado justamente
    porque no valen lo mismo (ver el comentario de arriba): el rango es el
    pronostico, el piso es una salvedad.

    No infiere nada: si el texto no trae numeros, los diccionarios vienen
    vacios.
    """
    rango: dict[str, tuple[float, float]] = {}
    piso: dict[str, float] = {}
    if not texto:
        return {"rango": rango, "piso": piso}

    for desde, hasta, unidad in _RANGO.findall(texto):
        clave = _unidad(unidad)
        valores = (float(desde.replace(",", ".")), float(hasta.replace(",", ".")))
        rango.setdefault(clave, valores)
    for valor, unidad in _PISO.findall(texto):
        clave = _unidad(unidad)
        piso.setdefault(clave, float(valor.replace(",", ".")))
    return {"rango": rango, "piso": piso}
