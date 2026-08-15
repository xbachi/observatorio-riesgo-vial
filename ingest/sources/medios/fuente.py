"""Fuente Medios: notas de medios locales por RSS.

Pipeline por nota (embudo, de lo barato a lo caro):

    feed -> nota -> filtro de palabras (gratis) -> Haiku (clasifica)
         -> Sonnet (extrae) -> Observacion

Un `DocumentoCrudo` por nota (no por feed): asi el `contenido_hash` del runner
dedupea nota a nota y una corrida repetida no vuelve a pagar LLM.

Los feeds y las listas del filtro viven en `ingest/config/medios.yaml`.
Ver FUENTE.md para el contrato y las decisiones.

Variables de entorno:
- `MEDIOS_MAX_NOTAS`: tope opcional de notas procesadas por corrida (default
  sin limite). Se aplica despues de ordenar todas las notas de todos los feeds
  por fecha de publicacion descendente, asi el recorte se queda con lo mas
  fresco y no con "los primeros feeds del yaml".
- `ANTHROPIC_API_KEY`: si falta, se saltea el paso LLM con un WARNING y la
  corrida termina ok (sin observaciones: no se inventan eventos).
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Iterable
from zoneinfo import ZoneInfo

import feedparser
import httpx
import yaml

from core.db import DIR_INGEST, conexion
from core.geo import cargar_corredores
from core.llm import ClienteLLM, ExtraccionFallida, cargar_prompt
from core.modelos import (
    ExtraidoPor,
    Observacion,
    ResultadoClasificacion,
    ResultadoExtraccion,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import sin_html

from .filtro import pasa_filtro, terminos_de_ruta

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
RUTA_MEDIOS = DIR_INGEST / "config" / "medios.yaml"

TIMEOUT_S = 20.0
REINTENTOS = 1
# Varios feeds (Cloudflare, Arc) contestan 403 al UA de httpx.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

MODELO_CLASIFICACION = "claude-haiku-4-5"
MODELO_EXTRACCION = "claude-sonnet-4-6"
CONFIANZA_MINIMA = 0.6

# La bajada de un RSS es corta; el tope es una red de seguridad por si algun
# feed manda la nota entera.
MAX_CHARS_LLM = 6000
MAX_CHARS_DESCRIPCION = 2000


@lru_cache(maxsize=1)
def cargar_config() -> dict:
    return yaml.safe_load(RUTA_MEDIOS.read_text(encoding="utf-8")) or {}


def medios_activos(corredor: str | None = None) -> list[dict]:
    medios = [m for m in (cargar_config().get("medios") or []) if m.get("activo")]
    if corredor:
        medios = [m for m in medios if corredor in (m.get("corredores") or [])]
    return medios


@lru_cache(maxsize=1)
def terminos_filtro() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(palabras_clave, terminos_de_ruta) para `filtro.pasa_filtro`.

    Los terminos de ruta salen de los alias del yaml mas los derivados de las
    rutas de los corredores activos (RN9 -> rn9 / rn 9 / ruta 9 / ...).
    """
    filtro = cargar_config().get("filtro") or {}
    palabras = tuple(filtro.get("palabras_clave") or [])
    rutas: list[str] = list(filtro.get("alias_rutas") or [])
    for corredor in cargar_corredores():
        if not corredor.activo:
            continue
        for ruta in corredor.rutas:
            for termino in terminos_de_ruta(ruta):
                if termino not in rutas:
                    rutas.append(termino)
    return palabras, tuple(rutas)


def tope_notas() -> int | None:
    crudo = (os.getenv("MEDIOS_MAX_NOTAS") or "").strip()
    if not crudo:
        return None
    try:
        valor = int(crudo)
    except ValueError:
        log.warning("MEDIOS_MAX_NOTAS=%r no es un entero, lo ignoro", crudo)
        return None
    return valor if valor > 0 else None


def bajar_feed(url: str) -> bytes:
    """GET al feed. Reintenta una vez ante timeout, error de red o 5xx."""
    ultimo: Exception | None = None
    cabeceras = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, */*"}
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True, headers=cabeceras) as cli:
                respuesta = cli.get(url)
            if respuesta.status_code >= 500:
                ultimo = RuntimeError(f"HTTP {respuesta.status_code}")
                continue
            respuesta.raise_for_status()
            return respuesta.content
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
        except httpx.HTTPStatusError as exc:  # 4xx: no se reintenta
            raise RuntimeError(f"HTTP {exc.response.status_code}") from exc
    raise RuntimeError(f"sin respuesta tras {REINTENTOS + 1} intentos: {ultimo}")


def _publicado(entrada) -> datetime | None:
    """feedparser entrega struct_time en UTC; se devuelve en hora argentina."""
    for clave in ("published_parsed", "updated_parsed"):
        valor = entrada.get(clave)
        if valor:
            try:
                return datetime(*valor[:6], tzinfo=timezone.utc).astimezone(TZ_ART)
            except (TypeError, ValueError):
                continue
    return None


def _cuerpo(entrada) -> str:
    """Bajada de la nota: summary o el primer bloque de content, sin HTML."""
    partes = [entrada.get("summary")]
    for bloque in entrada.get("content") or []:
        partes.append(bloque.get("value"))
    for parte in partes:
        limpio = sin_html(parte)
        if limpio:
            return limpio
    return ""


class FuenteMedios(FuenteBase):
    """Un `DocumentoCrudo` por nota; 0..N `Observacion` por nota (via LLM)."""

    clave = "medios"

    def __init__(self, dry_run: bool = False):
        # El runner reescribe `llm.dry_run` con el flag real de la corrida y
        # lee `llm.costo_acumulado_usd` para `ingestion_runs.costo_llm_usd`.
        self.llm = ClienteLLM(dry_run=dry_run)
        self._aviso_sin_api_key = False
        self._feeds_rotos: list[str] = []
        self.contadores = {
            "notas": 0,
            "filtradas": 0,
            "clasificadas_positivas": 0,
            "observaciones": 0,
        }

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        medios = medios_activos(corredor)
        if not medios:
            log.warning("medios: no hay feeds activos para corredor=%s", corredor or "todos")
            return

        notas: list[tuple[datetime | None, DocumentoCrudo]] = []
        for medio in medios:
            url_feed = medio.get("url_feed")
            try:
                crudo = bajar_feed(url_feed)
            except Exception as exc:  # un feed roto no tira la corrida
                self._feeds_rotos.append(medio.get("clave") or url_feed)
                log.warning("medios: feed caido %s (%s): %s", medio.get("clave"), url_feed, exc)
                continue

            feed = feedparser.parse(crudo)
            entradas = feed.entries or []
            if not entradas:
                self._feeds_rotos.append(medio.get("clave") or url_feed)
                log.warning(
                    "medios: feed sin items %s (bozo=%s: %s)",
                    medio.get("clave"), getattr(feed, "bozo", 0),
                    getattr(feed, "bozo_exception", ""),
                )
                continue

            for entrada in entradas:
                doc = self._documento(medio, entrada)
                if doc is not None:
                    notas.append((doc.metadatos.get("_publicado"), doc))
            log.info("medios: %s -> %d notas", medio.get("clave"), len(entradas))

        # Mas nuevas primero: si hay tope, se recorta lo viejo, no feeds enteros.
        notas.sort(key=lambda par: par[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        tope = tope_notas()
        if tope is not None and len(notas) > tope:
            log.info("medios: MEDIOS_MAX_NOTAS=%d recorta %d notas", tope, len(notas))
            notas = notas[:tope]

        self.contadores["notas"] = len(notas)
        log.info(
            "medios: %d feeds activos, %d caidos, %d notas a procesar",
            len(medios), len(self._feeds_rotos), len(notas),
        )
        for _, doc in notas:
            doc.metadatos.pop("_publicado", None)
            yield doc

    def _documento(self, medio: dict, entrada) -> DocumentoCrudo | None:
        titulo = sin_html(entrada.get("title"))
        cuerpo = _cuerpo(entrada)
        enlace = (entrada.get("link") or "").strip()
        if not titulo and not cuerpo:
            return None

        publicado = _publicado(entrada)
        return DocumentoCrudo(
            url=enlace or None,
            contenido_texto=f"{titulo}\n\n{cuerpo}".strip(),
            content_type="text/plain",
            id_externo=(entrada.get("id") or enlace or None),
            metadatos={
                "medio": medio.get("clave"),
                "provincia": medio.get("provincia"),
                "publicado": publicado.isoformat() if publicado else None,
                "titulo": titulo,
                "corredores": medio.get("corredores") or [],
                "_publicado": publicado,
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        texto = (doc.contenido_texto or "").strip()
        if not texto:
            return []
        titulo = (doc.metadatos or {}).get("titulo") or ""

        palabras, rutas = terminos_filtro()
        pasa, coincidencias = pasa_filtro(titulo, texto, list(palabras), list(rutas))
        if not pasa:
            return []
        self.contadores["filtradas"] += 1
        log.debug("medios: pasa filtro %s %s", coincidencias, doc.url)

        if not self._llm_disponible():
            return []

        clasificacion = self._clasificar(doc, texto)
        if clasificacion is None:
            return []
        if not clasificacion.es_evento_vial or clasificacion.confianza < CONFIANZA_MINIMA:
            log.debug(
                "medios: descartada por Haiku (%s, %.2f) %s",
                clasificacion.es_evento_vial, clasificacion.confianza, doc.url,
            )
            return []
        self.contadores["clasificadas_positivas"] += 1

        observaciones = self._extraer_con_sonnet(doc, texto, clasificacion)
        self.contadores["observaciones"] += len(observaciones)
        return observaciones

    # -------------------------------------------------------------------- LLM

    def _llm_disponible(self) -> bool:
        if os.getenv("ANTHROPIC_API_KEY"):
            return True
        if not self._aviso_sin_api_key:
            self._aviso_sin_api_key = True
            log.warning(
                "medios: falta ANTHROPIC_API_KEY, salteo clasificacion y extraccion. "
                "Los crudos igual se guardan y se pueden reprocesar con "
                "`cli.py reprocess --raw-document <id>`."
            )
        return False

    def _clasificar(self, doc: DocumentoCrudo, texto: str) -> ResultadoClasificacion | None:
        try:
            resultado, _, _ = self.llm.llamar_json(
                MODELO_CLASIFICACION,
                cargar_prompt("clasificar_nota"),
                self._mensaje(doc, texto),
                ResultadoClasificacion,
                max_tokens=500,
            )
            return resultado
        except ExtraccionFallida as exc:
            log.warning("medios: Haiku no devolvio JSON valido (%s): %s", doc.url, exc.error)
            self._anotar_fallo(doc, MODELO_CLASIFICACION, "clasificar", exc.texto_crudo, exc.error)
        except Exception as exc:  # red, cuota, key invalida: no tira la corrida
            log.warning("medios: falla llamando a Haiku (%s): %s", doc.url, exc)
        return None

    def _extraer_con_sonnet(
        self, doc: DocumentoCrudo, texto: str, clasificacion: ResultadoClasificacion
    ) -> list[Observacion]:
        if self.llm.dry_run:
            titulo = ((doc.metadatos or {}).get("titulo") or "")[:80]
            print(
                f"[dry-run] iría a Sonnet (Haiku {clasificacion.confianza:.2f}): "
                f"{titulo} — {doc.url}"
            )
            return []

        try:
            resultado, _, _ = self.llm.llamar_json(
                MODELO_EXTRACCION,
                cargar_prompt("extraer_evento"),
                self._mensaje(doc, texto),
                ResultadoExtraccion,
            )
        except ExtraccionFallida as exc:
            log.warning("medios: Sonnet no devolvio JSON valido (%s): %s", doc.url, exc.error)
            self._anotar_fallo(doc, MODELO_EXTRACCION, "extraer", exc.texto_crudo, exc.error)
            return []
        except Exception as exc:
            log.warning("medios: falla llamando a Sonnet (%s): %s", doc.url, exc)
            return []

        if resultado is None:
            return []

        descripcion = texto[:MAX_CHARS_DESCRIPCION]
        metadatos = doc.metadatos or {}
        return [
            obs.model_copy(
                update={
                    "descripcion_original": descripcion,
                    "provincia": obs.provincia or metadatos.get("provincia"),
                    "extraido_por": ExtraidoPor.LLM,
                    "modelo_llm": MODELO_EXTRACCION,
                    "confianza_extraccion": (
                        obs.confianza_extraccion
                        if obs.confianza_extraccion is not None
                        else clasificacion.confianza
                    ),
                    "id_externo": doc.url,
                }
            )
            for obs in resultado.observaciones
        ]

    @staticmethod
    def _mensaje(doc: DocumentoCrudo, texto: str) -> str:
        """Texto de la nota con su contexto. La fecha de publicacion es la que
        le permite al modelo resolver "manana" o "el lunes"."""
        metadatos = doc.metadatos or {}
        encabezado = [
            f"Fecha de publicación: {metadatos.get('publicado') or 'desconocida'}",
            f"Medio: {metadatos.get('medio') or '-'} ({metadatos.get('provincia') or '-'})",
            f"URL: {doc.url or '-'}",
        ]
        return "\n".join(encabezado) + "\n\n" + texto[:MAX_CHARS_LLM]

    def _anotar_fallo(
        self, doc: DocumentoCrudo, modelo: str, paso: str, texto_crudo: str, error: str
    ) -> None:
        """Deja el JSON invalido en `extraction_failures`.

        `raw_document_id` va en null a proposito: el runner recien inserta el
        crudo despues de `extraer`, asi que todavia no existe. La URL queda en
        el mensaje de error para poder encontrarlo.
        """
        if self.llm.dry_run:
            return
        try:
            with conexion() as con, con.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO extraction_failures
                        (raw_document_id, source_id, modelo, paso, texto_crudo, error)
                    SELECT NULL, id, %s, %s, %s, %s FROM sources WHERE clave = %s
                    """,
                    (modelo, paso, texto_crudo, f"{doc.url or '-'}: {error}", self.clave),
                )
        except Exception:
            log.exception("medios: no se pudo anotar el fallo de extraccion")

    # ------------------------------------------------------------------ cierre

    def finalizar(self) -> None:
        c = self.contadores
        log.info(
            "medios: %d notas / %d pasan filtro / %d clasificadas positivas / "
            "%d observaciones extraidas / costo USD %.6f%s",
            c["notas"], c["filtradas"], c["clasificadas_positivas"], c["observaciones"],
            self.llm.costo_acumulado_usd,
            f" / feeds caidos: {', '.join(self._feeds_rotos)}" if self._feeds_rotos else "",
        )
