"""Anclas del GeoServer de DNV (`sources/red_vial/sigvial.py`).

Logica pura: no sale a la red ni toca la base. Los tests contra la base real
usan la fixture `cursor` de conftest.py y se saltean si no hay Postgres.
"""

from __future__ import annotations

import pytest

from core.geo import RELACIONES_ANCLAS, geom_por_ruta_km
from sources.red_vial.sigvial import (
    CAPAS_USABLES,
    CATALOGO,
    Capa,
    ancla_de_feature,
    anclas_de_features,
)

POSTES = next(c for c in CATALOGO if c.nombre == "postes")
PUENTES = next(c for c in CATALOGO if c.nombre == "puentes")
DRENAJES = next(c for c in CATALOGO if c.nombre == "drenajes")

RUTA, KM, LON, LAT, CAPA, CATEGORIA, ID_EXT = range(7)


def _feature(props, coords):
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": coords}}


# --------------------------------------------------------------------------
# catalogo
# --------------------------------------------------------------------------


def test_el_catalogo_declara_categoria_valida():
    assert all(c.categoria in ("oficial", "estructura") for c in CATALOGO)


def test_el_unico_ancla_oficial_es_el_poste_kilometrico():
    """La diferencia poste / estructura tiene que sobrevivir en el dato."""
    oficiales = [c.nombre for c in CATALOGO if c.categoria == "oficial"]
    assert oficiales == ["postes"]


def test_las_capas_descartadas_dicen_por_que():
    descartadas = [c for c in CATALOGO if not c.usable]
    assert {c.nombre for c in descartadas} == {"senales", "intersecciones", "cruces_ffcc"}
    assert all(c.motivo for c in descartadas), "una capa descartada sin motivo es un misterio"
    assert all(c not in CAPAS_USABLES for c in descartadas)


def test_cada_capa_declara_sus_nombres_de_campo():
    """El nombre del campo de km cambia por capa: no se puede asumir uno solo."""
    assert POSTES.campo_km == "progresiva"
    assert DRENAJES.campo_km == "progresiva_i"
    assert PUENTES.campo_km == "Prog_inicial"
    assert PUENTES.campo_ruta == "RTN"
    assert POSTES.campo_ruta == "cod_ruta"


# --------------------------------------------------------------------------
# normalizacion de un feature
# --------------------------------------------------------------------------


def test_ancla_de_poste():
    ancla = ancla_de_feature(
        _feature({"id_mojon": 591630, "cod_ruta": "0001", "progresiva": 4}, [-58.363212, -34.624769]),
        POSTES,
    )
    assert ancla[RUTA] == "RN1"  # los ceros a la izquierda los saca el parser de SINAME
    assert ancla[KM] == 4.0
    assert (ancla[LON], ancla[LAT]) == (-58.363212, -34.624769)
    assert ancla[CAPA] == "postes"
    assert ancla[CATEGORIA] == "oficial"
    assert ancla[ID_EXT] == "591630"


def test_la_tercera_coordenada_se_descarta():
    """Las capas vienen en 3D. `geom` es geography(POINT): la Z no entra."""
    ancla = ancla_de_feature(
        _feature({"id_mojon": 1, "cod_ruta": "0003", "progresiva": 21}, [-58.57798, -34.69883, 7.4195408821]),
        POSTES,
    )
    assert len(ancla) == 7
    assert (ancla[LON], ancla[LAT]) == (-58.57798, -34.69883)


def test_ancla_usa_el_campo_de_km_de_su_capa():
    """El mismo feature leido con el catalogo de otra capa no da ancla."""
    crudo = _feature(
        {"id_estructura": 5542634, "cod_ruta": "0001", "progresiva_i": 14.7}, [-58.29, -34.68]
    )
    assert ancla_de_feature(crudo, DRENAJES)[KM] == 14.7
    assert ancla_de_feature(crudo, POSTES) is None  # no tiene `progresiva`


def test_codigo_de_ruta_no_numerico_se_guarda_tal_cual():
    """`A007`, `1V08`, `24CI`: accesos y variantes, sin equivalente RN/RP."""
    ancla = ancla_de_feature(
        _feature({"id_mojon": 7, "cod_ruta": "a007", "progresiva": 3}, [-60.0, -33.0]), POSTES
    )
    assert ancla[RUTA] == "A007"


def test_se_descarta_lo_que_no_se_puede_ubicar():
    base = {"id_mojon": 1, "cod_ruta": "0009", "progresiva": 300}
    assert ancla_de_feature(_feature({**base, "progresiva": None}, [-60.0, -33.0]), POSTES) is None
    assert ancla_de_feature(_feature({**base, "cod_ruta": None}, [-60.0, -33.0]), POSTES) is None
    assert ancla_de_feature(_feature({**base, "id_mojon": None}, [-60.0, -33.0]), POSTES) is None
    # fuera de Argentina: misma caja que usa la capa de mojones de SINAME
    assert ancla_de_feature(_feature(base, [2.35, 48.85]), POSTES) is None
    # sin punto
    assert ancla_de_feature({"properties": base, "geometry": None}, POSTES) is None
    assert (
        ancla_de_feature(
            {"properties": base, "geometry": {"type": "LineString", "coordinates": [[-60, -33], [-61, -33]]}},
            POSTES,
        )
        is None
    )


def test_progresiva_booleana_no_es_un_km():
    """`True` es instancia de int en Python: sin el chequeo entraria como km 1."""
    crudo = _feature({"id_mojon": 1, "cod_ruta": "0009", "progresiva": True}, [-60.0, -33.0])
    assert ancla_de_feature(crudo, POSTES) is None


def test_anclas_de_features_filtra_las_invalidas():
    crudos = [
        _feature({"id_mojon": 1, "cod_ruta": "0009", "progresiva": 300}, [-60.0, -33.0]),
        _feature({"id_mojon": 2, "cod_ruta": None, "progresiva": 310}, [-60.0, -33.0]),
    ]
    anclas = anclas_de_features(crudos, POSTES)
    assert len(anclas) == 1
    assert anclas[0][RUTA] == "RN9"
    assert anclas_de_features(None, POSTES) == []


def test_capa_es_inmutable():
    """El catalogo es configuracion: que no se pueda mutar en caliente."""
    with pytest.raises(Exception):
        POSTES.campo_km = "otra_cosa"


# --------------------------------------------------------------------------
# contra la base real
# --------------------------------------------------------------------------


def test_las_anclas_cargadas_son_coherentes(cursor):
    cursor.execute("SELECT count(*) AS n FROM anclas_km")
    if not cursor.fetchone()["n"]:
        pytest.skip("anclas_km vacia (correr `python -m sources.red_vial.sigvial cargar`)")

    # la clave natural no se repite: por eso recargar es idempotente
    cursor.execute(
        "SELECT count(*) AS n FROM (SELECT capa, id_externo FROM anclas_km "
        "GROUP BY 1, 2 HAVING count(*) > 1) q"
    )
    assert cursor.fetchone()["n"] == 0

    # solo se cargaron las capas usables
    cursor.execute("SELECT DISTINCT capa FROM anclas_km")
    cargadas = {f["capa"] for f in cursor.fetchall()}
    # El catálogo 2025 retiró la capa puntual de conteos. Conservamos
    # los registros históricos si el sistema se actualiza desde 2024.
    assert cargadas <= {c.nombre for c in CAPAS_USABLES} | {"conteos"}
    assert "senales" not in cargadas

    # los postes son la unica categoria oficial
    cursor.execute("SELECT DISTINCT capa FROM anclas_km WHERE categoria = 'oficial'")
    assert {f["capa"] for f in cursor.fetchall()} == {"postes"}


def test_la_vista_no_mezcla_progresivas_de_dos_epocas(cursor):
    """`anclas_ruta_km` no puede tener las dos capas sobre la misma ruta.

    En RN38, RN60, RN152 y RN34 el mismo km apunta a puntos separados por
    kilometros segun de que capa venga (ver la migracion 062). Mezclarlas
    dejaria dos posiciones validas para el mismo km.
    """
    cursor.execute("SELECT count(*) AS n FROM anclas_km")
    if not cursor.fetchone()["n"]:
        pytest.skip("anclas_km vacia")

    cursor.execute(
        """
        SELECT count(*) AS n FROM (
            SELECT ruta FROM anclas_ruta_km
             GROUP BY ruta
            HAVING bool_or(capa = 'mojones_km') AND bool_or(capa <> 'mojones_km')
        ) q
        """
    )
    assert cursor.fetchone()["n"] == 0


# --------------------------------------------------------------------------
# de que relacion lee `geom_por_ruta_km`
# --------------------------------------------------------------------------


def test_la_relacion_de_anclas_es_lista_blanca():
    """El nombre se interpola en el SQL: no puede llegar cualquier cosa."""
    with pytest.raises(ValueError, match="relacion de anclas desconocida"):
        geom_por_ruta_km(None, "RN9", 300, relacion="mojones_km; DROP TABLE events")
    assert set(RELACIONES_ANCLAS) == {"mojones_km", "anclas_ruta_km"}


def test_el_default_sigue_siendo_mojones_km():
    """Cambiar el default moveria eventos ya geolocalizados: es otra decision."""
    import inspect

    assert inspect.signature(geom_por_ruta_km).parameters["relacion"].default == "mojones_km"


def test_rn3_680_690_se_dibuja_con_las_anclas_de_dnv(cursor):
    """El hueco urbano de Bahia Blanca, que ninguna fuente habia cerrado.

    `mojones_km` no trae ni un mojon entre el km 678 y el 695 de la RN3, asi
    que ese tramo no tenia traza. DNV publica 26 postes entre el km 675 y 700.
    """
    cursor.execute("SELECT count(*) AS n FROM anclas_km WHERE ruta = 'RN3'")
    if not cursor.fetchone()["n"]:
        pytest.skip("anclas_km sin datos de RN3")

    # con la capa vieja no hay dos mojones en el rango: lo mejor que sale es un
    # POINT interpolado entre los de afuera, y un punto no es la traza de un
    # tramo (por eso el tramo quedaba en NULL).
    viejo = geom_por_ruta_km(cursor, "RN3", 680, 690, relacion="mojones_km")
    cursor.execute("SELECT fuente FROM mojones_km WHERE ruta='RN3' LIMIT 1")
    fuente = cursor.fetchone()
    if fuente and fuente["fuente"] == "dnv_2025":
        assert viejo is not None and viejo.startswith("LINESTRING(")
    else:
        assert viejo is None or viejo.startswith("POINT(")

    wkt = geom_por_ruta_km(cursor, "RN3", 680, 690, relacion="anclas_ruta_km")
    assert wkt is not None and wkt.startswith("LINESTRING(")


def test_la_traza_de_un_tramo_es_estable_entre_corridas(cursor):
    """Con varias capas conviven anclas en el mismo km: el orden no puede ser
    el que elija el planner, o la recarga dejaria de ser idempotente."""
    cursor.execute("SELECT count(*) AS n FROM anclas_km")
    if not cursor.fetchone()["n"]:
        pytest.skip("anclas_km vacia")

    primera = geom_por_ruta_km(cursor, "RN9", 300, 310, relacion="anclas_ruta_km")
    for _ in range(3):
        assert geom_por_ruta_km(cursor, "RN9", 300, 310, relacion="anclas_ruta_km") == primera


def test_postes_dnv_no_admite_duplicados_o_registros_sin_identidad(monkeypatch):
    from sources.red_vial import sigvial
    from sources.siname.mojones import _postes_dnv

    poste = _feature({"id_mojon": 17, "cod_ruta": "0003", "progresiva": 680}, [-62.3, -38.7, 42])
    monkeypatch.setattr(sigvial, "descargar_capa", lambda _: [poste])
    assert _postes_dnv()[1] == [("RN3", 680.0, -62.3, -38.7, None, "17")]
    for invalidas in ([], [poste, poste], [poste, {}]):
        monkeypatch.setattr(sigvial, "descargar_capa", lambda _, filas=invalidas: filas)
        with pytest.raises(RuntimeError, match="inválidos"):
            _postes_dnv()
