"""Respaldo del LLM por la CLI de Claude Code, que corre bajo la SUSCRIPCIÓN.

QUÉ ES Y QUÉ NO ES
Cuando la API devuelve `credit balance is too low`, este módulo reintenta la
misma extracción invocando `claude -p` (Claude Code headless), que se autentica
con la sesión local del usuario y por lo tanto **no consume créditos de API**.

⚠️ ADVERTENCIA, PORQUE NO ES GRATIS EN EL SENTIDO QUE PARECE
Una suscripción Claude Max es un producto de uso INTERACTIVO (Claude.ai y Claude
Code), no un reemplazo de la API para una tubería con scheduler. Usarla así:

  * está fuera de lo que la suscripción está pensada para cubrir;
  * tiene límites pensados para una persona escribiendo, no para 48 corridas
    diarias, y cuando se topan no avisan como un 429 de la API sino que
    degradan la sesión interactiva del usuario;
  * no tiene presupuesto por corrida, ni `usage`, ni costo medible: todo lo que
    el observatorio construyó para vigilar el gasto (`costo_llm_usd`,
    `PRESUPUESTO_LLM_USD`, `api_call_counters`) queda ciego;
  * es más lento y más frágil (proceso externo, sin reintentos del SDK).

Por eso el respaldo:
  * está APAGADO por defecto y se prende con `LLM_RESPALDO_SUSCRIPCION=1`;
  * sólo se activa ante un error de SALDO, nunca ante otro fallo;
  * registra un WARNING en cada uso, para que la ceguera de costo quede visible
    en el log en vez de ser silenciosa.

Es un puente para no perder cobertura mientras se recarga la cuenta. La medición
del 2026-08-22 dice que ese puente cuesta poco cerrar: `vialidad_nacional` gastó
**$6,22 en 6 días** y `medios` **$2,06**, o sea del orden de $35–40 al mes por
todo el sistema.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess

log = logging.getLogger(__name__)

#: Variable que lo habilita. Ausente o distinta de "1" ⇒ el respaldo no existe.
VAR_HABILITAR = "LLM_RESPALDO_SUSCRIPCION"
#: Segundos que se le dan a la CLI. Es un proceso externo que arranca un runtime
#: entero, así que el timeout es holgado comparado con el del SDK.
TIMEOUT_S = 180

#: Lo que hace que un fallo sea DE SALDO y no otra cosa. Se compara contra el
#: texto del error; si el mensaje de la API cambia, el respaldo deja de
#: dispararse y volvemos al comportamiento de antes, que es la falla segura.
_MARCAS_SALDO = (
    "credit balance is too low",
    "credit balance too low",
    "insufficient credit",
)

_CERCA_JSON = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def habilitado() -> bool:
    return os.getenv(VAR_HABILITAR, "").strip() == "1"


def es_error_de_saldo(exc: BaseException) -> bool:
    """`True` sólo si el error es por crédito agotado, no por cualquier 400."""
    texto = str(exc).lower()
    return any(marca in texto for marca in _MARCAS_SALDO)


def disponible() -> bool:
    return shutil.which("claude") is not None


def _sin_cerca(texto: str) -> str:
    """`claude -p` devuelve el JSON dentro de una cerca markdown."""
    m = _CERCA_JSON.match(texto)
    return m.group(1) if m else texto


def llamar_json(prompt_sistema: str, texto: str, *, timeout_s: int = TIMEOUT_S) -> str:
    """Corre la extracción por la CLI y devuelve el texto crudo de la respuesta.

    No parsea ni valida: devuelve lo mismo que devolvería la API para que el
    llamador aplique EXACTAMENTE el mismo `extraer_json` + Pydantic. Si el
    respaldo tuviera su propio parseo, un día divergirían y nadie lo notaría.

    Levanta `RuntimeError` ante cualquier problema; el llamador lo trata como un
    intento fallido más.
    """
    if not disponible():
        raise RuntimeError("respaldo por suscripcion: la CLI `claude` no esta en el PATH")

    # El prompt de sistema va PEGADO al pedido, no por `--system-prompt`: así el
    # respaldo usa exactamente el mismo texto que la API y no hay dos versiones
    # del prompt que puedan divergir.
    entrada = f"{prompt_sistema}\n\n---\n\n{texto}"
    try:
        proceso = subprocess.run(
            ["claude", "-p", "--output-format", "text"],
            input=entrada,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            # Sin heredar el cwd del repo: la CLI no tiene nada que leer del
            # proyecto y no queremos que se lleve contexto de archivos.
            cwd="/tmp",
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"respaldo por suscripcion: timeout a los {timeout_s}s") from exc
    except OSError as exc:
        raise RuntimeError(f"respaldo por suscripcion: no se pudo ejecutar: {exc}") from exc

    if proceso.returncode != 0:
        detalle = (proceso.stderr or "").strip()[:200]
        raise RuntimeError(f"respaldo por suscripcion: salida {proceso.returncode}: {detalle}")

    salida = _sin_cerca((proceso.stdout or "").strip())
    if not salida:
        raise RuntimeError("respaldo por suscripcion: la CLI no devolvio nada")
    return salida


def json_valido(salida: str) -> bool:
    """Sólo para tests y diagnóstico: si el crudo parsea como JSON."""
    try:
        json.loads(salida)
    except (json.JSONDecodeError, TypeError):
        return False
    return True
