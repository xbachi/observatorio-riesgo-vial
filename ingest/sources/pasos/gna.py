"""Fuente `pasos_gna`: pasos fronterizos de Gendarmeria (portal GIS SINAME).

Capa `Hosted/Pasos_Fronterizos_GNA/FeatureServer/1`, autenticada. Ver FUENTE.md.

Es la unica de las tres que cubre los 99 pasos con coordenadas propias, pero es
la mas **desactualizada**: la marca `actualizacion` mas fresca del 2026-08-15
era del 2026-08-05 (10 dias). Por eso se guarda como `vigencia_desde`: el
dashboard tiene que poder mostrar la antiguedad.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Iterable

from core.modelos import ExtraidoPor, Observacion, Severidad, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import sin_html

from ..siname.cliente import ClienteSiname, consultar_geojson
from .comun import CONFIANZA, fecha_epoch_ms, nombre_canonico, normalizar_nombre_paso, revisar_forma

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "Pasos_Fronterizos_GNA/FeatureServer/1"
)

CAMPOS = (
    "objectid", "nombre", "estado_actual", "nombre_provincia", "pais_limitrofe",
    "motivo_cierre", "cierre_motivo", "observaciones", "actualizacion",
)

# Umbral a partir del cual la observacion se marca como dato viejo en el texto.
DIAS_PARA_AVISAR = 3


class FuentePasosGna(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por paso cerrado."""

    clave = "pasos_gna"
    itera_corredores = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        coleccion = consultar_geojson(cliente, URL_CAPA)
        props = [f.get("properties") or {} for f in coleccion["features"]]
        revisar_forma(props, CAMPOS, "pasos_gna")
        marcas = [p.get("actualizacion") for p in props if p.get("actualizacion")]
        mas_fresca = fecha_epoch_ms(max(marcas), "pasos_gna") if marcas else None
        log.info(
            "pasos_gna: %d pasos, marca mas fresca %s",
            len(props), mas_fresca.isoformat() if mas_fresca else "sin fecha",
        )
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where=1=1",
            contenido_texto=json.dumps(coleccion, ensure_ascii=False),
            content_type="application/json",
            metadatos={
                "capa": URL_CAPA,
                "cantidad_pasos": len(props),
                "actualizacion_mas_fresca": mas_fresca.isoformat() if mas_fresca else None,
            },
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
            for paso in (datos.get("features") or [])
            if (obs := self._observacion(paso)) is not None
        ]
        log.info("pasos_gna: %d observaciones (pasos cerrados)", len(observaciones))
        return observaciones

    def _observacion(self, paso: dict) -> Observacion | None:
        props = paso.get("properties") or {}
        if (props.get("estado_actual") or "").strip().lower() != "cerrado":
            # Abierto no genera evento. La capa no publica demoras.
            return None

        clave = normalizar_nombre_paso(props.get("nombre"))
        if not clave:
            log.warning("pasos_gna: paso sin nombre usable %r, lo salteo", props.get("objectid"))
            return None
        nombre = nombre_canonico(clave)

        # Los tres campos de motivo vienen NULL en los 99 registros (relevado
        # 2026-08-15); se leen igual por si algun dia se cargan.
        motivo = " ".join(
            p for p in (
                sin_html(props.get("motivo_cierre")),
                sin_html(props.get("cierre_motivo")),
                sin_html(props.get("observaciones")),
            ) if p
        ).strip() or None

        actualizacion = fecha_epoch_ms(props.get("actualizacion"), "pasos_gna")
        pais = (props.get("pais_limitrofe") or "").strip() or None
        cabecera = f"{nombre} (frontera con {pais})" if pais else nombre
        partes = ["cerrado segun Gendarmeria Nacional"]
        if motivo:
            partes.append(motivo)
        if actualizacion is not None:
            dias = (datetime.now(timezone.utc) - actualizacion).days
            partes.append(f"dato del {actualizacion.date().isoformat()}")
            if dias >= DIAS_PARA_AVISAR:
                partes.append(f"sin actualizar hace {dias} dias")
        else:
            partes.append("sin fecha de actualizacion")

        return Observacion(
            tipo=TipoEvento.FRONTERA_CERRADA,
            descripcion_original=f"{cabecera}: {' — '.join(partes)}",
            ruta=None,
            localidad=nombre,
            provincia=(props.get("nombre_provincia") or "").strip() or None,
            causa=motivo,
            # Deliberado: `vigencia_desde` es la marca de la capa, no la hora de
            # captura. Asi la antiguedad del dato queda a la vista en el evento.
            vigencia_desde=actualizacion,
            vigencia_hasta=None,
            # Media y no alta: la capa no dice el motivo y suele venir atrasada.
            severidad=Severidad.MEDIA,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=str(props.get("objectid")) if props.get("objectid") is not None else None,
            lat=_lat(paso.get("geometry")),
            lon=_lon(paso.get("geometry")),
        )


def _coords(geometry: dict | None):
    if not geometry or geometry.get("type") != "Point":
        return None
    coords = geometry.get("coordinates") or []
    return coords if len(coords) >= 2 else None


def _lat(geometry: dict | None) -> float | None:
    coords = _coords(geometry)
    return float(coords[1]) if coords else None


def _lon(geometry: dict | None) -> float | None:
    coords = _coords(geometry)
    return float(coords[0]) if coords else None
