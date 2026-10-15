"""Cliente LLM (Claude) con validacion estricta de JSON contra Pydantic.

Dos motores, elegidos con `LLM_MOTOR` (ver `motor_llm`):

- `suscripcion` (DEFAULT): la CLI `claude -p` bajo la suscripción Claude Max
  del usuario (`core/llm_suscripcion.py`). No gasta créditos de API; sí tiene
  topes de uso, que se traducen en `LimiteSuscripcion`.
- `api`: el SDK de Anthropic con `ANTHROPIC_API_KEY`, pago por token. Sólo si
  se pide explícitamente. En este modo sigue existiendo el respaldo por
  suscripción ante crédito agotado (`LLM_RESPALDO_SUSCRIPCION=1`).
"""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

# importar db carga el .env de la raíz (LLM_MOTOR, ANTHROPIC_API_KEY)
from core import cuotas
from core import llm_suscripcion
from core import db as _db  # noqa: F401
from core.llm_suscripcion import LimiteSuscripcion  # noqa: F401  (re-export para las fuentes)

log = logging.getLogger(__name__)

DIR_INGEST = Path(__file__).resolve().parents[1]
DIR_PROMPTS = DIR_INGEST / "prompts"
RUTA_PRECIOS = DIR_INGEST / "config" / "precios_llm.yaml"

_RE_BLOQUE_JSON = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)

# Tope de gasto de un `--dry-run`, en USD por corrida. Ver `ClienteLLM`.
TOPE_DRY_RUN_USD_DEFECTO = 0.05
VAR_TOPE_DRY_RUN = "DRY_RUN_TOPE_LLM_USD"

# Tope MENSUAL de gasto de LLM, en dólares, compartido por TODAS las fuentes
# (migración 100). Clave `llm` en `api_call_counters`: el saldo es del
# proveedor, no de la fuente -- mismo criterio que `open_meteo`, que
# comparte clave entre `clima` e `inundacion` (ver `core/cuotas.py`). Es el
# tope que faltaba: hasta acá sólo existía el de por-corrida
# (`VN_PRESUPUESTO_LLM_USD`, US$0.50 en `sources/vialidad_nacional/fuente.py`)
# y nada frenaba un mes entero -- fue justo lo que agotó el saldo real de la
# cuenta sin aviso (medido 2026-08-18: US$55-115/mes, "credit balance is too
# low" en el log). Default US$15/mes, decisión del usuario; ajustable con
# `TOPE_USD_MENSUAL_LLM`.
CLAVE_GASTO_LLM = "llm"
TOPE_USD_MENSUAL_LLM_DEFECTO = 15.0

# Motor del LLM. Default `suscripcion`: la API paga sólo si se la pide con
# `LLM_MOTOR=api` (decisión del usuario, 2026-10-15). Un valor que no sea ninguno
# de los dos cae al default con un WARNING: mejor la suscripción que facturar a
# la API por un typo.
VAR_MOTOR = "LLM_MOTOR"
MOTOR_SUSCRIPCION = "suscripcion"
MOTOR_API = "api"


def motor_llm() -> str:
    """`suscripcion` (default) o `api`, según `LLM_MOTOR`."""
    crudo = (os.getenv(VAR_MOTOR) or "").strip().lower()
    if not crudo:
        return MOTOR_SUSCRIPCION
    if crudo in (MOTOR_SUSCRIPCION, MOTOR_API):
        return crudo
    log.warning("%s=%r no es 'suscripcion' ni 'api', uso 'suscripcion'", VAR_MOTOR, crudo)
    return MOTOR_SUSCRIPCION


def llm_disponible() -> bool:
    """¿El motor configurado puede llamar al LLM? Es la guarda que usan las
    fuentes para saltear el paso LLM entero (antes miraban directo
    `ANTHROPIC_API_KEY`, que con la suscripción ya no hace falta)."""
    if motor_llm() == MOTOR_API:
        return bool(os.getenv("ANTHROPIC_API_KEY"))
    return llm_suscripcion.disponible()


def motivo_llm_no_disponible() -> str:
    """Texto corto para logs y notas cuando `llm_disponible()` es `False`."""
    if motor_llm() == MOTOR_API:
        return "sin ANTHROPIC_API_KEY (LLM_MOTOR=api)"
    return "sin la CLI `claude` en el PATH (LLM_MOTOR=suscripcion)"


def tope_usd_mensual_llm() -> float | None:
    """Tope de gasto MENSUAL de LLM, en USD (`TOPE_USD_MENSUAL_LLM`, default
    US$15). `None` sólo puede pasar si alguien pone la env en blanco Y pisa el
    default explícito -- en la práctica siempre hay un tope, a diferencia de
    `cuotas.tope_mensual`, donde "sin tope" es el caso común."""
    return cuotas.tope_usd_mensual(CLAVE_GASTO_LLM, por_defecto=TOPE_USD_MENSUAL_LLM_DEFECTO)


def _tope_mensual_agotado_default() -> bool:
    """Implementación real (contra Postgres) de "¿ya gastamos el tope de este
    mes?". Abre su propia conexión (patrón `reservar_llamada_persistida`):
    `ClienteLLM` no tiene un cursor ambiente, se construye antes de que el
    runner abra la transacción del documento.

    `cuotas.gasto_del_periodo` suma las DOS mitades del gasto: lo que el
    contador midió en vivo y la SEMILLA reconstruida desde `ingestion_runs`
    (migración 105). Hizo falta porque este contador nació el 2026-08-18 19:28,
    a mitad de mes, y comparaba el tope de US$15 contra US$1,31 cuando agosto
    llevaba US$6,98 gastados — o sea que el 81 % del gasto del mes no existía
    para el tope. Un contador que arranca de cero a mitad de mes no acota nada.
    """
    tope = tope_usd_mensual_llm()
    if tope is None:
        return False
    return cuotas.gasto_del_periodo_persistido(CLAVE_GASTO_LLM) >= tope


def _registrar_gasto_mensual_default(usd: float) -> None:
    """Implementación real de "sumá esto al gasto del mes de LLM"."""
    if usd <= 0:
        return
    cuotas.registrar_gasto_persistido(CLAVE_GASTO_LLM, usd, tope=tope_usd_mensual_llm())


def tope_dry_run_usd() -> float:
    """Tope de gasto por corrida en `--dry-run` (`DRY_RUN_TOPE_LLM_USD`).

    `0` deshabilita por completo el LLM en dry-run (ni siquiera Haiku).
    """
    crudo = (os.getenv(VAR_TOPE_DRY_RUN) or "").strip()
    if not crudo:
        return TOPE_DRY_RUN_USD_DEFECTO
    try:
        valor = float(crudo)
    except ValueError:
        log.warning("%s=%r no es un numero, uso el default", VAR_TOPE_DRY_RUN, crudo)
        return TOPE_DRY_RUN_USD_DEFECTO
    return max(0.0, valor)


class ExtraccionFallida(Exception):
    """El modelo no devolvió un JSON válido tras el reintento."""

    def __init__(self, texto_crudo: str, error: str):
        super().__init__(error)
        self.texto_crudo = texto_crudo
        self.error = error


@lru_cache(maxsize=1)
def cargar_precios() -> dict:
    return yaml.safe_load(RUTA_PRECIOS.read_text(encoding="utf-8")) or {}


def cargar_prompt(nombre: str) -> str:
    archivo = DIR_PROMPTS / (nombre if nombre.endswith(".md") else f"{nombre}.md")
    return archivo.read_text(encoding="utf-8")


def costo_usd(
    modelo: str,
    tokens_entrada: int,
    tokens_salida: int,
    tokens_cache_escritura: int = 0,
    tokens_cache_lectura: int = 0,
) -> float:
    """Costo en USD de una llamada, con los multiplicadores del prompt caching
    (`precios_llm.yaml: cache.*`, mismo multiplicador para todos los modelos).

    Sin `cache_control` (o si el prefijo no llegó al mínimo cacheable) los dos
    últimos argumentos son `0` y el cálculo es el de siempre. Con caché
    activo, `respuesta.usage` separa `cache_creation_input_tokens` (lo que se
    pagó para ESCRIBIR el caché, más caro que `input_tokens`) y
    `cache_read_input_tokens` (lo que se pagó para LEERLO, más barato):
    ninguno de los dos es `input_tokens`, así que si no se suman acá el costo
    real queda subestimado justo cuando el caché empieza a pegar — el
    presupuesto por corrida y el tope mensual (core/cuotas.py) leen
    `costo_acumulado_usd`, y ese número tiene que ser el gasto real.
    """
    precios_modelo = cargar_precios().get("modelos", {}).get(modelo)
    if not precios_modelo:
        log.warning("Sin precio configurado para el modelo %s", modelo)
        return 0.0
    precio_entrada = float(precios_modelo["input_por_millon"])
    cache = cargar_precios().get("cache", {})
    mult_escritura = float(cache.get("escritura_multiplicador", 1.25))
    mult_lectura = float(cache.get("lectura_multiplicador", 0.10))

    entrada = tokens_entrada / 1_000_000 * precio_entrada
    salida = tokens_salida / 1_000_000 * float(precios_modelo["output_por_millon"])
    cache_escritura = tokens_cache_escritura / 1_000_000 * precio_entrada * mult_escritura
    cache_lectura = tokens_cache_lectura / 1_000_000 * precio_entrada * mult_lectura
    return round(entrada + salida + cache_escritura + cache_lectura, 6)


def extraer_json(texto: str) -> Any:
    """Parsea JSON tolerando bloques ```json ... ```."""
    candidato = texto.strip()
    m = _RE_BLOQUE_JSON.search(candidato)
    if m:
        candidato = m.group(1).strip()
    return json.loads(candidato)


class ClienteLLM:
    """Envoltorio fino sobre el LLM: CLI por suscripción o SDK de Anthropic.

    El motor sale de `LLM_MOTOR` (ver `motor_llm`) o del argumento `motor`. Con
    la SUSCRIPCIÓN (default) no hay gasto en dólares: el costo devuelto es 0,
    no se mira ni se suma al tope mensual, y lo nocional que informa la CLI va
    aparte a `costo_nocional_usd`. Si la suscripción topa su límite de uso,
    `llamar_json` levanta `LimiteSuscripcion` y desde ahí la instancia no
    vuelve a lanzar la CLI (levanta lo mismo al toque): la corrida termina
    rápido y la siguiente del scheduler reintenta.

    Qué pasa en `dry_run`:

    - **Sonnet no se llama nunca** (devuelve `None` y lo loguea). Es la regla
      del proyecto y no se negocia: la extracción es el paso caro.
    - **Haiku sí se llama, pero con tope de presupuesto.** Se lo deja porque es
      lo único que hace útil a un `--dry-run` de `medios`: sin clasificar no se
      puede ver qué notas pasarían el embudo, que es justamente lo que uno va a
      mirar. Pero antes se llamaba **sin tope y sin dejar registro**: un
      `run --source medios --dry-run` con 460 notas en los feeds pagaba una
      llamada a Haiku por cada nota que pasara el filtro de palabras y ese gasto
      no aparecía en ningún lado, porque en dry-run el runner no escribe
      `ingestion_runs`. Es la misma fuga que ya se había tapado en `reprocess`.
    - El tope sale de `DRY_RUN_TOPE_LLM_USD` (default US$ 0.05, ver
      `tope_dry_run_usd`). Con la SUSCRIPCIÓN el acumulado queda en 0, así que
      ahí el tope sólo corta con `DRY_RUN_TOPE_LLM_USD=0` (que sigue apagando
      el LLM en dry-run con cualquier motor). Es un **stop-loss**, no un presupuesto exacto: se
      chequea antes de cada llamada, así que la que cruza el umbral se completa
      y a partir de ahí no se llama más. Con `DRY_RUN_TOPE_LLM_USD=0` el
      dry-run no gasta un centavo.
    - Agotado el tope, `llamar_json` devuelve `None` (la fuente lo trata igual
      que un fallo de clasificación: no inventa observaciones) y prende
      `presupuesto_dry_run_agotado`, que `core/runner.py` deja escrito en la
      nota de la corrida.

    Lo que **no** puede pasar es gastar en silencio: el costo de un dry-run que
    llamó al LLM queda registrado en `ingestion_runs` (ver
    `core.runner.ejecutar_fuente`), con `dry_run = true`.

    Aparte del tope por corrida (arriba) hay un tope MENSUAL de gasto,
    compartido por todas las fuentes (`tope_usd_mensual_llm`, ver el docstring
    del módulo). Se chequea justo antes de cada llamada REAL (la única línea
    del código que de verdad gasta plata, dry-run o no: Haiku sí se llama en
    dry-run). Agotado, devuelve `None` igual que el resto de los topes y
    prende `tope_mensual_agotado` UNA vez (no vuelve a loguear en cada
    llamada de la misma corrida). `verificar_tope_mensual` /
    `registrar_gasto_mensual` son inyectables a propósito: la implementación
    real abre su propia conexión a Postgres (mismo patrón que
    `reservar_llamada_persistida`), y los tests que no quieren tocar la base
    pasan un doble, igual que ya hacen con `self._cliente`.
    """

    MODELO_BARATO = "claude-haiku-4-5"

    def __init__(
        self,
        dry_run: bool = False,
        api_key: str | None = None,
        tope_dry_run: float | None = None,
        verificar_tope_mensual=None,
        registrar_gasto_mensual=None,
        motor: str | None = None,
    ):
        self.dry_run = dry_run
        self.motor = motor or motor_llm()
        if self.motor not in (MOTOR_SUSCRIPCION, MOTOR_API):
            raise ValueError(f"motor LLM desconocido: {self.motor!r}")
        self._api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self._cliente = None
        self.costo_acumulado_usd = 0.0
        self.tope_dry_run = tope_dry_run_usd() if tope_dry_run is None else max(0.0, tope_dry_run)
        self.presupuesto_dry_run_agotado = False
        self._verificar_tope_mensual = verificar_tope_mensual or _tope_mensual_agotado_default
        self._registrar_gasto_mensual = registrar_gasto_mensual or _registrar_gasto_mensual_default
        self.tope_mensual_agotado = False
        # Lo que la CLI dice que habría costado por API. NO es gasto: no va a
        # `costo_acumulado_usd` (que termina en `ingestion_runs.costo_llm_usd`,
        # el presupuesto por corrida y el tope mensual).
        self.costo_nocional_usd = 0.0
        self.limite_suscripcion_alcanzado = False

    @property
    def cliente(self):
        if self._cliente is None:
            import anthropic

            if not self._api_key:
                raise RuntimeError(
                    "Falta ANTHROPIC_API_KEY en el .env de la raíz (LLM_MOTOR=api)."
                )
            self._cliente = anthropic.Anthropic(api_key=self._api_key)
        return self._cliente

    def _es_modelo_caro(self, modelo: str) -> bool:
        return modelo != self.MODELO_BARATO

    def llamar_json(
        self,
        modelo: str,
        prompt_sistema: str,
        texto: str,
        esquema: type[BaseModel],
        max_tokens: int = 4000,
    ):
        """Devuelve (objeto, uso_tokens, costo_usd).

        Reintenta una vez agregando el error de validación al mensaje. Si vuelve
        a fallar, lanza `ExtraccionFallida`.
        """
        if self.dry_run:
            if self._es_modelo_caro(modelo):
                log.info("[dry-run] omito llamada a %s (%d chars)", modelo, len(texto))
                return None, {"input_tokens": 0, "output_tokens": 0}, 0.0
            if self.costo_acumulado_usd >= self.tope_dry_run:
                if not self.presupuesto_dry_run_agotado:
                    self.presupuesto_dry_run_agotado = True
                    log.warning(
                        "[dry-run] tope de gasto alcanzado (US$%.6f de US$%.4f): "
                        "no llamo mas al LLM en esta corrida. Se ajusta con %s.",
                        self.costo_acumulado_usd, self.tope_dry_run, VAR_TOPE_DRY_RUN,
                    )
                return None, {"input_tokens": 0, "output_tokens": 0}, 0.0

        if self.motor == MOTOR_SUSCRIPCION:
            # Sin tope mensual en dólares: por este camino no se gasta ninguno.
            # Si un mes la API agotó el tope, la suscripción tiene que seguir.
            return self._llamar_json_suscripcion(modelo, prompt_sistema, texto, esquema)

        # Tope MENSUAL (US$, todas las fuentes juntas). Va acá y no arriba
        # del `if self.dry_run`: de acá para abajo es la única sección que
        # hace una llamada REAL, dry-run o no (Haiku sí se llama en dry-run).
        if self._verificar_tope_mensual():
            if not self.tope_mensual_agotado:
                self.tope_mensual_agotado = True
                log.warning(
                    "tope MENSUAL de gasto LLM alcanzado (compartido entre fuentes, clave "
                    "'%s'; default US$%.2f, ajustable con TOPE_USD_MENSUAL_LLM): no llamo "
                    "mas al LLM hasta que se resetee el mes. Las fuentes siguen con lo que "
                    "puedan resolver sin LLM (reglas / sin enriquecer).",
                    CLAVE_GASTO_LLM, TOPE_USD_MENSUAL_LLM_DEFECTO,
                )
            return None, {"input_tokens": 0, "output_tokens": 0}, 0.0

        mensajes: list[dict] = [{"role": "user", "content": texto}]
        ultimo_texto = ""
        ultimo_error = ""

        for intento in (1, 2):
            # RESPALDO POR SUSCRIPCION en `LLM_MOTOR=api`, sólo ante crédito
            # agotado.
            #
            # Si la API rechaza por saldo, se reintenta lo MISMO por la CLI de
            # Claude Code, que corre bajo la suscripción del usuario. Está
            # apagado salvo `LLM_RESPALDO_SUSCRIPCION=1`, se dispara únicamente
            # ante un error de SALDO (cualquier otro 400 sigue fallando como
            # antes) y avisa por WARNING en cada uso: en modo `api` el operador
            # espera ver el gasto en `costo_llm_usd`, y por este camino es 0.
            # Ver el encabezado de `core/llm_suscripcion.py`.
            try:
                respuesta = self.cliente.messages.create(
                    model=modelo,
                    max_tokens=max_tokens,
                    # Automatic caching: parámetro TOP-LEVEL (no un `cache_control`
                    # anotado a mano en un bloque de `system`/`tools`). El SDK
                    # cachea el ÚLTIMO bloque cacheable del request, que acá es
                    # `system` (no se usan `tools`). Sólo tiene efecto real si ese
                    # prefijo supera ~1024 tokens: `extraer_evento` (~1.256)
                    # califica, `clasificar_nota` (~473) no — y no hace falta
                    # condicionarlo por prompt, el parámetro es inocuo cuando el
                    # prefijo es corto (no crea el breakpoint, no rompe nada). Si
                    # leés este código pensando que `clasificar_nota` también
                    # cachea: no, no aporta nada ahí.
                    cache_control={"type": "ephemeral"},
                    system=prompt_sistema,
                    messages=mensajes,
                )
            except Exception as exc:
                if not (
                    llm_suscripcion.habilitado()
                    and llm_suscripcion.es_error_de_saldo(exc)
                ):
                    raise
                log.warning(
                    "LLM sin crédito de API: se extrae por la SUSCRIPCION (CLI). "
                    "El gasto de esta llamada NO queda medido en costo_llm_usd ni "
                    "cuenta para el presupuesto ni para el tope mensual.",
                )
                return self._llamar_json_suscripcion(modelo, prompt_sistema, texto, esquema)
            # `input_tokens` NO incluye lo que se escribió o se leyó del
            # caché: son contadores aparte, con precio aparte (ver
            # `costo_usd`). Van siempre en el `uso` que se devuelve y se
            # loguean en DEBUG por llamada: es la única forma de auditar que
            # el caché efectivamente está pegando (no hay forma de verlo
            # contra la API real hoy, sin saldo en la cuenta).
            cache_escritura = respuesta.usage.cache_creation_input_tokens or 0
            cache_lectura = respuesta.usage.cache_read_input_tokens or 0
            uso = {
                "input_tokens": respuesta.usage.input_tokens,
                "output_tokens": respuesta.usage.output_tokens,
                "cache_creation_input_tokens": cache_escritura,
                "cache_read_input_tokens": cache_lectura,
            }
            log.debug(
                "cache LLM %s: creacion=%d lectura=%d (input=%d output=%d)",
                modelo, cache_escritura, cache_lectura,
                uso["input_tokens"], uso["output_tokens"],
            )
            costo = costo_usd(
                modelo, uso["input_tokens"], uso["output_tokens"],
                cache_escritura, cache_lectura,
            )
            self.costo_acumulado_usd += costo
            self._registrar_gasto_mensual(costo)

            ultimo_texto = "".join(
                bloque.text for bloque in respuesta.content if bloque.type == "text"
            )
            try:
                objeto = esquema.model_validate(extraer_json(ultimo_texto))
                return objeto, uso, costo
            except (json.JSONDecodeError, ValidationError) as exc:
                ultimo_error = str(exc)
                log.warning("JSON inválido de %s (intento %d): %s", modelo, intento, ultimo_error)
                if intento == 2:
                    break
                mensajes = [
                    {"role": "user", "content": texto},
                    {"role": "assistant", "content": ultimo_texto},
                    {
                        "role": "user",
                        "content": (
                            "Tu respuesta anterior no es JSON válido para el esquema "
                            f"pedido. Error: {ultimo_error}\n"
                            "Respondé SOLO con el JSON corregido, sin texto alrededor."
                        ),
                    },
                ]

        raise ExtraccionFallida(ultimo_texto, ultimo_error)

    def _llamar_json_suscripcion(
        self,
        modelo: str,
        prompt_sistema: str,
        texto: str,
        esquema: type[BaseModel],
    ):
        """Mismo contrato que `llamar_json`, por la CLI (`core/llm_suscripcion.py`).

        La CLI ya valida contra el JSON Schema del modelo, pero acá se aplica
        IGUAL `extraer_json` + Pydantic, con el mismo reintento único que la
        API: un solo criterio de "JSON válido" para los dos motores.

        Devuelve costo 0.0 (no se pagó nada) y en `uso` los tokens que informa
        la CLI más `costo_nocional_usd`.
        """
        if self.limite_suscripcion_alcanzado:
            # Ya topó en esta corrida: no se relanza la CLI (tardaría y fallaría
            # igual). Las fuentes la dejan subir; ver `LimiteSuscripcion`.
            raise LimiteSuscripcion("suscripcion: tope de uso ya alcanzado en esta corrida")

        pedido = texto
        ultimo_texto = ""
        ultimo_error = ""
        for intento in (1, 2):
            try:
                respuesta = llm_suscripcion.llamar_json(
                    prompt_sistema, pedido, esquema=esquema, modelo=modelo,
                )
            except LimiteSuscripcion:
                self.limite_suscripcion_alcanzado = True
                log.warning(
                    "LLM: la SUSCRIPCION topó su límite de uso; no llamo más a la CLI "
                    "en esta corrida. Lo pendiente queda para la próxima del scheduler.",
                )
                raise

            self.costo_nocional_usd += respuesta.costo_nocional_usd
            uso = {
                "input_tokens": int(respuesta.uso.get("input_tokens") or 0),
                "output_tokens": int(respuesta.uso.get("output_tokens") or 0),
                "cache_creation_input_tokens": int(
                    respuesta.uso.get("cache_creation_input_tokens") or 0
                ),
                "cache_read_input_tokens": int(respuesta.uso.get("cache_read_input_tokens") or 0),
                "costo_nocional_usd": respuesta.costo_nocional_usd,
            }
            log.debug(
                "LLM suscripcion %s: nocional US$%.6f (input=%d output=%d)",
                modelo, respuesta.costo_nocional_usd, uso["input_tokens"], uso["output_tokens"],
            )

            ultimo_texto = respuesta.texto
            try:
                objeto = esquema.model_validate(extraer_json(ultimo_texto))
                return objeto, uso, 0.0
            except (json.JSONDecodeError, ValidationError) as exc:
                ultimo_error = str(exc)
                log.warning(
                    "JSON inválido de %s por suscripcion (intento %d): %s",
                    modelo, intento, ultimo_error,
                )
                # La CLI es de un solo turno: el reintento manda el pedido
                # original con la respuesta mala y el error, igual que el
                # segundo mensaje del camino de la API.
                pedido = (
                    f"{texto}\n\n---\n\nTu respuesta anterior fue:\n{ultimo_texto}\n\n"
                    "No es JSON válido para el esquema pedido. "
                    f"Error: {ultimo_error}\n"
                    "Respondé SOLO con el JSON corregido, sin texto alrededor."
                )

        raise ExtraccionFallida(ultimo_texto, ultimo_error)
