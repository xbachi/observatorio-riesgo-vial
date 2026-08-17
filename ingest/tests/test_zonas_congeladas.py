"""La copia congelada de las 168 zonas del SMN.

QUÉ PROTEGE
===========
`config/zonas_smn_geom.geojson` es la única pieza de geografía del proyecto que
vivía en un solo lugar: la capa `Alertas_SMN` del portal del MinSeg, detrás de
la credencial SINAME. Un corte de esa credencial no borraba `zonas_smn`, pero la
volvía **irreconstruible**, y eso no se nota hasta que alguien necesita levantar
una base nueva.

Sin esos polígonos, 20.282 tramos se quedan sin región y `umbrales_smn.yaml`
deja de ser aplicable — y por diseño eso no devuelve "verde": levanta
`SinUmbral`, o sea "no puedo afirmar".

Estos tests son puros salvo el último, que compara contra la base y por eso
lleva el marker `auditoria`: **un test afirma sobre código, una auditoría afirma
sobre datos** (CLAUDE.md), y que la base tenga las zonas cargadas es un hecho
sobre datos.
"""

from __future__ import annotations

import json

import pytest

from sources.smn.zonas import (
    ARCHIVO_GEOMETRIA,
    coleccion_congelada,
    comparar_con_congelada,
    zonas_de_geojson,
)

ZONAS_ESPERADAS = 168


def test_el_archivo_existe_y_es_geojson_valido():
    assert ARCHIVO_GEOMETRIA.is_file(), f"falta {ARCHIVO_GEOMETRIA}"
    d = coleccion_congelada()
    assert d["type"] == "FeatureCollection"
    assert len(d["features"]) == ZONAS_ESPERADAS


def test_todas_las_zonas_tienen_id_nombre_y_poligono():
    """Los tres campos que `zonas_de_geojson` necesita. Si falta uno, la zona se
    descarta EN SILENCIO al cargar y aparece como un agujero de cobertura."""
    for f in coleccion_congelada()["features"]:
        props = f.get("properties") or {}
        assert isinstance(props.get("id"), int), f"id no entero en {props}"
        assert (props.get("name") or "").strip(), f"nombre vacío en {props}"
        geom = f.get("geometry") or {}
        # El portal manda 166 `Polygon` y 2 `MultiPolygon`; el cargador acepta
        # los dos y normaliza con `ST_Multi`. Se guarda tal cual viene: convertir
        # todo a MultiPolygon al congelarlo sería reescribir el dato de origen.
        assert geom.get("type") in ("Polygon", "MultiPolygon"), (
            f"{props.get('name')}: {geom.get('type')}"
        )
        assert geom.get("coordinates"), f"{props.get('name')} sin coordenadas"


def test_los_id_smn_son_unicos():
    ids = [f["properties"]["id"] for f in coleccion_congelada()["features"]]
    assert len(set(ids)) == len(ids) == ZONAS_ESPERADAS


def _decimales(valor: float) -> int:
    texto = repr(float(valor))
    return len(texto.split(".")[1]) if "." in texto else 0


def _coordenadas(obj):
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            yield obj
        else:
            for parte in obj:
                yield from _coordenadas(parte)


def test_la_geometria_conserva_la_precision_del_portal():
    """El archivo NO puede ser una versión redondeada, y este test existe porque
    la primera vez lo fue.

    Se generó con `ST_AsGeoJSON(geom)`, que redondea a 9 decimales por defecto;
    el payload original del portal trae 15. Físicamente la diferencia es de
    décimas de milímetro y no mueve ningún tramo de zona — pero `ST_Equals`, que
    es la detección de cambios del cargador, **no tiene tolerancia**: daba las
    168 zonas como "redibujadas" en cada carga, recalculaba el cruce de 20.345
    tramos al pedo, y dejaba la señal de rezonificación del SMN permanentemente
    encendida. Una alarma que suena siempre no es una alarma.
    """
    maximo = max(
        _decimales(v)
        for f in coleccion_congelada()["features"]
        for c in _coordenadas(f["geometry"]["coordinates"])
        for v in c
    )
    assert maximo >= 12, (
        f"la coordenada más precisa tiene {maximo} decimales: el archivo está "
        "redondeado. Regenerarlo desde el payload del portal, no desde "
        "ST_AsGeoJSON (que redondea a 9)."
    )


def test_no_se_congelo_el_estado_de_alerta():
    """La capa del portal trae `max_level*`, `desc*`, `cold_update`… que son el
    estado de alerta DEL MOMENTO. Congelarlos sería guardar un pronóstico de un
    martes como si fuera geografía."""
    for f in coleccion_congelada()["features"]:
        assert set(f["properties"]) == {"id", "name"}, (
            f"propiedades de más en {f['properties'].get('name')}: "
            f"{sorted(set(f['properties']) - {'id', 'name'})}"
        )


def test_la_coleccion_se_convierte_en_filas_cargables():
    """El puente real: el archivo tiene que atravesar `zonas_de_geojson` entero,
    que es exactamente lo que corre al cargar."""
    filas = zonas_de_geojson(coleccion_congelada())
    assert len(filas) == ZONAS_ESPERADAS
    for id_smn, nombre, _region, _altitud, zonda, wkt in filas:
        assert isinstance(id_smn, int)
        assert nombre and nombre == nombre.strip()
        assert isinstance(zonda, bool)
        assert wkt.startswith(("MULTIPOLYGON", "POLYGON"))


def test_casi_todas_las_zonas_tienen_region_en_el_yaml():
    """`zonas_smn.yaml` mapea zona -> región de umbrales. Una zona sin región se
    persiste igual (con `region = NULL`) a propósito, pero si el número crece hay
    un desfasaje entre el archivo de geometría y el de mapeo."""
    filas = zonas_de_geojson(coleccion_congelada())
    sin_region = [n for _i, n, r, _a, _z, _w in filas if r is None]
    assert not sin_region, f"{len(sin_region)} zonas sin región: {sorted(sin_region)[:10]}"


def test_comparar_contra_si_misma_no_encuentra_diferencias():
    """La herramienta de contraste con el portal, ejercitada contra la copia:
    si dice que algo cambió comparándose consigo misma, no sirve para detectar
    una rezonificación de verdad."""
    diff = comparar_con_congelada(coleccion_congelada())
    assert diff == {
        "altas": [],
        "bajas": [],
        "redibujadas": [],
        "iguales": ZONAS_ESPERADAS,
    }


def test_comparar_detecta_un_alta_una_baja_y_un_redibujo():
    """La contracara: tiene que encontrar los tres casos cuando existen."""
    d = json.loads(json.dumps(coleccion_congelada()))  # copia profunda
    fs = d["features"]
    baja = fs.pop()["properties"]["id"]
    redibujada = fs[0]["properties"]["id"]
    fs[0]["geometry"]["coordinates"][0][0][0] = [-60.0, -35.0]
    alta = 999999
    fs.append({
        "type": "Feature",
        "properties": {"id": alta, "name": "ZONA INVENTADA"},
        "geometry": {"type": "MultiPolygon",
                     "coordinates": [[[[-60.0, -35.0], [-60.0, -34.0],
                                       [-59.0, -34.0], [-60.0, -35.0]]]]},
    })
    diff = comparar_con_congelada(d)
    assert diff["altas"] == [alta]
    assert diff["bajas"] == [baja]
    assert diff["redibujadas"] == [redibujada]


@pytest.mark.auditoria
def test_la_copia_coincide_con_lo_que_hay_cargado(cursor):
    """Auditoría: el archivo del repo y la tabla tienen que decir lo mismo.

    Si divergen, levantar una base nueva desde el repo daría una regionalización
    distinta de la que está produciendo las amenazas de hoy.
    """
    cursor.execute("SELECT id_smn, nombre FROM zonas_smn")
    en_base = {f["id_smn"]: f["nombre"] for f in cursor.fetchall()}
    en_repo = {f["properties"]["id"]: f["properties"]["name"]
               for f in coleccion_congelada()["features"]}
    assert en_base.keys() == en_repo.keys(), (
        f"solo en base: {sorted(en_base.keys() - en_repo.keys())[:5]} · "
        f"solo en repo: {sorted(en_repo.keys() - en_base.keys())[:5]}"
    )
    distintos = {i: (en_base[i], en_repo[i]) for i in en_base if en_base[i] != en_repo[i]}
    assert not distintos, f"nombres distintos: {list(distintos.items())[:5]}"


@pytest.mark.auditoria
def test_la_geometria_del_repo_es_la_misma_que_la_cargada(cursor):
    """No alcanza con que coincidan los ids: la geometría decide qué tramo cae
    en qué zona.

    Se compara con `ST_Equals` —la MISMA prueba que usa el cargador para decidir
    si una zona se redibujó— y no comparando dos `ST_AsGeoJSON`. La primera
    versión de este test hacía eso último y por eso no vio que el archivo estaba
    redondeado: los dos lados pasaban por la misma función que redondeaba.

    Qué detecta y qué no: detecta que la TABLA se haya movido respecto del repo
    (alguien cargó del portal, o el SMN rezonificó). Después de un
    `python -m sources.smn.zonas` que carga del archivo, obviamente coinciden —
    ahí el que vale es `test_la_geometria_conserva_la_precision_del_portal`.
    """
    distintas = []
    for f in coleccion_congelada()["features"]:
        cursor.execute(
            """
            SELECT ST_Equals(
                     z.geom::geometry,
                     ST_Multi(ST_GeomFromGeoJSON(%s))
                   ) AS igual
              FROM zonas_smn z WHERE z.id_smn = %s
            """,
            (json.dumps(f["geometry"]), f["properties"]["id"]),
        )
        fila = cursor.fetchone()
        if fila is None or not fila["igual"]:
            distintas.append(f["properties"]["id"])
    assert not distintas, (
        f"{len(distintas)} zonas con geometría distinta de la del repo: {distintas[:5]}. "
        "Si el SMN rezonificó, regenerar el archivo; si no, alguien cargó del portal."
    )
