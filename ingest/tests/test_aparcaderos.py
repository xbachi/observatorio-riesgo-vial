"""Tests de la fuente `aparcaderos`. Puros: no tocan la red ni la base."""

from __future__ import annotations

import json

from core.runner import DocumentoCrudo
from sources.aparcaderos.fuente import FuenteAparcaderos, provincia_en_texto, ruta_y_km

# --------------------------------------------------------------------------
# parseo de ruta y km del texto de ubicacion
# --------------------------------------------------------------------------


def test_ruta_y_km_de_la_capa_de_mendoza():
    assert ruta_y_km("RN7 - km1151 - Uspallata, Mendoza") == ("RN7", 1151.0)
    assert ruta_y_km("RN7 - km 984 - San Martín, Mendoza") == ("RN7", 984.0)
    assert ruta_y_km("RN7 km955 - Santa Rosa, Mendoza") == ("RN7", 955.0)
    assert ruta_y_km("RN7 - km977- Santa Rosa, Mendoza") == ("RN7", 977.0)


def test_ruta_sin_km_no_inventa_el_km():
    # Regla dura del proyecto: los km salen del texto o no salen.
    assert ruta_y_km("RN7 - Desaguadero, San Luis") == ("RN7", None)


def test_ruta_y_km_de_la_capa_de_neuquen():
    assert ruta_y_km("RN242 (casi R23)") == ("RN242", None)
    assert ruta_y_km("Ruta 22 Km 1267 - Arroyito , Neuquén") == ("RN22", 1267.0)
    assert ruta_y_km("RN22 - Km1399 -  Zapala, Neuquén") == ("RN22", 1399.0)
    assert ruta_y_km("RN40 y R242 - Las Lajas, Neuquén") == ("RN40", None)


def test_texto_sin_ruta_reconocible_no_ensucia_la_columna():
    """`normalizar_ruta` cae a un fallback que devuelve el texto entero: se filtra."""
    ruta, km = ruta_y_km("R40 - Avenida 7 Lagos Y Chos Malal, Villa L. Angostura, Neuquén")
    assert ruta is None
    assert ruta_y_km(None) == (None, None)
    assert ruta_y_km("   ") == (None, None)
    assert ruta_y_km("Laterales entre las playas") == (None, None)


def test_provincia_sale_del_texto_y_no_de_la_capa():
    # La capa se llama "Mendoza" pero esta playa esta en San Luis.
    assert provincia_en_texto("RN7 - Desaguadero, San Luis", "Mendoza") == "San Luis"
    assert provincia_en_texto("RN7 - km1151 - Uspallata, Mendoza", "Mendoza") == "Mendoza"
    assert provincia_en_texto(None, "Neuquén") == "Neuquén"


# --------------------------------------------------------------------------
# armado de filas
# --------------------------------------------------------------------------

MENDOZA = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature",
         "properties": {"fid": 4, "codigo": 6, "nombre": "YPF Eloy Guerrero",
                        "layer": "RN7 - km986 - San Martín, Mendoza",
                        "capacidad": 250, "aparcados": 250, "libre": 95,
                        "actualizado": 1750014000000},
         "geometry": {"type": "Point", "coordinates": [-68.32, -33.12]}},
        {"type": "Feature",
         "properties": {"fid": 3, "nombre": "Desaguadero", "layer": None,
                        "capacidad": 600, "aparcados": 0, "libre": 600,
                        "actualizado": 1712577600000},
         "geometry": {"type": "Point", "coordinates": [-68.97, -33.08]}},
    ],
}

NEUQUEN = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature",
         "properties": {"fid": 1, "nombre": "Paso Pino Hachado",
                        "ubicación": "RN242 (casi R23)", "layer": "Ret",
                        "capacidad": 0, "aparcados": 0, "libre": 0,
                        "actualizado": None, "last_edited_date": 1717079110985},
         "geometry": {"type": "Point", "coordinates": [-70.83, -38.66]}},
    ],
}


def _fila(datos, capa, campo, provincia):
    feature = datos["features"][0]
    return FuenteAparcaderos._fila(feature, capa, campo, provincia)


def test_fila_de_mendoza():
    fila = _fila(MENDOZA, "mendoza", "layer", "Mendoza")
    assert fila["id_externo"] == "4"
    assert fila["ruta"] == "RN7" and fila["km"] == 986.0
    assert fila["capacidad"] == 250 and fila["aparcados"] == 250
    # `libre` se guarda tal cual aunque no cierre con capacidad - aparcados.
    assert fila["libre"] == 95
    assert fila["actualizado"] is not None
    assert fila["wkt"] == "POINT(-68.32 -33.12)"


def test_neuquen_usa_el_campo_ubicacion_no_layer():
    """En esa capa `layer` guarda el nombre del shapefile, no la ubicacion."""
    fila = _fila(NEUQUEN, "neuquen", "ubicación", "Neuquén")
    assert fila["ubicacion_texto"] == "RN242 (casi R23)"
    assert fila["ruta"] == "RN242"


def test_neuquen_cae_a_last_edited_date_cuando_no_hay_actualizado():
    fila = _fila(NEUQUEN, "neuquen", "ubicación", "Neuquén")
    assert fila["actualizado"] is not None
    assert fila["actualizado"].year == 2024


def test_sin_texto_de_ubicacion_no_hay_ruta_pero_si_fila():
    fila = FuenteAparcaderos._fila(MENDOZA["features"][1], "mendoza", "layer", "Mendoza")
    assert fila["nombre"] == "Desaguadero"
    assert fila["ruta"] is None and fila["km"] is None
    assert fila["provincia"] == "Mendoza"


def test_un_aparcadero_no_es_un_evento():
    """La fuente no produce observaciones: escribe en su tabla propia."""
    doc = DocumentoCrudo(url="x", contenido_texto=json.dumps(MENDOZA))
    assert FuenteAparcaderos().extraer(doc) == []


def test_dry_run_no_escribe_y_cuenta_lo_que_encontro(capsys):
    doc = DocumentoCrudo(
        url="x",
        contenido_texto=json.dumps(MENDOZA),
        metadatos={"capa": "mendoza", "campo_ubicacion": "layer",
                   "provincia_defecto": "Mendoza"},
    )
    resumen = FuenteAparcaderos().persistir_extra(None, doc)
    assert resumen == {"encontrados": 2, "nuevos": 0, "repetidos": 0}
    assert "Eloy Guerrero" in capsys.readouterr().out
