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
- `MEDIOS_TOPE_CLASIFICACION_DRY_RUN`: tope de llamadas a Haiku en `--dry-run`
  (default 20; 0 = sin tope). `--dry-run` no llama a Sonnet pero SI a Haiku (es
  lo que decide si vale la pena seguir) y no deja fila en `ingestion_runs`, asi
  que ese gasto no queda registrado en ningun lado. Con 51 feeds una corrida
  que se supone gratuita puede pasar del centenar de clasificaciones: el tope
  la vuelve barata y previsible. En corrida real no se aplica.
- `LLM_MOTOR` (default `suscripcion`, ver `core/llm.py`): si el motor no está
  disponible (sin la CLI `claude` en el PATH, o `LLM_MOTOR=api` sin
  `ANTHROPIC_API_KEY`) se saltea el paso LLM con un WARNING y la corrida
  termina ok (sin observaciones: no se inventan eventos).
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Iterable
from zoneinfo import ZoneInfo

import feedparser
import httpx
import yaml

from core.db import DIR_INGEST, conexion
from core.geo import cargar_corredores, normalizar_ruta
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
    Observacion,
    ResultadoClasificacion,
    ResultadoExtraccion,
)
from core.calidad import BalanceDescarga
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

# Tope de clasificaciones (Haiku) por corrida en dry-run. Ver el docstring.
TOPE_CLASIFICACION_DRY_RUN = 20

MODELO_CLASIFICACION = "claude-haiku-4-5"
MODELO_EXTRACCION = "claude-sonnet-4-6"
CONFIANZA_MINIMA = 0.6

# La bajada de un RSS es corta; el tope es una red de seguridad por si algun
# feed manda la nota entera.
MAX_CHARS_LLM = 6000
MAX_CHARS_DESCRIPCION = 2000

# Bloques de "notas relacionadas" incrustados en el cuerpo del item RSS. En el
# HTML son un parrafo aparte (`<p><i><b>+ MIRÁ MÁS: </b></i><a href=...>titular
# ajeno</a></p>`), pero `sin_html` lo aplana y el titular de OTRA nota queda
# pegado al cuerpo, con su propia ruta adentro. Ver `recortar_teasers`.
# Se exigen los dos puntos: es lo que separa el marcador de la prosa normal.
_RE_TEASER = re.compile(r"(?:\+\s*)?mir[aá]\s+m[aá]s\s*:", re.IGNORECASE)
# El mismo marcador, pero sobre el HTML sin aplanar: ahi el teaser es un <p>
# entero y se puede borrar exacto. Ver `sin_parrafos_teaser`.
_RE_P_TEASER = re.compile(
    r"<p\b[^>]*>(?:(?!</p>)[\s\S])*?(?:\+\s*)?mir[aá]\s+m[aá]s\s*:"
    r"(?:(?!</p>)[\s\S])*</p>",
    re.IGNORECASE,
)
# Cuantas palabras se descartan despues del marcador. El titular ajeno no
# termina en punto ni deja ninguna otra marca, asi que el corte es por ventana.
# Medido sobre los 65 documentos del corpus que traen teaser: los titulares
# emparejados con un titulo conocido miden entre 13 y 20 palabras, y el
# veredicto del filtro es el mismo para cualquier ventana entre 10 y 30 (un
# solo cambio, el falso positivo de la doc 318). 25 deja margen sin costo.
PALABRAS_TEASER = 25


@lru_cache(maxsize=1)
def cargar_config() -> dict:
    return yaml.safe_load(RUTA_MEDIOS.read_text(encoding="utf-8")) or {}


def medios_activos(corredor: str | None = None) -> list[dict]:
    medios = [m for m in (cargar_config().get("medios") or []) if m.get("activo")]
    if corredor:
        medios = [m for m in medios if corredor in (m.get("corredores") or [])]
    return medios


def cobertura_por_provincia(solo_activos: bool = True) -> dict[str, list[str]]:
    """{provincia: [claves de medios]} para medir cobertura jurisdiccional.

    El MVP se propone cubrir las 24 jurisdicciones; esto es lo que dice cuales
    quedaron sin ningun feed. Los medios sin `provincia` caen en "sin provincia".
    """
    medios = medios_activos() if solo_activos else (cargar_config().get("medios") or [])
    cobertura: dict[str, list[str]] = {}
    for medio in medios:
        provincia = (medio.get("provincia") or "").strip() or "sin provincia"
        cobertura.setdefault(provincia, []).append(medio.get("clave") or "?")
    return cobertura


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


def _entero_de_entorno(variable: str, defecto: int | None) -> int | None:
    crudo = (os.getenv(variable) or "").strip()
    if not crudo:
        return defecto
    try:
        valor = int(crudo)
    except ValueError:
        log.warning("%s=%r no es un entero, lo ignoro", variable, crudo)
        return defecto
    return valor if valor > 0 else None


def tope_notas() -> int | None:
    return _entero_de_entorno("MEDIOS_MAX_NOTAS", None)


def tope_clasificacion_dry_run() -> int | None:
    return _entero_de_entorno(
        "MEDIOS_TOPE_CLASIFICACION_DRY_RUN", TOPE_CLASIFICACION_DRY_RUN
    )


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


def _publicado_de_metadatos(metadatos: dict) -> datetime | None:
    """Fecha de publicacion de la nota (la que `_documento` guardo en ISO)."""
    crudo = (metadatos or {}).get("publicado")
    if not crudo:
        return None
    try:
        return datetime.fromisoformat(str(crudo))
    except ValueError:
        log.debug("medios: fecha de publicacion no parseable: %r", crudo)
        return None


def recortar_teasers(texto: str | None) -> str:
    """Saca del cuerpo los titulares de "notas relacionadas".

    El filtro barato pide una palabra de hecho vial Y un termino de ruta, y no
    le importa de que parte del texto salio cada uno. Un teaser aporta el
    termino de ruta de OTRA nota: `medios` clasificaba (y pagaba) un atropello
    urbano en "Chacabuco e Illia" porque el cuerpo traia pegado
    "+MIRÁ MÁS: Tragedia en la autovía 19". Es el unico falso positivo
    estructural que sobrevive al filtro de rutas (doc 318 del corpus).

    Solo se usa para decidir si la nota entra: el texto que va al LLM sigue
    siendo el original, porque el corte es por ventana de palabras y puede
    llevarse alguna del cuerpo. Perder una palabra en el filtro no cuesta nada
    (el veredicto no cambio en ninguna nota del corpus); perderla en la
    extraccion podria costar un km o un horario.
    """
    if not texto:
        return ""
    partes: list[str] = []
    pos = 0
    for m in _RE_TEASER.finditer(texto):
        if m.start() < pos:  # marcador caido dentro de la ventana anterior
            continue
        partes.append(texto[pos:m.start()])
        fin = m.end()
        for cuantas, palabra in enumerate(re.finditer(r"\S+", texto[m.end():]), start=1):
            fin = m.end() + palabra.end()
            if cuantas >= PALABRAS_TEASER:
                break
        pos = fin
    if not partes:
        return texto
    partes.append(texto[pos:])
    return " ".join(p.strip() for p in partes if p.strip())


def _ejes_temporales(obs: Observacion, publicado: datetime | None) -> dict:
    """Completa los tres ejes de la migracion 022 desde el lado de la fuente.

    El prompt de extraccion todavia puede devolver solo los campos deprecados
    `vigencia_*`; sin esto, `ocurrido_*` y `publicado_en` quedan en NULL y
    `medios` -la unica fuente con un tipo dedicado a hechos futuros- aporta cero
    a la metrica de anticipacion. El mapeo es el mismo que fijo la migracion
    para esta fuente: `vigencia_* -> ocurrido_*` con `naturaleza_ventana`
    'desconocida' (el texto habla del hecho pero no dice que clase de ventana
    es), mas `publicado_en` tomado del `pubDate` del RSS, que la fuente conoce
    y el modelo no tiene por que adivinar.

    Es tolerante a que el esquema todavia no tenga los campos nuevos: se lee con
    `getattr(..., None)`. Lo que ya venga del modelo no se pisa, con una
    excepcion deliberada: `publicado_en` (ver abajo).
    """
    ejes: dict = {}
    if getattr(obs, "ocurrido_desde", None) is None and obs.vigencia_desde is not None:
        ejes["ocurrido_desde"] = obs.vigencia_desde
    if getattr(obs, "ocurrido_hasta", None) is None and obs.vigencia_hasta is not None:
        ejes["ocurrido_hasta"] = obs.vigencia_hasta
    # `publicado_en` NO respeta lo que dijo el modelo: lo PISA. El `pubDate`
    # del RSS es dato duro de la fuente; lo del LLM es una conjetura sacada del
    # cuerpo de la nota, y es justo el campo con el que se mide la anticipacion
    # (`primera_vez_visto < ocurrido_desde`). Solo se deja lo del modelo cuando
    # el feed no trajo fecha.
    if publicado is not None:
        ejes["publicado_en"] = publicado
    # `naturaleza_ventana` no se toca: si el prompt no la informa, el default
    # del modelo ya es 'desconocida', que es lo que corresponde a esta fuente.
    return {k: v for k, v in ejes.items() if hasattr(obs, k)}


def _id_externo_del_hecho(url: str | None, obs: Observacion) -> str | None:
    """`id_externo` que identifica EL HECHO, no el documento.

    `core.dedup._evento_por_id_externo` fusiona toda observacion de la misma
    fuente que comparta `id_externo` y `tipo`, y lo hace ANTES de mirar ruta y
    km. Con la URL de la nota como `id_externo` (lo que hacia esta fuente), una
    nota que cuenta un corte en la RN9 y otro en la RN33 terminaba en un unico
    evento "RN9 del km 20 al 380". Reproducido y verificado.

    Por eso la llave lleva, ademas de la URL, los campos que distinguen un hecho
    de otro dentro de la misma nota. La ruta va normalizada para que "Ruta 9" y
    "RN9" den la misma llave y una nota corregida siga fusionando con su version
    anterior. Si el hecho no trae ninguno de esos campos, la llave queda en la
    URL sola: no hay con que separarlos y fusionarlos es lo correcto.
    """
    if not url:
        return None
    partes = [
        normalizar_ruta(obs.ruta) or "",
        "" if obs.km_desde is None else f"{obs.km_desde:g}",
        "" if obs.km_hasta is None else f"{obs.km_hasta:g}",
        str(obs.sentido) if obs.sentido else "",
        (obs.localidad or "").strip().lower(),
    ]
    if not any(partes):
        return url
    return f"{url}#{':'.join(partes)}"


def sin_parrafos_teaser(html: str | None) -> str:
    """Saca los parrafos de "notas relacionadas" del HTML del item.

    En el feed el teaser es un `<p>` propio y completo:

        <p><i><b>+ MIRÁ MÁS: </b></i><a href="...">titular de otra nota</a></p>

    Borrarlo aca es EXACTO: se va el marcador y el titular ajeno entero, sin
    tocar una sola palabra del cuerpo. `recortar_teasers` hace lo mismo por
    ventana de palabras sobre el texto ya aplanado, y esa version es aproximada;
    esta se aplica antes de `sin_html`, asi que los documentos nuevos ya no
    guardan el teaser ni en `contenido_texto` ni en lo que ve el LLM.
    """
    if not html:
        return ""
    return _RE_P_TEASER.sub(" ", html)


def _cuerpo(entrada) -> str:
    """Bajada de la nota: summary o el primer bloque de content, sin HTML."""
    partes = [entrada.get("summary")]
    for bloque in entrada.get("content") or []:
        partes.append(bloque.get("value"))
    for parte in partes:
        limpio = sin_html(sin_parrafos_teaser(parte))
        if limpio:
            return limpio
    return ""


class FuenteMedios(FuenteBase):
    """Un `DocumentoCrudo` por nota; 0..N `Observacion` por nota (via LLM)."""

    clave = "medios"
    # El RSS repite la misma nota mientras sigue en el feed; que vuelva a
    # aparecer no dice que el hecho vial que cuenta siga vigente (a diferencia
    # de una fuente de estado como Rutas_RA o la Sheet de DNV).
    repetido_reafirma = False

    def __init__(self, dry_run: bool = False):
        # El runner reescribe `llm.dry_run` con el flag real de la corrida y
        # lee `llm.costo_acumulado_usd` para `ingestion_runs.costo_llm_usd`.
        self.llm = ClienteLLM(dry_run=dry_run)
        self._aviso_sin_api_key = False
        self._feeds_rotos: list[str] = []
        self.contadores = {
            "notas": 0,
            "filtradas": 0,
            "clasificadas": 0,
            "clasificadas_positivas": 0,
            "observaciones": 0,
            "sin_clasificar_por_tope": 0,
        }

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        medios = medios_activos(corredor)
        if not medios:
            log.warning("medios: no hay feeds activos para corredor=%s", corredor or "todos")
            return

        notas: list[tuple[datetime | None, DocumentoCrudo]] = []
        # Son proveedores independientes. Que falte un diario no invalida
        # los otros ni convierte el conjunto en una lectura completa.
        self.balance_descarga = BalanceDescarga(indices_esperados=len(medios))
        for medio in medios:
            url_feed = medio.get("url_feed")
            try:
                crudo = bajar_feed(url_feed)
            except Exception as exc:  # un feed roto no tira la corrida
                self.balance_descarga.clase_fallo = "PROVIDER"
                self._feeds_rotos.append(medio.get("clave") or url_feed)
                log.warning("medios: feed caido %s (%s): %s", medio.get("clave"), url_feed, exc)
                continue

            feed = feedparser.parse(crudo)
            entradas = feed.entries or []
            if not entradas:
                self.balance_descarga.clase_fallo = "SCHEMA"
                self._feeds_rotos.append(medio.get("clave") or url_feed)
                log.warning(
                    "medios: feed sin items %s (bozo=%s: %s)",
                    medio.get("clave"), getattr(feed, "bozo", 0),
                    getattr(feed, "bozo_exception", ""),
                )
                continue

            self.balance_descarga.indices_leidos += 1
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

        self.balance_descarga.previstos = len(notas)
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
        pasa, coincidencias = pasa_filtro(
            titulo, recortar_teasers(texto), list(palabras), list(rutas)
        )
        if not pasa:
            return []
        self.contadores["filtradas"] += 1
        log.debug("medios: pasa filtro %s %s", coincidencias, doc.url)

        if not self._llm_disponible():
            return []
        if self._agoto_tope_dry_run():
            return []

        self.contadores["clasificadas"] += 1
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
        if llm_disponible():
            return True
        if not self._aviso_sin_api_key:
            self._aviso_sin_api_key = True
            log.warning(
                "medios: LLM no disponible (%s), salteo clasificacion y extraccion. "
                "Los crudos igual se guardan y se pueden reprocesar con "
                "`cli.py reprocess --raw-document <id>`.",
                motivo_llm_no_disponible(),
            )
        return False

    def _agoto_tope_dry_run(self) -> bool:
        """En dry-run, corta las llamadas a Haiku pasado el tope.

        `ClienteLLM.dry_run` solo bloquea el modelo caro (Sonnet): Haiku se
        llama igual y se cobra igual, pero el dry-run no escribe fila en
        `ingestion_runs`, asi que ese gasto no queda registrado. Con 51 feeds
        eso deja de ser calderilla, de ahi el tope.
        """
        if not self.llm.dry_run:
            return False
        tope = tope_clasificacion_dry_run()
        if tope is None or self.contadores["clasificadas"] < tope:
            return False
        if not self.contadores["sin_clasificar_por_tope"]:
            log.warning(
                "medios: [dry-run] llegue al tope de %d clasificaciones "
                "(MEDIOS_TOPE_CLASIFICACION_DRY_RUN), salteo el resto",
                tope,
            )
        self.contadores["sin_clasificar_por_tope"] += 1
        return True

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
        except LimiteSuscripcion:
            # Tope de uso de la suscripción: no es un fallo de ESTE documento.
            # Sube al runner (DLQ + corrida `parcial`, RATE_LIMIT) y la próxima
            # corrida del scheduler lo reintenta. Ver `core/llm_suscripcion.py`.
            raise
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
        except LimiteSuscripcion:
            # Tope de uso de la suscripción: no es un fallo de ESTE documento.
            # Sube al runner (DLQ + corrida `parcial`, RATE_LIMIT) y la próxima
            # corrida del scheduler lo reintenta. Ver `core/llm_suscripcion.py`.
            raise
        except Exception as exc:
            log.warning("medios: falla llamando a Sonnet (%s): %s", doc.url, exc)
            return []

        if resultado is None:
            return []

        descripcion = texto[:MAX_CHARS_DESCRIPCION]
        metadatos = doc.metadatos or {}
        publicado = _publicado_de_metadatos(metadatos)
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
                    "id_externo": _id_externo_del_hecho(doc.url, obs),
                    **_ejes_temporales(obs, publicado),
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

        `raw_document_id` va en null porque `extraer(doc)` no recibe el id del
        crudo — ni un cursor: es una funcion pura sobre el documento, y
        `_anotar_fallo` abre su propia conexion. La URL queda en el mensaje de
        error para poder encontrarlo.

        OJO, el motivo cambio: hasta la migracion 079 el crudo NO EXISTIA todavia
        en este punto (el runner lo insertaba despues de `extraer`). Desde
        entonces ya esta persistido, asi que la columna se podria llenar; lo que
        falta es pasarle el id a `extraer`. Queda anotado como pendiente y no
        como imposibilidad.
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
            "medios: %d notas / %d pasan filtro / %d clasificadas / %d positivas / "
            "%d observaciones extraidas / costo USD %.6f%s%s",
            c["notas"], c["filtradas"], c["clasificadas"], c["clasificadas_positivas"],
            c["observaciones"], self.llm.costo_acumulado_usd,
            (
                f" / {c['sin_clasificar_por_tope']} salteadas por el tope de dry-run"
                if c["sin_clasificar_por_tope"] else ""
            ),
            f" / feeds caidos: {', '.join(self._feeds_rotos)}" if self._feeds_rotos else "",
        )
