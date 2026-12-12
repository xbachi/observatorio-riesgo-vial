"""Tramos de `red_vial`: corte, identidad y estabilidad (migracion 024)."""

from __future__ import annotations

import pytest

from core.geo import LARGO_TRAMO_KM, haversine_km
from sources.red_vial.carga import (
    PROVINCIA_POR_FDC,
    ruta_provincial,
    tramos_nacionales,
    tramos_provinciales,
)

# indices de la tupla que arma el upsert
RUTA, KM_DESDE, KM_HASTA, WKT = 0, 1, 2, 3
JURISDICCION, PROVINCIA, KM_OFICIAL, ORIGEN = 5, 6, 7, 8


def _linea(largo_km: float, lon0: float = -60.0, lat: float = -33.0, pasos: int = 100):
    grado_km = haversine_km(lat, 0, lat, 1)
    paso = largo_km / grado_km / pasos
    return [[lon0 + paso * i, lat] for i in range(pasos + 1)]


def _feature(nrotext, coords, fdc="IDECOR"):
    return {
        "properties": {"nrotext": nrotext, "nro": 0, "fdc": fdc, "tipo": "Ruta Provincial"},
        "geometry": {"type": "LineString", "coordinates": coords},
    }


# --------------------------------------------------------------------------
# nombre de ruta
# --------------------------------------------------------------------------


def test_ruta_provincial_numerica():
    assert ruta_provincial("2", 0) == "RP2"
    assert ruta_provincial(None, 34) == "RP34"


def test_ruta_provincial_con_letra():
    # Cordoba (E57) y Santa Fe (26s) nombran rutas con letra: no hay equivalente
    # en la convencion RN/RP, se prefija RP y se normaliza.
    assert ruta_provincial("E57", 0) == "RPE57"
    assert ruta_provincial("26s", 0) == "RP26S"


def test_ruta_provincial_sin_numero():
    assert ruta_provincial(None, 0) is None
    assert ruta_provincial("  ", None) is None


# --------------------------------------------------------------------------
# red provincial
# --------------------------------------------------------------------------


def test_tramos_provinciales_corta_cada_largo():
    filas = tramos_provinciales([_feature("2", _linea(25))], largo_km=10)
    assert [f[KM_DESDE] for f in filas] == [0, 10, 20]
    assert all(f[RUTA] == "RP2" for f in filas)
    assert all(f[JURISDICCION] == "provincial" for f in filas)
    assert all(f[WKT].startswith("LINESTRING(") for f in filas)


def test_tramos_provinciales_no_son_km_oficiales():
    """El km provincial es un desplazamiento sobre la traza, no una progresiva.

    Es la marca que impide matchear por km "RP13 km 4" contra la RP13 de otra
    provincia (ver db/migrations/024_red_vial.sql).
    """
    filas = tramos_provinciales([_feature("13", _linea(25))], largo_km=10)
    assert all(f[KM_OFICIAL] is False for f in filas)


def test_tramos_provinciales_no_pisan_las_rutas_con_mojones():
    """La red nacional sale de `mojones_km`: la capa no la vuelve a cortar."""
    features = [_feature("3", _linea(25))]
    assert tramos_provinciales(features, {"RP3"}, largo_km=10) == []


def test_tramos_provinciales_separan_provincias_homonimas():
    """Dos RP2 de provincias distintas son tramos distintos, no el mismo."""
    filas = tramos_provinciales(
        [_feature("2", _linea(15)), _feature("2", _linea(15, lon0=-58.0), fdc="IDESF")],
        largo_km=10,
    )
    claves = {(f[RUTA], f[KM_DESDE], f[KM_HASTA], f[ORIGEN]) for f in filas}
    assert len(claves) == len(filas)  # la clave de la tabla no colisiona
    assert {f[ORIGEN] for f in filas} == {"rutas_ra:IDECOR", "rutas_ra:IDESF"}
    assert {f[PROVINCIA] for f in filas} == {"Córdoba", "Santa Fe"}


def test_tramos_provinciales_no_repiten_km_entre_pedazos_sueltos():
    """Dos pedazos inconexos de la misma ruta comparten el eje de kilometros.

    Si cada pedazo arrancara en el km 0 los dos tendrian un tramo [0, 10) y se
    pelearian la misma fila de `red_vial`.
    """
    filas = tramos_provinciales(
        [_feature("5", _linea(15)), _feature("5", _linea(15, lon0=-50.0))],
        largo_km=10,
    )
    claves = [(f[KM_DESDE], f[KM_HASTA]) for f in filas]
    assert len(set(claves)) == len(claves)
    assert all(f[KM_DESDE] % 10 == 0 for f in filas)  # todos los bordes en la grilla


def test_tramos_provinciales_descartan_fragmentos_de_metros():
    """La capa trae features de 11 m: no son una unidad util, son ruido."""
    assert tramos_provinciales([_feature("7", _linea(0.011))], largo_km=10) == []


def test_provincia_solo_cuando_el_organismo_la_identifica():
    # `OpenStreetMap` y `AVP` cubren varias provincias: no se inventa cual.
    filas = tramos_provinciales([_feature("9", _linea(12), fdc="OpenStreetMap")], largo_km=10)
    assert {f[PROVINCIA] for f in filas} == {None}
    assert "OpenStreetMap" not in PROVINCIA_POR_FDC


# --------------------------------------------------------------------------
# red nacional (necesita `mojones_km`)
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tramos_nac():
    """Los tramos nacionales, calculados una sola vez (son ~3.600).

    El caso de borde se revierte al cerrar la conexión.
    """
    psycopg = pytest.importorskip("psycopg")
    from core.db import obtener_conexion

    try:
        con = obtener_conexion()
    except psycopg.OperationalError as exc:
        pytest.skip(f"sin base de datos: {exc}")
    try:
        with con.cursor() as cur:
            # Reproducir el hueco de la edición antigua en una ruta aislada
            # incluso si la DNV ya publicó todas las progresivas de RN3.
            cur.execute("""
                INSERT INTO mojones_km (ruta,km,geom,id_externo)
                VALUES ('PRUEBA_HUECO',677,'SRID=4326;POINT(-62.4 -38.7)','borde-1'),
                       ('PRUEBA_HUECO',696,'SRID=4326;POINT(-62.3 -38.7)','borde-2')
            """)
            yield tramos_nacionales(cur, largo_km=LARGO_TRAMO_KM)
    finally:
        con.rollback()
        con.close()


def test_tramos_nacionales_salen_de_los_mojones(tramos_nac):
    filas = [f for f in tramos_nac if f[RUTA] != "PRUEBA_HUECO"]
    assert filas, "mojones_km esta vacia: corre `cli.py mojones cargar`"
    assert all(f[ORIGEN] == "mojones_km" for f in filas)
    assert all(f[JURISDICCION] == "nacional" for f in filas)
    assert all(f[KM_OFICIAL] is True for f in filas)
    # la grilla esta anclada al km 0 y el largo es siempre el pedido
    assert all(f[KM_DESDE] % LARGO_TRAMO_KM == 0 for f in filas)
    assert all(f[KM_HASTA] - f[KM_DESDE] == LARGO_TRAMO_KM for f in filas)
    # la clave de la tabla no se repite
    claves = {(f[RUTA], f[KM_DESDE], f[KM_HASTA]) for f in filas}
    assert len(claves) == len(filas)


def test_el_tramo_nacional_es_una_linea_de_mojones(tramos_nac):
    """El tramo de la RN9 que contiene el km 300 se dibuja con sus mojones."""
    filas = [
        f for f in tramos_nac if f[RUTA] == "RN9" and f[KM_DESDE] <= 300 < f[KM_HASTA]
    ]
    assert len(filas) == 1
    assert filas[0][WKT].startswith("LINESTRING(")


def test_tramo_sin_mojones_suficientes_queda_sin_geometria(tramos_nac):
    """Un hueco de la capa no borra el tramo: el tramo existe igual, sin traza.

    Reproduce la discontinuidad de RN3 en la edición de MinSeg.
    """
    filas = [f for f in tramos_nac if f[RUTA] == "PRUEBA_HUECO" and f[KM_DESDE] == 680]
    assert len(filas) == 1
    assert filas[0][WKT] is None
