"""Carga del listado de puentes limitados de la red vial NACIONAL.

Es restriccion **estructural** (cuanto peso soporta cada puente), no un evento:
no cambia por dia ni tiene vigencia. Por eso va en tabla propia
(`puentes_limitados`, migracion 018) y se carga con `uv run cli.py puentes
cargar`, igual que `mojones_km` — no es una `source` del pipeline ni tiene
corrida periodica.

## Por que importa

El caso que ya tenemos como evento, RN3 km 692, **es exactamente un puente con
restriccion de peso**: el listado trae dos filas en ese km (Canal Maldonado,
Pte. Bailey ascendente con maximo 45 t, y Pte. de hormigon descendente con 40 t
y 11 t/eje). Esta tabla explica *por que* existe la restriccion y permite
anticipar el resto de la red sin esperar a que alguien la reporte.

## El nombre del PDF cambia por mes

Hoy es `puentes_limitados_mayo2026_ok.pdf`, el mes que viene sera otro. **El
link se descubre desde la pagina padre**, nunca se hardcodea. Ojo: el texto del
`<a>` dice literalmente "listado actualizado", no "puentes"; lo que nombra a los
puentes es el parrafo que lo contiene ("¿Donde consulto la capacidad de los
Puentes de la Red Vial Nacional...?"). Por eso se busca por **contexto** del
enlace, con fallback al basename.

## Que publica y que no

La edicion de mayo 2026 trae 123 puentes con limitacion de **peso** (`LIMITACION`)
y de **peso por eje** (`LIMITACION X EJE`). **No hay ninguna columna de altura.**
La tabla igual tiene `altura_m` para no tener que migrar cuando la agreguen.
"""

from __future__ import annotations

import io
import logging
import re

import httpx

from core.db import obtener_conexion
from core.geo import geom_por_ruta_km, normalizar_ruta
from core.modelos import Sentido

log = logging.getLogger(__name__)

URL_PAGINA = (
    "https://www.argentina.gob.ar/transporte/vialidad-nacional/"
    "transporte-de-cargas/informacion-util"
)

TIMEOUT_S = 60.0
CABECERAS = {"User-Agent": "Mozilla/5.0 (observatorio-riesgo-vial)"}

# Cuanto texto alrededor del <a> se mira para decidir si el PDF es el de puentes.
CONTEXTO_CHARS = 400

_RE_ANCLA_PDF = re.compile(r"<a[^>]+href=\"([^\"]+\.pdf)\"[^>]*>", re.IGNORECASE)
_RE_TAGS = re.compile(r"<[^>]+>")

# Cabecera esperada del PDF (normalizada): sirve para descartar la fila de
# titulos de cada pagina sin depender de su posicion.
COLUMNAS = ("orden", "rn", "ubicacion", "distrito", "provincia", "nombre", "limitacion")

_RE_SENTIDO = re.compile(r"\((?:sentido\s+)?(ascendente|descendente|ambos)\)", re.IGNORECASE)
_RE_ALTURA = re.compile(r"(\d{1,2}(?:[.,]\d+)?)\s*m(?:etros)?\s+de\s+altura", re.IGNORECASE)
_RE_NUMERO = re.compile(r"^\d{1,3}(?:\.\d{3})*(?:,\d+)?$|^\d+(?:\.\d+)?$")
# Sin coma, un punto seguido de exactamente tres digitos es separador de miles
# ("1.243" = km 1243), no un decimal. Ver `numero`.
_RE_MILES = re.compile(r"^\d{1,3}(?:\.\d{3})+$")

SENTIDOS = {
    "ascendente": Sentido.ASCENDENTE,
    "descendente": Sentido.DESCENDENTE,
    "ambos": Sentido.AMBOS,
}


class ErrorPuentes(RuntimeError):
    """No se pudo descubrir o parsear el listado de puentes."""


# --------------------------------------------------------------------------
# Descubrimiento del PDF
# --------------------------------------------------------------------------


def descubrir_pdf(html: str, base: str = URL_PAGINA) -> str:
    """URL del PDF de puentes limitados a partir del HTML de la pagina padre.

    Se elige el primer `<a href="*.pdf">` cuyo **contexto** (el texto que rodea
    al enlace) mencione "puente"; si ninguno lo hace, se cae al basename que
    contenga "puentes". Nunca se hardcodea el nombre del archivo, que cambia
    todos los meses.
    """
    candidatos: list[str] = []
    for m in _RE_ANCLA_PDF.finditer(html):
        url = m.group(1)
        candidatos.append(url)
        if "puente" in _contexto(html, m).lower():
            return _absoluta(url, base)

    for url in candidatos:
        if "puente" in url.rsplit("/", 1)[-1].lower():
            log.warning(
                "puentes: ningun PDF menciona 'puente' en su contexto; uso el basename %r",
                url.rsplit("/", 1)[-1],
            )
            return _absoluta(url, base)

    raise ErrorPuentes(
        f"No se encontro el PDF de puentes limitados en {base} "
        f"({len(candidatos)} PDFs en la pagina). ¿Cambio la pagina?"
    )


def _contexto(html: str, m: re.Match) -> str:
    """Texto que rodea al `<a>`: desde el `<p>` que lo contiene hasta su cierre.

    Solo se mira **hacia atras** (hasta el parrafo que abre) y el texto del
    propio enlace. Mirar tambien hacia adelante hacia que el contexto se
    derramara al parrafo siguiente y el primer PDF de la pagina (pesos maximos)
    se llevara la mencion de "Puentes" del parrafo de abajo.
    """
    inicio = max(0, m.start() - CONTEXTO_CHARS)
    corte = html.rfind("<p", inicio, m.start())
    if corte != -1:
        inicio = corte
    fin = html.find("</a>", m.end())
    fin = m.end() if fin == -1 else fin
    return _RE_TAGS.sub(" ", html[inicio:fin])


def _absoluta(url: str, base: str) -> str:
    if url.startswith("http"):
        return url
    from urllib.parse import urljoin

    return urljoin(base, url)


def bajar(url: str) -> bytes:
    with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True, headers=CABECERAS) as c:
        respuesta = c.get(url)
    if respuesta.status_code >= 400:
        raise ErrorPuentes(f"{url} respondio {respuesta.status_code}")
    return respuesta.content


# --------------------------------------------------------------------------
# Parseo del PDF
# --------------------------------------------------------------------------


def _celda(valor) -> str:
    """Colapsa los saltos de linea internos de la celda del PDF."""
    return " ".join((valor or "").split())


def numero(valor: str | None) -> float | None:
    """'1.243,03' -> 1243.03 ; '1.243' -> 1243.0 ; '8.73' -> 8.73 ; '55,5' -> 55.5.

    El PDF usa `.` de miles y `,` decimal, pero tiene erratas (la fila 109 trae
    `8.73` con punto decimal). Reglas, en orden:

    1. Si hay coma, la coma es el decimal y los puntos son miles.
    2. Sin coma, un punto seguido de **exactamente tres digitos** (y repetible:
       `12.345.678`) es separador de miles.
    3. Sin coma y con cualquier otra cantidad de decimales, el punto es decimal.

    La regla 2 es la que faltaba: `'1.243'` (km 1243 de la RN3, sin decimales
    porque el PDF no los pone cuando son cero) se leia como `1.243` — el km 1
    en vez del 1243, 1.242 km de error, un puente que aparecia a mitad de camino
    del pais. La regla 3 mantiene los decimales legitimos: `'8.73'` sigue siendo
    8,73 y un limite de `'1.5'` toneladas sigue siendo 1,5.

    Queda una ambiguedad irreducible en `'1.500'`: 1500 o 1,5 con tres decimales.
    Se resuelve como miles porque es lo que significa en la notacion del PDF y
    porque ninguna de las tres columnas que pasan por aca (km, toneladas,
    toneladas por eje) escribe tres decimales.
    """
    texto = _celda(valor)
    if not texto or not _RE_NUMERO.match(texto):
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif _RE_MILES.match(texto):
        texto = texto.replace(".", "")
    try:
        return float(texto)
    except ValueError:
        return None


def normalizar_cod_ruta(cod: str | None) -> str | None:
    """`'3'` -> `'RN3'`; `'1V09'`, `'A001'`, `'PEPS'` quedan tal cual.

    Misma convencion que `siname/mojones.py`: los codigos no numericos de DNV
    (variantes, accesos, ramales) se guardan en mayusculas y simplemente no
    matchean con lo que reportan las fuentes ni con `mojones_km`.
    """
    limpio = _celda(cod).upper()
    if not limpio:
        return None
    if limpio.isdigit():
        return normalizar_ruta(f"RN {int(limpio)}")
    return limpio


def sentido_de_texto(texto: str) -> Sentido:
    """'(sentido ascendente)' / '(Ambos)' -> enum. DESCONOCIDO si no lo dice."""
    m = _RE_SENTIDO.search(texto or "")
    if m:
        return SENTIDOS[m.group(1).lower()]
    return Sentido.DESCONOCIDO


def _es_cabecera(fila: list[str]) -> bool:
    plano = " ".join(_celda(c).lower() for c in fila if c)
    return sum(1 for palabra in COLUMNAS if palabra in plano) >= 4


def _es_fila_partida(fila: list) -> bool:
    """Fila con numero de orden pero todas las demas celdas vacias.

    Pasa en cada corte de pagina: la ultima fila de la tabla queda cortada por
    el borde y `extract_tables` devuelve solo el numero. Son puentes REALES
    (los ordenes 49, 75 y 105 en la edicion de mayo 2026), asi que no se
    descartan: se recuperan con `_recuperar_fila_partida`.
    """
    if not fila or not _celda(fila[0]).isdigit():
        return False
    return not any(_celda(c) for c in fila[1:])


def _recuperar_fila_partida(pagina, tabla, indice: int) -> list[str] | None:
    """Reconstruye una fila partida ubicando cada palabra en su columna.

    No se parsea el texto plano de la linea (ahi no se puede saber si un numero
    suelto es `LIMITACION` o `LIMITACION X EJE`, y adivinarlo seria inventar
    dato). Se usan las coordenadas: cada palabra cae en la columna cuyo rango de
    x la contiene. Es exacto, no una heuristica.
    """
    try:
        limites = [c.bbox[0] for c in tabla.columns] + [tabla.columns[-1].bbox[2]]
        fila = tabla.rows[indice]
        arriba, abajo = fila.bbox[1], fila.bbox[3]
    except (AttributeError, IndexError):
        return None

    celdas = [""] * (len(limites) - 1)
    for palabra in pagina.extract_words():
        if not (arriba - 2 <= palabra["top"] and palabra["bottom"] <= abajo + 2):
            continue
        centro = (palabra["x0"] + palabra["x1"]) / 2
        for i in range(len(limites) - 1):
            if limites[i] <= centro < limites[i + 1]:
                celdas[i] = f"{celdas[i]} {palabra['text']}".strip()
                break
    return celdas if any(celdas) else None


def parsear_pdf(contenido: bytes) -> list[dict]:
    """Filas del listado. Una por puente."""
    import pdfplumber

    puentes: list[dict] = []
    recuperadas = 0
    perdidas: list[str] = []
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        for pagina in pdf.pages:
            for tabla in pagina.find_tables():
                for indice, fila in enumerate(tabla.extract()):
                    if _es_fila_partida(fila):
                        rescatada = _recuperar_fila_partida(pagina, tabla, indice)
                        if rescatada is None:
                            perdidas.append(_celda(fila[0]))
                            continue
                        fila = rescatada
                        recuperadas += 1
                    registro = _a_registro(fila)
                    if registro is not None:
                        puentes.append(registro)
    if recuperadas:
        log.info("puentes: %d filas partidas por corte de pagina, recuperadas", recuperadas)
    if perdidas:
        # Nunca en silencio: si alguna no se pudo reconstruir, queda avisado.
        log.warning("puentes: no se pudieron recuperar las filas de orden %s", perdidas)
    if not puentes:
        raise ErrorPuentes(
            "El PDF no devolvio ninguna fila util: cambio el formato del listado."
        )
    return puentes


def _a_registro(fila: list) -> dict | None:
    """Fila cruda de `extract_tables` -> dict, o None si no es un puente."""
    if not fila or len(fila) < 7 or _es_cabecera(fila):
        return None

    orden = _celda(fila[0])
    codigo = _celda(fila[1])
    # Filas de relleno que pdfplumber emite al final de algunas paginas
    # (`['75', None, None, ...]`): sin codigo de ruta no son un puente.
    if not orden.isdigit() or not codigo:
        return None

    nombre = _celda(fila[5])
    limitacion = _celda(fila[6])
    limitacion_eje = _celda(fila[7]) if len(fila) > 7 else ""
    clausurado = "clausurad" in limitacion.lower() or "clausurad" in nombre.lower()

    altura = None
    m = _RE_ALTURA.search(f"{nombre} {limitacion}")
    if m:
        altura = float(m.group(1).replace(",", "."))

    return {
        "orden": int(orden),
        "ruta": normalizar_cod_ruta(codigo),
        "ruta_codigo": codigo.upper(),
        "km": numero(fila[2]),
        "distrito_dnv": _celda(fila[3]) or None,
        "provincia": _celda(fila[4]) or None,
        "nombre": nombre,
        "limitacion": limitacion or None,
        "limite_ton": None if clausurado else numero(limitacion),
        "limite_ton_por_eje": numero(limitacion_eje),
        "altura_m": altura,
        "clausurado": clausurado,
        "sentido": str(sentido_de_texto(f"{nombre} {limitacion}")),
    }


# --------------------------------------------------------------------------
# Carga
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# Geolocalizacion contra el WFS de DNV (dnv:Puentes_2024)
# --------------------------------------------------------------------------
#
# El PDF de puentes limitados nunca publico coordenadas: `geom` se completaba
# solo interpolando entre `mojones_km` (ver `geom_por_ruta_km`), y eso deja
# afuera cualquier ruta o tramo sin mojones cerca. `dnv:Puentes_2024` (el mismo
# WFS de `sources/red_vial/sigvial.py`) trae 5.400 puentes reales con punto y
# progresiva, pero SOLO identificacion (nombre generico, tipo de estructura,
# distrito, año de construccion): verificado contra `DescribeFeatureType` el
# 2026-08-17, no hay ninguna columna de limite de carga, galibo ni ancho. No
# reemplaza al PDF como fuente de LIMITES, pero sirve para geolocalizar lo que
# el PDF ya declara: se cruzan por ruta + km.

TOLERANCIA_KM_WFS = 2.0
FUENTE_GEOM_WFS = "dnv_wfs_puentes_2024"
FUENTE_GEOM_MOJONES = "mojones_km"


def mejor_ancla_wfs(
    anclas: list[tuple], ruta: str, km: float, tolerancia_km: float = TOLERANCIA_KM_WFS
) -> tuple[str, str, float] | None:
    """La ancla WFS mas cercana a `(ruta, km)`, o None si no hay ninguna a tiro.

    `anclas` son tuplas `(ruta, km, lon, lat, capa, categoria, id_externo)`
    como las devuelve `sigvial.anclas_puentes()` — misma normalizacion de ruta
    que usa `normalizar_cod_ruta` en este modulo, asi que la comparacion es
    exacta, no de texto libre. Entre las anclas de la MISMA ruta se elige la de
    menor distancia en km; si esa distancia supera `tolerancia_km` (default
    2 km, el mismo criterio que usa la dedup de eventos por tramo) no hay
    match: preferimos un puente sin geometria a uno mal ubicado.

    Devuelve `(wkt_point, id_externo, distancia_km)`. Logica pura: sin red ni
    base, testeable con listas armadas a mano.
    """
    mejor: tuple[str, str, float] | None = None
    for a_ruta, a_km, lon, lat, _capa, _categoria, id_externo in anclas:
        if a_ruta != ruta:
            continue
        distancia = abs(float(a_km) - km)
        if mejor is None or distancia < mejor[2]:
            mejor = (f"POINT({lon} {lat})", id_externo, distancia)
    if mejor is None or mejor[2] > tolerancia_km:
        return None
    return mejor


def completar_geom_wfs(anclas: list[tuple] | None = None) -> dict:
    """Rellena `geom` de los puentes de `puentes_limitados` que no la tienen.

    Solo toca filas con `geom IS NULL` (no pisa las que ya vinieron de
    `mojones_km`): el WFS geolocaliza lo que el PDF no puede, no reemplaza una
    posicion que ya funciona. `anclas` es para los tests (evita salir a la
    red); en produccion se baja con `sigvial.anclas_puentes()`.

    Los puentes que no matchean (ruta sin puentes en el WFS, o el mas cercano
    a mas de `TOLERANCIA_KM_WFS`) se documentan en
    `docs/puentes_sin_geom.md`.
    """
    from sources.red_vial.sigvial import anclas_puentes

    con = obtener_conexion()
    try:
        anclas = anclas_puentes() if anclas is None else anclas
        with con.cursor() as cur:
            cur.execute(
                "SELECT id, ruta, km, nombre FROM puentes_limitados "
                "WHERE geom IS NULL ORDER BY ruta, km"
            )
            faltantes = cur.fetchall()

            matcheados = 0
            no_matcheados: list[dict] = []
            for fila in faltantes:
                if fila["km"] is None:
                    no_matcheados.append({**fila, "motivo": "sin km en el PDF"})
                    continue
                candidato = mejor_ancla_wfs(anclas, fila["ruta"], float(fila["km"]))
                if candidato is None:
                    no_matcheados.append({**fila, "motivo": "sin ancla WFS a <= 2 km en su ruta"})
                    continue
                wkt, id_externo, distancia = candidato
                cur.execute(
                    """
                    UPDATE puentes_limitados
                       SET geom = ST_GeogFromText('SRID=4326;' || %s::text),
                           geom_derivada = true,
                           geom_fuente = %s
                     WHERE id = %s
                    """,
                    (wkt, FUENTE_GEOM_WFS, fila["id"]),
                )
                matcheados += 1
                log.info(
                    "puentes wfs: %s km %.2f -> id_externo=%s a %.2f km", fila["ruta"],
                    fila["km"], id_externo, distancia,
                )

            cur.execute("SELECT count(*) AS n FROM puentes_limitados WHERE geom IS NULL")
            sin_geom_despues = cur.fetchone()["n"]
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    _escribir_reporte_sin_geom(no_matcheados)
    return {
        "sin_geom_antes": len(faltantes),
        "matcheados": matcheados,
        "sin_geom_despues": sin_geom_despues,
        "no_matcheados": len(no_matcheados),
    }


def _escribir_reporte_sin_geom(no_matcheados: list[dict]) -> None:
    """`docs/puentes_sin_geom.md`: los puentes que ni el WFS pudo ubicar."""
    from pathlib import Path

    ruta_doc = Path(__file__).resolve().parents[3] / "docs" / "puentes_sin_geom.md"
    lineas = [
        "# Puentes de `puentes_limitados` sin geometria",
        "",
        "Generado por `completar_geom_wfs()` (`uv run cli.py puentes cargar --wfs`). "
        "No tienen `geom` ni por interpolacion de `mojones_km` ni por match contra "
        f"`dnv:Puentes_2024` (tolerancia {TOLERANCIA_KM_WFS:g} km).",
        "",
    ]
    if not no_matcheados:
        lineas.append("Ninguno: todos los puentes de `puentes_limitados` tienen geometria.")
    else:
        lineas.append("| ruta | km | nombre | motivo |")
        lineas.append("|---|---:|---|---|")
        for f in no_matcheados:
            km = "" if f["km"] is None else f"{f['km']:g}"
            lineas.append(f"| {f['ruta']} | {km} | {f['nombre']} | {f['motivo']} |")
    ruta_doc.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def cargar_puentes(forzar: bool = False, url: str | None = None) -> dict:
    """Descubre el PDF, lo parsea y lo inserta en `puentes_limitados`.

    Idempotente (`ON CONFLICT (ruta, km, nombre) DO NOTHING`). Si la tabla ya
    tiene filas y `forzar` es False, no hace nada.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM puentes_limitados")
            existentes = cur.fetchone()["n"]
        if existentes and not forzar:
            return {"estado": "ya_cargada", "existentes": existentes}

        url_pdf = url or descubrir_pdf(bajar(URL_PAGINA).decode("utf-8", errors="replace"))
        log.info("puentes: PDF descubierto en %s", url_pdf)
        filas = parsear_pdf(bajar(url_pdf))
        validas = [f for f in filas if f["ruta"]]
        descartadas = len(filas) - len(validas)

        insertadas = 0
        con_geom = 0
        with con.cursor() as cur:
            for f in validas:
                # La geometria se deriva de `mojones_km` con ruta + km. En la
                # RN3 no hay mojones entre el km 677 y el 696, pero
                # `geom_por_ruta_km` interpola entre los vecinos: por eso el
                # puente del km 692 igual queda ubicado.
                wkt = geom_por_ruta_km(cur, f["ruta"], f["km"]) if f["km"] is not None else None
                cur.execute(
                    """
                    INSERT INTO puentes_limitados (
                        orden, ruta, ruta_codigo, km, distrito_dnv, provincia, nombre,
                        limitacion, limite_ton, limite_ton_por_eje, altura_m, clausurado,
                        sentido, geom, geom_derivada, url_origen
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s::sentido,
                        CASE WHEN %s::text IS NULL THEN NULL
                             ELSE ST_GeogFromText('SRID=4326;' || %s::text) END,
                        %s, %s
                    )
                    ON CONFLICT (ruta, km, nombre) DO NOTHING
                    """,
                    (
                        f["orden"], f["ruta"], f["ruta_codigo"], f["km"], f["distrito_dnv"],
                        f["provincia"], f["nombre"], f["limitacion"], f["limite_ton"],
                        f["limite_ton_por_eje"], f["altura_m"], f["clausurado"],
                        f["sentido"], wkt, wkt, wkt is not None, url_pdf,
                    ),
                )
                insertadas += cur.rowcount
                if wkt is not None:
                    con_geom += 1

            cur.execute("SELECT count(*) AS n FROM puentes_limitados")
            total = cur.fetchone()["n"]
            cur.execute("SELECT count(*) AS n FROM puentes_limitados WHERE geom IS NOT NULL")
            total_geom = cur.fetchone()["n"]
        con.commit()
        return {
            "estado": "ok",
            "url": url_pdf,
            "filas": len(filas),
            "validas": len(validas),
            "descartadas": descartadas,
            "insertadas": insertadas,
            "con_geometria": con_geom,
            "total": total,
            "total_con_geometria": total_geom,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
