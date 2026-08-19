"""Fuente `pasos_cl`: el lado chileno de los pasos cordilleranos.

Capa ArcGIS `VIALIDAD/Pasos_Fronterizos/MapServer/0` de la Direccion de
Vialidad del MOP de Chile. Publica, ademas del estado, la transitabilidad, el
estado de la calzada, el clima y por que tipo de vehiculo esta habilitado.
Ver FUENTE.md.

Es la unica de las tres que distingue "abierto" de "abierto con restriccion":
ahi esta el valor del conjunto. Un paso que Argentina reporta abierto y Chile
reporta con transito restringido es una discordancia que sin esta fuente no se
puede detectar.
"""

from __future__ import annotations

import json
import logging
from typing import Iterable

import httpx

from core.geoservicios import serializar_estable
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

from .comun import CONFIANZA, fecha_epoch_ms, nombre_canonico, normalizar_nombre_paso, revisar_forma

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://rest-sit.mop.gob.cl/arcgis/rest/services/VIALIDAD/"
    "Pasos_Fronterizos/MapServer/0"
)
PARAMETROS = {
    "where": "1=1",
    "outFields": "*",
    "returnGeometry": "true",
    "outSR": "4326",
    "f": "json",
}
TIMEOUT_S = 40.0
CABECERAS = {"User-Agent": "observatorio-riesgo-vial/1.0", "Accept": "application/json"}

CAMPOS = (
    "ID_IDE", "PASO", "DESCRIPTION", "REGION", "ESTADOINFORME", "TRANSITABILIDAD",
    "RESTRICCIONES", "HABILITADO", "ESTADOCALZADA", "ESTADOTIEMPO", "CADENAS", "FECHA",
)

# Solo el dato marcado ACTUAL genera evento (fuentes_candidatas.md §6.5, F4).
# Los HISTORICO son partes viejos que quedaron pegados: el 2026-08-15 habia 7,
# con FECHA de hasta 25 dias atras. Emitirlos seria publicar como vigente algo
# que la propia fuente marca como vencido.
INFORME_VIGENTE = "ACTUAL"

CERRADO_TRANSITABILIDAD = "TRÁNSITO INTERRUMPIDO"
CERRADO_RESTRICCION = "SUSPENDIDO"
RESTRINGIDO_TRANSITABILIDAD = "TRÁNSITO CON RESTRICCIÓN"


def _texto(valor) -> str:
    return " ".join(str(valor).split()).strip() if valor is not None else ""


def _sin_acentos_may(valor) -> str:
    from .comun import sin_acentos

    return " ".join(sin_acentos(_texto(valor)).split()).upper()


class FuentePasosCl(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por paso con novedad."""

    clave = "pasos_cl"
    itera_corredores = False

    def __init__(self, cliente_http: httpx.Client | None = None):
        self._http = cliente_http
        self._propio = cliente_http is None
        self._historicos = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if self._http is None:
            self._http = httpx.Client(timeout=TIMEOUT_S, headers=CABECERAS)
        respuesta = self._http.get(f"{URL_CAPA}/query", params=PARAMETROS)
        respuesta.raise_for_status()
        datos = respuesta.json()
        if "error" in datos:
            # ArcGIS contesta HTTP 200 con un objeto `error`.
            raise ValueError(f"{URL_CAPA} devolvio error: {datos['error']}")

        features = datos.get("features") or []
        revisar_forma([f.get("attributes") for f in features], CAMPOS, "pasos_cl")
        log.info("pasos_cl: %d pasos publicados por Vialidad (MOP Chile)", len(features))
        # Orden estable por `ID_IDE` (el id real de la capa; este `f=json` de
        # ArcGIS trae `attributes`, no `properties` como el GeoJSON — ver
        # `serializar_estable`): sin esto, dos descargas del mismo contenido
        # pueden dar hashes distintos y perder el dedup de `DocumentoCrudo`.
        texto = serializar_estable(
            datos, clave=lambda f: (f.get("attributes") or {}).get("ID_IDE")
        )
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where=1=1",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={"capa": URL_CAPA, "cantidad_pasos": len(features)},
        )

    def finalizar(self) -> None:
        if self._historicos:
            log.info(
                "pasos_cl: %d pasos con ESTADOINFORME=HISTORICO descartados "
                "(parte vencido segun la propia fuente)",
                self._historicos,
            )
        if self._propio and self._http is not None:
            self._http.close()
            self._http = None

    def nota(self) -> str | None:
        if not self._historicos:
            return None
        return f"{self._historicos} pasos descartados por ESTADOINFORME=HISTORICO"

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        self._historicos = 0
        observaciones = [
            obs
            for paso in (datos.get("features") or [])
            if (obs := self._observacion(paso)) is not None
        ]
        log.info("pasos_cl: %d observaciones", len(observaciones))
        return observaciones

    def _observacion(self, paso: dict) -> Observacion | None:
        props = paso.get("attributes") or {}
        if _sin_acentos_may(props.get("ESTADOINFORME")) != INFORME_VIGENTE:
            self._historicos += 1
            return None

        clave = normalizar_nombre_paso(props.get("DESCRIPTION") or props.get("PASO"))
        if not clave:
            log.warning("pasos_cl: paso sin nombre usable %r, lo salteo", props.get("ID_IDE"))
            return None
        nombre = nombre_canonico(clave)

        armado = self._estado(props)
        if armado is None:
            return None
        tipo, severidad, motivo = armado

        detalles = [
            f"transitabilidad: {_texto(props.get('TRANSITABILIDAD')).lower()}"
            if props.get("TRANSITABILIDAD") else "",
            f"restricciones: {_texto(props.get('RESTRICCIONES')).lower()}"
            if props.get("RESTRICCIONES") else "",
            f"habilitado para {_texto(props.get('HABILITADO')).lower()}"
            if props.get("HABILITADO") else "",
            f"calzada {_texto(props.get('ESTADOCALZADA')).lower()}"
            if props.get("ESTADOCALZADA") else "",
            f"tiempo {_texto(props.get('ESTADOTIEMPO')).lower()}"
            if props.get("ESTADOTIEMPO") else "",
        ]
        cuerpo = " — ".join(d for d in detalles if d)
        region = _texto(props.get("REGION"))
        cabecera = f"{nombre} (lado chileno{f', {region.title()}' if region else ''})"

        return Observacion(
            tipo=tipo,
            descripcion_original=f"{cabecera}: {cuerpo}" if cuerpo else cabecera,
            ruta=None,
            localidad=nombre,
            # A proposito None: `REGION` es una region CHILENA y terminaria en
            # la columna `provincia` del evento pisando a la provincia
            # argentina que aportan pasos_ar/pasos_gna. Va en la descripcion.
            provincia=None,
            causa=motivo,
            # DEPRECADO y en NULL: `FECHA` es la fecha del parte del MOP, no el
            # inicio del corte. Ver el bloque de ejes de abajo.
            vigencia_desde=None,
            vigencia_hasta=None,
            # Ejes de la 022: Vialidad de Chile informa el estado constatado del
            # paso (`observada`), pero no dice desde cuando, asi que
            # `ocurrido_desde` queda NULL y `FECHA` va a `publicado_en`.
            # Aca NO se aplica el filtro por regimen del paso: a diferencia de
            # GNA y del listado argentino, esta fuente si publica el motivo
            # (`TRANSITABILIDAD`, `ESTADOCALZADA`), o sea que distingue sola un
            # cierre real de uno de calendario.
            ocurrido_desde=None,
            ocurrido_hasta=None,
            publicado_en=fecha_epoch_ms(props.get("FECHA"), "pasos_cl"),
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=_texto(props.get("ID_IDE")) or None,
            lat=_coord(paso.get("geometry"), "y"),
            lon=_coord(paso.get("geometry"), "x"),
        )

    @staticmethod
    def _estado(props: dict):
        """(tipo, severidad, motivo) o None si el paso esta normal.

        `CADENAS` NO se usa como disparador: viene con el valor
        "PORTE OBLIGADO DE CADENAS" en 30 de los 31 pasos (relevado
        2026-08-15), asi que no distingue nada y generaria 30 eventos falsos.
        Se publica igual en la descripcion como contexto.
        """
        transitabilidad = _sin_acentos_may(props.get("TRANSITABILIDAD"))
        restricciones = _sin_acentos_may(props.get("RESTRICCIONES"))
        habilitado = _texto(props.get("HABILITADO"))
        calzada = _texto(props.get("ESTADOCALZADA"))

        cerrada = _sin_acentos_may(CERRADO_TRANSITABILIDAD)
        restringida = _sin_acentos_may(RESTRINGIDO_TRANSITABILIDAD)
        suspendido = _sin_acentos_may(CERRADO_RESTRICCION)

        if transitabilidad == cerrada or restricciones == suspendido:
            motivo = calzada or _texto(props.get("RESTRICCIONES")) or None
            return TipoEvento.FRONTERA_CERRADA, Severidad.ALTA, motivo

        # Abierto pero con algo: transito restringido, precaucion declarada, o
        # habilitado solo para un tipo de vehiculo (el caso de Pino Hachado,
        # "VEHICULOS PESADOS", que para una flota liviana es un cierre de hecho).
        restriccion_declarada = bool(restricciones) and restricciones != suspendido
        if transitabilidad == restringida or restriccion_declarada or habilitado:
            partes = [
                p for p in (
                    _texto(props.get("RESTRICCIONES")),
                    f"solo {habilitado}" if habilitado else "",
                    calzada,
                ) if p
            ]
            return TipoEvento.FRONTERA_DEMORA, Severidad.MEDIA, " — ".join(partes) or None

        # Transito sin restriccion y nada mas: no genera evento.
        return None


def _coord(geometry: dict | None, eje: str) -> float | None:
    if not isinstance(geometry, dict) or geometry.get(eje) is None:
        return None
    try:
        return float(geometry[eje])
    except (TypeError, ValueError):
        return None
