import pytest

from sources.siname.cliente import ErrorSiname, _revisar_error, leer_credenciales
from sources.siname.descubrir import (
    extraer_referencias,
    normalizar_servicio,
    parece_evento,
)

# Recorte realista de una config de Experience Builder.
CONFIG_APP = {
    "portalUrl": "https://gis.minseg.gob.ar/portal",
    "dataSources": {
        "ds1": {
            "type": "WEB_MAP",
            "itemId": "1234567890abcdef1234567890ABCDEF",
            "portalUrl": "https://gis.minseg.gob.ar/portal",
        },
        "ds2": {
            "type": "FEATURE_LAYER",
            "itemId": "aaaaaaaabbbbccccddddeeeeffff0000",
            "url": "https://gis.minseg.gob.ar/server/rest/services/00-GDBMINSEG/Cortes/FeatureServer/3",
        },
    },
    "widgets": {
        "w1": {
            "config": {
                "texto": "capa en https://gis.minseg.gob.ar/server/rest/services/Hosted/kmRutaNacionales/FeatureServer/0/query?f=json",
                "otro": {"url": "https://gis.minseg.gob.ar/server/rest/services/X/MapServer"},
            }
        },
        "w2": [{"itemId": "no-es-un-id"}, {"itemId": "aaaaaaaabbbbccccddddeeeeffff0000"}],
        # Caso real de SINAME: el dashboard va embebido como URL dentro de un HTML.
        "w3": {
            "uri": "widgets/common/embed/",
            "config": {
                "embedType": "url",
                "expression": "<p>https://gis.minseg.gob.ar/portal/apps/dashboards/3f98dbd8c40c460f8c15b32c1cb011ac</p>",
            },
        },
    },
}


def test_extraer_referencias_dedup_y_normaliza():
    ref = extraer_referencias(CONFIG_APP)
    assert ref["item_ids"] == [
        "1234567890abcdef1234567890abcdef",
        "3f98dbd8c40c460f8c15b32c1cb011ac",
        "aaaaaaaabbbbccccddddeeeeffff0000",
    ]
    assert ref["servicios"] == [
        "https://gis.minseg.gob.ar/server/rest/services/00-GDBMINSEG/Cortes/FeatureServer",
        "https://gis.minseg.gob.ar/server/rest/services/Hosted/kmRutaNacionales/FeatureServer",
        "https://gis.minseg.gob.ar/server/rest/services/X/MapServer",
    ]
    assert ref["otras_urls"] == ["https://gis.minseg.gob.ar/portal"]


def test_extraer_referencias_sin_nada():
    assert extraer_referencias({"a": [1, None, {"b": "hola"}]}) == {
        "item_ids": [], "servicios": [], "otras_urls": []
    }


def test_normalizar_servicio_recorta_capa_y_query():
    base = "https://h/server/rest/services/A/FeatureServer"
    assert normalizar_servicio(f"{base}/12/query?where=1=1") == base
    assert normalizar_servicio(base) == base
    assert normalizar_servicio("https://h/otra/cosa") == "https://h/otra/cosa"


def test_parece_evento():
    assert parece_evento("Cortes_de_Ruta")
    assert parece_evento("EVENTOS ADVERSOS")
    assert not parece_evento("Estaciones_meteorologicas")


def test_revisar_error_detecta_error_con_http_200():
    # ArcGIS contesta 200 con este cuerpo cuando la credencial es inválida.
    cuerpo = {
        "error": {
            "code": 400,
            "message": "Unable to generate token.",
            "details": ["Invalid username or password."],
        }
    }
    with pytest.raises(ErrorSiname) as exc:
        _revisar_error(cuerpo)
    assert exc.value.codigo == 400
    assert "Invalid username or password" in str(exc.value)


def test_revisar_error_pasa_de_largo_si_no_hay_error():
    _revisar_error({"token": "x", "expires": 1})


def test_leer_credenciales_explica_que_falta(monkeypatch):
    monkeypatch.delenv("SINAME_USUARIO", raising=False)
    monkeypatch.delenv("SINAME_PASSWORD", raising=False)
    with pytest.raises(ErrorSiname) as exc:
        leer_credenciales()
    mensaje = str(exc.value)
    assert "SINAME_USUARIO" in mensaje and "SINAME_PASSWORD" in mensaje and ".env" in mensaje


def test_leer_credenciales_ok(monkeypatch):
    monkeypatch.setenv("SINAME_USUARIO", "u")
    monkeypatch.setenv("SINAME_PASSWORD", "p")
    assert leer_credenciales() == ("u", "p")


def test_solo_manda_token_al_host_del_ministerio():
    from sources.siname.cliente import es_del_portal

    assert es_del_portal("https://gis.minseg.gob.ar/server/rest/services?f=json")
    assert es_del_portal("https://gis.minseg.gob.ar/portal/sharing/rest")
    # Los webmaps referencian capas base de Esri: ahí el token no va nunca.
    assert not es_del_portal("https://tiles.arcgis.com/tiles/X/arcgis/rest/services/Y/MapServer")
    assert not es_del_portal("https://gis.minseg.gob.ar.evil.com/server")
