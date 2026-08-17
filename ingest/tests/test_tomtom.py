"""Tests del mapeo de TomTom, en particular `probabilityOfOccurrence`.

Puros: no tocan la red ni la base. El incidente de ejemplo es el que esta en
`raw_documents` detras de la observacion 1141 (RN9, Campana -> Zarate).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from core.confianza import calcular_confianza, config_por_defecto
from core.runner import DocumentoCrudo
from sources.tomtom.fuente import FuenteTomTom
from sources.tomtom.mapeo import mapear_probabilidad_ocurrencia

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


def _incidente(**props) -> dict:
    base = {
        "id": "3c9f0e55-1a24-4f8b-a0d6-77b1c4e93d02",
        "iconCategory": 8,
        "magnitudeOfDelay": 4,
        "events": [
            {"description": "Ruta cerrada por anegamiento de la calzada",
             "code": 401, "iconCategory": 8}
        ],
        "startTime": "2026-08-15T05:15:00Z",
        "endTime": None,
        "from": "Campana",
        "to": "Zárate",
        "roadNumbers": ["RN9"],
        "lastReportTime": "2026-08-15T11:50:00Z",
    }
    base.update(props)
    return {"type": "Feature", "properties": base, "geometry": None}


def _observacion(**props):
    doc = DocumentoCrudo(contenido_texto=json.dumps({"incidents": [_incidente(**props)]}))
    return FuenteTomTom().extraer(doc)[0]


def _confianza_del_evento(obs) -> float:
    """Confianza de un evento sostenido solo por esta observacion de TomTom.

    La probabilidad de ocurrencia sale de su columna propia
    (`observations.probabilidad_ocurrencia`, migracion 029). Lo que el test
    verifica no cambia: que un campo ausente no se convierta en un descuento.
    """
    return calcular_confianza(
        ["tomtom"], AHORA, AHORA, False, config_por_defecto(),
        probabilidad_ocurrencia=obs.probabilidad_ocurrencia,
    )


# --------------------------------------------------------------------------
# probabilityOfOccurrence -> probabilidad de ocurrencia
# --------------------------------------------------------------------------


def test_probabilidad_ausente_es_null_y_no_un_valor_del_medio():
    """Ausencia de dato no es probabilidad media (regla de CLAUDE.md).

    Devolvia 0.6 fijo, que entra como FACTOR en la confianza del evento: un
    corte que TomTom nunca puso en duda perdia el 40% de su confianza.
    """
    assert mapear_probabilidad_ocurrencia(None) is None
    assert mapear_probabilidad_ocurrencia("") is None
    assert mapear_probabilidad_ocurrencia("   ") is None


def test_probabilidad_desconocida_tampoco_se_completa():
    """Vocabulario nuevo de la API: se registra, no se aproxima."""
    assert mapear_probabilidad_ocurrencia("muy_posible") is None


def test_el_vocabulario_conocido_se_mapea_igual_que_siempre():
    assert mapear_probabilidad_ocurrencia("certain") == 1.0
    assert mapear_probabilidad_ocurrencia("probable") == 0.8
    assert mapear_probabilidad_ocurrencia("risk_of") == 0.6
    assert mapear_probabilidad_ocurrencia("IMPROBABLE") == 0.4


def test_sin_probabilidad_la_confianza_del_evento_queda_en_la_base():
    """La prueba que importa: el efecto aguas abajo.

    Con el 0.6 inventado, un incidente sin `probabilityOfOccurrence` terminaba
    en 0.60 * 0.6 = 0.36. Sin el, la multiplicacion no se aplica y el evento se
    queda en la base de la fuente (0.60).
    """
    sin_prob = _observacion()
    assert sin_prob.probabilidad_ocurrencia is None
    assert _confianza_del_evento(sin_prob) == 0.60


def test_con_probabilidad_declarada_la_confianza_si_se_multiplica():
    """El caso real de la obs 1141: TomTom SI dijo `risk_of`.

    Aca el 0.36 es el resultado correcto de la regla, no un efecto del bug: se
    verifica para que el arreglo no se lleve puesta la multiplicacion legitima.
    """
    con_prob = _observacion(probabilityOfOccurrence="risk_of")
    assert con_prob.probabilidad_ocurrencia == 0.6
    assert _confianza_del_evento(con_prob) == 0.36

    certera = _observacion(probabilityOfOccurrence="certain")
    assert _confianza_del_evento(certera) == 0.60


def test_la_probabilidad_no_viaja_mas_en_confianza_extraccion():
    """El ultimo eslabon: cada magnitud en su columna (migracion 029).

    TomTom escribia `probabilityOfOccurrence` en `confianza_extraccion`, que en
    las fuentes con LLM significa otra cosa (que tan seguro esta el extractor de
    haber leido bien). Con el parche puesto, `probabilidad_ocurrencia` quedaba
    NULL y el factor multiplicativo del evento no se aplicaba nunca.

    `confianza_extraccion` vale 1.0 y no depende del incidente: TomTom es una
    API estructurada, no hay lectura de texto libre que pueda salir mal.
    """
    for props in ({}, {"probabilityOfOccurrence": "risk_of"},
                  {"probabilityOfOccurrence": "certain"}):
        obs = _observacion(**props)
        assert obs.confianza_extraccion == 1.0, props
    assert _observacion(probabilityOfOccurrence="probable").probabilidad_ocurrencia == 0.8


def test_la_url_base_sigue_siendo_https_a_api_tomtom_sin_credenciales():
    """Salvaguarda de REGRESIÓN de código, no de configuración.

    `URL_BASE` no es configurable por `.env` en este proyecto: es una constante.
    Por eso no se comprueba en `core/config_guard.py` —un guard de arranque
    existe para atajar configuración mala, que cambia de un despliegue a otro, y
    ponerla ahí obligaba a que `core/db.py` arrastrara módulos de `sources/` en
    cada arranque— y se comprueba acá.

    Qué atrapa: que alguien la cambie al pegar un ejemplo de la documentación con
    `http`, con la key embebida como userinfo, o con una query pegada atrás. Sin
    esto, lo primero se descubre cuando la key viaja en claro y lo segundo cuando
    TomTom contesta 403.
    """
    from urllib.parse import urlparse

    from sources.tomtom.cliente import URL_BASE

    partes = urlparse(URL_BASE)
    assert partes.scheme == "https", "la key no puede viajar en claro"
    assert partes.hostname == "api.tomtom.com"
    assert partes.username is None and partes.password is None, (
        "la key va por parámetro, nunca embebida en la URL"
    )
    assert not partes.query and not partes.fragment, (
        "el cliente arma la query; una pegada acá se duplicaría"
    )
