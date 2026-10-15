"""El motor por suscripción (CLI `claude -p`): cuándo se usa, cómo se la llama y
qué pasa cuando topa el límite de uso.

Historia: nació como respaldo ante el crédito de API agotado (2026-08-22) y
desde el 2026-10-15 es el motor POR DEFECTO (`LLM_MOTOR=suscripcion`). La API
paga sólo corre con `LLM_MOTOR=api`, y en ese modo el respaldo viejo sigue con
sus tres guardas: apagado por defecto, sólo ante error de SALDO, y ruidoso.

Ningún test de acá lanza la CLI de verdad: `subprocess.run` va siempre
reemplazado (ver también el fixture de `conftest.py`).
"""

import json
import logging
import subprocess

import pytest
from pydantic import BaseModel

from core import llm_suscripcion as respaldo
from core.llm import (
    MOTOR_API,
    MOTOR_SUSCRIPCION,
    ClienteLLM,
    ExtraccionFallida,
    LimiteSuscripcion,
    llm_disponible,
    motor_llm,
)


class _Esquema(BaseModel):
    ok: bool


def _salida_cli(**campos) -> str:
    """Lo que imprime `claude -p --output-format json`, con lo que importa."""
    base = {
        "type": "result", "subtype": "success", "is_error": False,
        "api_error_status": None, "result": "", "total_cost_usd": 0.0012,
        "usage": {"input_tokens": 10, "output_tokens": 5,
                  "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
    }
    base.update(campos)
    return json.dumps(base)


def _cli_falsa(monkeypatch, stdout: str = "", returncode: int = 0, stderr: str = ""):
    """Reemplaza la CLI: registra cada llamada y devuelve siempre lo mismo."""
    llamadas = []

    def _run(cmd, **kwargs):
        llamadas.append({"cmd": cmd, **kwargs})
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: "/usr/bin/claude")
    monkeypatch.setattr(respaldo.subprocess, "run", _run)
    return llamadas


# ------------------------------------------------------------------ el motor

def test_el_motor_por_defecto_es_la_suscripcion(monkeypatch):
    monkeypatch.delenv("LLM_MOTOR", raising=False)
    assert motor_llm() == MOTOR_SUSCRIPCION
    assert ClienteLLM().motor == MOTOR_SUSCRIPCION


def test_la_api_solo_si_se_pide_explicitamente(monkeypatch):
    monkeypatch.setenv("LLM_MOTOR", "api")
    assert motor_llm() == MOTOR_API
    monkeypatch.setenv("LLM_MOTOR", " API ")
    assert motor_llm() == MOTOR_API


def test_un_valor_raro_cae_a_la_suscripcion_y_no_a_la_api(monkeypatch, caplog):
    """Mejor la suscripción que facturar a la API por un typo."""
    monkeypatch.setenv("LLM_MOTOR", "apii")
    with caplog.at_level(logging.WARNING):
        assert motor_llm() == MOTOR_SUSCRIPCION
    assert "LLM_MOTOR" in caplog.text


def test_disponible_depende_del_motor(monkeypatch):
    monkeypatch.setenv("LLM_MOTOR", "suscripcion")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-algo")
    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: None)
    assert llm_disponible() is False  # con key y todo: la suscripción no la usa

    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: "/usr/bin/claude")
    assert llm_disponible() is True

    monkeypatch.setenv("LLM_MOTOR", "api")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert llm_disponible() is False


def test_la_ruta_explicita_de_la_cli_gana_sobre_el_path(monkeypatch):
    vistos = []
    monkeypatch.setattr(respaldo.shutil, "which", lambda n: vistos.append(n) or n)
    monkeypatch.setenv(respaldo.VAR_RUTA_CLI, r"C:\Users\x\.local\bin\claude.exe")
    assert respaldo.ejecutable() == r"C:\Users\x\.local\bin\claude.exe"
    monkeypatch.delenv(respaldo.VAR_RUTA_CLI)
    assert respaldo.ejecutable() == "claude"


# ------------------------------------------------- respaldo (sólo modo api)

def test_respaldo_apagado_por_defecto(monkeypatch):
    monkeypatch.delenv(respaldo.VAR_HABILITAR, raising=False)
    assert respaldo.habilitado() is False


def test_respaldo_solo_se_prende_con_el_valor_exacto(monkeypatch):
    for valor, esperado in (("1", True), ("0", False), ("true", False), ("", False)):
        monkeypatch.setenv(respaldo.VAR_HABILITAR, valor)
        assert respaldo.habilitado() is esperado


@pytest.mark.parametrize("mensaje", [
    "Error code: 400 - Your credit balance is too low to access the Anthropic API",
    "credit balance too low",
    "INSUFFICIENT CREDIT",
])
def test_reconoce_el_error_de_saldo(mensaje):
    assert respaldo.es_error_de_saldo(Exception(mensaje)) is True


@pytest.mark.parametrize("mensaje", [
    "Error code: 400 - invalid_request_error: bad schema",
    "Error code: 401 - authentication_error",
    "Error code: 429 - rate_limit_error",
    "Error code: 529 - overloaded_error",
    "Connection error",
])
def test_NO_se_dispara_con_ningun_otro_fallo(mensaje):
    """La guarda que importa: un 429 o un esquema roto tienen que seguir
    fallando como antes. Si el respaldo se comiera cualquier error, taparía
    problemas reales y encima gastaría la suscripción al pedo."""
    assert respaldo.es_error_de_saldo(Exception(mensaje)) is False


# ------------------------------------------------------- cómo se llama a la CLI

@pytest.mark.parametrize("modelo, alias", [
    ("claude-haiku-4-5", "haiku"),
    ("claude-sonnet-4-6", "sonnet"),
    ("claude-opus-4-1", "opus"),
    ("modelo-raro", "modelo-raro"),
    (None, None),
])
def test_el_modelo_se_mapea_al_alias_de_la_familia(modelo, alias):
    assert respaldo.alias_modelo(modelo) == alias


def test_el_entorno_del_hijo_no_lleva_nada_que_facture_a_la_api(monkeypatch):
    """Con cualquiera de las tres, la CLI factura a la API en vez de usar el
    login. `core/db.py` carga el `.env` en `os.environ`: una key vieja ahí
    alcanzaba para que pasara."""
    for var in respaldo.VARS_QUE_FACTURAN_API:
        monkeypatch.setenv(var, "x")
    monkeypatch.setenv("OTRA_VARIABLE", "se queda")
    entorno = respaldo.entorno_hijo()
    assert not set(respaldo.VARS_QUE_FACTURAN_API) & set(entorno)
    assert entorno["OTRA_VARIABLE"] == "se queda"


def test_la_cli_se_llama_con_esquema_sin_herramientas_y_sin_bare(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no-tiene-que-llegar")
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": True}))

    respaldo.llamar_json("PROMPT", "TEXTO", esquema=_Esquema, modelo="claude-sonnet-4-6")

    (llamada,) = llamadas
    cmd = llamada["cmd"]
    assert cmd[0] == "/usr/bin/claude" and "-p" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == _Esquema.model_json_schema()
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in cmd
    assert json.loads(cmd[cmd.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert "--safe-mode" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--model") + 1] == "sonnet"
    # `--bare` no lee el login: sólo anda con API key, o sea que factura.
    assert "--bare" not in cmd
    assert "ANTHROPIC_API_KEY" not in llamada["env"]
    assert llamada["cwd"] == respaldo.tempfile.gettempdir()


def test_el_prompt_de_sistema_viaja_con_el_texto(monkeypatch):
    """Un solo prompt, el mismo que recibe la API: no dos versiones que puedan
    divergir."""
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": True}))
    respaldo.llamar_json("PROMPT-SISTEMA", "TEXTO-A-EXTRAER")
    assert "PROMPT-SISTEMA" in llamadas[0]["input"]
    assert "TEXTO-A-EXTRAER" in llamadas[0]["input"]


# ----------------------------------------------------------------- la salida

def test_usa_structured_output_y_el_costo_nocional(monkeypatch):
    _cli_falsa(monkeypatch, _salida_cli(
        structured_output={"ok": True}, result="texto libre", total_cost_usd=0.0042,
    ))
    respuesta = respaldo.llamar_json("s", "t", esquema=_Esquema)
    assert json.loads(respuesta.texto) == {"ok": True}
    assert respuesta.costo_nocional_usd == pytest.approx(0.0042)
    assert respuesta.uso["input_tokens"] == 10


def test_sin_structured_output_cae_al_texto_de_result(monkeypatch):
    _cli_falsa(monkeypatch, _salida_cli(result='```json\n{"ok": false}\n```'))
    assert json.loads(respaldo.llamar_json("s", "t").texto) == {"ok": False}


def test_saca_la_cerca_markdown_que_pone_la_cli():
    assert respaldo._sin_cerca('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert respaldo._sin_cerca('```\n{"a": 1}\n```') == '{"a": 1}'
    # Sin cerca no toca nada.
    assert respaldo._sin_cerca('{"a": 1}') == '{"a": 1}'


def test_tolera_avisos_antes_del_json(monkeypatch):
    _cli_falsa(monkeypatch, "aviso suelto\n" + _salida_cli(structured_output={"ok": True}))
    assert json.loads(respaldo.llamar_json("s", "t").texto) == {"ok": True}


@pytest.mark.parametrize("salida, rc", [
    (_salida_cli(is_error=True, api_error_status=429, result="API Error: 429"), 1),
    (_salida_cli(is_error=True, result="You've hit your limit · resets 5pm"), 1),
    (_salida_cli(is_error=True, result="Claude AI usage limit reached|1760000000"), 0),
])
def test_el_tope_de_uso_es_una_excepcion_aparte(monkeypatch, salida, rc):
    _cli_falsa(monkeypatch, salida, returncode=rc)
    with pytest.raises(LimiteSuscripcion):
        respaldo.llamar_json("s", "t")


def test_el_tope_de_uso_se_clasifica_como_rate_limit():
    """Así lo guarda el runner en `ingestion_runs.clase_fallo`, y el
    cortacircuito lo trata como transitorio."""
    from core.http import ClaseFallo, clasificar_fallo

    assert clasificar_fallo(LimiteSuscripcion("x")) == ClaseFallo.RATE_LIMIT


def test_otro_error_de_la_cli_no_es_tope_de_uso(monkeypatch):
    _cli_falsa(monkeypatch, _salida_cli(
        is_error=True, api_error_status=404, result="There's an issue with the selected model",
    ), returncode=1)
    with pytest.raises(RuntimeError, match="status 404") as info:
        respaldo.llamar_json("s", "t")
    assert not isinstance(info.value, LimiteSuscripcion)


def test_una_cli_que_falla_sin_json_levanta_runtime_error(monkeypatch):
    _cli_falsa(monkeypatch, "", returncode=1, stderr="no auth")
    with pytest.raises(RuntimeError, match="salida 1"):
        respaldo.llamar_json("sistema", "texto")


def test_una_cli_que_devuelve_vacio_no_pasa_por_exito(monkeypatch):
    _cli_falsa(monkeypatch, "   \n")
    with pytest.raises(RuntimeError, match="no devolvio nada"):
        respaldo.llamar_json("sistema", "texto")


def test_sin_cli_en_el_path_lo_dice(monkeypatch):
    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: None)
    with pytest.raises(RuntimeError, match="no esta en el PATH"):
        respaldo.llamar_json("sistema", "texto")


# ------------------------------------------- ClienteLLM con motor suscripción

def _cliente_suscripcion(**kwargs) -> tuple[ClienteLLM, list]:
    """Sin base: los topes mensuales se reemplazan por dobles que anotan."""
    anotado: list = []
    cliente = ClienteLLM(
        motor="suscripcion",
        verificar_tope_mensual=lambda: anotado.append("verificar") or True,
        registrar_gasto_mensual=lambda usd: anotado.append(("registrar", usd)),
        **kwargs,
    )
    return cliente, anotado


def test_suscripcion_extrae_con_costo_cero_y_nocional_aparte(monkeypatch):
    llamadas = _cli_falsa(monkeypatch, _salida_cli(
        structured_output={"ok": True}, total_cost_usd=0.003,
    ))
    cliente, anotado = _cliente_suscripcion()

    objeto, uso, costo = cliente.llamar_json("claude-haiku-4-5", "s", "t", _Esquema)

    assert objeto.ok is True and costo == 0.0
    assert cliente.costo_acumulado_usd == 0.0
    assert cliente.costo_nocional_usd == pytest.approx(0.003)
    assert uso["costo_nocional_usd"] == pytest.approx(0.003)
    # El tope mensual es en dólares: ni se consulta (aunque diga "agotado") ni
    # se le suma nada. Un mes con la API agotada no frena la suscripción.
    assert anotado == []
    assert len(llamadas) == 1


def test_suscripcion_json_invalido_reintenta_una_vez_y_falla(monkeypatch):
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": "quizas"}))
    cliente, _ = _cliente_suscripcion()
    with pytest.raises(ExtraccionFallida):
        cliente.llamar_json("claude-sonnet-4-6", "s", "TEXTO", _Esquema)
    assert len(llamadas) == 2
    assert "TEXTO" in llamadas[1]["input"] and "quizas" in llamadas[1]["input"]


def test_suscripcion_con_tope_de_uso_no_vuelve_a_lanzar_la_cli(monkeypatch, caplog):
    """La corrida tiene que terminar rápido: después del primer tope, cada
    llamada levanta lo mismo sin arrancar otro proceso."""
    llamadas = _cli_falsa(monkeypatch, _salida_cli(
        is_error=True, api_error_status=429, result="rate limit",
    ), returncode=1)
    cliente, _ = _cliente_suscripcion()

    with caplog.at_level(logging.WARNING):
        with pytest.raises(LimiteSuscripcion):
            cliente.llamar_json("claude-haiku-4-5", "s", "t", _Esquema)
    assert cliente.limite_suscripcion_alcanzado
    assert "límite de uso" in caplog.text

    for _ in range(3):
        with pytest.raises(LimiteSuscripcion):
            cliente.llamar_json("claude-haiku-4-5", "s", "t", _Esquema)
    assert len(llamadas) == 1


def test_suscripcion_en_dry_run_tampoco_llama_al_modelo_caro(monkeypatch):
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": True}))
    cliente, _ = _cliente_suscripcion(dry_run=True)
    objeto, _, costo = cliente.llamar_json("claude-sonnet-4-6", "s", "t", _Esquema)
    assert objeto is None and costo == 0.0
    assert llamadas == []


# ------------------------------------- ClienteLLM con motor api + respaldo

def _cliente_que_explota(mensaje):
    class _Mensajes:
        def create(self, **_k):
            raise RuntimeError(mensaje)

    class _Cliente:
        messages = _Mensajes()

    return _Cliente()


def _preparar_api(monkeypatch, mensaje, habilitado):
    cliente = ClienteLLM(
        api_key="x", motor="api",
        verificar_tope_mensual=lambda: False, registrar_gasto_mensual=lambda _u: None,
    )
    monkeypatch.setattr(type(cliente), "cliente", property(lambda _s: _cliente_que_explota(mensaje)))
    monkeypatch.setenv(respaldo.VAR_HABILITAR, "1" if habilitado else "0")
    return cliente


def test_api_con_saldo_agotado_y_respaldo_prendido_usa_la_cli(monkeypatch, caplog):
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": True}))
    cliente = _preparar_api(monkeypatch, "credit balance is too low", habilitado=True)
    with caplog.at_level(logging.WARNING):
        objeto, uso, costo = cliente.llamar_json(
            "claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)
    assert objeto.ok is True
    assert costo == 0.0 and cliente.costo_acumulado_usd == 0.0
    assert len(llamadas) == 1
    # En modo api el operador espera ver el gasto: el WARNING avisa que esta
    # llamada no entra en `costo_llm_usd`.
    assert "SUSCRIPCION" in caplog.text
    assert "NO queda medido" in caplog.text


def test_api_con_saldo_agotado_y_respaldo_APAGADO_falla_como_antes(monkeypatch):
    cliente = _preparar_api(monkeypatch, "credit balance is too low", habilitado=False)
    with pytest.raises(RuntimeError, match="credit balance"):
        cliente.llamar_json("claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)


def test_api_otro_error_no_toca_el_respaldo_ni_prendido(monkeypatch):
    llamadas = _cli_falsa(monkeypatch, _salida_cli(structured_output={"ok": True}))
    cliente = _preparar_api(monkeypatch, "Error code: 429 - rate_limit_error", habilitado=True)
    with pytest.raises(RuntimeError, match="429"):
        cliente.llamar_json("claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)
    assert llamadas == []


# ------------------------------------- las fuentes dejan subir el tope de uso

class _LlmQueTopa:
    """Stub del cliente: la suscripción ya topó su límite."""

    dry_run = False
    costo_acumulado_usd = 0.0

    def llamar_json(self, *_a, **_k):
        raise LimiteSuscripcion("tope de uso")


def test_dvba_deja_subir_el_tope_de_uso():
    from core.runner import DocumentoCrudo
    from sources.dvba.fuente import FuenteDvba

    fuente = FuenteDvba()
    fuente.llm = _LlmQueTopa()
    doc = DocumentoCrudo(url="x", contenido_texto="y", metadatos={"id_noticia": "1"})
    with pytest.raises(LimiteSuscripcion):
        fuente._extraer_con_llm("y", doc)


def test_medios_deja_subir_el_tope_de_uso():
    from core.runner import DocumentoCrudo
    from sources.medios.fuente import FuenteMedios

    fuente = FuenteMedios()
    fuente.llm = _LlmQueTopa()
    doc = DocumentoCrudo(url="x", contenido_texto="y", metadatos={})
    with pytest.raises(LimiteSuscripcion):
        fuente._clasificar(doc, "y")


def test_vialidad_nacional_deja_subir_el_tope_de_uso():
    from sources.vialidad_nacional.fuente import FuenteVialidadNacional, _Pendiente

    fuente = FuenteVialidadNacional()
    fuente.llm = _LlmQueTopa()
    pendiente = _Pendiente(texto="corte", tramo={}, estado="CORTE TOTAL")
    with pytest.raises(LimiteSuscripcion):
        fuente._extraer_con_llm("prompt", pendiente)
