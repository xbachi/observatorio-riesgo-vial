"""Contrato y monitor de esquema de `ruta0`.

Por que esta fuente tiene un monitor DURO y `pasos` no
-----------------------------------------------------
`sources/pasos/comun.revisar_forma` avisa por log y sigue: ahi los campos que
pueden faltar son detalle (el clima del paso, la demora en minutos) y perder
uno no cambia el hecho. Aca es al reves: **el color de la polilinea ES el tipo
de evento**. `estadoSrc` dice de donde salio el dato, `fechaRel` cuando, y el
color es lo unico que dice QUE le pasa al tramo. Si ruta0 renombra un campo,
cambia el formato del bloque o le da otro significado a un color, seguir
adelante no produce "menos datos": produce cientos de eventos MAL TIPADOS, con
geometria y todo, indistinguibles de los buenos.

El proyecto ya se comio dos degradaciones silenciosas (una capa truncada en
2.000 features sin aviso y un endpoint que contesta "el archivo no existe" con
HTTP 200). Esta es una fuente privada, sin contrato, con endpoints AJAX
internos: es la candidata mas probable a ser la tercera. Por eso todo lo que
huela a cambio de forma o de semantica levanta `EsquemaRuta0Cambiado`, la
corrida termina en estado `error` y el motivo queda escrito en
`ingestion_runs.error_mensaje`.

Todo lo que se exige esta declarado en `ingest/config/ruta0.yaml`.
"""

from __future__ import annotations

import functools
import html as _html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

RUTA_CONFIG = Path(__file__).resolve().parents[2] / "config" / "ruta0.yaml"


class EsquemaRuta0Cambiado(RuntimeError):
    """El sitio dejo de tener la forma que esta fuente sabe leer.

    Se levanta a proposito en vez de devolver menos observaciones: ver el
    docstring del modulo.
    """


@functools.cache
def cargar_config(ruta: str | None = None) -> dict:
    with open(ruta or RUTA_CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    for clave in ("campos_capa", "colores", "leyenda_declarada", "minimos", "provincias"):
        if not cfg.get(clave):
            raise EsquemaRuta0Cambiado(f"config/ruta0.yaml sin la seccion '{clave}'")
    return cfg


# --------------------------------------------------------------------------
# Respuestas HTTP
# --------------------------------------------------------------------------

_RE_HTML = re.compile(r"<\s*(?:!doctype|html|body)\b", re.I)


def exigir_json(cuerpo: str, content_type: str | None, etiqueta: str):
    """Parsea un endpoint AJAX exigiendo que de verdad haya devuelto JSON.

    El chequeo de `<html` no es paranoia decorativa: es exactamente la trampa
    que ya nos comimos una vez, un servidor que contesta una pagina de error
    con HTTP 200 y `Content-Type` mentido. Sin esto, `json.loads` revienta con
    un `JSONDecodeError` cripto o —peor— el endpoint devuelve `[]` y la fuente
    reporta cero novedades como si el pais estuviera despejado.
    """
    if _RE_HTML.search(cuerpo[:400]):
        raise EsquemaRuta0Cambiado(
            f"{etiqueta}: el endpoint devolvio HTML en vez de JSON "
            f"(content-type={content_type!r}); primeros 120 caracteres: {cuerpo[:120]!r}"
        )
    try:
        return json.loads(cuerpo)
    except ValueError as exc:
        raise EsquemaRuta0Cambiado(f"{etiqueta}: JSON ilegible ({exc})") from exc


# --------------------------------------------------------------------------
# Bloques `capas[<id>] = {...}` del HTML
# --------------------------------------------------------------------------

_RE_CAPA = re.compile(r"capas\[(\d+)\]\s*=\s*\{(.*?)\};", re.S)
# clave: valor, donde valor es 'texto', numero o booleano.
_RE_CAMPO = re.compile(
    r"(\w+)\s*:\s*(?:'((?:[^'\\]|\\.)*)'|(-?\d+(?:\.\d+)?)|(true|false))"
)


def parsear_capas(html: str) -> dict[str, dict]:
    """`capas[303]={ruta:'RN 9',color:'#dc2626',...}` -> {'303': {...}}.

    Se lee del HTML y no de un endpoint porque ruta0 no publica esta lista como
    JSON: la escribe inline en la pagina para que la dibuje Leaflet.
    """
    capas: dict[str, dict] = {}
    for cid, cuerpo in _RE_CAPA.findall(html):
        campos: dict = {}
        for m in _RE_CAMPO.finditer(cuerpo):
            nombre, texto, numero, booleano = m.groups()
            if texto is not None:
                campos[nombre] = _html.unescape(texto.replace("\\'", "'"))
            elif numero is not None:
                campos[nombre] = float(numero)
            else:
                campos[nombre] = booleano == "true"
        capas[cid] = campos
    return capas


def verificar_capas(capas: dict[str, dict], cfg: dict | None = None) -> None:
    """Falla si el HTML no trae capas, si vienen incompletas o con color nuevo."""
    cfg = cfg or cargar_config()
    minimo = int(cfg["minimos"]["capas"])
    if len(capas) < minimo:
        raise EsquemaRuta0Cambiado(
            f"capas: se esperaban al menos {minimo} tramos con estado y vinieron "
            f"{len(capas)}. O cambio el formato del bloque `capas[...]` en el HTML, "
            "o el sitio esta sirviendo una version recortada."
        )

    requeridos = set(cfg["campos_capa"])
    faltantes: dict[str, set[str]] = {}
    for cid, campos in capas.items():
        ausentes = requeridos - set(campos)
        if ausentes:
            faltantes[cid] = ausentes
    if faltantes:
        ejemplo = sorted(faltantes)[:5]
        todos = sorted({c for a in faltantes.values() for c in a})
        raise EsquemaRuta0Cambiado(
            f"capas: {len(faltantes)} tramo(s) sin los campos {todos} "
            f"(por ejemplo {ejemplo}). El color de la polilinea es el tipo de "
            "evento: sin el contrato completo no se puede tipar nada."
        )

    conocidos = set(cfg["colores"])
    nuevos = {c["color"] for c in capas.values()} - conocidos
    if nuevos:
        raise EsquemaRuta0Cambiado(
            f"capas: colores desconocidos {sorted(nuevos)}. El color ES el tipo "
            "de evento; ingerirlos como 'otro' seria inventar. Actualizar "
            "config/ruta0.yaml despues de mirar la leyenda del sitio."
        )


# --------------------------------------------------------------------------
# Leyenda del mapa: el unico chequeo de SEMANTICA
# --------------------------------------------------------------------------

_RE_LEYENDA = re.compile(
    r'leg-swatch"\s*style="background:(#[0-9a-fA-F]{6})"\s*>\s*</span>\s*<span>([^<]+)</span>'
)


def leer_leyenda(html: str) -> dict[str, str]:
    return {c.lower(): _html.unescape(t).strip() for c, t in _RE_LEYENDA.findall(html)}


def verificar_leyenda(html: str, cfg: dict | None = None) -> None:
    """Falla si el sitio le cambio el SIGNIFICADO a un color.

    Los otros chequeos miran la forma (campos, cantidades). Este mira el
    sentido, que es lo que de verdad puede envenenar la base sin que nadie se
    entere: si manana `#dc2626` pasa a significar "obra programada", todos los
    campos siguen estando y la cantidad sigue dando, pero cada corte total que
    escribimos es falso.
    """
    cfg = cfg or cargar_config()
    esperada = {c.lower(): t for c, t in cfg["leyenda_declarada"].items()}
    publicada = leer_leyenda(html)

    if not publicada:
        raise EsquemaRuta0Cambiado(
            "leyenda: la pagina ya no publica la leyenda del mapa "
            "(`leg-swatch`), asi que no hay forma de verificar que los colores "
            "sigan significando lo mismo."
        )

    diferencias = {
        color: (esperada[color], publicada.get(color))
        for color in esperada
        if publicada.get(color) != esperada[color]
    }
    if diferencias:
        raise EsquemaRuta0Cambiado(
            f"leyenda: ruta0 le cambio el significado a {sorted(diferencias)} "
            f"(esperado -> publicado: {diferencias}). El color es el tipo de "
            "evento: seguir ingiriendo escribiria eventos mal tipados."
        )


# --------------------------------------------------------------------------
# Polilineas codificadas (endpoint `ajax=near_geo`)
# --------------------------------------------------------------------------


def decodificar_polilinea(codificada: str, precision: int = 5) -> list[tuple[float, float]]:
    """Polyline de Google -> [(lat, lon), ...]. Igual que `_decPoly` del sitio."""
    if not codificada:
        return []
    factor = float(10**precision)
    puntos: list[tuple[float, float]] = []
    lat = lon = i = 0
    largo = len(codificada)
    while i < largo:
        for eje in (0, 1):
            desplazamiento = resultado = 0
            while True:
                if i >= largo:
                    return puntos
                byte = ord(codificada[i]) - 63
                i += 1
                resultado |= (byte & 0x1F) << desplazamiento
                desplazamiento += 5
                if byte < 0x20:
                    break
            delta = ~(resultado >> 1) if resultado & 1 else (resultado >> 1)
            if eje == 0:
                lat += delta
            else:
                lon += delta
        puntos.append((lat / factor, lon / factor))
    return puntos


def wkt_de_polilinea(codificada: str) -> str | None:
    """Polilinea codificada -> `LINESTRING(lon lat, ...)`. None si no sirve."""
    puntos = decodificar_polilinea(codificada)
    if len(puntos) < 2:
        return None
    cuerpo = ", ".join(f"{lon:.6f} {lat:.6f}" for lat, lon in puntos)
    return f"LINESTRING({cuerpo})"


def verificar_geometrias(pedidos: list[str], geo: dict, cfg: dict | None = None) -> None:
    """Falla si `near_geo` dejo de devolver trazas.

    La geometria es la razon por la que esta fuente vale la pena: las tres
    fuentes viales de texto que ya tenemos son espacialmente ciegas. Si el
    endpoint empieza a contestar `{}`, la fuente sigue "funcionando" y produce
    eventos sin ubicacion, que es justo el agujero que vino a tapar.
    """
    cfg = cfg or cargar_config()
    if not isinstance(geo, dict):
        raise EsquemaRuta0Cambiado(
            f"near_geo: se esperaba un objeto id -> polilinea y vino {type(geo).__name__}"
        )
    if not pedidos:
        return
    con_traza = sum(1 for cid in pedidos if geo.get(cid))
    pct = 100.0 * con_traza / len(pedidos)
    minimo = float(cfg["minimos"]["geometria_pct"])
    if pct < minimo:
        raise EsquemaRuta0Cambiado(
            f"near_geo: solo {con_traza}/{len(pedidos)} tramos ({pct:.0f}%) "
            f"volvieron con traza, por debajo del piso de {minimo:.0f}%."
        )


# --------------------------------------------------------------------------
# Endpoint `ajax=pasos` (no genera observaciones: ver FUENTE.md)
# --------------------------------------------------------------------------

CAMPOS_PASO = ("id", "nom", "lat", "lon", "estado", "color", "horario", "obs")


def verificar_pasos(pasos, cfg: dict | None = None) -> None:
    cfg = cfg or cargar_config()
    if not isinstance(pasos, list):
        raise EsquemaRuta0Cambiado(
            f"pasos: se esperaba una lista y vino {type(pasos).__name__}"
        )
    minimo = int(cfg["minimos"]["pasos"])
    if len(pasos) < minimo:
        raise EsquemaRuta0Cambiado(
            f"pasos: se esperaban al menos {minimo} entradas y vinieron {len(pasos)}"
        )
    faltantes = {c for p in pasos if isinstance(p, dict) for c in CAMPOS_PASO if c not in p}
    if faltantes:
        raise EsquemaRuta0Cambiado(f"pasos: el JSON ya no trae {sorted(faltantes)}")


# --------------------------------------------------------------------------
# Bloque "Alertas Vialidad Nacional" (contraste, no observaciones)
# --------------------------------------------------------------------------

_RE_BLOQUE_DNV = re.compile(
    r"Alertas Vialidad Nacional.*?>(\d+)\s*tramos<(.*?)(?=<section|<footer|\Z)", re.S | re.I
)
_RE_ESTADO_DNV = re.compile(
    r'flex-shrink:0">(CORTE TOTAL|CORTE PARCIAL|RESTRINGIDA|HABILITADA)</span>'
)


def _texto_plano(fragmento: str) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", fragmento)).split())


def parsear_alertas_dnv(html: str) -> list[dict]:
    """Lee el panel "Alertas Vialidad Nacional" que ruta0 republica.

    NO genera observaciones (ver FUENTE.md): es una republicacion del mismo
    parte que ya bajamos nosotros con la fuente `vialidad_nacional`, y contarla
    como una fuente mas seria fabricar corroboracion. Se guarda en los
    metadatos del crudo para poder CONTRASTAR: que ve ruta0 que nosotros no, y
    al reves.

    Devuelve una fila por tramo con el estado, la ruta, la provincia, la
    antiguedad y el texto libre del parte (que es donde viven la nieve, el
    agua y la visibilidad).
    """
    bloque = _RE_BLOQUE_DNV.search(html)
    if not bloque:
        return []
    declarados, cuerpo = int(bloque.group(1)), bloque.group(2)

    cortes = [m.start() for m in _RE_ESTADO_DNV.finditer(cuerpo)]
    filas = []
    for i, inicio in enumerate(cortes):
        fin = cortes[i + 1] if i + 1 < len(cortes) else len(cuerpo)
        trozo = cuerpo[inicio:fin]
        campos = [_texto_plano(t) for t in re.findall(r">([^<]+)<", trozo) if t.strip()]
        if not campos:
            continue
        filas.append(
            {
                "estado": campos[0],
                "ruta": campos[1].replace("\xa0", " ") if len(campos) > 1 else None,
                "provincia": campos[2] if len(campos) > 2 else None,
                "antiguedad": campos[3] if len(campos) > 3 else None,
                "detalle": " ".join(campos[4:]) or None,
            }
        )
    if declarados and len(filas) != declarados:
        log.warning(
            "ruta0: el panel de Vialidad Nacional declara %s tramos y se "
            "parsearon %s; el contraste queda incompleto",
            declarados, len(filas),
        )
    return filas


# --------------------------------------------------------------------------
# Fechas relativas
# --------------------------------------------------------------------------

_UNIDADES = {
    "minuto": timedelta(minutes=1),
    "hora": timedelta(hours=1),
    "dia": timedelta(days=1),
    "semana": timedelta(weeks=1),
    "mes": timedelta(days=30),
    "ano": timedelta(days=365),
}
_RE_RELATIVA = re.compile(
    r"hace\s+(?:(\d+)|un|una)\s*(minuto|hora|d[ií]a|semana|mes|a[nñ]o)", re.I
)


def fecha_relativa(etiqueta: str | None, ahora: datetime | None = None) -> datetime | None:
    """'hace 5 dias' -> el instante correspondiente. None si no se entiende.

    Esto NO es inferir un horario del hecho (regla dura del proyecto): es
    decodificar la ANTIGUEDAD DEL PARTE, que ruta0 publica y solo publica
    redondeada. Va a `publicado_en`, nunca a la ventana del fenomeno.

    El resultado se trunca a la hora para que dos corridas seguidas dentro de
    la misma hora den el mismo valor: si no, cada corrida movia `publicado_en`
    unos segundos y el evento parecia actualizarse solo. La etiqueta cruda se
    guarda igual en la descripcion, asi que no se pierde nada.
    """
    if not etiqueta:
        return None
    ahora = ahora or datetime.now(timezone.utc)
    plano = " ".join(etiqueta.split()).lower()

    if plano in ("recien", "recién", "hoy", "ahora"):
        delta = timedelta(0)
    elif plano == "ayer":
        delta = timedelta(days=1)
    elif plano in ("anteayer", "antes de ayer"):
        delta = timedelta(days=2)
    else:
        m = _RE_RELATIVA.search(plano)
        if not m:
            log.warning("ruta0: fecha relativa no entendida %r, queda sin publicado_en", etiqueta)
            return None
        cantidad = int(m.group(1)) if m.group(1) else 1
        unidad = m.group(2)
        unidad = {"día": "dia", "año": "ano", "aňo": "ano"}.get(unidad, unidad)
        base = _UNIDADES.get(unidad)
        if base is None:
            return None
        delta = base * cantidad

    momento = ahora - delta
    return momento.replace(minute=0, second=0, microsecond=0)


# --------------------------------------------------------------------------
# Provincia
# --------------------------------------------------------------------------


def provincia_de_url(url: str | None, cfg: dict | None = None) -> str | None:
    """'/estado-de-rutas/rn-9/tucuman/a--b.htm' -> 'Tucumán'. None si no figura.

    Es la unica llave que puede fusionar un tramo de `ruta0` con un evento de
    `vialidad_nacional`: ninguna de las dos publica progresivas, y sin km el
    dedup exige coincidir en provincia o en localidad
    (`core/dedup.son_mismo_evento`). Un slug desconocido devuelve None: los
    tramos chilenos que publica ruta0 traen el numero de ruta en esa posicion y
    no hay provincia argentina que ponerles.
    """
    if not url:
        return None
    cfg = cfg or cargar_config()
    partes = [p for p in url.split("/") if p]
    if len(partes) < 3:
        return None
    return cfg["provincias"].get(partes[2].lower())
