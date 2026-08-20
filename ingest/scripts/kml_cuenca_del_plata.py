"""Convierte `Monitoreo Cuenca del Plata.kmz` en el catálogo congelado.

Se corre UNA VEZ, a mano, y su salida (`config/catalogos/estaciones_cuenca_plata.json`)
es lo que va al repo. El KML no se lee en producción: es un archivo que alguien
armó en Google Earth, no un servicio con contrato.

    uv run python scripts/kml_cuenca_del_plata.py ~/Downloads/"Monitoreo Cuenca del Plata.kmz"

QUÉ ENTRA Y QUÉ NO
==================
Entra: cada punto que es una ESTACIÓN de un tercero con el link a donde publica.
No entra:

* la carpeta `PNA ALTURAS RIOS` (83 puntos) — son los mismos puertos de
  `puertos_pna` (migración 098), que ya tiene umbrales y ya se ingiere;
* `ANA Brasil cuencas de aporte` — son polígonos de región hidrográfica, no
  estaciones, y las estaciones de ANA que sí leemos están en
  `config/estaciones_hidro.yaml`;
* la marca de posición sin título del nivel raíz.

`pais` ES EL DEL OPERADOR, NO EL DE LA REGLA
============================================
Se asigna por quién publica. En el borde no siempre coinciden: Villeta y
Alberdi (DMH Paraguay) caen dentro del polígono IGN de Formosa, e Itá Corá,
Cerrito y Panchito López están sobre la margen argentina del Paraná aunque los
publique Paraguay. Hoy no hay con qué resolverlo, así que se declara el criterio
en vez de fingir precisión. Ninguna decisión del sistema depende hoy de este
campo.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

RAIZ = Path(__file__).resolve().parents[1]
SALIDA = RAIZ / "config" / "catalogos" / "estaciones_cuenca_plata.json"

# Carpeta del KML -> (operador, país del operador, red, río). El nombre de la
# carpeta es la única clasificación que trae el archivo: no hay `<Schema>` como
# en los KMZ del CIPET. El río viene de la carpeta sólo donde la carpeta ES un
# río; donde no, sale del nombre del punto o queda en NULL.
CARPETAS = {
    "Rio Parana  Dirección de Meteorología e Hidrología Py": ("dmh_py", "PY", "altura", "PARANA"),
    "RIO PARAGUAY  Dirección de Meteorología e Hidrología Py": ("dmh_py", "PY", "altura", "PARAGUAY"),
    "BRASIL": ("copel", "BR", "altura", None),
    "Salado SF  UNL": ("unl_fich", "AR", "altura", "SALADO"),
    "COREBE": ("corebe", "AR", None, None),
    "Gestion de Riesgo Santa Fe": ("gdr_santafe", "AR", "altura", None),
    "Pilcomayo.net": ("pilcomayo_net", "BO", "altura", "PILCOMAYO"),
    "ESTACIONES METEOROLOGICAS PILCOMAYO.NET": ("pilcomayo_net", "BO", "precipitacion", None),
    "SINAMHI BOLIVIA": ("senamhi_bo", "BO", None, None),
    "SINAMHI Bolivia": ("senamhi_bo", "BO", "precipitacion", None),
    "Precipitación": ("redes_provinciales", "AR", "precipitacion", None),
}

EXCLUIDAS = {
    "PNA ALTURAS RIOS": "ya está en puertos_pna (migración 098) y se ingiere",
    "ANA Brasil  cuencas de aporte": "son polígonos de cuenca, no estaciones",
}

# Estaciones que NO se activan aunque entren al catálogo, con el motivo. Es la
# misma regla que `sources/ohmc` aplica contra `smn-tiepre`: una estación que ya
# leemos por otro operador no vuelve a entrar, porque le regalaría al motor una
# "corroboración entre fuentes independientes" que no existe.
INACTIVAS = {
    ("dmh_py", "2000082001"): (
        "es la MISMA regla que `ana:66825000` LADÁRIO (BASE NAVAL), a 1 km, que "
        "ya se ingiere por ANA. DMH Paraguay la republica porque es la "
        "referencia aguas arriba del Paraguay, pero no es un sensor distinto."
    ),
}

NS = {"kml": "http://www.opengis.net/kml/2.2"}


def _tag(e: ET.Element) -> str:
    return e.tag.split("}")[-1]


def _texto_kml(ruta: Path) -> str:
    if zipfile.is_zipfile(ruta):
        with zipfile.ZipFile(ruta) as z:
            kmls = [n for n in z.namelist() if n.lower().endswith(".kml")]
            if not kmls:
                raise SystemExit(f"{ruta}: el KMZ no contiene ningún .kml")
            return z.read(kmls[0]).decode("utf-8", errors="replace")
    return ruta.read_text(encoding="utf-8", errors="replace")


def _placemarks(nodo: ET.Element, camino: tuple[str, ...] = ()):
    for hijo in nodo:
        clase = _tag(hijo)
        if clase in ("Folder", "Document"):
            nombre = hijo.find("{*}name")
            yield from _placemarks(
                hijo, camino + ((nombre.text if nombre is not None else "?"),)
            )
        elif clase == "Placemark":
            yield camino, hijo


def _codigo(operador: str, nombre: str, url: str | None) -> str:
    """El id de la URL cuando la fuente publica por estación; si no, el nombre.

    `dmh_py` y `unl_fich` publican una página por estación y ese id es la
    identidad con la que se consulta: usar el nombre ahí sería tirar la única
    clave estable que trae el archivo.
    """
    if url:
        m = re.search(r"[?&]id=(\d+)", url) or re.search(
            r"alturas-rio-salado-historico/(\d+)", url
        )
        if m:
            return m.group(1)
    limpio = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    limpio = re.sub(r"[^a-z0-9]+", "_", limpio.lower()).strip("_")
    return f"{operador}_{limpio}"


def _rio(nombre: str) -> tuple[str, str | None]:
    """'Estación: EMBARCACIÓN - Río Bermejo' -> ('EMBARCACIÓN', 'BERMEJO')."""
    limpio = re.sub(r"^\s*[Ee]staci[oó]n:\s*", "", nombre).strip()
    m = re.match(r"^(.*?)\s*-\s*[Rr]í?o\s+(.+)$", limpio)
    if m:
        return m.group(1).strip(), m.group(2).strip().upper()
    return limpio, None


def convertir(ruta: Path) -> dict:
    raiz = ET.fromstring(_texto_kml(ruta))
    filas: list[dict] = []
    indice: dict[tuple[str, str], dict] = {}
    saltadas: dict[str, int] = {}

    for camino, pm in _placemarks(raiz):
        carpeta = camino[-1] if camino else ""
        if carpeta in EXCLUIDAS or carpeta not in CARPETAS:
            saltadas[carpeta] = saltadas.get(carpeta, 0) + 1
            continue

        operador, pais, red, rio_carpeta = CARPETAS[carpeta]
        nombre_nodo = pm.find("{*}name")
        nombre = (nombre_nodo.text or "").strip() if nombre_nodo is not None else ""
        if not nombre:
            saltadas["(sin nombre)"] = saltadas.get("(sin nombre)", 0) + 1
            continue

        coords = pm.find(".//{*}Point/{*}coordinates")
        if coords is None or not (coords.text or "").strip():
            saltadas["(sin punto)"] = saltadas.get("(sin punto)", 0) + 1
            continue
        lon, lat, *_ = (coords.text or "").strip().split(",")

        desc = pm.find("{*}description")
        urls = re.findall(r"https?://[^\s\"<>&]+", (desc.text or "") if desc is not None else "")
        url = urls[0] if urls else None

        limpio, rio = _rio(nombre)
        rio = rio or rio_carpeta
        codigo = _codigo(operador, limpio, url)
        inactiva = INACTIVAS.get((operador, codigo))

        # Una estación que aparece en Alturas Y en Precipitación es UNA estación
        # que mide dos cosas, no dos estaciones: `(operador, codigo)` es la clave
        # de `estaciones_hidro` y separarlas por red la partiría en dos. Se
        # fusiona y `red` queda con las dos.
        previa = indice.get((operador, codigo))
        if previa is not None:
            redes = {r for r in (previa["red"], red) if r}
            previa["red"] = ",".join(sorted(redes)) or None
            previa["rio"] = previa["rio"] or rio
            previa["url_publicacion"] = previa["url_publicacion"] or url
            continue

        fila = {
            "operador": operador,
            "codigo": codigo,
            "nombre": limpio,
            "rio": rio,
            "pais": pais,
            "red": red,
            # SIN redondear: un catálogo congelado con coordenadas
            # redondeadas ya duplicó las 21 presas a 42 (tests/test_catalogos.py).
            "lat": float(lat),
            "lon": float(lon),
            "url_publicacion": url,
            "activa": inactiva is None,
            "notas": inactiva,
        }
        indice[(operador, codigo)] = fila
        filas.append(fila)

    filas.sort(key=lambda f: (f["operador"], f["codigo"]))
    return {
        "_catalogo": "estaciones_cuenca_plata",
        "_origen": (
            "KMZ `Monitoreo Cuenca del Plata` armado a mano en Google Earth "
            "(195 puntos). Convertido por ingest/scripts/kml_cuenca_del_plata.py."
        ),
        "_que_es": (
            "Estaciones hidrológicas y pluviométricas de TERCEROS en la Cuenca "
            "del Plata, con dónde publica cada una. Es el mapa de a quién "
            "preguntarle, no una medición: sólo `dmh_py` tiene ingesta hoy. El "
            "resto entra como hueco DECLARADO y sale en /cobertura."
        ),
        "_pais": (
            "Es el país del OPERADOR, no el de la regla. En el borde no siempre "
            "coinciden (Villeta y Alberdi caen dentro del polígono IGN de "
            "Formosa; Itá Corá, Cerrito y Panchito López están sobre la margen "
            "argentina del Paraná y los publica Paraguay). Ninguna decisión del "
            "sistema depende hoy de este campo."
        ),
        "_excluido": EXCLUIDAS,
        "_congelado_en": date.today().isoformat(),
        "_leeme": (
            "Copia congelada. El KML no se vuelve a leer en producción: es un "
            "archivo de escritorio, no un servicio con contrato. Para "
            "regenerarlo, correr el script del _origen. Ver "
            "ingest/sources/catalogos.py."
        ),
        "filas": filas,
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(f"uso: {sys.argv[0]} <ruta al .kmz/.kml>")
    doc = convertir(Path(sys.argv[1]).expanduser())
    SALIDA.write_text(
        json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    por_operador: dict[str, int] = {}
    for fila in doc["filas"]:
        por_operador[fila["operador"]] = por_operador.get(fila["operador"], 0) + 1
    print(f"{SALIDA}: {len(doc['filas'])} estaciones")
    for operador, n in sorted(por_operador.items()):
        print(f"  {operador:20} {n}")


if __name__ == "__main__":
    main()
