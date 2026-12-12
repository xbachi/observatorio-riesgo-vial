"""Fuente `smn_cap`: feeds CAP públicos del SMN (`ssl.smn.gob.ar`), sin token.

Ver FUENTE.md para el relevamiento completo, la evidencia y las decisiones.
Lo que hay que saber para leer este archivo:

RESILIENCIA, NO INFORMACIÓN NUEVA
==================================
El observatorio ya tiene el SMN por `smn_alertas` (168 zonas, portal GIS del
Ministerio de Seguridad) y `smn_acp` (nowcasting, mismo portal). Esta fuente
NO agrega dato nuevo: agrega un camino que no depende de `ClienteSiname`
(`sources/siname/cliente.py`), del que cuelgan 7 fuentes más la carga de
`red_vial`. Si esa credencial se cae, esta sigue funcionando.

DOS SALTOS HTTP Y DEDUPLICACIÓN
================================
El feed grande (`FEED_ALERTAS`) puede anunciar cientos de avisos. Cada
`<item><link>` apunta a un documento CAP propio que hay que bajar aparte. El
SMN republica el estado vigente COMPLETO en cada refresco (no hay `since=`),
así que bajar todo en cada corrida repetiría el trabajo de la corrida
anterior. `descargar()` lee `raw_documents.url` (ya persistido por toda
corrida real, indexado por `(source_id, capturado_en DESC)` desde la
migración 006) ANTES de pedir nada, y sólo baja las URLs que no vio en los
últimos 3 días. En régimen (nada nuevo) la corrida hace 2 GET —los dos
índices de `FEEDS`— y 0 al CAP.

LA IDENTIDAD: LA URL DEL CAP, NO EL `identifier`
=================================================
Medido contra los 58 CAP reales del feed grande: el `identifier` de CAP NO es
1:1 con "un aviso". Los 58 documentos comparten sólo 3 valores de
`identifier` (un lote de generación del SMN cada ~1 segundo, con VARIOS
fenómenos y VARIAS regiones adentro). Usarlo como `id_externo` fusionaría
avisos geográficamente distintos en un evento. La URL de cada documento CAP,
en cambio, es única y estable por aviso (el SMN la genera con timestamp a
segundo + fenómeno + región + secuencia), y es un identificador que la
FUENTE publica: es la llave más fuerte de
`core.dedup.clave_estable_de_observacion` (`<fuente>:<id_externo>`).

Costo aceptado a propósito: el SMN reemite el mismo aviso regional cada
~12 h con `msgType=Update` y una URL nueva. Con la URL como identidad, cada
reemisión es un evento nuevo en vez de la continuación de un hilo (al revés
de `shn`, que sí reconstruye el episodio). No se resolvió esa continuidad
acá: el rol de esta fuente es resiliencia, no ser la fuente primaria de
continuidad (eso ya lo cubre `smn_alertas`). Mismo trade-off que documenta
`smn_acp` para su propio caso ("un ACP por evento").

QUÉ SE DESCARTA SIN GENERAR OBSERVACIÓN
========================================
`status != Actual` (Exercise/System/Test/Draft) y `msgType = Cancel`. Ninguno
de los dos se vio en la muestra real (58/58 Actual, 58/58 Update), pero CAP
los define y no hay motivo para tratarlos como un aviso real. Un `Cancel` NO
cierra el evento que abrió el aviso original (haría falta seguir
`<references>` hasta el `identifier` cancelado): el evento sigue las reglas
generales de vencimiento.

`linaje_raiz = 'smn_alertas'` (migración 080): mismo organismo, mismo
producto de 24 h, canal distinto — no es un testigo independiente. Ver
FUENTE.md para la justificación completa y la aproximación que admite
(`FEED_ACP_CAP` es conceptualmente el producto de `smn_acp`, no el de
`smn_alertas`, pero con un solo aviso real visto no hay volumen para
justificar partir el linaje por feed).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Iterable
from xml.etree import ElementTree

import httpx

from core.calidad import BalanceDescarga
from core.http import cliente as cliente_http
from core.cap import fecha_cap, poligono_cap_a_wkt
from core.db import obtener_conexion
from core.modelos import ExtraidoPor, NaturalezaVentana, Observacion, Severidad, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase

# Vocabulario ya probado contra las alertas reales del SMN (ver
# `sources/smn/FUENTE.md`, "verificación contra doctrina publicada"): mismo
# organismo, mismo criterio, así que se reusa en vez de mantener dos listas.
from sources.smn.fuente import PALABRAS_VISIBILIDAD

# Normalización de texto (minúsculas, sin acentos) ya escrita para el mismo
# organismo en `smn_acp`.
from sources.smn_acp.fuente import normalizar as normalizar_texto

log = logging.getLogger(__name__)

CLAVE = "smn_cap"

# El primero es un índice con ~60 avisos, cada uno con un segundo salto HTTP
# (ver el docstring del módulo). El segundo es el mismo tipo de índice para
# "avisos a muy corto plazo" (ACP): cuando no hay avisos vigentes su único
# `<item>` es un centinela sin CAP real detrás (ver `es_enlace_cap`); cuando SÍ
# hay uno, el link apunta a un CAP real bajo `/feeds/CAP/avisocortoplazo/`,
# mismo dialecto CAP 1.2 que el feed grande.
#
# FRAGILIDAD ANOTADA: el año va en la URL de `FEED_ALERTAS` (`_nuevo_2026`).
# No hay evidencia de una forma sin año ni de rotación documentada por el SMN.
# Revisar en diciembre de 2026 (ver FUENTE.md).
FEED_ALERTAS = "https://ssl.smn.gob.ar/feeds/CAP/rss_alertaCAP_nuevo_2026.xml"
FEED_ACP_CAP = "https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/rss_acpCAP.xml"

# NO se ingiere: es el mismo producto de "avisocortoplazo" en dialecto GeoRSS,
# sin envoltorio CAP (nada de `status`/`msgType`/`severity`/`onset`/`expires`;
# el polígono y la fecha viajan sueltos como `<georss:polygon>`/`<dc:date>` en
# el propio item del RSS, sin segundo salto). Verificado en vivo el
# 2026-08-17 con un aviso REAL simultáneo en los dos feeds (Entre Ríos,
# tormentas fuertes, mismo `dc:date`/emisión, misma descripción): es un
# espejo del mismo aviso que ya llega completo -y con más estructura- por
# `FEED_ACP_CAP`. Absorberlo exigiría un segundo parser (otro vocabulario XML)
# para cero cobertura nueva, que es exactamente el costo que esta fuente
# existe para evitar (es resiliencia, no un producto más). Queda como
# candidato a fallback SI `FEED_ACP_CAP` empezara a fallar (ver "Qué quedó
# frágil" en FUENTE.md), no implementado hoy.
FEED_ACP_GEORSS = "https://ssl.smn.gob.ar/feeds/avisocorto_GeoRSS.xml"

FEEDS: tuple[str, ...] = (FEED_ALERTAS, FEED_ACP_CAP)

ENCABEZADOS = {
    "User-Agent": "ObservatorioRiesgoVialArgentina/1.0",
    "Accept": "application/rss+xml, application/xml, text/xml",
}

# Confianza del extractor en su lectura (NO probabilidad de ocurrencia, ver
# CLAUDE.md). Parser de XML estructurado sobre campos con nombre, sin LLM:
# mismo criterio y mismo valor que `shn`. Un poco más que `smn_acp` (0.9)
# porque el `tipo` acá sale de `<event>`, un campo categórico del propio CAP,
# no de matchear contra una lista de títulos con erratas documentadas.
CONFIANZA_EXTRACCION = 0.95

# CAP define 5 niveles con semántica publicada (amenaza a vida/propiedad):
# Extreme > Severe > Moderate > Minor > Unknown. Es casi exactamente nuestro
# enum (`db/migrations/002_enums.sql`: baja|media|alta|critica), así que el
# mapeo es la identidad ordinal directa. NO se usa la escala de la app vieja
# (BLOCKING/ATTENTION/WARNING/INFO): esa mide impacto en la circulación, no
# severidad meteorológica, y forzarla inventaría una lectura vial que CAP no
# afirma. Ver FUENTE.md para la medición sobre las 58 alertas reales.
SEVERIDAD_CAP: dict[str, Severidad] = {
    "EXTREME": Severidad.CRITICA,
    "SEVERE": Severidad.ALTA,
    "MODERATE": Severidad.MEDIA,
    "MINOR": Severidad.BAJA,
}

# `id_externo` de cada observación es la URL del CAP (ver el docstring del
# módulo). Se cierra sobre `raw_documents` en vez de estado propio: ver
# `SQL_URLS_RECIENTES`. 3 días es un margen generoso sobre la validez medida
# de los avisos reales (6 a ~12 h): ningún aviso vigente debería salir de esta
# ventana antes de vencer solo.
DIAS_VENTANA_DEDUP = 3

SQL_URLS_RECIENTES = """
SELECT r.url
  FROM raw_documents r
  JOIN sources s ON s.id = r.source_id
 WHERE s.clave = %s
   AND r.capturado_en > now() - make_interval(days => %s)
   AND r.url IS NOT NULL
   AND NOT (coalesce(r.metadatos, '{}'::jsonb) ? 'error_parseo')
   AND NOT EXISTS (SELECT FROM parse_failures pf
                    WHERE pf.raw_document_id = r.id AND pf.resuelto_en IS NULL)
"""


# --------------------------------------------------------------------------
# Helpers puros de XML (namespaces ignorados por nombre local, mismo truco
# que usa `smn_acp` y la app vieja: CAP y RSS declaran namespaces que varían
# de prefijo, pero el nombre local del tag es estable).
# --------------------------------------------------------------------------


def _nombre_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _hijo_texto(nodo: ElementTree.Element, nombre: str) -> str | None:
    """Texto del HIJO DIRECTO `nombre` (no desciende), o `None`."""
    for hijo in list(nodo):
        if _nombre_local(hijo.tag) == nombre.lower() and hijo.text:
            return " ".join(unescape(hijo.text).split())
    return None


def _descendiente_texto(nodo: ElementTree.Element | None, nombre: str) -> str | None:
    """Texto del primer DESCENDIENTE `nombre` en cualquier profundidad."""
    if nodo is None:
        return None
    for hijo in nodo.iter():
        if _nombre_local(hijo.tag) == nombre.lower() and hijo.text:
            return " ".join(unescape(hijo.text).split())
    return None


def parsear_fecha_smn(valor: str | None) -> datetime | None:
    """RFC 822 (`pubDate` del RSS) o ISO 8601 con offset (campos de CAP).

    CAP exige que `sent`/`onset`/`expires` lleven offset siempre (a diferencia
    de `dc_date` en `smn_acp`, que es texto libre sin contrato): una fecha sin
    zona acá ya es un dato anómalo, no una convención documentada del
    organismo, así que el `None`->UTC de abajo es sólo una red de seguridad,
    no una interpretación de zona horaria como la que hace `smn_acp`.

    El intento ISO 8601 es `core.cap.fecha_cap` (compartido con `shn`); el
    `pubDate` del RSS nunca es ISO, así que cae siempre al RFC 822 de abajo
    -- por eso `fecha_cap` no loguea sobre este caso, que acá es la ruta
    normal y no una anomalía.
    """
    if not valor:
        return None
    texto = str(valor).strip()
    parsed = fecha_cap(texto)
    if parsed is None:
        try:
            parsed = parsedate_to_datetime(texto)
        except (TypeError, ValueError, IndexError):
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def es_enlace_cap(url: str | None) -> bool:
    """True si `url` es un documento CAP real (no el centinela "sin avisos").

    Se detecta por la FORMA del link (`/feeds/CAP/.../*.xml`) y no por el
    texto del item: el centinela que hoy publican los dos feeds de corto
    plazo dice "No se han emitido..." con `<link>https://www.smn.gob.ar/rss</link>`,
    pero esa frase puede cambiar y la forma del link es lo único medido de
    forma consistente en los 58 avisos reales del feed grande.
    """
    if not url:
        return False
    return "/feeds/CAP/" in url and url.lower().endswith(".xml")


def poligono_wkt(texto: str | None) -> str | None:
    """`"lat,lon lat,lon ..."` (CAP `<polygon>`) -> WKT `POLYGON(...)`, o `None`.

    Portado de `LOGISTICA-APP/app/connectors/smn_cap.py:polygon_geometry()`.
    **FAIL-CLOSED a propósito** (regla de CLAUDE.md: nunca inferir ubicación):
    un polígono con menos de 3 puntos o con una coordenada fuera de rango no
    inventa una geometría recortada ni un punto solo — devuelve `None` y la
    observación queda sin `geom`, así que el motor no la matchea a ningún
    tramo en vez de matchearla mal.

    CAP publica "lat,lon" (al revés de WKT, que es lon/lat): el swap y el
    parseo son `core.cap.poligono_cap_a_wkt`, compartido con `shn`.
    """
    return poligono_cap_a_wkt(texto)


def severidad_de_cap(valor: str | None) -> Severidad | None:
    """Mapeo ordinal directo CAP -> `Severidad`. `Unknown` (o lo que no se
    reconozca) -> `None`: no se inventa una severidad que CAP no afirmó."""
    return SEVERIDAD_CAP.get((valor or "").strip().upper())


def naturaleza_de_certainty(valor: str | None) -> NaturalezaVentana:
    """`<certainty>` de CAP -> `NaturalezaVentana` (migración 022).

    CAP define `certainty` como qué tan seguro está el emisor de que el
    fenómeno ocurre/ocurrió: `Observed` (ya está pasando o pasó, confirmado)
    vs. `Likely`/`Possible`/`Unlikely` (pronóstico, con distinto grado de
    confianza) vs. `Unknown`. Encontrado en vivo el 2026-08-17: el aviso de
    tormentas fuertes de Entre Ríos vino con `certainty=Observed` — el SMN
    estaba afirmando que la tormenta YA estaba ocurriendo, no anticipándola.
    Marcarlo `pronosticada` a ciegas (como se hizo al principio, antes de ver
    un aviso real) habría sido menos preciso que lo que CAP ya declara.
    """
    plano = (valor or "").strip().upper()
    if plano == "OBSERVED":
        return NaturalezaVentana.OBSERVADA
    if plano in ("LIKELY", "POSSIBLE", "UNLIKELY"):
        return NaturalezaVentana.PRONOSTICADA
    return NaturalezaVentana.DESCONOCIDA


def tipo_de_evento_cap(evento: str | None, descripcion: str | None) -> TipoEvento:
    """Tipo vial a partir de `<event>`, mismo criterio que `sources/smn` y
    `sources/smn_acp` (mismo organismo, mismo vocabulario)."""
    plano = normalizar_texto(evento or "")
    if "viento" in plano:  # cubre "Viento" y "Viento Zonda"
        return TipoEvento.VIENTO_FUERTE
    if "nieve" in plano or "nevada" in plano:
        return TipoEvento.NIEVE_HIELO
    if any(p in plano for p in PALABRAS_VISIBILIDAD):
        return TipoEvento.VISIBILIDAD_REDUCIDA
    # La descripción puede hablar de mm previstos o de posibles anegamientos.
    # El campo event identifica el fenómeno declarado por el emisor.
    if "tormenta" in plano:
        return TipoEvento.TORMENTA
    if "lluvia" in plano or "precipitac" in plano:
        return TipoEvento.LLUVIA
    return TipoEvento.OTRO


# --------------------------------------------------------------------------
# El documento CAP
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AlertaCap:
    """Campos de un `<alert>` CAP que la fuente necesita. `None` cuando el
    documento no lo trae: nunca se completa con un default inventado."""

    identifier: str | None
    sender: str | None
    sent: datetime | None
    status: str | None
    msg_type: str | None
    event: str | None
    severity: str | None
    certainty: str | None
    onset: datetime | None
    expires: datetime | None
    headline: str | None
    description: str | None
    instruction: str | None
    area_desc: str | None
    polygon_wkt: str | None


def parsear_cap(xml_texto: str) -> AlertaCap | None:
    """`<alert>` CAP -> `AlertaCap`, o `None` si no se puede leer / no trae
    `<info>` (un `<alert>` sin `<info>` no describe ningún fenómeno)."""
    try:
        root = ElementTree.fromstring(xml_texto)
    except ElementTree.ParseError:
        return None

    info = next((n for n in root.iter() if _nombre_local(n.tag) == "info"), None)
    if info is None:
        return None

    area = next((n for n in info.iter() if _nombre_local(n.tag) == "area"), None)
    polygon_texto = _descendiente_texto(area, "polygon") if area is not None else None

    return AlertaCap(
        identifier=_descendiente_texto(root, "identifier"),
        sender=_descendiente_texto(root, "sender"),
        sent=parsear_fecha_smn(_descendiente_texto(root, "sent")),
        status=_descendiente_texto(root, "status"),
        msg_type=_descendiente_texto(root, "msgType"),
        event=_descendiente_texto(info, "event"),
        severity=_descendiente_texto(info, "severity"),
        certainty=_descendiente_texto(info, "certainty"),
        onset=parsear_fecha_smn(_descendiente_texto(info, "onset")),
        expires=parsear_fecha_smn(_descendiente_texto(info, "expires")),
        headline=_descendiente_texto(info, "headline"),
        description=_descendiente_texto(info, "description"),
        instruction=_descendiente_texto(info, "instruction"),
        area_desc=_descendiente_texto(area, "areaDesc") if area is not None else None,
        polygon_wkt=poligono_wkt(polygon_texto),
    )


#: El feed de avisos a corto plazo rotula sus horas como `-03:00` **pero son
#: UTC**. No es una interpretación: está probado por tres fuentes independientes
#: para el aviso N° 33266 del 2026-08-17.
#:
#:   * el nombre del archivo del propio SMN: `2026_08_17_1449_cap_es.xml`
#:   * su `<cap:sent>2026-08-17T14:49:00-03:00` y su `identifier`
#:     `urn:oid:…2026.08.17.14.49.00`
#:   * **el GeoRSS del mismo aviso**: `<dc:date>2026-08-17T11:49:00-03:00</dc:date>`
#:   * **y el portal GIS** (`smn_acp`), que publica ese aviso como *"N° 33266 del
#:     17/08/2026 a las 11:49"*, con un polígono de área idéntica al metro
#:     cuadrado
#:
#: 14:49 UTC = 11:49 ART. El generador del feed escribe la hora UTC y le pega la
#: etiqueta local. Se detectó porque tres observaciones quedaron con
#: `publicado_en` **en el futuro** (17:42 cuando eran las 15:30), y eso sobre
#: `publicado_en` no es cosmético: es uno de los cuatro ejes temporales, y toda
#: la métrica de anticipación del observatorio se calcula sobre ellos.
#:
#: **El feed de alertas NO tiene el defecto y por eso no se toca.** Es otro
#: generador (`xml_generados/CAP_20260817090948_…` contra
#: `avisocortoplazo/2026_08_17_1449_…`) y su `expires` cae en `20:59:59-03:00`,
#: un borde natural de hora local; si estuviera desfasado sería 17:59:59, que no
#: lo es. Corregir el que está bien sería peor que no corregir nada.
_PREFIJO_ACP = "https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/"


def es_documento_acp(url: str | None) -> bool:
    """¿Este CAP vino del feed de avisos a corto plazo? (ver `_PREFIJO_ACP`)."""
    return bool(url) and str(url).startswith(_PREFIJO_ACP)


#: La etiqueta de zona que el generador del ACP escribe mal. Se usa un offset
#: FIJO y no `ZoneInfo("America/Argentina/Buenos_Aires")` a propósito: lo que hay
#: que deshacer es literalmente el string `-03:00` que el emisor pega, no la zona
#: horaria del país (que además tuvo horario de verano en otras épocas).
_ETIQUETA_ACP = timezone(timedelta(hours=-3))


def _como_utc(fecha: datetime | None) -> datetime | None:
    """La hora de reloj que ESCRIBIÓ el emisor, releída como UTC.

    `parsear_fecha_smn` ya normaliza todo a UTC, así que para acá `14:49-03:00`
    llega convertido en `17:49Z`. Para deshacer la etiqueta mal puesta hay que
    volver primero al reloj original (`.astimezone(-03:00)` -> 14:49) y recién
    entonces releerlo como UTC (14:49Z = 11:49 ART), que es la hora que coincide
    con el nombre del archivo, con el `identifier` y con el GeoRSS.

    Escribirlo como "restar 3 horas" daría el mismo número y ocultaría el
    porqué: no estamos corrigiendo un reloj atrasado, estamos descartando una
    etiqueta de zona equivocada.
    """
    if fecha is None:
        return None
    return fecha.astimezone(_ETIQUETA_ACP).replace(tzinfo=timezone.utc)


def corregir_reloj_acp(alerta: AlertaCap) -> AlertaCap:
    """Devuelve la alerta con `sent`/`onset`/`expires` releídos como UTC.

    Se aplica SÓLO a los documentos del feed de corto plazo. Los tres campos
    salen del mismo generador, así que arrastran el mismo defecto: medido, el
    aviso 33266 trae `sent 14:49` y `expires 15:49` —una hora de validez— y la
    hora real es 11:49 a 12:49.
    """
    return replace(
        alerta,
        sent=_como_utc(alerta.sent),
        onset=_como_utc(alerta.onset),
        expires=_como_utc(alerta.expires),
    )


def _descripcion(alerta: AlertaCap) -> str:
    cabecera = alerta.headline or alerta.event or "Alerta meteorológica"
    if alerta.sent is not None:
        cabecera = f"{cabecera} (emitido {alerta.sent.isoformat()})"
    texto = f"{cabecera}: {alerta.description}" if alerta.description else cabecera
    if alerta.instruction:
        texto = f"{texto} — {alerta.instruction}"
    return texto


# --------------------------------------------------------------------------


def _cap_legible(xml: str) -> bool:
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return False
    if _nombre_local(root.tag) != "alert":
        return False
    tipo = (_hijo_texto(root, "msgType") or "").upper()
    return bool(tipo and _hijo_texto(root, "status") and (
        tipo == "CANCEL" or any(_nombre_local(n.tag) == "info" for n in root)
    ))


class FuenteSmnCap(FuenteBase):
    """Un `DocumentoCrudo` por aviso CAP nuevo; una `Observacion` por aviso
    utilizable (`status=Actual`, `msgType != Cancel`)."""

    clave = CLAVE
    itera_corredores = False  # los feeds son nacionales

    def __init__(self, cliente: httpx.Client | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        self._iniciar()

    def _iniciar(self) -> None:
        self.balance_descarga = BalanceDescarga(indices_esperados=len(FEEDS))
        self._feeds_caidos: list[str] = []
        self._items_totales = 0
        self._sentinela = 0
        self._recibidos = 0
        self._fallos_cap: list[str] = []
        self._no_actual = 0
        self._cancelados = 0
        self._sin_geometria = 0
        self._vistos = 0

    # ---------------------------------------------------------------- descarga

    def _bajar(self, url: str) -> str:
        if self._cliente is None:
            self._cliente = cliente_http(self.clave, follow_redirects=True, headers=ENCABEZADOS)
        r = self._cliente.get(url)
        r.raise_for_status()
        return r.text

    def _urls_recientes(self) -> set[str]:
        """URLs de CAP ya bajadas en los últimos `DIAS_VENTANA_DEDUP` días.

        Evita 59 requests por corrida (ver el docstring del módulo). Un fallo
        de lectura devuelve el set vacío: en el peor caso se re-baja algo que
        ya se tenía (el runner igual lo descarta por `contenido_hash`), nunca
        se pierde un aviso nuevo por no poder consultar la base.
        """
        try:
            con = obtener_conexion()
        except Exception as exc:
            log.warning("smn_cap: sin base para dedupear por url (%s)", exc)
            return set()
        try:
            with con.cursor() as cur:
                cur.execute(SQL_URLS_RECIENTES, (CLAVE, DIAS_VENTANA_DEDUP))
                return {f["url"] for f in cur.fetchall() if f["url"]}
        except Exception:
            log.exception("smn_cap: no se pudo leer raw_documents.url reciente")
            return set()
        finally:
            con.rollback()
            con.close()

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        self._iniciar()
        balance = self.balance_descarga
        vistas = self._urls_recientes()
        enlaces = set()
        candidatos: list[tuple[str, str, datetime | None]] = []
        for feed_url in FEEDS:
            try:
                root = ElementTree.fromstring(self._bajar(feed_url))
                if (_nombre_local(root.tag) != "rss"
                        or not any(_nombre_local(n.tag) == "channel" for n in root)):
                    raise ValueError("El índice recibido no es un canal RSS")
            except Exception as exc:
                self._feeds_caidos.append(feed_url)
                if isinstance(exc, ElementTree.ParseError):
                    exc = ValueError("El índice no es XML válido")
                balance.fallo(exc, indice=True)
                log.warning("smn_cap: índice no disponible %s: %s", feed_url, exc)
                continue

            balance.indices_leidos += 1
            for item in (n for n in root.iter() if _nombre_local(n.tag) == "item"):
                self._items_totales += 1
                enlace = _hijo_texto(item, "link") or _hijo_texto(item, "guid")
                if not enlace or not es_enlace_cap(enlace):
                    if (enlace or "").rstrip("/") in {"https://www.smn.gob.ar/rss",
                                                      "http://www.smn.gob.ar/rss"}:
                        self._sentinela += 1
                    else:
                        balance.ilegibles += 1
                        balance.clase_fallo = "SCHEMA"
                    continue
                if enlace in enlaces:
                    balance.duplicados += 1
                    continue
                enlaces.add(enlace)
                if enlace in vistas:
                    balance.ya_vistos += 1
                    continue
                pubdate = parsear_fecha_smn(_hijo_texto(item, "pubDate"))
                candidatos.append((feed_url, enlace, pubdate))
            balance.previstos = len(candidatos)

        log.info(
            "smn_cap: %d items en los feeds, %d nuevos por bajar, %d ya vistos",
            self._items_totales, len(candidatos), balance.ya_vistos,
        )
        # El índice general puede anunciar cientos de XML. Un aviso a corto
        # plazo no debe vencer en la cola mientras se procesa ese índice.
        candidatos.sort(key=lambda c: c[0] != FEED_ACP_CAP)
        for feed_url, enlace, pubdate in candidatos:
            try:
                cap_xml = self._bajar(enlace)
            except Exception as exc:
                self._fallos_cap.append(enlace)
                balance.fallo(exc)
                log.warning("smn_cap: no se pudo bajar el CAP %s: %s", enlace, exc)
                continue
            self._recibidos += 1
            meta = {"feed": feed_url, "rss_pubdate": pubdate.isoformat() if pubdate else None}
            # Guardar también un HTTP 200 ilegible. Un índice futuro puede
            # volver a pedir esa URL si el proveedor corrigió el archivo.
            if not _cap_legible(cap_xml):
                balance.ilegibles += 1
                balance.clase_fallo = "SCHEMA"
                meta["error_parseo"] = "Documento CAP ilegible"
            yield DocumentoCrudo(
                url=enlace, contenido_texto=cap_xml, content_type="application/xml",
                metadatos=meta,
            )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.close()
            self._cliente = None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Función PURA del documento: no mira la base ni el reloj (permite
        `cli.py reprocess`, ver `core/runner.reprocesar_raw_document`)."""
        if not doc.contenido_texto:
            return []
        alerta = parsear_cap(doc.contenido_texto)
        if alerta is None:
            log.warning("smn_cap: documento sin <info> útil (%s)", doc.url)
            return []
        # El feed de corto plazo rotula sus horas UTC como `-03:00`. Ver
        # `corregir_reloj_acp`: está probado contra el nombre del archivo, el
        # GeoRSS del mismo aviso y el portal GIS. Se corrige acá, sobre el
        # documento ya parseado, y no dentro de `parsear_cap`, para que esa
        # función siga siendo un lector fiel del XML: lo que arreglamos es un
        # defecto del emisor, no una ambigüedad del formato.
        if es_documento_acp(doc.url):
            alerta = corregir_reloj_acp(alerta)

        if (alerta.status or "").strip().upper() != "ACTUAL":
            self._no_actual += 1
            return []
        if (alerta.msg_type or "").strip().upper() == "CANCEL":
            # No cierra el evento original: ver el docstring del módulo y
            # FUENTE.md. Sólo evita inventar una amenaza a partir de un aviso
            # que el propio SMN está retirando.
            self._cancelados += 1
            return []

        if alerta.polygon_wkt is None:
            self._sin_geometria += 1

        desde = alerta.onset or alerta.sent
        # Un CAP con el fin anterior al inicio no describe una ventana válida.
        # Si llega a consolidarse, el CHECK de events revierte el documento
        # entero. El runner conserva el XML y anota el fallo si se detecta acá.
        if desde is not None and alerta.expires is not None and alerta.expires < desde:
            raise ValueError("CAP con vencimiento anterior al inicio de vigencia")

        obs = Observacion(
            tipo=tipo_de_evento_cap(alerta.event, alerta.description),
            descripcion_original=_descripcion(alerta),
            ruta=None,
            km_desde=None,
            km_hasta=None,
            # `<areaDesc>` es lo único de ubicación textual que CAP declara.
            # Nunca visto no-vacío en la muestra real (58/58 en blanco): si
            # algún día viene, es un dato DECLARADO por la fuente, no una
            # inferencia nuestra (mismo criterio que `smn_alertas` guarda el
            # nombre de zona en `localidad`).
            localidad=alerta.area_desc or None,
            provincia=None,
            causa=alerta.event or alerta.headline,
            publicado_en=alerta.sent,
            vigencia_desde=desde,
            vigencia_hasta=alerta.expires,
            ocurrido_desde=desde,
            # A diferencia de `smn_acp`, CAP SÍ publica el fin del fenómeno.
            ocurrido_hasta=alerta.expires,
            naturaleza_ventana=naturaleza_de_certainty(alerta.certainty),
            severidad=severidad_de_cap(alerta.severity),
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA_EXTRACCION,
            # El SMN no publica probabilidad de ocurrencia (sólo TomTom lo
            # hace, ver CLAUDE.md). `None`, que NO es lo mismo que 0.
            probabilidad_ocurrencia=None,
            # La URL del documento CAP es la identidad más fuerte que hay:
            # la publica la fuente y es estable por aviso (ver el docstring
            # del módulo: el `identifier` de CAP NO sirve para esto acá).
            id_externo=doc.url,
            geom_wkt=alerta.polygon_wkt,
        )
        self._vistos += 1
        return [obs]

    # ----------------------------------------------------------------- resumen

    def nota(self) -> str | None:
        balance = self.balance_descarga
        if balance is None:
            return None
        partes = [
            f"items en feeds: {self._items_totales}",
            f"previstos: {balance.previstos if balance.previstos is not None else 'sin índice'}",
            f"descargados: {self._recibidos}",
            f"ya vistos: {balance.ya_vistos}",
            f"enlaces duplicados: {balance.duplicados}",
            f"observaciones: {self._vistos}",
        ]
        pendientes = balance.detalle(self._recibidos)["pendientes"]
        if pendientes:
            partes.append(f"pendientes: {pendientes}")
        if self._sentinela:
            partes.append(f"sin CAP real (índice vacío): {self._sentinela}")
        if self._feeds_caidos:
            partes.append(f"feeds caídos: {sorted(set(self._feeds_caidos))}")
        if self._fallos_cap:
            partes.append(f"falló el segundo salto: {len(self._fallos_cap)}")
        if self._no_actual:
            partes.append(f"status≠Actual descartados: {self._no_actual}")
        if self._cancelados:
            partes.append(f"msgType=Cancel sin observación: {self._cancelados}")
        if self._sin_geometria:
            partes.append(f"polígono inválido (fail-closed, sin geom): {self._sin_geometria}")
        return " — ".join(partes)
