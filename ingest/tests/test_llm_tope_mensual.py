"""Tope MENSUAL de gasto de LLM, en dólares (`core/llm.py`, migración 100).

Hasta acá sólo existía un tope POR CORRIDA (`VN_PRESUPUESTO_LLM_USD`, US$0.50
en `sources/vialidad_nacional/fuente.py`); nada frenaba un mes entero, y eso
fue justo lo que agotó el saldo real de la cuenta sin aviso (medido
2026-08-18: US$55-115/mes).

`ClienteLLM.verificar_tope_mensual` / `registrar_gasto_mensual` son
inyectables a propósito (ver su docstring): la implementación real
(`_tope_mensual_agotado_default` / `_registrar_gasto_mensual_default`) abre su
propia conexión a Postgres, y estos tests no quieren depender de cuánto se
gastó en corridas anteriores ni de tener una base a mano. `test_cuotas.py`
cubre la parte de Postgres (`gasto_del_periodo`/`registrar_gasto`); acá se
cubre la lógica de "cuándo cortar" con dobles.
"""

from __future__ import annotations

from pydantic import BaseModel

from core.llm import (
    CLAVE_GASTO_LLM,
    ClienteLLM,
    TOPE_USD_MENSUAL_LLM_DEFECTO,
    _registrar_gasto_mensual_default,
    _tope_mensual_agotado_default,
    tope_usd_mensual_llm,
)


class Respuesta(BaseModel):
    ok: bool


class _Bloque:
    type = "text"
    text = '{"ok": true}'


class _Uso:
    input_tokens = 100
    output_tokens = 50
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0


class _RespuestaFalsa:
    content = [_Bloque()]
    usage = _Uso()


class _ClienteFalso:
    def __init__(self):
        self.llamadas = 0
        self.messages = self

    def create(self, **_kwargs):
        self.llamadas += 1
        return _RespuestaFalsa()


def _llamar(llm: ClienteLLM):
    return llm.llamar_json("claude-sonnet-4-6", "sistema", "texto", Respuesta, max_tokens=100)


def test_tope_usd_mensual_llm_tiene_un_default_positivo(monkeypatch):
    monkeypatch.delenv("TOPE_USD_MENSUAL_LLM", raising=False)
    assert tope_usd_mensual_llm() == TOPE_USD_MENSUAL_LLM_DEFECTO
    assert TOPE_USD_MENSUAL_LLM_DEFECTO == 15.0  # decisión del usuario (2026-08-18)


def test_tope_usd_mensual_llm_respeta_la_env(monkeypatch):
    monkeypatch.setenv("TOPE_USD_MENSUAL_LLM", "42.5")
    assert tope_usd_mensual_llm() == 42.5


def test_por_defecto_usa_las_implementaciones_reales():
    """Sanity check de cableado: sin overrides, `ClienteLLM` apunta a las
    funciones que sí tocan Postgres (no se las invoca acá, sólo se verifica
    la referencia, para no depender de tener una base a mano)."""
    llm = ClienteLLM(dry_run=False, api_key="test")
    assert llm._verificar_tope_mensual is _tope_mensual_agotado_default
    assert llm._registrar_gasto_mensual is _registrar_gasto_mensual_default


def test_agotado_no_llama_al_sdk_y_devuelve_none():
    llamadas_registradas = []
    llm = ClienteLLM(
        dry_run=False, api_key="test", motor="api",
        verificar_tope_mensual=lambda: True,
        registrar_gasto_mensual=llamadas_registradas.append,
    )
    falso = _ClienteFalso()
    llm._cliente = falso

    objeto, uso, costo = _llamar(llm)

    assert objeto is None and costo == 0.0
    assert falso.llamadas == 0
    assert llamadas_registradas == []  # nunca se llegó a gastar nada
    assert llm.tope_mensual_agotado is True


def test_agotado_solo_loguea_una_vez_por_instancia(caplog):
    llm = ClienteLLM(
        dry_run=False, api_key="test", motor="api",
        verificar_tope_mensual=lambda: True,
        registrar_gasto_mensual=lambda usd: None,
    )
    llm._cliente = _ClienteFalso()

    with caplog.at_level("WARNING"):
        _llamar(llm)
        _llamar(llm)
        _llamar(llm)

    avisos = [r for r in caplog.records if "tope MENSUAL" in r.getMessage()]
    assert len(avisos) == 1


def test_no_agotado_llama_al_sdk_y_registra_el_gasto_real():
    gastos = []
    llm = ClienteLLM(
        dry_run=False, api_key="test", motor="api",
        verificar_tope_mensual=lambda: False,
        registrar_gasto_mensual=gastos.append,
    )
    falso = _ClienteFalso()
    llm._cliente = falso

    objeto, _, costo = _llamar(llm)

    assert objeto is not None
    assert falso.llamadas == 1
    assert costo > 0.0
    assert gastos == [costo]
    assert llm.tope_mensual_agotado is False


def test_clave_de_gasto_es_llm_compartida_entre_fuentes():
    """El saldo es del proveedor, no de la fuente: todas comparten la misma
    clave (mismo criterio que `open_meteo` en `core/cuotas.py`)."""
    assert CLAVE_GASTO_LLM == "llm"
