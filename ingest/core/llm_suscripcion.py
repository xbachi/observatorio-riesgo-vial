"""Motor LLM por la CLI de Claude Code, que corre bajo la SUSCRIPCIÓN (Claude Max).

QUÉ ES
Desde el 2026-10-15 es el motor POR DEFECTO del observatorio (`LLM_MOTOR`
ausente o `suscripcion`, ver `core/llm.py`). Cada extracción se corre con
`claude -p` (Claude Code headless), que se autentica con la sesión local del
usuario y por lo tanto **no consume créditos de API**. La API paga queda sólo
para `LLM_MOTOR=api`, y en ese modo este módulo vuelve a ser lo que era antes:
un respaldo que se dispara únicamente ante `credit balance is too low` y sólo
con `LLM_RESPALDO_SUSCRIPCION=1`.

CÓMO SE LLAMA A LA CLI (y por qué cada bandera)
  * `--output-format json --json-schema <esquema>`: el esquema sale del modelo
    Pydantic (`model_json_schema()`), la CLI valida la salida contra él y la
    devuelve en `structured_output`. Si ese campo no viene se cae al texto de
    `result`. En los dos casos el llamador aplica IGUAL el mismo
    `extraer_json` + Pydantic que al camino de la API: si cada motor tuviera su
    propio parseo, un día divergirían y nadie lo notaría.
  * `--tools ""`, `--strict-mcp-config --mcp-config '{"mcpServers":{}}'`,
    `--safe-mode`: sin herramientas, sin MCP, sin CLAUDE.md, hooks ni plugins.
    Es una extracción de texto, no un agente; y así lo que tenga configurado
    el usuario en su Claude Code no se mete en la tubería.
  * `--system-prompt` corto y neutro: reemplaza el prompt de sistema de Claude
    Code (~3.400 tokens contra ~1.000 medidos el 2026-10-15), que es puro
    gasto de cuota para esto. El prompt del proyecto NO va ahí: viaja pegado al
    pedido por stdin, el mismo texto que recibe la API.
  * `--no-session-persistence`: 48 corridas por día no tienen que llenar el
    historial de sesiones del usuario.
  * `--model haiku|sonnet|opus`: alias de la familia, mapeado desde el id de
    `core/llm.py` (`claude-haiku-4-5` -> `haiku`). OJO: el alias apunta a la
    ÚLTIMA versión de la familia, no necesariamente a la misma que la API.
  * NUNCA `--bare`: ese modo no lee el login (keychain/OAuth) y sólo anda con
    `ANTHROPIC_API_KEY`, o sea que factura a la API.
  * El entorno del proceso hijo va SIN `ANTHROPIC_API_KEY`,
    `ANTHROPIC_AUTH_TOKEN` ni `ANTHROPIC_BASE_URL`: si la CLI ve una key la usa
    antes que el login y la llamada vuelve a ser paga. `core/db.py` carga el
    `.env` en `os.environ`, así que una key vieja en el `.env` alcanza para
    que pase.
  * `cwd` = el directorio temporal del sistema (también en Windows): la CLI no
    tiene nada que leer del repo.

LÍMITES DE USO
La suscripción tiene topes de uso (ventana de 5 h y semanal) pensados para una
persona, no para un scheduler. Cuando se topan, la CLI sale con error y un
mensaje tipo "You've hit your limit" / 429. Eso se traduce en
`LimiteSuscripcion` (declara `clase_fallo = RATE_LIMIT`, ver `core/http.py`):
`ClienteLLM` deja de llamar a la CLI por el resto de la corrida, las fuentes la
dejan subir hasta el runner, el documento queda en el DLQ (`parse_failures`,
el crudo no se pierde) y la corrida cierra `parcial`; la siguiente del
scheduler lo reintenta. No es un error del parser ni del modelo: es "ahora no".

COSTO
No hay costo en dólares: `costo_llm_usd`, el presupuesto por corrida y el tope
mensual registran 0. La CLI informa igual un `total_cost_usd` NOCIONAL (lo que
habría costado por API, a precio de lista) que `ClienteLLM` acumula aparte en
`costo_nocional_usd`, sólo para tener idea del volumen.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, NamedTuple

log = logging.getLogger(__name__)

#: Respaldo en `LLM_MOTOR=api`: ausente o distinta de "1" ⇒ ante crédito
#: agotado la API falla como siempre, no se cae a la suscripción.
VAR_HABILITAR = "LLM_RESPALDO_SUSCRIPCION"
#: Ruta explícita a la CLI. Opcional: sin ella se busca `claude` en el PATH.
#: Sirve para un servicio de Windows (NSSM), que no siempre hereda el PATH del
#: usuario.
VAR_RUTA_CLI = "LLM_CLAUDE_CLI"
#: Segundos que se le dan a la CLI. Es un proceso externo que arranca un runtime
#: entero, así que el timeout es holgado comparado con el del SDK.
TIMEOUT_S = 180

#: Variables que NO pueden llegar a la CLI: con cualquiera de ellas la CLI
#: factura a la API (o a otro endpoint) en vez de usar el login.
VARS_QUE_FACTURAN_API = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

#: Reemplaza el prompt de sistema de Claude Code. Corto a propósito: las
#: instrucciones de verdad van en el pedido (ver encabezado).
PROMPT_SISTEMA_CLI = (
    "Sos un extractor de datos. Seguí las instrucciones del mensaje y respondé "
    "sólo con el JSON pedido, sin texto alrededor."
)

#: Lo que hace que un fallo de la API sea DE SALDO y no otra cosa. Se compara
#: contra el texto del error; si el mensaje de la API cambia, el respaldo deja
#: de dispararse y volvemos al comportamiento de antes, que es la falla segura.
_MARCAS_SALDO = (
    "credit balance is too low",
    "credit balance too low",
    "insufficient credit",
)

#: Lo que hace que un error DE LA CLI sea por tope de uso de la suscripción.
#: Sólo se mira cuando la CLI ya dijo que hubo error (`is_error` o salida != 0),
#: así que "429" suelto no da falsos positivos sobre una respuesta buena.
_MARCAS_LIMITE = (
    "hit your limit",
    "usage limit",
    "limit reached",
    "rate limit",
    "rate_limit",
    "out of extra usage",
    "429",
)

_CERCA_JSON = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


class LimiteSuscripcion(RuntimeError):
    """La suscripción topó su límite de uso (5 h / semanal / 429).

    Subclase de `RuntimeError` para que cualquier `except Exception` viejo la
    siga atrapando, pero distinta para que las fuentes la dejen pasar: no es un
    fallo de ESTE documento, es que no se puede seguir hasta que se resetee.
    """

    # Protocolo de `core/http.py::_clasificar_directo`: el runner la guarda como
    # RATE_LIMIT, que el cortacircuito trata como transitoria.
    clase_fallo = "RATE_LIMIT"


class RespuestaSuscripcion(NamedTuple):
    """Lo que devuelve `llamar_json`.

    `texto` es JSON crudo (sin parsear ni validar); `costo_nocional_usd` es lo
    que la CLI dice que habría costado por API (no se pagó); `uso` son los
    contadores de tokens que informa la CLI, tal cual.
    """

    texto: str
    costo_nocional_usd: float
    uso: dict


def habilitado() -> bool:
    """Respaldo ante crédito agotado, SÓLO relevante con `LLM_MOTOR=api`."""
    return os.getenv(VAR_HABILITAR, "").strip() == "1"


def es_error_de_saldo(exc: BaseException) -> bool:
    """`True` sólo si el error es por crédito agotado, no por cualquier 400."""
    texto = str(exc).lower()
    return any(marca in texto for marca in _MARCAS_SALDO)


def es_limite_de_uso(texto: str, status: int | None = None) -> bool:
    """`True` si el error de la CLI es por el tope de uso de la suscripción."""
    if status == 429:
        return True
    bajo = (texto or "").lower()
    return any(marca in bajo for marca in _MARCAS_LIMITE)


def ejecutable() -> str | None:
    """Ruta completa de la CLI: `LLM_CLAUDE_CLI` si está, si no `claude` del PATH.

    En Windows conviene el instalador nativo (`claude.exe`): un `claude.cmd` de
    npm pasa los argumentos por `cmd.exe`, que se come las comillas del esquema
    JSON."""
    explicita = (os.getenv(VAR_RUTA_CLI) or "").strip()
    if explicita:
        return shutil.which(explicita)
    return shutil.which("claude")


def disponible() -> bool:
    return ejecutable() is not None


def alias_modelo(modelo: str | None) -> str | None:
    """`claude-haiku-4-5` -> `haiku`, `claude-sonnet-4-6` -> `sonnet`.

    Un id que no es de ninguna familia conocida pasa tal cual (la CLI acepta
    nombres completos); `None` deja que la CLI elija.
    """
    if not modelo:
        return None
    bajo = modelo.lower()
    for familia in ("haiku", "sonnet", "opus"):
        if familia in bajo:
            return familia
    return modelo


def entorno_hijo() -> dict[str, str]:
    """Copia de `os.environ` sin las variables que harían facturar a la API."""
    return {k: v for k, v in os.environ.items() if k not in VARS_QUE_FACTURAN_API}


def _sin_cerca(texto: str) -> str:
    """`claude -p` a veces devuelve el JSON dentro de una cerca markdown."""
    m = _CERCA_JSON.match(texto)
    return m.group(1) if m else texto


def _esquema_json(esquema: Any) -> dict | None:
    """Acepta un modelo Pydantic (clase) o un dict ya armado."""
    if esquema is None:
        return None
    if isinstance(esquema, dict):
        return esquema
    return esquema.model_json_schema()


def _parsear_salida(stdout: str) -> dict | None:
    """El JSON de `--output-format json`. Normalmente es todo stdout; por las
    dudas se prueba también línea por línea desde el final (alguna versión de
    la CLI imprime avisos antes)."""
    crudo = (stdout or "").strip()
    if not crudo:
        return None
    try:
        dato = json.loads(crudo)
        return dato if isinstance(dato, dict) else None
    except json.JSONDecodeError:
        pass
    for linea in reversed(crudo.splitlines()):
        linea = linea.strip()
        if not linea.startswith("{"):
            continue
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(dato, dict):
            return dato
    return None


def armar_comando(ruta_cli: str, *, esquema: dict | None, modelo: str | None) -> list[str]:
    comando = [
        ruta_cli, "-p",
        "--output-format", "json",
        "--tools", "",
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--safe-mode",
        "--no-session-persistence",
        "--system-prompt", PROMPT_SISTEMA_CLI,
    ]
    if esquema is not None:
        comando += ["--json-schema", json.dumps(esquema, ensure_ascii=False)]
    alias = alias_modelo(modelo)
    if alias:
        comando += ["--model", alias]
    return comando


def llamar_json(
    prompt_sistema: str,
    texto: str,
    *,
    esquema: Any = None,
    modelo: str | None = None,
    timeout_s: int = TIMEOUT_S,
) -> RespuestaSuscripcion:
    """Corre la extracción por la CLI y devuelve el JSON crudo de la respuesta.

    No valida contra Pydantic: devuelve texto para que el llamador aplique
    EXACTAMENTE el mismo `extraer_json` + Pydantic que al camino de la API.

    Levanta `LimiteSuscripcion` ante el tope de uso y `RuntimeError` ante
    cualquier otro problema (CLI ausente, sin login, timeout, salida vacía).
    """
    ruta_cli = ejecutable()
    if ruta_cli is None:
        raise RuntimeError("suscripcion: la CLI `claude` no esta en el PATH")

    # El prompt de sistema del proyecto va PEGADO al pedido: así la CLI recibe
    # exactamente el mismo texto que la API y no hay dos versiones del prompt
    # que puedan divergir.
    entrada = f"{prompt_sistema}\n\n---\n\n{texto}"
    comando = armar_comando(ruta_cli, esquema=_esquema_json(esquema), modelo=modelo)
    try:
        proceso = subprocess.run(
            comando,
            input=entrada,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_s,
            env=entorno_hijo(),
            # Sin heredar el cwd del repo: la CLI no tiene nada que leer del
            # proyecto y no queremos que se lleve contexto de archivos.
            cwd=tempfile.gettempdir(),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"suscripcion: timeout a los {timeout_s}s") from exc
    except OSError as exc:
        raise RuntimeError(f"suscripcion: no se pudo ejecutar la CLI: {exc}") from exc

    salida = _parsear_salida(proceso.stdout)
    stderr = (proceso.stderr or "").strip()

    if salida is None or proceso.returncode != 0 or salida.get("is_error"):
        mensaje = str((salida or {}).get("result") or "") or stderr or (proceso.stdout or "")
        status = (salida or {}).get("api_error_status")
        if es_limite_de_uso(f"{mensaje}\n{stderr}", status if isinstance(status, int) else None):
            raise LimiteSuscripcion(f"suscripcion: tope de uso alcanzado: {mensaje.strip()[:200]}")
        if salida is None and proceso.returncode == 0:
            raise RuntimeError("suscripcion: la CLI no devolvio nada")
        raise RuntimeError(
            f"suscripcion: salida {proceso.returncode}"
            + (f" (status {status})" if status else "")
            + f": {mensaje.strip()[:200]}"
        )

    estructurado = salida.get("structured_output")
    if estructurado is not None:
        crudo = json.dumps(estructurado, ensure_ascii=False)
    else:
        crudo = _sin_cerca(str(salida.get("result") or "").strip())
    if not crudo:
        raise RuntimeError("suscripcion: la CLI no devolvio nada")

    try:
        costo = float(salida.get("total_cost_usd") or 0.0)
    except (TypeError, ValueError):
        costo = 0.0
    uso = salida.get("usage") if isinstance(salida.get("usage"), dict) else {}
    return RespuestaSuscripcion(texto=crudo, costo_nocional_usd=costo, uso=uso)


def json_valido(salida: str) -> bool:
    """Sólo para tests y diagnóstico: si el crudo parsea como JSON."""
    try:
        json.loads(salida)
    except (json.JSONDecodeError, TypeError):
        return False
    return True
