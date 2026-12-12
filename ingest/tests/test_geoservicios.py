"""Tests de `core.geoservicios` y `core.cap`.

Puros: el `obtener`/`obtener_texto` es un doble de prueba que devuelve
respuestas pre-armadas y registra con qué parámetros lo llamaron. Nada sale a
la red.
"""

from __future__ import annotations

import hashlib
import json

import httpx
import pytest

from core.cap import fecha_cap, poligono_cap_a_geojson
from core.geoservicios import (
    ErrorArcgis,
    arcgis_conteo,
    arcgis_geojson,
    serializar_estable,
    wfs_getfeature,
)

URL_CAPA = "https://ejemplo.test/server/rest/services/Hosted/X/FeatureServer/0"
URL_WFS = "https://ejemplo.test/geoserver/ows"


# --------------------------------------------------------------------------
# arcgis_geojson
# --------------------------------------------------------------------------


def test_arcgis_geojson_pagina_por_exceeded_transfer_limit_en_la_raiz():
    llamadas: list[tuple[str, dict]] = []
    respuestas = [
        {"type": "FeatureCollection", "features": [{"id": 1}], "exceededTransferLimit": True},
        {"type": "FeatureCollection", "features": [{"id": 2}]},
    ]

    def obtener(url, params):
        llamadas.append((url, dict(params)))
        return respuestas[len(llamadas) - 1]

    resultado = arcgis_geojson(obtener, URL_CAPA, pagina=1)

    assert [f["id"] for f in resultado["features"]] == [1, 2]
    assert len(llamadas) == 2
    assert llamadas[0][0] == f"{URL_CAPA}/query"
    assert llamadas[0][1]["resultOffset"] == 0
    assert llamadas[0][1]["resultRecordCount"] == 1
    assert llamadas[1][1]["resultOffset"] == 1


def test_arcgis_geojson_pagina_por_exceeded_transfer_limit_en_properties():
    """`f=geojson` manda el aviso DENTRO de `properties`, no en la raíz."""
    llamadas: list[dict] = []
    respuestas = [
        {
            "type": "FeatureCollection",
            "features": [{"id": 1}],
            "properties": {"exceededTransferLimit": True},
        },
        {"type": "FeatureCollection", "features": [{"id": 2}]},
    ]

    def obtener(url, params):
        llamadas.append(dict(params))
        return respuestas[len(llamadas) - 1]

    resultado = arcgis_geojson(obtener, URL_CAPA, pagina=1)

    assert [f["id"] for f in resultado["features"]] == [1, 2]
    assert len(llamadas) == 2
    assert llamadas[0]["resultOffset"] == 0
    assert llamadas[1]["resultOffset"] == 1


def test_arcgis_geojson_max_paginas_corta():
    """Una capa que siempre avisa `exceededTransferLimit` no puede hacer
    martillar el portal para siempre: se corta a `max_paginas`."""
    llamadas: list[dict] = []

    def obtener(url, params):
        llamadas.append(dict(params))
        return {
            "type": "FeatureCollection",
            "features": [{"id": len(llamadas)}],
            "exceededTransferLimit": True,
        }

    resultado = arcgis_geojson(obtener, URL_CAPA, pagina=1, max_paginas=3)

    assert len(llamadas) == 3
    assert len(resultado["features"]) == 3


def test_arcgis_geojson_error_en_la_respuesta_da_excepcion_con_codigo():
    def obtener(url, params):
        return {"error": {"code": 498, "message": "Invalid Token", "details": ["expirado"]}}

    with pytest.raises(ErrorArcgis) as exc:
        arcgis_geojson(obtener, URL_CAPA)
    assert exc.value.codigo == 498
    assert "Invalid Token" in str(exc.value)
    assert "expirado" in str(exc.value)


def test_arcgis_geojson_geometria_false_pide_returngeometry_false():
    capturado: dict = {}

    def obtener(url, params):
        capturado.update(params)
        return {"type": "FeatureCollection", "features": []}

    arcgis_geojson(obtener, URL_CAPA, geometria=False)
    assert capturado["returnGeometry"] == "false"


def test_arcgis_conteo_arma_returncountonly_y_devuelve_el_entero():
    capturado: dict = {}

    def obtener(url, params):
        capturado.update(params)
        return {"count": 42}

    total = arcgis_conteo(obtener, URL_CAPA, where="estado IS NOT NULL")

    assert total == 42
    assert capturado["returnCountOnly"] == "true"
    assert capturado["where"] == "estado IS NOT NULL"
    assert capturado["f"] == "json"


def test_arcgis_conteo_tambien_revisa_el_error():
    def obtener(url, params):
        return {"error": {"code": 400, "message": "bad where clause"}}

    with pytest.raises(ErrorArcgis):
        arcgis_conteo(obtener, URL_CAPA)


# --------------------------------------------------------------------------
# wfs_getfeature
# --------------------------------------------------------------------------


def test_wfs_getfeature_20_pagina_con_startindex_hasta_pagina_incompleta():
    llamadas: list[dict] = []
    lotes = [
        [{"id": 1}, {"id": 2}],
        [{"id": 3}],  # menos que `pagina`: corta acá
    ]

    def obtener_texto(url, params):
        llamadas.append(dict(params))
        lote = lotes[len(llamadas) - 1]
        return json.dumps({"type": "FeatureCollection", "features": lote})

    resultado = wfs_getfeature(
        obtener_texto, URL_WFS, "dnv:Postes_Kilometricos_2024",
        version="2.0.0", pagina=2, sort_by="id_mojon",
    )

    assert [f["id"] for f in resultado["features"]] == [1, 2, 3]
    assert len(llamadas) == 2
    assert llamadas[0]["typeNames"] == "dnv:Postes_Kilometricos_2024"
    assert llamadas[0]["count"] == 2
    assert llamadas[0]["startIndex"] == 0
    assert llamadas[0]["sortBy"] == "id_mojon"
    assert llamadas[1]["startIndex"] == 2
    # el dialecto 2.0.0 no usa estas claves, que sí usa 1.0.0
    assert "typeName" not in llamadas[0]
    assert "maxFeatures" not in llamadas[0]


def test_wfs_getfeature_10_no_pagina_y_usa_typename_maxfeatures():
    llamadas: list[dict] = []

    def obtener_texto(url, params):
        llamadas.append(dict(params))
        # Devuelve MÁS features que `pagina`: en 1.0.0 no hay paginación, así
        # que igual tiene que ser una sola llamada.
        return json.dumps({"type": "FeatureCollection", "features": [{"id": 1}, {"id": 2}]})

    resultado = wfs_getfeature(
        obtener_texto, URL_WFS, "ign:vial_nacional", version="1.0.0", pagina=1,
    )

    assert len(llamadas) == 1
    assert llamadas[0]["typeName"] == "ign:vial_nacional"
    assert llamadas[0]["maxFeatures"] == 1
    assert "typeNames" not in llamadas[0]
    assert "startIndex" not in llamadas[0]
    assert len(resultado["features"]) == 2


def test_wfs_getfeature_acepta_un_httpx_client():
    """El otro modo de uso: pasar directo un `httpx.Client` (como hace
    `sigvial.descargar_capa`), en vez de un callable."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["typeNames"] == "dnv:Puentes_2024"
        cuerpo = {"type": "FeatureCollection", "features": [{"id": 1}]}
        return httpx.Response(200, json=cuerpo)

    cliente = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        resultado = wfs_getfeature(
            cliente, URL_WFS, "dnv:Puentes_2024", version="2.0.0", pagina=10, sort_by="id_estructura",
        )
    finally:
        cliente.close()
    assert [f["id"] for f in resultado["features"]] == [1]


def test_wfs_getfeature_parametros_extra_se_mergean():
    capturado: dict = {}

    def obtener_texto(url, params):
        capturado.update(params)
        return json.dumps({"type": "FeatureCollection", "features": []})

    wfs_getfeature(
        obtener_texto, URL_WFS, "ign:vial_nacional", version="1.0.0",
        srsName="EPSG:4326",
    )
    assert capturado["srsName"] == "EPSG:4326"


# --------------------------------------------------------------------------
# serializar_estable
# --------------------------------------------------------------------------


def _clave_fid(f: dict) -> str | None:
    return (f.get("properties") or {}).get("fid")


def test_serializar_estable_ignora_orden_de_features_y_de_claves():
    """Mismas features, en orden inverso y con las `properties` de cada una
    en distinto orden de inserción -> mismo texto -> mismo sha256."""
    coleccion_a = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"fid": 1, "estado": "corte total"}},
            {"properties": {"fid": 2, "estado": "corte parcial"}},
        ],
    }
    coleccion_b = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"estado": "corte parcial", "fid": 2}},
            {"properties": {"estado": "corte total", "fid": 1}},
        ],
    }

    texto_a = serializar_estable(coleccion_a, clave=_clave_fid)
    texto_b = serializar_estable(coleccion_b, clave=_clave_fid)

    assert texto_a == texto_b
    assert hashlib.sha256(texto_a.encode()).hexdigest() == hashlib.sha256(texto_b.encode()).hexdigest()

    # Un tercer caso con una propiedad distinta da un texto distinto (que el
    # resultado no sea trivialmente constante).
    coleccion_c = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"fid": 1, "estado": "corte parcial"}},  # antes "corte total"
            {"properties": {"fid": 2, "estado": "corte parcial"}},
        ],
    }
    texto_c = serializar_estable(coleccion_c, clave=_clave_fid)
    assert texto_c != texto_a


def test_serializar_estable_no_muta_la_entrada():
    coleccion = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"fid": 2}},
            {"properties": {"fid": 1}},
        ],
    }
    original = json.loads(json.dumps(coleccion))  # copia profunda para comparar

    serializar_estable(coleccion, clave=_clave_fid)

    assert coleccion == original
    assert [f["properties"]["fid"] for f in coleccion["features"]] == [2, 1]


def test_serializar_estable_solo_features_devuelve_lista_ordenada():
    coleccion = {
        "type": "FeatureCollection",
        "features": [
            {"properties": {"fid": "b"}},
            {"properties": {"fid": "a"}},
        ],
    }

    texto = serializar_estable(coleccion, clave=_clave_fid, solo_features=True)
    decodificado = json.loads(texto)

    assert isinstance(decodificado, list)
    assert [f["properties"]["fid"] for f in decodificado] == ["a", "b"]


# --------------------------------------------------------------------------
# core.cap
# --------------------------------------------------------------------------


def test_poligono_cap_a_geojson_cierra_el_anillo():
    geojson = poligono_cap_a_geojson("-34.0,-58.0 -34.0,-59.0 -35.0,-59.0")
    assert geojson["type"] == "Polygon"
    anillo = geojson["coordinates"][0]
    assert anillo[0] == anillo[-1] == [-58.0, -34.0]  # swap lat,lon -> lon,lat
    assert len(anillo) == 4


def test_poligono_cap_a_geojson_none_con_dos_puntos():
    assert poligono_cap_a_geojson("-34.0,-58.0 -34.0,-59.0") is None


def test_poligono_cap_a_geojson_none_con_latitud_fuera_de_rango():
    assert poligono_cap_a_geojson("-95.0,-58.0 -34.0,-59.0 -35.0,-59.0") is None


def test_poligono_cap_a_geojson_none_vacio():
    assert poligono_cap_a_geojson(None) is None
    assert poligono_cap_a_geojson("") is None


def test_fecha_cap_con_offset():
    fecha = fecha_cap("2026-08-17T09:09:43-03:00")
    assert fecha is not None
    assert fecha.utcoffset().total_seconds() == -3 * 3600
    assert (fecha.hour, fecha.minute, fecha.second) == (9, 9, 43)


def test_fecha_cap_ilegible_da_none_sin_reventar():
    assert fecha_cap("no es una fecha") is None
    assert fecha_cap(None) is None
    assert fecha_cap("") is None


def test_catalogo_wfs_no_admite_paginas_truncadas_o_un_total_inestable():
    with pytest.raises(ValueError, match="incompleta"):
        wfs_getfeature(lambda *_: {"numberMatched": 8, "features": [{"id": 1}]}, URL_WFS,
                       "dnv:Postes_Kilometricos_2025", pagina=3, exigir_completa=True)
    with pytest.raises(ValueError, match="tamaño"):
        wfs_getfeature(lambda _, p: {"numberMatched": 3 + p["startIndex"], "features": [{"id": 1}]},
                       URL_WFS, "dnv:Postes_Kilometricos_2025", pagina=1, exigir_completa=True)
    with pytest.raises(ValueError, match="límite"):
        wfs_getfeature(lambda *_: {"features": [{"id": 1}]}, URL_WFS,
                       "dnv:Postes_Kilometricos_2025", pagina=1, max_paginas=1, exigir_completa=True)
