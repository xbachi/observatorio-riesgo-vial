"""Fuente Vialidad Nacional: estado de rutas de la red nacional.

Un solo GET al CSV de la Google Sheet publica que alimenta la tabla de
argentina.gob.ar. Ver FUENTE.md para el contrato, los conteos verificados y
las decisiones de mapeo.
"""

from __future__ import annotations

import csv
import io
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx

from core.geo import normalizar_ruta
from core.llm import ClienteLLM, ExtraccionFallida, cargar_prompt
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    ResultadoExtraccion,
    Sentido,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto, sentido_en_texto, sin_html

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

ID_SPREADSHEET = "17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk"
HOJA = "tablavisible"
URL_CSV = (
    f"https://docs.google.com/spreadsheets/d/{ID_SPREADSHEET}"
    f"/gviz/tq?tqx=out:csv&sheet={HOJA}"
)

TIMEOUT_S = 30.0
REINTENTOS = 1

# El sheet cubre las 23 provincias y se ingieren todas: el observatorio es
# nacional. No hay filtro geografico en esta fuente.

CLAVE_PROVINCIA = "filtro-provincia"
CLAVE_RUTA = "filtro-ruta"
CLAVE_TRAMO = "filtro-tramo"
CLAVE_ESTADO = "estado"
CLAVE_OBSERVACIONES = "observaciones"
CLAVE_ACTUALIZADO = "actualizado"

ESTADOS = {
    "CORTE TOTAL": (TipoEvento.CORTE_TOTAL, Severidad.ALTA),
    "CORTE PARCIAL": (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA),
    "RESTRINGIDA": (TipoEvento.RESTRICCION_VEHICULAR, Severidad.MEDIA),
}
ESTADO_SIN_NOVEDAD = "HABILITADA"

MODELO_EXTRACCION = "claude-sonnet-4-6"
MIN_CHARS_LLM = 40

# Presupuesto de LLM por corrida, en dolares. Reemplaza al viejo tope de
# llamadas, que estaba calibrado para 4 provincias y con el pais entero cortaba
# siempre (perdiendo tramos en silencio). Ver FUENTE.md para la justificacion
# del default. Se lee de `VN_PRESUPUESTO_LLM_USD` en cada corrida.
PRESUPUESTO_LLM_USD_DEFAULT = 0.50
VAR_PRESUPUESTO = "VN_PRESUPUESTO_LLM_USD"

# Orden en que se le da el LLM a los tramos cuando el presupuesto no alcanza
# para todos: primero el estado mas grave, y a igual estado el texto de
# `observaciones` mas largo (mas texto = mas para extraer).
PRIORIDAD_ESTADO = {
    "CORTE TOTAL": 0,
    "CORTE PARCIAL": 1,
    "RESTRINGIDA": 2,
}
PRIORIDAD_ESTADO_DESCONOCIDO = 3  # vocabulario nuevo, cae en 'otro'
PRIORIDAD_HABILITADA = 4  # confirmar un evento escondido es lo menos urgente

# Palabras que pueden esconder un evento en un tramo declarado HABILITADA.
# "banquina" NO esta: casi todo Santa Fe dice "corte de pasto en banquinas".
PALABRAS_FUERTES = ("corte", "intransitable", "anegad", "restricci", "desvío", "desvio", "obra")
# Mantenimiento de rutina que contiene una palabra fuerte pero no es evento.
FRASES_EXCLUIDAS = ("corte de pasto", "corte de malezas", "corte de yuyos")


class ErrorVialidadNacional(RuntimeError):
    """El CSV no llego o no tiene la forma esperada."""


@dataclass
class _Pendiente:
    """Un tramo candidato a pasar por el LLM.

    `obs` es la observacion que ya generaron las reglas (tramo no HABILITADA) o
    `None` cuando el tramo dice HABILITADA y hay que confirmarlo. `tramo` viaja
    con el pendiente para que reordenar la lista no rompa el emparejamiento.
    """

    texto: str
    tramo: dict
    estado: str
    obs: Observacion | None = None

    @property
    def orden(self) -> tuple[int, int]:
        if self.obs is None:
            prioridad = PRIORIDAD_HABILITADA
        else:
            prioridad = PRIORIDAD_ESTADO.get(self.estado, PRIORIDAD_ESTADO_DESCONOCIDO)
        return (prioridad, -len(self.texto))


def _tiene_novedad(tramo: dict) -> bool:
    """El tramo declara algo distinto de HABILITADA (=> genera observacion)."""
    return sin_html(tramo.get(CLAVE_ESTADO)).upper() not in ("", ESTADO_SIN_NOVEDAD)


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


def _fecha_art(valor: str | None) -> datetime | None:
    """'14/8/2026 09:00' -> datetime con tz de Argentina."""
    texto = (valor or "").strip()
    if not texto:
        return None
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).replace(tzinfo=TZ_ART)
        except ValueError:
            continue
    log.warning("Vialidad Nacional trajo una fecha ilegible: %r", valor)
    return None


def bajar_csv() -> str:
    """GET al gviz. Reintenta una vez ante 5xx o timeout."""
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as cliente:
                respuesta = cliente.get(URL_CSV)
            if 400 <= respuesta.status_code < 500:
                raise ErrorVialidadNacional(
                    f"El gviz respondio {respuesta.status_code}: la hoja pudo dejar de ser "
                    f"publica. Detalle: {(respuesta.text or '')[:200]}"
                )
            if respuesta.status_code >= 500:
                ultimo = ErrorVialidadNacional(f"El gviz respondio {respuesta.status_code}")
                log.warning("gviz %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            respuesta.encoding = respuesta.encoding or "utf-8"
            return respuesta.text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("gviz sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorVialidadNacional(f"No se pudo bajar el CSV tras {REINTENTOS + 1} intentos: {ultimo}")


def filas_del_csv(contenido: str) -> list[dict]:
    """Fila 1 = claves, fila 2 = titulos legibles, datos desde la fila 3.

    Se devuelve un dict por tramo, indexado **por clave** (nunca por posicion).
    """
    filas = list(csv.reader(io.StringIO(contenido)))
    if len(filas) < 3:
        raise ErrorVialidadNacional("El CSV tiene menos de 3 filas: no hay datos")
    claves = [c.strip() for c in filas[0]]
    if CLAVE_PROVINCIA not in claves:
        raise ErrorVialidadNacional(
            f"La fila de claves no trae '{CLAVE_PROVINCIA}'; el gviz devolvio otra cosa "
            f"(¿login?). Primeras claves: {claves[:5]}"
        )
    return [dict(zip(claves, fila)) for fila in filas[2:]]


class FuenteVialidadNacional(FuenteBase):
    """Un `DocumentoCrudo` (el CSV entero del pais) por corrida."""

    clave = "vialidad_nacional"

    def __init__(self, dry_run: bool = False):
        # El runner reescribe `llm.dry_run` con el flag real de la corrida y
        # lee `llm.costo_acumulado_usd` para `ingestion_runs.costo_llm_usd`.
        self.llm = ClienteLLM(dry_run=dry_run)
        self._aviso_sin_api_key = False
        self._resumenes: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        contenido = bajar_csv()
        try:
            tramos = filas_del_csv(contenido)
            con_novedad = sum(1 for t in tramos if _tiene_novedad(t))
            provincias = len({(t.get(CLAVE_PROVINCIA) or "").strip() for t in tramos})
        except ErrorVialidadNacional:
            # El crudo se guarda igual: el runner necesita el documento para
            # poder reprocesarlo despues de arreglar el parser.
            tramos, con_novedad, provincias = [], 0, 0
        log.info(
            "vialidad_nacional: %d tramos en el sheet (%d provincias), %d con novedad",
            len(tramos), provincias, con_novedad,
        )
        yield DocumentoCrudo(
            url=URL_CSV,
            contenido_texto=contenido,
            content_type="text/csv",
            id_externo=f"{ID_SPREADSHEET}/{HOJA}",
            metadatos={
                "cantidad_tramos": len(tramos),
                "cantidad_provincias": provincias,
                "tramos_con_novedad": con_novedad,
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []

        observaciones: list[Observacion] = []
        pendientes: list[_Pendiente] = []
        tramos = filas_del_csv(doc.contenido_texto)

        for tramo in tramos:
            provincia = (tramo.get(CLAVE_PROVINCIA) or "").strip()
            estado = sin_html(tramo.get(CLAVE_ESTADO)).upper()
            texto_obs = " ".join((tramo.get(CLAVE_OBSERVACIONES) or "").split())

            if estado in ("", ESTADO_SIN_NOVEDAD):
                if estado == ESTADO_SIN_NOVEDAD and self._tiene_palabra_fuerte(texto_obs):
                    # Solo se convierte en observacion si el LLM lo confirma.
                    pendientes.append(_Pendiente(texto=texto_obs, tramo=tramo, estado=estado))
                continue

            obs = self._observacion_de_regla(tramo, provincia, estado, texto_obs)
            observaciones.append(obs)
            if len(texto_obs) > MIN_CHARS_LLM:
                pendientes.append(
                    _Pendiente(texto=texto_obs, tramo=tramo, estado=estado, obs=obs)
                )

        detalle_llm = self._aplicar_llm(observaciones, pendientes)
        con_novedad = sum(1 for t in tramos if _tiene_novedad(t))
        log.info(
            "vialidad_nacional: %d tramos, %d con novedad, %d observaciones. %s",
            len(tramos), con_novedad, len(observaciones), detalle_llm,
        )
        self._resumenes.append(
            f"{len(tramos)} tramos, {con_novedad} con novedad, "
            f"{len(observaciones)} observaciones. {detalle_llm}"
        )
        return observaciones

    def nota(self) -> str | None:
        """Resumen que el runner guarda en `ingestion_runs.nota`."""
        return " | ".join(self._resumenes) if self._resumenes else None

    @staticmethod
    def _tiene_palabra_fuerte(texto: str) -> bool:
        bajo = texto.lower()
        if not bajo or len(bajo) <= MIN_CHARS_LLM:
            return False
        if any(frase in bajo for frase in FRASES_EXCLUIDAS):
            bajo = bajo
            for frase in FRASES_EXCLUIDAS:
                bajo = bajo.replace(frase, " ")
        return any(palabra in bajo for palabra in PALABRAS_FUERTES)

    def _observacion_de_regla(
        self, tramo: dict, provincia: str, estado: str, texto_obs: str
    ) -> Observacion:
        tipo, severidad = ESTADOS.get(estado, (None, None))
        if tipo is None:
            log.warning(
                "vialidad_nacional: estado desconocido %r (%s / %s), lo mando a 'otro'",
                estado, provincia, tramo.get(CLAVE_TRAMO),
            )
            tipo, severidad = TipoEvento.OTRO, Severidad.BAJA

        ruta_cruda = (tramo.get(CLAVE_RUTA) or "").strip()
        ruta = normalizar_ruta(f"RN{ruta_cruda}") if ruta_cruda else None
        nombre_tramo = (tramo.get(CLAVE_TRAMO) or "").strip() or None
        km_desde, km_hasta = kms_en_texto(texto_obs)

        descripcion = f"{nombre_tramo or '(sin tramo)'} — {estado}"
        if texto_obs:
            descripcion = f"{descripcion}: {texto_obs}"

        return Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            ruta=ruta,
            jurisdiccion="nacional",
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido_en_texto(texto_obs),
            localidad=nombre_tramo,
            provincia=provincia,
            causa=None,
            # La columna "actualizado" del sheet es cuando Vialidad Nacional
            # publico/reviso el parte, no cuando empezo el corte: eje
            # `publicado_en`. `ocurrido_desde` queda en None (no se infiere).
            # `vigencia_desde` deprecado, ver migracion 022.
            vigencia_desde=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            vigencia_hasta=None,
            publicado_en=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            naturaleza_ventana=NaturalezaVentana.DESCONOCIDA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=0.9,
            id_externo=f"{provincia}|{ruta or ruta_cruda}|{nombre_tramo or ''}",
            # El sheet no trae coordenadas y no se geocodifica.
            lat=None,
            lon=None,
        )

    # -------------------------------------------------------------------- LLM

    def _llm_disponible(self) -> bool:
        if os.getenv("ANTHROPIC_API_KEY"):
            return True
        if not self._aviso_sin_api_key:
            self._aviso_sin_api_key = True
            log.warning(
                "vialidad_nacional: falta ANTHROPIC_API_KEY, salteo el paso LLM. "
                "Quedan solo las observaciones de reglas; los tramos HABILITADA con "
                "palabras clave se ignoran (no se inventan eventos)."
            )
        return False

    def _aplicar_llm(
        self, observaciones: list[Observacion], pendientes: list[_Pendiente]
    ) -> str:
        """Enriquece/confirma con Sonnet hasta agotar el presupuesto.

        Devuelve una linea de resumen para el log y para `ingestion_runs.nota`.
        Al agotarse el presupuesto **no se corta la extraccion**: los tramos que
        quedan siguen con lo que dieron las reglas y se cuentan aparte.
        """
        if not pendientes:
            return "Sin candidatos para el LLM."
        if not self._llm_disponible():
            sin_enriquecer = sum(1 for p in pendientes if p.obs is not None)
            sin_confirmar = len(pendientes) - sin_enriquecer
            return (
                f"LLM salteado (sin ANTHROPIC_API_KEY): {sin_enriquecer} tramos sin enriquecer "
                f"y {sin_confirmar} HABILITADA sin confirmar."
            )

        presupuesto = presupuesto_llm_usd()
        prompt = cargar_prompt("extraer_evento")
        cache: dict[str, Observacion | None] = {}
        llamadas = 0
        agotado = False
        sin_enriquecer = 0
        sin_confirmar = 0

        for pendiente in sorted(pendientes, key=lambda p: p.orden):
            if pendiente.texto not in cache:
                if self.llm.costo_acumulado_usd >= presupuesto:
                    if not agotado:
                        agotado = True
                        log.warning(
                            "vialidad_nacional: presupuesto LLM agotado (US$%.4f de US$%.4f, "
                            "%d llamadas). Sigo el resto solo con reglas.",
                            self.llm.costo_acumulado_usd, presupuesto, llamadas,
                        )
                    if pendiente.obs is not None:
                        sin_enriquecer += 1
                    else:
                        sin_confirmar += 1
                    continue
                llamadas += 1
                cache[pendiente.texto] = self._extraer_con_llm(prompt, pendiente.texto)
            extraida = cache[pendiente.texto]

            if pendiente.obs is not None:
                self._completar(pendiente.obs, extraida)
            else:
                nueva = self._observacion_confirmada(pendiente.tramo, pendiente.texto, extraida)
                if nueva is not None:
                    observaciones.append(nueva)

        resumen = (
            f"LLM: {llamadas} llamadas sobre {len(pendientes)} candidatos, "
            f"US${self.llm.costo_acumulado_usd:.4f} de US${presupuesto:.2f}."
        )
        if agotado:
            resumen += (
                f" PRESUPUESTO AGOTADO: {sin_enriquecer} tramos quedaron sin enriquecer "
                f"(siguen con reglas) y {sin_confirmar} HABILITADA sin confirmar."
            )
        return resumen

    def _extraer_con_llm(self, prompt: str, texto: str) -> Observacion | None:
        try:
            resultado, _, _ = self.llm.llamar_json(
                MODELO_EXTRACCION, prompt, texto, ResultadoExtraccion
            )
        except ExtraccionFallida as exc:
            log.warning("vialidad_nacional: el LLM no devolvio JSON valido: %s", exc.error)
            return None
        except Exception as exc:  # red, cuota, key invalida: no tira la corrida
            log.warning("vialidad_nacional: fallo la llamada al LLM (%s), sigo con reglas", exc)
            return None
        if resultado is None:  # dry-run
            return None
        return resultado.observaciones[0] if resultado.observaciones else None

    @staticmethod
    def _completar(obs: Observacion, extraida: Observacion | None) -> None:
        """El LLM solo rellena lo que la regla dejo en None. Nunca pisa."""
        if extraida is None:
            return
        aporto = False
        for campo in ("causa", "km_desde", "km_hasta", "vigencia_hasta"):
            if getattr(obs, campo) is None and getattr(extraida, campo) is not None:
                setattr(obs, campo, getattr(extraida, campo))
                aporto = True
        if obs.sentido in (None, Sentido.DESCONOCIDO) and extraida.sentido not in (
            None, Sentido.DESCONOCIDO
        ):
            obs.sentido = extraida.sentido
            aporto = True
        if obs.km_desde is not None and obs.km_hasta is not None and obs.km_hasta < obs.km_desde:
            obs.km_desde, obs.km_hasta = obs.km_hasta, obs.km_desde
        if aporto:
            obs.extraido_por = ExtraidoPor.LLM
            obs.modelo_llm = MODELO_EXTRACCION

    @staticmethod
    def _observacion_confirmada(
        tramo: dict, texto: str, extraida: Observacion | None
    ) -> Observacion | None:
        """Tramo HABILITADA que el LLM confirma como evento (obra u otro)."""
        if extraida is None:
            return None
        provincia = (tramo.get(CLAVE_PROVINCIA) or "").strip() or None
        ruta_cruda = (tramo.get(CLAVE_RUTA) or "").strip()
        ruta = normalizar_ruta(f"RN{ruta_cruda}") if ruta_cruda else None
        nombre_tramo = (tramo.get(CLAVE_TRAMO) or "").strip() or None
        tipo = TipoEvento.OBRA if extraida.tipo == TipoEvento.OBRA else TipoEvento.OTRO
        km_desde, km_hasta = kms_en_texto(texto)
        if km_desde is None:
            km_desde, km_hasta = extraida.km_desde, extraida.km_hasta
        sentido = sentido_en_texto(texto)
        if sentido == Sentido.DESCONOCIDO and extraida.sentido:
            sentido = extraida.sentido

        return Observacion(
            tipo=tipo,
            descripcion_original=f"{nombre_tramo or '(sin tramo)'} — HABILITADA: {texto}",
            ruta=ruta,
            jurisdiccion="nacional",
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido,
            localidad=nombre_tramo,
            provincia=provincia,
            causa=extraida.causa,
            # Igual que la rama por reglas: "actualizado" es publicacion. Lo
            # unico que habla del fenomeno es lo que el LLM haya sacado del
            # texto del parte (una obra con ventana anunciada); si no saco
            # nada, la naturaleza queda `desconocida`.
            vigencia_desde=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            vigencia_hasta=extraida.vigencia_hasta,
            publicado_en=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            ocurrido_desde=extraida.vigencia_desde,
            ocurrido_hasta=extraida.vigencia_hasta,
            naturaleza_ventana=(
                NaturalezaVentana.ANUNCIADA
                if (extraida.vigencia_desde or extraida.vigencia_hasta)
                else NaturalezaVentana.DESCONOCIDA
            ),
            severidad=extraida.severidad or Severidad.BAJA,
            extraido_por=ExtraidoPor.LLM,
            modelo_llm=MODELO_EXTRACCION,
            confianza_extraccion=0.7,
            id_externo=f"{provincia}|{ruta or ruta_cruda}|{nombre_tramo or ''}",
        )
