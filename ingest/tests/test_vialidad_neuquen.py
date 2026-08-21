"""Tests del parser de Neuquén. Afirman sobre CÓDIGO, no sobre los datos del día:
las filas de ejemplo son fijas y no dependen de lo que el sitio publique hoy.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from core.modelos import Severidad, TipoEvento
from sources.provincias.neuquen.fuente import (
    SIN_INFORMACION,
    FuenteVialidadNeuquen,
    _fila,
    ruta_del_codigo,
    timestamp_del_parte,
    tipo_y_severidad,
)

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
SELLO = datetime(2026, 8, 21, 9, 30, tzinfo=TZ)


def test_timestamp_del_encabezado():
    texto = "Estado de Rutas\nInformación Actualizada a las 09:30hs. del 21/08/2026\n1/9"
    assert timestamp_del_parte(texto) == SELLO


def test_sin_encabezado_no_inventa_fecha():
    assert timestamp_del_parte("Estado de Rutas de la Provincia del Neuquén") is None


def test_codigo_a_ruta_saca_ceros_a_la_izquierda():
    assert ruta_del_codigo("P002") == ("RP2", "provincial")
    assert ruta_del_codigo("N242") == ("RN242", "nacional")
    assert ruta_del_codigo("Ruta") == (None, None)


def test_intransitable_es_alta_aunque_el_texto_no_explique():
    tipo, sev = tipo_y_severidad("I", "")
    assert (tipo, sev) == (TipoEvento.CORTE_TOTAL, Severidad.ALTA)


def test_el_texto_no_convierte_una_precaucion_en_corte():
    # `TCP` con nieve es nieve_hielo de severidad MEDIA: el estado lo fija el
    # código de la fuente, no la palabra "nieve" del texto libre.
    tipo, sev = tipo_y_severidad("TCP", "Acumulacion de nieve y hielo.")
    assert (tipo, sev) == (TipoEvento.NIEVE_HIELO, Severidad.MEDIA)
    # Y el mismo texto con código `I` sí es alta.
    assert tipo_y_severidad("I", "Acumulacion de nieve y hielo.")[1] is Severidad.ALTA


def test_sin_informacion_no_produce_observacion():
    for codigo in SIN_INFORMACION:
        fila = {
            "codigo_ruta": "P013", "ruta": "RP13", "jurisdiccion": "provincial",
            "tramo": "Primeros Pinos - Litrán", "transitabilidad": codigo,
            "seccion_afectada": "", "observaciones": "", "es_paso": False,
        }
        assert FuenteVialidadNeuquen._observacion(fila, SELLO) is None


def test_transitable_sin_novedad_no_produce_observacion():
    fila = {
        "codigo_ruta": "P013", "ruta": "RP13", "jurisdiccion": "provincial",
        "tramo": "Zapala - Primeros Pinos", "transitabilidad": "T",
        "seccion_afectada": "", "observaciones": "", "es_paso": False,
    }
    assert FuenteVialidadNeuquen._observacion(fila, SELLO) is None


def test_un_paso_no_afirma_ruta():
    # `N013` es Paso Icalma y `RN13` no existe: la columna de la tabla de pasos
    # se titula "Descripción", no "Ruta". Ver el comentario largo en la fuente.
    fila = {
        "codigo_ruta": "N013", "ruta": "RN13", "jurisdiccion": "nacional",
        "tramo": "Paso Icalma", "transitabilidad": "TCP",
        "seccion_afectada": "", "observaciones": "Sectores con hielo.", "es_paso": True,
    }
    obs = FuenteVialidadNeuquen._observacion(fila, SELLO)
    assert obs.ruta is None and obs.jurisdiccion is None
    assert obs.tipo is TipoEvento.FRONTERA_DEMORA
    assert obs.localidad == "Paso Icalma"


def test_un_paso_intransitable_es_frontera_cerrada():
    fila = {
        "codigo_ruta": "N242", "ruta": "RN242", "jurisdiccion": "nacional",
        "tramo": "Paso Pino Hachado", "transitabilidad": "I",
        "seccion_afectada": "No transitar", "observaciones": "Nieve.", "es_paso": True,
    }
    assert FuenteVialidadNeuquen._observacion(fila, SELLO).tipo is TipoEvento.FRONTERA_CERRADA


def test_no_se_inventan_kilometros_desde_la_longitud_del_tramo():
    # La columna Long.(Km) es el LARGO, no la progresiva.
    fila = _fila(["P002", "Chos Malal - Tricao Malal", "49", "No Pav", "TCP", "", "Barro."], False)
    obs = FuenteVialidadNeuquen._observacion(fila, SELLO)
    assert obs.km_desde is None and obs.km_hasta is None


def test_sin_sello_la_observacion_sale_sin_publicado_en():
    fila = _fila(["P013", "Primeros Pinos - Litrán", "55", "No Pav", "I", "No transitar", "Nieve."], False)
    obs = FuenteVialidadNeuquen._observacion(fila, None)
    assert obs.publicado_en is None


def test_intransitable_es_corte_total_diga_lo_que_diga_la_causa():
    """El ESTADO manda sobre la causa, igual que en `vialidad_cordoba`.

    El motor fuerza CRITICAL cuando una AUTORIDAD VIAL declara `corte_total`
    (`cierre_confirmado.tipos_cierre_vial`). Tipar por la causa hacía que un
    "I — Acumulacion de nieve y hielo" de la DPV saliera `nieve_hielo` y **no
    forzara el cierre**. Medido el 2026-08-21: las tres rutas intransitables de
    Neuquén no forzaban CRITICAL.
    """
    assert tipo_y_severidad("I", "Acumulacion de nieve y hielo.") == (
        TipoEvento.CORTE_TOTAL, Severidad.ALTA)
    assert tipo_y_severidad("I", "Crecida del arroyo") == (
        TipoEvento.CORTE_TOTAL, Severidad.ALTA)
    assert tipo_y_severidad("I", "") == (TipoEvento.CORTE_TOTAL, Severidad.ALTA)


def test_en_precaucion_la_causa_SI_elige_el_tipo():
    assert tipo_y_severidad("TCP", "Acumulacion de nieve")[0] is TipoEvento.NIEVE_HIELO
    assert tipo_y_severidad("TCP", "Equipos operando")[0] is TipoEvento.OBRA
