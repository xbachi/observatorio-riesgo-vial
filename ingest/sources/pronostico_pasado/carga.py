"""Qué decía el pronóstico antes: backfill para el backtest.

    GET https://previous-runs-api.open-meteo.com/v1/forecast
        ?latitude=..&longitude=..
        &hourly=precipitation,precipitation_previous_day1,...,precipitation_previous_day8
        &past_days=N&forecast_days=0

EL AGUJERO QUE TAPA
===================
`core/backtest.py` puede preguntar si el motor acertó, pero sobre el pasado sólo
puede mirar lo que capturamos EN VIVO. `weather_samples` guarda el pronóstico con
su `emitido_en`, sí — pero sólo desde que la fuente `clima` existe y sólo en las
horas en que el scheduler corrió. Para todo lo anterior, y para cada hueco, la
pregunta *"cuando el motor dijo WATCH a 24 h, ¿qué decía el pronóstico en ese
momento?"* no tiene respuesta. Y sin esa respuesta **no se puede separar un error
del MOTOR de un error del PRONÓSTICO**, que son dos cosas distintas y se arreglan
distinto.

Es el mismo agujero que `event_revisiones` (migración 053) tapó para los eventos.

QUÉ DEVUELVE LA API
===================
Para cada hora, el valor del mejor pronóstico y además lo que decía la corrida de
hace 1, 2, … 8 días. Medido el 2026-08-21: `past_days=180` responde 4.344 horas y
los ocho niveles existen.

Ejemplo real, punto de Santa Fe, 2026-08-18 12:00:

    mejor estimación         1,9 mm
    corrida de 1 día antes   0,1 mm
    corrida de 2 días antes  0,0 mm
    corrida de 3 días antes  0,7 mm

A 24 h de anticipo el pronóstico se perdió esa lluvia. Eso es exactamente lo que
hay que poder medir antes de vender una anticipación.

POR QUÉ NO ES UNA FUENTE DEL SCHEDULER
======================================
El pasado no cambia: correrlo en cada ciclo sería reescribir lo mismo. Y el
volumen obliga a acotarlo — 2.163 celdas × 180 días × 24 h × 9 anticipos son
84.000 millones de filas. Por eso el cargador pide SIEMPRE un rango de fechas y
un conjunto de celdas, y por defecto usa **las celdas donde de verdad pasó algo
en ese rango**: comparar un pronóstico con la realidad sólo tiene sentido donde
hay realidad registrada.

CUOTA
=====
Clave `open_meteo`, la misma de `clima`, `inundacion`, `reanalisis` y
`clima_ensemble`. Cada coordenada cuenta como una llamada y el tope es de 600 por
minuto, así que se respeta el mismo ritmo por punto que `clima`. Un backfill
grande se corta solo al agotar la cuota y lo dice; no se rompe.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

import httpx

from core.cuotas import reservar_llamada_persistida
from core.db import obtener_conexion

log = logging.getLogger(__name__)

CLAVE_CUOTA = "open_meteo"
URL_BASE = "https://previous-runs-api.open-meteo.com/v1/forecast"
FUENTE = "open-meteo"

TIMEOUT_S = 120.0
REINTENTOS = 1
TZ_ART = "America/Argentina/Buenos_Aires"

# Los mismos de `clima`: el tope es del proveedor, no de la fuente.
LOTE_PUNTOS = 50
TOPE_POR_MINUTO = 600
MARGEN_RITMO = 0.85
SEGUNDOS_POR_PUNTO = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)
ESPERA_429_S = 62.0

# Anticipos que publica la API. Verificado 2026-08-21: hasta `day8`.
ANTICIPO_MAX = 8

# Variables que se pueden pedir. Se arranca con lluvia porque es la que sostiene
# la senal `lluvia` del motor y la que tiene umbral oficial del SMN acumulable.
VARIABLES_SOPORTADAS = ("precipitation", "wind_gusts_10m", "snowfall")
VARIABLES_POR_DEFECTO = ("precipitation",)

# Tope duro de dias hacia atras. Medido: 180 responde. Mas no se probo, y pedir
# a ciegas un rango que la API recorta en silencio daria un backfill con huecos
# que nadie notaria.
DIAS_MAX = 180


class ErrorPronosticoPasado(RuntimeError):
    """Error no recuperable de la API de corridas anteriores."""


# --------------------------------------------------------------- que celdas


# Las celdas donde hay realidad registrada en el rango: un pronostico solo se
# puede comparar contra algo que paso. Se toman los eventos con tramo matcheado
# (`evento_tramo`, migracion 074) y su celda de clima (`tramo_celda_clima`).
SQL_CELDAS_CON_HECHOS = """
SELECT DISTINCT c.lat::float8 AS lat, c.lon::float8 AS lon, count(*) OVER () AS total
  FROM events e
  JOIN evento_tramo et      ON et.event_id = e.id
  JOIN tramo_celda_clima tc ON tc.tramo_id = et.tramo_id
  JOIN celdas_clima c       ON c.id = tc.celda_id
 WHERE e.ocurrido_desde < %(hasta)s
   AND (e.ocurrido_hasta IS NULL OR e.ocurrido_hasta >= %(desde)s)
"""

SQL_CELDAS_CON_IMPACTO_VERIFICADO = """
SELECT DISTINCT c.lat::float8 AS lat, c.lon::float8 AS lon
  FROM impactos i
  JOIN tramo_celda_clima tc ON tc.tramo_id = i.tramo_id
  JOIN celdas_clima c       ON c.id = tc.celda_id
 WHERE i.verificado_en IS NOT NULL
"""

SQL_TODAS = "SELECT lat::float8 AS lat, lon::float8 AS lon FROM celdas_clima ORDER BY lat, lon"

# Donde hay con qué comparar: los puntos con MEDICIÓN de una estación real en el
# rango (pluviómetros del INA, OHMC, tiepre). No son celdas de `celdas_clima`
# sino las coordenadas de las estaciones, y eso es a propósito: verificar el
# pronóstico contra el pluviómetro exige pedirlo EN el pluviómetro, no en el
# centroide de una celda de 0,35° que puede estar a 20 km.
#
# Es la única verificación disponible que NO depende de la verdad de campo VIAL:
# contesta si acierta el PRONÓSTICO, que es una pregunta distinta —y previa— a
# si acierta el motor.
SQL_CELDAS_CON_ESTACION = """
SELECT DISTINCT lat_r::float8 AS lat, lon_r::float8 AS lon
  FROM weather_samples
 WHERE NOT es_pronostico
   AND estacion IS NOT NULL
   AND precipitacion_mm IS NOT NULL
   AND medido_en >= %(desde)s
   AND medido_en < %(hasta)s
"""


def celdas_objetivo(
    cur, desde: date, hasta: date, *, todas: bool = False,
    solo_verificados: bool = False, en_estaciones: bool = False,
    limite: int | None = None,
) -> list[tuple[float, float]]:
    if todas:
        cur.execute(SQL_TODAS)
    elif en_estaciones:
        cur.execute(SQL_CELDAS_CON_ESTACION,
                    {"desde": desde, "hasta": hasta + timedelta(days=1)})
    elif solo_verificados:
        cur.execute(SQL_CELDAS_CON_IMPACTO_VERIFICADO)
    else:
        cur.execute(SQL_CELDAS_CON_HECHOS, {"desde": desde, "hasta": hasta})
    puntos = [(float(f["lat"]), float(f["lon"])) for f in cur.fetchall()]
    puntos.sort()
    return puntos[:limite] if limite else puntos


# ------------------------------------------------------------------ presupuesto


@dataclass
class Presupuesto:
    celdas: int = 0
    dias: int = 0
    variables: int = 0
    anticipos: int = 0

    @property
    def llamadas(self) -> int:
        """Una por coordenada: el rango de fechas va en el MISMO pedido."""
        return self.celdas

    @property
    def filas(self) -> int:
        return self.celdas * self.dias * 24 * self.variables * (self.anticipos + 1)


def presupuestar(celdas: int, desde: date, hasta: date,
                 variables: Iterable[str], anticipos: int) -> Presupuesto:
    return Presupuesto(celdas=celdas, dias=(hasta - desde).days + 1,
                       variables=len(tuple(variables)), anticipos=anticipos)


# --------------------------------------------------------------------- pedido


def _campos(variables: Iterable[str], anticipos: int) -> list[str]:
    campos: list[str] = []
    for v in variables:
        campos.append(v)
        campos.extend(f"{v}_previous_day{i}" for i in range(1, anticipos + 1))
    return campos


def _parametros(puntos: list[tuple[float, float]], dias_atras: int,
                variables: Iterable[str], anticipos: int) -> dict:
    return {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in puntos),
        "hourly": ",".join(_campos(variables, anticipos)),
        "past_days": dias_atras,
        # 0 y no 1: esta tabla es sobre el PASADO. Lo que viene lo trae `clima`
        # en vivo, con su `emitido_en` de verdad.
        "forecast_days": 0,
        "timezone": TZ_ART,
        "timeformat": "iso8601",
    }


def pedir(puntos: list[tuple[float, float]], dias_atras: int,
          variables: Iterable[str], anticipos: int) -> tuple[str, str]:
    parametros = _parametros(puntos, dias_atras, variables, anticipos)
    url = f"{URL_BASE}?{httpx.QueryParams(parametros)}"
    ultimo: Exception | None = None
    for _ in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cli:
                r = cli.get(URL_BASE, params=parametros)
            if r.status_code == 429:
                log.warning("pronostico_pasado: 429, se espera %.0f s", ESPERA_429_S)
                time.sleep(ESPERA_429_S)
                ultimo = ErrorPronosticoPasado(f"429: {r.text[:200]}")
                continue
            r.raise_for_status()
            return r.text, url
        except Exception as exc:  # noqa: BLE001
            ultimo = exc
    raise ErrorPronosticoPasado(f"falló tras {REINTENTOS + 1} intentos: {ultimo}")


# --------------------------------------------------------------------- parseo


@dataclass
class Fila:
    lat: float
    lon: float
    variable: str
    medido_en: datetime
    dias_de_anticipo: int
    valor: float
    # El punto por el que se PREGUNTÓ. No es (lat, lon): todo endpoint de
    # Open-Meteo snapea a la grilla de su modelo (medido 2026-08-21: se pidió
    # -51.6808,-72.0783 y respondió -51.704746,-72.131165). Sin esto el join
    # con `weather_samples` da cero pares, que se ve igual que un pronóstico
    # sin destreza. Ver migración 128.
    lat_pedida: float | None = None
    lon_pedida: float | None = None


@dataclass
class Parseo:
    filas: list[Fila] = field(default_factory=list)
    puntos: int = 0
    descartes: dict = field(default_factory=dict)

    def _contar(self, motivo: str) -> None:
        self.descartes[motivo] = self.descartes.get(motivo, 0) + 1


def _momento(texto) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto))
    except ValueError:
        return None


def parsear(crudo: str, variables: Iterable[str], anticipos: int,
            desde: date | None = None,
            pedidos: list[tuple[float, float]] | None = None) -> Parseo:
    """Respuesta -> filas. `desde` recorta lo que la API devuelve de más.

    `pedidos` son las coordenadas que se pidieron, EN ORDEN. Se aparean por
    posición y nunca por cercanía: la API snapea a la grilla del modelo, y
    aparear por distancia sería adivinar — con estaciones a pocos km adivinaría
    mal justo donde más importa.

    `past_days` cuenta días hacia atrás desde HOY, así que pedir un rango viejo
    arrastra todo lo que hay en el medio. Recortar acá y no en el pedido es lo
    barato: la llamada cuesta lo mismo y las filas de más sí cuestan.
    """
    salida = Parseo()
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError) as exc:
        raise ErrorPronosticoPasado(f"la API no devolvió JSON: {exc}") from exc
    bloques = datos if isinstance(datos, list) else [datos]
    salida.puntos = len(bloques)

    if pedidos is not None and len(pedidos) != len(bloques):
        # Sin correspondencia por posición no se sabe qué punto originó cada
        # bloque. Se sigue sin el punto pedido antes que con uno equivocado.
        log.warning("pronostico_pasado: %d bloques para %d pedidos, se pierde "
                    "el punto de origen", len(bloques), len(pedidos))
        pedidos = None

    for i, bloque in enumerate(bloques):
        lat, lon = bloque.get("latitude"), bloque.get("longitude")
        horario = bloque.get("hourly") or {}
        tiempos = [_momento(t) for t in (horario.get("time") or [])]
        if lat is None or lon is None or not tiempos:
            salida._contar("bloque_incompleto")
            continue
        lat_ped, lon_ped = pedidos[i] if pedidos else (None, None)
        for variable in variables:
            for anticipo in range(0, anticipos + 1):
                clave = variable if anticipo == 0 else f"{variable}_previous_day{anticipo}"
                serie = horario.get(clave)
                if serie is None:
                    # Que un anticipo no venga NO es un error: la API publica
                    # hasta donde tiene archivo. Se cuenta y se sigue.
                    salida._contar(f"sin_{clave}")
                    continue
                for t, v in zip(tiempos, serie):
                    if t is None or v is None:
                        # Un hueco es un hueco: no se escribe un 0 que despues
                        # se leeria como "el modelo pronostico seco".
                        salida._contar("hueco")
                        continue
                    if desde is not None and t.date() < desde:
                        continue
                    salida.filas.append(Fila(
                        lat=float(lat), lon=float(lon), variable=variable,
                        medido_en=t, dias_de_anticipo=anticipo,
                        valor=round(float(v), 2),
                        lat_pedida=lat_ped, lon_pedida=lon_ped,
                    ))
    return salida


# --------------------------------------------------------------- persistencia

SQL_UPSERT = """
INSERT INTO pronostico_pasado (fuente, lat, lon, variable, medido_en,
                               dias_de_anticipo, valor, lat_pedida, lon_pedida)
SELECT %(fuente)s, %(lat)s, %(lon)s, %(variable)s, m.medido, %(anticipo)s,
       m.valor, %(lat_pedida)s, %(lon_pedida)s
  FROM unnest(%(momentos)s::timestamptz[], %(valores)s::numeric[]) AS m(medido, valor)
ON CONFLICT (fuente, lat_r, lon_r, variable, medido_en, dias_de_anticipo)
DO UPDATE SET valor      = EXCLUDED.valor,
              lat_pedida = EXCLUDED.lat_pedida,
              lon_pedida = EXCLUDED.lon_pedida,
              capturado_en = now()
RETURNING (xmax = 0) AS insertada
"""


def escribir(cur, filas: list[Fila]) -> tuple[int, int]:
    """Upsert por `(punto, variable, anticipo)` en un `unnest`.

    De a una fila serían decenas de miles de round-trips por celda. Se agrupa y
    se manda cada grupo en un solo INSERT, igual que `sources/ina/carga.py`.
    """
    grupos: dict[tuple, list[Fila]] = {}
    for f in filas:
        grupos.setdefault(
            (round(f.lat, 4), round(f.lon, 4), f.variable, f.dias_de_anticipo,
             f.lat_pedida, f.lon_pedida), []
        ).append(f)

    escritas = nuevas = 0
    for (lat, lon, variable, anticipo, lat_ped, lon_ped), grupo in grupos.items():
        # Dos filas con la misma clave en el MISMO INSERT rompen el ON CONFLICT
        # ("cannot affect row a second time"). Se queda la última leída.
        por_momento = {f.medido_en: f.valor for f in grupo}
        cur.execute(SQL_UPSERT, {
            "fuente": FUENTE, "lat": lat, "lon": lon, "variable": variable,
            "anticipo": anticipo,
            "lat_pedida": lat_ped, "lon_pedida": lon_ped,
            "momentos": list(por_momento.keys()),
            "valores": list(por_momento.values()),
        })
        for fila in cur.fetchall():
            escritas += 1
            if fila["insertada"]:
                nuevas += 1
    return escritas, nuevas


# ------------------------------------------------------------------- cargador


@dataclass
class Resultado:
    presupuesto: Presupuesto = field(default_factory=Presupuesto)
    celdas: int = 0
    celdas_pedidas: int = 0
    filas_leidas: int = 0
    filas_escritas: int = 0
    filas_nuevas: int = 0
    sin_cuota: int = 0
    descartes: dict = field(default_factory=dict)
    dry_run: bool = False


def cargar(
    desde: date,
    hasta: date,
    *,
    variables: Iterable[str] = VARIABLES_POR_DEFECTO,
    anticipos: int = ANTICIPO_MAX,
    todas: bool = False,
    solo_verificados: bool = False,
    en_estaciones: bool = False,
    limite: int | None = None,
    dry_run: bool = False,
    hoy: date | None = None,
) -> Resultado:
    hoy = hoy or date.today()
    variables = tuple(variables)

    if hasta < desde:
        raise ValueError("--hasta es anterior a --desde")
    if hasta > hoy:
        raise ValueError(f"--hasta no puede pasar de hoy ({hoy.isoformat()}): "
                         "el futuro lo trae `clima` en vivo, con su emitido_en real")
    desconocidas = [v for v in variables if v not in VARIABLES_SOPORTADAS]
    if desconocidas:
        raise ValueError(f"variables no soportadas: {desconocidas}. "
                         f"Soportadas: {list(VARIABLES_SOPORTADAS)}")
    if not 0 <= anticipos <= ANTICIPO_MAX:
        raise ValueError(f"--anticipos entre 0 y {ANTICIPO_MAX}")

    dias_atras = (hoy - desde).days
    if dias_atras > DIAS_MAX:
        # Se corta acá y no en la API: pedir un rango que el servidor recorta
        # en silencio deja un backfill con huecos que nadie nota.
        raise ValueError(
            f"--desde no puede ser anterior a {(hoy - timedelta(days=DIAS_MAX)).isoformat()} "
            f"(hoy - {DIAS_MAX} días): es lo último que se verificó que la API "
            "responde. Para más atrás hace falta el archivo de ERA5 "
            "(`cli.py reanalisis cargar`), que es otra cosa: es lo que PASÓ, no "
            "lo que se pronosticaba."
        )

    with obtener_conexion() as con, con.cursor() as cur:
        puntos = celdas_objetivo(cur, desde, hasta, todas=todas,
                                 solo_verificados=solo_verificados,
                                 en_estaciones=en_estaciones, limite=limite)

    res = Resultado(dry_run=dry_run, celdas=len(puntos))
    res.presupuesto = presupuestar(len(puntos), desde, hasta, variables, anticipos)
    if not puntos:
        return res
    if dry_run:
        return res

    lotes = [puntos[i:i + LOTE_PUNTOS] for i in range(0, len(puntos), LOTE_PUNTOS)]
    log.info("pronostico_pasado: %d celdas en %d lotes, %s..%s, %d anticipos",
             len(puntos), len(lotes), desde, hasta, anticipos)

    with obtener_conexion() as con, con.cursor() as cur:
        for n, lote in enumerate(lotes):
            arranque = time.monotonic()
            if not all(reservar_llamada_persistida(CLAVE_CUOTA) for _ in lote):
                res.sin_cuota += len(lote)
                log.warning("pronostico_pasado: cuota %s agotada en el lote %d", CLAVE_CUOTA, n)
                break
            crudo, _ = pedir(lote, dias_atras, variables, anticipos)
            parseo = parsear(crudo, variables, anticipos, desde=desde, pedidos=lote)
            for motivo, veces in parseo.descartes.items():
                res.descartes[motivo] = res.descartes.get(motivo, 0) + veces
            res.celdas_pedidas += len(lote)
            res.filas_leidas += len(parseo.filas)
            escritas, nuevas = escribir(cur, parseo.filas)
            res.filas_escritas += escritas
            res.filas_nuevas += nuevas
            # Commit por lote: un backfill largo que se corta no pierde lo que
            # ya bajó, y lo que ya bajó no hace falta volver a pedirlo.
            con.commit()
            log.info("pronostico_pasado: lote %d/%d -> %d filas (%d nuevas)",
                     n + 1, len(lotes), escritas, nuevas)
            piso = len(lote) * SEGUNDOS_POR_PUNTO
            resto = piso - (time.monotonic() - arranque)
            if resto > 0 and n < len(lotes) - 1:
                time.sleep(resto)
    return res


__all__ = [
    "ANTICIPO_MAX", "CLAVE_CUOTA", "DIAS_MAX", "ErrorPronosticoPasado", "Fila",
    "FUENTE", "Parseo", "Presupuesto", "Resultado", "URL_BASE",
    "VARIABLES_POR_DEFECTO", "VARIABLES_SOPORTADAS", "cargar", "celdas_objetivo",
    "escribir", "parsear", "pedir", "presupuestar",
]
