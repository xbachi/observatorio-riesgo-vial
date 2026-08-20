"""Fuente `rutas_ra`: estado oficial de rutas con geometria de tramo.

Capa `Hosted/Rutas_RA/FeatureServer/0` del portal GIS del Ministerio de
Seguridad (SINAME), autenticada. Ver FUENTE.md en esta carpeta.

Es la unica fuente que hoy nos da la **traza del tramo afectado** (polilinea),
no un punto: la geometria se guarda tal cual la publica el portal.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from datetime import datetime, timezone
from typing import Iterable

from core.geo import normalizar_ruta
from core.geoservicios import serializar_estable
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto, sentido_en_texto, sin_html

from ..siname.cliente import ClienteSiname, consultar_geojson

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0"
)

# La capa tiene 15.731 tramos: casi todos son la red vial sin novedad, con
# `estado` nulo. Los que tienen estado cargado son los que informan algo.
WHERE = "estado IS NOT NULL"

# Confianza de la extraccion: alta pero no 1.0 porque `estado` viene con
# mayusculas y acentos inconsistentes y `observaciones` es texto libre.
CONFIANZA = 0.9

# `estado` normalizado (minusculas, sin acentos) -> (tipo, severidad).
ESTADOS: dict[str, tuple[TipoEvento, Severidad]] = {
    "corte total": (TipoEvento.CORTE_TOTAL, Severidad.ALTA),
    # "Intransitable" no estaba en el diseño previo pero la capa lo usa (3 de 27
    # tramos el 2026-08-15, todos de la DPV de Mendoza). Es un corte total de
    # hecho: la ruta no se puede transitar. Se mapea igual que "Corte Total".
    "intransitable": (TipoEvento.CORTE_TOTAL, Severidad.ALTA),
    "corte parcial": (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA),
    "transitable con precaucion": (TipoEvento.OTRO, Severidad.BAJA),
}

# Estados que no dicen QUE pasa, solo que hay que ir con cuidado: ahi si vale
# mirar `observaciones` para darle un tipo concreto al evento.
ESTADOS_QUE_MIRAN_EL_TEXTO = {"transitable con precaucion"}

# Orden importante: "nieve con viento blanco" es nieve, no viento.
CAUSAS_EN_TEXTO: tuple[tuple[tuple[str, ...], TipoEvento], ...] = (
    (("nieve", "nevada", "nevando", "hielo", "helada", "viento blanco"), TipoEvento.NIEVE_HIELO),
    (("niebla", "visibilidad", "humo", "neblina"), TipoEvento.VISIBILIDAD_REDUCIDA),
    (("anegam", "anegad", "inundac", "agua sobre", "crecida"), TipoEvento.AGUA_SOBRE_CALZADA),
    (("viento", "zonda", "rafaga"), TipoEvento.VIENTO_FUERTE),
)

JURISDICCIONES = {"ruta nacional": "nacional", "ruta provincial": "provincial"}


def sin_acentos(texto: str | None) -> str:
    """'Transitable con precaución' -> 'transitable con precaucion'."""
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(plano.split()).lower()


def _fecha_epoch_ms(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("rutas_ra: fecha epoch ilegible %r", valor)
        return None


def tipo_por_texto(observaciones: str) -> TipoEvento | None:
    """Tipo concreto si el texto nombra la causa; None si no dice nada util."""
    plano = sin_acentos(observaciones)
    for palabras, tipo in CAUSAS_EN_TEXTO:
        if any(palabra in plano for palabra in palabras):
            return tipo
    return None


def mapear_estado(estado: str | None, observaciones: str) -> tuple[TipoEvento, Severidad]:
    """`estado` de la capa -> (tipo, severidad). Nunca descarta en silencio."""
    clave = sin_acentos(estado)
    if clave not in ESTADOS:
        # Regla dura: un estado nuevo se ingiere igual como `otro` y queda
        # avisado en el log, para enterarnos sin perder el evento.
        log.warning("rutas_ra: estado desconocido %r, lo ingiero como 'otro'", estado)
        return TipoEvento.OTRO, Severidad.BAJA

    tipo, severidad = ESTADOS[clave]
    if clave in ESTADOS_QUE_MIRAN_EL_TEXTO:
        concreto = tipo_por_texto(observaciones)
        if concreto is not None:
            tipo = concreto
    return tipo, severidad


class FuenteRutasRA(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por tramo con estado."""

    clave = "rutas_ra"

    # La capa publica TODOS los tramos con estado cargado, sin ventana temporal.
    # No hay divergencia hoy (medido 2026-08-20: 27 de 27 coinciden con el
    # portal), pero el cierre por ausencia igual hace falta: la fuente sólo
    # emite por tramo con `estado IS NOT NULL`, así que un tramo al que le
    # borran el estado desaparece del snapshot sin generar nada, y hasta ahora
    # el único que lo cerraba era `marcar_vencidos` con su regla de horas. Es
    # el mismo agujero que en `pasos_gna`, sin haberse manifestado todavía.
    es_snapshot = True
    itera_corredores = False  # la capa es nacional, se baja entera una sola vez

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        coleccion = consultar_geojson(cliente, URL_CAPA, where=WHERE)
        cantidad = len(coleccion["features"])
        log.info("rutas_ra: %d tramos con estado cargado", cantidad)
        # Orden estable por `fid` (el OID real y unico de la capa, no
        # `objectid` — ver la nota en `extraer`): ver `serializar_estable`.
        texto = serializar_estable(
            coleccion, clave=lambda f: (f.get("properties") or {}).get("fid")
        )
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where={WHERE}",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={"capa": URL_CAPA, "where": WHERE, "cantidad_tramos": cantidad},
        )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        observaciones = [
            obs
            for tramo in (datos.get("features") or [])
            if (obs := self._observacion(tramo)) is not None
        ]
        log.info("rutas_ra: %d observaciones", len(observaciones))
        return observaciones

    def _observacion(self, tramo: dict) -> Observacion | None:
        props = tramo.get("properties") or {}
        observaciones = sin_html(props.get("observaciones"))
        tipo, severidad = mapear_estado(props.get("estado"), observaciones)

        etiqueta_tipo = (props.get("tipo") or "").strip()
        numero = (props.get("nrotext") or "").strip()
        if not numero and isinstance(props.get("nro"), (int, float)):
            numero = str(int(props["nro"]))
        ruta = normalizar_ruta(f"{etiqueta_tipo} {numero}".strip()) if numero else None
        jurisdiccion = JURISDICCIONES.get(sin_acentos(etiqueta_tipo))

        # Regla dura del proyecto: los km salen del texto o no salen (CLAUDE.md).
        km_desde, km_hasta = kms_en_texto(observaciones)

        estado_publicado = (props.get("estado") or "?").strip()
        cabecera = " ".join(p for p in (ruta, "—", estado_publicado.upper()) if p)
        descripcion = f"{cabecera}: {observaciones}" if observaciones else cabecera

        # `objectid` NO es unico en esta capa (el 2026-08-15, 27 tramos traian
        # 25 objectids distintos: p. ej. el 1521 aparece dos veces con estados
        # distintos). El OID real de la capa es `fid`, y ese si es unico.
        id_externo = props.get("fid")

        return Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            ruta=ruta,
            jurisdiccion=jurisdiccion,
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido_en_texto(observaciones),
            # La capa no publica localidad ni provincia: no se inventan.
            localidad=None,
            provincia=None,
            causa=observaciones or None,
            # `last_edited_date` es cuando se edito la fila de la capa, o sea
            # cuando se PUBLICO el parte: no dice cuando empezo el corte. Va a
            # `publicado_en` y `ocurrido_desde` queda en None (nunca se infiere).
            # `vigencia_desde` se mantiene por compatibilidad con el dashboard
            # (deprecado, ver migracion 022).
            vigencia_desde=_fecha_epoch_ms(props.get("last_edited_date")),
            # La capa no dice hasta cuando: lo cierra `marcar_vencidos`.
            vigencia_hasta=None,
            publicado_en=_fecha_epoch_ms(props.get("last_edited_date")),
            naturaleza_ventana=NaturalezaVentana.DESCONOCIDA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=str(id_externo) if id_externo is not None else None,
            geom_wkt=self._geometria(tramo.get("geometry")),
        )

    @staticmethod
    def _geometria(geometry: dict | None) -> str | None:
        """GeoJSON -> WKT (`LINESTRING` / `MULTILINESTRING`). None si no sirve."""
        if not geometry or not geometry.get("coordinates"):
            return None
        from shapely.geometry import shape

        try:
            forma = shape(geometry)
        except Exception:
            log.warning("rutas_ra: geometria ilegible %r", str(geometry)[:120])
            return None
        if forma.is_empty:
            return None
        return forma.wkt
