"""Genera `ingest/config/estaciones_tiepre.yaml` a partir del catálogo del SMN.

**Se corre a mano, una sola vez** (o cuando el SMN agregue estaciones). El
resultado se congela en el YAML y la fuente NO lo vuelve a generar en cada
corrida, por el mismo criterio con el que se hizo `estaciones_hidro.yaml`: la
conversión grados+minutos → decimal y el emparejamiento de nombres son un
trabajo de curaduría que hay que poder revisar y versionar, no algo que cambie
en silencio entre corrida y corrida.

    cd ingest && uv run python -m sources.tiepre.construir_estaciones

Tres problemas reales del catálogo (`zipopendata.php?dato=estaciones`), todos
verificados el 2026-08-16 y todos resueltos acá:

1. **Lat/lon vienen en grados y minutos, en columnas separadas.** Con el signo
   sólo en los grados: `-34 | 37` es −34° 37′ = −34,6167. Sumar el minuto con
   su signo (`-34 + 37/60`) daría −33,38, o sea 130 km al norte.

2. **El campo NOMBRE tiene 30 caracteres y los nombres más largos se cortan,
   con el resto en la línea siguiente.** Pasa en dos estaciones:
   `PRESIDENCIA ROQUE SAENZ PEÑA A` + `ERO` y
   `ESCUELA DE AVIACION MILITAR AE` + `RO`. Un parser línea a línea las lee
   como dos estaciones rotas y pierde las dos.

3. **Los nombres del catálogo NO son los del archivo de observaciones.** El
   catálogo usa el nombre aeronáutico sin acentos (`AZUL AERO`,
   `SAUCE VIEJO AERO`) y el archivo horario usa el nombre de uso (`Azul`,
   `Santa Fe`). Se normaliza (sin acentos, sin el sufijo `AERO`) y lo que no
   cierra por normalización va en `ALIAS`, a mano y a la vista.

Y una cuarta cosa que el catálogo directamente no tiene: tres estaciones que
reportan todos los días no están en él (ver `SIN_CATALOGO`).
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from pathlib import Path

import httpx
import yaml

URL_CATALOGO = "https://ssl.smn.gob.ar/dpd/zipopendata.php?dato=estaciones"

RAIZ = Path(__file__).resolve().parents[3]
DESTINO = RAIZ / "ingest" / "config" / "estaciones_tiepre.yaml"

# Nombre tal como aparece en el archivo horario -> nombre del catálogo.
# Todo lo que no resuelve la normalización automática. Se deja explícito porque
# un emparejamiento por parecido silencioso es exactamente cómo una estación
# termina con las coordenadas de otra.
ALIAS = {
    "Aeroparque Buenos Aires": "AEROPARQUE AERO",
    "Buenos Aires": "BUENOS AIRES OBSERVATORIO",
    "Córdoba Observatorio": "CORDOBA OBSERVATORIO",
    "Esc. Aviación Militar": "ESCUELA DE AVIACION MILITAR AERO",
    "Jujuy Universidad Nacional": "JUJUY U N",
    "La Quiaca": "LA QUIACA OBSERVATORIO",
    "Pcia. Roque Saenz Peña": "PRESIDENCIA ROQUE SAENZ PEÑA AERO",
    "Pilar Obs.": "PILAR OBSERVATORIO",
    # El aeropuerto de la ciudad de Santa Fe es Sauce Viejo (SAAV): el archivo
    # horario lo llama por la ciudad y el catálogo por el aeródromo.
    "Santa Fe": "SAUCE VIEJO AERO",
    "Santa Rosa del Conlara": "SANTA ROSA DE CONLARA AERO",
    "Villa María Del Río Seco": "VILLA DE MARIA DEL RIO SECO",
}

# Estaciones que reportan en el archivo horario y NO están en el catálogo del
# SMN (verificado el 2026-08-16: el catálogo trae 120 filas y el archivo 121
# estaciones, y estas tres no aparecen en ninguna variante del nombre).
#
# Las coordenadas de acá NO salen del SMN: son las del ejido urbano de la
# localidad, con la precisión que eso implica (error del orden del kilómetro,
# no de la decena de metros como en el resto). Van marcadas `origen: manual`
# para que se pueda filtrar. A escala de una regla de visibilidad —cuyo radio
# de matching contra `red_vial` son 30 km— el error no cambia nada, pero
# conviene que esté declarado y no escondido.
SIN_CATALOGO = {
    "Cipolletti": {"provincia": "RIO NEGRO", "lat": -38.9333, "lon": -68.0000, "altura_m": 265},
    "Río Colorado": {"provincia": "RIO NEGRO", "lat": -38.9833, "lon": -64.0833, "altura_m": 80},
    # Malvinas. No sirve para ninguna ruta argentina; se conserva para no
    # descartar filas en silencio y porque el archivo la trae todos los días.
    "Mount Pleasant Airport (Islas Malvinas)": {
        "provincia": "ISLAS MALVINAS", "lat": -51.8228, "lon": -58.4472, "altura_m": 73,
    },
}


def _sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def normalizar(nombre: str) -> str:
    """Clave de emparejamiento: sin acentos, en mayúsculas, sin sufijo `AERO`."""
    texto = _sin_acentos(nombre).upper()
    texto = re.sub(r"\(.*?\)", " ", texto)          # "(EX JUBANY)", "(CTES)", "(MZA)"
    texto = re.sub(r"[^A-Z0-9 ]", " ", texto)       # puntos de "OBS.", "B.A."
    texto = re.sub(r"\bAERO\b", " ", texto)
    return " ".join(texto.split())


def descargar_catalogo() -> str:
    with httpx.Client(timeout=60.0) as cliente:
        respuesta = cliente.get(URL_CATALOGO)
    respuesta.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(respuesta.content)) as z:
        nombre = z.namelist()[0]
        return z.read(nombre).decode("latin-1")


# El campo NOMBRE ocupa los primeros 30 caracteres SIEMPRE, y no se puede
# separar por espacios: cuando el nombre los llena por completo queda un solo
# espacio antes de la provincia (`PRESIDENCIA ROQUE SAENZ PEÑA A CHACO`) y
# cualquier regex de "dos o más espacios" lo parte mal. Se corta por posición.
ANCHO_NOMBRE = 30

# Lo que sigue al nombre: provincia (con espacios) y siete números.
PATRON_RESTO = re.compile(
    r"^\s*(.*?)\s{2,}(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(\d+)\s*(\S*)\s*$"
)


def parsear_catalogo(texto: str) -> list[dict]:
    """Filas del catálogo, reuniendo los nombres partidos por el corte de 30."""
    lineas = texto.splitlines()[2:]  # dos líneas de encabezado
    estaciones: list[dict] = []
    for cruda in lineas:
        linea = cruda.rstrip()
        if not linea.strip():
            continue
        nombre = linea[:ANCHO_NOMBRE].strip()
        m = PATRON_RESTO.match(linea[ANCHO_NOMBRE:])
        if m is None:
            # Cola de un nombre cortado en el carácter 30: pertenece a la
            # estación anterior. Sin esto se pierden dos estaciones.
            if estaciones and re.fullmatch(r"[A-ZÑ ]+", linea.strip()):
                estaciones[-1]["nombre_catalogo"] += linea.strip()
                continue
            raise ValueError(f"línea del catálogo que no se entiende: {linea!r}")
        provincia, lat_gr, lat_min, lon_gr, lon_min, altura, numero, oaci = m.groups()
        estaciones.append({
            "nombre_catalogo": nombre.strip(),
            "provincia": provincia.strip(),
            # El signo está SÓLO en los grados: el minuto se resta si el grado
            # es negativo. Argentina entera es sur y oeste, así que en la
            # práctica siempre resta, pero la fórmula no depende de eso.
            "lat": round(int(lat_gr) + (1 if int(lat_gr) >= 0 else -1) * int(lat_min) / 60, 5),
            "lon": round(int(lon_gr) + (1 if int(lon_gr) >= 0 else -1) * int(lon_min) / 60, 5),
            "altura_m": int(altura),
            "numero_omm": int(numero),
            "oaci": oaci or None,
        })
    return estaciones


def nombres_observados() -> list[str]:
    """Los nombres que efectivamente aparecen hoy en el archivo horario."""
    from sources.tiepre.cliente import descargar_tiepre

    texto, _url = descargar_tiepre()
    nombres = []
    for linea in texto.splitlines():
        if not linea.strip():
            continue
        nombre = linea.split(";")[0].strip()
        if nombre and nombre not in nombres:
            nombres.append(nombre)
    return sorted(nombres)


def construir() -> dict:
    catalogo = parsear_catalogo(descargar_catalogo())
    por_clave: dict[str, dict] = {}
    for fila in catalogo:
        por_clave.setdefault(normalizar(fila["nombre_catalogo"]), fila)

    observados = nombres_observados()
    estaciones: list[dict] = []
    faltantes: list[str] = []

    for nombre in observados:
        objetivo = ALIAS.get(nombre, nombre)
        fila = por_clave.get(normalizar(objetivo))
        if fila is None:
            manual = SIN_CATALOGO.get(nombre)
            if manual is None:
                faltantes.append(nombre)
                continue
            estaciones.append({
                "nombre": nombre,
                "provincia": manual["provincia"],
                "lat": manual["lat"],
                "lon": manual["lon"],
                "altura_m": manual["altura_m"],
                "origen": "manual",
            })
            continue
        estaciones.append({
            "nombre": nombre,
            "nombre_catalogo": fila["nombre_catalogo"],
            "provincia": fila["provincia"],
            "lat": fila["lat"],
            "lon": fila["lon"],
            "altura_m": fila["altura_m"],
            "numero_omm": fila["numero_omm"],
            "oaci": fila["oaci"],
            "origen": "catalogo_smn",
        })

    if faltantes:
        raise SystemExit(
            "Estaciones del archivo horario sin coordenadas: "
            + ", ".join(faltantes)
            + ". Agregalas a ALIAS o a SIN_CATALOGO antes de regenerar el YAML."
        )
    return {"estaciones": estaciones}


ENCABEZADO = """\
# Estaciones de superficie del SMN que publican el archivo horario `tiepre`.
#
# GENERADO por `ingest/sources/tiepre/construir_estaciones.py`. No editar a
# mano salvo para corregir una coordenada; si el SMN suma estaciones, se
# regenera con ese script (que además valida que ninguna quede sin coordenada).
#
# Por qué está congelado acá y no se resuelve en cada corrida: la conversión
# grados+minutos → decimal, el nombre partido en el carácter 30 del catálogo y
# el emparejamiento entre el nombre del catálogo (`AZUL AERO`) y el del archivo
# horario (`Azul`) son curaduría. Un emparejamiento que cambia solo es un
# emparejamiento que puede empezar a mentir sin que nadie se entere. Mismo
# criterio que `estaciones_hidro.yaml`.
#
# `origen`:
#   * `catalogo_smn`  — lat/lon del catálogo oficial (grados y minutos, ~1,5 km
#                       de resolución en el minuto de arco).
#   * `manual`        — la estación reporta pero NO está en el catálogo del SMN;
#                       la coordenada es del ejido urbano de la localidad.
#
# Las mediciones van a `weather_samples` con `fuente = 'smn-tiepre'` y
# `es_pronostico = false`. NO son eventos ni observaciones.
"""


def main() -> None:
    datos = construir()
    texto = yaml.safe_dump(datos, allow_unicode=True, sort_keys=False, width=100)
    DESTINO.write_text(ENCABEZADO + "\n" + texto, encoding="utf-8")
    manuales = [e for e in datos["estaciones"] if e["origen"] == "manual"]
    print(f"{DESTINO}: {len(datos['estaciones'])} estaciones "
          f"({len(manuales)} con coordenada manual)")


if __name__ == "__main__":
    main()
