"""Piezas compartidas por las tres fuentes de pasos fronterizos.

Lo unico que hace falta para que el dedup una los tres reportes en un solo
evento es que las tres fuentes llamen igual al mismo paso. Eso es
`normalizar_nombre_paso`, con la tabla editable en
`ingest/config/pasos_fronterizos.yaml`.

Lo segundo es el **regimen operativo** del paso (`regimen_paso`,
`cierre_es_estado_normal`): la tabla `regimen` del mismo YAML, sacada del campo
`fecha_schema` del padron del Ministerio de Seguridad, dice si un paso abre con
horario, si es estacional, o si no abre nunca. Sirve para no publicar como
novedad un cierre que es el estado normal del paso (ver FUENTE.md).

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
        "regimen": {str(k): str(v) for k, v in (datos.get("regimen") or {}).items()},
        "meses_cerrados": {
            str(k): {int(m) for m in (v or [])}
            for k, v in (datos.get("meses_cerrados") or {}).items()
        },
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


# Palabras que, entre parentesis, NO son una aclaracion sino la MODALIDAD del
# cruce: el mismo topónimo con dos modalidades son dos pasos distintos, con
# estado operativo propio. Vocabulario alineado con `cruce_pfi` de la capa
# `ign:pasos_de_fronteras_internacionales` (TERRESTRE / FLUVIAL / LACUSTRE), que
# es la unica fuente conocida que publica la modalidad (ver
# `docs/pasos_ign_diff.md`).
MODALIDADES_CRUCE = ("fluvial", "lacustre", "terrestre", "balsa", "peatonal", "ferroviario")


def modalidad_de_cruce(nombre: str | None) -> str | None:
    """'Hua Hum (Fluvial)' -> 'fluvial'. None si el parentesis es otra cosa.

    "Río Bella Vista (Ex Radman)" devuelve None: "Ex Radman" es un nombre
    anterior, no una modalidad, y no parte el paso en dos.
    """
    if not nombre:
        return None
    for aclaracion in re.findall(r"\((.*?)\)", nombre):
        palabras = set(re.split(r"[^a-z0-9]+", sin_acentos(aclaracion)))
        for modalidad in MODALIDADES_CRUCE:
            if modalidad in palabras:
                return modalidad
    return None


def clave_paso(nombre: str | None, config: dict | None = None) -> str | None:
    """Id canonico del paso **incluyendo la modalidad del cruce** si la declara.

    Es `normalizar_nombre_paso` + un sufijo cuando el nombre publicado dice
    entre parentesis que ese cruce es por agua (o a pie, o en tren). Existe por
    un caso medido y por lo que costo:

    Gendarmeria lista `Hua Hum` (oid 30) y `Hua Hum (Fluvial)` (oid 31) como dos
    registros con **estado operativo independiente** — el 2026-08-19 el terrestre
    estaba Abierto y el fluvial Cerrado. `normalizar_nombre_paso` borra los
    parentesis (y hace bien: "Sistema Cristo Redentor" y "Cristo Redentor" son el
    mismo paso), asi que los dos daban `hua_hum`, caian en el mismo evento y el
    dashboard mostraba cerrado un paso que el portal daba abierto.

    Un cruce terrestre y una balsa **no son el mismo hecho vial**, que es
    exactamente la distincion que ya sostiene `paso_continuidad_vial` (migracion
    077): al fluvial no hay ruta a la que llegar. La clave se separa aca, en la
    identidad, para que no haya que deshacerlo despues.

    La modalidad viaja pegada a la clave (`hua_hum_fluvial`) y por lo tanto al
    nombre para mostrar (`nombre_canonico` -> "Hua Hum Fluvial") y a
    `observations.localidad`, que es la llave con la que el dedup cruza las tres
    fuentes. Sin parentesis en el nombre para mostrar, a proposito:
    `paso_localidad_clave()` (la version SQL de esta normalizacion, migracion
    077) tambien los borra, y "Hua Hum (Fluvial)" habria vuelto a colapsar
    contra el terrestre del lado de la base.
    """
    base = normalizar_nombre_paso(nombre, config)
    if not base:
        return None
    modalidad = modalidad_de_cruce(nombre)
    if not modalidad or base.endswith(f"_{modalidad}"):
        return base
    cfg = config or cargar_config()
    con_modalidad = f"{base}_{modalidad}"
    # El alias manda: si el YAML declara que esa combinacion es en realidad otro
    # paso ya conocido, gana la tabla.
    return cfg["alias"].get(con_modalidad, con_modalidad)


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


REGIMEN_DESCONOCIDO = "desconocido"


def regimen_paso(clave: str | None, config: dict | None = None) -> str:
    """Regimen operativo del paso: operativo | estacional | no_habilitado | desconocido.

    Sale de la tabla `regimen` del YAML, que a su vez sale del campo
    `fecha_schema` del padron del Ministerio de Seguridad (formato OSM
    `opening_hours`). Un paso que no esta en la tabla es `desconocido`: no
    sabemos nada de el, y lo que no se sabe no se inventa.
    """
    if not clave:
        return REGIMEN_DESCONOCIDO
    cfg = config or cargar_config()
    return cfg["regimen"].get(clave, REGIMEN_DESCONOCIDO)


def cierre_es_estado_normal(
    clave: str | None, ahora: datetime | None = None, config: dict | None = None
) -> str | None:
    """Devuelve el motivo por el que un "cerrado" NO es una novedad, o None.

    Un paso que no abre nunca (`no_habilitado`) o que esta dentro de su tramo
    del anio en `off` (`estacional`) esta cerrado *por definicion*: publicarlo
    como evento vigente es lo mismo que publicar el cierre nocturno de un paso
    con horario. Es la decision que ya estaba tomada para Agua Negra
    (`Jun-Oct off`) y para el cierre "Fuera de Horario de Atencion al Publico",
    extendida al resto del padron.

    Devuelve `"no_habilitado"` / `"estacional"` para poder contarlo y dejarlo
    en el log y en `ingestion_runs.nota`, en vez de descartar en silencio.
    """
    cfg = config or cargar_config()
    regimen = regimen_paso(clave, cfg)
    if regimen == "no_habilitado":
        return "no_habilitado"
    if regimen == "estacional":
        momento = ahora or datetime.now(timezone.utc)
        # El padron declara los meses en hora local; el mes no cambia por 3 h.
        if momento.month in cfg["meses_cerrados"].get(clave, set()):
            return "estacional"
    return None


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
