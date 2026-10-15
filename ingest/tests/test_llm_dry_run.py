"""Un `--dry-run` no puede gastar en silencio.

El bug: `ClienteLLM` sólo salteaba el modelo caro (Sonnet) en dry-run. Haiku se
llamaba igual, **sin tope**, y como en dry-run el runner no escribe
`ingestion_runs`, ese gasto no quedaba en ningún lado. Con 460 notas en los
feeds de `medios` eso son cientos de llamadas invisibles.

Estos tests no llaman a la API: le enchufan al cliente un doble que devuelve un
JSON válido y cuenta cuántas veces lo invocaron.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from core.llm import ClienteLLM, costo_usd, tope_dry_run_usd

MODELO_BARATO = "claude-haiku-4-5"
MODELO_CARO = "claude-sonnet-4-6"

# 1000 tokens de entrada + 1000 de salida con los precios de Haiku
# (US$1 y US$5 por millón) = US$ 0.006 por llamada.
TOKENS = 1000
COSTO_POR_LLAMADA = 0.006


class Respuesta(BaseModel):
    ok: bool


class _Bloque:
    type = "text"
    text = '{"ok": true}'


class _Uso:
    input_tokens = TOKENS
    output_tokens = TOKENS
    # Sin caché de por medio (estos tests no lo ejercitan): igual que
    # devolvería la API real cuando `cache_control` no encontró nada
    # cacheable (ver `test_llm_cache.py`).
    cache_creation_input_tokens = 0
    cache_read_input_tokens = 0


class _RespuestaFalsa:
    content = [_Bloque()]
    usage = _Uso()


class _ClienteFalso:
    """Doble del SDK de Anthropic que cuenta llamadas."""

    def __init__(self):
        self.llamadas = 0
        self.messages = self

    def create(self, **_kwargs):
        self.llamadas += 1
        return _RespuestaFalsa()


# Estos tests miden el tope de DRY-RUN (por corrida, en memoria): el tope
# MENSUAL (core/cuotas.py, Postgres) es otra pieza y tiene su propio test
# file (test_llm_tope_mensual.py). Acá se lo neutraliza con dobles que nunca
# tocan la base, para no acoplar "¿corta el tope por corrida?" a si hay
# Postgres a mano o a cuánto se gastó en corridas anteriores.
def _nunca_agotado() -> bool:
    return False


def _no_registra(_usd: float) -> None:
    return None


def _cliente(tope: float) -> tuple[ClienteLLM, _ClienteFalso]:
    llm = ClienteLLM(
        dry_run=True, api_key="test", tope_dry_run=tope, motor="api",
        verificar_tope_mensual=_nunca_agotado, registrar_gasto_mensual=_no_registra,
    )
    falso = _ClienteFalso()
    llm._cliente = falso
    return llm, falso


def _llamar(llm: ClienteLLM, modelo: str = MODELO_BARATO):
    return llm.llamar_json(modelo, "sistema", "texto", Respuesta, max_tokens=100)


def test_el_precio_de_referencia_es_el_esperado():
    """Si cambian los precios del YAML, los topes de más abajo dejan de medir
    lo que creen que miden."""
    assert costo_usd(MODELO_BARATO, TOKENS, TOKENS) == pytest.approx(COSTO_POR_LLAMADA)


def test_dry_run_nunca_llama_al_modelo_caro():
    llm, falso = _cliente(tope=1.0)
    objeto, uso, costo = _llamar(llm, MODELO_CARO)
    assert objeto is None and costo == 0.0
    assert falso.llamadas == 0


def test_dry_run_corta_al_llegar_al_tope():
    """El tope es un stop-loss: la llamada que lo cruza se completa, la
    siguiente ya no sale. Con el código viejo esto no existía y las llamadas
    seguían hasta agotar los documentos."""
    # Con el tope justo en el costo de una llamada: la primera sale (el
    # acumulado todavía es 0) y la segunda ya encuentra el tope alcanzado.
    llm, falso = _cliente(tope=COSTO_POR_LLAMADA)

    objeto, _, costo = _llamar(llm)
    assert objeto is not None and costo == pytest.approx(COSTO_POR_LLAMADA)
    assert falso.llamadas == 1
    assert not llm.presupuesto_dry_run_agotado

    for _ in range(5):
        objeto, _, costo = _llamar(llm)
        assert objeto is None and costo == 0.0

    assert falso.llamadas == 1, "gastó de más después de alcanzar el tope"
    assert llm.presupuesto_dry_run_agotado
    assert llm.costo_acumulado_usd == pytest.approx(COSTO_POR_LLAMADA)


def test_el_desborde_del_tope_esta_acotado_a_una_llamada():
    """Como el chequeo es previo, el gasto puede pasarse del tope, pero nunca
    por más de lo que cuesta una llamada."""
    tope = COSTO_POR_LLAMADA * 2.5
    llm, falso = _cliente(tope=tope)
    for _ in range(10):
        _llamar(llm)
    assert falso.llamadas == 3  # 0.006, 0.012, 0.018 -> la cuarta ya no sale
    assert llm.costo_acumulado_usd <= tope + COSTO_POR_LLAMADA


def test_tope_cero_apaga_el_llm_en_dry_run():
    llm, falso = _cliente(tope=0.0)
    objeto, _, costo = _llamar(llm)
    assert objeto is None and costo == 0.0
    assert falso.llamadas == 0
    assert llm.presupuesto_dry_run_agotado


def test_fuera_de_dry_run_no_hay_tope():
    """El tope es del dry-run, no del pipeline: una corrida real no se corta
    (su presupuesto lo maneja cada fuente)."""
    llm = ClienteLLM(
        dry_run=False, api_key="test", tope_dry_run=0.0, motor="api",
        verificar_tope_mensual=_nunca_agotado, registrar_gasto_mensual=_no_registra,
    )
    falso = _ClienteFalso()
    llm._cliente = falso
    for _ in range(4):
        objeto, _, _ = _llamar(llm)
        assert objeto is not None
    assert falso.llamadas == 4


def test_tope_por_defecto_es_positivo_y_configurable(monkeypatch):
    monkeypatch.delenv("DRY_RUN_TOPE_LLM_USD", raising=False)
    assert tope_dry_run_usd() > 0

    monkeypatch.setenv("DRY_RUN_TOPE_LLM_USD", "0.25")
    assert tope_dry_run_usd() == 0.25

    monkeypatch.setenv("DRY_RUN_TOPE_LLM_USD", "no es un numero")
    assert tope_dry_run_usd() > 0  # no explota: cae al default

    monkeypatch.setenv("DRY_RUN_TOPE_LLM_USD", "-3")
    assert tope_dry_run_usd() == 0.0  # negativo = apagado, no ilimitado
