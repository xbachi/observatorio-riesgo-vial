"""El respaldo por suscripción: cuándo se activa y, sobre todo, cuándo NO.

Existe porque el 2026-08-22 se agotó el crédito de la API y `vialidad_nacional`
dejó de extraer los km y fechas del texto libre. El respaldo corre la MISMA
extracción por la CLI de Claude Code, que va contra la suscripción del usuario.

Es un puente, no una arquitectura: por ese camino no hay `usage`, así que
`costo_llm_usd`, el presupuesto por corrida y el tope mensual quedan ciegos.
Los tests de acá fijan las tres guardas que lo hacen aceptable: apagado por
defecto, sólo ante error de SALDO, y ruidoso cuando se usa.
"""

import logging

import pytest

from core import llm_suscripcion as respaldo


# --------------------------------------------------------------- habilitación

def test_apagado_por_defecto(monkeypatch):
    monkeypatch.delenv(respaldo.VAR_HABILITAR, raising=False)
    assert respaldo.habilitado() is False


def test_solo_se_prende_con_el_valor_exacto(monkeypatch):
    for valor, esperado in (("1", True), ("0", False), ("true", False), ("", False)):
        monkeypatch.setenv(respaldo.VAR_HABILITAR, valor)
        assert respaldo.habilitado() is esperado


# -------------------------------------------------------- qué es error de saldo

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


# ----------------------------------------------------------------- la salida

def test_saca_la_cerca_markdown_que_pone_la_cli():
    assert respaldo._sin_cerca('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert respaldo._sin_cerca('```\n{"a": 1}\n```') == '{"a": 1}'
    # Sin cerca no toca nada.
    assert respaldo._sin_cerca('{"a": 1}') == '{"a": 1}'


def test_una_cli_que_falla_levanta_runtime_error(monkeypatch):
    import subprocess

    def _falla(*a, **k):
        return subprocess.CompletedProcess(a, returncode=1, stdout="", stderr="no auth")

    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: "/usr/bin/claude")
    monkeypatch.setattr(subprocess, "run", _falla)
    with pytest.raises(RuntimeError, match="salida 1"):
        respaldo.llamar_json("sistema", "texto")


def test_una_cli_que_devuelve_vacio_no_pasa_por_exito(monkeypatch):
    import subprocess

    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: "/usr/bin/claude")
    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="   \n", stderr=""),
    )
    with pytest.raises(RuntimeError, match="no devolvio nada"):
        respaldo.llamar_json("sistema", "texto")


def test_sin_cli_en_el_path_lo_dice(monkeypatch):
    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: None)
    with pytest.raises(RuntimeError, match="no esta en el PATH"):
        respaldo.llamar_json("sistema", "texto")


def test_el_prompt_de_sistema_viaja_con_el_texto(monkeypatch):
    """Un solo prompt, no dos versiones que puedan divergir."""
    import subprocess

    visto = {}

    def _capturar(*a, **k):
        visto["input"] = k.get("input", "")
        return subprocess.CompletedProcess(a, 0, stdout='{"ok": true}', stderr="")

    monkeypatch.setattr(respaldo.shutil, "which", lambda _n: "/usr/bin/claude")
    monkeypatch.setattr(subprocess, "run", _capturar)
    respaldo.llamar_json("PROMPT-SISTEMA", "TEXTO-A-EXTRAER")
    assert "PROMPT-SISTEMA" in visto["input"]
    assert "TEXTO-A-EXTRAER" in visto["input"]


# ------------------------------------------------- integración con ClienteLLM

def _cliente_que_explota(mensaje):
    class _Mensajes:
        def create(self, **_k):
            raise RuntimeError(mensaje)

    class _Cliente:
        messages = _Mensajes()

    return _Cliente()


def _preparar(monkeypatch, mensaje, habilitado):
    from core.llm import ClienteLLM

    cliente = ClienteLLM(api_key="x")
    monkeypatch.setattr(type(cliente), "cliente", property(lambda _s: _cliente_que_explota(mensaje)))
    monkeypatch.setenv(respaldo.VAR_HABILITAR, "1" if habilitado else "0")
    return cliente


class _Esquema(__import__("pydantic").BaseModel):
    ok: bool


def test_con_saldo_agotado_y_respaldo_prendido_usa_la_cli(monkeypatch, caplog):
    monkeypatch.setattr(respaldo, "llamar_json", lambda *_a, **_k: '{"ok": true}')
    cliente = _preparar(monkeypatch, "credit balance is too low", habilitado=True)
    with caplog.at_level(logging.WARNING):
        objeto, uso, costo = cliente.llamar_json(
            "claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)
    assert objeto.ok is True
    # El costo 0.0 NO significa gratis: significa que no se pudo medir, y por
    # eso el WARNING tiene que estar.
    assert costo == 0.0 and uso == {}
    assert "SUSCRIPCION" in caplog.text
    assert "NO queda medido" in caplog.text


def test_con_saldo_agotado_y_respaldo_APAGADO_falla_como_antes(monkeypatch):
    cliente = _preparar(monkeypatch, "credit balance is too low", habilitado=False)
    with pytest.raises(RuntimeError, match="credit balance"):
        cliente.llamar_json("claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)


def test_otro_error_no_toca_el_respaldo_ni_prendido(monkeypatch):
    llamadas = []
    monkeypatch.setattr(respaldo, "llamar_json", lambda *a, **k: llamadas.append(1) or "{}")
    cliente = _preparar(monkeypatch, "Error code: 429 - rate_limit_error", habilitado=True)
    with pytest.raises(RuntimeError, match="429"):
        cliente.llamar_json("claude-haiku-4-5", "sistema", "texto", _Esquema, max_tokens=64)
    assert llamadas == []
