"""Tests de la fuente `smn_cap` (feeds CAP públicos del SMN, sin token).

Todos puros: fixtures capturadas en `sources/smn_cap/muestras/`, ninguno pega
a la red ni a la base (a diferencia de `test_smn_acp.py`, esta fuente no
tiene identidad ni cierre que dependan de SQL, así que no hace falta el
fixture `cursor`).

Lo que se prueba es lo que rompería **en silencio**:

1. **Que el `identifier` de CAP no se use como identidad.** Medido contra los
   58 CAP reales del feed grande: comparte sólo 3 valores de `identifier`
   entre 58 documentos con polígonos y regiones distintas. Usarlo fusionaría
   avisos geográficamente distintos en un evento (`id_externo` tiene que ser
   la URL, no el `identifier`).
2. **Que el centinela "sin avisos" de los feeds de corto plazo no se trate
   como un CAP real** (`es_enlace_cap`), y que un aviso real sí se reconozca.
3. **El fail-closed del polígono**: menos de 3 puntos o una coordenada fuera
   de rango ⇒ `None`, nunca una geometría inventada (regla de CLAUDE.md).
4. **Que `status≠Actual` y `msgType=Cancel` no generen una `Observacion`.**
5. **Que `severidad` y `naturaleza_ventana` sean mapeos directos de CAP**
   (`severity`, `certainty`) y no default a ciegas — corregido después de ver
   un aviso real con `certainty=Observed`.
6. **Que el `tipo` siga el mismo criterio que `sources/smn`**: lluvia/tormenta
   se conserva aunque el texto afirme un acumulado.
"""

from __future__ import annotations

from datetime import timezone
from pathlib import Path

import pytest

from core.dedup import clave_estable_de_observacion
from core.modelos import NaturalezaVentana, Severidad, TipoEvento
from core.registro import FUENTES
from core.runner import DocumentoCrudo
from sources.smn_cap.fuente import (
    CLAVE,
    FEED_ACP_GEORSS,
    FEEDS,
    AlertaCap,
    FuenteSmnCap,
    corregir_reloj_acp,
    es_documento_acp,
    es_enlace_cap,
    naturaleza_de_certainty,
    parsear_cap,
    parsear_fecha_smn,
    poligono_wkt,
    severidad_de_cap,
    tipo_de_evento_cap,
)

MUESTRAS = Path(__file__).resolve().parents[1] / "sources" / "smn_cap" / "muestras"


def _leer(nombre: str) -> str:
    return (MUESTRAS / nombre).read_text(encoding="utf-8")


def _doc(nombre: str, url: str = "https://ssl.smn.gob.ar/feeds/CAP/x.xml") -> DocumentoCrudo:
    return DocumentoCrudo(url=url, contenido_texto=_leer(nombre), content_type="application/xml")


def _fuente() -> FuenteSmnCap:
    return FuenteSmnCap()


# --------------------------------------------------------------------------
# Registro
# --------------------------------------------------------------------------


def test_la_fuente_esta_registrada():
    assert FUENTES[CLAVE] is FuenteSmnCap


def test_el_georss_se_relevo_pero_no_se_ingiere():
    """Decisión explícita (ver FUENTE.md): el GeoRSS es un espejo del feed
    de corto plazo en CAP, sin `status`/`severity`/`onset`/`expires`, y con
    una fecha que no coincide con la del CAP equivalente (medido: 3 h de
    diferencia sobre el mismo aviso real). No se descarta la evidencia, se
    excluye de `FEEDS` para no escribir un segundo parser por cero cobertura
    nueva."""
    assert FEED_ACP_GEORSS not in FEEDS
    assert len(FEEDS) == 2


# --------------------------------------------------------------------------
# `es_enlace_cap`: centinela vs. aviso real
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url,esperado",
    [
        ("https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_x_1.xml", True),
        ("https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/2026_08_17_1449_cap_es.xml", True),
        ("https://www.smn.gob.ar/rss", False),  # centinela real de rss_acpCAP.xml
        (None, False),
        ("", False),
        ("https://ssl.smn.gob.ar/feeds/CAP/sin_extension", False),
    ],
)
def test_es_enlace_cap(url, esperado):
    assert es_enlace_cap(url) is esperado


# --------------------------------------------------------------------------
# `poligono_wkt`: fail-closed (regla de CLAUDE.md, nunca inferir ubicación)
# --------------------------------------------------------------------------


def test_poligono_wkt_valido_swap_lat_lon_y_cierra_el_anillo():
    wkt = poligono_wkt("-30.0,-60.0 -31.0,-61.0 -30.5,-60.5")
    assert wkt is not None
    assert wkt.startswith("POLYGON((")
    # swap: CAP da "lat,lon", WKT es "lon lat"
    assert "-60.000000 -30.000000" in wkt
    # el anillo se cierra: el primer punto se repite al final
    primero = "-60.000000 -30.000000"
    assert wkt.count(primero) == 2


def test_poligono_wkt_ya_cerrado_no_duplica_el_punto():
    # el CAP real de avisocortoplazo ya trae el anillo cerrado
    texto = "-31.38,-58.75 -30.75,-59.18 -30.52,-58.89 -30.87,-58.18 -31.33,-58.22 -31.38,-58.75"
    wkt = poligono_wkt(texto)
    assert wkt.count("-58.750000 -31.380000") == 2


def test_poligono_wkt_fail_closed_menos_de_tres_puntos():
    """El fail-closed exigido: 2 puntos ⇒ None, no un segmento ni un punto."""
    assert poligono_wkt("-30.0,-60.0 -31.0,-61.0") is None


def test_poligono_wkt_fail_closed_coordenada_fuera_de_rango():
    """El fail-closed exigido: una latitud imposible (>90) ⇒ None, no se
    matchea mal contra `red_vial`."""
    assert poligono_wkt("-30.0,-60.0 -95.0,-61.0 -30.5,-60.5") is None


def test_poligono_wkt_vacio_o_none():
    assert poligono_wkt(None) is None
    assert poligono_wkt("") is None


def test_poligono_wkt_coordenada_no_numerica():
    assert poligono_wkt("abc,def -31.0,-61.0 -30.5,-60.5") is None


# --------------------------------------------------------------------------
# `severidad_de_cap`: escala CAP -> nuestro enum
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valor,esperado",
    [
        ("Extreme", Severidad.CRITICA),
        ("SEVERE", Severidad.ALTA),
        ("Moderate", Severidad.MEDIA),
        ("minor", Severidad.BAJA),
        ("Unknown", None),
        (None, None),
        ("", None),
        ("algo-que-cap-no-define", None),
    ],
)
def test_severidad_de_cap(valor, esperado):
    assert severidad_de_cap(valor) is esperado


# --------------------------------------------------------------------------
# `naturaleza_de_certainty`
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valor,esperado",
    [
        ("Observed", NaturalezaVentana.OBSERVADA),
        ("Likely", NaturalezaVentana.PRONOSTICADA),
        ("Possible", NaturalezaVentana.PRONOSTICADA),
        ("Unlikely", NaturalezaVentana.PRONOSTICADA),
        ("Unknown", NaturalezaVentana.DESCONOCIDA),
        (None, NaturalezaVentana.DESCONOCIDA),
    ],
)
def test_naturaleza_de_certainty(valor, esperado):
    assert naturaleza_de_certainty(valor) == esperado


# --------------------------------------------------------------------------
# `tipo_de_evento_cap` conserva el fenómeno declarado en el campo event.
# --------------------------------------------------------------------------


def test_tipo_viento_cubre_viento_y_viento_zonda():
    assert tipo_de_evento_cap("Viento", None) == TipoEvento.VIENTO_FUERTE
    assert tipo_de_evento_cap("Viento Zonda", None) == TipoEvento.VIENTO_FUERTE


def test_tipo_nevadas():
    assert tipo_de_evento_cap("Nevadas", None) == TipoEvento.NIEVE_HIELO


def test_tipo_tormenta_con_acumulado_sigue_siendo_tormenta():
    assert (
        tipo_de_evento_cap("Tormentas", "precipitación acumulada entre 60 y 80 mm")
        == TipoEvento.TORMENTA
    )


def test_tipo_tormenta_sin_acumulado():
    assert (
        tipo_de_evento_cap("TORMENTAS FUERTES", "TORMENTAS FUERTES CON LLUVIAS INTENSAS")
        == TipoEvento.TORMENTA
    )


def test_lluvia_con_advertencia_de_anegamiento():
    assert tipo_de_evento_cap("Lluvias", "Posibles anegamientos") == TipoEvento.LLUVIA


def test_tipo_niebla_es_visibilidad_reducida():
    assert tipo_de_evento_cap("Niebla intensa", None) == TipoEvento.VISIBILIDAD_REDUCIDA


def test_tipo_sin_evento_es_otro():
    assert tipo_de_evento_cap(None, None) == TipoEvento.OTRO


# --------------------------------------------------------------------------
# `parsear_fecha_smn`: ISO con offset (CAP) y RFC 822 (pubDate del RSS)
# --------------------------------------------------------------------------


def test_parsear_fecha_iso_con_offset():
    fecha = parsear_fecha_smn("2026-08-17T09:09:43-03:00")
    assert fecha is not None
    assert fecha.astimezone(timezone.utc).hour == 12


def test_parsear_fecha_rfc822():
    fecha = parsear_fecha_smn("Mon, 17 Aug 2026 14:45:04 GMT")
    assert fecha is not None
    assert fecha.tzinfo is not None
    assert fecha.hour == 14


def test_parsear_fecha_ilegible_da_none():
    assert parsear_fecha_smn("no-es-una-fecha") is None
    assert parsear_fecha_smn(None) is None
    assert parsear_fecha_smn("") is None


# --------------------------------------------------------------------------
# `parsear_cap` contra los documentos reales
# --------------------------------------------------------------------------


def test_parsear_cap_real_alertas():
    """`cap_tormentas_2026-08-17.xml`: un CAP real del feed grande."""
    alerta = parsear_cap(_leer("cap_tormentas_2026-08-17.xml"))
    assert alerta is not None
    assert alerta.identifier == "urn:oid:2.49.0.1.32.0.2026.08.17.09.09.43"
    assert alerta.status == "Actual"
    assert alerta.msg_type == "Update"
    assert alerta.event == "Tormentas"
    assert alerta.severity == "Moderate"
    assert alerta.certainty == "Likely"
    assert alerta.onset is not None
    assert alerta.expires is not None
    # Verificado en vivo: este campo vino vacío (areaDesc SIN texto).
    assert alerta.area_desc is None
    assert alerta.polygon_wkt is not None
    assert alerta.polygon_wkt.startswith("POLYGON((")


def test_parsear_cap_real_avisocortoplazo_trae_areadesc_y_sin_onset():
    """`cap_acp_avisocortoplazo_2026-08-17.xml`: el aviso real de corto
    plazo, con `areaDesc` CON texto (al revés del feed grande) y sin
    `<onset>` en absoluto."""
    alerta = parsear_cap(_leer("cap_acp_avisocortoplazo_2026-08-17.xml"))
    assert alerta is not None
    assert alerta.status == "Actual"
    assert alerta.msg_type == "Alert"
    assert alerta.event == "TORMENTAS FUERTES"
    assert alerta.severity == "Severe"
    assert alerta.certainty == "Observed"
    assert alerta.onset is None
    assert alerta.expires is not None
    assert alerta.area_desc is not None
    assert "ENTRE RIOS" in alerta.area_desc
    assert alerta.polygon_wkt is not None


def test_parsear_cap_invalido_da_none():
    assert parsear_cap("no es xml") is None
    assert parsear_cap("<algo/>") is None  # sin <info>


def test_parsear_cap_dataclass_es_inmutable():
    alerta = parsear_cap(_leer("cap_tormentas_2026-08-17.xml"))
    with pytest.raises(Exception):
        alerta.event = "otro"  # type: ignore[misc]


# --------------------------------------------------------------------------
# `FuenteSmnCap.extraer`: función pura del documento
# --------------------------------------------------------------------------


def test_extraer_del_cap_real_de_alertas():
    fuente = _fuente()
    obs = fuente.extraer(_doc("cap_tormentas_2026-08-17.xml", url="https://x/CAP_1.xml"))
    assert len(obs) == 1
    o = obs[0]
    assert o.tipo == TipoEvento.TORMENTA  # menciona "precipitación acumulada"
    assert o.severidad == Severidad.MEDIA  # Moderate
    assert o.naturaleza_ventana == NaturalezaVentana.PRONOSTICADA  # certainty=Likely
    assert o.ruta is None and o.km_desde is None and o.provincia is None
    assert o.localidad is None  # areaDesc vacío en este documento
    assert o.ocurrido_hasta is not None  # CAP SÍ publica `expires`
    assert o.id_externo == "https://x/CAP_1.xml"
    assert o.geom_wkt is not None
    assert o.probabilidad_ocurrencia is None


def test_extraer_del_cap_real_de_avisocortoplazo():
    fuente = _fuente()
    obs = fuente.extraer(_doc("cap_acp_avisocortoplazo_2026-08-17.xml", url="https://x/acp.xml"))
    assert len(obs) == 1
    o = obs[0]
    assert o.tipo == TipoEvento.TORMENTA  # "TORMENTAS FUERTES CON LLUVIAS INTENSAS", sin cifra
    assert o.severidad == Severidad.ALTA  # Severe
    assert o.naturaleza_ventana == NaturalezaVentana.OBSERVADA  # certainty=Observed
    assert o.localidad is not None and "ENTRE RIOS" in o.localidad
    assert o.ocurrido_desde is not None  # cae al `sent` porque no hay `onset`


def test_status_no_actual_no_genera_observacion():
    xml = _leer("cap_tormentas_2026-08-17.xml").replace(">Actual<", ">Test<")
    fuente = _fuente()
    assert fuente.extraer(DocumentoCrudo(url="https://x", contenido_texto=xml)) == []
    assert fuente._no_actual == 1


def test_cancel_no_genera_observacion():
    """El SMN retirando un aviso no puede convertirse en una amenaza nueva."""
    fuente = _fuente()
    obs = fuente.extraer(_doc("cap_cancel_SINTETICO.xml"))
    assert obs == []
    assert fuente._cancelados == 1


def test_poligono_invalido_no_bloquea_la_observacion_solo_la_geometria():
    """El fail-closed es del polígono, no de la observación entera: se sigue
    reportando el aviso (tipo, ventana, severidad), sólo sin `geom`."""
    fuente = _fuente()
    obs = fuente.extraer(_doc("cap_poligono_invalido_SINTETICO.xml"))
    assert len(obs) == 1
    assert obs[0].geom_wkt is None
    assert fuente._sin_geometria == 1


def test_documento_sin_contenido_no_revienta():
    assert _fuente().extraer(DocumentoCrudo(url="https://x", contenido_texto=None)) == []


def test_documento_no_xml_no_revienta():
    assert _fuente().extraer(DocumentoCrudo(url="https://x", contenido_texto="<no")) == []


# --------------------------------------------------------------------------
# Identidad: la URL, no el `identifier` de CAP
# --------------------------------------------------------------------------


def test_el_identifier_de_cap_no_es_1_a_1_con_un_aviso():
    """Medido contra los 58 CAP reales del feed grande: comparten 3 valores
    de `identifier`. Es la razón por la que `id_externo` es la URL."""
    a = parsear_cap(_leer("cap_tormentas_2026-08-17.xml"))
    assert a.identifier == "urn:oid:2.49.0.1.32.0.2026.08.17.09.09.43"
    # el mismo identifier también agrupa "Viento Zonda" en la muestra real
    # (ver FUENTE.md); no se prueba acá con otro archivo por no duplicar la
    # captura, pero el criterio de diseño es el que valida el resto del
    # archivo: `id_externo` sale de la URL, nunca de este campo.


def test_id_externo_es_la_url_del_documento():
    fuente = _fuente()
    doc = _doc("cap_tormentas_2026-08-17.xml", url="https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_x.xml")
    obs = fuente.extraer(doc)[0]
    assert obs.id_externo == doc.url


def test_la_clave_estable_lleva_el_prefijo_de_la_fuente():
    fuente = _fuente()
    doc = _doc("cap_tormentas_2026-08-17.xml", url="https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_x.xml")
    obs = fuente.extraer(doc)[0]
    clave = clave_estable_de_observacion(obs, fuente=CLAVE)
    assert clave == f"{CLAVE}:{doc.url}"


def test_dos_polígonos_de_un_mismo_lote_dan_claves_distintas():
    """Dos documentos CAP con el MISMO `identifier` (mismo lote de emisión)
    pero URLs distintas (dos regiones distintas) tienen que dar dos eventos,
    no fusionarse: cada uno es un aviso geográficamente distinto."""
    fuente = _fuente()
    doc_a = _doc("cap_tormentas_2026-08-17.xml", url="https://x/CAP_a.xml")
    doc_b = _doc("cap_tormentas_2026-08-17.xml", url="https://x/CAP_b.xml")
    obs_a = fuente.extraer(doc_a)[0]
    obs_b = fuente.extraer(doc_b)[0]
    assert obs_a.id_externo != obs_b.id_externo
    clave_a = clave_estable_de_observacion(obs_a, fuente=CLAVE)
    clave_b = clave_estable_de_observacion(obs_b, fuente=CLAVE)
    assert clave_a != clave_b


# ---------------------------------------------------------------------------
# EL RELOJ DEL FEED DE CORTO PLAZO
# ---------------------------------------------------------------------------
# El generador de `avisocortoplazo/` escribe la hora UTC y le pega la etiqueta
# `-03:00`. Se detectó porque tres observaciones quedaron con `publicado_en` EN
# EL FUTURO (17:42 cuando eran las 15:30). Sobre `publicado_en` eso no es
# cosmético: es uno de los cuatro ejes temporales y toda la métrica de
# anticipación se calcula sobre ellos.


def test_el_feed_de_corto_plazo_trae_la_hora_en_utc_rotulada_como_local():
    """La prueba de que la etiqueta está mal, con la fuente independiente.

    El aviso N° 33266 del 2026-08-17: el archivo se llama `..._1449_...`, su
    `<sent>` dice `14:49:00-03:00` y su `identifier` termina en `14.49.00`. Pero
    el GeoRSS del MISMO aviso dice `<dc:date>2026-08-17T11:49:00-03:00` y el
    portal GIS lo publica como *"N° 33266 del 17/08/2026 a las 11:49"*, con un
    polígono de área idéntica. 14:49 UTC = 11:49 ART.
    """
    alerta = parsear_cap(_leer("cap_acp_avisocortoplazo_2026-08-17.xml"))
    assert alerta is not None
    # Tal cual viene: el parser normaliza a UTC y cree la etiqueta.
    assert alerta.sent.isoformat() == "2026-08-17T17:49:00+00:00"

    corregida = corregir_reloj_acp(alerta)
    assert corregida.sent.isoformat() == "2026-08-17T14:49:00+00:00", (
        "14:49 UTC = 11:49 ART, que es lo que dicen el GeoRSS y el portal"
    )
    # `expires` sale del mismo generador y arrastra el mismo defecto: el aviso
    # dura una hora, de 11:49 a 12:49 ART.
    assert corregida.expires.isoformat() == "2026-08-17T15:49:00+00:00"
    assert corregida.expires - corregida.sent == alerta.expires - alerta.sent, (
        "la corrección no puede cambiar la DURACIÓN del aviso, sólo su instante"
    )


def test_el_feed_de_alertas_no_se_corrige_y_es_deliberado():
    """El feed grande NO tiene el defecto, así que tocarlo sería introducirlo.

    Es otro generador (`xml_generados/CAP_20260817090948_…`) y su `expires` cae
    en `20:59:59-03:00`, un borde natural de hora local; si estuviera desfasado
    sería 17:59:59, que no lo es.
    """
    assert es_documento_acp(
        "https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/2026_08_17_1449_cap_es.xml"
    )
    assert not es_documento_acp(
        "https://ssl.smn.gob.ar/feeds/CAP/xml_generados/CAP_20260817090948_x.xml"
    )
    assert not es_documento_acp(None)

    alerta = parsear_cap(_leer("cap_tormentas_2026-08-17.xml"))
    assert alerta is not None
    assert alerta.expires.astimezone(timezone.utc).isoformat() == "2026-08-17T23:59:59+00:00"


def test_una_observacion_del_feed_de_corto_plazo_no_se_publica_en_el_futuro():
    """El síntoma que lo destapó, fijado de punta a punta.

    `extraer` tiene que aplicar la corrección según la URL del documento. Sin
    esto, un aviso emitido a las 11:49 entra como publicado a las 14:49, y si se
    lo lee antes de esa hora queda **publicado en el futuro**.
    """
    fuente = FuenteSmnCap()
    doc = _doc(
        "cap_acp_avisocortoplazo_2026-08-17.xml",
        url="https://ssl.smn.gob.ar/feeds/CAP/avisocortoplazo/2026_08_17_1449_cap_es.xml",
    )
    obs = fuente.extraer(doc)
    assert obs, "el aviso tenía que producir una observación"
    assert obs[0].publicado_en.isoformat() == "2026-08-17T14:49:00+00:00"


@pytest.mark.parametrize("con_inicio", [True, False])
def test_vencimiento_previo_al_inicio_no_llega_a_consolidacion(con_inicio):
    inicio = "<onset>2026-12-12T16:25:04-03:00</onset>" if con_inicio else ""
    xml = f"""<alert><status>Actual</status><msgType>Update</msgType>
        <sent>2026-12-12T16:25:04-03:00</sent><info><event>Tormentas</event>
        {inicio}<expires>2026-12-12T14:59:59-03:00</expires></info></alert>"""
    with pytest.raises(ValueError, match="vencimiento anterior"):
        _fuente().extraer(DocumentoCrudo(url="https://x", contenido_texto=xml))
    vigente = xml.replace("14:59:59", "17:59:59")
    assert len(_fuente().extraer(DocumentoCrudo(url="https://x", contenido_texto=vigente))) == 1
