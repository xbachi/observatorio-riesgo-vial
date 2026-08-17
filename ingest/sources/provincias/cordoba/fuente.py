"""Fuente Cordoba: parte de estado de rutas de la Policia Caminera.

Un solo POST (`tipo_busqueda=1&comboRutas=0`) devuelve el parte entero en HTML
latin-1: un panel por ruta con novedad. Ver FUENTE.md para el contrato y las
decisiones.

**Sin LLM a proposito**: el panel es texto corto y estructurado (ESTADO,
MOTIVO, FECHA y un aviso rojo de una linea) con vocabulario cerrado, asi que
las reglas alcanzan y no se gasta ni un token. El aviso rojo se guarda entero
en `descripcion_original`, de modo que si alguna vez hace falta el LLM se puede
correr `cli.py reprocess` sobre el crudo sin volver a pedirle nada al sitio.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx
from selectolax.parser import HTMLParser

from core.geo import normalizar_ruta
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto, sentido_en_texto

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

URL = "https://www.policiacordoba.gov.ar/caminera/estado-de-las-rutas"
# comboRutas=0 = "Todas". Los ids del combo cambian: nunca hardcodear otro.
CUERPO = {"tipo_busqueda": "1", "comboRutas": "0"}
CABECERAS = {
    "User-Agent": "Mozilla/5.0 (observatorio-riesgo-vial)",
    "Content-Type": "application/x-www-form-urlencoded",
}
TIMEOUT_S = 30.0
REINTENTOS = 1

PROVINCIA = "Córdoba"

# --------------------------------------------------------------------------
# Nomenclatura letrada de Cordoba (E-34, E-55, S-271, C-45, A-188...)
# --------------------------------------------------------------------------
#
# Cordoba nombra su red secundaria con letra + numero, y la Caminera lo publica
# con guion y espacios variables ("PROVINCIAL . ALTAS CUMBRES - E-34",
# "PROVINCIAL - E-55"). `red_vial` guarda esas mismas rutas SIN puntuacion:
# `RPE55`, `RPS271`, `RPC45` (las arma `sources/red_vial/carga.ruta_provincial`,
# que hace `RP` + el codigo sin caracteres no alfanumericos). El scraper venia
# devolviendo `RP E-34`, y `core.geo.normalizar_ruta` —cuyo regex exige digitos
# pegados al prefijo— caia a su fallback "sacar espacios y pasar a mayusculas",
# dejando `RPE-34` en `events.ruta`. Ese guion no aparece en NINGUN nombre de
# `red_vial`, asi que el join `e.ruta = r.ruta` no podia funcionar nunca: en la
# provincia hay 29 rutas `RPE*`, 216 `RPS*` y `RPC45` cargadas y ninguna era
# alcanzable desde esta fuente. Por eso se normaliza acá, con la convencion de
# `red_vial`, y no en `core.geo`: el guion es un formato de ESTA fuente.
#
# `ruta0` publica las mismas rutas con un tercer formato (`RP-E55`, `RP-E57`,
# `RP-E64`), asi que hoy tampoco cruza con esta fuente. Queda anotado; el
# arreglo va en ese scraper, no acá.
RUTAS_LETRADAS_ALIAS = {
    # El Camino de las Altas Cumbres. La Caminera lo llama E-34 y `red_vial` lo
    # tiene como `RP34` (12 tramos, 114,5 km, provincia Córdoba, origen
    # `rutas_ra:IDECOR` — o sea que la propia IDE de Córdoba lo numera 34 pelado).
    # Verificado contra la geometria, no contra el nombre: la traza de ese `RP34`
    # pasa a 129 m de El Cóndor/Pampa de Achala, a 186 m del extremo de Cuesta
    # Blanca y a 677 m de Mina Clavero, y es la UNICA ruta de `red_vial` a menos
    # de 800 m en cinco puntos repartidos por todo el corredor. Dentro de Córdoba
    # no hay otra ruta numerada 34, asi que el alias no colapsa dos caminos.
    #
    # Ojo con lo que este alias NO consigue: `RP34` es un nombre que comparten
    # Chaco, La Rioja, Neuquén y Salta, y ningun tramo suyo tiene `km_oficial`
    # (cero de los 1.988 tramos de Córdoba lo tienen), asi que el refuerzo por
    # progresiva sigue vedado y el evento sigue sin caer en un tramo. Lo que
    # cambia es que deja de ser `ruta_desconocida` —una afirmacion falsa, porque
    # el camino SI esta cargado— y pasa a la causa que le corresponde,
    # `ruta_sin_km_oficial`.
    "RPE34": "RP34",
}


def normalizar_ruta_letrada(letra: str, numero: str) -> str:
    """`('E', '34')` -> `'RP34'`; `('E', '55')` -> `'RPE55'`.

    Devuelve el nombre tal cual lo escribe `red_vial` para la red provincial
    letrada: `RP` + letra + numero, sin guion ni espacios. Si esa ruta esta
    cargada bajo otro nombre (ver `RUTAS_LETRADAS_ALIAS`), devuelve ese.
    """
    canonica = f"RP{letra.upper()}{int(numero)}"
    return RUTAS_LETRADAS_ALIAS.get(canonica, canonica)

# Estados sin novedad: el parte los trae igual (13 de 34 paneles el 2026-08-15)
# y no son eventos. Se descartan antes de crear la observacion.
ESTADOS_SIN_NOVEDAD = ("CIRCULACION NORMAL", "CIRCULACIÓN NORMAL", "HABILITADA", "TRANSITABLE")

MOTIVOS = (
    (("NIEBLA", "NEBLINA", "VISIBILIDAD", "HUMO"), TipoEvento.VISIBILIDAD_REDUCIDA),
    (("VIENTO", "RAFAGA", "RÁFAGA"), TipoEvento.VIENTO_FUERTE),
    (("NIEVE", "HIELO", "NEVADA", "ESCARCHA"), TipoEvento.NIEVE_HIELO),
    (("OBRA", "TRABAJO", "REPARACION", "REPARACIÓN"), TipoEvento.OBRA),
    (("ACCIDENTE", "SINIESTRO"), TipoEvento.ACCIDENTE),
    (("MANIFESTACION", "MANIFESTACIÓN", "PIQUETE", "PROTESTA"), TipoEvento.MANIFESTACION_EN_CURSO),
)
MOTIVOS_AGUA = ("LLUVIA", "LLOVIZNA", "AGUA", "PRECIPITACION", "PRECIPITACIÓN", "TORMENTA")
# La lluvia sola no es evento de calzada: hace falta que el texto lo diga.
FRASES_AGUA = ("AGUA SOBRE CALZADA", "AGUA SOBRE LA CALZADA", "ANEGA", "INUNDA")

TIPOS_RIESGO_MEDIO = (
    TipoEvento.ACCIDENTE,
    TipoEvento.NIEVE_HIELO,
    TipoEvento.VISIBILIDAD_REDUCIDA,
    TipoEvento.VIENTO_FUERTE,
    TipoEvento.AGUA_SOBRE_CALZADA,
    TipoEvento.MANIFESTACION_EN_CURSO,
)


class ErrorCordoba(RuntimeError):
    """El parte no llego o no tiene la forma esperada."""


def _decodificar(contenido: bytes, charset_declarado: str | None) -> str:
    """El sitio no declara charset y sirve ISO-8859-1 (ver FUENTE.md).

    Si alguna vez migran a UTF-8 se detecta porque los bytes decodifican como
    UTF-8 con multibyte valido; ahi se usa UTF-8 en vez de latin-1.
    """
    if charset_declarado:
        try:
            return contenido.decode(charset_declarado)
        except (LookupError, UnicodeDecodeError):
            log.warning("charset declarado ilegible (%r), sigo con latin-1", charset_declarado)
    if any(b > 127 for b in contenido):
        try:
            contenido.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            log.info("cordoba: el parte vino en UTF-8 (antes era latin-1)")
            return contenido.decode("utf-8")
    return contenido.decode("latin-1")


def bajar_parte() -> str:
    """POST al parte completo. Reintenta una vez ante 5xx o timeout."""
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as cliente:
                respuesta = cliente.post(URL, data=CUERPO, headers=CABECERAS)
            if 400 <= respuesta.status_code < 500:
                raise ErrorCordoba(f"Policia Caminera respondio {respuesta.status_code}")
            if respuesta.status_code >= 500:
                ultimo = ErrorCordoba(f"Policia Caminera respondio {respuesta.status_code}")
                log.warning("caminera %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            return _decodificar(respuesta.content, respuesta.charset_encoding)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("caminera sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorCordoba(f"No se pudo bajar el parte tras {REINTENTOS + 1} intentos: {ultimo}")


def _texto(nodo) -> str:
    return " ".join(nodo.text().split()) if nodo is not None else ""


def paneles_del_html(html: str) -> list[dict]:
    """Un dict por panel: titulo, estado, motivo, fecha y aviso.

    El HTML esta mal formado (el `<td>` de ESTADO no cierra) y repite `id=`,
    asi que se lee con selectolax y por contenido de la primera celda, nunca
    por posicion ni por id.
    """
    arbol = HTMLParser(html)
    paneles: list[dict] = []
    for panel in arbol.css("div.panel.panel-primary"):
        datos = {"titulo": _texto(panel.css_first("h3.panel-title"))}
        for fila in panel.css("tr"):
            celdas = [_texto(c) for c in fila.css("td")]
            if len(celdas) == 2 and celdas[0].upper() in ("ESTADO", "MOTIVO", "FECHA"):
                datos[celdas[0].lower()] = celdas[1]
        aviso = panel.css_first("td#titulo-box-rojo-abajo")
        if aviso is None:  # el aviso no siempre trae el id
            largos = [_texto(c) for c in panel.css("td") if len(_texto(c)) > 60]
            datos["aviso"] = largos[-1] if largos else ""
        else:
            datos["aviso"] = _texto(aviso)
        if datos["titulo"]:
            paneles.append(datos)
    return paneles


def _fecha_art(valor: str | None, respaldo: datetime) -> datetime:
    """'15/08/2026' -> 15/08/2026 00:00 ART. Si falta o es ilegible, `respaldo`."""
    texto = (valor or "").strip()
    if texto:
        try:
            return datetime.strptime(texto, "%d/%m/%Y").replace(tzinfo=TZ_ART)
        except ValueError:
            log.warning("cordoba: fecha ilegible %r, uso la captura", valor)
    return respaldo


def ruta_del_titulo(titulo: str) -> tuple[str | None, str | None]:
    """'NACIONAL - 36' -> ('RN36', 'nacional'); 'PROVINCIAL - E-55' -> ('RPE55', 'provincial');
    'NACIONAL - A019' -> ('A019', 'nacional') (acceso, sin prefijo `RN`).

    Si el titulo no permite decidir la ruta devuelve (None, None): son paneles
    informativos del combo (observatorio hidro-meteorologico, eventos) que no
    hablan de una ruta concreta y no deben generar observaciones.
    """
    import re

    limpio = " ".join((titulo or "").split())
    if not limpio:
        return None, None
    mayus = limpio.upper()

    # E-55, E-34, S-271: nomenclatura provincial de Cordoba. Se devuelve con la
    # convencion de `red_vial` (`RPE55`), no con el guion de la Caminera: ver
    # `normalizar_ruta_letrada`.
    letra = re.search(r"\b([A-Z])\s*-\s*(\d{1,3})\b", mayus)
    if letra:
        return normalizar_ruta_letrada(letra.group(1), letra.group(2)), "provincial"

    if "NACIONAL" in mayus:
        # A019 / A012: accesos de la red nacional, no llevan numero suelto ni
        # el prefijo "RN" (DNV los numera aparte, ver `mojones_km`: A002..
        # A015). El codigo viejo armaba `f"RNA0{...}"` -> "RNA019", que
        # `normalizar_ruta` no puede descomponer (exige digitos pegados al
        # prefijo) y devolvia intacto: ese nombre no existe en `red_vial`.
        # Se reconstruye el codigo DNV directamente, zero-padded a 3 digitos
        # (asi los guarda `mojones_km`: A002, A003... A015), sin pasar por
        # `normalizar_ruta` porque ya no queda texto libre que parsear.
        # A019 en particular NO esta en `mojones_km` (hueco de red, no de
        # nombre): sigue sin matchear, y esta bien que asi sea.
        acceso = re.search(r"\bA\s*0?(\d{2,3})\b", mayus)
        if acceso:
            return f"A{int(acceso.group(1)):03d}", "nacional"
        numeros = re.findall(r"\b(\d{1,3})\b", mayus)
        if numeros:
            return normalizar_ruta(f"RN{numeros[-1]}"), "nacional"
    if "PROVINCIAL" in mayus:
        numeros = re.findall(r"\b(\d{1,3})\b", mayus)
        if numeros:
            return normalizar_ruta(f"RP{numeros[-1]}"), "provincial"

    return None, None


def tipo_y_causa(estado: str, motivo: str, texto: str) -> TipoEvento:
    """ESTADO + MOTIVO -> tipo de evento (vocabulario cerrado, ver FUENTE.md)."""
    est = estado.upper()
    if "CORTE TOTAL" in est:
        return TipoEvento.CORTE_TOTAL
    if "CORTE PARCIAL" in est:
        return TipoEvento.CORTE_PARCIAL
    if "PRECAUCION" in est or "PRECAUCIÓN" in est:
        mot = motivo.upper()
        for palabras, tipo in MOTIVOS:
            if any(p in mot for p in palabras):
                return tipo
        if any(p in mot for p in MOTIVOS_AGUA):
            completo = f"{texto} {motivo}".upper()
            if any(f in completo for f in FRASES_AGUA):
                return TipoEvento.AGUA_SOBRE_CALZADA
    return TipoEvento.OTRO


def severidad_de(tipo: TipoEvento, texto: str) -> Severidad:
    if tipo == TipoEvento.CORTE_TOTAL or "INTRANSITABLE" in texto.upper():
        return Severidad.ALTA
    if tipo == TipoEvento.CORTE_PARCIAL or tipo in TIPOS_RIESGO_MEDIO:
        return Severidad.MEDIA
    return Severidad.BAJA


class FuenteVialidadCordoba(FuenteBase):
    """Un `DocumentoCrudo` (el parte entero) y una `Observacion` por panel."""

    clave = "vialidad_cordoba"

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        html = bajar_parte()
        try:
            paneles = paneles_del_html(html)
        except Exception:  # el crudo se guarda igual para poder reprocesar
            log.exception("cordoba: no se pudo contar los paneles")
            paneles = []
        con_novedad = sum(
            1 for p in paneles if p.get("estado", "").upper() not in ESTADOS_SIN_NOVEDAD
        )
        log.info("vialidad_cordoba: %d paneles, %d con novedad", len(paneles), con_novedad)
        yield DocumentoCrudo(
            url=URL,
            contenido_texto=html,
            content_type="text/html",
            id_externo="caminera/estado-de-las-rutas",
            metadatos={
                "cantidad_paneles": len(paneles),
                "paneles_con_novedad": con_novedad,
                "capturado_en": datetime.now(TZ_ART).isoformat(),
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        capturado_en = self._capturado_en(doc)
        observaciones: list[Observacion] = []
        for panel in paneles_del_html(doc.contenido_texto):
            obs = self._observacion(panel, capturado_en)
            if obs is not None:
                observaciones.append(obs)
        return observaciones

    @staticmethod
    def _capturado_en(doc: DocumentoCrudo) -> datetime:
        crudo = (doc.metadatos or {}).get("capturado_en")
        if crudo:
            try:
                return datetime.fromisoformat(str(crudo))
            except ValueError:
                log.warning("cordoba: capturado_en ilegible (%r)", crudo)
        return datetime.now(TZ_ART)

    @staticmethod
    def _observacion(panel: dict, capturado_en: datetime) -> Observacion | None:
        estado = (panel.get("estado") or "").strip()
        if estado.upper() in ESTADOS_SIN_NOVEDAD:
            return None
        motivo = (panel.get("motivo") or "").strip()
        aviso = (panel.get("aviso") or "").strip()
        titulo = panel.get("titulo") or ""

        ruta, jurisdiccion = ruta_del_titulo(titulo)
        if ruta is None:
            # Paneles informativos del combo (ej. "PRECIPITACIONES Y VISIBILIDAD -
            # INFORME DEL OBSERVATORIO HIDRO-METEOROLOGICO"): no son un hecho vial
            # sobre una ruta concreta. No inventamos un evento con el titulo como ruta.
            log.info("vialidad_cordoba: panel sin ruta identificable, se saltea: %s", titulo[:60])
            return None

        tipo = tipo_y_causa(estado, motivo, aviso)
        km_desde, km_hasta = kms_en_texto(aviso)
        partes = [p for p in (estado, motivo, aviso) if p]

        return Observacion(
            tipo=tipo,
            descripcion_original=" — ".join(partes) or titulo,
            ruta=ruta,
            jurisdiccion=jurisdiccion,
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido_en_texto(aviso),
            localidad=None,
            provincia=PROVINCIA,
            causa=motivo or None,
            # La fila FECHA del parte es la fecha de PUBLICACION del parte (y
            # solo a nivel dia, sin hora): no dice cuando empezo el corte. Va a
            # `publicado_en`; `ocurrido_desde` queda en None porque el parte no
            # lo informa y no se infiere. `vigencia_desde` se mantiene por
            # compatibilidad con el dashboard (deprecado, ver migracion 022).
            vigencia_desde=_fecha_art(panel.get("fecha"), capturado_en),
            # El parte no dice hasta cuando: lo cierra `marcar_vencidos`.
            vigencia_hasta=None,
            publicado_en=_fecha_art(panel.get("fecha"), capturado_en),
            naturaleza_ventana=NaturalezaVentana.DESCONOCIDA,
            severidad=severidad_de(tipo, aviso),
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=0.85,
            id_externo=titulo or None,
            # El parte no publica coordenadas y no se geocodifica.
            lat=None,
            lon=None,
        )
