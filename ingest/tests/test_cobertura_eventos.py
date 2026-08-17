"""Cobertura del lado del EVENTO: los que no caen en ningún tramo.

`cobertura_red` mide qué le falta a la red. Esto mide lo simétrico y hasta
ahora invisible: eventos que **sí tenemos**, sostenidos por una fuente real, y
que no llegan a ningún tramo porque no traen ni geometría ni progresiva. Sin
`geom` no hay match espacial y sin `km_desde` no hay match por kilómetro: el
evento no entra a ninguno de los dos índices de `matchear_eventos_tramos` y
desaparecía del cálculo sin error, sin contador y sin log.

EL TEST QUE JUSTIFICA EL ARCHIVO es el par
`test_un_evento_sin_geom_y_sin_km_se_cuenta_y_no_matchea` +
`test_falta_una_sola_de_las_dos_y_el_evento_sigue_matcheando`. El primero exige
que el hueco se declare; el segundo exige que declararlo no se lleve puesto a
nadie: la condición de descarte es que falten **las dos** cosas, no una. Si
alguna vez alguien "arregla" esto imputando ubicación —la ruta entera, el
centroide de la provincia, el tramo más probable— el contador va a bajar a cero
y va a parecer una mejora. No lo es: `CLAUDE.md` dice **nunca inferir km**, y un
hueco medible vale más que un número inventado repartido por toda la red.

Necesitan Postgres: usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

import pytest

from core.probabilidad import (
    cargar_reglas,
    eventos_sin_ubicacion_utilizable,
    matchear_eventos_tramos,
)


@pytest.fixture()
def cfg():
    return cargar_reglas()


def _tramo_con_geom_y_km(cur) -> dict:
    """Un tramo real de la red que sirve para las dos vías de match."""
    cur.execute(
        """
        SELECT id, ruta, km_desde, km_hasta
          FROM red_vial
         WHERE km_oficial AND geom IS NOT NULL AND ruta IS NOT NULL
         ORDER BY id
         LIMIT 1
        """
    )
    tramo = cur.fetchone()
    if tramo is None:
        pytest.skip("`red_vial` sin tramos con geometría y km oficial")
    return tramo


def _evento_sin_ubicacion(cur, *, ruta: str | None = None) -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, estado, resumen)
        VALUES ('corte_total', %s, 'activo', 'sin geom y sin km')
        RETURNING id
        """,
        (ruta,),
    )
    return cur.fetchone()["id"]


def _evento_con_km(cur, tramo: dict) -> int:
    """Progresiva en el medio del tramo, sin geometría."""
    medio = (float(tramo["km_desde"]) + float(tramo["km_hasta"])) / 2
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado, resumen)
        VALUES ('corte_total', %s, %s, %s, 'activo', 'con km, sin geom')
        RETURNING id
        """,
        (tramo["ruta"], medio, medio),
    )
    return cur.fetchone()["id"]


def _evento_con_geom(cur, tramo: dict) -> int:
    """Punto sobre la traza del tramo, sin progresiva."""
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, estado, resumen, geom)
        VALUES ('corte_total', %s, 'activo', 'con geom, sin km',
                (SELECT ST_ClosestPoint(geom::geometry,
                                        ST_Centroid(geom::geometry))::geography
                   FROM red_vial WHERE id = %s))
        RETURNING id
        """,
        (tramo["ruta"], tramo["id"]),
    )
    return cur.fetchone()["id"]


def _matcheados(indice) -> set[int]:
    return {ev for pares in indice.values() for ev, _ in pares}


def test_un_evento_sin_geom_y_sin_km_se_cuenta_y_no_matchea(cursor, cfg):
    """El golden test: el evento se cae del cálculo, pero deja de caerse en silencio."""
    antes = len(eventos_sin_ubicacion_utilizable(cursor))
    sin_ruta = _evento_sin_ubicacion(cursor)
    con_ruta = _evento_sin_ubicacion(cursor, ruta="RN9")

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    ids_sin_ubicacion = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}

    # (a) aparecen en el contador nuevo...
    assert {sin_ruta, con_ruta} <= ids_sin_ubicacion
    assert metricas["eventos_sin_ubicacion"] == antes + 2
    assert {sin_ruta, con_ruta} <= {d["id"] for d in metricas["detalle_sin_ubicacion"]}
    # (b) ...y NO entre los matcheados. Tener `ruta` no salva a nadie: sin km
    # sobre esa ruta no hay tramo al que atribuirlo.
    assert not ({sin_ruta, con_ruta} & _matcheados(indice))


def test_falta_una_sola_de_las_dos_y_el_evento_sigue_matcheando(cursor, cfg):
    """No-regresión: la condición de descarte es que falten LAS DOS cosas."""
    tramo = _tramo_con_geom_y_km(cursor)
    solo_km = _evento_con_km(cursor, tramo)
    solo_geom = _evento_con_geom(cursor, tramo)

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    matcheados = _matcheados(indice)
    ids_sin_ubicacion = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}

    assert solo_km in matcheados
    assert solo_geom in matcheados
    assert not ({solo_km, solo_geom} & ids_sin_ubicacion)
    assert not ({solo_km, solo_geom} & {d["id"] for d in metricas["detalle_sin_ubicacion"]})


def test_el_detalle_dice_de_que_fuente_viene(cursor, cfg):
    """El conteo solo no es accionable: hay que poder ir a mirarlos."""
    evento = _evento_sin_ubicacion(cursor, ruta="RN33")
    cursor.execute("SELECT id, clave FROM sources ORDER BY id LIMIT 1")
    fuente = cursor.fetchone()
    if fuente is None:
        pytest.skip("sin fuentes cargadas")
    cursor.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, descripcion_original)
        VALUES (%s, %s, 'corte_total', 'sin ubicación')
        """,
        (fuente["id"], evento),
    )

    fila = next(f for f in eventos_sin_ubicacion_utilizable(cursor) if f["id"] == evento)
    assert fila["tipo"] == "corte_total"
    assert fila["ruta"] == "RN33"
    assert fuente["clave"] in fila["fuentes"]


def test_un_evento_vencido_sin_ubicacion_no_cuenta(cursor, cfg):
    """El hueco es de lo que el motor DEBERÍA estar mirando, no de todo `events`."""
    antes = len(eventos_sin_ubicacion_utilizable(cursor))
    cursor.execute(
        """
        INSERT INTO events (tipo, estado, resumen)
        VALUES ('corte_total', 'vencido', 'vencido sin ubicación')
        RETURNING id
        """
    )
    vencido = cursor.fetchone()["id"]

    ids = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}
    assert vencido not in ids
    assert len(ids) == antes


def test_un_evento_dudoso_sin_ubicacion_si_cuenta(cursor, cfg):
    """Un `dudoso` alimenta el motor (`ESTADOS_QUE_ALIMENTAN`): su hueco es el mismo.

    El universo de esta consulta es el del motor, no el de "eventos vigentes".
    Si el `dudoso` entra a la inferencia pero se cae por no tener dónde caer, es
    exactamente el mismo hueco que el de un activo y tiene que verse igual.
    """
    antes = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}
    cursor.execute(
        """
        INSERT INTO events (tipo, estado, resumen)
        VALUES ('corte_total', 'dudoso', 'dudoso sin ubicación')
        RETURNING id
        """
    )
    dudoso = cursor.fetchone()["id"]

    _, metricas = matchear_eventos_tramos(cursor, cfg)
    ids = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}
    assert dudoso in ids
    assert len(ids) == len(antes) + 1
    assert dudoso in {d["id"] for d in metricas["detalle_sin_ubicacion"]}
