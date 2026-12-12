"""Fuente TomTom: incidentes de transito por bbox de corredor.

Ver MAPEO.md para la tabla de mapeo, el presupuesto de llamadas y las
decisiones tomadas.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

from core.geo import cargar_corredores, normalizar_ruta
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Sentido,
    TipoEvento,
)
from core.calidad import BalanceDescarga
from core.runner import DocumentoCrudo, FuenteBase

from .cliente import leer_api_key, pedir_incidentes
from .contador import reservar_llamada_persistida
from .mapeo import (
    causa_por_icono,
    mapear_probabilidad_ocurrencia,
    mapear_severidad,
    mapear_tipo,
)

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
# Ventana horaria de negocio: 05:00 inclusive - 21:00 exclusive, hora ART.
# COPIA, no original: desde la migración 073 el horario vive en
# `sources.ventana_desde/hasta` — de ahí lo leen el scheduler (para saltear la
# corrida) y `cobertura_fuentes.atraso_ciclos` (para no contar como atraso las
# horas en que no le tocaba correr). Este par queda como cerrojo local de la
# cuota de la API cuando la fuente corre con `respetar_ventana=True`, y hay un
# test (`tests/test_ventana_horaria.py`) que falla si se separa de la base.
VENTANA_HORARIA = (5, 21)

# iconCategory 6 = Jam. Solo se guarda si la demora declarada llega al umbral.
ICONO_CONGESTION = 6
DEMORA_MINIMA_SEG = 600  # 10 minutos


def dentro_de_ventana(ahora: datetime | None = None) -> bool:
    momento = ahora or datetime.now(TZ_ART)
    return VENTANA_HORARIA[0] <= momento.hour < VENTANA_HORARIA[1]


def _fecha(valor: str | None) -> datetime | None:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        log.warning("TomTom devolvio una fecha ilegible: %r", valor)
        return None


def _texto(valor) -> str | None:
    if valor is None:
        return None
    limpio = " ".join(str(valor).split()).strip()
    return limpio or None


class FuenteTomTom(FuenteBase):
    """Un `DocumentoCrudo` por bbox consultado; una `Observacion` por incidente."""

    clave = "tomtom"
    itera_corredores = True  # consulta los tomtom_bboxes de cada corredor

    # La API devuelve TODOS los incidentes vivos de cada bbox: es un snapshot, y
    # un incidente que desaparece terminó. Pero el alcance de UNA corrida no
    # siempre es el dominio entero — ver `snapshot_completo`, que es la mitad
    # que hace que prender esto no borre incidentes vivos.
    es_snapshot = True

    def __init__(self, respetar_ventana: bool = False):
        # El scheduler pasa True (respeta 05-21 ART); el CLI pasa False para
        # poder probar la fuente a mano a cualquier hora.
        self.respetar_ventana = respetar_ventana
        # Se prende si la descarga se corta por el tope mensual. No se resetea
        # en `descargar` a propósito: el runner construye una fuente por
        # corrida, y un flag que se limpia solo es un flag que un día no se
        # limpia cuando importa.
        self._truncada_por_cuota = False

    def snapshot_completo(self, corredor: str | None = None) -> bool:
        """Dos formas de NO cubrir el dominio, y las dos pasan de verdad.

        1. **Una corrida por corredor ve un pedazo del país.** Los 12 bboxes
           están repartidos en 3 corredores, y los eventos no respetan esa
           división: medido el 2026-08-20, 94 de los 280 eventos vivos de esta
           fuente están etiquetados `{c1,c2}`. Cerrar por ausencia mirando sólo
           c1 mataría lo que sigue vivo en c2.
        2. **El tope mensual corta la descarga a la mitad** (`reservar_llamada_
           persistida` devuelve False y `descargar` hace `return`) y la corrida
           termina `ok` igual. Ahí la ausencia no dice que el incidente
           terminó: dice que dejamos de mirar para no pasarnos de cuota.

        Fuera de la ventana 05-21 no hace falta guarda: no se descarga nada, así
        que `ids_vistos` queda vacío y lo frena la guarda del snapshot vacío.
        """
        return corredor is None and not self._truncada_por_cuota

    # ---------------------------------------------------------------- descarga

    def _corredores(self, corredor: str | None):
        corredores = [c for c in cargar_corredores() if c.activo]
        if corredor:
            elegidos = [c for c in corredores if c.id == corredor]
            if not elegidos:
                raise ValueError(f"corredor desconocido o inactivo: {corredor}")
            return elegidos
        return corredores

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if self.respetar_ventana and not dentro_de_ventana():
            log.info(
                "tomtom fuera de la ventana %02d-%02d ART: no se consulta la API",
                *VENTANA_HORARIA,
            )
            return

        # Se valida antes de reservar: un error de configuracion no debe
        # consumir llamadas del tope mensual.
        api_key = leer_api_key()

        corredores = self._corredores(corredor)
        self.balance_descarga = BalanceDescarga(
            previstos=sum(len(c.tomtom_bboxes or []) for c in corredores),
        )
        for c in corredores:
            if not c.tomtom_bboxes:
                log.warning("corredor %s no tiene tomtom_bboxes en corredores.yaml", c.id)
                continue
            for bbox in c.tomtom_bboxes:
                if not reservar_llamada_persistida():
                    log.warning(
                        "tope mensual de TomTom alcanzado: corto la descarga en %s", c.id
                    )
                    # El snapshot queda a medias: lo que no se descargó no está
                    # ausente, está sin mirar. Ver `snapshot_completo`.
                    self.balance_descarga.cuota_agotada = True
                    self._truncada_por_cuota = True
                    return
                with self.balance_descarga.solicitud():
                    crudo, url = pedir_incidentes(bbox, api_key)
                try:
                    cantidad = len(json.loads(crudo).get("incidents") or [])
                except (json.JSONDecodeError, AttributeError):
                    cantidad = 0
                log.info("tomtom %s bbox=%s -> %d incidentes", c.id, bbox, cantidad)
                yield DocumentoCrudo(
                    url=url,
                    contenido_texto=crudo,
                    content_type="application/json",
                    metadatos={
                        "corredor": c.id,
                        "bbox": bbox,
                        "cantidad_incidentes": cantidad,
                    },
                )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        return [
            obs
            for incidente in (datos.get("incidents") or [])
            if (obs := self._observacion(incidente)) is not None
        ]

    def _observacion(self, incidente: dict) -> Observacion | None:
        props = incidente.get("properties") or {}
        eventos = [e for e in (props.get("events") or []) if isinstance(e, dict)]
        descripciones = [d for d in (_texto(e.get("description")) for e in eventos) if d]

        desde, hasta = _texto(props.get("from")), _texto(props.get("to"))
        tramo = " -> ".join(p for p in (desde, hasta) if p)
        partes = descripciones + ([tramo] if tramo else [])
        descripcion = " | ".join(partes) or "Incidente TomTom sin descripcion"

        icono = props.get("iconCategory")
        tipo = mapear_tipo(icono, descripcion)
        causa_fija = causa_por_icono(icono) if tipo == TipoEvento.OTRO else None

        rutas = [r for r in (_texto(r) for r in (props.get("roadNumbers") or [])) if r]
        ruta = normalizar_ruta(rutas[0]) if rutas else None

        # Filtro de calle urbana: dentro del bbox de los accesos AMBA, TomTom
        # reporta cientos de cortes de calles de CABA ("Cerrado | Calle Navier ->
        # Calle Guayaquil"). Este es un observatorio de RUTAS: sin numero de ruta
        # el incidente no nos interesa. Ver MAPEO.md.
        if ruta is None:
            return None

        # Filtro de congestion: TomTom marca como "Jam" (iconCategory 6) cada tramo
        # con transito lento. En el AMBA eso son cientos de "Trafico lento | Calle
        # X -> Calle Y" por corrida, sobre calles que igual llevan numero de ruta.
        # Un camion en ruta no necesita saber que hay cola en una avenida: solo nos
        # interesa la congestion que implica una demora real. Umbral: 10 minutos.
        # Ver MAPEO.md.
        if icono == ICONO_CONGESTION:
            demora_seg = props.get("delay")
            if not isinstance(demora_seg, (int, float)) or demora_seg < DEMORA_MINIMA_SEG:
                return None

        lat, lon, geom_wkt = self._geometria(incidente.get("geometry"))

        return Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            ruta=ruta,
            jurisdiccion="nacional" if ruta and ruta.startswith("RN") else None,
            # TomTom no informa kilometro de ruta y no se infiere (ver CLAUDE.md).
            km_desde=None,
            km_hasta=None,
            sentido=Sentido.DESCONOCIDO,
            localidad=desde,
            provincia=None,
            causa=causa_fija or (descripciones[0] if descripciones else None),
            # `startTime`/`endTime` son el inicio y el fin del incidente real
            # que TomTom esta viendo en la calle: eje "cuando pasa el fenomeno",
            # ventana observada. `vigencia_*` se mantiene por compatibilidad
            # con el dashboard (deprecado, ver migracion 022).
            vigencia_desde=_fecha(props.get("startTime")),
            vigencia_hasta=_fecha(props.get("endTime")),
            ocurrido_desde=_fecha(props.get("startTime")),
            ocurrido_hasta=_fecha(props.get("endTime")),
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=mapear_severidad(props.get("magnitudeOfDelay"), tipo),
            extraido_por=ExtraidoPor.REGLA,
            # Dos magnitudes distintas, dos columnas distintas (migracion 029).
            # `probabilidad_ocurrencia` es lo que informa TomTom sobre el hecho
            # (`probabilityOfOccurrence`); si la API no la manda queda en null,
            # no se inventa un valor medio. `confianza_extraccion` es cuanto le
            # creemos a la LECTURA: TomTom es una API estructurada, no hay
            # interpretacion de texto de por medio y por eso vale 1.0.
            probabilidad_ocurrencia=mapear_probabilidad_ocurrencia(
                props.get("probabilityOfOccurrence")
            ),
            confianza_extraccion=1.0,
            id_externo=_texto(props.get("id")),
            lat=lat,
            lon=lon,
            geom_wkt=geom_wkt,
        )

    @staticmethod
    def _geometria(geometry: dict | None) -> tuple[float | None, float | None, str | None]:
        """GeoJSON de TomTom -> (lat, lon, wkt). Point da punto; el resto, WKT."""
        if not geometry or not geometry.get("coordinates"):
            return None, None, None
        from shapely.geometry import shape

        try:
            forma = shape(geometry)
        except Exception:
            log.warning("geometria TomTom ilegible: %r", geometry)
            return None, None, None
        if forma.is_empty:
            return None, None, None
        if forma.geom_type == "Point":
            return forma.y, forma.x, None
        return None, None, forma.wkt
