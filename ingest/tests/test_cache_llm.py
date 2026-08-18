"""`core/cache_llm.py`: caché PERSISTENTE de extracción LLM (migración 100).

Por qué existe: `vialidad_nacional` es 82-92 % del gasto de LLM del proyecto y
manda las MISMAS ~33 llamadas con el MISMO texto en cada corrida productiva.
El caché en memoria de `_aplicar_llm` muere con la corrida; éste sobrevive
entre corridas.

Todos los tests usan el fixture `cursor` (rollback siempre, se saltea sin DB).
"""

from __future__ import annotations

from core import cache_llm

FUENTE = "prueba_cache_llm"
MODELO = "claude-sonnet-4-6"
PROMPT = "sos un extractor de prueba"
TEXTO = "corte total en RN9 km 300"


def test_buscar_sin_fila_es_miss(cursor):
    hubo_hit, resultado = cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, TEXTO)
    assert hubo_hit is False
    assert resultado is None


def test_guardar_y_buscar_devuelve_el_mismo_resultado(cursor):
    resultado = {"observaciones": [{"tipo": "corte_total", "descripcion_original": TEXTO}]}
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, resultado)

    hubo_hit, encontrado = cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, TEXTO)
    assert hubo_hit is True
    assert encontrado == resultado


def test_guardar_con_resultado_none_es_un_hit_valido(cursor):
    """`resultado=None` es el LLM diciendo "nada que extraer": hay que poder
    distinguir eso (hit, resultado None) de un miss (no hit)."""
    texto = "texto sin hecho vial"
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, texto, None)

    hubo_hit, resultado = cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, texto)
    assert hubo_hit is True
    assert resultado is None


def test_cambiar_el_prompt_invalida_el_hit(cursor):
    resultado = {"observaciones": []}
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, resultado)

    hubo_hit, _ = cache_llm.buscar(cursor, FUENTE, MODELO, "otro prompt distinto", TEXTO)
    assert hubo_hit is False


def test_cambiar_el_modelo_invalida_el_hit(cursor):
    resultado = {"observaciones": []}
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, resultado)

    hubo_hit, _ = cache_llm.buscar(cursor, FUENTE, "claude-haiku-4-5", PROMPT, TEXTO)
    assert hubo_hit is False


def test_cambiar_la_fuente_invalida_el_hit(cursor):
    resultado = {"observaciones": []}
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, resultado)

    hubo_hit, _ = cache_llm.buscar(cursor, "otra_fuente", MODELO, PROMPT, TEXTO)
    assert hubo_hit is False


def test_guardar_de_nuevo_pisa_el_resultado_anterior(cursor):
    """`ON CONFLICT ... DO UPDATE`: la misma clave puede reescribirse (por
    ejemplo, tras arreglar un parseo) sin duplicar filas."""
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, {"observaciones": []})
    cache_llm.guardar(
        cursor, FUENTE, MODELO, PROMPT, TEXTO,
        {"observaciones": [{"tipo": "corte_parcial", "descripcion_original": TEXTO}]},
    )

    cursor.execute(
        "SELECT count(*) AS n FROM cache_extraccion_llm WHERE fuente = %s AND texto_hash = "
        "encode(sha256(%s::bytea), 'hex')",
        (FUENTE, TEXTO),
    )
    assert cursor.fetchone()["n"] == 1

    hubo_hit, resultado = cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, TEXTO)
    assert hubo_hit is True
    assert resultado["observaciones"][0]["tipo"] == "corte_parcial"


def test_un_hit_suma_veces_usado(cursor):
    cache_llm.guardar(cursor, FUENTE, MODELO, PROMPT, TEXTO, {"observaciones": []})

    cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, TEXTO)
    cache_llm.buscar(cursor, FUENTE, MODELO, PROMPT, TEXTO)

    cursor.execute(
        "SELECT veces_usado FROM cache_extraccion_llm WHERE fuente = %s AND texto_hash = "
        "encode(sha256(%s::bytea), 'hex')",
        (FUENTE, TEXTO),
    )
    # 1 al guardar + 2 al buscar (cada `buscar` con hit suma uno).
    assert cursor.fetchone()["veces_usado"] == 3
