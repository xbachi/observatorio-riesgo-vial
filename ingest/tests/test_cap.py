"""CAP 1.2 de SALIDA (`core.cap.serializar_alerta_cap`).

Lo que se verifica acá no es "que el XML se arme": es que las tres cosas que un
receptor usa para DECIDIR no se puedan romper en silencio.

  * `msgType`/`references` — sin eso, tres avisos del mismo temporal llegan como
    tres alertas distintas y ninguna cancela a la anterior;
  * `certainty` — `Observed` significa que alguien lo vio, no que el modelo
    tiene mucha confianza. Confundirlos convierte una inferencia en un hecho;
  * el polígono — CAP publica **lat,lon** y todo lo demás del proyecto es
    lon,lat. Un par sin invertir cae en el océano Índico sin dar ningún error.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import pytest

from core.cap import (
    NS_CAP_1_2,
    certainty_cap,
    msg_type_cap,
    poligono_cap_a_geojson,
    serializar_alerta_cap,
)

AHORA = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
NS = {"c": NS_CAP_1_2}


def cuerpo(**extra) -> dict:
    base = {
        "titulo": "RN9 km 285–290: CRITICAL",
        "estado": "CRITICAL",
        "estado_previo": None,
        "motivo": "primera_vez",
        "ventana_horas": 24,
        "desde": AHORA,
        "hasta": AHORA + timedelta(hours=24),
        "expira_en": AHORA + timedelta(hours=24),
        "ruta": "RN9",
        "km_desde": 285.0,
        "km_hasta": 290.0,
        "provincias": ["Santa Fe"],
        "tramos": 1,
        "tramo_lider": 11,
        "fenomenos": ["nieve"],
        "roles": ["pronostico"],
        "corroborada": False,
        "probabilidad_max": 0.82,
        "riesgo_max": None,
        "cierre_confirmado_por_autoridad": False,
        "senales": [],
        "verificacion_humana": [],
        "version_reglas": "v4",
        "emitida_en": AHORA,
        "leyenda": "Una ausencia de alerta no autoriza el despacho.",
    }
    base.update(extra)
    return base


def serializar(**kwargs) -> ET.Element:
    xml = serializar_alerta_cap(
        kwargs.pop("cuerpo", cuerpo()),
        sender=kwargs.pop("sender", "observatorio@interno"),
        identifier=kwargs.pop("identifier", "observatorio:1"),
        **kwargs,
    )
    return ET.fromstring(xml)


# ---------------------------------------------------------------------------
# Lo que CAP exige
# ---------------------------------------------------------------------------


def test_los_obligatorios_de_cap_12_estan_todos():
    raiz = serializar()
    assert raiz.tag == f"{{{NS_CAP_1_2}}}alert"
    for etiqueta in ("identifier", "sender", "sent", "status", "msgType", "scope"):
        assert raiz.find(f"c:{etiqueta}", NS) is not None, etiqueta
    info = raiz.find("c:info", NS)
    for etiqueta in ("category", "event", "urgency", "severity", "certainty"):
        assert info.find(f"c:{etiqueta}", NS) is not None, etiqueta


def test_el_orden_de_los_hijos_es_el_del_esquema():
    """El XSD de CAP usa `sequence`: los mismos elementos en otro orden NO
    validan, y el error no aparece hasta que alguien intenta consumirlo."""
    raiz = serializar()
    nombres = [h.tag.split("}")[-1] for h in raiz]
    assert nombres == ["identifier", "sender", "sent", "status", "msgType", "scope", "info"]


def test_el_scope_es_privado_siempre():
    """Un observatorio interno no emite avisos destinados a difusión general."""
    assert serializar().find("c:scope", NS).text == "Private"


def test_el_dry_run_no_emite_un_cap_actual():
    raiz = serializar(prueba=True)
    assert raiz.find("c:status", NS).text == "Test"
    assert serializar().find("c:status", NS).text == "Actual"


def test_expires_es_posterior_a_sent():
    raiz = serializar()
    sent = datetime.fromisoformat(raiz.find("c:sent", NS).text)
    expires = datetime.fromisoformat(raiz.find("c:info/c:expires", NS).text)
    assert expires > sent


def test_la_fecha_de_postgres_se_normaliza_a_xs_datetime():
    """El cuerpo que llega de `alertas.cuerpo` (jsonb) trae texto, y Postgres lo
    serializa con ESPACIO en vez de `T`. Eso no es `xs:dateTime` y el XSD de
    OASIS lo rechaza: medido contra el esquema con una alerta real."""
    c = cuerpo(
        emitida_en="2026-08-20 16:12:12.921442+00:00",
        desde="2026-08-20 13:09:12.947104-03:00",
        expira_en="2026-08-22 01:09:12.947104-03:00",
    )
    raiz = serializar(cuerpo=c)
    assert raiz.find("c:sent", NS).text == "2026-08-20T16:12:12+00:00"
    assert raiz.find("c:info/c:onset", NS).text == "2026-08-20T13:09:12-03:00"


def test_un_texto_que_no_es_fecha_revienta_en_vez_de_pasar_de_largo():
    with pytest.raises(ValueError):
        serializar(cuerpo=cuerpo(emitida_en="ayer a la tarde"))


def test_una_fecha_sin_zona_no_se_serializa():
    """CAP exige offset. Serializar un `sent` naive sería publicar una hora que
    el receptor interpreta en SU zona: 3 h de diferencia sin ningún error."""
    with pytest.raises(ValueError):
        serializar_alerta_cap(
            cuerpo(emitida_en=datetime(2026, 8, 20, 12, 0)),
            sender="x",
            identifier="observatorio:1",
        )


# ---------------------------------------------------------------------------
# msgType: la conversación con el receptor
# ---------------------------------------------------------------------------


def test_sin_estado_previo_es_alert():
    assert msg_type_cap(cuerpo(estado_previo=None)) == "Alert"
    assert msg_type_cap(cuerpo(estado_previo="NONE")) == "Alert"


def test_un_ascenso_es_update():
    assert msg_type_cap(cuerpo(estado="CRITICAL", estado_previo="WATCH")) == "Update"


def test_una_baja_es_cancel():
    """`Cancel` significa "lo que te dije antes ya no vale". Es el único que el
    receptor usa para DEJAR de actuar."""
    assert msg_type_cap(cuerpo(estado="INFO", estado_previo="CRITICAL")) == "Cancel"
    assert msg_type_cap(cuerpo(estado="WATCH", estado_previo="WARNING")) == "Cancel"


def test_la_referencia_va_solo_si_la_hay():
    ref = "observatorio@interno,observatorio:7,2026-08-20T06:00:00+00:00"
    assert serializar(referencia=ref).find("c:references", NS).text == ref
    assert serializar().find("c:references", NS) is None


# ---------------------------------------------------------------------------
# certainty: una probabilidad alta NO es una observación
# ---------------------------------------------------------------------------


def test_solo_un_cierre_confirmado_da_observed():
    assert certainty_cap(cuerpo(cierre_confirmado_por_autoridad=True)) == "Observed"
    # 0,95 del modelo sigue siendo una inferencia.
    assert certainty_cap(cuerpo(probabilidad_max=0.95)) == "Likely"


def test_probabilidad_ausente_es_unknown_y_no_unlikely():
    """`NULL` no es 0: nadie la informó. Mapearla a `Unlikely` sería afirmar
    que el hecho es improbable cuando lo que pasa es que no se sabe."""
    assert certainty_cap(cuerpo(probabilidad_max=None)) == "Unknown"


def test_los_tramos_de_certainty():
    assert certainty_cap(cuerpo(probabilidad_max=0.7)) == "Likely"
    assert certainty_cap(cuerpo(probabilidad_max=0.4)) == "Possible"
    assert certainty_cap(cuerpo(probabilidad_max=0.39)) == "Unlikely"


# ---------------------------------------------------------------------------
# El área
# ---------------------------------------------------------------------------


def test_el_poligono_sale_en_latlon_y_cerrado():
    """Entra lon,lat (GeoJSON/PostGIS) y sale lat,lon (CAP). El anillo se cierra
    solo: CAP lo exige y un anillo abierto no da error, da un área distinta."""
    abierto = [(-60.0, -33.0), (-60.1, -33.0), (-60.1, -33.1)]
    texto = serializar(poligono=abierto).find("c:info/c:area/c:polygon", NS).text
    pares = [p.split(",") for p in texto.split()]
    assert pares[0] == pares[-1], "el anillo tiene que cerrar"
    assert len(pares) == 4
    # Primera coordenada = latitud, o sea el -33, no el -60.
    assert float(pares[0][0]) == pytest.approx(-33.0)
    assert float(pares[0][1]) == pytest.approx(-60.0)


def test_el_poligono_vuelve_igual_por_el_parser_de_entrada():
    """Ida y vuelta contra `poligono_cap_a_geojson`, que es quien lee CAP ajeno.
    Si el par estuviera al revés, este test es el único que lo nota."""
    original = [(-60.0, -33.0), (-60.1, -33.0), (-60.1, -33.1)]
    texto = serializar(poligono=original).find("c:info/c:area/c:polygon", NS).text
    geo = poligono_cap_a_geojson(texto)
    assert geo["coordinates"][0][:3] == [list(p) for p in original]


def test_un_poligono_de_menos_de_tres_puntos_no_se_emite():
    """Fail-closed, igual que el parser: dos puntos no son un área."""
    raiz = serializar(poligono=[(-60.0, -33.0), (-60.1, -33.0)])
    assert raiz.find("c:info/c:area/c:polygon", NS) is None
    # El `areaDesc` sigue estando: el aviso no se queda sin ubicación textual.
    assert raiz.find("c:info/c:area/c:areaDesc", NS).text == "RN9 km 285–290"


def test_el_geocode_nombra_los_tramos():
    raiz = serializar(tramo_ids=[11, 12])
    codigos = raiz.findall("c:info/c:area/c:geocode", NS)
    assert [g.find("c:valueName", NS).text for g in codigos] == ["tramo_id", "tramo_id"]
    assert [g.find("c:value", NS).text for g in codigos] == ["11", "12"]


# ---------------------------------------------------------------------------
# Lo nuestro va como `parameter`, no disfrazado de campo del estándar
# ---------------------------------------------------------------------------


def test_la_leyenda_viaja_en_el_cap():
    """El que recibe esto por un canal automático es justamente el que no tiene
    el dashboard delante."""
    valores = {
        p.find("c:valueName", NS).text: p.find("c:value", NS).text
        for p in serializar().findall("c:info/c:parameter", NS)
    }
    assert valores["leyenda"] == "Una ausencia de alerta no autoriza el despacho."
    assert valores["version_reglas"] == "v4"
    assert valores["corroborada"] == "false"


def test_la_firma_humana_viaja_como_parametro():
    c = cuerpo(
        verificacion_humana=[
            {
                "verificado_por": "dashboard",
                "consecuencia": "corte_total",
                "verificado_en": AHORA - timedelta(hours=2),
            }
        ]
    )
    valores = [
        p.find("c:value", NS).text
        for p in serializar(cuerpo=c).findall("c:info/c:parameter", NS)
        if p.find("c:valueName", NS).text == "verificado_por"
    ]
    assert len(valores) == 1
    assert "dashboard" in valores[0] and "corte_total" in valores[0]


def test_un_fenomeno_desconocido_no_se_adivina_como_met():
    raiz = serializar(cuerpo=cuerpo(fenomenos=["algo_que_no_existe"]))
    assert raiz.find("c:info/c:category", NS).text == "Other"


def test_sin_fenomenos_la_categoria_sigue_siendo_del_transito():
    """CAP exige al menos una `category`, y el aviso sigue siendo sobre la
    calzada aunque el grupo no nombre ningún fenómeno (`cierre_confirmado`)."""
    raiz = serializar(cuerpo=cuerpo(fenomenos=[]))
    assert raiz.find("c:info/c:category", NS).text == "Transport"
