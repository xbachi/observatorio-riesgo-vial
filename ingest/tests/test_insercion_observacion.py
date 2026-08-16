"""La cadena de `probabilidad_ocurrencia` tiene que estar completa.

La migración 029 creó `observations.probabilidad_ocurrencia` y
`core/dedup.probabilidad_de_ocurrencia` la lee, pero durante un rato el campo no
existía en el modelo `Observacion` ni en el INSERT del runner: la columna
estaba, el consumidor la leía y nadie la escribía, así que la probabilidad de
TomTom no llegaba a ningún evento. Estos tests recorren el camino entero
(modelo -> INSERT -> consolidación) contra Postgres, con rollback.
"""

from __future__ import annotations

from core.dedup import recalcular_evento
from core.modelos import Observacion, TipoEvento
from core.runner import _insertar_observacion

LOCALIDAD = "Paso Test Insercion"


def _source_id(cur, clave: str) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    return fila["id"]


def test_el_modelo_acepta_la_probabilidad():
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="test",
        probabilidad_ocurrencia=0.8,
        confianza_extraccion=1.0,
    )
    assert obs.probabilidad_ocurrencia == 0.8
    assert obs.confianza_extraccion == 1.0


def test_la_probabilidad_por_defecto_es_none():
    """Ausencia de dato, no 0: una fuente que no informa probabilidad no puede
    quedar indistinguible de una que informa "no va a pasar"."""
    obs = Observacion(tipo=TipoEvento.CORTE_TOTAL, descripcion_original="test")
    assert obs.probabilidad_ocurrencia is None


def test_el_insert_persiste_la_probabilidad(cursor):
    source_id = _source_id(cursor, "tomtom")
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="test",
        localidad=LOCALIDAD,
        probabilidad_ocurrencia=0.8,
        confianza_extraccion=1.0,
    )
    obs_id = _insertar_observacion(cursor, obs, None, source_id)

    cursor.execute(
        "SELECT probabilidad_ocurrencia, confianza_extraccion FROM observations WHERE id = %s",
        (obs_id,),
    )
    fila = cursor.fetchone()
    assert float(fila["probabilidad_ocurrencia"]) == 0.8
    # y no se pisan entre sí: son dos columnas con dos significados
    assert float(fila["confianza_extraccion"]) == 1.0


def test_la_probabilidad_llega_hasta_el_evento(cursor):
    """El extremo del recorrido: lo que escribe la fuente termina en
    `events.probabilidad_ocurrencia`."""
    source_id = _source_id(cursor, "tomtom")
    cursor.execute(
        """
        INSERT INTO events (tipo, localidad, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, 'activo', now(), now())
        RETURNING id
        """,
        (LOCALIDAD,),
    )
    event_id = cursor.fetchone()["id"]

    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="test",
        localidad=LOCALIDAD,
        probabilidad_ocurrencia=0.8,
        confianza_extraccion=1.0,
    )
    obs_id = _insertar_observacion(cursor, obs, None, source_id)
    cursor.execute("UPDATE observations SET event_id = %s WHERE id = %s", (event_id, obs_id))

    recalcular_evento(cursor, event_id)

    cursor.execute("SELECT probabilidad_ocurrencia FROM events WHERE id = %s", (event_id,))
    assert float(cursor.fetchone()["probabilidad_ocurrencia"]) == 0.8
