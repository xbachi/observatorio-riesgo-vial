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

**`id_externo` es el NOMBRE CANONICO del paso, no el `objectid`.** El objectid
de una capa ArcGIS es un numero de fila, no un identificador de negocio, y esta
capa lo demostro: el 2026-08-15 tenia 99 registros y "San Francisco" era el 89;
desde el 2026-08-18 tiene 98 y **se renumero entera** (San Francisco pasó a 88 y
el 89 quedo para San Sebastian, a 2.900 km). Como `id_externo` era el objectid,
`dedup._evento_por_id_externo` re-vinculo pasos distintos al mismo evento: **14
eventos `frontera_cerrada` terminaron con un MULTIPOINT que abarca dos pasos a
130-2.933 km** (San Francisco + San Sebastian, Cristo Redentor + Socompa, Pircas
Negras + Portezuelo Divisoria, Vuriloche + Yacyreta...), 6 de ellos activos, y
de ahi salieron **4 tramos forzados a CRITICAL sobre pasos que GNA daba
abiertos** (RN3 en Tierra del Fuego, RN7 en Mendoza). El nombre normalizado es
la unica identidad que la fuente publica y que sobrevive a un reordenamiento;
ademas es la MISMA llave con la que el dedup cruza las tres fuentes de pasos
(`observations.localidad`), asi que la identidad de la fuente y la del hecho
dejan de poder discrepar. La reparacion de los eventos ya fusionados es
`cli.py pasos reparar-fusionados`.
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
    clave_paso,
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

    # La capa publica los 98 pasos con su estado actual, sin ventana temporal:
    # es un snapshot. Hace falta declararlo porque esta fuente **sólo emite
    # observación por paso CERRADO** — un paso que reabre no produce nada, así
    # que sin el cierre por ausencia el evento sobrevive hasta que la regla de
    # horas de `marcar_vencidos` lo alcance. Medido contra el portal el
    # 2026-08-20 a las 11:51: 29 pasos que GNA daba `abierto` figuraban como
    # `frontera_cerrada` activos —Pino Hachado, Cardenal Samoré, Hua Hum,
    # Mamuil Malal, Integración Austral entre ellos—, el más viejo con 4 h
    # 12 min de atraso, y ninguno se iba a cerrar antes de las 13:39.
    es_snapshot = True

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
        rasgos = datos.get("features") or []
        self._avisar_identidades_repetidas(rasgos)
        observaciones = [
            obs
            for paso in rasgos
            if (obs := self._observacion(paso)) is not None
        ]
        log.info(
            "pasos_gna: %d observaciones (pasos cerrados). %s",
            len(observaciones), self.desglose(),
        )
        return observaciones

    @staticmethod
    def _avisar_identidades_repetidas(rasgos: list) -> None:
        """Dos filas del padron que dan la MISMA identidad son un choque de
        identidad, no un duplicado: sus estados se pisarian entre si.

        Hoy no pasa (`Hua Hum` / `Hua Hum (Fluvial)` se separan por modalidad,
        ver `comun.clave_paso`), y por eso mismo conviene enterarse el dia que
        GNA agregue otro par asi en vez de que aparezca como un evento raro tres
        semanas despues. No rompe la corrida: perder los 97 pasos que si vinieron
        bien seria peor que emitir dos con la misma llave.
        """
        vistos: dict[str, str] = {}
        for paso in rasgos:
            props = paso.get("properties") or {}
            nombre = props.get("nombre")
            clave = clave_paso(nombre)
            if not clave:
                continue
            if clave in vistos and vistos[clave] != str(nombre):
                log.warning(
                    "pasos_gna: %r y %r dan la misma identidad %r; sus estados se "
                    "pisan. Hay que separarlos en config/pasos_fronterizos.yaml.",
                    vistos[clave], nombre, clave,
                )
            vistos.setdefault(clave, str(nombre))

    def _observacion(self, paso: dict) -> Observacion | None:
        props = paso.get("properties") or {}
        if (props.get("estado_actual") or "").strip().lower() != "cerrado":
            # Abierto no genera evento. La capa no publica demoras.
            return None

        # Dos claves y no una: `clave` es la IDENTIDAD del cruce (con modalidad,
        # ver `comun.clave_paso`) y es lo que va a `id_externo` y a `localidad`;
        # `clave_regimen` es el toponimo pelado, que es como esta indexada la
        # tabla `regimen` del YAML (sacada del padron del Ministerio, que no
        # desdobla por modalidad). Mezclarlas dejaria al fluvial sin regimen.
        clave = clave_paso(props.get("nombre"))
        clave_regimen = normalizar_nombre_paso(props.get("nombre"))
        if not clave:
            log.warning("pasos_gna: paso sin nombre usable %r, lo salteo", props.get("objectid"))
            self._descartados["sin nombre usable"] += 1
            return None
        nombre = nombre_canonico(clave)

        actualizacion = fecha_epoch_ms(props.get("actualizacion"), "pasos_gna")
        dias = (datetime.now(timezone.utc) - actualizacion).days if actualizacion else None

        # 1. El cierre es el estado normal del paso: no es una novedad. Mismo
        #    criterio que el cierre nocturno y que el estacional de Agua Negra.
        normal = cierre_es_estado_normal(clave_regimen)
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

        self._emitidos[regimen_paso(clave_regimen)] += 1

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
            # NO el `objectid`: es un numero de fila y la capa se renumero
            # entera el 2026-08-18 (99 -> 98 registros), fusionando 14 eventos
            # de pasos distintos. Ver el docstring del modulo.
            id_externo=clave,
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
