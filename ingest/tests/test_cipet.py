"""Tests del parser de los KMZ del CIPET (`sources/cipet/kmz.py`).

Puros: sobre las muestras fijas de `sources/cipet/muestras/`, sin red ni base.

Lo que se prueba no es "el parser anda". Se prueba lo que rompería en silencio:

1. **Que el hash sea canónico y no dependa del orden de los `<Placemark>`.**
   Es el bug que hace que el archivo diga "cambió" todos los días —o peor, que
   diga "sin novedad" cuando cambió—, y es exactamente lo que dejó a `rutas_ra`
   68 h "sin novedad" con 25 cortes reales activos.
2. **Que la geometría salga de `<Point><coordinates>` y nunca de
   `x_coord`/`y_coord`.** Los atributos valen 0 en 345 hospitales y 80
   comisarías; si alguien "simplifica" el parser tomándolos, cientos de
   servicios se van al golfo de Guinea y el mapa lo muestra sin quejarse.
3. **Que la categoría salga del `<Schema>` y no del nombre del archivo**, que
   ya llegó sucio (`bomberos(fuente CIPET) (1).kmz`, con el `<Document>`
   interno llamado `bomberos santa fe.kml` y los 1.203 puntos del país).
4. **Que los descartes se cuenten.** Un descarte que sube de golpe es la única
   señal de que el formato cambió.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from sources.cipet.kmz import (
    BBOX_AR,
    KmzDesconocido,
    hash_canonico,
    leer_kmz,
    reparar_encoding,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "cipet" / "muestras"


@pytest.mark.parametrize(
    "archivo,categoria",
    [
        ("hospitales.kml", "hospital"),
        ("comisarias.kml", "comisaria"),
        ("bomberos.kml", "bomberos"),
    ],
)
def test_categoria_sale_del_schema_no_del_nombre(archivo, categoria):
    leida, filas, descartadas = leer_kmz(MUESTRAS / archivo)
    assert leida == categoria
    assert filas
    assert descartadas == 0


def test_todas_las_geometrias_caen_en_el_bbox_argentino():
    lon_min, lat_min, lon_max, lat_max = BBOX_AR
    for archivo in ("hospitales.kml", "comisarias.kml", "bomberos.kml"):
        _, filas, _ = leer_kmz(MUESTRAS / archivo)
        for fila in filas:
            assert lon_min <= fila["lon"] <= lon_max
            assert lat_min <= fila["lat"] <= lat_max


def test_la_geometria_no_sale_de_x_coord_y_coord():
    """El hospital `cartodb_id` 380 tiene atributo -59,7925/-34,1747 y punto
    -59,79969978/-34,17909226: ~800 m de diferencia. Vale el punto."""
    _, filas, _ = leer_kmz(MUESTRAS / "hospitales.kml")
    fila = next(f for f in filas if f["fuente_id"] == "380")
    assert fila["lon"] == pytest.approx(-59.79969978)
    assert fila["lat"] == pytest.approx(-34.17909226)
    # y el atributo crudo se guarda igual, para poder auditar la discrepancia
    assert fila["propiedades"]["x_coord"] == "-59.7925"


def test_el_hash_no_depende_del_orden_de_las_filas():
    _, filas, _ = leer_kmz(MUESTRAS / "comisarias.kml")
    assert hash_canonico(filas) == hash_canonico(list(reversed(filas)))


def test_el_hash_cambia_si_cambia_un_dato():
    _, filas, _ = leer_kmz(MUESTRAS / "comisarias.kml")
    antes = hash_canonico(filas)
    filas[0] = {**filas[0], "telefono": "(011) 0000-0000"}
    assert hash_canonico(filas) != antes


def test_el_hash_cambia_si_se_mueve_un_punto():
    _, filas, _ = leer_kmz(MUESTRAS / "comisarias.kml")
    antes = hash_canonico(filas)
    filas[0] = {**filas[0], "lat": filas[0]["lat"] + 0.001}
    assert hash_canonico(filas) != antes


def test_identidad_estable_dentro_del_archivo():
    for archivo in ("hospitales.kml", "comisarias.kml", "bomberos.kml"):
        _, filas, _ = leer_kmz(MUESTRAS / archivo)
        ids = [f["fuente_id"] for f in filas]
        assert len(ids) == len(set(ids))


def test_placemark_sin_schemadata_se_rescata_con_identidad_sintetica():
    """Los dos bomberos cargados a mano en Google Earth no traen ni
    `cartodb_id`: tienen `<Point>` bueno y todo el contenido en el
    `<description>`. Son servicios reales; se rescatan con `sd:<hash>`."""
    _, filas, _ = leer_kmz(MUESTRAS / "bomberos.kml")
    sinteticos = [f for f in filas if f["fuente_id"].startswith("sd:")]
    assert len(sinteticos) == 1
    fila = sinteticos[0]
    assert fila["nombre"] == "Bomberos Voluntarios de Bernardo de Irigoyen"
    assert fila["telefono"]
    assert fila["propiedades"]["_sin_schemadata"] == "true"


def test_campos_normalizados_de_hospital():
    _, filas, _ = leer_kmz(MUESTRAS / "hospitales.kml")
    fila = next(f for f in filas if f["fuente_id"] == "380")
    assert fila["nombre"] == "HOSPITAL MUNICIPAL DE SAN CARLOS - SALTA"
    assert fila["direccion"] == "Av. San Martin 450"
    assert fila["telefono"] == "(03868) 495038"
    assert fila["camas"] == 27
    assert fila["atencion_24h"] is True
    assert fila["relevado_en"] == date(2022, 7, 2)
    assert fila["actualizado_en"] == date(2022, 7, 4)
    # La provincia declarada se guarda TAL CUAL aunque se contradiga con la
    # localidad ("SALTA" en el nombre, "Buenos Aires" acá): se audita, no se
    # arregla a mano.
    assert fila["provincia_declarada"] == "Buenos Aires"
    assert fila["localidad"] == "Capitan Sarmiento"


def test_atencion_24h_es_none_donde_no_hay_campo():
    """Sólo hospitales traen `modalidad`. Sin el campo no se afirma nada:
    `False` diría que la comisaría NO atiende 24 h, y eso no lo dice nadie."""
    for archivo in ("comisarias.kml", "bomberos.kml"):
        _, filas, _ = leer_kmz(MUESTRAS / archivo)
        assert all(f["atencion_24h"] is None for f in filas)


def test_repara_el_doble_encoding_utf8():
    assert reparar_encoding("GRAL: BÃ¡sicas") == "GRAL: Básicas"
    # Un texto sano no se toca.
    assert reparar_encoding("GRAL: Básicas") == "GRAL: Básicas"
    assert reparar_encoding("") == ""


def test_kmz_de_otra_cosa_no_se_parsea_como_cipet(tmp_path):
    ajeno = tmp_path / "ajeno.kml"
    ajeno.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        '<Schema name="otra_cosa" id="otra_cosa"/></Document></kml>',
        encoding="utf-8",
    )
    with pytest.raises(KmzDesconocido):
        leer_kmz(ajeno)
