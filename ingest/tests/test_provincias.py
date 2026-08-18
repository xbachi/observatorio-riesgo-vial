"""Las 24 provincias del IGN y la provincia de cada tramo (migración 095).

QUÉ PROTEGE
===========
`red_vial.provincia` estaba en NULL en 13.886 de 20.345 tramos porque salía de
`PROVINCIA_POR_FDC`, un diccionario a mano que traduce el acrónimo del organismo
que publicó la traza ("IDECOR" → Córdoba) y cubre 10 de los 20 acrónimos. Los que
faltaban eran los ilegibles: "AVP", "UNIDE", "DPV".

Acá la provincia sale de la geometría contra una capa **pública sin credencial**.
Los dos invariantes que estos tests fijan:

1. **La capa es pública.** Si algún día esto apunta a `gis.minseg.gob.ar`, la
   migración de independencia se deshizo sin que nadie lo note.
2. **Una provincia deducida de una sigla y una calculada contra el polígono no
   son la misma afirmación**, y por eso `provincia_origen` las distingue. Un
   `UPDATE` que pisara todo escondería que el diccionario pudo equivocarse.
"""

from __future__ import annotations

import pytest

from sources.red_vial.provincias import CAPA, SQL_ASIGNAR, SQL_UPSERT, URL_WFS, cargar


class _CursorFalso:
    def __init__(self, total=24):
        self.ejecutadas: list[tuple] = []
        self.rowcount = 1
        self._total = total

    def execute(self, sql, params=None):
        self.ejecutadas.append((sql, params))

    def fetchone(self):
        return {"n": self._total}


def _feature(in1="14", nam="Córdoba", fna="Provincia de Córdoba", geom=True):
    return {
        "type": "Feature",
        "properties": {"in1": in1, "nam": nam, "fna": fna},
        "geometry": (
            {"type": "Polygon",
             "coordinates": [[[-64.0, -31.0], [-64.0, -32.0], [-63.0, -32.0], [-64.0, -31.0]]]}
            if geom else None
        ),
    }


def test_la_capa_es_publica_y_del_ign():
    """Si esto apunta al portal del MinSeg, la independencia se deshizo."""
    assert "ign.gob.ar" in URL_WFS
    assert "minseg" not in URL_WFS
    assert CAPA.startswith("ign:")


def test_carga_las_que_traen_todo():
    cur = _CursorFalso()
    r = cargar(cur, [_feature(), _feature(in1="06", nam="Buenos Aires")])
    assert r["descartadas"] == 0
    assert r["provincias"] == 24


@pytest.mark.parametrize(
    "kwargs",
    [{"in1": ""}, {"nam": ""}, {"geom": False}],
)
def test_descarta_lo_incompleto_en_vez_de_inventar(kwargs):
    cur = _CursorFalso()
    r = cargar(cur, [_feature(**kwargs)])
    assert r["descartadas"] == 1


def test_el_upsert_no_reescribe_si_nada_cambio():
    """Sin la guarda, cada carga movería `cargada_en` de las 24 filas y el dato
    'cuándo cambió esta provincia' dejaría de significar algo. Es el mismo
    problema que tuvieron `orsep`, `pna` e `ina_pronostico` con `capturado_en`."""
    assert "WHERE provincias.nombre IS DISTINCT FROM" in SQL_UPSERT
    assert "ST_Equals" in SQL_UPSERT


def test_se_elige_la_provincia_con_MAS_solape_no_la_primera():
    """Un tramo de 10 km sobre el límite toca dos provincias. Quedarse con la
    primera que intersecta es una moneda al aire.

    El solape se suma SOBRE LAS PARTES (`provincias_partes`, migración 096): la
    provincia está partida en pedazos, así que la traza que cae en ella es la
    suma de lo que cae en cada pedazo."""
    assert "sum(ST_Length(ST_Intersection" in SQL_ASIGNAR
    assert "row_number() OVER" in SQL_ASIGNAR
    assert "puesto = 1" in SQL_ASIGNAR


def test_el_desempate_solo_corre_para_los_empates():
    """Calcular la intersección para los ~20.000 tramos, cuando casi todos tienen
    una sola provincia candidata, era parte de por qué esto tardaba diez
    minutos."""
    assert "WHERE c.cuantas = 1" in SQL_ASIGNAR
    assert "WHERE c.cuantas > 1" in SQL_ASIGNAR


def test_el_join_va_contra_las_partes_y_no_contra_el_poligono_entero():
    """La regresión que costó diez minutos: el polígono de Tierra del Fuego tiene
    3.269.176 vértices con el reclamo antártico, y el índice GiST indexa el bbox.
    El join tiene que ir contra `provincias_partes`."""
    assert "provincias_partes" in SQL_ASIGNAR
    assert "JOIN provincias p ON p.in1" in SQL_ASIGNAR  # sólo para el nombre


def test_la_asignacion_deja_escrito_que_la_resolvio_la_geometria():
    assert "provincia_origen = 'geom'" in SQL_ASIGNAR


@pytest.mark.auditoria
def test_las_24_provincias_estan_cargadas(cursor):
    cursor.execute("SELECT count(*) AS n FROM provincias")
    assert cursor.fetchone()["n"] == 24, "correr `uv run cli.py provincias cargar`"


@pytest.mark.auditoria
def test_la_provincia_por_geometria_cubre_casi_toda_la_red(cursor):
    """El punto de todo esto: que `red_vial.provincia` deje de estar vacía."""
    cursor.execute(
        "SELECT count(*) AS con_geom, count(provincia) AS con_provincia "
        "  FROM red_vial WHERE geom IS NOT NULL"
    )
    f = cursor.fetchone()
    cobertura = f["con_provincia"] / f["con_geom"]
    assert cobertura > 0.98, (
        f"sólo {cobertura:.1%} de los tramos con geometría tienen provincia; "
        "correr `uv run cli.py provincias cargar`"
    )


@pytest.mark.auditoria
def test_ninguna_provincia_asignada_queda_fuera_del_catalogo(cursor):
    """Una sola grafía por provincia.

    Este test nació fallando, y por eso vale: la primera carga dejó `CABA` (23
    tramos) y `Tierra del Fuego` (61) del diccionario de acrónimos conviviendo
    con `Ciudad Autónoma de Buenos Aires` y `Tierra del Fuego, Antártida e Islas
    del Atlántico Sur` del IGN. Dos escrituras de la misma provincia en la misma
    columna: cualquier `GROUP BY provincia` las cuenta como dos.
    """
    cursor.execute(
        """
        SELECT DISTINCT rv.provincia
          FROM red_vial rv
         WHERE rv.provincia IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM provincias p WHERE p.nombre = rv.provincia)
        """
    )
    huerfanas = [f["provincia"] for f in cursor.fetchall()]
    assert not huerfanas, f"provincias que no están en el catálogo del IGN: {huerfanas}"


@pytest.mark.auditoria
def test_la_provincia_la_resuelve_la_geometria_y_no_el_acronimo(cursor):
    """Una sola columna, un solo método.

    El diccionario de acrónimos dice QUIÉN PUBLICA la traza, no dónde está: 14
    tramos caen en otra provincia que la de su organismo. Mezclar los dos
    métodos en la misma columna hace que «provincia» signifique dos cosas
    distintas según la fila.
    """
    cursor.execute(
        "SELECT count(*) AS n FROM red_vial "
        " WHERE geom IS NOT NULL AND provincia_origen IS DISTINCT FROM 'geom'"
    )
    assert cursor.fetchone()["n"] == 0, (
        "hay tramos con provincia que no salió de la geometría; correr "
        "`uv run cli.py provincias cargar --reasignar-todo`"
    )
