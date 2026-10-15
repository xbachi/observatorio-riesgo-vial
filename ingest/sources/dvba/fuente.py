"""Fuente DVBA: Direccion de Vialidad de la Provincia de Buenos Aires.

Es el **emisor oficial** de las restricciones a la circulacion de cargas que
FADEEAC republica (ver `sources/fadeeac/`). Su valor es doble:

1. Publica con fecha de publicacion propia, asi que permite medir la
   anticipacion real (`primera_vez_visto < vigencia_desde`).
2. Cuando coincide con FADEEAC el evento queda en **0.70**, la base de la fuente
   oficial. Antes subia a 0.85 ("dos fuentes independientes"): era falso, porque
   FADEEAC republica y no observa. Desde la migracion 067 `fadeeac` tiene
   `linaje_raiz = 'dvba'` y `core/dedup.confianza_de_filas` cuenta un solo
   testigo. El punto 1 no cambia y es el que justifica la fuente.

## Que se ingiere
La DVBA no publica parte de transitabilidad (por eso la fuente historica
`vialidad_buenos_aires` sigue desactivada, ver 012_fuentes_provinciales.sql).
Lo que si publica es un **listado de noticias**, y ahi aparecen las
restricciones por feriado. Esta fuente recorre ese listado, se queda con las
noticias cuyo titulo o bajada hablen de restriccion / transito pesado /
circulacion de camiones, y extrae el detalle con reglas + Sonnet.

**No se recorren ids a lo bruto**: solo los ids que salen del indice, y con un
tope configurable (`DVBA_MAX_NOTICIAS`). Los ids son secuenciales, pero pedir
rangos seria descargar cientos de noticias irrelevantes.

## HTML en latin-1
El sitio declara `charset=iso-8859-1` y lo cumple. Se decodifica explicito con
el mismo criterio que `provincias/cordoba/fuente.py`, que ademas detecta una
migracion futura a UTF-8.

Ver FUENTE.md para el contrato, el presupuesto y las decisiones.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx
from selectolax.parser import HTMLParser

from core.db import conexion
from core.geo import normalizar_ruta
from core.llm import (
    ClienteLLM,
    ExtraccionFallida,
    LimiteSuscripcion,
    cargar_prompt,
    llm_disponible,
    motivo_llm_no_disponible,
)
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    ResultadoExtraccion,
    Sentido,
    Severidad,
    TipoEvento,
)
from core.restricciones import restriccion_explicita
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

BASE = "https://www.vialidad.gba.gob.ar"
# La portada (`noticiadvba.php`) solo trae 5 noticias; este listado trae 20 con
# fecha, titulo y bajada. El historial completo (`p=noticiasAnterioresdvba`) son
# 3 MB y ~2.200 noticias: no se usa.
URL_INDICE = f"{BASE}/indexprincipal.php?p=masnoticiasdvba"
URL_DETALLE = f"{BASE}/noticiadvba.php?pagina=link_noticia&id_noticia={{}}"

TIMEOUT_S = 30.0
REINTENTOS = 1
CABECERAS = {"User-Agent": "Mozilla/5.0 (observatorio-riesgo-vial)"}

PROVINCIA = "Buenos Aires"
JURISDICCION = "provincial"
CONFIANZA = 0.75

MODELO_EXTRACCION = "claude-sonnet-4-6"
# Una noticia de restriccion produce hasta ~18 observaciones (6 rutas x 3
# ventanas). Con los 4000 del default el JSON se truncaba y caia en
# `extraction_failures`.
MAX_TOKENS_LLM = 8000

# Presupuesto de LLM por corrida, en dolares (mismo patron que
# `VN_PRESUPUESTO_LLM_USD` en vialidad_nacional). Justificacion del default en
# FUENTE.md: ~US$0,13 por noticia de restriccion con claude-sonnet-4-6, y la
# DVBA publica como mucho una o dos por feriado.
PRESUPUESTO_LLM_USD_DEFAULT = 0.30
VAR_PRESUPUESTO = "DVBA_PRESUPUESTO_LLM_USD"

# Tope de noticias a descargar por corrida, YA filtradas por palabra clave.
VAR_MAX_NOTICIAS = "DVBA_MAX_NOTICIAS"
MAX_NOTICIAS_DEFAULT = 8

# Palabras (normalizadas sin tildes) que marcan una noticia de restriccion.
PALABRAS_RESTRICCION = (
    "restriccion",
    "restringe",
    "restringir",
    "restringira",
    "transito pesado",
    "trafico pesado",
    "circulacion de camiones",
    "circulacion de vehiculos de carga",
    "camiones",
)

_RE_ID = re.compile(r"id_noticia=(\d+)")
_RE_FECHA = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")


class ErrorDvba(RuntimeError):
    """El sitio no respondio o el indice no tiene la forma esperada."""


# --------------------------------------------------------------------------
# Texto / HTTP
# --------------------------------------------------------------------------


def sin_acentos(texto: str | None) -> str:
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(plano.split()).lower()


def _decodificar(contenido: bytes, charset_declarado: str | None) -> str:
    """El sitio sirve ISO-8859-1 y lo declara. Si algun dia migra a UTF-8 se
    detecta porque los bytes decodifican como UTF-8 con multibyte valido."""
    if charset_declarado:
        try:
            return contenido.decode(charset_declarado)
        except (LookupError, UnicodeDecodeError):
            log.warning("dvba: charset declarado ilegible (%r), sigo con latin-1", charset_declarado)
    if any(b > 127 for b in contenido):
        try:
            contenido.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            log.info("dvba: la pagina vino en UTF-8 (antes era latin-1)")
            return contenido.decode("utf-8")
    return contenido.decode("latin-1")


def bajar(url: str) -> str:
    """GET decodificado. Reintenta una vez ante 5xx o timeout."""
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True, headers=CABECERAS) as c:
                respuesta = c.get(url)
            if 400 <= respuesta.status_code < 500:
                raise ErrorDvba(f"DVBA respondio {respuesta.status_code} en {url}")
            if respuesta.status_code >= 500:
                ultimo = ErrorDvba(f"DVBA respondio {respuesta.status_code}")
                log.warning("dvba %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            return _decodificar(respuesta.content, respuesta.charset_encoding)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("dvba sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorDvba(f"No se pudo bajar {url} tras {REINTENTOS + 1} intentos: {ultimo}")


def presupuesto_llm_usd() -> float:
    """Presupuesto de LLM de la corrida, en dolares (env o default)."""
    crudo = (os.getenv(VAR_PRESUPUESTO) or "").strip()
    if not crudo:
        return PRESUPUESTO_LLM_USD_DEFAULT
    try:
        valor = float(crudo)
    except ValueError:
        log.warning(
            "%s=%r no es un numero, uso el default US$%.2f",
            VAR_PRESUPUESTO, crudo, PRESUPUESTO_LLM_USD_DEFAULT,
        )
        return PRESUPUESTO_LLM_USD_DEFAULT
    if valor < 0:
        log.warning("%s es negativo, lo trato como 0 (sin LLM)", VAR_PRESUPUESTO)
        return 0.0
    return valor


def max_noticias() -> int:
    crudo = (os.getenv(VAR_MAX_NOTICIAS) or "").strip()
    if not crudo:
        return MAX_NOTICIAS_DEFAULT
    try:
        return max(0, int(crudo))
    except ValueError:
        log.warning("%s=%r no es un entero, uso el default %d", VAR_MAX_NOTICIAS, crudo, MAX_NOTICIAS_DEFAULT)
        return MAX_NOTICIAS_DEFAULT


# --------------------------------------------------------------------------
# Indice
# --------------------------------------------------------------------------


@dataclass
class _Noticia:
    id_noticia: str
    fecha: str
    titulo: str
    bajada: str

    @property
    def url(self) -> str:
        return URL_DETALLE.format(self.id_noticia)


def es_de_restriccion(titulo: str, bajada: str) -> bool:
    plano = sin_acentos(f"{titulo} {bajada}")
    return any(palabra in plano for palabra in PALABRAS_RESTRICCION)


def noticias_del_indice(html: str) -> list[_Noticia]:
    """Items del listado: id, fecha, titulo y bajada."""
    arbol = HTMLParser(html)
    noticias: list[_Noticia] = []
    vistos: set[str] = set()
    for item in arbol.css("li.views-row"):
        enlace = item.css_first("a[href*='id_noticia=']")
        if enlace is None:
            continue
        m = _RE_ID.search(enlace.attributes.get("href") or "")
        if not m or m.group(1) in vistos:
            continue
        vistos.add(m.group(1))
        titulo_nodo = item.css_first("h4")
        fecha_nodo = item.css_first("span.date-display-single")
        titulo = " ".join((titulo_nodo or enlace).text().split())
        fecha = " ".join(fecha_nodo.text().split()) if fecha_nodo is not None else ""
        texto = " ".join(item.text().split())
        bajada = texto.replace(fecha, "", 1).replace(titulo, "", 1).strip()
        noticias.append(
            _Noticia(id_noticia=m.group(1), fecha=fecha, titulo=titulo, bajada=bajada)
        )
    if not noticias:
        raise ErrorDvba(
            "El indice de noticias no trajo ningun item (`li.views-row` con id_noticia): "
            "el sitio cambio de estructura."
        )
    return noticias


def cuerpo_de_detalle(html: str) -> str:
    """Texto del cuerpo de la noticia.

    El detalle repite navegacion y pie; el cuerpo es el `.field-item` **mas
    largo** de la pagina (el 2026-08-15, en la noticia 2557: 221 / 56 / 3.694
    caracteres). Si el sitio dejara de usar esa clase, se cae al `.col-md-8`.
    """
    arbol = HTMLParser(html)
    candidatos = [" ".join(n.text().split()) for n in arbol.css(".field-item")]
    candidatos += [" ".join(n.text().split()) for n in arbol.css(".col-md-8")]
    candidatos = [c for c in candidatos if c]
    if not candidatos:
        return ""
    return max(candidatos, key=len)


def _completar_restriccion(datos: dict, texto: str) -> None:
    """Rellena `restriccion_*` con `core.restricciones` solo si el LLM los
    dejo vacios; nunca pisa lo que Sonnet si extrajo. Red de resguardo
    determinista para el caso medido: el modelo a veces lee "peso maximo 45 t"
    en la noticia y no lo copia a `restriccion_tonelaje_max_kg` (migracion 069).
    """
    if (
        datos.get("restriccion_tonelaje_max_kg") is not None
        and datos.get("restriccion_cadenas") is not None
        and datos.get("restriccion_clase_vehiculo") is not None
    ):
        return
    extraida = restriccion_explicita(texto)
    if extraida is None:
        return
    if datos.get("restriccion_tonelaje_max_kg") is None and extraida.tonelaje_max_kg is not None:
        log.debug(
            "dvba: restriccion_tonelaje_max_kg=%s por regex (%s)",
            extraida.tonelaje_max_kg, extraida.evidencia,
        )
        datos["restriccion_tonelaje_max_kg"] = extraida.tonelaje_max_kg
    if datos.get("restriccion_cadenas") is None and extraida.cadenas_obligatorias is not None:
        log.debug("dvba: restriccion_cadenas=True por regex (%s)", extraida.evidencia)
        datos["restriccion_cadenas"] = extraida.cadenas_obligatorias
    if datos.get("restriccion_clase_vehiculo") is None and extraida.clase_vehiculo is not None:
        log.debug(
            "dvba: restriccion_clase_vehiculo=%s por regex (%s)",
            extraida.clase_vehiculo, extraida.evidencia,
        )
        datos["restriccion_clase_vehiculo"] = extraida.clase_vehiculo


def _fecha_publicacion(texto: str) -> datetime | None:
    m = _RE_FECHA.search(texto or "")
    if not m:
        return None
    dia, mes, anio = (int(g) for g in m.groups())
    try:
        return datetime(anio, mes, dia, tzinfo=TZ_ART)
    except ValueError:
        log.warning("dvba: fecha de publicacion imposible %r", texto)
        return None


# --------------------------------------------------------------------------
# Fuente
# --------------------------------------------------------------------------


class FuenteDvba(FuenteBase):
    """Un `DocumentoCrudo` por noticia de restriccion; las observaciones las
    arma Sonnet sobre el cuerpo, con presupuesto en dolares."""

    clave = "dvba"
    itera_corredores = False  # el listado es provincial, no depende del corredor

    def __init__(self, dry_run: bool = False):
        # El runner reescribe `llm.dry_run` con el flag real de la corrida y lee
        # `llm.costo_acumulado_usd` para `ingestion_runs.costo_llm_usd`.
        self.llm = ClienteLLM(dry_run=dry_run)
        self._resumenes: list[str] = []
        self._sin_presupuesto = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        noticias = noticias_del_indice(bajar(URL_INDICE))
        candidatas = [n for n in noticias if es_de_restriccion(n.titulo, n.bajada)]
        tope = max_noticias()
        seleccionadas = candidatas[:tope]
        log.info(
            "dvba: %d noticias en el indice, %d de restriccion, %d descargadas (tope %d)",
            len(noticias), len(candidatas), len(seleccionadas), tope,
        )
        if len(candidatas) > tope:
            log.warning(
                "dvba: %d noticias de restriccion superan el tope %s=%d; quedan afuera %s",
                len(candidatas), VAR_MAX_NOTICIAS, tope,
                [n.id_noticia for n in candidatas[tope:]],
            )
        self._resumenes.append(
            f"{len(noticias)} noticias en el indice, {len(candidatas)} de restriccion, "
            f"{len(seleccionadas)} descargadas"
        )

        for noticia in seleccionadas:
            cuerpo = cuerpo_de_detalle(bajar(noticia.url))
            texto = "\n\n".join(
                p for p in (
                    f"Fecha de publicación: {noticia.fecha}",
                    f"Título: {noticia.titulo}",
                    noticia.bajada,
                    cuerpo,
                ) if p
            )
            yield DocumentoCrudo(
                url=noticia.url,
                contenido_texto=texto,
                content_type="text/html",
                id_externo=noticia.id_noticia,
                metadatos={
                    "id_noticia": noticia.id_noticia,
                    "fecha_publicacion": noticia.fecha,
                    "titulo": noticia.titulo,
                },
            )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        texto = doc.contenido_texto or ""
        if not texto.strip():
            return []
        id_noticia = (doc.metadatos or {}).get("id_noticia") or ""
        titulo = (doc.metadatos or {}).get("titulo") or ""
        publicacion = _fecha_publicacion((doc.metadatos or {}).get("fecha_publicacion") or "")

        if not llm_disponible():
            motivo = motivo_llm_no_disponible()
            log.warning(
                "dvba: LLM no disponible (%s), no se extrae la noticia %s. El crudo queda "
                "guardado: se puede correr `cli.py reprocess` cuando haya LLM.",
                motivo, id_noticia,
            )
            self._resumenes.append(f"noticia {id_noticia}: LLM {motivo}, 0 observaciones")
            return []

        presupuesto = presupuesto_llm_usd()
        if self.llm.costo_acumulado_usd >= presupuesto:
            self._sin_presupuesto += 1
            log.warning(
                "dvba: presupuesto LLM agotado (US$%.4f de US$%.4f); la noticia %s queda "
                "sin extraer. El crudo se guarda igual para reprocesar.",
                self.llm.costo_acumulado_usd, presupuesto, id_noticia,
            )
            return []

        extraidas = self._extraer_con_llm(texto, doc)
        observaciones = [
            o for cruda in extraidas
            if (o := self._normalizar(cruda, id_noticia, titulo, publicacion, texto)) is not None
        ]
        futuras = sum(
            1 for o in observaciones
            if o.ocurrido_desde and publicacion and o.ocurrido_desde > publicacion
        )
        resumen = (
            f"noticia {id_noticia} ({publicacion.date() if publicacion else '?'}): "
            f"{len(observaciones)} observaciones, {futuras} posteriores a la publicacion"
        )
        log.info("dvba: %s", resumen)
        self._resumenes.append(resumen)
        return observaciones

    def nota(self) -> str | None:
        partes = list(self._resumenes)
        if self._sin_presupuesto:
            partes.append(
                f"PRESUPUESTO AGOTADO: {self._sin_presupuesto} noticias sin extraer "
                f"(los crudos quedaron guardados)"
            )
        if self.llm.costo_acumulado_usd:
            partes.append(
                f"LLM US${self.llm.costo_acumulado_usd:.4f} de US${presupuesto_llm_usd():.2f}"
            )
        return " | ".join(partes) if partes else None

    def _extraer_con_llm(self, texto: str, doc: DocumentoCrudo) -> list[Observacion]:
        try:
            resultado, _, _ = self.llm.llamar_json(
                MODELO_EXTRACCION,
                cargar_prompt("extraer_restriccion"),
                texto,
                ResultadoExtraccion,
                max_tokens=MAX_TOKENS_LLM,
            )
        except ExtraccionFallida as exc:
            log.warning("dvba: el LLM no devolvio JSON valido: %s", exc.error)
            self._anotar_fallo(doc, MODELO_EXTRACCION, "extraer", exc.texto_crudo, exc.error)
            return []
        except LimiteSuscripcion:
            # Tope de uso de la suscripción: no es un fallo de ESTE documento.
            # Sube al runner (DLQ + corrida `parcial`, RATE_LIMIT) y la próxima
            # corrida del scheduler lo reintenta. Ver `core/llm_suscripcion.py`.
            raise
        except Exception as exc:  # red, cuota, key invalida: no tira la corrida
            log.warning("dvba: fallo la llamada al LLM (%s), la noticia queda sin observaciones", exc)
            return []
        if resultado is None:  # dry-run: no se llama a Sonnet
            return []
        return resultado.observaciones

    def _anotar_fallo(
        self, doc: DocumentoCrudo, modelo: str, paso: str, texto_crudo: str, error: str
    ) -> None:
        """Deja el JSON invalido en `extraction_failures` (regla de CLAUDE.md).

        Sin esto la llamada a Sonnet se pagaba, el parte se perdia y la corrida
        cerraba en `ok` sin dejar rastro: la unica huella era un `log.warning`
        que nadie mira. Mismo patron que `sources/medios/fuente.py`.

        `raw_document_id` va en null porque `extraer(doc)` no recibe el id del
        crudo. El id de la noticia y la URL quedan en el mensaje de error para
        poder encontrarlo.

        OJO, el motivo cambio: hasta la migracion 079 el crudo no existia todavia
        acá; desde entonces si, asi que la columna se podria llenar pasandole el
        id a `extraer`. Pendiente, no imposibilidad.

        Nunca tira la corrida: si no se puede anotar, se loguea y se sigue.
        """
        if self.llm.dry_run:
            return
        referencia = (doc.metadatos or {}).get("id_noticia") or doc.url or "-"
        try:
            with conexion() as con, con.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO extraction_failures
                        (raw_document_id, source_id, modelo, paso, texto_crudo, error)
                    SELECT NULL, id, %s, %s, %s, %s FROM sources WHERE clave = %s
                    """,
                    (modelo, paso, texto_crudo, f"noticia {referencia}: {error}", self.clave),
                )
        except Exception:
            log.exception("dvba: no se pudo anotar el fallo de extraccion")

    def _normalizar(
        self,
        cruda: Observacion,
        id_noticia: str,
        titulo: str,
        publicacion: datetime | None,
        texto: str = "",
    ) -> Observacion | None:
        """Ajusta lo que devolvio el LLM sin agregarle informacion.

        Lo unico que se fuerza es lo que ya sabemos por la fuente (es la DVBA:
        provincia Buenos Aires, jurisdiccion provincial) y el tipo, que este
        prompt fija en `restriccion_vehicular`. La excepcion es `restriccion_*`
        (migracion 069): el LLM a veces deja el tonelaje en null aunque la
        noticia lo diga en texto, y ahi `core.restricciones` completa lo que
        el LLM dejo vacio (nunca pisa lo que si trajo, ver `_completar_restriccion`).

        `texto` tiene default `""` (en vez de ser obligatorio) para no romper
        a quien ya llamaba `_normalizar` con la firma vieja: sin el cuerpo de
        la noticia, `_completar_restriccion` simplemente no encuentra nada
        para rellenar y no hace nada (`restriccion_explicita("")` es `None`).
        """
        if cruda.tipo != TipoEvento.RESTRICCION_VEHICULAR:
            log.warning(
                "dvba: el LLM devolvio tipo %r en la noticia %s, la ingiero igual",
                str(cruda.tipo), id_noticia,
            )
        ruta = normalizar_ruta(cruda.ruta)
        # Eje canonico primero, espejo deprecado despues. El dia que se retire
        # `vigencia_*` del prompt esto sigue funcionando; leer `vigencia_desde`
        # a secas dejaba `id_externo` en "id|ruta|None" para TODAS las
        # observaciones de la noticia y las colapsaba en una sola (el mismo bug
        # de "eventos Frankenstein" que ya se corrigio en `medios`).
        inicio = cruda.ocurrido_desde or cruda.vigencia_desde
        datos = cruda.model_dump()
        datos.update(
            ruta=ruta,
            jurisdiccion=cruda.jurisdiccion or JURISDICCION,
            provincia=cruda.provincia or PROVINCIA,
            severidad=cruda.severidad or Severidad.MEDIA,
            sentido=cruda.sentido or Sentido.DESCONOCIDO,
            extraido_por=ExtraidoPor.LLM,
            modelo_llm=MODELO_EXTRACCION,
            confianza_extraccion=CONFIANZA,
            id_externo=f"{id_noticia}|{ruta}|{inicio}",
            # Ejes temporales de 022_ejes_temporales.sql. El prompt devuelve la
            # ventana en `vigencia_*` (misma convencion que extraer_evento.md);
            # aca se copia a `ocurrido_*`, que es el eje canonico. `vigencia_*`
            # se conserva solo por compatibilidad con el dashboard.
            ocurrido_desde=inicio,
            ocurrido_hasta=cruda.ocurrido_hasta or cruda.vigencia_hasta,
            # Fecha del comunicado de la DVBA: con esto se mide la anticipacion
            # real (cuantos dias antes del feriado se anuncio la restriccion).
            publicado_en=publicacion,
            # Ventana fijada de antemano por el organismo: `anunciada`, no
            # `pronosticada` (no depende del clima) ni `observada`.
            naturaleza_ventana=NaturalezaVentana.ANUNCIADA,
            # La noticia no da coordenadas; la geometria la deriva el dedup de
            # `mojones_km` cuando hay ruta + km.
            lat=None,
            lon=None,
        )
        if not datos.get("descripcion_original"):
            datos["descripcion_original"] = titulo or f"DVBA noticia {id_noticia}"
        if publicacion is not None and not datos.get("causa"):
            datos["causa"] = titulo or None
        _completar_restriccion(datos, texto)
        try:
            return Observacion(**datos)
        except Exception as exc:
            log.warning("dvba: observacion invalida en la noticia %s: %s", id_noticia, exc)
            return None
