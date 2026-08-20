"""Helpers CAP 1.2 compartidos por `sources/shn/cap.py` y `sources/smn_cap/fuente.py`.

Solo lo que las dos fuentes hacen IGUAL: el polígono `"lat,lon lat,lon ..."`
de `<cap:polygon>` (CAP publica lat,lon; WKT/GeoJSON quieren lon,lat -- el
error clásico de esta conversión es no invertir el par, y no se ve: un
polígono con los ejes al revés cae en el océano Índico y el evento
simplemente nunca intersecta una ruta, sin ningún error) y el parseo de una
fecha ISO 8601 con offset.

Todo lo que es ESPECIFICO de cada organismo (vocabulario de `msgType`,
detección del centinela del SHN, `certainty`/`severity` del SMN, RFC 822
para el `pubDate` del RSS) se queda en cada fuente: no hay ganancia en
mezclarlo acá, y forzarlo sería inventar una capa de indirección que ninguna
de las dos necesita.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

# CAP 1.2 (OASIS). Ninguna de las dos fuentes ata el parseo a este namespace
# a propósito -- los boletines reales vienen con prefijos y hojas de estilo
# que varían, así que el parseo es namespace-agnóstico por nombre local (ver
# `sources/shn/cap.py:_local` y `sources/smn_cap/fuente.py:_nombre_local`).
# Queda documentado acá como referencia del estándar que se está leyendo.
NS_CAP_1_2 = "urn:oasis:names:tc:emergency:cap:1.2"


def poligono_cap_a_geojson(texto: str | None) -> dict | None:
    """`<cap:polygon>` (`"lat,lon lat,lon ..."`) -> GeoJSON `Polygon`, o `None`.

    **Fail-closed a propósito** (regla del proyecto: nunca inferir
    ubicación): con menos de 3 puntos, una coordenada no numérica o fuera de
    rango (`-90..90` / `-180..180`) devuelve `None` en vez de un polígono
    recortado o un punto solo. CAP exige el anillo cerrado (primer punto ==
    último); si viene abierto se cierra acá, que es determinista y no
    inventa información.
    """
    if not texto or not texto.strip():
        return None

    puntos: list[tuple[float, float]] = []
    for par in texto.split():
        trozos = par.split(",")
        if len(trozos) != 2:
            return None
        try:
            lat, lon = float(trozos[0]), float(trozos[1])
        except ValueError:
            return None
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return None
        puntos.append((lon, lat))

    # Se cierra ANTES de contar: un anillo necesita 3 vértices distintos más
    # el cierre, y un triángulo abierto (3 puntos) es válido, solo le falta
    # el punto de cierre que se agrega acá mismo.
    if len(puntos) < 3:
        return None
    if puntos[0] != puntos[-1]:
        puntos.append(puntos[0])

    return {"type": "Polygon", "coordinates": [[[lon, lat] for lon, lat in puntos]]}


def poligono_cap_a_wkt(texto: str | None) -> str | None:
    """`poligono_cap_a_geojson` -> WKT `POLYGON((lon lat, ...))`, o `None`."""
    geojson = poligono_cap_a_geojson(texto)
    if geojson is None:
        return None
    anillo = geojson["coordinates"][0]
    interior = ", ".join(f"{lon:.6f} {lat:.6f}" for lon, lat in anillo)
    return f"POLYGON(({interior}))"


def fecha_cap(valor: str | None) -> datetime | None:
    """ISO 8601 con offset (lo que CAP exige para `sent`/`onset`/`expires`).

    Devuelve `None` ante cualquier cosa que no parsee, sin loguear: cada
    fuente decide si eso es una anomalía que hay que avisar (`shn`, cuyo
    `sent` no tiene otro formato posible) o un paso esperado de una cascada
    más amplia (`smn_cap`, que después intenta RFC 822 para el `pubDate`
    del RSS).
    """
    if not valor:
        return None
    limpio = " ".join(str(valor).split()).strip()
    if not limpio:
        return None
    try:
        return datetime.fromisoformat(limpio.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# CAP 1.2 DE SALIDA
# ---------------------------------------------------------------------------
# Lo de arriba PARSEA CAP ajeno. Lo de abajo EMITE CAP propio, y son dos cosas
# distintas que comparten namespace y nada mas.
#
# Por que un serializador y no una tabla nueva: el CAP no agrega ni una
# afirmacion al modelo. Es una PROYECCION del cuerpo que `core/alertas.py` ya
# congela en `alertas.cuerpo` (migracion 060), en el formato que un organismo
# sabe leer. Por eso es funcion pura, sin I/O y sin columna: se puede regenerar
# de la fila guardada en cualquier momento y siempre da lo mismo. Guardarlo
# seria tener dos copias de la misma verdad y una forma de que divergieran.
#
# QUE NO HACE, a proposito:
#   * no INFIERE nada que el cuerpo no diga (regla del proyecto);
#   * no lee la base: la geometria y los ids de tramo entran por parametro,
#     porque el que llama ya los tiene y meterle una consulta adentro
#     convertiria una funcion testeable en un integration test;
#   * no se sirve desde la web. Duplicar este mapeo en TypeScript seria tener
#     dos definiciones del mismo estandar; y guardarlo en una columna nueva
#     rompe la regla de arriba. Sale por CLI (`cli.py alertas cap`). Ver
#     `docs/cap_salida.md`.

# `category` de CAP 1.2 por fenomeno del motor. CAP no tiene una categoria
# "corte de ruta": `Transport` es lo mas cercano y es lo que corresponde a un
# bloqueo o un conflicto sobre la calzada. Lo que NO esta en el diccionario cae
# en `Other` y no en `Met`: adivinar la categoria de un fenomeno desconocido es
# exactamente el tipo de inferencia que el proyecto no hace.
CATEGORIA_POR_FENOMENO = {
    "lluvia": "Met",
    "viento": "Met",
    "nieve": "Met",
    "visibilidad": "Met",
    "crecida": "Met",
    "fuego": "Fire",
    "bloqueo": "Transport",
    "conflicto": "Transport",
    "cierre_confirmado": "Transport",
    "reporte_vial": "Transport",
    "sismo": "Geo",
    "volcan": "Geo",
    "tasa_base": "Other",
}

# `urgency` por horizonte de la ventana. Es el unico eje donde el mapeo es
# mecanico: cuanto falta para que el hecho pueda pasar.
URGENCY_POR_VENTANA = {6: "Immediate", 12: "Expected", 24: "Expected", 72: "Expected", 168: "Future"}

SEVERITY_POR_ESTADO = {"CRITICAL": "Extreme", "WATCH": "Severe"}


def _texto(padre: ET.Element, etiqueta: str, valor) -> ET.Element:
    hijo = ET.SubElement(padre, etiqueta)
    hijo.text = "" if valor is None else str(valor)
    return hijo


def _parametro(padre: ET.Element, nombre: str, valor) -> None:
    """`<parameter>` de CAP: el cajon de lo que el estandar no modela.

    Todo lo que va aca es informacion NUESTRA que CAP no tiene donde poner
    (si esta corroborada, con que version de reglas se calculo). Va como
    parametro y no disfrazada de campo estandar, que seria decirle al receptor
    que un numero propio es una magnitud del estandar.
    """
    p = ET.SubElement(padre, "parameter")
    _texto(p, "valueName", nombre)
    _texto(p, "value", valor)


def _iso(valor) -> str:
    """CAP exige ISO 8601 CON offset. Un `sent` sin zona no es valido.

    Las cadenas NO pasan de largo, y esa es la parte que importa: el cuerpo que
    llega desde `alertas.cuerpo` (jsonb) trae las fechas como texto y Postgres
    las serializa con espacio en vez de `T` (`"2026-08-20 16:12:12+00:00"`).
    Eso NO es `xs:dateTime` y el XSD lo rechaza — medido contra el esquema de
    OASIS con una alerta real. Se reparsea y se vuelve a emitir, con lo cual el
    XML sale igual venga el cuerpo del motor o de la base.

    Sin zona se levanta `ValueError` en vez de emitir una hora ambigua: un
    receptor la interpretaria en SU zona y serian 3 h de corrimiento sin ningun
    error visible.
    """
    if valor is None:
        return ""
    if not isinstance(valor, datetime):
        crudo = " ".join(str(valor).split()).strip()
        if not crudo:
            return ""
        try:
            valor = datetime.fromisoformat(crudo.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"CAP exige ISO 8601 con offset, llego {crudo!r}") from exc
    if valor.tzinfo is None:
        raise ValueError("CAP exige offset: una fecha sin zona no se serializa")
    return valor.isoformat(timespec="seconds")


def msg_type_cap(cuerpo: dict) -> str:
    """`Alert` / `Update` / `Cancel` a partir del cambio de estado.

    Es la pieza que hace que una secuencia de avisos sobre el MISMO episodio se
    lea como una sola conversacion en el receptor y no como tres alertas
    distintas. Sin `Update`/`references`, un organismo que recibe tres CAP del
    mismo temporal tiene que adivinar cual es el vigente.

    `Cancel` es el caso que importa y el que no se puede improvisar: significa
    "lo que te dije antes ya no vale". Se emite solo cuando el estado BAJA
    respecto del previo. Un ascenso es `Update`, y una primera vez es `Alert`.
    """
    previo = cuerpo.get("estado_previo")
    if previo is None or str(previo).upper() in {"", "NONE", "NULL"}:
        return "Alert"
    orden = {"INFO": 0, "WATCH": 1, "WARNING": 2, "CRITICAL": 3}
    actual = orden.get(str(cuerpo.get("estado") or "").upper())
    anterior = orden.get(str(previo).upper())
    if actual is not None and anterior is not None and actual < anterior:
        return "Cancel"
    return "Update"


def certainty_cap(cuerpo: dict) -> str:
    """`Observed` NO es un umbral de probabilidad: es que alguien lo vio.

    Solo un cierre confirmado por una autoridad vial da `Observed`. Un 0,95 del
    modelo sigue siendo `Likely`, por alto que sea: confundir una probabilidad
    alta con una observacion es exactamente el error que este proyecto no
    comete en ninguna de sus tres capas.

    `probabilidad_max` ausente NO es 0: da `Unknown`, que es lo que significa.
    """
    if cuerpo.get("cierre_confirmado_por_autoridad"):
        return "Observed"
    p = cuerpo.get("probabilidad_max")
    if p is None:
        return "Unknown"
    p = float(p)
    if p >= 0.7:
        return "Likely"
    if p >= 0.4:
        return "Possible"
    return "Unlikely"


def serializar_alerta_cap(
    cuerpo: dict,
    *,
    sender: str,
    identifier: str,
    referencia: str | None = None,
    poligono: list[tuple[float, float]] | None = None,
    tramo_ids: list[int] | None = None,
    prueba: bool = False,
) -> str:
    """Una alerta del observatorio como XML CAP 1.2 (OASIS).

    `cuerpo` es lo que devuelve `core.alertas.cuerpo_de_alerta` (y lo que queda
    congelado en `alertas.cuerpo`). `poligono` es la traza del grupo en
    **(lon, lat)** —el orden de GeoJSON/PostGIS—: se invierte aca a lat,lon, que
    es lo que CAP publica, y el anillo se cierra si viene abierto. Es el mismo
    par invertido que `poligono_cap_a_geojson` deshace al leer, y el mismo error
    silencioso si se olvida.

    `scope` es **Private** siempre: esto es un observatorio interno y un CAP
    `Public` es una declaracion de que el aviso esta destinado a difusion
    general. No lo esta.

    `status` es `Test` con `prueba=True` (el `--dry-run` del CLI). Un CAP de
    prueba marcado `Actual` es la forma mas rapida de que un receptor actue
    sobre algo que nunca ocurrio.
    """
    alerta = ET.Element("alert", {"xmlns": NS_CAP_1_2})

    # El ORDEN de los hijos es normativo en CAP 1.2 (el XSD usa `sequence`):
    # un documento con los mismos elementos en otro orden no valida.
    _texto(alerta, "identifier", identifier)
    _texto(alerta, "sender", sender)
    _texto(alerta, "sent", _iso(cuerpo.get("emitida_en")))
    _texto(alerta, "status", "Test" if prueba else "Actual")
    _texto(alerta, "msgType", msg_type_cap(cuerpo))
    _texto(alerta, "scope", "Private")
    if referencia:
        # `references` es `sender,identifier,sent` del mensaje anterior. Se
        # recibe ya armado porque quien consulta la alerta previa es el que
        # tiene la base delante.
        _texto(alerta, "references", referencia)

    info = ET.SubElement(alerta, "info")
    _texto(info, "language", "es-AR")

    fenomenos = list(cuerpo.get("fenomenos") or [])
    categorias = []
    for f in fenomenos:
        cat = CATEGORIA_POR_FENOMENO.get(str(f), "Other")
        if cat not in categorias:
            categorias.append(cat)
    # CAP exige al menos una `category`. Sin fenomenos el aviso sigue siendo
    # sobre la calzada: `Transport`, que es lo que el grupo describe.
    for cat in categorias or ["Transport"]:
        _texto(info, "category", cat)

    _texto(info, "event", ", ".join(fenomenos) or str(cuerpo.get("estado") or "amenaza vial"))
    _texto(info, "urgency", URGENCY_POR_VENTANA.get(int(cuerpo.get("ventana_horas") or 24), "Unknown"))
    _texto(info, "severity", SEVERITY_POR_ESTADO.get(str(cuerpo.get("estado") or "").upper(), "Moderate"))
    _texto(info, "certainty", certainty_cap(cuerpo))

    if cuerpo.get("desde"):
        _texto(info, "onset", _iso(cuerpo["desde"]))
    if cuerpo.get("expira_en"):
        _texto(info, "expires", _iso(cuerpo["expira_en"]))
    _texto(info, "senderName", sender)
    if cuerpo.get("titulo"):
        _texto(info, "headline", cuerpo["titulo"])

    # La descripcion es EXACTAMENTE el texto que ve el operador en el CLI y en
    # el webhook. Escribir un resumen distinto para el CAP seria mantener dos
    # redacciones de la misma alerta y garantizar que alguna quede vieja.
    from core.alertas import texto_de_alerta

    _texto(info, "description", texto_de_alerta(cuerpo))

    _parametro(info, "corroborada", "true" if cuerpo.get("corroborada") else "false")
    if cuerpo.get("riesgo_max") is not None:
        _parametro(info, "riesgo_max", cuerpo["riesgo_max"])
    _parametro(info, "probabilidad_max", cuerpo.get("probabilidad_max"))
    _parametro(info, "version_reglas", cuerpo.get("version_reglas"))
    _parametro(info, "ventana_horas", cuerpo.get("ventana_horas"))
    # La leyenda viaja en el CAP por la misma razon que viaja en el webhook:
    # una ausencia de alerta no autoriza el despacho, y el que recibe esto por
    # un canal automatico es justamente el que no tiene el dashboard delante.
    if cuerpo.get("leyenda"):
        _parametro(info, "leyenda", cuerpo["leyenda"])
    for v in cuerpo.get("verificacion_humana") or []:
        _parametro(
            info,
            "verificado_por",
            f"{v.get('verificado_por')} · {v.get('consecuencia')} · {_iso(v.get('verificado_en'))}",
        )

    area = ET.SubElement(info, "area")
    km_desde = cuerpo.get("km_desde")
    km_hasta = cuerpo.get("km_hasta")
    _texto(
        area,
        "areaDesc",
        f"{cuerpo.get('ruta') or 'ruta sin identificar'} km "
        f"{float(km_desde):.0f}–{float(km_hasta):.0f}"
        if km_desde is not None and km_hasta is not None
        else str(cuerpo.get("ruta") or "ruta sin identificar"),
    )

    if poligono:
        puntos = list(poligono)
        if len(puntos) >= 3:
            if puntos[0] != puntos[-1]:
                puntos.append(puntos[0])
            _texto(
                area,
                "polygon",
                " ".join(f"{lat:.6f},{lon:.6f}" for lon, lat in puntos),
            )

    # `geocode` con `valueName=tramo_id`: la unidad espacial estable del
    # proyecto (`red_vial`). Es lo que permite que el receptor vuelva a
    # preguntarnos por el mismo tramo dentro de un mes; los km de un CAP suelto
    # no identifican nada.
    for tramo_id in tramo_ids or []:
        g = ET.SubElement(area, "geocode")
        _texto(g, "valueName", "tramo_id")
        _texto(g, "value", tramo_id)

    ET.indent(alerta, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        alerta, encoding="unicode"
    )


__all__ = [
    "CATEGORIA_POR_FENOMENO",
    "NS_CAP_1_2",
    "SEVERITY_POR_ESTADO",
    "URGENCY_POR_VENTANA",
    "certainty_cap",
    "fecha_cap",
    "msg_type_cap",
    "poligono_cap_a_geojson",
    "poligono_cap_a_wkt",
    "serializar_alerta_cap",
]
