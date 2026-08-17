"""Itinerarios: resolucion de una definicion a tramos de `red_vial` (mig. 081).

Los tests dorados de red nacional usan RN9 km 10-70, un rango verificado a
mano contra la base real donde los 6 tramos son contiguos (distancia 0,0 m
entre bordes): sirve de linea de base "sin sorpresas" para separar el
comportamiento del modulo de los hallazgos de calidad de datos que aparecen
en rangos mas largos (ver el comentario de `SEEDS_CORREDORES`).

Los tests de huecos, ambiguedad y km no oficial usan tramos SINTETICOS
(`ruta` con prefijo `RNTEST-`/`RPTEST-`) insertados con `ST_GeogFromText`
dentro de la misma transaccion que el fixture `cursor` hace rollback -- mismo
patron que `tests/test_backtest.py`.

Necesitan Postgres: usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

import pytest

from core.itinerarios import (
    AmbiguedadRuta,
    LegDefinicion,
    guardar_itinerario,
    resolver_definicion,
    tramos_de_itinerario,
)

# --------------------------------------------------------------------------
# red nacional (km oficial), rango real verificado sin discontinuidades
# --------------------------------------------------------------------------


def test_leg_creciente_resuelve_tramos_en_orden_con_offset_acumulado(cursor):
    tramos = resolver_definicion(cursor, [LegDefinicion("RN9", 10, 70)])
    if not tramos:
        pytest.skip("RN9 sin tramos km 10-70: corre `cli.py red-vial cargar`")

    assert [t.km_desde for t in tramos] == [10, 20, 30, 40, 50, 60]
    assert all(t.sentido == "creciente" for t in tramos)
    assert all(t.km_oficial for t in tramos)
    # ningun hueco en este rango: es la garantia que sostiene el resto de los
    # tests (si esto empieza a fallar, cambio la carga de red_vial, no el modulo)
    assert not any(t.hueco_antes for t in tramos)

    # el offset acumulado es la suma de los largos, no un valor fijo
    largos = [t.km_hasta - t.km_desde for t in tramos]
    assert tramos[0].offset_desde_km == 0.0
    offset = 0.0
    for t, largo in zip(tramos, largos):
        assert t.offset_desde_km == offset
        assert t.offset_hasta_km == offset + largo
        offset += largo
    assert tramos[-1].offset_hasta_km == sum(largos)


def test_leg_decreciente_invierte_el_orden_pero_no_el_offset(cursor):
    ascendente = resolver_definicion(cursor, [LegDefinicion("RN9", 10, 70)])
    if not ascendente:
        pytest.skip("RN9 sin tramos km 10-70: corre `cli.py red-vial cargar`")

    descendente = resolver_definicion(cursor, [LegDefinicion("RN9", 70, 10)])
    assert [t.km_desde for t in descendente] == [60, 50, 40, 30, 20, 10]
    assert all(t.sentido == "decreciente" for t in descendente)
    # mismo conjunto de tramos, mismo largo total, offset siempre creciente
    # desde 0 aunque el sentido de recorrido este invertido
    assert {t.tramo_id for t in descendente} == {t.tramo_id for t in ascendente}
    assert descendente[0].offset_desde_km == 0.0
    assert descendente[-1].offset_hasta_km == ascendente[-1].offset_hasta_km
    assert not any(t.hueco_antes for t in descendente)


def test_rango_de_km_inexistente_no_inventa_tramos(cursor):
    tramos = resolver_definicion(cursor, [LegDefinicion("RN9", 99_999, 100_009)])
    assert tramos == []


def test_ruta_que_no_normaliza_a_nada_no_inventa_tramos(cursor):
    tramos = resolver_definicion(cursor, [LegDefinicion("", 0, 10)])
    assert tramos == []


# --------------------------------------------------------------------------
# tramos sinteticos: huecos por distancia y por geometria faltante
# --------------------------------------------------------------------------


def _insertar_tramo(
    cur, ruta, km_desde, km_hasta, wkt_geom, km_oficial=True, provincia=None, origen="test"
):
    cur.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen, km_oficial, provincia)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            ruta,
            km_desde,
            km_hasta,
            f"SRID=4326;{wkt_geom}" if wkt_geom else None,
            origen,
            km_oficial,
            provincia,
        ),
    )
    return cur.fetchone()["id"]


def test_hueco_declarado_cuando_dos_tramos_no_se_tocan(cursor):
    _insertar_tramo(
        cursor, "RNTEST-HUECO-DIST", 0, 10, "LINESTRING(-60.0 -33.0, -60.1 -33.1)"
    )
    # deliberadamente lejos del primero: no comparte ningun vertice
    _insertar_tramo(
        cursor, "RNTEST-HUECO-DIST", 10, 20, "LINESTRING(-55.0 -30.0, -55.1 -30.1)"
    )

    tramos = resolver_definicion(cursor, [LegDefinicion("RNTEST-HUECO-DIST", 0, 20)])
    assert len(tramos) == 2
    assert tramos[0].hueco_antes is False
    assert tramos[0].motivo_hueco is None
    assert tramos[1].hueco_antes is True
    assert tramos[1].distancia_hueco_m is not None
    assert tramos[1].distancia_hueco_m > 1000
    assert tramos[1].motivo_hueco.startswith("distancia")


def test_hueco_declarado_cuando_falta_geometria(cursor):
    _insertar_tramo(
        cursor, "RNTEST-HUECO-GEOM", 0, 10, "LINESTRING(-60.0 -33.0, -60.1 -33.1)"
    )
    # tramo sin geometria: existe la fila (como un tramo real sin mojones
    # suficientes), pero no hay nada que medir
    _insertar_tramo(cursor, "RNTEST-HUECO-GEOM", 10, 20, None)

    tramos = resolver_definicion(cursor, [LegDefinicion("RNTEST-HUECO-GEOM", 0, 20)])
    assert len(tramos) == 2
    assert tramos[1].hueco_antes is True
    assert tramos[1].distancia_hueco_m is None
    assert tramos[1].motivo_hueco == "sin_geometria"


def test_primer_tramo_nunca_tiene_hueco_antes(cursor):
    _insertar_tramo(cursor, "RNTEST-PRIMERO", 0, 10, None)
    tramos = resolver_definicion(cursor, [LegDefinicion("RNTEST-PRIMERO", 0, 10)])
    assert len(tramos) == 1
    assert tramos[0].hueco_antes is False
    assert tramos[0].motivo_hueco is None


# --------------------------------------------------------------------------
# red provincial: km no oficial, y ambiguedad entre rutas homonimas
# --------------------------------------------------------------------------


def test_tramo_provincial_declara_km_no_oficial(cursor):
    _insertar_tramo(
        cursor,
        "RPTEST-NOOFICIAL",
        0,
        10,
        "LINESTRING(-60.0 -33.0, -60.1 -33.1)",
        km_oficial=False,
        provincia="ProvinciaDeTest",
    )
    tramos = resolver_definicion(cursor, [LegDefinicion("RPTEST-NOOFICIAL", 0, 10)])
    assert len(tramos) == 1
    assert tramos[0].km_oficial is False


def test_ruta_provincial_homonima_sin_desambiguar_levanta_ambiguedad(cursor):
    _insertar_tramo(
        cursor,
        "RPTEST-AMBIGUA",
        0,
        10,
        "LINESTRING(-60.0 -33.0, -60.1 -33.1)",
        km_oficial=False,
        provincia="ProvinciaA",
        origen="test:a",
    )
    _insertar_tramo(
        cursor,
        "RPTEST-AMBIGUA",
        0,
        10,
        "LINESTRING(-55.0 -30.0, -55.1 -30.1)",
        km_oficial=False,
        provincia="ProvinciaB",
        origen="test:b",
    )

    with pytest.raises(AmbiguedadRuta):
        resolver_definicion(cursor, [LegDefinicion("RPTEST-AMBIGUA", 0, 10)])


def test_ruta_provincial_homonima_se_resuelve_con_provincia(cursor):
    id_a = _insertar_tramo(
        cursor,
        "RPTEST-DESAMBIGUA",
        0,
        10,
        "LINESTRING(-60.0 -33.0, -60.1 -33.1)",
        km_oficial=False,
        provincia="ProvinciaA",
        origen="test:a",
    )
    _insertar_tramo(
        cursor,
        "RPTEST-DESAMBIGUA",
        0,
        10,
        "LINESTRING(-55.0 -30.0, -55.1 -30.1)",
        km_oficial=False,
        provincia="ProvinciaB",
        origen="test:b",
    )

    tramos = resolver_definicion(
        cursor, [LegDefinicion("RPTEST-DESAMBIGUA", 0, 10, provincia="ProvinciaA")]
    )
    assert len(tramos) == 1
    assert tramos[0].tramo_id == id_a


# --------------------------------------------------------------------------
# persistencia: guardar_itinerario / tramos_de_itinerario (el contrato)
# --------------------------------------------------------------------------


def test_guardar_itinerario_y_leerlo_de_vuelta_por_el_contrato(cursor):
    _insertar_tramo(
        cursor, "RNTEST-CONTRATO", 0, 10, "LINESTRING(-60.0 -33.0, -60.1 -33.1)"
    )
    _insertar_tramo(
        cursor, "RNTEST-CONTRATO", 10, 20, "LINESTRING(-60.1 -33.1, -60.2 -33.2)"
    )

    itinerario_id = guardar_itinerario(
        cursor,
        "itinerario de prueba",
        "test",
        [LegDefinicion("RNTEST-CONTRATO", 0, 20)],
    )
    assert isinstance(itinerario_id, int)

    filas = tramos_de_itinerario(cursor, itinerario_id)
    assert len(filas) == 2
    # el contrato: `tramos: list[int]` es exactamente esto
    ids_en_orden = [f["tramo_id"] for f in filas]
    assert all(isinstance(i, int) for i in ids_en_orden)
    assert filas[0]["offset_desde_km"] == 0.0
    assert filas[1]["offset_desde_km"] == 10.0
    assert filas[0]["km_oficial"] is True
    assert filas[0]["hueco_antes"] is False


def test_guardar_itinerario_nombre_duplicado_sin_reemplazar_falla(cursor):
    _insertar_tramo(cursor, "RNTEST-DUP", 0, 10, None)
    legs = [LegDefinicion("RNTEST-DUP", 0, 10)]
    guardar_itinerario(cursor, "duplicado", "test", legs)
    with pytest.raises(ValueError):
        guardar_itinerario(cursor, "duplicado", "test", legs)


def test_guardar_itinerario_reemplazar_mantiene_el_id_y_no_duplica(cursor):
    _insertar_tramo(cursor, "RNTEST-REEMPLAZO", 0, 10, None)
    legs = [LegDefinicion("RNTEST-REEMPLAZO", 0, 10)]

    id_1 = guardar_itinerario(cursor, "reconstruible", "test", legs, reemplazar=True)
    id_2 = guardar_itinerario(cursor, "reconstruible", "test", legs, reemplazar=True)
    assert id_1 == id_2

    filas = tramos_de_itinerario(cursor, id_1)
    assert len(filas) == 1


# --------------------------------------------------------------------------
# los 3 corredores sembrados: la medicion pedida
# --------------------------------------------------------------------------


def test_seeds_corredores_resuelven_sin_reventar(cursor):
    """Smoke test de `SEEDS_CORREDORES`: no valida numeros (eso es la medicion
    reportada en el handoff, corrida aparte contra la base real), solo que la
    definicion de los 3 corredores es resoluble y consistente.
    """
    from core.itinerarios import SEEDS_CORREDORES

    assert set(SEEDS_CORREDORES) == {"c1", "c2", "c3"}
    for corredor_id, (nombre, legs) in SEEDS_CORREDORES.items():
        assert nombre
        assert legs
        tramos = resolver_definicion(cursor, legs)
        if not tramos:
            pytest.skip(f"{corredor_id}: red_vial sin datos, corre `red-vial cargar`")
        # el offset es siempre no decreciente y arranca en 0
        assert tramos[0].offset_desde_km == 0.0
        offsets = [t.offset_desde_km for t in tramos]
        assert offsets == sorted(offsets)
