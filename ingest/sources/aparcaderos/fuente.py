"""Fuente `aparcaderos`: playas y retenes de camiones del portal GIS (SINAME).

Un aparcamiento **no es un evento**: es capacidad de absorcion. Por eso no
genera `observations` ni `events`, sino filas en la tabla propia `aparcaderos`
(igual que `weather_samples` con el clima). Ver FUENTE.md y
`docs/aparcamientos_camiones.md`.

Dos capas, con esquemas distintos:
  - Aparcamiento_Mendoza: 12 playas sobre la RN7, con capacidad y ocupacion
    reales. La ubicacion (ruta + km + localidad) viene en el campo `layer`.
  - Aparcamiento_Plan_Invierno_Neuquen: 9 retenes, hoy con capacidad 0. La
    ubicacion viene en el campo `ubicación` (con tilde), NO en `layer`, que
    ahi guarda el nombre del shapefile de origen.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Iterable

from core.geo import geom_por_ruta_km, normalizar_ruta
from core.geoservicios import serializar_estable
from core.calidad import BalanceDescarga
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto

from ..siname.cliente import ClienteSiname, consultar_geojson

log = logging.getLogger(__name__)

BASE = "https://gis.minseg.gob.ar/server/rest/services/Hosted"

# El nombre del servicio de Neuquen lleva `é`: hay que mandarlo percent-encoded
# o el portal contesta 404 "Service not found".
CAPAS: tuple[dict, ...] = (
    {
        "capa": "mendoza",
        "url": f"{BASE}/Aparcamiento_Mendoza/FeatureServer/0",
        "campo_ubicacion": "layer",
        "provincia_defecto": "Mendoza",
    },
    {
        "capa": "neuquen",
        "url": f"{BASE}/Aparcamiento_Plan_Invierno_Neuqu%C3%A9n/FeatureServer/0",
        "campo_ubicacion": "ubicación",
        "provincia_defecto": "Neuquén",
    },
)

# `normalizar_ruta` nunca devuelve None: si el texto no tiene una ruta
# reconocible cae a un fallback que devuelve el texto entero en mayusculas
# ("R40 - Avenida 7 Lagos Y Chos Malal..." -> "R40-AVENIDA7LAGOSYCHOSMALAL...").
# Eso ensuciaria la columna `ruta`, asi que solo aceptamos lo que tenga forma
# de ruta de verdad.
_RE_RUTA_VALIDA = re.compile(r"^(RN|RP|AU)\d{1,3}[A-Z]?$")

# Provincias que aparecen en el texto de ubicacion de estas dos capas.
_PROVINCIAS = ("Mendoza", "San Luis", "Neuquén", "Neuquen", "Río Negro", "Rio Negro")


def ruta_y_km(texto: str | None) -> tuple[str | None, float | None]:
    """'RN7 - km1151 - Uspallata, Mendoza' -> ('RN7', 1151.0).

    Devuelve (None, None) si el texto no nombra una ruta reconocible. El km
    sale de `kms_en_texto`, que solo lo devuelve si el texto lo dice
    explicitamente (regla dura del proyecto: nunca inferir kilometros).
    """
    if not texto or not texto.strip():
        return None, None
    candidata = normalizar_ruta(texto)
    ruta = candidata if candidata and _RE_RUTA_VALIDA.match(candidata) else None
    km_desde, _ = kms_en_texto(texto)
    return ruta, km_desde


def provincia_en_texto(texto: str | None, defecto: str | None = None) -> str | None:
    """Provincia nombrada en el texto de ubicacion; si no dice, `defecto`.

    Hace falta porque la capa de Mendoza tiene una playa en San Luis
    ("RN7 - Desaguadero, San Luis"): asumir la provincia de la capa la ubicaria
    mal.
    """
    if texto:
        for provincia in _PROVINCIAS:
            if provincia.lower() in texto.lower():
                return provincia
    return defecto


class FuenteAparcaderos(FuenteBase):
    """Un `DocumentoCrudo` por capa; las filas van a `aparcaderos`."""

    clave = "aparcaderos"
    requiere_mediciones = True
    itera_corredores = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        self.balance_descarga = BalanceDescarga(previstos=len(CAPAS))
        for definicion in CAPAS:
            try:
                coleccion = consultar_geojson(cliente, definicion["url"])
            except Exception as exc:
                self.balance_descarga.fallo(exc)
                # Una capa caida no debe tirar la otra.
                log.warning("aparcaderos: falló la capa %s (%s)", definicion["capa"], exc)
                continue
            cantidad = len(coleccion["features"])
            log.info("aparcaderos/%s: %d aparcaderos", definicion["capa"], cantidad)
            # Orden estable por `fid`: ver `serializar_estable`.
            texto = serializar_estable(
                coleccion, clave=lambda f: (f.get("properties") or {}).get("fid")
            )
            yield DocumentoCrudo(
                url=f"{definicion['url']}/query?where=1=1",
                contenido_texto=texto,
                content_type="application/json",
                metadatos={**definicion, "cantidad": cantidad},
            )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list:
        """Un aparcadero no es un evento: esta fuente no produce observaciones."""
        return []

    def filas(self, doc: DocumentoCrudo) -> list[dict]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        meta = doc.metadatos or {}
        capa = meta.get("capa") or "?"
        campo_ubicacion = meta.get("campo_ubicacion") or "layer"
        provincia_defecto = meta.get("provincia_defecto")
        filas = [
            self._fila(f, capa, campo_ubicacion, provincia_defecto)
            for f in (datos.get("features") or [])
        ]
        return [f for f in filas if f is not None]

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        """Escribe las filas en `aparcaderos`. En dry-run (`cur=None`) solo imprime."""
        filas = self.filas(doc)
        capa = (doc.metadatos or {}).get("capa") or "?"

        if cur is None:
            print(f"\n[dry-run] aparcaderos/{capa}: {len(filas)} aparcaderos")
            for fila in filas:
                ocupacion = (
                    f"{fila['aparcados'] * 100 / fila['capacidad']:.0f}%"
                    if fila["capacidad"] else "s/cap"
                )
                print(
                    f"  {fila['nombre'][:38]:<40} {str(fila['ruta'] or '-'):<7} "
                    f"km {str(fila['km'] or '-'):<7} "
                    f"{fila['aparcados']}/{fila['capacidad']} ({ocupacion})  "
                    f"actualizado={fila['actualizado'] or 's/f'}"
                )
            return {"encontrados": len(filas), "nuevos": 0, "repetidos": 0}

        nuevos = 0
        for fila in filas:
            wkt = fila["wkt"]
            derivada = False
            # La capa trae punto en las 21 filas de hoy; la derivacion por
            # mojones es el respaldo por si algun dia falta.
            if wkt is None and fila["ruta"] and fila["km"] is not None:
                wkt = geom_por_ruta_km(cur, fila["ruta"], fila["km"])
                derivada = wkt is not None
            cur.execute(
                """
                INSERT INTO aparcaderos (
                    capa, id_externo, nombre, ubicacion_texto, ruta, km, provincia,
                    capacidad, aparcados, libre, actualizado, geom, geom_derivada
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    CASE WHEN %s::text IS NULL THEN NULL
                         ELSE ST_GeogFromText('SRID=4326;' || %s::text) END,
                    %s
                )
                ON CONFLICT (capa, id_externo, actualizado) DO NOTHING
                """,
                (
                    fila["capa"], fila["id_externo"], fila["nombre"], fila["ubicacion_texto"],
                    fila["ruta"], fila["km"], fila["provincia"],
                    fila["capacidad"], fila["aparcados"], fila["libre"], fila["actualizado"],
                    wkt, wkt, derivada,
                ),
            )
            nuevos += cur.rowcount or 0

        return {
            "encontrados": len(filas),
            "nuevos": nuevos,
            "repetidos": len(filas) - nuevos,
        }

    @staticmethod
    def _fila(feature: dict, capa: str, campo_ubicacion: str, provincia_defecto):
        from ..pasos.comun import fecha_epoch_ms

        props = feature.get("properties") or {}
        nombre = " ".join((props.get("nombre") or "").split())
        if not nombre:
            log.warning("aparcaderos/%s: aparcadero sin nombre %r, lo salteo",
                        capa, props.get("fid"))
            return None
        ubicacion = " ".join((props.get(campo_ubicacion) or "").split()) or None
        ruta, km = ruta_y_km(ubicacion)

        # Neuquen no tiene `actualizado` (viene NULL en los 9): se cae a
        # `last_edited_date`, que es lo unico que fecha la fila.
        actualizado = fecha_epoch_ms(props.get("actualizado"), "aparcaderos")
        if actualizado is None:
            actualizado = fecha_epoch_ms(props.get("last_edited_date"), "aparcaderos")

        geometria = feature.get("geometry") or {}
        coords = geometria.get("coordinates") if geometria.get("type") == "Point" else None
        wkt = f"POINT({coords[0]} {coords[1]})" if coords and len(coords) >= 2 else None

        return {
            "capa": capa,
            "id_externo": str(props.get("fid")),
            "nombre": nombre,
            "ubicacion_texto": ubicacion,
            "ruta": ruta,
            "km": km,
            "provincia": provincia_en_texto(ubicacion, provincia_defecto),
            "capacidad": _entero(props.get("capacidad")),
            "aparcados": _entero(props.get("aparcados")),
            # Se guarda tal cual lo publica la fuente aunque no cierre con
            # capacidad - aparcados (ver FUENTE.md).
            "libre": _entero(props.get("libre")),
            "actualizado": actualizado,
            "wkt": wkt,
        }


def _entero(valor) -> int | None:
    if valor is None or isinstance(valor, bool):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None
