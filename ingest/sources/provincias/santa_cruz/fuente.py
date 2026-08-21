"""Fuente Santa Cruz: parte de transitabilidad de la AGVP (API JSON con geometría).

Ver FUENTE.md: se ingiere la API del visor, NO los PDF de `agvp.gob.ar`, que el
2026-08-21 servían un parte del 09/08 con la ruta escrita en vertical.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

from core.geoservicios import serializar_estable
from core.http import cliente
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    Sentido,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
BASE = "https://transitabilidad.agvp.gob.ar/api.php"
PROVINCIA = "Santa Cruz"

# Catálogo `listado-estados-transitabilidad` del propio servicio.
# `Sin Datos` NO está: es abstención, no estado del camino (ver FUENTE.md).
ESTADOS = {
    "transitable": "T",
    "transitable con precaucion": "TCP",
    "transitable con extrema precaucion": "TEP",
    "intransitable": "I",
    "corte total": "CT",
}
SIN_DATOS = "sin datos"

RE_RUTA = re.compile(r"^\s*(Nac|Prov)\w*\.?\s*N[ºo°]?\s*0*(\d{1,4})", re.IGNORECASE)


def _sin_tildes(texto: str) -> str:
    tabla = str.maketrans("áéíóúÁÉÍÓÚ", "aeiouAEIOU")
    return texto.translate(tabla)


def clave_estado(texto: str | None) -> str | None:
    """'Transitable con Precaución' -> 'TCP'. `None` si no está en el catálogo."""
    normal = _sin_tildes((texto or "").strip().lower())
    if normal == SIN_DATOS:
        return None
    return ESTADOS.get(normal)


def ruta_del_nombre(nombre: str | None) -> tuple[str | None, str | None]:
    """'Nac.Nº3' -> ('RN3', 'nacional'); 'Prov.Nº101' -> ('RP101', 'provincial').

    La pertenencia sale del PREFIJO del nombre y no del campo `pertenencia`,
    porque el catálogo tiene la misma ruta con dos grafías ('Provincial' y
    'Prov.') y el prefijo del nombre sí es consistente.
    """
    m = RE_RUTA.match(nombre or "")
    if not m:
        return None, None
    tipo, numero = m.groups()
    if tipo.lower().startswith("nac"):
        return f"RN{int(numero)}", "nacional"
    return f"RP{int(numero)}", "provincial"


def tipo_y_severidad(estado: str, observaciones: str) -> tuple[TipoEvento, Severidad]:
    """El estado del catálogo fija la severidad; el texto sólo elige el tipo."""
    obs = _sin_tildes((observaciones or "").upper())
    if estado in ("I", "CT"):
        severidad = Severidad.ALTA
    elif estado == "TEP":
        severidad = Severidad.MEDIA
    else:
        severidad = Severidad.BAJA

    if estado in ("CT", "I"):
        # `Corte Total` e `Intransitable` son `corte_total`, DIGA LO QUE DIGA la
        # observacion. Misma regla que `vialidad_cordoba` y que Neuquen: el
        # ESTADO del catalogo manda y la causa solo afina los estados de
        # precaucion. Importa porque el motor fuerza CRITICAL sin pasar por el
        # modelo cuando una AUTORIDAD VIAL declara `corte_total`, y tipar por la
        # causa hacia que un "Intransitable / Acumulacion de nieve" de la AGVP
        # saliera `nieve_hielo` y NO forzara el cierre. La causa viaja entera en
        # `causa` y en `descripcion_original`.
        return TipoEvento.CORTE_TOTAL, severidad
    if re.search(r"NIEVE|HIELO|ESCARCHA|NEVADA|CONGELAD", obs):
        return TipoEvento.NIEVE_HIELO, severidad
    if re.search(r"AGUA|CRECIDA|INUNDA|ANEGA|BARRO", obs):
        return TipoEvento.AGUA_SOBRE_CALZADA, severidad
    if re.search(r"VIENTO", obs):
        return TipoEvento.VIENTO_FUERTE, severidad
    if re.search(r"VISIBILIDAD|NIEBLA", obs):
        return TipoEvento.VISIBILIDAD_REDUCIDA, severidad
    if re.search(r"OBRA|EQUIPO|TRABAJANDO|REPARACION|MANTENIMIENTO", obs):
        return TipoEvento.OBRA, severidad
    return TipoEvento.OTRO, severidad


def wkt_de_linestring(geometria: dict | None) -> str | None:
    """LineString GeoJSON -> WKT. `None` si la geometría no sirve: no se inventa un punto."""
    if not geometria or geometria.get("type") != "LineString":
        return None
    puntos = geometria.get("coordinates") or []
    if len(puntos) < 2:
        return None
    try:
        pares = ", ".join(f"{float(x)} {float(y)}" for x, y, *_ in puntos)
    except (TypeError, ValueError):
        log.warning("santa_cruz: coordenadas ilegibles, la observación va sin geometría")
        return None
    return f"LINESTRING({pares})"


def observaciones_del_texto(props: dict) -> str:
    """Junta el texto libre: `observacion_descripcion` + las `observaciones_multiples`."""
    partes = [(props.get("observacion_descripcion") or "").strip()]
    for extra in props.get("observaciones_multiples") or []:
        descripcion = (extra or {}).get("descripcion", "").strip()
        # "Sin observaciones" es relleno del formulario, no información.
        if descripcion and descripcion.lower() != "sin observaciones":
            partes.append(descripcion)
    return ". ".join(p for p in partes if p)


class FuenteVialidadSantaCruz(FuenteBase):
    """Un `DocumentoCrudo` (geojson + partes) y una `Observacion` por tramo con novedad."""

    clave = "vialidad_santa_cruz_agvp"
    es_snapshot = True
    version_parser = "1"

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        with cliente(self.clave, follow_redirects=True) as http:
            partes = http.get(BASE, params={"cmd": "partes-publico"})
            partes.raise_for_status()
            geo = http.get(BASE, params={"cmd": "mapa/total-geojson"})
            geo.raise_for_status()
        coleccion = geo.json()
        # `partes-publico` da la FECHA del parte por distrito; el geojson no la
        # trae. Se guardan juntos para que el crudo sea autosuficiente y el
        # reproceso no dependa de una segunda llamada.
        coleccion["partes_por_distrito"] = partes.json()
        texto = serializar_estable(coleccion, clave=lambda f: f.get("properties", {}).get("id"))
        feats = coleccion.get("features") or []
        con_novedad = sum(
            1 for f in feats
            if (clave := clave_estado(f.get("properties", {}).get("estado"))) and clave != "T"
        )
        log.info(
            "vialidad_santa_cruz_agvp: %d tramos, %d con novedad, %d partes de distrito",
            len(feats), con_novedad, len(coleccion["partes_por_distrito"]),
        )
        yield DocumentoCrudo(
            url=f"{BASE}?cmd=mapa/total-geojson",
            contenido_texto=texto,
            content_type="application/json",
            id_externo="agvp/total-geojson",
            metadatos={
                "tramos": len(feats),
                "tramos_con_novedad": con_novedad,
                "partes_de_distrito": len(coleccion["partes_por_distrito"]),
                "capturado_en": datetime.now(TZ_ART).isoformat(),
            },
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        try:
            coleccion = json.loads(doc.contenido_texto)
        except json.JSONDecodeError:
            log.exception("santa_cruz: el crudo no es JSON válido")
            return []
        sellos = self._sellos_por_distrito(coleccion.get("partes_por_distrito") or [])
        observaciones = []
        for feature in coleccion.get("features") or []:
            obs = self._observacion(feature, sellos)
            if obs is not None:
                observaciones.append(obs)
        return observaciones

    @staticmethod
    def _sellos_por_distrito(partes: list[dict]) -> dict[str, datetime]:
        """`{'Rio Gallegos': datetime(...)}`. Un distrito sin parte legible no entra:
        su tramo sale sin `publicado_en` en vez de con una fecha inventada."""
        sellos: dict[str, datetime] = {}
        for parte in partes:
            nombre = (parte or {}).get("distrito_nombre")
            crudo = (parte or {}).get("fecha")
            if not nombre or not crudo:
                continue
            try:
                sellos[nombre] = datetime.strptime(str(crudo), "%Y-%m-%d %H:%M:%S").replace(
                    tzinfo=TZ_ART
                )
            except ValueError:
                log.warning("santa_cruz: fecha de parte ilegible para %s: %r", nombre, crudo)
        return sellos

    @staticmethod
    def _observacion(feature: dict, sellos: dict[str, datetime]) -> Observacion | None:
        props = feature.get("properties") or {}
        estado = clave_estado(props.get("estado"))
        if estado is None:
            # `Sin Datos` o estado fuera del catálogo: abstención, no observación.
            return None
        if estado == "T":
            # Transitable sin novedad no es un hecho vial. Su desaparición del
            # conjunto con novedad es lo que dispara el cierre por ausencia.
            return None

        ruta, jurisdiccion = ruta_del_nombre(props.get("ruta_nombre"))
        texto = observaciones_del_texto(props)
        tipo, severidad = tipo_y_severidad(estado, texto)
        tramo = (props.get("nombre") or "").strip()
        distrito = props.get("distrito_nombre")
        partes = [p for p in (tramo, props.get("estado"), texto) if p]

        return Observacion(
            tipo=tipo,
            descripcion_original=" — ".join(partes) or str(props.get("id")),
            ruta=ruta,
            jurisdiccion=jurisdiccion,
            # `props['km']` es la LONGITUD del tramo, no su progresiva. Ver FUENTE.md.
            km_desde=None,
            km_hasta=None,
            sentido=Sentido.AMBOS,
            localidad=tramo or None,
            provincia=PROVINCIA,
            causa=texto or None,
            # El sello es el del parte del DISTRITO al que pertenece el tramo.
            publicado_en=sellos.get(distrito),
            vigencia_desde=sellos.get(distrito),
            vigencia_hasta=None,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            # API estructurada con vocabulario cerrado: la lectura no tiene ambigüedad.
            confianza_extraccion=1.0,
            id_externo=f"agvp/tramo/{props.get('id')}",
            lat=None,
            lon=None,
            # Lo que hace única a esta fuente: la traza del tramo afectado.
            geom_wkt=wkt_de_linestring(feature.get("geometry")),
        )
