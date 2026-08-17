"""Fuente `dnv_obras`: obras en ejecución de la DNV, capa WFS del SIG Vial.

Ver FUENTE.md para el contrato, la evidencia y los límites. Lo que hay que
saber para leer este archivo:

* Es un hecho REPORTADO por la autoridad vial (tipo `obra`), así que va por el
  pipeline normal `observations` -> `events`. Sin LLM: es GeoJSON con campos
  con nombre.
* La capa **no trae ninguna fecha** (`DescribeFeatureType` verificado el
  2026-08-16, copia en `muestras/describe_feature_type.xml`). Todos los ejes
  temporales van en NULL y **no se inventan**. Lo que sí afirma la capa es que
  la obra está en curso (se llama "Obras en ejecución"): `naturaleza_ventana =
  observada`.
* La capa cambia poco y el runner saltea el documento repetido ANTES de llamar
  a `persistir_extra`, así que un snapshot idéntico no toca nada, y a las 6 h
  `marcar_vencidos` cerraría los eventos por silencio. Por eso cada corrida
  emite además un documento chico de **latido** (con la hora adentro, así el
  hash es nuevo) cuyo único trabajo es, en `persistir_extra`, refrescar los
  eventos que siguen en la capa, reabrir los que se vencieron por una corrida
  perdida y cerrar los que desaparecieron. Ver `SQL_*` abajo.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import shapely
from shapely.geometry import shape

from core.geo import normalizar_ruta
from core.modelos import ExtraidoPor, NaturalezaVentana, Observacion, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase
from sources.red_vial.sigvial import URL_WFS, Capa, descargar_capa
from sources.siname.mojones import LAT_MAX, LAT_MIN, LON_MAX, LON_MIN, normalizar_cod_ruta

log = logging.getLogger(__name__)

CLAVE = "dnv_obras"
TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

# La capa, descrita con el mismo `Capa` de las anclas para reusar
# `descargar_capa` (paginado + reintentos). `campo_km`/`categoria` no se usan
# acá: la obra es un intervalo, no un ancla. `id_registro` es la PK de la capa
# y el único campo por el que GeoServer acepta ordenar/paginar.
CAPA_OBRAS = Capa(
    nombre="obras",
    tipo="dnv:Obras_en_ejecución",
    campo_km="pki",
    campo_ruta="ruta",
    campo_id="id_registro",
    categoria="oficial",
)

# Las dos URL de los documentos. La del snapshot es la consulta real; la del
# latido no es una URL que se baje: es la identidad del documento chico que
# deja constancia de qué obras publicaba la DNV en cada corrida.
URL_SNAPSHOT = f"{URL_WFS}?service=WFS&version=2.0.0&request=GetFeature&typeNames={CAPA_OBRAS.tipo}"
URL_LATIDO = f"{URL_SNAPSHOT}#latido"

# Confianza del extractor en su LECTURA (no probabilidad de ocurrencia): JSON
# estructurado, campos con nombre, sin heurística de texto. Mismo valor que
# `shn` y `smn_acp`.
CONFIANZA_EXTRACCION = 0.95

# `RP 0307` -> RP307. `normalizar_ruta` no lo resuelve porque su regex acepta
# hasta 3 dígitos y devuelve el fallback `RP0307`, que no cruza con `red_vial`.
_RE_RP = re.compile(r"^RP\s*0*(\d{1,4})$")
# Códigos alfanuméricos de la DNV (`1V09` variante, `A009`/`A017` acceso):
# `red_vial` los guarda con ese mismo código, así que se pasan tal cual.
_RE_CODIGO_DNV = re.compile(r"^[0-9A-Z]{4}$")

# Prefijos de la clave estable de esta fuente. TODA observación lleva
# `id_externo`, así que `clave_estable_de_observacion` da siempre
# `dnv_obras:<id_registro>` y el LIKE del cierre es exacto.
PREFIJO_CLAVE = f"{CLAVE}:"

# --- SQL del ciclo de vida (ver docstring del módulo y FUENTE.md) -----------
#
# `desmentido` no se toca nunca: es veredicto humano. `dudoso` no aparece por
# acá: es el lado NO oficial de una contradicción (`dedup.estado_por_
# contradiccion`) y la DNV es `oficial`, así que un evento sostenido por esta
# fuente nunca cae de ese lado. Si alguna vez apareciera, el que lo cierra es
# `dedup.marcar_vencidos`, que sí lo contempla.

# La DNV volvió a publicar la obra: es una mención de la fuente, y
# `ultima_actualizacion` es exactamente "última vez que alguna fuente lo
# mencionó" (ver `dedup.marcar_vencidos`).
SQL_REFRESCAR = """
UPDATE events
   SET ultima_actualizacion = now()
 WHERE clave_estable = ANY(%s)
   AND estado = 'activo'
RETURNING id
"""

# Un `vencido` que sigue en la capa se venció por silencio NUESTRO (scheduler
# caído, corridas fallidas), no porque la obra terminara. Mismo criterio que
# `dedup._evento_por_clave_estable`, que reabre al reaparecer la clave.
# `vigencia_hasta = NULL` deshace la cota que puso `SQL_CERRAR_AUSENTES`: la
# fuente nunca declara fin, así que no hay valor legítimo que conservar.
SQL_REABRIR = """
UPDATE events
   SET estado = 'activo',
       vigencia_hasta = NULL,
       ultima_actualizacion = now()
 WHERE clave_estable = ANY(%s)
   AND estado = 'vencido'
RETURNING id
"""

# La obra desapareció de la capa: terminó (o la DNV la sacó). `vencido` y no un
# estado nuevo, igual que `shn` y `smn_acp`. `vigencia_hasta = now()` es el
# momento en que vimos que ya no estaba: la única cota que existe.
SQL_CERRAR_AUSENTES = """
UPDATE events
   SET estado = 'vencido',
       vigencia_hasta = now(),
       ultima_actualizacion = now()
 WHERE clave_estable LIKE %s
   AND estado = 'activo'
   AND NOT (clave_estable = ANY(%s))
RETURNING id
"""


# --------------------------------------------------------------------------
# Helpers puros (sin red ni base): son lo que prueban los tests
# --------------------------------------------------------------------------


def _texto(valor) -> str | None:
    if valor is None:
        return None
    limpio = " ".join(str(valor).split()).strip()
    return limpio or None


def _numero(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def normalizar_ruta_dnv(cod: str | None) -> str | None:
    """`'0003'` -> `RN3`; `'RP 0307'` -> `RP307`; `'A017'`/`'1V09'` tal cual;
    `'Camino Rural'` -> None.

    El código numérico se resuelve con el MISMO parser que las anclas de la
    DNV (`normalizar_cod_ruta`), para que obra y ancla normalicen igual.
    """
    limpio = _texto(cod)
    if not limpio:
        return None
    limpio = limpio.upper()
    if limpio.isdigit():
        return normalizar_cod_ruta(limpio)
    m = _RE_RP.match(limpio)
    if m:
        return normalizar_ruta(f"RP {int(m.group(1))}")
    if _RE_CODIGO_DNV.match(limpio):
        return limpio
    return None


def jurisdiccion_de_ruta(ruta: str | None) -> str | None:
    if not ruta:
        return None
    if ruta.startswith("RP"):
        return "provincial"
    # RN, accesos (A0xx) y variantes (1Vxx) son red nacional: es la capa de la DNV.
    return "nacional"


_ACENTOS_DISTRITO = {
    "RIO NEGRO": "Río Negro",
    "CORDOBA": "Córdoba",
    "NEUQUEN": "Neuquén",
    "TUCUMAN": "Tucumán",
    "ENTRE RIOS": "Entre Ríos",
}
_CONECTORES = {"de", "del", "la", "las", "los", "y"}


def provincia_de_distrito(distrito: str | None) -> str | None:
    """`'SANTIAGO DEL ESTERO'` -> `'Santiago del Estero'`, `'RIO NEGRO'` -> `'Río Negro'`.

    El distrito de la DNV lleva el nombre de la provincia; sólo se pasa a la
    capitalización que usa el resto de `observations.provincia`.
    """
    limpio = _texto(distrito)
    if not limpio:
        return None
    mayus = limpio.upper()
    if mayus in _ACENTOS_DISTRITO:
        return _ACENTOS_DISTRITO[mayus]
    palabras = []
    for i, p in enumerate(mayus.split(" ")):
        baja = p.lower()
        palabras.append(baja if (i > 0 and baja in _CONECTORES) else baja.capitalize())
    return " ".join(palabras)


def _kms(props: dict) -> tuple[float | None, float | None]:
    """`(km_desde, km_hasta)` desde `pki`/`pkf`. Se ordenan si vienen al revés;
    si falta una, la otra queda sola. Nunca se completa una con la otra."""
    pki, pkf = _numero(props.get("pki")), _numero(props.get("pkf"))
    if pki is not None and pkf is not None and pkf < pki:
        pki, pkf = pkf, pki
    return pki, pkf


def _wkt_2d(geometria: dict | None) -> str | None:
    """WKT 2D de la línea, o None si no es una línea dentro de Argentina.

    La capa viene en 3D (altura en metros); la Z se descarta como en
    `sigvial.ancla_de_feature`: `observations.geom` es 2D en toda la tabla.
    """
    if not geometria or geometria.get("type") not in ("LineString", "MultiLineString"):
        return None
    try:
        g = shapely.force_2d(shape(geometria))
    except Exception:  # noqa: BLE001 - geometría rota: se sigue sin geom
        return None
    if g.is_empty:
        return None
    min_lon, min_lat, max_lon, max_lat = g.bounds
    if not (LON_MIN <= min_lon and max_lon <= LON_MAX and LAT_MIN <= min_lat and max_lat <= LAT_MAX):
        return None
    return g.wkt


def id_externo_de_feature(feature: dict) -> str | None:
    props = feature.get("properties") or {}
    valor = props.get("id_registro")
    if valor is None or isinstance(valor, bool):
        return None
    return str(int(valor)) if isinstance(valor, (int, float)) else _texto(valor)


def clave_de_feature(feature: dict) -> str | None:
    id_externo = id_externo_de_feature(feature)
    return f"{PREFIJO_CLAVE}{id_externo}" if id_externo else None


def descripcion_de_feature(props: dict) -> str:
    """Texto armado SÓLO con campos de la capa, en el orden en que la DNV los
    muestra en su visor: obra, tipo, tramo, sección, ubicación."""
    partes: list[str] = []
    obra = _texto(props.get("obra"))
    tipo_obra = _texto(props.get("tipo_obra"))
    areas = _texto(props.get("areas"))
    cabecera = obra or "Obra en ejecución"
    if tipo_obra:
        cabecera += f" — {tipo_obra}"
    if areas:
        cabecera += f" ({areas})"
    partes.append(cabecera)
    tramo = _texto(props.get("tramo"))
    if tramo:
        partes.append(f"Tramo: {tramo}")
    seccion = _texto(props.get("seccion"))
    if seccion:
        partes.append(f"Sección: {seccion}")
    ubic = []
    ruta = _texto(props.get("ruta"))
    if ruta:
        ubic.append(f"ruta {ruta}")
    pki, pkf = _kms(props)
    if pki is not None and pkf is not None:
        ubic.append(f"km {pki:g}–{pkf:g}")
    elif pki is not None:
        ubic.append(f"km {pki:g}")
    largo = _numero(props.get("km"))
    if largo is not None:
        ubic.append(f"{largo:g} km")
    distrito = _texto(props.get("distrito"))
    if distrito:
        ubic.append(f"distrito {distrito}")
    if ubic:
        partes.append(", ".join(ubic))
    id_sigo = props.get("id_sigo")
    if id_sigo is not None:
        partes.append(f"SIGO {id_sigo}")
    return ". ".join(partes) + "."


def observacion_de_feature(feature: dict) -> Observacion | None:
    """Una observación por feature, o None si no tiene identidad."""
    props = feature.get("properties") or {}
    id_externo = id_externo_de_feature(feature)
    if id_externo is None:
        # Sin `id_registro` no hay clave estable: la obra se duplicaría en
        # cada corrida. Se ve en la nota; no se emite.
        return None
    ruta = normalizar_ruta_dnv(props.get("ruta"))
    km_desde, km_hasta = _kms(props)
    return Observacion(
        tipo=TipoEvento.OBRA,
        descripcion_original=descripcion_de_feature(props),
        ruta=ruta,
        jurisdiccion=jurisdiccion_de_ruta(ruta),
        km_desde=km_desde,
        km_hasta=km_hasta,
        provincia=provincia_de_distrito(props.get("distrito")),
        causa=_texto(props.get("tipo_obra")),
        # La capa NO trae fechas: los cuatro ejes quedan en NULL (FUENTE.md).
        vigencia_desde=None,
        vigencia_hasta=None,
        ocurrido_desde=None,
        ocurrido_hasta=None,
        publicado_en=None,
        # La capa se llama "Obras en ejecución": la fuente afirma que la obra
        # está en curso. No es un anuncio ni un pronóstico.
        naturaleza_ventana=NaturalezaVentana.OBSERVADA,
        severidad=None,
        extraido_por=ExtraidoPor.REGLA,
        confianza_extraccion=CONFIANZA_EXTRACCION,
        id_externo=id_externo,
        geom_wkt=_wkt_2d(feature.get("geometry")),
    )


def features_ordenados(features: Iterable[dict]) -> list[dict]:
    """Orden estable por `id_registro`: dos corridas que ven el mismo conjunto
    tienen que dar el mismo `contenido_hash`."""
    return sorted(features or [], key=lambda f: (id_externo_de_feature(f) or "").zfill(12))


def contenido_snapshot(features: Iterable[dict]) -> str:
    """El documento crudo: sólo `type` + `features`. Los campos de cabecera de
    GeoServer (`timeStamp`, `numberMatched`, `totalFeatures`, `crs`) quedan
    afuera a propósito: `timeStamp` cambia en cada respuesta y haría que un
    snapshot idéntico se guardara de nuevo (1,2 MB por corrida)."""
    return json.dumps(
        {"type": "FeatureCollection", "features": features_ordenados(features)},
        ensure_ascii=False,
        sort_keys=True,
    )


def contenido_latido(features: Iterable[dict], momento: datetime) -> str:
    claves = sorted(c for c in (clave_de_feature(f) for f in features or []) if c)
    return json.dumps(
        {
            "capa": CAPA_OBRAS.tipo,
            "fecha_hora": momento.astimezone(TZ_ART).strftime("%Y-%m-%dT%H"),
            "claves": claves,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def es_snapshot(datos: dict) -> bool:
    return isinstance(datos, dict) and datos.get("type") == "FeatureCollection"


def claves_del_documento(datos: dict) -> list[str]:
    """Claves estables vigentes según el documento (snapshot o latido)."""
    if es_snapshot(datos):
        return sorted(c for c in (clave_de_feature(f) for f in datos.get("features") or []) if c)
    return sorted(str(c) for c in (datos.get("claves") or []) if str(c).startswith(PREFIJO_CLAVE))


# --------------------------------------------------------------------------
# La fuente
# --------------------------------------------------------------------------


class FuenteDnvObras(FuenteBase):
    """Obras en ejecución de la DNV (WFS `dnv:Obras_en_ejecución`)."""

    # `persistir_extra` cierra/reabre obras según la capa: MUTA EVENTOS, y un
    # reproceso no es un hecho nuevo en el mundo (ver runner._reprocesar_crudo).
    persistir_extra_en_reproceso = False

    clave = CLAVE
    itera_corredores = False

    def __init__(self) -> None:
        self._obras = 0
        self._sin_ruta = 0
        self._sin_km = 0
        self._sin_geom = 0
        self._refrescados: list[int] = []
        self._reabiertos: list[int] = []
        self._cerrados: list[int] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("dnv_obras: la capa es nacional, se ignora --corredor %s", corredor)
        features = features_ordenados(descargar_capa(CAPA_OBRAS))
        self._obras = len(features)
        log.info("dnv_obras: %d obras en la capa", len(features))
        ahora = datetime.now(TZ_ART)

        yield DocumentoCrudo(
            url=URL_SNAPSHOT,
            contenido_texto=contenido_snapshot(features),
            content_type="application/json",
            metadatos={"capa": CAPA_OBRAS.tipo, "documento": "snapshot",
                       "cantidad_obras": len(features)},
        )
        yield DocumentoCrudo(
            url=URL_LATIDO,
            contenido_texto=contenido_latido(features, ahora),
            content_type="application/json",
            metadatos={"capa": CAPA_OBRAS.tipo, "documento": "latido",
                       "cantidad_obras": len(features)},
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Una observación por obra. El latido no genera ninguna."""
        if not doc.contenido_texto:
            return []
        try:
            datos = json.loads(doc.contenido_texto)
        except ValueError:
            log.warning("dnv_obras: documento ilegible %s", doc.url)
            return []
        if not es_snapshot(datos):
            return []
        observaciones: list[Observacion] = []
        for feature in datos.get("features") or []:
            obs = observacion_de_feature(feature)
            if obs is None:
                continue
            if obs.ruta is None:
                self._sin_ruta += 1
            if obs.km_desde is None and obs.km_hasta is None:
                self._sin_km += 1
            if obs.geom_wkt is None:
                self._sin_geom += 1
            observaciones.append(obs)
        log.info("dnv_obras: %d observaciones (%d sin ruta reconocida, %d sin km, %d sin geom)",
                 len(observaciones), self._sin_ruta, self._sin_km, self._sin_geom)
        return observaciones

    # ------------------------------------------------------------ ciclo de vida

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        """Refresca / reabre / cierra los eventos de la fuente según el documento.

        Corre para el snapshot nuevo y para cada latido (el runner saltea los
        documentos repetidos antes de llegar acá, y por eso existe el latido).
        En dry-run `cur` es None: se imprime y no se escribe. `reprocess` no
        llama a este hook, así que reprocesar un crudo viejo no cierra nada.

        Devuelve None a propósito: los contadores de `ingestion_runs` cuentan
        documentos, y lo de acá son eventos.
        """
        try:
            datos = json.loads(doc.contenido_texto or "{}")
        except ValueError:
            log.warning("dnv_obras: documento ilegible, no se toca ningún evento")
            return None
        claves = claves_del_documento(datos)

        if cur is None:
            print(
                f"\n[dry-run] dnv_obras ({(doc.metadatos or {}).get('documento', '?')}): "
                f"{len(claves)} obra(s) en la capa; se refrescarían/reabrirían los eventos "
                "con esas claves y se cerrarían los activos de la fuente que no estén. "
                "No se escribe nada."
            )
            return None

        if not claves:
            # Una capa vacía es mucho más probablemente una falla del servidor
            # que 82 obras terminadas el mismo día: no se cierra nada.
            log.warning("dnv_obras: el documento no trae obras; no se cierra ningún evento")
            return None

        cur.execute(SQL_REFRESCAR, (claves,))
        self._refrescados.extend(f["id"] for f in cur.fetchall())
        cur.execute(SQL_REABRIR, (claves,))
        reabiertos = [f["id"] for f in cur.fetchall()]
        self._reabiertos.extend(reabiertos)
        cur.execute(SQL_CERRAR_AUSENTES, (f"{PREFIJO_CLAVE}%", claves))
        cerrados = [f["id"] for f in cur.fetchall()]
        self._cerrados.extend(cerrados)
        if reabiertos:
            log.info("dnv_obras: %d evento(s) reabiertos (seguían en la capa): %s",
                     len(reabiertos), reabiertos)
        if cerrados:
            log.info("dnv_obras: %d obra(s) desaparecieron de la capa y se cerraron: %s",
                     len(cerrados), cerrados)
        return None

    # ------------------------------------------------------------------- resumen

    def nota(self) -> str | None:
        partes = [f"obras en la capa: {self._obras}"]
        if self._sin_ruta:
            partes.append(f"sin ruta reconocida: {self._sin_ruta}")
        if self._sin_km:
            partes.append(f"sin progresivas: {self._sin_km}")
        if self._sin_geom:
            partes.append(f"sin geometría: {self._sin_geom}")
        if self._refrescados:
            partes.append(f"refrescados: {len(set(self._refrescados))}")
        if self._reabiertos:
            partes.append(f"reabiertos: {sorted(set(self._reabiertos))}")
        if self._cerrados:
            partes.append(f"cerrados por ausencia: {sorted(set(self._cerrados))}")
        return " — ".join(partes)
