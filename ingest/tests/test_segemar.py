"""Tests del catálogo `volcanes` (inventario de SEGEMAR).

Puros salvo el último, que usa el fixture `cursor` (rollback siempre) para
probar que `tramo_volcan` se llena de verdad contra `red_vial`.
"""

from __future__ import annotations

import json
from pathlib import Path

from sources.segemar.carga import RADIO_TRAMO_VOLCAN_M, SQL_TRAMO_VOLCAN, combinar

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "segemar" / "muestras"
INVENTARIO = MUESTRAS / "volcanes_inventario.json"
RIESGO = MUESTRAS / "volcanes_riesgo_relativo.json"


def cargar(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def test_las_muestras_existen():
    assert INVENTARIO.is_file()
    assert RIESGO.is_file()


def test_las_65_features_reales_se_combinan():
    inventario, riesgo = cargar(INVENTARIO), cargar(RIESGO)
    assert len(inventario["features"]) == 65
    assert len(riesgo["features"]) == 65

    filas = combinar(inventario, riesgo)
    assert len(filas) == 65


def test_cada_fila_tiene_nombre_geom_y_riesgo():
    filas = combinar(cargar(INVENTARIO), cargar(RIESGO))
    nombres = {f["nombre"] for f in filas}
    assert "Tuzgle" in nombres
    tuzgle = next(f for f in filas if f["nombre"] == "Tuzgle")
    assert tuzgle["lat"] == -24.056
    assert tuzgle["lon"] == -66.479
    assert tuzgle["riesgo_relativo"] is not None
    assert tuzgle["nivel_alerta"] is None, "no hay alerta viva: siempre NULL"
    assert tuzgle["propiedades"]["provincia"] == "Jujuy"
    assert tuzgle["propiedades"]["codigo"] == 1


def test_nivel_alerta_siempre_none():
    """Regla dura del spike: ninguna de las dos capas trae alerta viva."""
    filas = combinar(cargar(INVENTARIO), cargar(RIESGO))
    assert all(f["nivel_alerta"] is None for f in filas)


def test_riesgo_relativo_trae_los_seis_niveles_observados():
    filas = combinar(cargar(INVENTARIO), cargar(RIESGO))
    niveles = {f["riesgo_relativo"] for f in filas}
    assert niveles == {
        "Muy alto", "Alto", "Moderado", "Bajo", "Muy bajo", "No evaluado",
    }


def test_un_volcan_sin_contraparte_de_riesgo_no_rompe():
    """Si el `codigo` no aparece en la capa de riesgo, riesgo_relativo queda
    en None en vez de reventar el resto de la combinación."""
    inventario = {
        "features": [
            {
                "geometry": {"type": "Point", "coordinates": [-68.0, -32.0]},
                "properties": {"codigo": 999, "nombre": "Volcán de prueba"},
            }
        ]
    }
    riesgo = {"features": []}
    filas = combinar(inventario, riesgo)
    assert len(filas) == 1
    assert filas[0]["riesgo_relativo"] is None


def test_un_item_sin_geometria_de_punto_se_saltea():
    inventario = {
        "features": [
            {"geometry": None, "properties": {"codigo": 1, "nombre": "Sin geom"}},
            {
                "geometry": {"type": "Point", "coordinates": [-68.0, -32.0]},
                "properties": {"codigo": 2, "nombre": "Con geom"},
            },
        ]
    }
    filas = combinar(inventario, {"features": []})
    assert len(filas) == 1
    assert filas[0]["nombre"] == "Con geom"


# --------------------------------------------------------------------------
# tramo_volcan contra la base (rollback siempre)
# --------------------------------------------------------------------------


def test_tramo_volcan_se_llena_para_un_volcan_cerca_de_un_tramo(cursor):
    """Un tramo sintético de red_vial a ~5 km de un volcán sintético tiene que
    aparecer en `tramo_volcan`; uno a ~100 km (fuera del radio de 30 km) no.

    A latitud -24.056, 1 grado de longitud son ~101,6 km (111,32 km *
    cos(24°)): 0.05 grados ~5 km, 1.0 grado ~101 km. `red_vial.geom` es
    LineString (no Point): cada tramo sintético es un segmento cortito.
    """
    cursor.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen)
        VALUES ('RN_TEST', 0, 10,
                ST_SetSRID(ST_MakeLine(
                    ST_MakePoint(-66.539, -24.056), ST_MakePoint(-66.529, -24.056)
                ), 4326)::geography,
                'test')
        RETURNING id
        """
    )
    tramo_cerca_id = cursor.fetchone()["id"]

    cursor.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen)
        VALUES ('RN_TEST', 10, 20,
                ST_SetSRID(ST_MakeLine(
                    ST_MakePoint(-67.489, -24.056), ST_MakePoint(-67.479, -24.056)
                ), 4326)::geography,
                'test')
        RETURNING id
        """
    )
    tramo_lejos_id = cursor.fetchone()["id"]

    cursor.execute(
        """
        INSERT INTO volcanes (nombre, geom, capa)
        VALUES ('Volcán de prueba',
                ST_SetSRID(ST_MakePoint(-66.479, -24.056), 4326)::geography,
                'test')
        RETURNING id
        """
    )
    volcan_id = cursor.fetchone()["id"]

    cursor.execute(SQL_TRAMO_VOLCAN, {"radio_m": RADIO_TRAMO_VOLCAN_M})

    cursor.execute(
        "SELECT tramo_id, distancia_m FROM tramo_volcan WHERE volcan_id = %s",
        (volcan_id,),
    )
    filas = cursor.fetchall()
    tramos = {f["tramo_id"] for f in filas}
    assert tramo_lejos_id not in tramos
    assert tramo_cerca_id in tramos
