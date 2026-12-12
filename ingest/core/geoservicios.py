"""Helpers puros para consultar capas ArcGIS FeatureServer y WFS.

Ninguna funcion de este modulo abre una conexion: reciben el `obtener`
(o un `httpx.Client`) como parametro, asi que sirven tanto para un portal
autenticado (`sources/siname/cliente.py`, con token) como para un servicio
publico anonimo. La logica que se centraliza es la que hasta ahora estaba
duplicada capa por capa: paginacion, deteccion de pagina incompleta y el
"HTTP 200 con un objeto `error`" que ArcGIS usa para fallar.

Dos familias:

* **ArcGIS REST** (`arcgis_geojson`, `arcgis_conteo`): paginacion por
  `resultOffset`/`resultRecordCount`, con el aviso de pagina incompleta
  (`exceededTransferLimit`) que en `f=geojson` viene DENTRO de `properties`
  y no en la raiz (ver `arcgis_geojson`).
* **WFS GetFeature** (`wfs_getfeature`): version 2.0.0 pagina con
  `typeNames`/`count`/`startIndex`/`sortBy`; version 1.0.0 no pagina, pide
  `typeName`/`maxFeatures` directo.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

import httpx

log = logging.getLogger(__name__)


class ErrorArcgis(RuntimeError):
    """ArcGIS contesto HTTP 200 con un objeto `error` en el cuerpo.

    `codigo` es el `error.code` de la respuesta, cuando es un entero.
    """

    def __init__(self, mensaje: str, codigo: int | None = None):
        super().__init__(mensaje)
        self.codigo = codigo


def _revisar_error_arcgis(datos: dict) -> None:
    """ArcGIS puede devolver HTTP 200 con `{"error": {...}}`: hay que mirar el cuerpo."""
    error = datos.get("error") if isinstance(datos, dict) else None
    if not isinstance(error, dict):
        return
    codigo = error.get("code")
    detalles = error.get("details") or []
    if isinstance(detalles, str):
        detalles = [detalles]
    mensaje = error.get("message") or "error sin mensaje"
    if detalles:
        mensaje = f"{mensaje} ({'; '.join(str(d) for d in detalles)})"
    raise ErrorArcgis(
        f"ArcGIS respondio error {codigo}: {mensaje}",
        codigo=codigo if isinstance(codigo, int) else None,
    )


# --------------------------------------------------------------------------
# ArcGIS REST (FeatureServer/MapServer)
# --------------------------------------------------------------------------


def arcgis_geojson(
    obtener: Callable[[str, dict], dict],
    url_capa: str,
    *,
    where: str = "1=1",
    campos: str = "*",
    pagina: int = 2000,
    geometria: bool = True,
    out_sr: int | str = 4326,
    max_paginas: int = 20,
) -> dict:
    """Query paginada a una capa ArcGIS, en GeoJSON. Un `FeatureCollection`
    con todas las paginas concatenadas.

    `obtener(url, params) -> dict` es quien hace el GET real y devuelve el
    JSON ya parseado: autenticado (`ClienteSiname.get`) o anonimo
    (`lambda url, params: http.cliente(clave).get(url, params=params)
    .raise_for_status().json()` -- o equivalente). Este modulo no abre
    ninguna conexion.

    `geometria=False` pide `returnGeometry=false` (capas que solo necesitan
    los atributos, p. ej. para no pagar el peso de la traza).
    """
    features: list[dict] = []
    offset = 0
    for numero_pagina in range(1, max_paginas + 1):
        datos = obtener(
            f"{url_capa}/query",
            {
                "where": where,
                "outFields": campos,
                "returnGeometry": "true" if geometria else "false",
                "outSR": str(out_sr),
                "f": "geojson",
                "resultOffset": offset,
                "resultRecordCount": pagina,
            },
        )
        _revisar_error_arcgis(datos)
        lote = datos.get("features") or []
        features.extend(lote)
        # En `f=geojson` el aviso de pagina incompleta NO viene en la raiz
        # sino dentro de `properties` (en `f=json` viene en la raiz). Mirando
        # solo la raiz, cualquier capa de mas de `pagina` features se
        # truncaba en silencio en la primera pagina.
        hay_mas = datos.get("exceededTransferLimit") or (
            (datos.get("properties") or {}).get("exceededTransferLimit")
        )
        if not lote or not hay_mas:
            break
        offset += len(lote)
        if numero_pagina == max_paginas:
            log.warning(
                "%s sigue devolviendo exceededTransferLimit tras %d paginas: corto ahi",
                url_capa, max_paginas,
            )
    return {"type": "FeatureCollection", "features": features}


def arcgis_conteo(
    obtener: Callable[[str, dict], dict],
    url_capa: str,
    where: str = "1=1",
) -> int:
    """Cuenta features sin bajarlos (`returnCountOnly=true`).

    Sirve para el patron "analisis de impacto" (saber cuanto afecta un
    cambio antes de bajar la capa entera).
    """
    datos = obtener(
        f"{url_capa}/query",
        {"where": where, "returnCountOnly": "true", "f": "json"},
    )
    _revisar_error_arcgis(datos)
    return int(datos.get("count") or 0)


# --------------------------------------------------------------------------
# WFS GetFeature
# --------------------------------------------------------------------------


def _texto_wfs(
    obtener_texto: "Callable[[str, dict], str] | httpx.Client",
    url: str,
    params: dict,
) -> str:
    if isinstance(obtener_texto, httpx.Client):
        respuesta = obtener_texto.get(url, params=params)
        respuesta.raise_for_status()
        return respuesta.text
    return obtener_texto(url, params)


def wfs_getfeature(
    obtener_texto: "Callable[[str, dict], str] | httpx.Client",
    url: str,
    typename: str,
    *,
    version: str = "2.0.0",
    pagina: int = 1000,
    sort_by: str | None = None,
    cql_filter: str | None = None,
    output: str = "application/json",
    max_paginas: int = 50,
    exigir_completa: bool = False,
    exigir_conteo: bool = False,
    **parametros_extra: str,
) -> dict:
    """`GetFeature` de un WFS, devuelto como `FeatureCollection`.

    `obtener_texto` es un `httpx.Client` (se le hace `.get(url, params=...)`
    y se usa `.text`) o un callable `(url, params) -> str`. La respuesta se
    interpreta como JSON (`json.loads`); si `obtener_texto` ya devuelve un
    dict (por comodidad de un test o de un caller), se usa tal cual.

    En **2.0.0** pagina con `typeNames`/`count`/`startIndex`, agregando
    `sortBy` si se lo pasan (GeoServer exige orden explicito para paginar
    capas sin clave primaria: sin el, la SEGUNDA pagina falla con
    "Cannot do natural order without a primary key"). Sigue pidiendo
    paginas mientras la anterior haya devuelto exactamente `pagina`
    features; se corta a `max_paginas`.

    En **1.0.0** no pagina: pide `typeName`/`maxFeatures` una sola vez (es
    el dialecto que no tiene `startIndex`).

    `**parametros_extra` se mergea en la query tal cual (p. ej.
    `propertyName`, `srsName`): sirve para las capas con una particularidad
    que este helper no nombra explicitamente.
    """
    if exigir_conteo:
        if version != "2.0.0":
            raise ValueError("El conteo requiere WFS 2.0.0")
        exigir_completa = True
    if version == "1.0.0":
        params = {
            "service": "WFS",
            "version": version,
            "request": "GetFeature",
            "typeName": typename,
            "outputFormat": output,
            "maxFeatures": pagina,
        }
        if cql_filter:
            params["cql_filter"] = cql_filter
        params.update(parametros_extra)
        datos = _parsear_wfs(_texto_wfs(obtener_texto, url, params))
        return {"type": "FeatureCollection", "features": list(datos.get("features") or [])}

    features: list[dict] = []
    offset = 0
    total: int | None = None
    for _ in range(max_paginas):
        params = {
            "service": "WFS",
            "version": version,
            "request": "GetFeature",
            "typeNames": typename,
            "outputFormat": output,
            "count": pagina,
            "startIndex": offset,
        }
        if sort_by:
            params["sortBy"] = sort_by
        if cql_filter:
            params["cql_filter"] = cql_filter
        params.update(parametros_extra)
        datos = _parsear_wfs(_texto_wfs(obtener_texto, url, params))
        lote = list(datos.get("features") or [])
        esperado = datos.get("numberMatched", datos.get("totalFeatures"))
        if exigir_conteo and not str(esperado).isdigit():
            raise ValueError(f"{typename} no declaró cuántas filas se esperaban")
        if exigir_completa and str(esperado).isdigit():
            if total is not None and total != int(esperado):
                raise ValueError(f"{typename} cambió de tamaño durante la lectura")
            total = int(esperado)
        features.extend(lote)
        if len(lote) < pagina or len(features) == total:
            if total is not None and len(features) != total:
                raise ValueError(f"{typename} llegó incompleta ({len(features)} de {total})")
            break
        offset += len(lote)
    else:
        if exigir_completa:
            raise ValueError(f"{typename} alcanzó el límite de páginas sin confirmar el final")
        log.warning(
            "%s (%s) sigue devolviendo paginas completas tras %d paginas: corto ahi",
            url, typename, max_paginas,
        )
    return {"type": "FeatureCollection", "features": features}


def _parsear_wfs(respuesta) -> dict:
    if isinstance(respuesta, (str, bytes)):
        return json.loads(respuesta)
    return respuesta or {}


# --------------------------------------------------------------------------
# Serializacion estable (para `DocumentoCrudo.contenido_texto`)
# --------------------------------------------------------------------------


def serializar_estable(
    coleccion: dict,
    clave: Callable[[dict], Any],
    *,
    solo_features: bool = False,
) -> str:
    """Serializa una `FeatureCollection` de forma determinista.

    `DocumentoCrudo.hash()` es sha256 de `contenido_texto`, y es lo que
    dedupea descargas. ArcGIS y GeoServer no garantizan el orden de las filas
    ni el de las claves de cada `properties` entre dos pedidos: sin esto, dos
    descargas identicas dan hashes distintos (una corrida guarda un crudo
    nuevo por nada) o, peor, una descarga nueva coincide por casualidad con un
    hash viejo y se toma como "repetido" (medido: `rutas_ra`, 68 h "sin
    novedad" con 25 cortes reales activos, 2026-08-18).

    `clave` tiene que ser el id REAL y unico de la capa (no siempre
    `objectid`: en Rutas_RA es `fid`). No muta `coleccion`: arma una copia con
    `features` reordenadas y hace `json.dumps(..., sort_keys=True)`.

    `solo_features=True` devuelve la lista ordenada (como JSON) en vez del
    dict completo, para fuentes que ya guardaban solo la lista de features.
    """
    features = sorted(
        coleccion.get("features") or [],
        key=lambda f: str(clave(f) if clave(f) is not None else ""),
    )
    if solo_features:
        return json.dumps(features, ensure_ascii=False, sort_keys=True)
    ordenada = {**coleccion, "features": features}
    return json.dumps(ordenada, ensure_ascii=False, sort_keys=True)


__all__ = [
    "ErrorArcgis",
    "arcgis_conteo",
    "arcgis_geojson",
    "serializar_estable",
    "wfs_getfeature",
]
