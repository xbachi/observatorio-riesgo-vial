"""Convierte las dos capas del IGN del Google Earth en catálogos congelados.

Se corre UNA VEZ, a mano; su salida va al repo y el KML no se vuelve a leer en
producción (mismo criterio que `kml_cuenca_del_plata.py`).

    uv run python scripts/kml_catalogos_contexto.py \
        ~/Downloads/"puentes ffcc.kml" \
        ~/Downloads/puntos_de_puertos_y_muelles_BB005.kml

`puntos_operativos.json` NO sale de acá: son 13 puntos curados a mano y el
archivo se edita a mano, con `origen: curado` en cada fila. Derivarlos de un KML
con heurísticas sobre el nombre haría pasar por dato una interpretación.
"""

from __future__ import annotations

import json
import sys
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

RAIZ = Path(__file__).resolve().parents[1]
DIR_CATALOGOS = RAIZ / "config" / "catalogos"

# Bbox continental argentino con margen. Sirve para DESCARTAR un punto roto, no
# para validar finamente. Mismo criterio que `sources/cipet/kmz.py`.
BBOX_AR = (-74.0, -56.0, -53.0, -21.0)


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


def _limpiar(valor: str | None) -> str | None:
    if valor is None:
        return None
    valor = valor.strip()
    # La capa del IGN escribe la ausencia como texto. `SIN DATO` NO es un
    # valor: se guarda tal cual en `propiedades` (auditable) pero la columna
    # queda en NULL, que es lo que significa.
    if not valor or valor.upper() in {"SIN DATO", "SIN INFORMACION", "S/D"}:
        return None
    return valor


def _placemarks(raiz: ET.Element):
    for pm in (e for e in raiz.iter() if _tag(e) == "Placemark"):
        campos = {
            x.get("name"): (x.text or "").strip()
            for x in pm.iter()
            if _tag(x) == "SimpleData"
        }
        coords = pm.find(".//{*}Point/{*}coordinates")
        if coords is None or not (coords.text or "").strip():
            yield campos, None, None
            continue
        lon, lat, *_ = (coords.text or "").strip().split(",")
        # SIN redondear: un catálogo congelado con coordenadas redondeadas ya
        # duplicó las 21 presas a 42 (ver tests/test_catalogos.py).
        yield campos, float(lat), float(lon)


def _en_argentina(lat: float, lon: float) -> bool:
    lon_min, lat_min, lon_max, lat_max = BBOX_AR
    return lon_min <= lon <= lon_max and lat_min <= lat <= lat_max


def cruces_agua(ruta: Path) -> dict:
    raiz = ET.fromstring(_texto_kml(ruta))
    filas, descartadas = [], 0
    for campos, lat, lon in _placemarks(raiz):
        union = (campos.get("UNION") or "").strip()
        tipo = (campos.get("TIPO") or "").strip()
        if not union or not tipo or lat is None or not _en_argentina(lat, lon):
            descartadas += 1
            continue
        filas.append(
            {
                "union_id": union,
                "tipo": tipo,
                "material": _limpiar(campos.get("MATERIAL")),
                "obstaculo": _limpiar(campos.get("OBSTACULO")),
                # `estado` conserva `SIN DATO`: acá la abstención del
                # relevamiento ES el dato (1.281 puntos), y aplanarla a NULL la
                # haría indistinguible de un campo que la capa no trae.
                "estado": (campos.get("ESTADO") or "").strip() or None,
                "provincia_declarada": _limpiar(campos.get("PROVINCIA")),
                "pais": _limpiar(campos.get("PAIS")),
                "hoja": _limpiar(campos.get("HOJA")),
                "observaciones": _limpiar(campos.get("OBSERVACIO")),
                "lat": lat,
                "lon": lon,
                "propiedades": campos,
            }
        )
    filas.sort(key=lambda f: f["union_id"])
    return {
        "_catalogo": "cruces_agua",
        "_origen": (
            "Capa del IGN de cruces de agua, en el Google Earth con el nombre "
            "engañoso `puentes ffcc.kml`: NO es ferroviaria. Convertida por "
            "ingest/scripts/kml_catalogos_contexto.py."
        ),
        "_que_es": (
            "Dónde una traza cruza agua: puentes, vados, badenes, diques, "
            "represas, con material, obstáculo y estado. CONTEXTO OPERATIVO, no "
            "entra al motor. Un vado sobre un tramo es exposición a crecida, "
            "pero no es señal hasta que haya impactos que lo calibren."
        ),
        "_descartadas": descartadas,
        "_congelado_en": date.today().isoformat(),
        "_leeme": (
            "Copia congelada; el KML no se lee en producción. Ver "
            "ingest/sources/catalogos.py y la migración 118."
        ),
        "filas": filas,
    }


def puertos_ign(ruta: Path) -> dict:
    raiz = ET.fromstring(_texto_kml(ruta))
    filas, descartadas = [], 0
    for campos, lat, lon in _placemarks(raiz):
        gid = (campos.get("gid") or "").strip()
        # 13 muelles del Nahuel Huapi vienen SIN `fna` ni `nam`. No se
        # descartan (existen y están sobre la traza que nos importa) ni se les
        # inventa un nombre propio: se cae al descriptor de la propia capa
        # (`gna` = "Muelle"), que es lo que la capa afirma que son. El `fna`
        # vacío queda en `propiedades`, auditable.
        nombre = (
            _limpiar(campos.get("fna"))
            or _limpiar(campos.get("nam"))
            or _limpiar(campos.get("gna"))
            or _limpiar(campos.get("objeto"))
        )
        if not gid or not nombre or lat is None or not _en_argentina(lat, lon):
            descartadas += 1
            continue
        filas.append(
            {
                "gid": gid,
                "nombre": nombre,
                "nombre_propio": bool(_limpiar(campos.get("fna")) or _limpiar(campos.get("nam"))),
                "tipo": _limpiar(campos.get("gna")),
                "nam": _limpiar(campos.get("nam")),
                "objeto": _limpiar(campos.get("objeto")),
                "fdc": _limpiar(campos.get("fdc")),
                "sag": _limpiar(campos.get("sag")),
                "lat": lat,
                "lon": lon,
                "propiedades": campos,
            }
        )
    filas.sort(key=lambda f: int(f["gid"]) if f["gid"].isdigit() else 0)
    return {
        "_catalogo": "puertos_ign",
        "_origen": (
            "Capa BB005 del IGN (`puntos_de_puertos_y_muelles_BB005.kml`). "
            "Convertida por ingest/scripts/kml_catalogos_contexto.py."
        ),
        "_que_es": (
            "160 puertos y muelles. CONTEXTO OPERATIVO, no entra al motor. NO "
            "es `puertos_pna`, que es el catálogo de hidrómetros de Prefectura: "
            "uno dice dónde se carga un barco, el otro dónde hay una regla que "
            "mide el río."
        ),
        "_descartadas": descartadas,
        "_congelado_en": date.today().isoformat(),
        "_leeme": (
            "Copia congelada; el KML no se lee en producción. Ver "
            "ingest/sources/catalogos.py y la migración 118."
        ),
        "filas": filas,
    }


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(f"uso: {sys.argv[0]} <puentes ffcc.kml> <puertos BB005.kml>")
    for nombre, doc in (
        ("cruces_agua", cruces_agua(Path(sys.argv[1]).expanduser())),
        ("puertos_ign", puertos_ign(Path(sys.argv[2]).expanduser())),
    ):
        destino = DIR_CATALOGOS / f"{nombre}.json"
        destino.write_text(
            json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        print(f"{destino}: {len(doc['filas'])} filas, {doc['_descartadas']} descartadas")


if __name__ == "__main__":
    main()
