"""Fuente `pasos_gna`: pasos fronterizos de Gendarmeria (portal GIS SINAME).

Capa `Hosted/Pasos_Fronterizos_GNA/FeatureServer/1`, autenticada. Ver FUENTE.md.

**Esto es un padron, no un parte de novedades.** La capa trae los 99 pasos del
pais con un `estado_actual` y una marca `actualizacion` POR REGISTRO, que es la
ultima vez que alguien toco esa fila. El 2026-08-15, 81 de los 99 registros
tenian marca del 4 o 5 de agosto (un refresco masivo, que incluye a los 38
abiertos) y 17 seguian con marca de 2021-2022. Un "cerrado" con marca de 2021
no dice "cerrado desde 2021": dice "nadie toca esta fila desde 2021".

De ahi los dos filtros de esta fuente:

1. **Regimen del paso** (`comun.cierre_es_estado_normal`): si el padron del
   Ministerio de Seguridad declara que el paso no abre nunca, o que este mes
   esta en su tramo `off`, el cierre es el estado normal y no se emite.
2. **Frescura del registro** (`DIAS_DATO_VIGENTE`): un registro que GNA no
   toca hace meses no es una afirmacion operativa vigente.

Lo que si se emite lleva la fecha del parte en `publicado_en` (no en
`vigencia_desde`, que ademas esta deprecado): asi la antiguedad del dato viaja
con el dato hasta el dashboard, que la muestra como "parte del X (hace N d)",
en vez de quedar escondida en el texto del resumen.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Iterable

from core.geoservicios import serializar_estable
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import sin_html

from ..siname.cliente import ClienteSiname, consultar_geojson
from .comun import (
    CONFIANZA,
    cierre_es_estado_normal,
    fecha_epoch_ms,
    nombre_canonico,
    normalizar_nombre_paso,
    regimen_paso,
    revisar_forma,
)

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

# Un registro que GNA no toca hace mas de esto no es una afirmacion operativa
# vigente: es una fila dormida del padron. El corte cae en un hueco enorme de
# los datos reales (2026-08-15: el registro no estructural mas viejo que se
# conserva tiene 31 dias; el mas nuevo que se descarta, 1.508). O sea que el
# valor exacto no cambia el resultado de hoy; 90 dias es el orden de magnitud
# de "GNA no miro esta fila en un trimestre".
DIAS_DATO_VIGENTE = 90


class FuentePasosGna(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por paso cerrado."""

    clave = "pasos_gna"
    itera_corredores = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        # Desglose de la corrida: por que no se emitio cada cierre. Va al log y
        # a `ingestion_runs.nota`, que no se borra nunca: descartar en silencio
        # seria tapar el problema en vez de dejarlo medido.
        self._descartados: Counter[str] = Counter()
        self._emitidos: Counter[str] = Counter()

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
        # Orden estable por `objectid`: ver `serializar_estable`.
        texto = serializar_estable(
            coleccion, clave=lambda f: (f.get("properties") or {}).get("objectid")
        )
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where=1=1",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={
                "capa": URL_CAPA,
                "cantidad_pasos": len(props),
                "actualizacion_mas_fresca": mas_fresca.isoformat() if mas_fresca else None,
            },
        )

    def finalizar(self) -> None:
        if self._descartados:
            log.info("pasos_gna: cierres NO emitidos -> %s", self.desglose())
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    def desglose(self) -> str:
        """Una linea con cuantos cierres se emitieron y cuantos no, y por que."""
        emitidos = sum(self._emitidos.values())
        partes = [
            f"{emitidos} emitidos "
            f"({', '.join(f'{n} {r}' for r, n in sorted(self._emitidos.items())) or 'ninguno'})"
        ]
        if self._descartados:
            partes.append(
                "descartados: "
                + ", ".join(f"{n} {m}" for m, n in sorted(self._descartados.items()))
            )
        return "; ".join(partes)

    def nota(self) -> str | None:
        if not self._emitidos and not self._descartados:
            return None
        return f"cierres GNA: {self.desglose()}"

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        self._descartados = Counter()
        self._emitidos = Counter()
        observaciones = [
            obs
            for paso in (datos.get("features") or [])
            if (obs := self._observacion(paso)) is not None
        ]
        log.info(
            "pasos_gna: %d observaciones (pasos cerrados). %s",
            len(observaciones), self.desglose(),
        )
        return observaciones

    def _observacion(self, paso: dict) -> Observacion | None:
        props = paso.get("properties") or {}
        if (props.get("estado_actual") or "").strip().lower() != "cerrado":
            # Abierto no genera evento. La capa no publica demoras.
            return None

        clave = normalizar_nombre_paso(props.get("nombre"))
        if not clave:
            log.warning("pasos_gna: paso sin nombre usable %r, lo salteo", props.get("objectid"))
            self._descartados["sin nombre usable"] += 1
            return None
        nombre = nombre_canonico(clave)

        actualizacion = fecha_epoch_ms(props.get("actualizacion"), "pasos_gna")
        dias = (datetime.now(timezone.utc) - actualizacion).days if actualizacion else None

        # 1. El cierre es el estado normal del paso: no es una novedad. Mismo
        #    criterio que el cierre nocturno y que el estacional de Agua Negra.
        normal = cierre_es_estado_normal(clave)
        if normal is not None:
            self._descartados[normal] += 1
            return None

        # 2. El registro esta dormido: GNA no lo toca hace meses. No es una
        #    afirmacion operativa de hoy, y publicarla como hecho vigente es
        #    exactamente el dato falso que este filtro viene a sacar.
        if actualizacion is None:
            self._descartados["sin fecha de parte"] += 1
            return None
        if dias is not None and dias > DIAS_DATO_VIGENTE:
            self._descartados[f"dato viejo (>{DIAS_DATO_VIGENTE} d)"] += 1
            return None

        self._emitidos[regimen_paso(clave)] += 1

        # Los tres campos de motivo vienen NULL en los 99 registros (relevado
        # 2026-08-15); se leen igual por si algun dia se cargan.
        motivo = " ".join(
            p for p in (
                sin_html(props.get("motivo_cierre")),
                sin_html(props.get("cierre_motivo")),
                sin_html(props.get("observaciones")),
            ) if p
        ).strip() or None

        pais = (props.get("pais_limitrofe") or "").strip() or None
        cabecera = f"{nombre} (frontera con {pais})" if pais else nombre
        partes = ["cerrado segun Gendarmeria Nacional"]
        if motivo:
            partes.append(motivo)
        partes.append(f"parte del {actualizacion.date().isoformat()}")
        if dias is not None and dias >= DIAS_PARA_AVISAR:
            partes.append(f"sin actualizar hace {dias} dias")

        return Observacion(
            tipo=TipoEvento.FRONTERA_CERRADA,
            descripcion_original=f"{cabecera}: {' — '.join(partes)}",
            ruta=None,
            localidad=nombre,
            provincia=(props.get("nombre_provincia") or "").strip() or None,
            causa=motivo,
            # `vigencia_desde` queda en NULL a proposito. Antes llevaba la marca
            # de la capa y el dashboard la leia como "cerrado DESDE esa fecha":
            # de ahi salian los "24/09/2021 -> sin fin". GNA nunca dice cuando
            # empezo el cierre, asi que la ventana del hecho es desconocida y se
            # deja vacia en vez de inventarla.
            vigencia_desde=None,
            vigencia_hasta=None,
            # Los tres ejes de la 022. El estado del paso es un hecho constatado
            # por Gendarmeria (no un anuncio ni un pronostico) -> `observada`;
            # `ocurrido_desde` queda NULL porque no se sabe cuando empezo; la
            # fecha del parte va en `publicado_en`, que es lo que el dashboard
            # muestra como "parte del X (hace N d)".
            ocurrido_desde=None,
            ocurrido_hasta=None,
            publicado_en=actualizacion,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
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
