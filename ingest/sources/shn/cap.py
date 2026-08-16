"""Parser de los boletines CAP del Servicio de Hidrografía Naval.

Puro: entra XML (texto o bytes), sale un `BoletinCap`. Sin red, sin base, sin
reloj. Todo lo que decide identidad, ciclo de vida o geometría se prueba acá.

Ver FUENTE.md para el contrato completo y para las tres trampas del formato.
Resumen de por qué este módulo existe en vez de un `feedparser` de dos líneas:

1. **El `msgType` de SHN no es CAP.** El estándar admite
   `Alert|Update|Cancel|Ack|Error`; los dos boletines reales que conseguimos
   dicen `AVISO`. Hasta la propia hoja de estilo del SHN
   (`/cap/CAPestilo.xsl`) tiene un `xsl:choose` sobre los cuatro valores
   estándar con un `xsl:otherwise` que imprime el valor crudo: el emisor y el
   visualizador del mismo organismo no se ponen de acuerdo. Se acepta el
   vocabulario castellano y el estándar, y se normaliza a `Ciclo`.

2. **El `identifier` NO identifica el episodio.** Es
   `urn:oid:SHN<AAAA.MM.DD.HH.MM.SS>` derivado de `sent`, así que **cambia en
   cada boletín**. Usarlo como identidad haría un evento nuevo por boletín, que
   es exactamente el falso positivo que la fuente venía a evitar. La identidad
   del episodio se arma afuera (ver `fuente.py`); acá sólo se expone
   `numero_de_boletin`, que es lo que el SHN publica del episodio.

3. **No hay `<cap:references>`.** El mecanismo con el que CAP vincula una
   cancelación a lo cancelado no está: ningún boletín observado lo trae. Por eso
   el CESE no se puede re-vincular por referencia y hay que reconstruir el hilo
   por zona. También se dejó anotado en FUENTE.md.

Y la trampa que rompe todo si no se ve: **el "no hay avisos" viene como un
boletín con `msgType = Cancel`**. Si se lo toma en serio, cada corrida sin
novedad cancelaría el episodio abierto. Se detecta por la fecha centinela
1899-12-30 (ver `es_centinela_vacio`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from xml.etree import ElementTree

log = logging.getLogger(__name__)


class ErrorCap(Exception):
    """El XML no es un boletín CAP utilizable."""


class Ciclo(StrEnum):
    """Momento del boletín en el ciclo de vida del episodio.

    `ALERTA` -> `AVISO` -> `CESE` es la doctrina del SHN. De los tres, **el
    único observado en un boletín real es `AVISO`** (dos muestras, 2022 y
    2024); `ALERTA` y `CESE` se aceptan por vocabulario pero no están
    verificados contra un boletín de verdad. Está dicho así de explícito en
    FUENTE.md para que nadie lea el enum como evidencia.
    """

    ALERTA = "alerta"
    AVISO = "aviso"
    CESE = "cese"
    VACIO = "vacio"
    DESCONOCIDO = "desconocido"


# `sent` del boletín centinela de "no hay nada vigente". 1899-12-30 no es una
# fecha: es el cero de `TDateTime` de Delphi/OLE, o sea una variable de fecha
# sin inicializar que el ASP serializa igual. El `identifier` que genera es
# `urn:oid:SHN1899.12.30.00.00.00`.
FECHA_CENTINELA = date(1899, 12, 30)

# Texto del centinela, como respaldo por si algún día arreglan la fecha. Se
# compara sin acentos ni espacios repetidos.
TEXTO_CENTINELA = "no hay ningun aviso"

# Vocabulario de ciclo de vida. Se mira `msgType` y, si no alcanza, `event` y
# `headline`. En mayúsculas y sin acentos.
PALABRAS_CICLO: tuple[tuple[str, Ciclo], ...] = (
    ("CESE", Ciclo.CESE),
    ("CANCEL", Ciclo.CESE),
    ("ALERTA", Ciclo.ALERTA),
    ("AVISO", Ciclo.AVISO),
    ("ALERT", Ciclo.ALERTA),
    ("UPDATE", Ciclo.AVISO),
)

# CAP 1.2, tabla de `severity`. `Unknown` es lo que traen los dos boletines
# reales: se mapea a None y NO se inventa una severidad a partir del texto.
SEVERIDAD_CAP = {
    "extreme": "critica",
    "severe": "alta",
    "moderate": "media",
    "minor": "baja",
}

_ACENTOS = str.maketrans("ÁÉÍÓÚÜÑáéíóúüñ", "AEIOUUNaeiouun")


def _plano(texto: str | None) -> str:
    """Mayúsculas, sin acentos, sin espacios repetidos. Para comparar, no para guardar."""
    if not texto:
        return ""
    return " ".join(texto.translate(_ACENTOS).upper().split())


def _limpiar(texto: str | None) -> str | None:
    """Colapsa espacios y devuelve None si no queda nada. Conserva acentos."""
    if texto is None:
        return None
    limpio = " ".join(texto.split()).strip()
    return limpio or None


def _local(tag: str) -> str:
    """`{urn:...:cap:1.2}alert` -> `alert`.

    Namespace-agnóstico a propósito: los boletines del SHN vienen a veces con el
    prefijo `cap:` declarado y a veces con una PI de hoja de estilo delante, y
    no hay ninguna garantía de que el namespace no cambie de versión (1.1/1.2).
    Lo que importa es el nombre del elemento, que es estable desde CAP 1.0. Es
    el mismo criterio que usa la hoja de estilo del propio SHN, que matchea todo
    con `*[local-name()='...']`.
    """
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _hijo(nodo, nombre: str):
    for h in nodo:
        if _local(h.tag) == nombre:
            return h
    return None


def _hijos(nodo, nombre: str) -> list:
    return [h for h in nodo if _local(h.tag) == nombre]


def _texto_de(nodo, nombre: str) -> str | None:
    h = _hijo(nodo, nombre)
    if h is None:
        return None
    # `itertext()` y no `.text`: la descripción del SHN son ocho secciones CDATA
    # consecutivas y `.text` devuelve sólo la primera.
    return _limpiar("".join(h.itertext()))


@dataclass
class AreaCap:
    descripcion: str | None = None
    polygon_wkt: str | None = None


@dataclass
class BoletinCap:
    """Un boletín CAP del SHN, ya normalizado."""

    identifier: str | None = None
    sender: str | None = None
    sent: datetime | None = None
    status: str | None = None
    msg_type: str | None = None
    scope: str | None = None
    referencias: list[str] = field(default_factory=list)

    evento: str | None = None
    categoria: str | None = None
    urgencia: str | None = None
    severidad_cap: str | None = None
    certeza: str | None = None
    titular: str | None = None
    descripcion: str | None = None
    instruccion: str | None = None
    expira: datetime | None = None
    web: str | None = None
    areas: list[AreaCap] = field(default_factory=list)

    ciclo: Ciclo = Ciclo.DESCONOCIDO
    numero_de_boletin: int | None = None

    @property
    def vacio(self) -> bool:
        """No hay ningún aviso vigente: el boletín centinela."""
        return self.ciclo is Ciclo.VACIO

    @property
    def cierra_episodio(self) -> bool:
        return self.ciclo is Ciclo.CESE

    @property
    def abre_o_sostiene(self) -> bool:
        return self.ciclo in (Ciclo.ALERTA, Ciclo.AVISO)

    @property
    def severidad(self) -> str | None:
        """Severidad del proyecto, o None. `Unknown` de CAP -> None."""
        return SEVERIDAD_CAP.get((self.severidad_cap or "").strip().lower())

    @property
    def area_principal(self) -> AreaCap | None:
        return self.areas[0] if self.areas else None

    def texto_completo(self) -> str:
        """Titular + descripción, que es lo que va a `descripcion_original`."""
        partes = [p for p in (self.titular, self.descripcion) if p]
        return " — ".join(partes) if partes else (self.evento or "boletín CAP del SHN")


# --------------------------------------------------------------------------
# Fecha
# --------------------------------------------------------------------------


def parsear_fecha(valor: str | None) -> datetime | None:
    """ISO 8601 con offset, que es lo que manda CAP (`2022-07-11T15:00:00-03:00`).

    Devuelve None ante cualquier cosa que no parsee, en vez de reventar: un
    `sent` ilegible no puede tirar la corrida entera, y sin fecha el boletín
    igual se guarda como crudo.
    """
    limpio = _limpiar(valor)
    if not limpio:
        return None
    try:
        return datetime.fromisoformat(limpio.replace("Z", "+00:00"))
    except ValueError:
        log.warning("shn: fecha CAP ilegible %r", valor)
        return None


# --------------------------------------------------------------------------
# Geometría
# --------------------------------------------------------------------------


def polygon_a_wkt(polygon: str | None) -> str | None:
    """`<cap:polygon>` -> WKT `POLYGON((lon lat, ...))`, o None.

    **CAP publica `lat,lon` y WKT quiere `lon lat`.** Invertir el par es el
    error clásico de esta conversión y no se ve: un polígono con los ejes
    dados vuelta cae en el océano Índico y el evento simplemente nunca
    intersecta una ruta, sin ningún error. Por eso está en su propia función y
    con su propio test.

    CAP exige el anillo cerrado (primer punto == último). Los dos boletines
    reales lo cumplen. Si viene abierto se cierra acá en vez de descartarlo:
    cerrar un anillo es determinista y no inventa información.
    """
    crudo = _limpiar(polygon)
    if not crudo:
        return None

    puntos: list[tuple[float, float]] = []
    for par in crudo.split():
        trozos = par.split(",")
        if len(trozos) != 2:
            log.warning("shn: par de coordenadas ilegible %r", par)
            return None
        try:
            lat, lon = float(trozos[0]), float(trozos[1])
        except ValueError:
            log.warning("shn: coordenada no numérica %r", par)
            return None
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            log.warning("shn: coordenada fuera de rango %r", par)
            return None
        puntos.append((lon, lat))

    # Se cierra ANTES de contar. Un anillo necesita 3 vértices distintos más el
    # cierre; contar primero rechazaría un triángulo abierto, que es válido y
    # sólo le falta el punto de cierre que agregamos acá mismo.
    if puntos and puntos[0] != puntos[-1]:
        puntos.append(puntos[0])
    if len(puntos) < 4:
        log.warning("shn: polígono con %d punto(s), insuficiente para un anillo", len(puntos))
        return None

    interior = ", ".join(f"{lon:.6f} {lat:.6f}" for lon, lat in puntos)
    return f"POLYGON(({interior}))"


# --------------------------------------------------------------------------
# Ciclo de vida
# --------------------------------------------------------------------------


def es_centinela_vacio(sent: datetime | None, textos: str) -> bool:
    """¿Es el boletín de "no hay nada vigente"?

    Dos señales independientes, con OR, porque las dos son frágiles por
    separado:

    * `sent` cae en **1899-12-30**, el cero de `TDateTime`. Es la señal fuerte:
      no es una fecha que el SHN pueda emitir de verdad.
    * el texto dice "NO HAY NINGUN AVISO / ALERTA o CESE VIGENTE". Respaldo por
      si alguna vez inicializan la variable de fecha.

    Esto **tiene que** correr antes de mirar el `msgType`, porque el centinela
    viene con `msgType = Cancel` y sin este chequeo cada corrida tranquila
    cerraría el episodio abierto.
    """
    if sent is not None and sent.date() == FECHA_CENTINELA:
        return True
    return _plano(TEXTO_CENTINELA) in _plano(textos)


def clasificar_ciclo(msg_type: str | None, evento: str | None, titular: str | None) -> Ciclo:
    """Ciclo del boletín, mirando `msgType` y cayendo al texto si no alcanza.

    El orden de `PALABRAS_CICLO` importa: `CESE` y `CANCEL` van primero porque
    un titular de cese puede repetir la palabra "AVISO" ("CESE DEL AVISO DE
    CRECIDA") y quedaría clasificado como aviso vigente. Un cese mal leído es
    un falso positivo que dura horas, que es justo lo que la fuente viene a
    resolver, así que la ambigüedad se rompe a favor de cerrar.
    """
    for fuente in (msg_type, evento, titular):
        plano = _plano(fuente)
        if not plano:
            continue
        for palabra, ciclo in PALABRAS_CICLO:
            if palabra in plano:
                return ciclo
    return Ciclo.DESCONOCIDO


_NUMERO = re.compile(r"\bNUMERO\s+(\d{1,4})\b")


def numero_de_boletin(titular: str | None) -> int | None:
    """`"AVISO CRECIDA NUMERO 2 PARA ..."` -> `2`.

    Es lo único que el SHN publica sobre la posición del boletín dentro del
    episodio, y sirve de control: si llega el número 1 hay un episodio nuevo
    aunque nosotros creamos que hay uno abierto. **No es la identidad** (se
    reinicia en cada episodio y no dice de qué episodio es), así que no entra
    en la clave estable.
    """
    m = _NUMERO.search(_plano(titular))
    return int(m.group(1)) if m else None


# --------------------------------------------------------------------------
# Parseo
# --------------------------------------------------------------------------


def parsear(xml: str | bytes) -> BoletinCap:
    """XML CAP del SHN -> `BoletinCap`. Levanta `ErrorCap` si no es un CAP."""
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    if not xml.strip():
        raise ErrorCap("el documento está vacío")

    try:
        raiz = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ErrorCap(f"XML inválido: {exc}") from exc

    if _local(raiz.tag) != "alert":
        raise ErrorCap(f"la raíz es <{_local(raiz.tag)}>, no <alert>")

    b = BoletinCap(
        identifier=_texto_de(raiz, "identifier"),
        sender=_texto_de(raiz, "sender"),
        sent=parsear_fecha(_texto_de(raiz, "sent")),
        status=_texto_de(raiz, "status"),
        msg_type=_texto_de(raiz, "msgType"),
        scope=_texto_de(raiz, "scope"),
        referencias=[t for t in (_texto_de(raiz, "references"),) if t],
    )

    # CAP admite varios <info> (uno por idioma). El SHN manda uno solo; si
    # mandara más, el primero es el que vale y los demás se ignoran en vez de
    # multiplicar el evento. Queda logueado para que se vea si cambia.
    infos = _hijos(raiz, "info")
    if len(infos) > 1:
        log.info("shn: el boletín %s trae %d <info>, se usa el primero",
                 b.identifier, len(infos))
    if infos:
        info = infos[0]
        b.categoria = _texto_de(info, "category")
        b.evento = _texto_de(info, "event")
        b.urgencia = _texto_de(info, "urgency")
        b.severidad_cap = _texto_de(info, "severity")
        b.certeza = _texto_de(info, "certainty")
        b.titular = _texto_de(info, "headline")
        b.descripcion = _texto_de(info, "description")
        b.instruccion = _texto_de(info, "instruction")
        b.expira = parsear_fecha(_texto_de(info, "expires"))
        b.web = _texto_de(info, "web")
        for area in _hijos(info, "area"):
            b.areas.append(
                AreaCap(
                    descripcion=_texto_de(area, "areaDesc"),
                    polygon_wkt=polygon_a_wkt(_texto_de(area, "polygon")),
                )
            )

    textos = " ".join(t for t in (b.evento, b.titular, b.descripcion) if t)
    if es_centinela_vacio(b.sent, textos):
        b.ciclo = Ciclo.VACIO
    else:
        b.ciclo = clasificar_ciclo(b.msg_type, b.evento, b.titular)
        b.numero_de_boletin = numero_de_boletin(b.titular)

    return b
