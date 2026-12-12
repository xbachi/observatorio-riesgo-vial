"""`red-vial ign-sombra`: la traza provincial del IGN al lado de la nuestra.

QUÉ PROTEGE
===========
16.727 de los 20.345 tramos de `red_vial` (82,2 %) tienen su geometría de
`Rutas_RA`, que entra con la credencial SINAME. El IGN publica su propia
compilación provincial en un WFS abierto, así que hay un camino público — pero
**es otra compilación**, y recargar `red_vial` reasigna `evento_tramo`,
`tramo_zona_smn`, `tramo_celda_clima`, `tramo_vigilancia` y `amenazas`.

Descubrir después cuánto se movió es el orden equivocado. Esta tabla sombra
existe para tener el número antes, y estos tests fijan las dos cosas que hacen
que el número signifique algo:

1. **El tope no es una tolerancia de coincidencia.** Un tramo cuya línea del IGN
   más cercana está a 4 km no está "cubierto con 4 km de error": el IGN no lo
   tiene. `distancia_m` en NULL con la fila presente significa "más lejos que el
   tope", igual que en `evento_match` (migración 074).
2. **La consulta usa el índice.** La primera versión metía `ST_DWithin` dentro
   del `LATERAL` y eso impedía el KNN: pasó de ~4 minutos a más de 13 sin
   terminar. Un comando que no termina no se corre, y un número que nadie mide
   no decide nada.
"""

from __future__ import annotations

import pytest

from sources.red_vial.ign_sombra import (
    CAPA_PROVINCIAL,
    SQL_COMPARAR,
    TOPE_BUSQUEDA_M,
    URL_WFS,
    _entero,
    cargar,
    resumen,
)


class _CursorFalso:
    def __init__(self, resumen=None):
        self.ejecutadas: list[str] = []
        self.lotes: list[list] = []
        self._resumen = resumen or {"n": 0, "km": 0}

    def execute(self, sql, _params=None):
        self.ejecutadas.append(sql)

    def executemany(self, sql, filas):
        self.ejecutadas.append(sql)
        self.lotes.append(list(filas))

    def fetchone(self):
        return self._resumen


def _feature(gid, geom=True, **props):
    base = {"gid": gid, "rtn": "8", "fdc": "DVP Prueba", "sag": "IGN",
            "typ": 40, "rst": 2, "hct": 2}
    base.update(props)
    return {
        "type": "Feature",
        "properties": base,
        "geometry": (
            {"type": "MultiLineString", "coordinates": [[[-60.0, -35.0], [-60.1, -35.1]]]}
            if geom else None
        ),
    }


# ---------------------------------------------------------------------------
# el upstream es público: eso es la mitad del punto
# ---------------------------------------------------------------------------


def test_apunta_al_wfs_publico_del_ign_y_no_al_portal():
    """Si esto apunta a `gis.minseg.gob.ar`, la tabla sombra no sirve para nada:
    estaría midiendo la credencial contra sí misma."""
    assert "ign.gob.ar" in URL_WFS
    assert "minseg" not in URL_WFS
    assert CAPA_PROVINCIAL.startswith("ign:")


# ---------------------------------------------------------------------------
# carga
# ---------------------------------------------------------------------------


def test_carga_en_un_solo_lote_y_no_fila_por_fila():
    """Fila por fila son 12.928 round-trips y tardaba más de diez minutos."""
    cur = _CursorFalso({"n": 2, "km": 10})
    cargar(cur, [_feature(1), _feature(2)])
    assert len(cur.lotes) == 1
    assert len(cur.lotes[0]) == 2


def test_descarta_las_que_vienen_sin_geometria_y_lo_cuenta():
    """Una línea sin geometría no se inventa ni se cuela: se descarta y el
    número de descartadas viaja en el resumen."""
    cur = _CursorFalso({"n": 1, "km": 5})
    r = cargar(cur, [_feature(1), _feature(2, geom=False)])
    assert r["descartadas"] == 1
    assert len(cur.lotes[0]) == 1


def test_una_fila_sin_gid_se_descarta():
    cur = _CursorFalso({"n": 0, "km": 0})
    r = cargar(cur, [_feature(None)])
    assert r["descartadas"] == 1
    assert cur.lotes[0] == []


def test_vaciar_es_opcional_y_por_defecto_si():
    cur = _CursorFalso({"n": 1, "km": 1})
    cargar(cur, [_feature(1)])
    assert any("TRUNCATE" in s for s in cur.ejecutadas)

    cur2 = _CursorFalso({"n": 1, "km": 1})
    cargar(cur2, [_feature(1)], vaciar=False)
    assert not any("TRUNCATE" in s for s in cur2.ejecutadas)


@pytest.mark.parametrize(
    "entrada,esperado",
    [("40", 40), (40, 40), (None, None), ("", None), ("no-es-un-numero", None), (4.9, 4)],
)
def test_entero_no_rompe_con_basura(entrada, esperado):
    assert _entero(entrada) == esperado


# ---------------------------------------------------------------------------
# la consulta de comparación
# ---------------------------------------------------------------------------


def test_el_knn_no_lleva_st_dwithin_adentro():
    """La regresión que costó 13 minutos: `ST_DWithin` dentro del `LATERAL`
    impide que el planificador use el índice GiST para `ORDER BY <->`."""
    subquery = SQL_COMPARAR.split("LEFT JOIN LATERAL")[1].split(") cerca")[0]
    assert "<->" in subquery, "el KNN es lo que hace que esto termine"
    assert "ST_DWithin" not in subquery, (
        "ST_DWithin dentro del LATERAL rompe el uso del índice: el tope se "
        "aplica después, sobre la distancia ya calculada"
    )


def test_el_tope_se_aplica_afuera_y_deja_null():
    """`distancia_m` NULL con la fila presente = más lejos que el tope. Si el
    tope filtrara filas, un tramo que el IGN no tiene desaparecería del conteo
    en vez de contarse como hueco."""
    assert "CASE WHEN cerca.dist <= %(tope)s" in SQL_COMPARAR
    assert "WHERE cerca.dist" not in SQL_COMPARAR


def test_el_tope_por_defecto_es_holgado():
    """No es una tolerancia de coincidencia sino un radio de búsqueda: con un
    radio corto, un desplazamiento de compilación se leería como ausencia."""
    assert TOPE_BUSQUEDA_M >= 1000


# ---------------------------------------------------------------------------
# contra la base
# ---------------------------------------------------------------------------


@pytest.mark.auditoria
def test_la_sombra_esta_cargada_y_el_diff_calculado(cursor):
    """Auditoría: que el material de análisis exista. Si está vacío, cualquier
    afirmación sobre «cuánto reproduce el IGN» no tiene con qué sostenerse."""
    cursor.execute("SELECT count(*) AS n FROM red_vial_ign_sombra")
    assert cursor.fetchone()["n"] > 10_000, (
        "red_vial_ign_sombra vacía o incompleta: "
        "`uv run cli.py red-vial ign-sombra --cargar`"
    )
    cursor.execute("SELECT count(*) AS n FROM red_vial_ign_cobertura")
    assert cursor.fetchone()["n"] > 0, (
        "sin diff calculado: `uv run cli.py red-vial ign-sombra --comparar`"
    )


def test_el_resumen_distingue_procedencia_de_la_red_instalada(cursor):
    cursor.execute("""
        CREATE TEMP TABLE red_vial (id int, jurisdiccion text, origen text, geom geography);
        INSERT INTO red_vial (id,jurisdiccion,origen) VALUES
          (1,'provincial','rutas_ra:prov'), (2,'provincial','ign:prov'),
          (3,'nacional','ign:nac');
        CREATE TEMP TABLE red_vial_ign_cobertura (tramo_id int, distancia_m int);
        INSERT INTO red_vial_ign_cobertura VALUES (1,NULL),(2,0),(3,150);
        CREATE TEMP TABLE red_vial_ign_sombra (fdc text,largo_km numeric,geom geography);
    """)
    resultado = resumen(cursor)
    assert resultado["provincial"]["tramos"] == 2
    assert resultado["provincial"]["del_ign"] == 1
    assert resultado["provincial"]["con_linea_ign"] == 1
    assert {fila["ide"]: fila["cubiertos"] for fila in resultado["por_ide"]} == {
        "rutas_ra:prov": 0, "ign:prov": 1,
    }
