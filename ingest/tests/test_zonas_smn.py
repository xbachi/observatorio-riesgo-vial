"""Las 168 zonas del SMN: mapeo a regiones y persistencia como geografia.

Los tests puros verifican el YAML contra si mismo y contra la tabla de
umbrales. Los que necesitan Postgres (fixture `cursor`, que se saltea si no hay
base) verifican lo unico que el YAML no puede: que la capa real siga teniendo
las mismas 168 zonas, y que la red vial quede efectivamente cubierta.
"""

from __future__ import annotations

import yaml

from sources.smn.umbrales import (
    ALTITUDES, RUTA_ZONAS, cargar_umbrales, cargar_zonas, zona_de_nombre,
)
from sources.smn.zonas import zonas_de_geojson

ZONAS_DE_LA_CAPA = 168


def _yaml():
    return yaml.safe_load(RUTA_ZONAS.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- puros


def test_hay_una_entrada_por_zona_y_ninguna_repetida():
    datos = _yaml()
    plano = [z for zs in datos["regiones"].values() for z in zs]
    assert len(plano) == ZONAS_DE_LA_CAPA, f"faltan o sobran zonas: {len(plano)}"
    assert len(set(plano)) == len(plano), "hay una zona en dos regiones"
    assert len(cargar_zonas()) == ZONAS_DE_LA_CAPA


def test_toda_region_usada_existe_en_la_tabla_de_umbrales():
    # Si alguien inventa una region en zonas_smn.yaml, los tramos de esa region
    # se quedan sin umbral de lluvia sin que nadie se entere.
    regiones = set(_yaml()["regiones"])
    assert regiones == set(cargar_umbrales()["lluvia"])


def test_las_altitudes_son_las_tres_conocidas_y_nombran_zonas_reales():
    datos = _yaml()
    conocidas = {z for zs in datos["regiones"].values() for z in zs}
    for clave in datos["altitud"]:
        assert clave in ("cordillera", "sierras"), clave
        for nombre in datos["altitud"][clave]:
            assert nombre in conocidas, f"{nombre} no esta en ninguna region"
    for nombre in datos["zonda"]:
        assert nombre in conocidas, f"zonda: {nombre} no esta en ninguna region"
    assert {z.altitud for z in cargar_zonas().values()} <= set(ALTITUDES)


def test_las_zonas_que_se_llaman_cordillera_son_cordillera():
    # Es el hallazgo que hace posible todo esto: el nombre de la zona del SMN
    # ya distingue altitud. Si alguna "CORDILLERA X" quedara como llanura,
    # heredaria el umbral de nieve de la pampa (1 cm = amarillo).
    for nombre, zona in cargar_zonas().items():
        if nombre.startswith("CORDILLERA "):
            assert zona.altitud == "cordillera", nombre


def test_el_zonda_solo_se_emite_en_cuyo_y_el_noa():
    # "desde los 38S (norte de Neuquen) hasta el limite con Bolivia. Las
    # provincias comprendidas son las de Cuyo y del NOA"
    # (PreguntasFrecuentes.pdf, pregunta 14). Ninguna zona patagonica ni
    # pampeana puede tener Zonda.
    prohibidas = {"patagonia_norte", "patagonia_sur", "pampeana_sur",
                  "centro_buenos_aires", "litoral_misiones"}
    for zona in cargar_zonas().values():
        if zona.zonda:
            assert zona.region not in prohibidas, zona


def test_las_dudosas_estan_declaradas_y_son_zonas_reales():
    # El valor de la lista `dudosas` es que este al dia: si alguien cambia una
    # asignacion y se olvida de la nota, esto no lo detecta, pero si detecta
    # que la nota apunte a una zona que ya no existe.
    conocidas = set(cargar_zonas())
    for caso in _yaml()["dudosas"]:
        assert caso["zona"] in conocidas, caso["zona"]
        assert caso["motivo"].strip()


def test_una_zona_que_el_yaml_no_conoce_se_persiste_sin_region():
    # No se descarta: es preferible tener el poligono y ver el agujero en
    # v_cobertura_zonas_smn que perderlo en silencio.
    coleccion = {"features": [{
        "properties": {"id": 99999, "name": "ZONA QUE NO EXISTE"},
        "geometry": {"type": "Polygon",
                     "coordinates": [[[-60, -34], [-59, -34], [-59, -33], [-60, -34]]]},
    }]}
    (id_smn, nombre, region, altitud, zonda, wkt), = zonas_de_geojson(coleccion)
    assert (id_smn, nombre, region, altitud, zonda) == (99999, "ZONA QUE NO EXISTE",
                                                        None, None, False)
    assert wkt.startswith("POLYGON")


def test_una_zona_sin_geometria_no_se_persiste():
    coleccion = {"features": [
        {"properties": {"id": 1, "name": "MENDOZA"}, "geometry": None},
        {"properties": {"id": 2, "name": "MENDOZA"}, "geometry": {"type": "Polygon",
                                                                  "coordinates": []}},
    ]}
    assert zonas_de_geojson(coleccion) == []


# ------------------------------------------------------------------ con base


def test_la_capa_sigue_teniendo_las_mismas_zonas(cursor):
    cursor.execute("SELECT nombre, region, altitud FROM zonas_smn")
    filas = cursor.fetchall()
    if not filas:
        import pytest
        pytest.skip("zonas_smn vacia: correr `python -m sources.smn.zonas`")
    assert len(filas) == ZONAS_DE_LA_CAPA
    for fila in filas:
        zona = zona_de_nombre(fila["nombre"])
        assert zona is not None, f"{fila['nombre']} esta en la base y no en el YAML"
        assert fila["region"] == zona.region
        assert fila["altitud"] == zona.altitud


def test_ningun_tramo_de_la_red_queda_sin_region(cursor):
    cursor.execute("SELECT count(*) AS n FROM zonas_smn")
    if cursor.fetchone()["n"] == 0:
        import pytest
        pytest.skip("zonas_smn vacia: correr `python -m sources.smn.zonas`")
    cursor.execute("SELECT * FROM v_cobertura_zonas_smn WHERE region = '(sin region)'")
    huerfanos = cursor.fetchall()
    assert huerfanos == [], f"tramos sin umbral regionalizado: {huerfanos}"
