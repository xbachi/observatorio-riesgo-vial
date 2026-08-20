"""Fuente `pasos_ar`: estado de pasos internacionales del Min. de Seguridad.

Endpoints internos del mapa Poncho de
`https://www.argentina.gob.ar/seguridad/pasosinternacionales`. Ver FUENTE.md.

Es la fuente mas fresca de las tres (marcas sub-horarias), pero solo para los
pasos que estan en `detalle_consolidado`. Ver FUENTE.md, "Lo que el listado NO
puede decir".
"""

from __future__ import annotations

import json
import logging
import re
from typing import Iterable

import httpx

from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

from .comun import (
    CONFIANZA,
    cargar_config,
    cierre_es_estado_normal,
    fecha_iso,
    minutos_de_demora,
    nombre_canonico,
    normalizar_nombre_paso,
    revisar_forma,
)

log = logging.getLogger(__name__)

BASE = "https://www.argentina.gob.ar/seguridad/pasosinternacionales"
URL_LISTADO = f"{BASE}/listado"
# El `{id}` se ignora del lado del servidor: devuelve siempre el mismo set.
# Se manda 29 (Sistema Cristo Redentor) para que la URL quede trazable.
URL_DETALLE = f"{BASE}/detalle_consolidado/29"

TIMEOUT_S = 30.0
CABECERAS = {"User-Agent": "observatorio-riesgo-vial/1.0", "Accept": "application/json"}

CAMPOS_LISTADO = (
    "id", "origen", "nombre_paso", "pais", "provincia",
    "estado_prioridad", "latitud", "longitud", "fecha_hora_consulta",
)
CAMPOS_ESTADO = (
    "estado", "demoras", "motivo_demora", "motivo_cierre",
    "motivo_cierre_extraordinario", "observaciones", "ultima_actualizacion",
)

# `origen` clasifica el paso segun quien informa:
#   0 -> pasos menores/no habilitados de forma permanente (84). Solo tienen
#        `estado_prioridad`, sin motivo: no se puede distinguir un cierre real
#        de uno de horario o de temporada. NO generan evento (ver FUENTE.md).
#   1 -> pasos con parte operativo cargado (57). Son los unicos que aparecen en
#        `detalle_consolidado`, con estado fino, motivo y demoras.
#   2 -> pasos principales (14): Cristo Redentor, Samore, Pino Hachado, Jama,
#        Iguazu, Paso de los Libres... Solo `estado_prioridad`, pero un cierre
#        aca es una senal operativa real y la confirman las otras dos fuentes.
ORIGEN_SIN_EVENTO = 0

MOTIVO_HORARIO = "fuera de horario de atencion al publico"

# La clasificacion del paso (operativo / estacional / no habilitado) sale de la
# tabla `regimen` del YAML, que se armo leyendo este mismo `fecha_schema` sobre
# el padron entero (ver `comun.cierre_es_estado_normal`). Este regex queda como
# respaldo para los pasos que NO esten en esa tabla: `fecha_schema` viene en
# formato OSM `opening_hours` y el token `off` marca el tramo del anio en que el
# paso no abre ("Jun-Oct off" de Agua Negra, o "off" a secas de Pircas Negras).
# Ojo con la diferencia: el regex descarta el paso estacional TODO el anio,
# mientras que la tabla lo descarta solo dentro de sus meses `off`, que es lo
# correcto (un cierre de Agua Negra en enero SI es una novedad).
# El lookaround evita matchear "off" adentro de otra palabra.
_RE_TEMPORADA = re.compile(r"(?<![a-z])off(?![a-z])", re.IGNORECASE)


def _sin_acentos_min(texto: str | None) -> str:
    from .comun import sin_acentos

    return " ".join(sin_acentos(texto).split())


class FuentePasosAr(FuenteBase):
    """Un `DocumentoCrudo` por corrida con `listado` + `detalle_consolidado`."""

    clave = "pasos_ar"
    itera_corredores = False

    # Mismo caso exacto que `pasos_gna`: el listado del Ministerio publica TODOS
    # los pasos con su estado (sin ventana temporal) y esta fuente **sólo emite
    # observación por paso CERRADO**, así que reabrir no produce nada y el
    # evento sobrevivía hasta la regla de horas de `marcar_vencidos`. Detectado
    # por `cli.py paridad` (7 eventos activos que la fuente ya no reportaba),
    # que es justamente para lo que se escribió ese comando.
    es_snapshot = True

    def __init__(self, cliente_http: httpx.Client | None = None):
        self._http = cliente_http
        self._propio = cliente_http is None
        self._descartados_origen0 = 0
        self._descartados_temporada = 0

    # ---------------------------------------------------------------- descarga

    def _cliente(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=TIMEOUT_S, headers=CABECERAS)
        return self._http

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        http = self._cliente()
        listado = self._bajar(http, URL_LISTADO)
        if not isinstance(listado, list):
            raise ValueError(
                f"{URL_LISTADO} devolvio {type(listado).__name__} en vez de una lista: "
                "el endpoint interno cambio de forma"
            )
        revisar_forma(listado, CAMPOS_LISTADO, "pasos_ar/listado")

        # El detalle es opcional: si se cae, el listado alcanza para los cierres.
        detalle: list[dict] = []
        try:
            crudo = self._bajar(http, URL_DETALLE)
            detalle = ((crudo or {}).get("detalle") or {}).get("results") or []
            if not isinstance(detalle, list):
                log.warning("pasos_ar: detalle_consolidado no trajo una lista, lo ignoro")
                detalle = []
            else:
                revisar_forma(detalle, ("id", "origen", "nombre", "estado"), "pasos_ar/detalle")
                revisar_forma(
                    [d.get("estado") for d in detalle], CAMPOS_ESTADO, "pasos_ar/detalle.estado"
                )
        except Exception as exc:
            log.warning("pasos_ar: no se pudo bajar %s (%s): sigo solo con el listado",
                        URL_DETALLE, exc)

        log.info("pasos_ar: %d pasos en el listado, %d con detalle operativo",
                 len(listado), len(detalle))
        # Orden estable por `(origen, id)`: este endpoint no es una
        # FeatureCollection (no aplica `serializar_estable`), pero el
        # problema es el mismo — el servidor no garantiza el orden entre dos
        # pedidos y `contenido_hash` cambiaria sin que el dato cambie.
        def clave_paso(p: dict) -> tuple[str, str]:
            return (str(p.get("origen")), str(p.get("id")))

        yield DocumentoCrudo(
            url=URL_LISTADO,
            contenido_texto=json.dumps(
                {
                    "listado": sorted(listado, key=clave_paso),
                    "detalle": sorted(detalle, key=clave_paso),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            content_type="application/json",
            metadatos={
                "url_listado": URL_LISTADO,
                "url_detalle": URL_DETALLE,
                "cantidad_listado": len(listado),
                "cantidad_detalle": len(detalle),
            },
        )

    @staticmethod
    def _bajar(http: httpx.Client, url: str):
        respuesta = http.get(url)
        respuesta.raise_for_status()
        return respuesta.json()

    def finalizar(self) -> None:
        if self._descartados_origen0:
            log.info(
                "pasos_ar: %d pasos de origen 0 figuran CERRADO y se descartan: sin "
                "`motivo_cierre` no se distingue un cierre real de uno de horario o "
                "temporada (ver FUENTE.md)",
                self._descartados_origen0,
            )
        if self._descartados_temporada:
            log.info(
                "pasos_ar: %d pasos CERRADO se descartan porque el cierre es el "
                "estado normal del paso (no habilitado o estacional en sus meses `off`)",
                self._descartados_temporada,
            )
        if self._propio and self._http is not None:
            self._http.close()
            self._http = None

    def nota(self) -> str | None:
        partes = []
        if self._descartados_origen0:
            partes.append(
                f"{self._descartados_origen0} CERRADO de origen 0 descartados "
                "(cierre no distinguible de horario/temporada)"
            )
        if self._descartados_temporada:
            partes.append(
                f"{self._descartados_temporada} CERRADO descartados por ser el "
                "estado normal del paso (no habilitado / estacional)"
            )
        return "; ".join(partes) or None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        listado = datos.get("listado") or []
        detalle = {
            (d.get("origen"), d.get("id")): d
            for d in (datos.get("detalle") or [])
            if isinstance(d, dict)
        }
        self._descartados_origen0 = 0
        self._descartados_temporada = 0

        observaciones: list[Observacion] = []
        for paso in listado:
            if not isinstance(paso, dict):
                continue
            fino = detalle.get((paso.get("origen"), paso.get("id")))
            obs = self._observacion(paso, fino)
            if obs is not None:
                observaciones.append(obs)
        log.info("pasos_ar: %d observaciones", len(observaciones))
        return observaciones

    def _observacion(self, paso: dict, fino: dict | None) -> Observacion | None:
        clave = normalizar_nombre_paso(paso.get("nombre_paso"))
        if not clave:
            log.warning("pasos_ar: paso sin nombre usable %r, lo salteo", paso.get("id"))
            return None
        nombre = nombre_canonico(clave)

        if fino is not None:
            armado = self._desde_detalle(fino)
        else:
            armado = self._desde_listado(paso, clave)
        if armado is None:
            return None
        tipo, severidad, causa, detalle_txt, publicado_en = armado

        pais = (paso.get("pais") or "").strip().title() or None
        provincia = (paso.get("provincia") or "").strip().title() or None
        cabecera = f"{nombre} (frontera con {pais})" if pais else nombre
        descripcion = f"{cabecera}: {detalle_txt}"

        return Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            # Un paso no esta sobre una ruta que la fuente publique: no se
            # inventa. La llave del dedup es `localidad` (ver core/dedup.py).
            ruta=None,
            localidad=nombre,
            provincia=provincia,
            causa=causa,
            # DEPRECADOS y en NULL a proposito: lo que la fuente publica es la
            # fecha del parte, no el inicio del hecho. Ponerla en
            # `vigencia_desde` hacia que el dashboard leyera "cerrado desde esa
            # fecha", que es una afirmacion que el Ministerio nunca hizo.
            vigencia_desde=None,
            vigencia_hasta=None,
            # Ejes de la 022: el estado del paso es un hecho constatado
            # (`observada`), pero ninguno de los dos endpoints dice cuando
            # empezo, asi que `ocurrido_desde` queda NULL y la fecha del parte
            # va a `publicado_en`.
            ocurrido_desde=None,
            ocurrido_hasta=None,
            publicado_en=publicado_en,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            # `id` NO es unico en el listado (49 repetidos el 2026-08-15): la
            # clave real es (origen, id).
            id_externo=f"{paso.get('origen')}:{paso.get('id')}",
            lat=_a_float(paso.get("latitud")),
            lon=_a_float(paso.get("longitud")),
        )

    def _desde_listado(self, paso: dict, clave: str | None = None):
        """Pasos sin parte operativo: solo `estado_prioridad`."""
        if (paso.get("estado_prioridad") or "").strip().upper() != "CERRADO":
            return None
        if paso.get("origen") == ORIGEN_SIN_EVENTO:
            self._descartados_origen0 += 1
            return None
        # El cierre es el estado normal del paso (no habilitado, o estacional
        # dentro de sus meses `off`): se descarta por el mismo motivo que el
        # cierre nocturno. Solo aplica en esta rama, la que NO tiene motivo: si
        # el paso esta en `detalle_consolidado` mandamos el `motivo_cierre`
        # real, que si distingue un cierre de verdad de uno de calendario.
        if cierre_es_estado_normal(clave) is not None:
            self._descartados_temporada += 1
            return None
        # Respaldo para pasos que no estan en la tabla `regimen` del YAML.
        if clave not in cargar_config()["regimen"] and _RE_TEMPORADA.search(
            f"{paso.get('fecha_schema') or ''} {paso.get('fecha_schema_cancilleria') or ''}"
        ):
            self._descartados_temporada += 1
            return None
        horario = (paso.get("fecha_schema_cancilleria") or paso.get("fecha_schema") or "").strip()
        detalle = "cerrado segun el estado publicado por el Ministerio de Seguridad"
        if horario:
            detalle = f"{detalle}. Horario declarado: {horario}"
        return (
            TipoEvento.FRONTERA_CERRADA,
            # Media y no alta: el listado no dice POR QUE esta cerrado.
            Severidad.MEDIA,
            None,
            detalle,
            # El listado no trae marca de actualizacion propia del estado; la
            # unica fecha es la que el servidor pone al armar la respuesta.
            fecha_iso(paso.get("fecha_hora_consulta"), "pasos_ar/listado"),
        )

    def _desde_detalle(self, fino: dict):
        """Pasos con parte operativo: estado, motivo y demoras."""
        estado = fino.get("estado") or {}
        publicado = fecha_iso(estado.get("ultima_actualizacion"), "pasos_ar/detalle")
        motivo = (estado.get("motivo_cierre") or "").strip()
        extraordinario = (estado.get("motivo_cierre_extraordinario") or "").strip()
        observaciones = (estado.get("observaciones") or "").strip()
        cerrado = (estado.get("estado") or "").strip().lower() == "cerrado"

        if cerrado:
            # Anti-falso-positivo (fuentes_candidatas.md §6.5): el horario
            # nocturno normal del paso no es un cierre.
            if _sin_acentos_min(motivo) == MOTIVO_HORARIO and not extraordinario:
                return None
            causa = extraordinario or motivo or None
            partes = [p for p in (causa, observaciones) if p]
            return (
                TipoEvento.FRONTERA_CERRADA,
                Severidad.ALTA,
                causa,
                "cerrado. " + (" — ".join(partes) if partes else "Sin motivo informado"),
                publicado,
            )

        minutos = minutos_de_demora(estado.get("demoras"))
        if minutos:
            severidad = (
                Severidad.ALTA if minutos >= 60
                else Severidad.MEDIA if minutos >= 15
                else Severidad.BAJA
            )
            causa = (estado.get("motivo_demora") or "").strip() or None
            partes = [p for p in (causa, observaciones) if p]
            detalle = f"abierto con demora declarada de {minutos} minutos"
            if partes:
                detalle = f"{detalle}. {' — '.join(partes)}"
            return (TipoEvento.FRONTERA_DEMORA, severidad, causa, detalle, publicado)

        # Abierto y sin demora: no genera evento (igual que "HABILITADA" en
        # vialidad_nacional).
        return None


def _a_float(valor) -> float | None:
    try:
        return float(valor) if valor is not None else None
    except (TypeError, ValueError):
        return None
