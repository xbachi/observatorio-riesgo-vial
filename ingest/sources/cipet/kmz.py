"""Parser de los KMZ del CIPET (hospitales, comisarías, bomberos).

Lógica pura: no toca la red ni la base. Ver FUENTE.md para el spike y las
trampas del formato; acá abajo cada una queda anotada donde se resuelve.

Sin dependencias nuevas: `zipfile` + `xml.etree.ElementTree` de la stdlib.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

log = logging.getLogger(__name__)

NS = {"kml": "http://www.opengis.net/kml/2.2"}

# La categoría sale del `<Schema>`, NUNCA del nombre del archivo: el archivo
# llegó como `bomberos(fuente CIPET) (1).kmz` y el `<Document>` interno de
# bomberos se llama `bomberos santa fe.kml` aunque traiga los 1.203 puntos de
# todo el país.
CATEGORIA_POR_SCHEMA = {
    "cipet_hospitales": "hospital",
    "cipet_policia": "comisaria",
    "cipet_bomberos": "bomberos",
}

# Bbox continental argentino con margen. Sirve para descartar, no para validar
# finamente: lo que importa es que un placemark con la coordenada rota no entre.
BBOX_AR = (-74.0, -56.0, -53.0, -21.0)  # lon_min, lat_min, lon_max, lat_max


class KmzDesconocido(ValueError):
    """El KMZ no declara ninguno de los tres schemas conocidos del CIPET."""


def reparar_encoding(texto: str) -> str:
    """Repara el doble encoding UTF-8 (`GRAL: BÃ¡sicas` -> `GRAL: Básicas`).

    Son 11 registros (10 hospitales, 1 comisaría). Se reintenta sólo si el
    texto tiene la firma del mojibake; si la vuelta latin-1 falla, se devuelve
    el original — reparar mal es peor que no reparar.
    """
    if not texto or not re.search(r"[ÃÂ][\x80-\xbf]", texto):
        return texto
    try:
        return texto.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto


def _limpiar(valor: str | None) -> str | None:
    if valor is None:
        return None
    valor = reparar_encoding(valor).strip()
    return valor or None


def _entero(valor: str | None) -> int | None:
    valor = _limpiar(valor)
    if valor is None:
        return None
    m = re.search(r"-?\d+", valor.replace(".", ""))
    return int(m.group()) if m else None


def _fecha(valor: str | None) -> date | None:
    """`fecha_de_r`/`fecha_de_a` vienen como dd/mm/aaaa."""
    valor = _limpiar(valor)
    if valor is None:
        return None
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", valor)
    if not m:
        return None
    d, mes, a = (int(g) for g in m.groups())
    try:
        return date(a, mes, d)
    except ValueError:
        return None


def _texto_kml(ruta_zip_o_kml: Path) -> str:
    """Devuelve el KML de adentro del KMZ (o el archivo, si ya es .kml)."""
    if zipfile.is_zipfile(ruta_zip_o_kml):
        with zipfile.ZipFile(ruta_zip_o_kml) as z:
            kmls = [n for n in z.namelist() if n.lower().endswith(".kml")]
            if not kmls:
                raise KmzDesconocido(f"{ruta_zip_o_kml}: el KMZ no contiene ningún .kml")
            return z.read(kmls[0]).decode("utf-8", errors="replace")
    return ruta_zip_o_kml.read_text(encoding="utf-8", errors="replace")


def detectar_categoria(raiz: ET.Element) -> str:
    """Categoría por el `name`/`id` del `<Schema>`, a cualquier profundidad."""
    for schema in raiz.iter():
        if not schema.tag.endswith("}Schema") and schema.tag != "Schema":
            continue
        for clave in (schema.get("name"), schema.get("id")):
            if not clave:
                continue
            for nombre_schema, categoria in CATEGORIA_POR_SCHEMA.items():
                if nombre_schema in clave:
                    return categoria
    raise KmzDesconocido(
        "el KMZ no declara ningún schema conocido del CIPET "
        f"({', '.join(CATEGORIA_POR_SCHEMA)})"
    )


def _punto(placemark: ET.Element) -> tuple[float, float] | None:
    """`<Point><coordinates>` -> (lon, lat).

    SIEMPRE de acá, NUNCA de los atributos `x_coord`/`y_coord`: valen 0 en 345
    hospitales y 80 comisarías, y cuando no valen 0 difieren del punto real
    hasta ~800 m (ver FUENTE.md §2).
    """
    coords = placemark.find(".//kml:Point/kml:coordinates", NS)
    if coords is None or not (coords.text or "").strip():
        return None
    partes = coords.text.strip().split(",")
    if len(partes) < 2:
        return None
    try:
        return float(partes[0]), float(partes[1])
    except ValueError:
        return None


def _campos(placemark: ET.Element) -> dict[str, str]:
    crudos: dict[str, str] = {}
    for simple in placemark.findall(".//kml:SimpleData", NS):
        nombre = simple.get("name")
        if nombre:
            crudos[nombre] = reparar_encoding((simple.text or "").strip())
    return crudos


def _direccion(crudos: dict[str, str]) -> str | None:
    calle = _limpiar(crudos.get("calle"))
    nro = _limpiar(crudos.get("nro"))
    if calle and nro:
        return f"{calle} {nro}"
    return calle or nro


def _atencion_24h(crudos: dict[str, str]) -> bool | None:
    """Sólo hospitales traen `modalidad`. Sin el campo no se afirma nada."""
    modalidad = crudos.get("modalidad")
    if modalidad is None:
        return None
    return "24 hora" in modalidad.lower()


RE_TELEFONO_LIBRE = re.compile(r"tel[ée]fono\s*:?\s*(.+)", re.IGNORECASE)


def _campos_desde_descripcion(placemark: ET.Element) -> dict[str, str] | None:
    """Placemark cargado a mano, sin `<SchemaData>`.

    Hay dos en el KMZ de bomberos (Bernardo de Irigoyen y Arroyo Baru, medido
    2026-08-19): alguien los agregó en Google Earth y quedaron con `<Point>`
    bueno pero sin ningún `<SimpleData>` —ni siquiera `cartodb_id`—, con todo
    el contenido en el `<description>` (primera línea el nombre, el teléfono en
    una línea aparte). Son servicios reales: descartarlos por no traer el
    formato de la tabla CartoDB sería perder dato bueno. Se los rescata con una
    identidad sintética `sd:<hash>` sobre el texto, que es estable entre
    entregas mientras el registro venga igual — y `_sin_schemadata` en
    `propiedades` deja por escrito que su identidad NO es un `cartodb_id`.
    """
    desc = placemark.find("kml:description", NS)
    texto = _limpiar(desc.text if desc is not None else None)
    if not texto:
        return None
    lineas = [ln.strip() for ln in texto.splitlines() if ln.strip()]
    if not lineas:
        return None
    crudos = {"descripcio": lineas[0], "_sin_schemadata": "true", "_description": texto}
    for linea in lineas[1:]:
        m = RE_TELEFONO_LIBRE.match(linea)
        if m:
            crudos["telefono"] = m.group(1).strip()
    return crudos


def _fila(categoria: str, placemark: ET.Element) -> dict | None:
    crudos = _campos(placemark) or _campos_desde_descripcion(placemark) or {}
    if not crudos:
        return None
    fuente_id = _limpiar(crudos.get("cartodb_id"))

    punto = _punto(placemark)
    if punto is None:
        return None
    lon, lat = punto
    lon_min, lat_min, lon_max, lat_max = BBOX_AR
    if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
        return None

    nombre = _limpiar(crudos.get("descripcio"))
    if not fuente_id:
        semilla = f"{nombre}|{lon:.7f}|{lat:.7f}"
        fuente_id = "sd:" + hashlib.sha256(semilla.encode("utf-8")).hexdigest()[:12]
    return {
        "categoria": categoria,
        "fuente_id": fuente_id,
        "nombre": nombre or f"{categoria} {fuente_id}",
        "lon": lon,
        "lat": lat,
        "provincia_declarada": _limpiar(crudos.get("provincia")),
        "localidad": _limpiar(crudos.get("localidad")),
        "partido": _limpiar(crudos.get("partido")),
        "direccion": _direccion(crudos),
        # Hospitales usan `tele_fono`; comisarías y bomberos, `telefono`.
        "telefono": _limpiar(crudos.get("telefono") or crudos.get("tele_fono")),
        "camas": _entero(crudos.get("camas")),
        "autobombas": _entero(crudos.get("autobombas")),
        "ambulancias": _entero(crudos.get("ambulancia")),
        "atencion_24h": _atencion_24h(crudos),
        "relevado_en": _fecha(crudos.get("fecha_de_r")),
        "actualizado_en": _fecha(crudos.get("fecha_de_a")),
        # Todo lo crudo, incluidos `x_coord`/`y_coord`, para poder auditar sin
        # volver a pedir el archivo.
        "propiedades": crudos,
    }


def leer_kmz(ruta: str | Path) -> tuple[str, list[dict], int]:
    """`ruta` -> (categoria, filas, descartadas).

    Busca los `<Placemark>` a CUALQUIER profundidad: hospitales y comisarías
    son `<Document><Placemark>` y bomberos es
    `<Folder><Document><Folder><Placemark>` (FUENTE.md §5).

    Las descartadas se cuentan y se devuelven, no se silencian: un descarte que
    sube de golpe es la señal de que el formato cambió.
    """
    ruta = Path(ruta)
    raiz = ET.fromstring(_texto_kml(ruta))
    categoria = detectar_categoria(raiz)

    filas: list[dict] = []
    descartadas = 0
    for placemark in raiz.findall(".//kml:Placemark", NS):
        fila = _fila(categoria, placemark)
        if fila is None:
            descartadas += 1
            continue
        filas.append(fila)

    if descartadas:
        log.warning(
            "cipet: %s: %d placemarks descartados (sin punto válido o fuera del bbox)",
            ruta.name, descartadas,
        )
    return categoria, filas, descartadas


def hash_canonico(filas: list[dict]) -> str:
    """sha256 sobre las filas normalizadas y ordenadas por `fuente_id`.

    NUNCA sobre los bytes del archivo: los exporta Google Earth Pro y el orden
    de los `<Placemark>` no es estable, así que un hash del archivo diría
    "cambió" todos los días. Mismo problema que dejó a `rutas_ra` 68 h "sin
    novedad" con 25 cortes activos (CLAUDE.md).

    Las coordenadas se redondean a 7 decimales (~1 cm) para que un cambio de
    serialización del exportador no cuente como novedad.
    """
    normalizadas = sorted(
        (
            {
                **{k: v for k, v in fila.items() if k not in ("lon", "lat", "propiedades")},
                "lon": round(fila["lon"], 7),
                "lat": round(fila["lat"], 7),
                "propiedades": dict(sorted(fila["propiedades"].items())),
                "relevado_en": fila["relevado_en"].isoformat() if fila["relevado_en"] else None,
                "actualizado_en": (
                    fila["actualizado_en"].isoformat() if fila["actualizado_en"] else None
                ),
            }
            for fila in filas
        ),
        key=lambda f: f["fuente_id"],
    )
    crudo = json.dumps(normalizadas, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()
