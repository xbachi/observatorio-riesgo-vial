"""Descubrimiento autenticado del portal SINAME.

Recorre la app de Experience Builder, sus webmaps, los servicios que referencia
y las carpetas cerradas del ArcGIS Server, y vuelca todo a un markdown.
Cada paso es tolerante a fallas: si algo no responde, se anota el error y sigue.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from sources.siname.cliente import (
    PORTAL,
    SERVER,
    ClienteSiname,
    ErrorSiname,
    es_del_portal,
)

log = logging.getLogger(__name__)

ID_APP = "84bad1896a3a4b65990920f7e53b4037"

CARPETAS_CERRADAS = ("00-GDBMINSEG", "00-GDB_DBM01_MINSEG", "DB_ARGIS_TABLEROS")

# Claves del JSON de la app donde suelen aparecer URLs de servicios.
CLAVES_URL = ("url", "portalUrl")
RE_ITEM_ID = re.compile(r"^[0-9a-fA-F]{32}$")
# Ids que viajan dentro de una URL del portal (la app embebe dashboards por URL:
# `/portal/apps/dashboards/<id>`, `experience/?id=<id>`, `webappviewer?id=<id>`).
RE_ID_EN_URL = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])")
RE_SERVICIO = re.compile(
    r"https?://[^\s\"'<>\\]+?/(?:FeatureServer|MapServer|ImageServer)", re.IGNORECASE
)

# Capas cuyo nombre sugiere eventos/cortes: se les pide el conteo de registros.
PALABRAS_EVENTO = (
    "corte", "ruta", "vial", "evento", "incidente", "emergencia", "alerta",
    "siniestro", "accidente", "paso", "frontera", "transit",
)

MAX_SERVICIOS_CARPETA = 25  # tope de servicios por carpeta que se inspeccionan en detalle
MAX_ITEMS = 120  # tope del recorrido en cascada de items, para que no se dispare
MAX_SERVICIOS = 120
MAX_FILAS_CATALOGO = 50

# Campos que delatan una tabla catálogo (filas que apuntan a otros tableros).
CAMPOS_CATALOGO = {"url", "link", "enlace", "vinculo"}

# Tipos de item cuyo `/data` es config JSON y vale la pena recorrer.
# El resto (Image, PDF, etc.) devuelve binario y no aporta referencias.
TIPOS_CON_DATA = {
    "Web Map", "Web Scene", "Dashboard", "Web Experience", "Web Mapping Application",
    "Operation View", "StoryMap", "Web AppBuilder Extension", "Feature Collection",
}


# --------------------------------------------------------------------------
# Lógica pura (con test en tests/test_siname.py)
# --------------------------------------------------------------------------


def normalizar_servicio(url: str) -> str:
    """Recorta una URL de servicio a su raíz (sin índice de capa ni /query)."""
    coincidencia = RE_SERVICIO.match(url) or RE_SERVICIO.search(url)
    return coincidencia.group(0) if coincidencia else url.rstrip("/")


def extraer_referencias(nodo) -> dict[str, list[str]]:
    """Recorre el JSON de la app y junta `itemId`s y URLs de servicios.

    Busca las claves `itemId`, `url` y `portalUrl`, y además cualquier string
    del árbol que contenga una URL de FeatureServer/MapServer/ImageServer.
    Devuelve las listas deduplicadas y ordenadas: `item_ids`, `servicios` y
    `otras_urls` (las de `url`/`portalUrl` que no son servicios).
    """
    items: set[str] = set()
    servicios: set[str] = set()
    otras: set[str] = set()

    def visitar(valor, clave: str | None = None) -> None:
        if isinstance(valor, dict):
            for k, v in valor.items():
                visitar(v, k)
        elif isinstance(valor, list):
            for v in valor:
                visitar(v, clave)
        elif isinstance(valor, str):
            texto = valor.strip()
            if clave == "itemId" and RE_ITEM_ID.match(texto):
                items.add(texto.lower())
            if "http" in valor:
                # La app de SINAME embebe sus dashboards como URL suelta dentro
                # de un HTML: el id sólo aparece ahí.
                items.update(m.group(0).lower() for m in RE_ID_EN_URL.finditer(valor))
            encontradas = list(RE_SERVICIO.finditer(valor))
            for encontrada in encontradas:
                servicios.add(normalizar_servicio(valor[encontrada.start():]))
            if clave in CLAVES_URL and not encontradas and texto.startswith("http"):
                otras.add(texto)

    visitar(nodo)
    return {
        "item_ids": sorted(items),
        "servicios": sorted(servicios),
        "otras_urls": sorted(otras),
    }


def parece_evento(nombre: str) -> bool:
    minusc = (nombre or "").lower()
    return any(p in minusc for p in PALABRAS_EVENTO)


# --------------------------------------------------------------------------
# Sondas
# --------------------------------------------------------------------------


def _sondear(cliente: ClienteSiname, url: str, params: dict | None = None,
             con_token: bool = True) -> tuple[dict | None, str]:
    """Devuelve (datos, estado). `estado` es 'ok' o 'error: ...'."""
    try:
        datos = cliente.get(url, params) if con_token else cliente.get_sin_token(url, params)
    except ErrorSiname as exc:
        return None, f"error: {exc}"
    except Exception as exc:  # noqa: BLE001 — ninguna falla puede cortar el recorrido
        return None, f"error: {type(exc).__name__}: {exc}"
    error = datos.get("error") if isinstance(datos, dict) else None
    if isinstance(error, dict):
        return None, f"error {error.get('code')}: {error.get('message')}"
    return datos, "ok"


def _estado_anonimo(cliente: ClienteSiname, url: str, params: dict | None = None) -> str:
    _datos, estado = _sondear(cliente, url, params, con_token=False)
    return "responde" if estado == "ok" else estado


def _md(valor) -> str:
    """Escapa un valor para meterlo en una celda de tabla markdown."""
    texto = "" if valor is None else str(valor)
    return texto.replace("|", "\\|").replace("\n", " ")[:300]


def _fecha_arcgis(ms) -> str:
    if not isinstance(ms, (int, float)):
        return "-"
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# --------------------------------------------------------------------------
# Recorrido
# --------------------------------------------------------------------------


def _inspeccionar_servicio(cliente: ClienteSiname, url: str, lineas: list[str],
                           resumen: dict) -> dict[str, list[str]]:
    """Describe un servicio y sus capas. Devuelve las referencias nuevas que encontró.

    Si una tabla tiene un campo tipo `url` (SINAME usa una tabla catálogo,
    `Tableros_SINAME`, para listar sus tableros), se leen sus filas y de ahí
    salen más items para seguir.
    """
    hallazgos: dict[str, list[str]] = {"item_ids": [], "servicios": []}
    propio = es_del_portal(url)
    lineas.append(f"\n### `{url}`\n")
    if propio:
        lineas.append(f"- sin token: {_md(_estado_anonimo(cliente, url))}")
        datos, estado = _sondear(cliente, url)
        lineas.append(f"- con token: {_md(estado)}")
    else:
        lineas.append("- **host externo** (capa de Esri u otro): se consulta sin token")
        datos, estado = _sondear(cliente, url)
        lineas.append(f"- sin token: {_md(estado)}")
    if datos is None:
        resumen["servicios_error"] += 1
        return hallazgos
    resumen["servicios_ok"] += 1

    capas = list(datos.get("layers") or [])
    tablas = list(datos.get("tables") or [])
    lineas.append(
        f"- nombre: `{_md(datos.get('serviceDescription') or datos.get('mapName') or '-')}` "
        f"· tipo geometría: `{_md(datos.get('geometryType') or '-')}` "
        f"· capas: {len(capas)} · tablas: {len(tablas)}"
    )
    if datos.get("description"):
        lineas.append(f"- descripción: {_md(datos['description'])}")

    for capa in capas + tablas:
        indice = capa.get("id")
        nombre = capa.get("name") or "?"
        url_capa = f"{url}/{indice}"
        detalle, estado_capa = _sondear(cliente, url_capa)
        if detalle is None:
            lineas.append(f"  - capa {indice} `{_md(nombre)}` → {_md(estado_capa)}")
            continue
        resumen["capas"] += 1
        campos = [c.get("name") for c in (detalle.get("fields") or []) if c.get("name")]
        conteo = ""
        if parece_evento(nombre) or parece_evento(datos.get("serviceDescription") or ""):
            total, estado_conteo = _sondear(
                cliente, f"{url_capa}/query",
                {"where": "1=1", "returnCountOnly": "true"},
            )
            conteo = (
                f" · **{total.get('count')} registros**"
                if total is not None and "count" in total
                else f" · conteo: {_md(estado_conteo)}"
            )
        lineas.append(
            f"  - capa {indice} `{_md(nombre)}` "
            f"(`{_md(detalle.get('geometryType') or detalle.get('type') or '-')}`){conteo}"
        )
        if campos:
            lineas.append(f"    - campos ({len(campos)}): `{_md(', '.join(campos))}`")

        # Sólo las tablas sin geometría con un campo tipo `url`: son catálogos.
        # Las capas con geometría pueden tener un `ENLACE` y no son catálogos.
        es_tabla = detalle.get("type") == "Table" or not detalle.get("geometryType")
        if es_tabla and any(c.lower() in CAMPOS_CATALOGO for c in campos):
            filas, estado_filas = _sondear(
                cliente, f"{url_capa}/query",
                {"where": "1=1", "outFields": "*", "returnGeometry": "false",
                 "resultRecordCount": str(MAX_FILAS_CATALOGO)},
            )
            if filas is None:
                lineas.append(f"    - catálogo: {_md(estado_filas)}")
                continue
            referencias = extraer_referencias(filas)
            hallazgos["item_ids"] += referencias["item_ids"]
            hallazgos["servicios"] += referencias["servicios"]
            lineas.append(
                f"    - tabla catálogo: {len(filas.get('features') or [])} filas, "
                f"{len(referencias['item_ids'])} items referenciados"
            )
            for f in (filas.get("features") or [])[:MAX_FILAS_CATALOGO]:
                atributos = f.get("attributes") or {}
                lineas.append(f"      - {_md(atributos)}")

    return hallazgos


def _recorrer_item(cliente: ClienteSiname, identificador: str, lineas: list[str],
                   resumen: dict, encolar) -> None:
    """Describe un item del portal y encola lo que referencia."""
    url_ref = f"{PORTAL}/sharing/rest/content/items/{identificador}"
    ref, estado_ref = _sondear(cliente, url_ref)
    if ref is None:
        lineas.append(f"- `{identificador}` → {_md(estado_ref)}")
        resumen["errores"].append(f"item {identificador}: {estado_ref}")
        return
    tipo = ref.get("type") or "?"
    lineas.append(
        f"- `{identificador}` — **{_md(ref.get('title'))}** "
        f"(`{_md(tipo)}`, owner `{_md(ref.get('owner'))}`, "
        f"access `{_md(ref.get('access'))}`, "
        f"sin token: {_md(_estado_anonimo(cliente, url_ref))})"
    )
    if ref.get("url"):
        encolar({"servicios": [normalizar_servicio(ref["url"])]})
    if tipo not in TIPOS_CON_DATA:
        return

    datos_item, estado_data = _sondear(cliente, f"{url_ref}/data")
    if datos_item is None:
        lineas.append(f"  - data → {_md(estado_data)}")
        return

    if tipo == "Web Map":
        resumen["webmaps"] += 1
        capas_op = list(datos_item.get("operationalLayers") or [])
        capas_op += list(datos_item.get("tables") or [])
        lineas.append(f"  - capas operacionales: {len(capas_op)}")
        for capa in capas_op:
            url_capa = capa.get("url") or ""
            lineas.append(
                f"    - `{_md(capa.get('title') or capa.get('id'))}` → "
                f"`{_md(url_capa or '(sin url)')}`"
            )

    # Todo item con config (dashboard, app, webmap) puede referenciar otros.
    nuevos_i, nuevos_s = encolar(extraer_referencias(datos_item))
    if nuevos_i or nuevos_s:
        lineas.append(f"  - encola {nuevos_i} item(s) y {nuevos_s} servicio(s) nuevos")


def descubrir(salida: Path, id_app: str = ID_APP) -> dict:
    """Corre el descubrimiento completo y escribe el markdown. Devuelve el resumen."""
    resumen = {
        "item_ids": 0, "webmaps": 0, "servicios": 0, "servicios_ok": 0,
        "servicios_error": 0, "capas": 0, "carpetas_ok": 0, "carpetas_error": 0,
        "errores": [],
    }
    lineas: list[str] = []
    ahora = datetime.now(timezone.utc)

    cliente = ClienteSiname()
    try:
        # Falla temprano y claro si las credenciales no sirven.
        cliente.token()

        lineas += [
            "# SINAME — capas y servicios (descubrimiento autenticado)",
            "",
            f"> Generado el {ahora.strftime('%Y-%m-%d %H:%M UTC')} con "
            "`uv run cli.py siname descubrir`.",
            "> Acceso con **usuario institucional** del portal `gis.minseg.gob.ar`. "
            "El token no se guarda en ningún lado ni figura acá.",
            f"> Token vigente hasta {cliente.expira.strftime('%Y-%m-%d %H:%M UTC') if cliente.expira else '-'}.",
            "",
            "Para cada endpoint se anota qué responde **con token** y qué responde "
            "**sin token** (sonda anónima), o el error exacto si falla.",
            "",
            "## 1. La app de Experience Builder",
            "",
        ]

        # --- 1. item + data de la app -------------------------------------
        url_item = f"{PORTAL}/sharing/rest/content/items/{id_app}"
        item, estado_item = _sondear(cliente, url_item)
        lineas += [
            f"Item `{id_app}`",
            "",
            "| endpoint | con token | sin token |",
            "|---|---|---|",
            f"| `{url_item}` | {_md(estado_item)} | {_md(_estado_anonimo(cliente, url_item))} |",
        ]
        url_data = f"{url_item}/data"
        data, estado_data = _sondear(cliente, url_data)
        lineas.append(
            f"| `{url_data}` | {_md(estado_data)} | {_md(_estado_anonimo(cliente, url_data))} |"
        )
        lineas.append("")

        if item:
            lineas += [
                "| campo | valor |",
                "|---|---|",
                f"| título | {_md(item.get('title'))} |",
                f"| tipo | {_md(item.get('type'))} |",
                f"| owner | {_md(item.get('owner'))} |",
                f"| access | {_md(item.get('access'))} |",
                f"| creado | {_fecha_arcgis(item.get('created'))} |",
                f"| modificado | {_fecha_arcgis(item.get('modified'))} |",
                f"| descripción | {_md(item.get('snippet') or item.get('description'))} |",
                "",
            ]
        else:
            resumen["errores"].append(f"item de la app: {estado_item}")

        # --- referencias del JSON de la app -------------------------------
        referencias = extraer_referencias(data or {})
        item_ids = [i for i in referencias["item_ids"] if i != id_app.lower()]
        servicios = list(referencias["servicios"])
        resumen["item_ids"] = len(item_ids)
        lineas += [
            "### Referencias encontradas en la config de la app",
            "",
            f"- `itemId` distintos: **{len(item_ids)}**",
            f"- URLs de servicio distintas: **{len(servicios)}**",
            f"- otras URLs (`url`/`portalUrl` que no son servicios): "
            f"**{len(referencias['otras_urls'])}**",
            "",
        ]
        for i in item_ids:
            lineas.append(f"- item `{i}`")
        for u in referencias["otras_urls"]:
            lineas.append(f"- otra URL `{_md(u)}`")
        lineas.append("")

        # --- 2. items referenciados (recorrido en cascada) -----------------
        # La app es una cáscara que embebe dashboards, y cada dashboard
        # referencia webmaps y capas: hay que seguir la cadena, no un solo nivel.
        lineas += [
            "## 2. Items referenciados (cascada app → dashboards → webmaps → capas)",
            "",
        ]
        # Dos colas que se alimentan entre sí: un dashboard descubre servicios y
        # una tabla catálogo descubre dashboards. Se drenan hasta agotarse.
        lineas_items: list[str] = []
        lineas_servicios: list[str] = []
        pend_items = list(item_ids)
        pend_servicios = list(servicios)
        vistos_items = {id_app.lower()}
        vistos_servicios: set[str] = set()

        def encolar(referencias: dict) -> tuple[int, int]:
            nuevos_i = [i for i in referencias.get("item_ids", [])
                        if i not in vistos_items and i not in pend_items]
            nuevos_s = [s for s in referencias.get("servicios", [])
                        if s not in vistos_servicios and s not in pend_servicios]
            pend_items.extend(nuevos_i)
            pend_servicios.extend(nuevos_s)
            return len(nuevos_i), len(nuevos_s)

        while (pend_items and len(vistos_items) <= MAX_ITEMS) or (
            pend_servicios and len(vistos_servicios) < MAX_SERVICIOS
        ):
            if pend_items and len(vistos_items) <= MAX_ITEMS:
                identificador = pend_items.pop(0)
                if identificador in vistos_items:
                    continue
                vistos_items.add(identificador)
                _recorrer_item(cliente, identificador, lineas_items, resumen, encolar)
                continue

            url_srv = pend_servicios.pop(0)
            if url_srv in vistos_servicios:
                continue
            vistos_servicios.add(url_srv)
            encolar(_inspeccionar_servicio(cliente, url_srv, lineas_servicios, resumen))

        resumen["item_ids"] = len(vistos_items) - 1
        resumen["servicios"] = len(vistos_servicios)
        lineas += lineas_items
        lineas += [
            "",
            "## 3. Servicios referenciados",
            "",
            f"{len(vistos_servicios)} servicios distintos "
            "(los que descubrieron la app, los dashboards y los webmaps).",
        ]
        lineas += lineas_servicios
        lineas.append("")

        # --- 4. carpetas cerradas ----------------------------------------
        lineas += [
            "## 4. Carpetas del ArcGIS Server",
            "",
            "Las tres carpetas que sin token devuelven `Token Required`.",
            "",
        ]
        for carpeta in CARPETAS_CERRADAS:
            url_carpeta = f"{SERVER}/rest/services/{carpeta}"
            lineas += [f"\n### `{carpeta}`\n",
                       f"- sin token: {_md(_estado_anonimo(cliente, url_carpeta))}"]
            datos_carpeta, estado_carpeta = _sondear(cliente, url_carpeta)
            lineas.append(f"- con token: {_md(estado_carpeta)}")
            if datos_carpeta is None:
                resumen["carpetas_error"] += 1
                resumen["errores"].append(f"carpeta {carpeta}: {estado_carpeta}")
                continue
            resumen["carpetas_ok"] += 1
            servicios_carpeta = list(datos_carpeta.get("services") or [])
            subcarpetas = list(datos_carpeta.get("folders") or [])
            lineas.append(
                f"- servicios: {len(servicios_carpeta)} · subcarpetas: {_md(', '.join(subcarpetas)) or '-'}"
            )
            candidatos: list[str] = []
            for servicio in servicios_carpeta:
                nombre = servicio.get("name") or "?"
                tipo = servicio.get("type") or "?"
                url_srv = f"{SERVER}/rest/services/{nombre}/{tipo}"
                lineas.append(f"  - `{_md(nombre)}` (`{_md(tipo)}`) → `{url_srv}`")
                if parece_evento(nombre) and url_srv not in vistos_servicios:
                    candidatos.append(url_srv)
            if candidatos:
                lineas.append(
                    f"\n**Servicios de esta carpeta que parecen de eventos/cortes "
                    f"({len(candidatos)}, se inspeccionan hasta {MAX_SERVICIOS_CARPETA}):**"
                )
                for url_srv in candidatos[:MAX_SERVICIOS_CARPETA]:
                    _inspeccionar_servicio(cliente, url_srv, lineas, resumen)

        # --- 5. resumen ---------------------------------------------------
        lineas += [
            "",
            "## 5. Resumen",
            "",
            "| métrica | valor |",
            "|---|---|",
            f"| items referenciados | {resumen['item_ids']} |",
            f"| webmaps | {resumen['webmaps']} |",
            f"| servicios inspeccionados | {resumen['servicios_ok'] + resumen['servicios_error']} |",
            f"| servicios que respondieron | {resumen['servicios_ok']} |",
            f"| servicios con error | {resumen['servicios_error']} |",
            f"| capas descriptas | {resumen['capas']} |",
            f"| carpetas cerradas abiertas con token | {resumen['carpetas_ok']}/{len(CARPETAS_CERRADAS)} |",
            "",
            "> Antes de ingerir cualquiera de estas capas: revisar los términos de uso "
            "del portal y el alcance del permiso otorgado a la entidad "
            "(ver `sources/siname/FUENTE.md` y `docs/siname.md` §5).",
            "",
        ]
    finally:
        cliente.cerrar()

    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    resumen["salida"] = str(salida)
    return resumen
