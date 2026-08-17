"""Fuente `inpres`: últimos sismos determinados por el Instituto Nacional de
Prevención Sísmica.

Ver FUENTE.md para el contrato exacto del feed (que NO es el anunciado en la
tarea original: ver ahí la investigación).

Decisión de diseño (la misma que `ana`/`clima`): un sismo NO es un hecho vial
reportado ni una observación, es una MEDICIÓN. `extraer()` devuelve siempre
`[]` y las filas se escriben en `sismos` desde `persistir_extra(cur, doc)`. La
señal "sismo cerca de un tramo" para el motor de probabilidad es trabajo
posterior (no de esta fuente): acá sólo se ingiere y se guarda.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Iterable

from core.http import cliente
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

CLAVE = "inpres"

# Contrato observado el 2026-08-17 (ver FUENTE.md): NO es el RSS
# `rss/ultimos50.xml` (404) ni la página `sismologia/xultimos` (HTML con una
# tabla vacía que un script de cliente llena por AJAX). El dato real está en
# el XML que ese script pide con `cargarXMLDoc('../mapa/sismos.xml')`.
URL_DATOS = "https://www.inpres.gob.ar/mapa/sismos.xml"

# `color_link` del XML: "f00" (rojo, #FF0000) es "sismo sentido en territorio
# argentino" según la leyenda de la página `xultimos`. El resto ("000",
# default) no está marcado como sentido. La leyenda también distingue
# "revisado por un sismólogo" (#2A0000), que no se vio en la muestra real y
# que el esquema de esta migración no pide capturar.
COLORES_SENTIDO = {"f00", "ff0000"}

RANGO_LAT = (-90.0, 0.0)
RANGO_LON = (-180.0, -30.0)


class ErrorInpres(RuntimeError):
    """Error no recuperable al bajar el feed de INPRES."""


def _texto(nodo, etiqueta: str) -> str | None:
    hijo = nodo.find(etiqueta)
    if hijo is None or hijo.text is None:
        return None
    texto = hijo.text.strip()
    return texto or None


def _a_float(texto: str | None) -> float | None:
    if texto is None:
        return None
    try:
        return float(texto)
    except ValueError:
        return None


def _ocurrido_en(id_sismo: str) -> datetime:
    """`idSismo` (`AAAAMMDDHHMMSS`) es la marca UTC del sismo.

    Verificado contra `<fecha>`/`<hora>` (hora LOCAL, sin año) de la misma
    muestra: `idSismo=20260817141121` (14:11 UTC) empareja con
    `fecha=17/08 hora=11:11` (11:11 ART = 14:11 UTC, UTC-3). `fecha`/`hora` no
    se usan como fuente de tiempo porque no traen año y son redundantes; se
    los ignora en vez de inventar un año a partir de "hoy".
    """
    return datetime.strptime(id_sismo, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


def parsear_sismos(xml_texto: str) -> list[dict]:
    """XML de INPRES -> lista de sismos. Tolerante a un ítem malformado.

    Un ítem sin `idSismo`, con fecha ilegible o con lat/lon fuera de rango se
    saltea (y se loguea) en vez de romper la corrida entera: el resto de los
    ítems sí son buenos y perderlos todos por uno malo sería peor que la falla
    que se evita.
    """
    if not xml_texto or not xml_texto.strip():
        return []
    try:
        raiz = ET.fromstring(xml_texto)
    except ET.ParseError as exc:
        raise ErrorInpres(f"INPRES devolvió XML inválido: {exc}") from exc

    filas: list[dict] = []
    for item in raiz.findall(".//item"):
        id_sismo = _texto(item, "idSismo")
        if not id_sismo or not re.fullmatch(r"\d{14}", id_sismo):
            log.warning("inpres: item sin idSismo válido, se saltea: %r", id_sismo)
            continue
        try:
            ocurrido_en = _ocurrido_en(id_sismo)
        except ValueError:
            log.warning("inpres: idSismo %r no es una fecha válida, se saltea", id_sismo)
            continue

        lat = _a_float(_texto(item, "latitud"))
        lon = _a_float(_texto(item, "longitud"))
        if lat is not None and not (RANGO_LAT[0] <= lat <= RANGO_LAT[1]):
            log.warning("inpres %s: latitud fuera de rango (%s), se descarta", id_sismo, lat)
            lat = None
        if lon is not None and not (RANGO_LON[0] <= lon <= RANGO_LON[1]):
            log.warning("inpres %s: longitud fuera de rango (%s), se descarta", id_sismo, lon)
            lon = None

        magnitud = _a_float(_texto(item, "mg"))
        profundidad = _a_float(_texto(item, "prof"))
        color = (_texto(item, "color_link") or "").strip().lower()

        filas.append(
            {
                "id_externo": id_sismo,
                "ocurrido_en": ocurrido_en,
                "lat": lat,
                "lon": lon,
                "magnitud": magnitud,
                "profundidad_km": profundidad,
                "lugar": _texto(item, "prov"),
                "sentido": color in COLORES_SENTIDO,
            }
        )
    return filas


SQL_UPSERT = f"""
INSERT INTO sismos (
    fuente, id_externo, ocurrido_en, lat, lon, geom,
    magnitud, profundidad_km, lugar, sentido, capturado_en
) VALUES (
    %s, %s, %s, %s, %s,
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END,
    %s, %s, %s, %s, {SQL_CAPTURADO_EN}
)
ON CONFLICT (fuente, id_externo) DO UPDATE SET
    magnitud       = EXCLUDED.magnitud,
    profundidad_km = EXCLUDED.profundidad_km,
    lat            = EXCLUDED.lat,
    lon            = EXCLUDED.lon,
    geom           = EXCLUDED.geom,
    lugar          = EXCLUDED.lugar,
    sentido        = EXCLUDED.sentido,
    capturado_en   = EXCLUDED.capturado_en
    WHERE sismos.magnitud IS DISTINCT FROM EXCLUDED.magnitud
       OR sismos.profundidad_km IS DISTINCT FROM EXCLUDED.profundidad_km
RETURNING (xmax = 0) AS insertada
"""


class FuenteInpres(FuenteBase):
    """Últimos sismos del INPRES. Medición pura: no genera `observations`/`events`."""

    clave = CLAVE
    itera_corredores = False

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        with cliente(self.clave, follow_redirects=True) as http:
            respuesta = http.get(URL_DATOS)
            respuesta.raise_for_status()
            texto = respuesta.text

        yield DocumentoCrudo(
            url=URL_DATOS,
            contenido_texto=texto,
            content_type="application/xml",
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un sismo no es un hecho vial reportado: va a `sismos`, no a `events`."""
        return []

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        if not doc.contenido_texto:
            return {"encontrados": 0, "nuevos": 0, "repetidos": 0}
        try:
            filas = parsear_sismos(doc.contenido_texto)
        except ErrorInpres:
            log.exception("inpres: no se pudo parsear el feed")
            return {"encontrados": 0, "nuevos": 0, "repetidos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(filas)
            return {"encontrados": len(filas), "nuevos": 0, "repetidos": 0}

        nuevos = 0
        for f in filas:
            cur.execute(
                SQL_UPSERT,
                (
                    self.clave, f["id_externo"], f["ocurrido_en"], f["lat"], f["lon"],
                    f["lat"], f["lon"], f["lon"], f["lat"],
                    f["magnitud"], f["profundidad_km"], f["lugar"], f["sentido"],
                ),
            )
            if cur.fetchone() is not None:
                nuevos += 1
        repetidos = len(filas) - nuevos
        log.info("inpres: %d sismos (%d nuevos/actualizados, %d sin cambios)",
                  len(filas), nuevos, repetidos)
        return {"encontrados": len(filas), "nuevos": nuevos, "repetidos": repetidos}

    @staticmethod
    def _imprimir_dry_run(filas: list[dict]) -> None:
        print(f"\n[dry-run] sismos: {len(filas)} ítems")
        for f in filas[:5]:
            print(
                f"  {f['id_externo']} {f['ocurrido_en'].isoformat()} "
                f"mg={f['magnitud']} prof={f['profundidad_km']}km "
                f"lat={f['lat']} lon={f['lon']} lugar={f['lugar']} sentido={f['sentido']}"
            )
        if len(filas) > 5:
            print(f"  ... y {len(filas) - 5} más")
