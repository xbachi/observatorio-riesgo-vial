"""Fuente ina_pronostico: pronostico OFICIAL de nivel de rio del INA.

Ver FUENTE.md para el contrato verificado en vivo, el criterio de filtro de
estaciones y por que el ensamble se colapsa al maximo.

Decision de diseño (la misma que `ana`/`clima`/`inundacion`/`ina`): un nivel
PRONOSTICADO no es un evento ni una observacion, es una serie temporal. Por eso
`extraer` devuelve siempre `[]` y las filas se escriben en `pronostico_nivel`
desde el hook `persistir_extra(cur, doc)`. En dry-run el runner pasa `cur=None`
y aca solo se imprime lo que se escribiria.

UN `DocumentoCrudo` POR SERIE (no uno por corrida, al reves que `ina`
observado): el catalogo de pronostico no tiene un endpoint multi-serie como
`/a5/obs/puntual/observaciones`, asi que cada `(seriesId, calId)` es un POST
propio. Partirlo por serie tambien deja que una serie que no cambio entre
corridas se deduplique sola por `contenido_hash` sin arrastrar a las demas.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

import httpx

import core.http as http_pol
from core.db import obtener_conexion
from core.modelos import Observacion
from core.calidad import BalanceDescarga
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

CLAVE = "ina_pronostico"

URL_SERIES = "https://alerta.ina.gob.ar/pub/datos/seriesProno"
URL_DATOS = "https://alerta.ina.gob.ar/pub/datos/datosProno"

# `var_id` = 2, "Altura hidrometrica" (pronostico): el MISMO var_id que usa el
# catalogo OBSERVADO de `ina` (`sources/ina/catalogo.py:VAR_ALTURA`) para la
# altura instantanea de la que sale `estaciones_hidro.nivel_alerta_cm`. Es la
# unica variable de pronostico directamente comparable contra ese umbral: las
# otras del mismo catalogo (`var_id` 36 marea, 39 media diaria, 40 caudal,
# 67 media semanal) son promedios o variables distintas y compararlas contra
# un umbral instantaneo subestimaria el pico, o de plano compararia cosas
# distintas. Ver FUENTE.md, "Por que var_id=2 y no las otras".
VAR_ID_ALTURA = 2

# Horizonte pedido a `datosProno`. El modelo real que responde (semanal,
# diario u horario segun la calibracion) decide cuantos puntos entran ahi
# adentro; pedir de mas no cuesta nada extra, el servidor devuelve lo que
# tiene.
DIAS_VENTANA = 30

# El timeout y el ritmo minimo salen de la politica (`core/http.py`,
# `config/politicas_http.yaml:ina_pronostico`), no de una constante aca: es
# el mismo patron que `conae`, la unica otra fuente que hoy adopta
# `core.http.cliente`.

# El INA no marca zona horaria en `forecastdate`/`timestart`/`timeend`: llegan
# "naive" mientras que `creationTime`/`responseTimestamp` del MISMO payload si
# la traen (`-03:00` y sin marca, respectivamente) y describen el mismo
# instante -- verificado en vivo el 2026-08-17: `responseTimestamp` =
# "2026-08-17T14:55:44" y `creationTime` = "2026-08-17T14:55:44-03:00". Mismo
# criterio que `sources/ana` (Argentina sin horario de verano desde 2009) y
# que los pluviometros del INA (`sources/ina/pluviometros.py`): se interpreta
# como ART y se guarda en UTC.
TZ_ART = timezone(timedelta(hours=-3))

# Envelope del payload de la API. El contrato verificado en vivo usa siempre
# "data" en las dos llamadas (`seriesProno` y `datosProno`); las otras claves
# son defensivas, por si el INA cambia de forma como ya hizo en otros
# endpoints del mismo organismo (ver sources/ina/wfs.py, que usa "features").
CLAVES_ENVELOPE = ("data", "series", "results", "forecast", "values")


class ErrorInaPronostico(RuntimeError):
    """Error no recuperable del servicio de pronostico del INA."""


# --------------------------------------------------------------------- config

SQL_ESTACIONES_CON_UMBRAL = """
SELECT codigo
  FROM estaciones_hidro
 WHERE operador = 'ina' AND activa AND nivel_alerta_cm IS NOT NULL
 ORDER BY codigo
"""


def estaciones_con_umbral() -> set[str]:
    """Codigos de `estaciones_hidro` (INA, activas, con umbral oficial).

    Es el filtro de "no bajar todo el pais": de las ~367 estaciones del INA en
    el catalogo, solo las que tienen `nivel_alerta_cm` pueden alimentar la
    señal `rio_pronostico` (compara contra ESE umbral). Abre su propia
    conexion, como `conae`: `descargar` corre antes de que el runner abra la
    transaccion del documento.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_ESTACIONES_CON_UMBRAL)
            filas = cur.fetchall()
        con.commit()
    finally:
        con.close()
    return {str(f["codigo"]) for f in filas}


# --------------------------------------------------------------------- parseo


def _lista_de(payload: dict) -> list[dict]:
    for clave in CLAVES_ENVELOPE:
        valor = payload.get(clave)
        if isinstance(valor, list):
            return valor
    return []


def _momento_art(texto: str | None) -> datetime | None:
    """'2026-08-17T12:00:00' (ART, sin marca) -> datetime en UTC.

    Si el texto SI trae offset (no se vio en vivo, pero no cuesta nada
    respetarlo si algun dia el INA lo agrega), se usa tal cual.
    """
    if not texto:
        return None
    ingenuo = datetime.fromisoformat(texto)
    if ingenuo.tzinfo is not None:
        return ingenuo.astimezone(timezone.utc)
    return ingenuo.replace(tzinfo=TZ_ART).astimezone(timezone.utc)


def parsear_series_prono(payload: str) -> list[dict]:
    """JSON de `/pub/datos/seriesProno` -> lista de series del catalogo.

    Devuelve TODAS las series (cualquier `var_id`, cualquier estacion): el
    filtro por umbral y por variable lo aplica `descargar()`, que es quien
    tiene el contexto (la lista de codigos con umbral) para hacerlo. Esta
    funcion es pura a proposito, para poder testearla sin base.
    """
    datos = json.loads(payload)
    salida: list[dict] = []
    for fila in _lista_de(datos):
        if fila.get("seriesid") is None or fila.get("sitecode") is None:
            continue
        salida.append(
            {
                "seriesid": int(fila["seriesid"]),
                "sitecode": str(fila["sitecode"]),
                "estacion_nombre": fila.get("estacion_nombre"),
                "varid": int(fila["varid"]) if fila.get("varid") is not None else None,
                "var_nombre": fila.get("var_nombre"),
                "calid": int(fila["calid"]) if fila.get("calid") is not None else None,
                "cal_name": fila.get("cal_name"),
                "forecastdate": fila.get("forecastdate"),
            }
        )
    return salida


def parsear_datos_prono(payload: str) -> dict:
    """JSON de `/pub/datos/datosProno` -> serie lista para persistir.

    Devuelve `{estacion, lat, lon, unidad, cal_id, emitido_en, filas}` con
    `filas = [{"valido_en": datetime UTC, "valor": float}, ...]` ORDENADAS por
    `valido_en`.

    COLAPSO DEL ENSAMBLE: verificado en vivo que `datosProno` puede traer mas
    de un `valor` para el mismo `timestart` (Corrientes/calId=289 trae 3 por
    cada semana pronosticada: son calibraciones/miembros distintos del mismo
    instante, no acumulados de un periodo -- `timestart == timeend` siempre en
    lo verificado). El schema de `pronostico_nivel` guarda UN valor por
    `(serie_id, emitido_en, valido_en)`, asi que hay que elegir uno: se toma
    el MAXIMO, mismo criterio conservador que usa `_leer_crecidas_pronosticadas`
    con el pico de GloFAS dentro de la ventana -- para una señal que compara
    contra un umbral importa el peor escenario del ensamble, no el promedio.
    """
    datos = json.loads(payload)
    header = datos.get("responseHeader") or {}

    por_instante: dict[datetime, float] = {}
    for fila in _lista_de(datos):
        momento = _momento_art(fila.get("timestart"))
        valor = fila.get("valor")
        if momento is None or valor is None:
            continue
        valor = float(valor)
        actual = por_instante.get(momento)
        if actual is None or valor > actual:
            por_instante[momento] = valor

    filas = [
        {"valido_en": momento, "valor": valor}
        for momento, valor in sorted(por_instante.items())
    ]

    estacion_id = header.get("estacion_id")
    return {
        "estacion": str(estacion_id) if estacion_id is not None else None,
        "lat": header.get("lat"),
        "lon": header.get("lon"),
        "unidad": header.get("unit_abrev"),
        "cal_id": int(header["calid"]) if header.get("calid") is not None else None,
        "emitido_en": _momento_art(header.get("forecastdate")),
        "filas": filas,
    }


# ------------------------------------------------------------------- descarga


def pedir_series_prono() -> tuple[str, str]:
    url = f"{URL_SERIES}?format=json"
    with http_pol.cliente(CLAVE) as cliente:
        respuesta = cliente.get(url)
    respuesta.raise_for_status()
    return respuesta.text, url


def pedir_datos_prono(series_id: int, cal_id: int, desde: date, hasta: date) -> tuple[str, str]:
    parametros = {
        "request": "datosProno",
        "timeStart": desde.isoformat(),
        "timeEnd": hasta.isoformat(),
        "seriesId": series_id,
        "format": "json",
        "calId": cal_id,
    }
    with http_pol.cliente(CLAVE) as cliente:
        respuesta = cliente.post(URL_DATOS, data=parametros)
    respuesta.raise_for_status()
    url = f"{URL_DATOS}?{httpx.QueryParams(parametros)}"
    return respuesta.text, url


# -------------------------------------------------------------------- upsert

SQL_UPSERT = f"""
INSERT INTO pronostico_nivel (
    serie_id, estacion, lat, lon, geom,
    emitido_en, valido_en, valor, unidad, cal_id, capturado_en
) VALUES (
    %s, %s, %s, %s,
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END,
    %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN}
)
ON CONFLICT (serie_id, emitido_en, valido_en) DO UPDATE SET
    valor        = EXCLUDED.valor,
    unidad       = EXCLUDED.unidad,
    cal_id       = EXCLUDED.cal_id,
    capturado_en = EXCLUDED.capturado_en
    -- Mismo patrón que `sources/inpres/fuente.py`, y acá pesa más que en
    -- ninguna: la fuente relee las series ENTERAS cada 6 h (ver la nota de la
    -- migración 088), así que sin este WHERE las 610 filas se reescribirían
    -- cuatro veces por día y `capturado_en` dejaría de significar "cuándo
    -- vimos este valor por primera vez".
    WHERE pronostico_nivel.valor  IS DISTINCT FROM EXCLUDED.valor
       OR pronostico_nivel.unidad IS DISTINCT FROM EXCLUDED.unidad
       OR pronostico_nivel.cal_id IS DISTINCT FROM EXCLUDED.cal_id
RETURNING (xmax = 0) AS insertada
"""


# -------------------------------------------------------------------- fuente


class FuenteInaPronostico(FuenteBase):
    """Un `DocumentoCrudo` por serie; sin observaciones, solo `pronostico_nivel`."""

    requiere_mediciones = True
    clave = CLAVE
    itera_corredores = False  # las estaciones que cubre no son c1/c2/c3
    persistir_extra_en_reproceso = True  # es serie pura: releer reescribe igual

    def __init__(self) -> None:
        self._series_bajadas = 0
        self._series_sin_dato = 0
        self._series_con_error: list[str] = []
        self._filas = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        codigos = estaciones_con_umbral()
        if not codigos:
            raise ErrorInaPronostico(
                "estaciones_hidro no tiene estaciones del INA con umbral oficial: "
                "correr primero `uv run cli.py ina catalogo`"
            )

        crudo_series, _url_series = pedir_series_prono()
        catalogo = parsear_series_prono(crudo_series)
        objetivo = [
            s for s in catalogo
            if s["varid"] == VAR_ID_ALTURA and s["sitecode"] in codigos
        ]
        if not objetivo:
            log.warning(
                "ina_pronostico: ninguna serie de altura (var_id=%d) del catalogo "
                "coincide con una estacion con umbral oficial (%d candidatas)",
                VAR_ID_ALTURA, len(codigos),
            )
            return

        hoy = datetime.now(TZ_ART).date()
        hasta = hoy + timedelta(days=DIAS_VENTANA)

        self.balance_descarga = BalanceDescarga(previstos=len(objetivo))
        for serie in objetivo:
            try:
                crudo, url = pedir_datos_prono(serie["seriesid"], serie["calid"], hoy, hasta)
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                self.balance_descarga.fallo(exc)
                etiqueta = f"{serie['sitecode']}:{serie['calid']}"
                self._series_con_error.append(etiqueta)
                log.warning(
                    "ina_pronostico serie %s (estacion %s, cal %s) fallo: %s",
                    serie["seriesid"], serie["sitecode"], serie["calid"], exc,
                )
                continue

            self._series_bajadas += 1
            yield DocumentoCrudo(
                url=url,
                contenido_texto=crudo,
                content_type="application/json",
                id_externo=f"{serie['seriesid']}:{serie['calid']}:{serie['forecastdate']}",
                metadatos={
                    "serie_id": serie["seriesid"],
                    "sitecode": serie["sitecode"],
                    "cal_id": serie["calid"],
                    "estacion_nombre": serie.get("estacion_nombre"),
                },
            )

        # Si NINGUNA serie respondio pero habia candidatas, el servicio esta
        # caido: es un error de corrida, no una ausencia de dato.
        if self._series_bajadas == 0 and self._series_con_error:
            raise ErrorInaPronostico(
                f"ninguna de las {len(self._series_con_error)} series de pronostico "
                "respondio"
            )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un nivel pronosticado no es un hecho vial reportado: va a
        `pronostico_nivel`. Que 4,20 m dentro de 3 dias en San Nicolas cruce el
        nivel de alerta lo decide el motor de probabilidad leyendo esta serie
        junto con `estaciones_hidro`, no esta fuente.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """JSON crudo -> filas listas para el upsert de `pronostico_nivel`."""
        if not doc.contenido_texto:
            return []
        meta = doc.metadatos or {}
        info = parsear_datos_prono(doc.contenido_texto)
        if info["emitido_en"] is None or not info["filas"]:
            return []

        serie_id = meta.get("serie_id")
        if serie_id is None:
            return []
        estacion = info["estacion"] or meta.get("sitecode")
        lat, lon = info["lat"], info["lon"]
        unidad = info["unidad"]
        cal_id = info["cal_id"] if info["cal_id"] is not None else meta.get("cal_id")
        emitido_en = info["emitido_en"]

        filas: list[tuple] = []
        for f in info["filas"]:
            filas.append(
                (
                    serie_id, estacion, lat, lon,
                    lat, lon, lon, lat,
                    emitido_en, f["valido_en"], round(f["valor"], 3), unidad, cal_id,
                )
            )
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            self._series_sin_dato += 1
            return {"encontrados": 0, "nuevos": 0}
        self._filas += len(filas)

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        actualizadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            # `None` = el WHERE del DO UPDATE suprimió la escritura porque el
            # valor no cambió. No es un error ni una fila perdida.
            resultado = cur.fetchone()
            if resultado is None:
                continue
            if resultado["insertada"]:
                insertadas += 1
            else:
                actualizadas += 1
        sin_cambios = len(filas) - insertadas - actualizadas
        meta = doc.metadatos or {}
        log.info(
            "ina_pronostico serie %s (estacion %s) -> %d valores "
            "(%d nuevos, %d actualizados, %d sin cambios)",
            meta.get("serie_id"), meta.get("sitecode"),
            len(filas), insertadas, actualizadas, sin_cambios,
        )
        return {
            "encontrados": len(filas),
            "nuevos": insertadas,
            "actualizados": actualizadas,
            "sin_cambios": sin_cambios,
        }

    # ------------------------------------------------------------------ cierre

    def nota(self) -> str | None:
        partes = [
            f"series bajadas: {self._series_bajadas}",
            f"valores: {self._filas}",
        ]
        if self._series_sin_dato:
            partes.append(f"series sin dato en la ventana: {self._series_sin_dato}")
        if self._series_con_error:
            partes.append(f"series con error: {','.join(self._series_con_error)}")
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "ina_pronostico: %d series, %d valores, %d con error",
            self._series_bajadas, self._filas, len(self._series_con_error),
        )

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        momentos = [f[9] for f in filas]
        print(
            f"\n[dry-run] pronostico_nivel serie={meta.get('serie_id')} "
            f"estacion={meta.get('sitecode')} ({meta.get('estacion_nombre')}) "
            f"cal={meta.get('cal_id')} filas={len(filas)}"
        )
        if momentos:
            print(f"  rango valido_en (UTC): {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        print(f"  {'valido_en (UTC)':<26} {'valor':>10} {'unidad':>8}")
        for fila in filas[:5]:
            print(f"  {fila[9].isoformat():<26} {str(fila[10]):>10} {str(fila[11]):>8}")
        if len(filas) > 5:
            print(f"  ... {len(filas) - 5} filas mas (no se escriben en dry-run)")
