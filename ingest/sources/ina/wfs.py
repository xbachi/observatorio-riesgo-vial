"""Capa WFS del INA: 360 estaciones de altura en un GET anónimo.

    GET https://alerta.ina.gob.ar/geoserver/public2/ows
        ?service=WFS&version=2.0.0&request=GetFeature
        &typeNames=public2:ultimas_alturas_con_timeseries
        &outputFormat=application/json

Mismo organismo que `sources/ina/fuente.py` (la API `a5`), otro endpoint, otro
contrato. Ver FUENTE.md, sección "La capa WFS", para los números medidos.

QUÉ APORTA Y QUÉ NO
===================
Lo primero es lo que NO aporta, porque es lo contrario de lo que su tamaño
sugiere. El valor entero de esta fuente es el UMBRAL OFICIAL, y ahí la capa es
un **subconjunto** de la API `a5`: 89 estaciones con `nivel_de_alerta` contra
las 96 de `a5`, de las cuales 85 son las mismas con el umbral idéntico al
centavo, 4 son justo las que el filtro de 15 km descarta por estar en delta, y
**7 de las nuestras no están**. Ganancia neta de umbral cerca de una ruta: cero.
Por eso esto se UNE a `a5`, no lo reemplaza.

Lo que sí aporta:

  * **275 estaciones nuevas** (casi todas de la red `sat2`, telemétrica), sin
    umbral: señal RELATIVA, del mismo tipo que `ana`. La cobertura vial pasa de
    761 a 2.978 tramos de `red_vial` con estación a ≤15 km.
  * **`tendencia` y `estado` de la propia fuente**, dos ejes ortogonales que
    hasta hoy no teníamos (ver `umbral.py`).
  * **7 días de serie embebidos** en la misma respuesta, que hacen el backfill
    inicial de las estaciones nuevas sin un solo pedido más.
  * La geometría de tramos de río (`tramos_condicion_params`) -> `tramos_rio`.

DOS MODOS, DOS PAYLOADS
=======================
El `timeseries` embebido pesa: la capa entera son 1,5 MB y 33.100 lecturas por
respuesta. A 8 corridas por día eso es más de 4 GB de crudo por año para
reescribir 7 veces la misma semana.

GeoServer acepta `propertyName`, así que hay dos formas de pedir la MISMA capa:

  * **liviana** (sin `timeseries`): 189 kB, 360 lecturas. Es la que usa la
    fuente en vivo, cada 180 min. 8x más chica.
  * **completa** (con `timeseries`): 1,5 MB, 33.100 lecturas. Es la que usa
    `sincronizar`, a mano, y la que hace el backfill de los 7 días.

Medido el 2026-08-16: `propertyName=the_geom` da HTTP 400 —la columna de
geometría de esta vista se llama `geom`, no `the_geom`— y el mensaje de error
lista los nombres válidos, que es la única documentación que hay.

QUÉ ESCRIBE
===========
`estaciones_hidro` (catálogo) y `niveles_rio` (mediciones). NO genera
`observations` ni `events`: un nivel de río no es un hecho vial reportado, es
una serie temporal, igual que en `ana`, `clima` y la propia `ina`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.db import obtener_conexion
from core.modelos import Observacion
from core.runner import DocumentoCrudo, FuenteBase

from .catalogo import ErrorIna, RADIO_RUTA_KM, normalizar_provincia  # noqa: F401
from .fuente import SQL_UPSERT as SQL_UPSERT_NIVEL
from .fuente import nivel_plausible, prefijo_codigo
from .umbral import estado_por_umbral, normalizar_tendencia

log = logging.getLogger(__name__)

URL_WFS = "https://alerta.ina.gob.ar/geoserver/public2/ows"

CAPA_ALTURAS = "public2:ultimas_alturas_con_timeseries"
CAPA_TRAMOS = "public2:tramos_condicion_params"
CAPA_CAUDALES = "public2:ultimos_caudales_con_timeseries"

TIMEOUT_S = 180.0
REINTENTOS = 2

# Campos de `ultimas_alturas_con_timeseries` MENOS `timeseries` (y menos `est`,
# que es la inicial de `estado` y no agrega nada). La lista va explícita porque
# el default trae la serie de 7 días y multiplica el crudo por 8.
CAMPOS_LIVIANOS = (
    "unid,fecha,valor,valor_precedente,tendencia,estado,condicion,nombre,"
    "tabla,geom,cero_ign,series_id,var_id,nivel_de_alerta,nivel_de_evacuacion,"
    "nivel_de_aguas_bajas,rio,percentil"
)

# --------------------------------------------------------------------------
# EL CERO QUE NO ES UN CERO
# --------------------------------------------------------------------------
# La capa publica `nivel_de_alerta = 0`, `nivel_de_evacuacion = 0` y
# `nivel_de_aguas_bajas = 0` para las estaciones que NO tienen ese umbral: es
# un `coalesce(x, 0)` de la vista, no un umbral de cero.
#
# Tratarlo como valor real tiene dos consecuencias y las dos son graves:
#   1. `estado_por_umbral(registro, alerta=0, evac=0)` daría EVACUACION para
#      cualquier río con la regla por encima de su cero, o sea para toda la red;
#   2. rompería el CHECK `estaciones_hidro_niveles_ordenados`, que rechaza una
#      evacuación por debajo de la alerta (evac 0 < alerta 4,70).
#
# Un nivel de alerta de exactamente 0,00 m sobre el cero de la propia regla es
# hidrológicamente imposible: significaría que la estación está en alerta
# siempre que el agua toque la regla. Así que 0 -> None sin ambigüedad.
def _umbral(valor) -> float | None:
    """`0` de la capa significa "no hay umbral", no "el umbral es cero"."""
    if valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return None if numero == 0.0 else numero


def a_cm(metros: float | None) -> float | None:
    if metros is None:
        return None
    return round(float(metros) * 100.0, 2)


def _momento(texto) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None


def _numero(valor) -> float | None:
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------- descarga


def pedir_capa(capa: str, campos: str | None = None) -> dict:
    """GetFeature de una capa como GeoJSON. Sin token, sin credencial."""
    parametros = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": capa,
        "outputFormat": "application/json",
    }
    if campos:
        parametros["propertyName"] = campos

    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(URL_WFS, params=parametros)
            if respuesta.status_code >= 500:
                # Ver `fuente.py`: un 5xx es PROVIDER, no UNKNOWN.
                ultimo = ErrorIna(
                    f"WFS del INA respondió {respuesta.status_code}",
                    clase_fallo="PROVIDER",
                )
                log.warning("INA WFS %s en %s (intento %d)",
                            respuesta.status_code, capa, intento + 1)
                continue
            if respuesta.status_code >= 400:
                # GeoServer contesta los errores en XML aunque se le pida JSON,
                # y el texto del error es la única documentación de los nombres
                # de campo válidos: se propaga entero.
                # SCHEMA y no PROVIDER: GeoServer devuelve 400 cuando los
                # nombres de campo pedidos no existen en la capa, que es drift
                # de esquema y NO se arregla reintentando. `SCHEMA` ademas no
                # pausa la fuente (es del DLQ), que es el trato correcto.
                raise ErrorIna(
                    f"WFS del INA respondió {respuesta.status_code} en {capa}: "
                    f"{(respuesta.text or '')[:400]}",
                    clase_fallo="SCHEMA" if respuesta.status_code == 400 else "PROVIDER",
                )
            return respuesta.json()
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("INA WFS sin respuesta en %s (intento %d): %s",
                        capa, intento + 1, exc)
    # `from ultimo` y no solo el texto: `clasificar_fallo` sabe seguir
    # `__cause__`, asi que un timeout llega como TIMEOUT en vez de UNKNOWN. Meter
    # la excepcion en el mensaje la descarta como objeto y rompe esa cadena.
    raise ErrorIna(
        f"WFS del INA falló en {capa} tras {REINTENTOS + 1} intentos: {ultimo}"
    ) from (ultimo if isinstance(ultimo, BaseException) else None)


def url_capa(capa: str, campos: str | None = None) -> str:
    """La URL exacta del pedido, para guardarla en `raw_documents.url`."""
    partes = [
        ("service", "WFS"), ("version", "2.0.0"), ("request", "GetFeature"),
        ("typeNames", capa), ("outputFormat", "application/json"),
    ]
    if campos:
        partes.append(("propertyName", campos))
    return f"{URL_WFS}?{httpx.QueryParams(partes)}"


# --------------------------------------------------------------------- parseo


@dataclass
class EstacionWfs:
    """Una feature de `ultimas_alturas_con_timeseries`, ya normalizada.

    `codigo` es `unid`, que es el id de ESTACIÓN de la API a5 (verificado:
    la serie 6706 del WFS reporta `unid = 2203` y `a5/obs/puntual/series/6706`
    devuelve `estacion.id = 2203`). Ése es el pegamento entre los dos catálogos:
    `estaciones_hidro.codigo` ya guarda el id de estación de a5, así que el
    upsert cae solo sobre la fila que corresponde.
    """

    codigo: str
    serie_id: int | None
    nombre: str | None
    rio: str | None
    tabla: str | None
    lat: float
    lon: float
    valor_m: float | None
    valor_precedente_m: float | None
    medido_en: datetime | None
    tendencia: str | None
    estado_fuente: str | None
    condicion: str | None
    percentil: float | None
    nivel_alerta_cm: float | None
    nivel_evacuacion_cm: float | None
    nivel_aguas_bajas_cm: float | None
    cero_ign_m: float | None
    serie: list[tuple[datetime, float]] = field(default_factory=list)
    dist_ruta_km: float | None = None
    tramo_id: int | None = None

    @property
    def valor_cm(self) -> float | None:
        return a_cm(self.valor_m)

    def estado_calculado(self) -> str | None:
        """Nuestra cascada, en cm. Ver `umbral.py`; NO se mezcla con tendencia."""
        return estado_por_umbral(
            self.valor_cm, self.nivel_alerta_cm, self.nivel_evacuacion_cm
        )


def _parsear_serie(crudo) -> list[tuple[datetime, float]]:
    """`timeseries` viene como STRING con un JSON adentro, no como array.

    `[["2026-08-10T15:28:00.000Z","3.61"], ...]`: el instante es ISO con `Z` y
    el valor es un string, no un número. Las dos cosas son del serializador de
    GeoServer, no del dato.
    """
    if not crudo:
        return []
    if isinstance(crudo, str):
        try:
            crudo = json.loads(crudo)
        except (ValueError, TypeError):
            return []
    salida: list[tuple[datetime, float]] = []
    for par in crudo or []:
        if not isinstance(par, (list, tuple)) or len(par) < 2:
            continue
        momento = _momento(par[0])
        valor = _numero(par[1])
        if momento is None or valor is None:
            continue
        salida.append((momento, valor))
    salida.sort()
    return salida


def parsear_estaciones(geojson: dict) -> list[EstacionWfs]:
    salida: list[EstacionWfs] = []
    for feature in (geojson or {}).get("features") or []:
        p = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if geom.get("type") != "Point" or len(coords) < 2:
            continue
        if p.get("unid") is None:
            continue
        salida.append(
            EstacionWfs(
                codigo=str(p["unid"]),
                serie_id=int(p["series_id"]) if p.get("series_id") is not None else None,
                nombre=(p.get("nombre") or "").strip() or None,
                rio=(p.get("rio") or "").strip() or None,
                tabla=(p.get("tabla") or "").strip() or None,
                lat=float(coords[1]),
                lon=float(coords[0]),
                valor_m=_numero(p.get("valor")),
                valor_precedente_m=_numero(p.get("valor_precedente")),
                medido_en=_momento(p.get("fecha")),
                tendencia=normalizar_tendencia(p.get("tendencia")),
                # `estado` llega vacío en las 271 sin umbral: sin umbral no hay
                # estado, y '' no es un estado. Se guarda 'sin_umbral' para
                # distinguir "la fuente no dijo" de "la fuente dijo normal".
                estado_fuente=(p.get("estado") or "").strip().lower() or None,
                condicion=(p.get("condicion") or "").strip() or None,
                percentil=_numero(p.get("percentil")),
                nivel_alerta_cm=a_cm(_umbral(p.get("nivel_de_alerta"))),
                nivel_evacuacion_cm=a_cm(_umbral(p.get("nivel_de_evacuacion"))),
                nivel_aguas_bajas_cm=a_cm(_umbral(p.get("nivel_de_aguas_bajas"))),
                cero_ign_m=_numero(p.get("cero_ign")),
                serie=_parsear_serie(p.get("timeseries")),
            )
        )
    return salida


# --------------------------------------------------------------------------
# CAUDAL OBSERVADO: SON 21 ESTACIONES, NO 360
# --------------------------------------------------------------------------
# `ultimos_caudales_con_timeseries` es la hermana de `ultimas_alturas_*`: mismo
# GeoServer, mismo `unid`, misma forma. Pero es mucho mas chica -- 21 features
# contra 360 (medido 2026-08-21) -- y el numero importa porque es facil leer
# "360 estaciones con caudal" del tamano de la capa de alturas. Las 21 no son
# una muestra: son las que tienen curva de descarga publicada, o sea el eje
# Parana/Paraguay/Uruguay de Prefectura (`tabla = alturas_prefe`, 15), cuatro
# telemetricas `sat2`, una del BDHI y el tunel subfluvial.
#
# QUE APORTA SOBRE LA ALTURA QUE YA LEEMOS
# La altura tiene un cero LOCAL y arbitrario: 700 cm en Corrientes y 700 cm en
# Santa Fe no son la misma crecida, y el umbral que los separa es de esa
# estacion y de ninguna otra (ver el COMMENT de `niveles_rio.nivel_cm`). El
# caudal es absoluto y aditivo: 17.420 m3/s es la misma agua en cualquier lado,
# se puede comparar entre estaciones y sumar aportes de tributarios. Es como
# razona el INA, y es lo que hoy `sources/ina/umbral.py` tiene que aproximar
# con una cascada por estacion.
#
# NO ES UNA SERIE NUEVA: ES LA MISMA ESTACION
# `unid` es la misma identidad que en alturas (ver `EstacionWfs.codigo`), asi
# que el caudal entra en la MISMA fila de `niveles_rio` cuando el instante
# coincide con el de la altura, y en una fila propia con `nivel_cm` NULL cuando
# no. Por eso el upsert de aca toca `caudal_m3s` y NADA MAS: escribir `nivel_cm`
# (aunque fuera NULL) pisaria la altura que `SQL_UPSERT_NIVEL` acaba de dejar en
# la misma corrida.
#
# LA TRAMPA DEL "Z" QUE NO ES UTC, Y QUE ACA SI ESTA
# En la capa de ALTURAS `fecha` coincide exacto con el ultimo punto de
# `timeseries` (verificado 2026-08-21 en 5 estaciones). En la de CAUDALES no:
# `fecha` va SIEMPRE 3 h adelante de `timeend` y del ultimo punto de la serie,
# con el MISMO valor (unid 103: fecha 16:08Z, serie 13:08Z, 203,58 en las dos;
# unid 8/19/30/55/57: fecha 03:00Z, serie 00:00Z). O sea: `fecha` es UTC de
# verdad -- es la que concuerda con la capa de alturas de la misma estacion -- y
# la serie embebida esta en hora ART con un `Z` que le puso GeoServer a un
# `timestamp` sin zona. Es la misma trampa que documenta `pluviometros.py`.
#
# Por eso la serie se corrige sumando el desfase, y no se confia en que el
# desfase sea 3 h: se VERIFICA por estacion contra `fecha` (mismo instante,
# mismo valor). Una estacion donde la verificacion no cierra pierde la serie y
# se cuenta en `series_descartadas`, pero conserva su ultimo valor. Escribir 7
# dias corridos 3 h seria peor que no escribirlos: quedarian intercalados con
# las alturas de la misma estacion como si fueran otro instante.

CAPA_CAUDALES_CAMPOS = (
    "unid,fecha,valor,valor_precedente,tendencia,nombre,tabla,geom,"
    "series_id,timeseries,timestart,timeend"
)

# Banda de plausibilidad, en m3/s. El maximo medido en la capa es 17.420
# (Parana en Santa Fe); la crecida historica del Parana de 1983 rondo los
# 60.000 m3/s. 100.000 deja lugar de sobra a un extremo real y ataja el
# centinela y el error de unidad. Un caudal NEGATIVO existe en la naturaleza
# (reflujo de marea), pero ninguna de las 21 estaciones es de marea, asi que
# aca un negativo es un sensor roto y no un rio que vuelve.
CAUDAL_MIN_M3S = 0.0
CAUDAL_MAX_M3S = 100_000.0


def caudal_plausible(valor: float) -> bool:
    return CAUDAL_MIN_M3S <= valor <= CAUDAL_MAX_M3S


@dataclass
class CaudalWfs:
    """Una feature de `ultimos_caudales_con_timeseries`, ya normalizada.

    `serie` viene YA corregida a UTC (ver el comentario de arriba) o vacia si la
    correccion no se pudo verificar contra `fecha`.
    """

    codigo: str
    serie_id: int | None
    nombre: str | None
    tabla: str | None
    lat: float
    lon: float
    valor_m3s: float | None
    valor_precedente_m3s: float | None
    medido_en: datetime | None
    tendencia: str | None
    serie: list[tuple[datetime, float]] = field(default_factory=list)
    serie_verificada: bool = False


# Tolerancia al comparar el ultimo punto de la serie contra `valor`. GeoServer
# NO redondea la serie a un numero fijo de decimales sino a CIFRAS
# SIGNIFICATIVAS: 203.578 -> "203.58" (2 decimales) pero 12798.334 -> "12798.3"
# (1 decimal). O sea el error de redondeo crece con el valor, asi que la
# tolerancia tiene que ser relativa, con un piso absoluto para los caudales
# chicos. Una tolerancia fija de 0,02 dejaba afuera a Confluencia (12798.334
# contra 12798.3, diferencia 0,034) por redondeo y no por desfase, que es
# justo lo contrario de lo que este control busca.
TOLERANCIA_CAUDAL_REL = 1e-5
TOLERANCIA_CAUDAL_PISO_M3S = 0.05


def _tolerancia_caudal(valor: float) -> float:
    return max(TOLERANCIA_CAUDAL_PISO_M3S, abs(valor) * TOLERANCIA_CAUDAL_REL)


def _corregir_serie(
    serie: list[tuple[datetime, float]],
    fecha: datetime | None,
    valor: float | None,
) -> tuple[list[tuple[datetime, float]], bool]:
    """Lleva la serie de hora ART a UTC, sólo si el desfase se puede verificar.

    Devuelve `(serie, verificada)`. La verificacion es: el ULTIMO punto de la
    serie tiene el mismo valor que `valor` y su instante mas el desfase da
    `fecha`. Si no cierra, se devuelve la serie VACIA: una serie corrida es
    peor que ninguna, porque queda intercalada con las alturas de la misma
    estacion como si fuera otro instante.
    """
    if not serie or fecha is None or valor is None:
        return [], False
    ultimo_momento, ultimo_valor = serie[-1]
    if abs(ultimo_valor - valor) > _tolerancia_caudal(valor):
        return [], False
    desfase = fecha - ultimo_momento
    if desfase < timedelta(0) or desfase > timedelta(hours=12):
        return [], False
    return [(m + desfase, v) for m, v in serie], True


def parsear_caudales(geojson: dict) -> list[CaudalWfs]:
    salida: list[CaudalWfs] = []
    for feature in (geojson or {}).get("features") or []:
        p = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if geom.get("type") != "Point" or len(coords) < 2:
            continue
        if p.get("unid") is None:
            continue
        valor = _numero(p.get("valor"))
        fecha = _momento(p.get("fecha"))
        serie, verificada = _corregir_serie(_parsear_serie(p.get("timeseries")), fecha, valor)
        salida.append(
            CaudalWfs(
                codigo=str(p["unid"]),
                serie_id=int(p["series_id"]) if p.get("series_id") is not None else None,
                nombre=(p.get("nombre") or "").strip() or None,
                tabla=(p.get("tabla") or "").strip() or None,
                lat=float(coords[1]),
                lon=float(coords[0]),
                valor_m3s=valor,
                valor_precedente_m3s=_numero(p.get("valor_precedente")),
                medido_en=fecha,
                tendencia=normalizar_tendencia(p.get("tendencia")),
                serie=serie,
                serie_verificada=verificada,
            )
        )
    return salida


# `caudal_m3s` y nada mas en el DO UPDATE: la altura de la misma estacion y el
# mismo instante la escribe `SQL_UPSERT_NIVEL` en esta misma corrida, y las dos
# tienen que poder convivir en la fila. `nombre_estacion`/`rio`/`geom` sólo se
# rellenan si estaban vacios, por lo mismo.
SQL_UPSERT_CAUDAL = """
INSERT INTO niveles_rio (
    codigo_estacion, nombre_estacion, rio, pais,
    nivel_cm, caudal_m3s, lluvia_mm, medido_en, capturado_en, emitido_en,
    carga, geom
) VALUES (
    %(codigo)s, %(nombre)s, NULL, 'AR',
    NULL, %(caudal)s, NULL, %(medido_en)s, now(), now(), 'vivo',
    CASE WHEN %(lat)s::float8 IS NULL OR %(lon)s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326)::geography
    END
)
ON CONFLICT (codigo_estacion, medido_en) DO UPDATE SET
    caudal_m3s      = EXCLUDED.caudal_m3s,
    nombre_estacion = COALESCE(niveles_rio.nombre_estacion, EXCLUDED.nombre_estacion),
    geom            = COALESCE(niveles_rio.geom, EXCLUDED.geom),
    capturado_en    = now()
RETURNING (xmax = 0) AS insertada
"""


def escribir_caudales(cur, caudales: list[CaudalWfs]) -> tuple[int, int, int]:
    """Upsert de `caudal_m3s`. Devuelve `(escritas, nuevas, fuera_de_banda)`.

    Escribe el ultimo valor (`fecha`) y, si la serie quedo verificada, los 7
    dias embebidos. La capa son 21 estaciones: la serie entera cuesta ~140
    filas por corrida y hace el backfill sin un pedido mas, al reves que en
    alturas, donde son 33.100 lecturas y por eso la serie va aparte.
    """
    escritas = nuevas = fuera = 0
    for c in caudales:
        puntos: dict[datetime, float] = {}
        for momento, valor in c.serie:
            puntos[momento] = valor
        if c.medido_en is not None and c.valor_m3s is not None:
            puntos[c.medido_en] = c.valor_m3s
        for momento in sorted(puntos):
            valor = puntos[momento]
            if not caudal_plausible(valor):
                fuera += 1
                log.warning("ina_wfs caudal: valor fuera de banda descartado "
                            "(%s m3/s en %s, estacion %s %s)",
                            valor, momento.isoformat(), c.codigo, c.nombre)
                continue
            cur.execute(SQL_UPSERT_CAUDAL, {
                "codigo": prefijo_codigo(c.codigo),
                "nombre": c.nombre,
                "caudal": round(valor, 2),
                "medido_en": momento,
                "lat": c.lat,
                "lon": c.lon,
            })
            escritas += 1
            if cur.fetchone()["insertada"]:
                nuevas += 1
    return escritas, nuevas, fuera


@dataclass
class TramoRio:
    unid: int
    series_id: int
    var_id: int | None
    variable: str | None
    nombre: str | None
    rio: str | None
    valor: float | None
    valor_precedente: float | None
    unidades: str | None
    tendencia: str | None
    condicion: str | None
    percentil: float | None
    percentiles: dict | None
    cero_ign_m: float | None
    medido_en: datetime | None
    geojson_linea: str | None


# La capa de tramos publica la variable por nombre, no por unidad. El mapeo es
# de dos entradas y va explícito porque `valor` NO se normaliza: en esta tabla
# conviven metros y m3/s, y guardar los dos "en cm" sería una trampa.
UNIDADES_POR_VAR = {2: "m", 4: "m3/s"}


def parsear_tramos(geojson: dict) -> list[TramoRio]:
    """`tramos_condicion_params` -> filas de `tramos_rio`.

    La geometría de la FEATURE es el punto de la estación; la traza del tramo
    está en la PROPIEDAD `geom_tramo`, un MultiLineString. Es al revés de lo que
    uno espera de un WFS y es fácil cargar 25 puntos creyendo que son 25 líneas.
    """
    salida: list[TramoRio] = []
    for feature in (geojson or {}).get("features") or []:
        p = feature.get("properties") or {}
        if p.get("unid") is None or p.get("series_id") is None:
            continue
        linea = p.get("geom_tramo")
        if isinstance(linea, dict):
            linea = json.dumps(linea)
        percentiles = p.get("percentiles")
        if isinstance(percentiles, str):
            try:
                percentiles = json.loads(percentiles)
            except (ValueError, TypeError):
                percentiles = None
        var_id = int(p["var_id"]) if p.get("var_id") is not None else None
        salida.append(
            TramoRio(
                unid=int(p["unid"]),
                series_id=int(p["series_id"]),
                var_id=var_id,
                variable=(p.get("variable") or "").strip() or None,
                nombre=(p.get("nombre") or "").strip() or None,
                rio=(p.get("rio") or "").strip() or None,
                valor=_numero(p.get("valor")),
                valor_precedente=_numero(p.get("valor_precedente")),
                unidades=UNIDADES_POR_VAR.get(var_id),
                tendencia=normalizar_tendencia(p.get("tendencia")),
                condicion=(p.get("condicion") or "").strip() or None,
                percentil=_numero(p.get("percentil")),
                percentiles=percentiles if isinstance(percentiles, dict) else None,
                cero_ign_m=_numero(p.get("cero_ign")),
                medido_en=_momento(p.get("fecha")),
                geojson_linea=linea,
            )
        )
    return salida


# ------------------------------------------------------- filtro por red vial


# Una sola consulta para las 360, no 360 consultas. El `<->` sobre el índice
# GIST de `red_vial.geom` hace de esto un barrido de índice por punto.
SQL_DISTANCIAS = """
SELECT p.codigo, t.id AS tramo_id,
       round((ST_Distance(t.geom, p.punto) / 1000)::numeric, 2) AS km
FROM (
    SELECT c AS codigo,
           ST_SetSRID(ST_MakePoint(lo, la), 4326)::geography AS punto
    FROM unnest(%(codigos)s::text[], %(lons)s::float8[], %(lats)s::float8[])
         AS u(c, lo, la)
) p
LEFT JOIN LATERAL (
    SELECT r.id, r.geom
    FROM red_vial r
    WHERE r.geom IS NOT NULL
    ORDER BY r.geom <-> p.punto
    LIMIT 1
) t ON true
"""


def anotar_distancia_a_ruta(cur, estaciones: list[EstacionWfs]) -> None:
    """Completa `dist_ruta_km` y `tramo_id` (in place) para todas de una vez."""
    if not estaciones:
        return
    cur.execute(
        SQL_DISTANCIAS,
        {
            "codigos": [e.codigo for e in estaciones],
            "lons": [e.lon for e in estaciones],
            "lats": [e.lat for e in estaciones],
        },
    )
    por_codigo = {f["codigo"]: f for f in cur.fetchall()}
    for est in estaciones:
        fila = por_codigo.get(est.codigo)
        if fila is None or fila["tramo_id"] is None:
            est.dist_ruta_km, est.tramo_id = None, None
        else:
            est.dist_ruta_km = float(fila["km"])
            est.tramo_id = int(fila["tramo_id"])


# --------------------------------------------------------------- persistencia


# UNIR, NO REEMPLAZAR. Y "unir" acá tiene una dirección concreta: **lo que la
# API a5 ya escribió NO se pisa**. Todos los campos de identidad y de umbral
# entran con `COALESCE(estaciones_hidro.x, EXCLUDED.x)`, o sea que el WFS sólo
# completa huecos.
#
# La dirección importa y se eligió midiendo, no por gusto. En la primera corrida
# el upsert iba al revés (`COALESCE(EXCLUDED.x, ...)`) y el WFS pisó la
# geometría de las 85 estaciones compartidas con SUS coordenadas: los tramos de
# `red_vial` cubiertos por las mismas 92 estaciones pasaron de 761 a 777 sin que
# nadie hubiera agregado una estación. Diferencias de decenas de metros entre
# dos catálogos del mismo organismo, invisibles fila por fila, que corrieron una
# métrica del observatorio un 2 %. Un upsert que cambia números sin agregar
# información es exactamente lo que no tiene que pasar.
#
# Además, a5 es la autoridad de esta fuente en todo lo que las dos publican:
#   * el UMBRAL: a5 tiene 96 estaciones con nivel de alerta y el WFS 89, y en
#     las 85 compartidas coinciden al centavo, así que preferir a5 no pierde
#     nada y protege los 7 que el WFS no publica;
#   * el NOMBRE y el RÍO: a5 dice "Río Paraná - Goya" y "PARANAMED"; el WFS dice
#     "Paraná - Goya" y `null`;
#   * `serie_id`: la serie canónica la eligió el barrido de a5 por cobertura y
#     cambiarla partiría la serie temporal bajo el mismo `codigo_estacion`
#     (verificado igual: en las 85 compartidas el `series_id` del WFS coincide
#     con el nuestro en las 85);
#   * y cinco campos que el WFS directamente no tiene: `percentiles_ref`,
#     `rango_desde`, `rango_hasta`, `registros_declarados`, `provincia`, `red`.
#
# Lo único que el WFS SÍ pisa siempre es lo que es estado del momento y no dato
# de catálogo: `tendencia_fuente`, `estado_fuente`, `valor_ultimo_cm`,
# `medido_ultimo_en`, `tabla_origen`, y `dist_ruta_km`/`tramo_id`, que son
# derivados de `red_vial` y se recalculan en cada barrido porque `red_vial`
# cambia.
#
# `activa` y `notas` NO se pisan nunca, como en el upsert de a5: son la decisión
# humana sobre esa estación.
SQL_UPSERT_ESTACION = """
INSERT INTO estaciones_hidro (
    operador, codigo, serie_id, nombre, rio, pais, geom,
    nivel_alerta_cm, nivel_evacuacion_cm, nivel_aguas_bajas_cm, cero_ign_m,
    dist_ruta_km, tramo_id, activa,
    origen_catalogo, tabla_origen, tendencia_fuente, estado_fuente,
    condicion_fuente, percentil_actual, valor_ultimo_cm, medido_ultimo_en,
    actualizado_en
) VALUES (
    'ina', %(codigo)s, %(serie_id)s, %(nombre)s, %(rio)s, 'AR',
    ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326)::geography,
    %(alerta)s, %(evacuacion)s, %(bajas)s, %(cero_ign)s,
    %(dist_km)s, %(tramo_id)s, %(activa)s,
    'wfs', %(tabla)s, %(tendencia)s, %(estado)s,
    %(condicion)s, %(percentil)s, %(valor_cm)s, %(medido_en)s,
    now()
)
ON CONFLICT (operador, codigo) DO UPDATE SET
    serie_id             = COALESCE(estaciones_hidro.serie_id, EXCLUDED.serie_id),
    nombre               = COALESCE(estaciones_hidro.nombre, EXCLUDED.nombre),
    rio                  = COALESCE(estaciones_hidro.rio, EXCLUDED.rio),
    geom                 = COALESCE(estaciones_hidro.geom, EXCLUDED.geom),
    nivel_alerta_cm      = COALESCE(estaciones_hidro.nivel_alerta_cm,
                                    EXCLUDED.nivel_alerta_cm),
    nivel_evacuacion_cm  = COALESCE(estaciones_hidro.nivel_evacuacion_cm,
                                    EXCLUDED.nivel_evacuacion_cm),
    nivel_aguas_bajas_cm = COALESCE(estaciones_hidro.nivel_aguas_bajas_cm,
                                    EXCLUDED.nivel_aguas_bajas_cm),
    cero_ign_m           = COALESCE(estaciones_hidro.cero_ign_m, EXCLUDED.cero_ign_m),
    dist_ruta_km         = EXCLUDED.dist_ruta_km,
    tramo_id             = EXCLUDED.tramo_id,
    origen_catalogo      = CASE WHEN estaciones_hidro.origen_catalogo = 'wfs'
                                THEN 'wfs' ELSE 'a5+wfs' END,
    tabla_origen         = COALESCE(EXCLUDED.tabla_origen,
                                    estaciones_hidro.tabla_origen),
    tendencia_fuente     = EXCLUDED.tendencia_fuente,
    estado_fuente        = EXCLUDED.estado_fuente,
    condicion_fuente     = COALESCE(EXCLUDED.condicion_fuente,
                                    estaciones_hidro.condicion_fuente),
    percentil_actual     = COALESCE(EXCLUDED.percentil_actual,
                                    estaciones_hidro.percentil_actual),
    valor_ultimo_cm      = EXCLUDED.valor_ultimo_cm,
    medido_ultimo_en     = EXCLUDED.medido_ultimo_en,
    actualizado_en       = now()
RETURNING (xmax = 0) AS insertada
"""


SQL_UPSERT_TRAMO = """
INSERT INTO tramos_rio (
    unid, series_id, var_id, variable, nombre, rio,
    valor, valor_precedente, unidades, tendencia, condicion, percentil,
    percentiles, cero_ign_m, medido_en, geom, capturado_en, actualizado_en
) VALUES (
    %(unid)s, %(series_id)s, %(var_id)s, %(variable)s, %(nombre)s, %(rio)s,
    %(valor)s, %(valor_precedente)s, %(unidades)s, %(tendencia)s, %(condicion)s,
    %(percentil)s, %(percentiles)s::jsonb, %(cero_ign)s, %(medido_en)s,
    CASE WHEN %(linea)s::text IS NULL THEN NULL
         ELSE ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%(linea)s::text), 4326))::geography
    END,
    now(), now()
)
ON CONFLICT (unid, series_id) DO UPDATE SET
    var_id           = EXCLUDED.var_id,
    variable         = EXCLUDED.variable,
    nombre           = EXCLUDED.nombre,
    rio              = EXCLUDED.rio,
    valor            = EXCLUDED.valor,
    valor_precedente = EXCLUDED.valor_precedente,
    unidades         = EXCLUDED.unidades,
    tendencia        = EXCLUDED.tendencia,
    condicion        = EXCLUDED.condicion,
    percentil        = EXCLUDED.percentil,
    percentiles      = COALESCE(EXCLUDED.percentiles, tramos_rio.percentiles),
    cero_ign_m       = COALESCE(EXCLUDED.cero_ign_m, tramos_rio.cero_ign_m),
    medido_en        = EXCLUDED.medido_en,
    geom             = COALESCE(EXCLUDED.geom, tramos_rio.geom),
    actualizado_en   = now()
RETURNING (xmax = 0) AS insertada
"""


# --------------------------------------------------------------------------
# DUPLICADAS: el precio de unir dos catálogos del mismo organismo
# --------------------------------------------------------------------------
# `a5` publica la MISMA escala física bajo dos ids de estación distintos.
# Medido: Rosario del Tala es la estación 2 y también la 2203, a 18 m una de
# otra; Paraná-Goya es la 2132 y la 6569, a 0 m; el Túnel Subfluvial es la 2356
# y la 5901, a 31 m y con el MISMO nivel de alerta (470 cm). Y no llegaron con
# el WFS: 2356 y 5901 ya estaban las dos entre nuestras 92 desde el barrido de
# a5. El catálogo viejo ya venía con duplicados y nadie los había mirado.
#
# No se borra ninguna: las dos existen en la fuente y las dos tienen serie. Se
# elige una CANÓNICA y se marca la otra, para que el motor no cuente dos veces
# la misma evidencia sobre el mismo tramo (`WHERE duplicada_de IS NULL`).
#
# LA PROXIMIDAD SOLA NO ALCANZA, Y ES EL ERROR QUE ESTE BLOQUE EVITA
# ------------------------------------------------------------------
# La primera versión de esto marcaba por distancia y nada más, con 500 m. Sobre
# los datos reales fusionó 17 pares y varios estaban MAL, todos por el mismo
# motivo: en una obra hidráulica hay dos escalas distintas en el mismo punto del
# mapa, una aguas arriba y otra aguas abajo, y miden cosas diferentes.
#
#   * Salto Grande Arriba (77, alerta 35,50 m) y Salto Grande Abajo (78, alerta
#     17,30 m): el catálogo les da las MISMAS coordenadas (0,0 m de distancia) y
#     son los dos lados de la represa. Fusionarlas apaga un limnímetro real.
#   * Dique Belén / Dique Sotomayor: "Embalse" y "Aguas abajo", el mismo caso.
#   * Cruz Bajada: embalse, azud aguas abajo y canal, tres escalas en 120 m.
#
# Así que la distancia pasa a ser condición NECESARIA y no suficiente, y se le
# suman dos condiciones que sí distinguen esos casos:
#
#   1. Los umbrales no pueden CONTRADECIRSE. Dos escalas con nivel de alerta
#      35,50 m y 17,30 m no son la misma escala, estén donde estén. La
#      tolerancia no es cero porque el mismo punto aparece con umbrales
#      levemente distintos según el catálogo (Itatí: 680 vs 684 cm), y eso es
#      redondeo, no desacuerdo.
#   2. Y además tiene que haber una razón POSITIVA para creer que son la misma:
#      o el umbral coincide, o un nombre contiene al otro ("La Paz" dentro de
#      "Paraná - La Paz"). "Embalse" y "Aguas abajo" no se contienen: es
#      exactamente lo que los separa.
#
# El sesgo es deliberado y va hacia NO fusionar. Dejar dos filas de la misma
# escala hace que el motor cuente dos veces una evidencia; fusionar dos escalas
# distintas APAGA un sensor y nadie se entera. El segundo error es peor.
METROS_MISMA_ESCALA = 500.0

# Tolerancia para decidir que dos umbrales "no se contradicen": 10 cm o el 2 %,
# lo que sea mayor. 10 cm cubre el redondeo de un catálogo que publica en metros
# con dos decimales; el 2 % cubre las escalas altas (Salto Grande Arriba declara
# 35,50 m, donde 10 cm sería una exigencia absurda). Con esta regla 680 y 684 cm
# son el mismo umbral y 1.730 y 3.550 cm no.
TOLERANCIA_UMBRAL_CM = 10.0
TOLERANCIA_UMBRAL_REL = 0.02

# Largo mínimo del nombre corto para aceptar la contención. Sin él, un nombre de
# tres letras se mete adentro de cualquier cosa.
MINIMO_NOMBRE = 5


def _normalizar_nombre(texto: str | None) -> str:
    """'Paraná - La Paz' -> 'paranalapaz'. Sin acentos, sin puntuación."""
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return "".join(c for c in plano.lower() if c.isalnum())


def umbrales_se_contradicen(a_cm_: float | None, b_cm_: float | None) -> bool:
    """True si los dos umbrales existen y son incompatibles. Ver el bloque de arriba."""
    if a_cm_ is None or b_cm_ is None:
        return False
    a, b = float(a_cm_), float(b_cm_)
    tolerancia = max(TOLERANCIA_UMBRAL_CM, TOLERANCIA_UMBRAL_REL * max(abs(a), abs(b)))
    return abs(a - b) > tolerancia


def es_misma_escala(a: dict, b: dict) -> bool:
    """¿Son dos filas de la MISMA escala física? Función pura, sin base.

    `a` y `b` traen `nombre` y `nivel_alerta_cm`; la distancia ya la filtró la
    consulta. Ver el bloque de comentarios de arriba para por qué la distancia
    sola no alcanza y por qué el sesgo va hacia no fusionar.
    """
    if umbrales_se_contradicen(a.get("nivel_alerta_cm"), b.get("nivel_alerta_cm")):
        return False
    umbral_coincide = (
        a.get("nivel_alerta_cm") is not None and b.get("nivel_alerta_cm") is not None
    )
    na, nb = _normalizar_nombre(a.get("nombre")), _normalizar_nombre(b.get("nombre"))
    corto, largo = (na, nb) if len(na) <= len(nb) else (nb, na)
    nombre_contiene = len(corto) >= MINIMO_NOMBRE and corto in largo
    return umbral_coincide or nombre_contiene


def canonica(a: dict, b: dict) -> tuple[dict, dict]:
    """Devuelve `(canónica, duplicada)` de un par que ya se sabe la misma escala.

    En orden: (1) la que tiene umbral oficial —es lo único que esta fuente
    aporta y sin él la fila es una serie relativa más—; (2) a igualdad, la que
    tiene más filas en `niveles_rio`, o sea historia ya cargada, porque mover la
    canónica a la otra tiraría esa historia fuera de toda consulta; (3) a
    igualdad, el código más corto y después el menor alfabéticamente: es un
    desempate arbitrario, pero ESTABLE, para que dos corridas no se turnen la
    marca y el `duplicada_de` no oscile.
    """
    def peso(x: dict) -> tuple:
        return (
            x.get("nivel_alerta_cm") is not None,
            int(x.get("filas") or 0),
            -len(str(x["codigo"])),
            # negado por comparación de strings: se invierte al final
        )

    pa, pb = peso(a), peso(b)
    if pa != pb:
        return (a, b) if pa > pb else (b, a)
    return (a, b) if str(a["codigo"]) < str(b["codigo"]) else (b, a)


# Candidatas: sólo el filtro geométrico, que es lo único que conviene hacer en
# la base. La decisión la toman las funciones puras de arriba, que son
# testeables sin Postgres.
SQL_CANDIDATAS_DUPLICADAS = """
WITH conteo AS (
    SELECT e.id, e.codigo, e.nombre, e.geom, e.nivel_alerta_cm,
           (SELECT count(*) FROM niveles_rio n
             WHERE n.codigo_estacion = 'ina:' || e.codigo) AS filas
    FROM estaciones_hidro e
    WHERE e.operador = 'ina' AND e.geom IS NOT NULL
)
SELECT a.codigo AS cod_a, a.nombre AS nom_a, a.nivel_alerta_cm AS alerta_a,
       a.filas AS filas_a,
       b.codigo AS cod_b, b.nombre AS nom_b, b.nivel_alerta_cm AS alerta_b,
       b.filas AS filas_b,
       round(ST_Distance(a.geom, b.geom)::numeric, 1) AS metros
FROM conteo a
JOIN conteo b ON b.id > a.id AND ST_DWithin(a.geom, b.geom, %(metros)s)
ORDER BY metros
"""


def marcar_duplicadas(cur, metros: float = METROS_MISMA_ESCALA) -> list[dict]:
    """Recalcula `duplicada_de` de cero. Idempotente por construcción.

    Se limpia la columna antes de recalcular: si un umbral cambia y dos
    estaciones dejan de ser la misma, la marca vieja tiene que desaparecer sola.

    Las cadenas se aplanan (si A apunta a B y B apunta a C, A termina apuntando
    a C) porque una consulta que filtra `duplicada_de IS NULL` no sigue punteros:
    dejar a A apuntando a un B que tampoco es canónico sería una marca que no
    señala a ninguna fila viva.
    """
    cur.execute(
        "UPDATE estaciones_hidro SET duplicada_de = NULL "
        "WHERE operador = 'ina' AND duplicada_de IS NOT NULL"
    )
    cur.execute(SQL_CANDIDATAS_DUPLICADAS, {"metros": metros})
    candidatas = [dict(f) for f in cur.fetchall()]

    perdedor_de: dict[str, tuple[str, float]] = {}
    for par in candidatas:
        a = {"codigo": str(par["cod_a"]), "nombre": par["nom_a"],
             "nivel_alerta_cm": par["alerta_a"], "filas": par["filas_a"]}
        b = {"codigo": str(par["cod_b"]), "nombre": par["nom_b"],
             "nivel_alerta_cm": par["alerta_b"], "filas": par["filas_b"]}
        if not es_misma_escala(a, b):
            continue
        gana, pierde = canonica(a, b)
        anterior = perdedor_de.get(pierde["codigo"])
        if anterior is None or par["metros"] < anterior[1]:
            perdedor_de[pierde["codigo"]] = (gana["codigo"], float(par["metros"]))

    def raiz(codigo: str, visitados: set[str] | None = None) -> str:
        visitados = visitados or set()
        destino = perdedor_de.get(codigo)
        if destino is None or destino[0] in visitados:
            return codigo
        visitados.add(codigo)
        return raiz(destino[0], visitados)

    salida: list[dict] = []
    for codigo, (hacia, metros_par) in sorted(perdedor_de.items()):
        final = raiz(hacia)
        if final == codigo:
            continue
        cur.execute(
            "UPDATE estaciones_hidro SET duplicada_de = %s "
            "WHERE operador = 'ina' AND codigo = %s RETURNING nombre",
            (final, codigo),
        )
        fila = cur.fetchone()
        salida.append({"codigo": codigo, "nombre": fila["nombre"] if fila else None,
                       "cod_b": final, "metros": metros_par})
    return salida


# --------------------------------------------------------------------------
# EL DETECTOR DE UMBRAL SOSPECHOSO, APLICADO A TODA LA RED
# --------------------------------------------------------------------------
# El de `catalogo.py` sólo mira filas `es_historico`, porque nació con la carga
# de 30 años de las 92. Las 275 estaciones nuevas no tienen historia: lo único
# que hay de ellas son los 7 días embebidos. Este es el mismo criterio —si la
# MEDIANA de la serie ya está por encima del umbral, el umbral no es un
# umbral— pero sobre TODAS las filas de `niveles_rio`, con un mínimo de
# muestras para que "mediana" signifique algo.
#
# Lo que cambia con la muestra chica hay que decirlo: con 7 días una estación
# que está pasando una crecida real da mediana por encima del umbral y aparece
# acá sin que su umbral tenga nada de malo. Por eso la consulta devuelve
# `muestras` y `dias`, y por eso la columna importa: 30 días de muestra sobre
# una estación es un indicio, 20 años son una condena.
SQL_UMBRAL_SOSPECHOSO_TODAS = """
SELECT e.codigo, e.nombre, e.rio, e.origen_catalogo,
       e.nivel_alerta_cm,
       count(*) AS muestras,
       count(*) FILTER (WHERE n.es_historico) AS muestras_historicas,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm)::numeric, 0)
           AS mediana_cm,
       round(100.0 * count(*) FILTER (WHERE n.nivel_cm >= e.nivel_alerta_cm)
             / count(*), 1) AS pct_en_alerta
FROM estaciones_hidro e
JOIN niveles_rio n ON n.codigo_estacion = 'ina:' || e.codigo
WHERE e.operador = 'ina' AND e.nivel_alerta_cm IS NOT NULL
GROUP BY 1, 2, 3, 4, 5
HAVING count(*) >= %(minimo)s
   AND percentile_cont(0.5) WITHIN GROUP (ORDER BY n.nivel_cm) >= e.nivel_alerta_cm
ORDER BY pct_en_alerta DESC
"""

MINIMO_MUESTRAS_UMBRAL = 20


def umbrales_sospechosos(cur, minimo: int = MINIMO_MUESTRAS_UMBRAL) -> list[dict]:
    cur.execute(SQL_UMBRAL_SOSPECHOSO_TODAS, {"minimo": minimo})
    return [dict(f) for f in cur.fetchall()]


# ------------------------------------------------------------ sincronización


@dataclass
class Resultado:
    features: int = 0
    escritas: int = 0
    nuevas: int = 0
    con_umbral: int = 0
    cerca_de_ruta: int = 0
    tramos_features: int = 0
    tramos_escritos: int = 0
    tramos_nuevos: int = 0
    niveles_escritos: int = 0
    niveles_nuevos: int = 0
    niveles_fuera_de_banda: int = 0
    duplicadas: list[dict] = field(default_factory=list)
    sospechosas: list[dict] = field(default_factory=list)
    estaciones: list[EstacionWfs] = field(default_factory=list)


def escribir_serie(cur, est: EstacionWfs) -> tuple[int, int, int]:
    """Vuelca los 7 días embebidos de una estación en `niveles_rio`.

    Devuelve `(escritas, nuevas, fuera_de_banda)`. Reutiliza el upsert de la
    fuente a5 (`carga = 'vivo'`, `emitido_en` que no se corre hacia adelante en
    las filas que ya estaban) porque es LA MISMA serie de la misma estación
    llegando por otro endpoint: partirla en dos convenciones sería inventar una
    diferencia que no existe.

    La banda de plausibilidad es la de `fuente.py` y hace falta acá también: la
    capa trae `Dique Sotomayor - Embalse` con 451,03 m, que no es un centinela
    sino una cota IGN absoluta publicada en el campo de una altura de regla.
    Entra igual al `numeric(10,2)`, así que sólo la banda la para.
    """
    escritas = nuevas = fuera = 0
    for momento, valor_m in est.serie:
        if not nivel_plausible(valor_m):
            fuera += 1
            log.warning("ina_wfs: valor fuera de banda descartado (%s m en %s, "
                        "estación %s %s)", valor_m, momento.isoformat(),
                        est.codigo, est.nombre)
            continue
        cur.execute(
            SQL_UPSERT_NIVEL,
            (
                prefijo_codigo(est.codigo), est.nombre, est.rio, "AR",
                a_cm(valor_m), momento,
                est.lat, est.lon, est.lon, est.lat,
            ),
        )
        escritas += 1
        if cur.fetchone()["insertada"]:
            nuevas += 1
    return escritas, nuevas, fuera


def sincronizar(
    cur,
    radio_km: float = RADIO_RUTA_KM,
    dry_run: bool = False,
    con_series: bool = True,
    con_tramos: bool = True,
) -> Resultado:
    """Barrido completo de la capa: estaciones + serie de 7 días + tramos de río.

    Es el hermano de `catalogo.sincronizar()`, no su reemplazo: aquél trae los
    96 umbrales oficiales de la API a5 y éste trae las 360 estaciones. Correr
    los dos, en cualquier orden, deja la unión; correr sólo éste PERDERÍA los 7
    umbrales que la capa no publica.
    """
    res = Resultado()

    campos = None if con_series else CAMPOS_LIVIANOS
    estaciones = parsear_estaciones(pedir_capa(CAPA_ALTURAS, campos))
    res.features = len(estaciones)
    res.estaciones = estaciones
    res.con_umbral = sum(1 for e in estaciones if e.nivel_alerta_cm is not None)

    anotar_distancia_a_ruta(cur, estaciones)
    res.cerca_de_ruta = sum(
        1 for e in estaciones
        if e.dist_ruta_km is not None and e.dist_ruta_km <= radio_km
    )

    if dry_run:
        return res

    for est in estaciones:
        cerca = est.dist_ruta_km is not None and est.dist_ruta_km <= radio_km
        cur.execute(
            SQL_UPSERT_ESTACION,
            {
                "codigo": est.codigo,
                "serie_id": est.serie_id,
                "nombre": est.nombre,
                "rio": est.rio,
                "lat": est.lat,
                "lon": est.lon,
                "alerta": est.nivel_alerta_cm,
                "evacuacion": est.nivel_evacuacion_cm,
                "bajas": est.nivel_aguas_bajas_cm,
                "cero_ign": est.cero_ign_m,
                "dist_km": est.dist_ruta_km,
                "tramo_id": est.tramo_id,
                # Mismo criterio que el filtro de a5: una estación a más de
                # 15 km de cualquier tramo no puede informar sobre ninguna ruta.
                # Entra igual al catálogo (unir, no descartar) pero apagada, así
                # que no aparece en la consulta en vivo ni en la del motor.
                "activa": cerca,
                "tabla": est.tabla,
                "tendencia": est.tendencia,
                "estado": est.estado_fuente or "sin_umbral",
                "condicion": est.condicion,
                "percentil": est.percentil,
                "valor_cm": est.valor_cm,
                "medido_en": est.medido_en,
            },
        )
        res.escritas += 1
        if cur.fetchone()["insertada"]:
            res.nuevas += 1

        if con_series and est.serie:
            e, n, f = escribir_serie(cur, est)
            res.niveles_escritos += e
            res.niveles_nuevos += n
            res.niveles_fuera_de_banda += f

    if con_tramos:
        tramos = parsear_tramos(pedir_capa(CAPA_TRAMOS))
        res.tramos_features = len(tramos)
        for tramo in tramos:
            cur.execute(
                SQL_UPSERT_TRAMO,
                {
                    "unid": tramo.unid,
                    "series_id": tramo.series_id,
                    "var_id": tramo.var_id,
                    "variable": tramo.variable,
                    "nombre": tramo.nombre,
                    "rio": tramo.rio,
                    "valor": tramo.valor,
                    "valor_precedente": tramo.valor_precedente,
                    "unidades": tramo.unidades,
                    "tendencia": tramo.tendencia,
                    "condicion": tramo.condicion,
                    "percentil": tramo.percentil,
                    "percentiles": json.dumps(tramo.percentiles) if tramo.percentiles else None,
                    "cero_ign": tramo.cero_ign_m,
                    "medido_en": tramo.medido_en,
                    "linea": tramo.geojson_linea,
                },
            )
            res.tramos_escritos += 1
            if cur.fetchone()["insertada"]:
                res.tramos_nuevos += 1

    res.duplicadas = marcar_duplicadas(cur)
    for fila in res.duplicadas:
        log.warning("ina_wfs: %s (%s) es la misma escala que %s a %s m: "
                    "marcada duplicada_de", fila["codigo"], fila["nombre"],
                    fila["cod_b"], fila["metros"])

    res.sospechosas = umbrales_sospechosos(cur)
    for fila in res.sospechosas:
        log.warning(
            "ina_wfs: umbral sospechoso en %s (%s): alerta %s cm pero la mediana "
            "de %s muestras es %s cm -> %s%% del tiempo 'en alerta'",
            fila["codigo"], fila["nombre"], fila["nivel_alerta_cm"],
            fila["muestras"], fila["mediana_cm"], fila["pct_en_alerta"],
        )
    return res


# --------------------------------------------------------- crudo estable


def contenido_snapshot(geojson: dict) -> str:
    """El documento crudo: sólo `type` + `features`, sin lo volátil de GeoServer.

    Mismo patrón que `sources/ina/pluviometros.py::contenido_snapshot` (no se
    reutiliza esa porque `pluviometros` importa de este módulo — reutilizarla
    cerraría un ciclo de imports — y porque la clave natural es otra: acá es
    `(unid, series_id)`, el par estación+serie de la capa de alturas). La
    cabecera (`timeStamp`, `numberMatched`, `totalFeatures`, `crs`) y el `id`
    de cada feature cambian en CADA pedido aunque el dato sea el mismo: si
    entraran al hash, cada corrida guardaría un crudo nuevo sin que nada
    hubiera cambiado de verdad.
    """
    def clave(f: dict) -> tuple:
        p = f.get("properties") or {}
        return (str(p.get("unid") or ""), str(p.get("series_id") or ""))

    features = sorted(
        (
            {"type": "Feature", "geometry": f.get("geometry"), "properties": f.get("properties") or {}}
            for f in (geojson.get("features") or [])
        ),
        key=clave,
    )
    return json.dumps(
        {"type": "FeatureCollection", "features": features},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )


# -------------------------------------------------------------------- fuente


class FuenteInaWfs(FuenteBase):
    """En vivo: un GET liviano por corrida, 360 lecturas, sin la serie embebida.

    Pide la capa SIN `timeseries` (`propertyName`), que es 8 veces más chica:
    189 kB contra 1,5 MB. La serie de 7 días la trae `sincronizar`, a mano,
    cuando hace falta un backfill; repetirla cada 180 min sería reescribir siete
    veces la misma semana y unos 4 GB de crudo al año.
    """

    clave = "ina_wfs"
    itera_corredores = False  # el litoral no es c1/c2/c3

    def __init__(self, con_series: bool = False):
        self.con_series = con_series
        self._estaciones = 0
        self._filas = 0
        self._con_umbral = 0
        self._en_alerta: list[str] = []
        self._caudal_estaciones = 0
        self._caudal_filas = 0
        self._caudal_nuevas = 0
        self._caudal_fuera = 0
        self._caudal_sin_serie: list[str] = []
        self._caudal_error: str | None = None

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        campos = None if self.con_series else CAMPOS_LIVIANOS
        geojson = pedir_capa(CAPA_ALTURAS, campos)
        texto = contenido_snapshot(geojson)
        yield DocumentoCrudo(
            url=url_capa(CAPA_ALTURAS, campos),
            contenido_texto=texto,
            content_type="application/json",
            id_externo=f"ina-wfs-{datetime.now(timezone.utc).date().isoformat()}",
            metadatos={
                "capa": CAPA_ALTURAS,
                "features": len(geojson.get("features") or []),
                "con_series": self.con_series,
            },
        )

        # La capa de caudal va en su PROPIO documento: es otra capa, con otro
        # contrato y otro tamano (21 features contra 360), y mezclarlas en un
        # solo crudo haria que un cambio en cualquiera de las dos rompiera el
        # `repetido` de la otra. Si se cae, no se lleva la altura: son 21
        # estaciones contra 360, y la altura es la que sostiene la senal del
        # motor.
        try:
            caudales = pedir_capa(CAPA_CAUDALES, CAPA_CAUDALES_CAMPOS)
        except ErrorIna as exc:
            self._caudal_error = str(exc)
            log.warning("ina_wfs: la capa de caudal no respondio: %s", exc)
            return
        yield DocumentoCrudo(
            url=url_capa(CAPA_CAUDALES, CAPA_CAUDALES_CAMPOS),
            contenido_texto=contenido_snapshot(caudales),
            content_type="application/json",
            id_externo=f"ina-wfs-caudal-{datetime.now(timezone.utc).date().isoformat()}",
            metadatos={
                "capa": CAPA_CAUDALES,
                "features": len(caudales.get("features") or []),
            },
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un nivel de río no es un hecho vial reportado: va a `niveles_rio`."""
        return []

    def _leer(self, doc: DocumentoCrudo) -> list[EstacionWfs]:
        if not doc.contenido_texto:
            return []
        try:
            return parsear_estaciones(json.loads(doc.contenido_texto))
        except (ValueError, TypeError) as exc:
            raise ErrorIna(f"la capa WFS no vino como GeoJSON: {exc}") from exc

    def _persistir_caudal(self, cur, doc: DocumentoCrudo) -> dict:
        if not doc.contenido_texto:
            return {"encontrados": 0, "nuevos": 0}
        try:
            caudales = parsear_caudales(json.loads(doc.contenido_texto))
        except (ValueError, TypeError) as exc:
            raise ErrorIna(f"la capa de caudal no vino como GeoJSON: {exc}") from exc
        self._caudal_estaciones = len(caudales)
        self._caudal_sin_serie = [
            f"{c.codigo} {c.nombre}" for c in caudales if not c.serie_verificada
        ]
        con_dato = [c for c in caudales if c.medido_en is not None and c.valor_m3s is not None]
        if not con_dato:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run
            self._imprimir_dry_run_caudal(con_dato)
            return {"encontrados": len(con_dato), "nuevos": 0}

        escritas, nuevas, fuera = escribir_caudales(cur, con_dato)
        self._caudal_filas, self._caudal_nuevas, self._caudal_fuera = escritas, nuevas, fuera
        log.info("ina_wfs caudal -> %d lecturas de %d estaciones (%d nuevas)",
                 escritas, len(caudales), nuevas)
        return {"encontrados": escritas, "nuevos": nuevas}

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        if (doc.metadatos or {}).get("capa") == CAPA_CAUDALES:
            return self._persistir_caudal(cur, doc)
        estaciones = self._leer(doc)
        self._estaciones = len(estaciones)
        self._con_umbral = sum(1 for e in estaciones if e.nivel_alerta_cm is not None)
        # La cascada propia, no el `estado` de la fuente: es lo que después va a
        # leer el motor, así que se calcula acá y se compara con el de la fuente
        # en el log si difieren (hoy no difieren en ninguna de las 89).
        self._en_alerta = [
            f"{e.codigo} {e.nombre}"
            for e in estaciones
            if e.estado_calculado() in ("alerta", "evacuacion")
        ]

        filas: list[tuple] = []
        for est in estaciones:
            if est.medido_en is None or est.valor_m is None:
                continue
            if not nivel_plausible(est.valor_m):
                log.warning("ina_wfs: valor fuera de banda descartado (%s m, "
                            "estación %s %s)", est.valor_m, est.codigo, est.nombre)
                continue
            filas.append(
                (
                    prefijo_codigo(est.codigo), est.nombre, est.rio, "AR",
                    est.valor_cm, est.medido_en,
                    est.lat, est.lon, est.lon, est.lat,
                )
            )
        self._filas = len(filas)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run
            self._imprimir_dry_run(estaciones, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        nuevas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT_NIVEL, fila)
            if cur.fetchone()["insertada"]:
                nuevas += 1
        log.info("ina_wfs -> %d lecturas de %d estaciones (%d nuevas)",
                 len(filas), self._estaciones, nuevas)
        return {"encontrados": len(filas), "nuevos": nuevas}

    def nota(self) -> str | None:
        partes = [
            f"estaciones en la capa: {self._estaciones}",
            f"con umbral oficial: {self._con_umbral}",
            f"lecturas: {self._filas}",
        ]
        if self._en_alerta:
            partes.append("por encima del umbral: " + ", ".join(self._en_alerta[:5]))
        if self._caudal_error:
            partes.append(f"caudal: SIN RESPUESTA ({self._caudal_error[:120]})")
        else:
            caudal = (f"caudal: {self._caudal_estaciones} estaciones, "
                      f"{self._caudal_filas} lecturas, {self._caudal_nuevas} nuevas")
            if self._caudal_fuera:
                caudal += f", {self._caudal_fuera} fuera de banda"
            # Se publica siempre, tambien cuando es 0: una serie descartada es
            # una decision nuestra de no escribir, no un dato que no llego.
            caudal += f", {len(self._caudal_sin_serie)} sin serie verificable"
            partes.append(caudal)
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info("ina_wfs: %d lecturas de %d estaciones (%d con umbral, %d sobre umbral)",
                 self._filas, self._estaciones, self._con_umbral, len(self._en_alerta))
        log.info("ina_wfs caudal: %d lecturas de %d estaciones (%d nuevas, %d fuera de "
                 "banda, %d sin serie verificable)",
                 self._caudal_filas, self._caudal_estaciones, self._caudal_nuevas,
                 self._caudal_fuera, len(self._caudal_sin_serie))

    @staticmethod
    def _imprimir_dry_run(estaciones: list[EstacionWfs], filas: list[tuple]) -> None:
        print(f"\n[dry-run] niveles_rio (INA WFS) estaciones={len(estaciones)} "
              f"filas={len(filas)}")
        print(f"  {'estacion':<12} {'nombre':<28} {'medido_en (UTC)':<26} "
              f"{'nivel_cm':>10}  {'estado':<11} tendencia")
        for est in estaciones[:10]:
            if est.medido_en is None or est.valor_cm is None:
                continue
            print(f"  {prefijo_codigo(est.codigo):<12} {str(est.nombre)[:28]:<28} "
                  f"{est.medido_en.isoformat():<26} {est.valor_cm:>10}  "
                  f"{str(est.estado_calculado() or '-'):<11} {est.tendencia or '-'}")
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} filas más (no se escriben en dry-run)")


    @staticmethod
    def _imprimir_dry_run_caudal(caudales: list[CaudalWfs]) -> None:
        print(f"\n[dry-run] niveles_rio.caudal_m3s (INA WFS) estaciones={len(caudales)}")
        print(f"  {'estacion':<12} {'nombre':<30} {'medido_en (UTC)':<26} "
              f"{'m3/s':>12}  {'tendencia':<9} serie")
        for c in sorted(caudales, key=lambda c: -(c.valor_m3s or 0)):
            print(f"  {prefijo_codigo(c.codigo):<12} {str(c.nombre)[:30]:<30} "
                  f"{c.medido_en.isoformat():<26} {c.valor_m3s:>12,.2f}  "
                  f"{str(c.tendencia or '-'):<9} "
                  f"{len(c.serie) if c.serie_verificada else 'sin verificar'}")


# ------------------------------------------------------------------- CLI mínima
#
# NO se agrega un subcomando a `cli.py`: el módulo se invoca directo.
#
#   cd ingest
#   uv run python -m sources.ina.wfs sincronizar [--dry-run] [--sin-series]
#   uv run python -m sources.ina.wfs vivo [--dry-run]


def _main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m sources.ina.wfs")
    sub = parser.add_subparsers(dest="comando", required=True)

    s = sub.add_parser("sincronizar", help="capa WFS -> estaciones_hidro + tramos_rio")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--sin-series", action="store_true",
                   help="no bajar los 7 días embebidos (payload 8x más chico)")
    s.add_argument("--sin-tramos", action="store_true")
    s.add_argument("--radio-km", type=float, default=RADIO_RUTA_KM)

    v = sub.add_parser("vivo", help="una corrida de la fuente, sin el runner")
    v.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            if args.comando == "sincronizar":
                res = sincronizar(
                    cur,
                    radio_km=args.radio_km,
                    dry_run=args.dry_run,
                    con_series=not args.sin_series,
                    con_tramos=not args.sin_tramos,
                )
                _imprimir(res, args.dry_run)
            else:
                fuente = FuenteInaWfs()
                for doc in fuente.descargar():
                    fuente.persistir_extra(None if args.dry_run else cur, doc)
                print(fuente.nota())
        if not args.dry_run:
            con.commit()
    finally:
        con.close()
    return 0


def _imprimir(res: Resultado, dry_run: bool) -> None:
    print(f"\ncapa WFS: {res.features} estaciones, {res.con_umbral} con umbral "
          f"oficial, {res.cerca_de_ruta} a <= 15 km de un tramo de red_vial")
    if dry_run:
        print("[dry-run] no se escribió nada")
        return
    print(f"estaciones_hidro: {res.escritas} escritas ({res.nuevas} nuevas)")
    print(f"niveles_rio:      {res.niveles_escritos} filas "
          f"({res.niveles_nuevos} nuevas, {res.niveles_fuera_de_banda} fuera de banda)")
    print(f"tramos_rio:       {res.tramos_escritos} escritos "
          f"({res.tramos_nuevos} nuevos) de {res.tramos_features} features")
    if res.duplicadas:
        print(f"\nDUPLICADAS ({len(res.duplicadas)}): misma escala física bajo dos ids")
        for f in res.duplicadas:
            print(f"  {f['codigo']:>6} {str(f['nombre'])[:34]:<34} -> {f['cod_b']:>6} "
                  f"({f['metros']} m)")
    if res.sospechosas:
        print(f"\nUMBRAL SOSPECHOSO ({len(res.sospechosas)}): la mediana de la serie "
              f"ya está por encima del nivel de alerta")
        print(f"  {'cod':>6} {'nombre':<28} {'alerta':>8} {'mediana':>8} "
              f"{'muestras':>9} {'% alerta':>9}")
        for f in res.sospechosas:
            print(f"  {f['codigo']:>6} {str(f['nombre'])[:28]:<28} "
                  f"{f['nivel_alerta_cm']:>8} {f['mediana_cm']:>8} "
                  f"{f['muestras']:>9} {f['pct_en_alerta']:>9}")


if __name__ == "__main__":
    sys.exit(_main())
