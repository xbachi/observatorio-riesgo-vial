"""El bug de binding que dejó una corrida de TomTom en `parcial`.

`ingestion_runs` id 1 (tomtom) terminó con
`IndeterminateDatatype: could not determine data type of parameter $21`.

QUÉ RESULTÓ SER, DESPUÉS DE REPRODUCIRLO
========================================
El diagnóstico inicial decía que el culpable era `modelo_llm` y que el fallo
aparecía recién en el sexto uso, cuando psycopg 3 auto-prepara el statement
(`prepare_threshold = 5`). Las dos partes son falsas y los tests de acá abajo lo
muestran:

* **No hace falta llegar a la sexta ejecución.** psycopg 3 usa el protocolo
  extendido (Parse/Bind) en TODAS las ejecuciones, así que Postgres tiene que
  resolver los tipos de los parámetros desde la primera. `test_falla_en_la_primera_ejecucion`
  reproduce el error con UNA sola llamada.
* **No es `modelo_llm`.** Un parámetro suelto dentro de un `INSERT ... VALUES`
  siempre resuelve por el tipo de la columna destino, tenga cast o no.
  `test_el_insert_actual_aguanta_valores_nulos` mete ocho inserciones con todos
  los parámetros opcionales en `None` y no falla nunca.

Lo que de verdad dispara el error es un parámetro que cae en una posición **sin
contexto de tipo**, típicamente `%s IS NULL`, y **depende del dato, no del
número de ejecuciones**: psycopg manda los `str`/`None` con OID 0 (`unknown`)
para que Postgres decida por contexto, pero manda los `float` con el OID de
`float8`. Por eso la versión original del INSERT —que tenía
`CASE WHEN %s IS NULL OR %s IS NULL`— andaba perfecto cuando la observación
traía coordenadas y reventaba cuando no las traía.

Ese `CASE` ya se había arreglado a `%s::float8` en su momento. Estos tests fijan
la regla que faltaba: **todo parámetro suelto va con cast explícito**, porque el
día que alguien lo mueva a una expresión sin contexto vuelve el mismo bug.
"""

from __future__ import annotations

import psycopg
import pytest

from core.modelos import Observacion, TipoEvento
from core.runner import _insertar_observacion

# Reproducción literal de la versión que rompía (commit 6dedc4e): el `CASE WHEN
# %s IS NULL` sin cast. Se deja escrito acá y no se recupera de git para que el
# test explique el mecanismo por sí solo.
SQL_SIN_CAST = """
    INSERT INTO observations (
        raw_document_id, source_id, tipo, descripcion_original, geom
    ) VALUES (
        %s, %s, %s::tipo_evento, %s,
        CASE WHEN %s IS NULL OR %s IS NULL THEN NULL
             ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END
    )
    RETURNING id
"""


def _source_id(cur, clave: str) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


def _crudo(cur, source_id: int, sufijo: str) -> int:
    cur.execute(
        """
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto)
        VALUES (%s, %s, %s, %s) RETURNING id
        """,
        (source_id, f"http://test/{sufijo}", f"hash-binding-{sufijo}", "x"),
    )
    return cur.fetchone()["id"]


def test_falla_en_la_primera_ejecucion_y_solo_con_coordenadas_nulas(cursor):
    """El corazón del asunto: el bug depende del DATO, no de cuántas veces corrió.

    Con `lat`/`lon` en float psycopg manda el OID de `float8` y Postgres no tiene
    nada que adivinar. Con `None` manda `unknown`, y `$5 IS NULL` no le da
    ningún tipo del que agarrarse.
    """
    source_id = _source_id(cursor, "tomtom")
    raw_id = _crudo(cursor, source_id, "sin-cast")
    base = (raw_id, source_id, "corte_total", "prueba de binding")

    # Con coordenadas: pasa sin problema, incluso repetido.
    for _ in range(2):
        cursor.execute(SQL_SIN_CAST, (*base, -32.9, -60.6, -60.6, -32.9))

    # Sin coordenadas: revienta ya en el primer intento, no en el sexto.
    with pytest.raises(psycopg.errors.IndeterminateDatatype):
        cursor.execute(SQL_SIN_CAST, (*base, None, None, None, None))


def test_el_insert_actual_aguanta_valores_nulos(cursor):
    """Ocho inserciones con todos los parámetros opcionales en `None`, o sea
    bastante más allá del `prepare_threshold` de 5. Si el diagnóstico original
    fuera correcto, la sexta tendría que fallar en `modelo_llm`."""
    source_id = _source_id(cursor, "tomtom")
    raw_id = _crudo(cursor, source_id, "con-cast")

    for i in range(8):
        obs = Observacion(
            tipo=TipoEvento.CORTE_TOTAL,
            descripcion_original=f"sin nada opcional {i}",
        )
        assert _insertar_observacion(cursor, obs, raw_id, source_id) > 0


def test_el_insert_actual_aguanta_valores_completos(cursor):
    source_id = _source_id(cursor, "tomtom")
    raw_id = _crudo(cursor, source_id, "completo")

    for i in range(8):
        obs = Observacion(
            tipo=TipoEvento.CORTE_TOTAL,
            descripcion_original=f"con todo {i}",
            ruta="RN9",
            km_desde=10,
            km_hasta=20,
            lat=-32.9,
            lon=-60.6,
            id_externo=f"ext-{i}",
            modelo_llm="claude-haiku-4-5",
            confianza_extraccion=0.8,
            probabilidad_ocurrencia=0.7,
        )
        assert _insertar_observacion(cursor, obs, raw_id, source_id) > 0


def test_todos_los_parametros_sueltos_del_insert_van_casteados():
    """La regla, verificada sobre el texto del SQL.

    Se cuentan los `%s` que NO están seguidos de `::` ni envueltos en un
    `COALESCE(%s::tipo, ...)`. La única excepción admitida son los que van
    directo a una columna sin ninguna expresión de por medio (los primeros dos y
    los `timestamptz`), que resuelven siempre por la columna destino.
    """
    import inspect

    from core import runner

    fuente = inspect.getsource(runner._insertar_observacion)
    cuerpo = fuente.split("VALUES (", 1)[1].split("RETURNING", 1)[0]

    # Los parámetros que viven dentro de una expresión (CASE, ST_MakePoint,
    # concatenaciones) son los peligrosos: ninguno puede quedar sin cast.
    peligrosos = [
        linea for linea in cuerpo.splitlines()
        if ("CASE" in linea or "ST_" in linea or "||" in linea)
        and "%s" in linea
        and "%s::" not in linea
    ]
    assert peligrosos == [], f"parámetros sin cast en una expresión: {peligrosos}"
