"""Cliente LLM (Anthropic) con validacion estricta de JSON contra Pydantic."""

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

# importar db carga el .env de la raíz (ANTHROPIC_API_KEY)
from core import db as _db  # noqa: F401

log = logging.getLogger(__name__)

DIR_INGEST = Path(__file__).resolve().parents[1]
DIR_PROMPTS = DIR_INGEST / "prompts"
RUTA_PRECIOS = DIR_INGEST / "config" / "precios_llm.yaml"

_RE_BLOQUE_JSON = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)

# Tope de gasto de un `--dry-run`, en USD por corrida. Ver `ClienteLLM`.
TOPE_DRY_RUN_USD_DEFECTO = 0.05
VAR_TOPE_DRY_RUN = "DRY_RUN_TOPE_LLM_USD"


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


def costo_usd(modelo: str, tokens_entrada: int, tokens_salida: int) -> float:
    precios = cargar_precios().get("modelos", {}).get(modelo)
    if not precios:
        log.warning("Sin precio configurado para el modelo %s", modelo)
        return 0.0
    entrada = tokens_entrada / 1_000_000 * float(precios["input_por_millon"])
    salida = tokens_salida / 1_000_000 * float(precios["output_por_millon"])
    return round(entrada + salida, 6)


def extraer_json(texto: str) -> Any:
    """Parsea JSON tolerando bloques ```json ... ```."""
    candidato = texto.strip()
    m = _RE_BLOQUE_JSON.search(candidato)
    if m:
        candidato = m.group(1).strip()
    return json.loads(candidato)


class ClienteLLM:
    """Envoltorio fino sobre el SDK de Anthropic.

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
      `tope_dry_run_usd`). Es un **stop-loss**, no un presupuesto exacto: se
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
    """

    MODELO_BARATO = "claude-haiku-4-5"

    def __init__(
        self,
        dry_run: bool = False,
        api_key: str | None = None,
        tope_dry_run: float | None = None,
    ):
        self.dry_run = dry_run
        self._api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self._cliente = None
        self.costo_acumulado_usd = 0.0
        self.tope_dry_run = tope_dry_run_usd() if tope_dry_run is None else max(0.0, tope_dry_run)
        self.presupuesto_dry_run_agotado = False

    @property
    def cliente(self):
        if self._cliente is None:
            import anthropic

            if not self._api_key:
                raise RuntimeError("Falta ANTHROPIC_API_KEY en el .env de la raíz.")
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

        mensajes: list[dict] = [{"role": "user", "content": texto}]
        ultimo_texto = ""
        ultimo_error = ""

        for intento in (1, 2):
            respuesta = self.cliente.messages.create(
                model=modelo,
                max_tokens=max_tokens,
                system=prompt_sistema,
                messages=mensajes,
            )
            uso = {
                "input_tokens": respuesta.usage.input_tokens,
                "output_tokens": respuesta.usage.output_tokens,
            }
            costo = costo_usd(modelo, uso["input_tokens"], uso["output_tokens"])
            self.costo_acumulado_usd += costo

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
