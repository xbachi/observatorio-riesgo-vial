"""Tests del parser de la AGVP. Afirman sobre CÓDIGO: las features son fijas."""

from datetime import datetime
from zoneinfo import ZoneInfo

from core.modelos import Severidad, TipoEvento
from sources.provincias.santa_cruz.fuente import (
    FuenteVialidadSantaCruz,
    clave_estado,
    observaciones_del_texto,
    ruta_del_nombre,
    tipo_y_severidad,
    wkt_de_linestring,
)

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
GEOM = {"type": "LineString", "coordinates": [[-69.0, -50.2], [-69.1, -50.3]]}


def _feature(**props):
    base = {
        "id": 1, "nombre": "Emp. RN N°3 - Lobería", "estado": "Intransitable",
        "km": "64.00", "ruta_nombre": "Prov.Nº63", "distrito_nombre": "Rio Gallegos",
        "observacion_descripcion": "Acumulación de nieve", "observaciones_multiples": [],
    }
    base.update(props)
    return {"type": "Feature", "geometry": GEOM, "properties": base}


def test_sin_datos_no_produce_observacion():
    # 25 de 167 tramos estaban así el 2026-08-21: tratarlos como transitables
    # habría afirmado que estaban bien tramos que nadie miró.
    assert clave_estado("Sin Datos") is None
    assert FuenteVialidadSantaCruz._observacion(_feature(estado="Sin Datos"), {}) is None


def test_estado_fuera_del_catalogo_no_produce_observacion():
    assert clave_estado("Cortada por asamblea") is None


def test_transitable_sin_novedad_no_produce_observacion():
    assert FuenteVialidadSantaCruz._observacion(_feature(estado="Transitable"), {}) is None


def test_estados_con_tilde_y_sin_tilde_son_el_mismo():
    assert clave_estado("Transitable con Precaución") == "TCP"
    assert clave_estado("transitable con precaucion") == "TCP"


def test_ruta_sale_del_prefijo_del_nombre():
    assert ruta_del_nombre("Nac.Nº3") == ("RN3", "nacional")
    assert ruta_del_nombre("Prov.Nº101") == ("RP101", "provincial")
    assert ruta_del_nombre("Acc. Cuevas") == (None, None)


def test_intransitable_es_corte_total_diga_lo_que_diga_la_causa():
    """El ESTADO manda sobre la causa, igual que en `vialidad_cordoba`.

    No es cosmética: el motor fuerza CRITICAL sin pasar por el modelo cuando una
    AUTORIDAD VIAL declara un tipo de `cierre_confirmado.tipos_cierre_vial`, que
    es `[corte_total]`. Tipar por la causa hacía que un "Intransitable /
    Acumulación de nieve" de la AGVP saliera `nieve_hielo` y NO forzara el
    cierre: la autoridad decía que no se puede pasar y el sistema lo trataba
    como una amenaza más a discutir con una probabilidad.
    """
    assert tipo_y_severidad("I", "Acumulación de nieve") == (
        TipoEvento.CORTE_TOTAL, Severidad.ALTA)
    assert tipo_y_severidad("I", "") == (TipoEvento.CORTE_TOTAL, Severidad.ALTA)
    assert tipo_y_severidad("CT", "Animales sueltos") == (
        TipoEvento.CORTE_TOTAL, Severidad.ALTA)


def test_en_los_estados_de_precaucion_la_causa_SI_elige_el_tipo():
    # Ahí la causa es lo único que distingue, y no hay cierre que forzar.
    assert tipo_y_severidad("TCP", "Acumulación de nieve") == (
        TipoEvento.NIEVE_HIELO, Severidad.BAJA)
    assert tipo_y_severidad("TEP", "Calzada con barro") == (
        TipoEvento.AGUA_SOBRE_CALZADA, Severidad.MEDIA)


def test_no_se_inventan_kilometros_desde_la_longitud():
    obs = FuenteVialidadSantaCruz._observacion(_feature(km="103.00"), {})
    assert obs.km_desde is None and obs.km_hasta is None


def test_la_observacion_lleva_la_traza_del_tramo():
    obs = FuenteVialidadSantaCruz._observacion(_feature(), {})
    assert obs.geom_wkt == "LINESTRING(-69.0 -50.2, -69.1 -50.3)"


def test_geometria_inservible_no_se_convierte_en_punto():
    for geom in (None, {"type": "Point", "coordinates": [-69.0, -50.2]},
                 {"type": "LineString", "coordinates": [[-69.0, -50.2]]}):
        assert wkt_de_linestring(geom) is None


def test_sin_observaciones_es_relleno_del_formulario_no_informacion():
    props = {"observacion_descripcion": "Calzada con barro",
             "observaciones_multiples": [{"id": 29, "descripcion": "Sin observaciones"}]}
    assert observaciones_del_texto(props) == "Calzada con barro"


def test_el_sello_es_el_del_parte_del_distrito_del_tramo():
    sellos = FuenteVialidadSantaCruz._sellos_por_distrito(
        [{"distrito_nombre": "Rio Gallegos", "fecha": "2026-08-21 08:53:00"},
         {"distrito_nombre": "Las Heras", "fecha": "2026-08-21 07:50:00"}]
    )
    obs = FuenteVialidadSantaCruz._observacion(_feature(distrito_nombre="Las Heras"), sellos)
    assert obs.publicado_en == datetime(2026, 8, 21, 7, 50, tzinfo=TZ)


def test_distrito_sin_parte_legible_sale_sin_publicado_en():
    sellos = FuenteVialidadSantaCruz._sellos_por_distrito(
        [{"distrito_nombre": "Rio Gallegos", "fecha": "ayer a la tarde"}]
    )
    assert sellos == {}
    assert FuenteVialidadSantaCruz._observacion(_feature(), sellos).publicado_en is None
