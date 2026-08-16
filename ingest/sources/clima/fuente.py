"""Fuente clima: series horarias de Open-Meteo sobre los puntos de muestreo.

Ver FUENTE.md para el contrato de la API, la licencia y el limite de uso.

Decision de diseño (documentada tambien en FUENTE.md): el clima NO es un
evento ni una observacion, es una serie temporal. Por eso `extraer` devuelve
siempre `[]` y las filas se escriben en `weather_samples` desde el hook
`persistir_extra(cur, doc)` que agregamos a `FuenteBase`: el runner ya tenia
la conexion y la transaccion abiertas, pero no las exponia a la fuente. En
dry-run el runner pasa `cur=None` y aca solo se imprime el resumen de lo que
se escribiria.

Cada corrida trae `HORAS_PASADAS` horas ya observadas y `HORAS_FUTURAS`
pronosticadas. Las dos cosas se guardan y NO se pisan entre si: la clave lleva
`emitido_en` (la hora de la corrida), asi que para un mismo punto y hora
conviven la prediccion de cada corrida anterior y la observacion final. Ver
`db/migrations/025_weather_pronostico.sql` y FUENTE.md.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.geo import cargar_corredores, puntos_de_muestreo
from core.modelos import Observacion
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

URL_BASE = "https://api.open-meteo.com/v1/forecast"

TIMEOUT_S = 30.0
REINTENTOS = 1

CADA_KM = 50.0
TZ_ART = "America/Argentina/Buenos_Aires"
HORAS_PASADAS = 3
HORAS_FUTURAS = 6

# Orden importante: es el mismo que se pide en `hourly` y el que se mapea a
# las columnas de weather_samples.
VARIABLES = (
    "precipitation",
    "wind_gusts_10m",
    "wind_speed_10m",
    "visibility",
    "snowfall",
    "temperature_2m",
)

# variable de Open-Meteo -> columna de weather_samples
COLUMNAS = {
    "precipitation": "precipitacion_mm",
    "wind_gusts_10m": "rafaga_kmh",
    "wind_speed_10m": "viento_kmh",
    "visibility": "visibilidad_m",
    "snowfall": "nieve_cm",  # Open-Meteo ya devuelve snowfall en cm
    "temperature_2m": "temperatura_c",
}

# La clave es la posicion real (lat_r/lon_r, generadas por redondeo) + la hora
# medida + la hora de EMISION, no `punto_idx`: ver las migraciones 015 y 025.
# `emitido_en` esta en la clave para que la prediccion no se pise con la
# observacion cuando la hora finalmente ocurre (ver `HORAS_PASADAS` /
# `HORAS_FUTURAS`). Por eso el UPDATE no toca `lat`/`lon` (moverlas moveria la
# clave) ni el metadato `corredor`/`punto_idx`, que conserva el del primer
# corredor que muestreo el punto: cuando dos corredores comparten un punto es
# la misma medicion.
SQL_UPSERT = """
INSERT INTO weather_samples (
    corredor, punto_idx, lat, lon, medido_en, emitido_en,
    precipitacion_mm, rafaga_kmh, viento_kmh, visibilidad_m, nieve_cm,
    temperatura_c, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open-meteo', now())
ON CONFLICT (lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    precipitacion_mm = EXCLUDED.precipitacion_mm,
    rafaga_kmh = EXCLUDED.rafaga_kmh,
    viento_kmh = EXCLUDED.viento_kmh,
    visibilidad_m = EXCLUDED.visibilidad_m,
    nieve_cm = EXCLUDED.nieve_cm,
    temperatura_c = EXCLUDED.temperatura_c,
    capturado_en = now()
RETURNING (xmax = 0) AS insertada
"""


class ErrorClima(RuntimeError):
    """Error no recuperable de la API de Open-Meteo."""


def _parametros(puntos: list[tuple[float, float]]) -> dict:
    return {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in puntos),
        "hourly": ",".join(VARIABLES),
        "past_hours": HORAS_PASADAS,
        "forecast_hours": HORAS_FUTURAS,
        "timezone": TZ_ART,
        "timeformat": "iso8601",
    }


def pedir_pronostico(puntos: list[tuple[float, float]]) -> tuple[str, str]:
    """Una sola llamada con todos los puntos. Devuelve (json_crudo, url)."""
    parametros = _parametros(puntos)
    url = f"{URL_BASE}?{httpx.QueryParams(parametros)}"

    ultimo_error: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(URL_BASE, params=parametros)
            if 400 <= respuesta.status_code < 500:
                raise ErrorClima(
                    f"Open-Meteo respondio {respuesta.status_code}: "
                    f"{(respuesta.text or '')[:300]}"
                )
            if respuesta.status_code >= 500:
                ultimo_error = ErrorClima(f"Open-Meteo respondio {respuesta.status_code}")
                log.warning("Open-Meteo %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            return respuesta.text, url
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo_error = exc
            log.warning("Open-Meteo sin respuesta (intento %d): %s", intento + 1, exc)

    raise ErrorClima(f"Open-Meteo fallo tras {REINTENTOS + 1} intentos: {ultimo_error}")


def _momento(texto: str, offset_s: int) -> datetime:
    """'2026-08-15T09:00' local + utc_offset_seconds -> datetime con tz."""
    return datetime.fromisoformat(texto).replace(
        tzinfo=timezone(timedelta(seconds=offset_s))
    )


def hora_de_emision(ahora: datetime | None = None) -> datetime:
    """Instante de emision de la corrida: la hora en punto, en UTC.

    Es igual para todas las filas del mismo documento (no como `capturado_en`,
    que es `now()` fila por fila) y es el instante que separa lo ya observado
    de lo pronosticado. Ver db/migrations/025_weather_pronostico.sql.
    """
    momento = ahora or datetime.now(timezone.utc)
    return momento.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def emision_del_documento(metadatos: dict | None, tiempos: list, offset_s: int) -> datetime:
    """`emitido_en` del documento, para que `filas()` sea reproducible.

    Se guarda en los metadatos al descargar. Si el documento es viejo y no la
    trae (reproceso de un `raw_document` anterior a la migracion 025) se deduce
    de la serie: Open-Meteo devuelve primero las `HORAS_PASADAS` ya observadas,
    asi que el elemento `HORAS_PASADAS` es la hora corriente de esa corrida.
    """
    guardada = (metadatos or {}).get("emitido_en")
    if guardada:
        return datetime.fromisoformat(guardada).astimezone(timezone.utc)
    if len(tiempos) > HORAS_PASADAS:
        return _momento(tiempos[HORAS_PASADAS], offset_s).astimezone(timezone.utc)
    return hora_de_emision()


class FuenteClima(FuenteBase):
    """Un `DocumentoCrudo` por corredor; sin observaciones, solo `weather_samples`."""

    clave = "clima"
    itera_corredores = True  # pide los puntos de muestreo de la traza de cada corredor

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
        for c in self._corredores(corredor):
            puntos = puntos_de_muestreo(c.traza, cada_km=CADA_KM)
            if not puntos:
                log.warning("corredor %s no tiene traza en corredores.yaml", c.id)
                continue
            crudo, url = pedir_pronostico(puntos)
            log.info("clima %s -> %d puntos en una llamada", c.id, len(puntos))
            yield DocumentoCrudo(
                url=url,
                contenido_texto=crudo,
                content_type="application/json",
                metadatos={
                    "corredor": c.id,
                    "puntos": [[round(lat, 5), round(lon, 5)] for lat, lon in puntos],
                    # Instante de emision de esta corrida: queda en el crudo
                    # para que reprocesar el documento reescriba las MISMAS
                    # filas y no invente una corrida nueva.
                    "emitido_en": hora_de_emision().isoformat(),
                },
            )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """El clima no genera observaciones ni eventos: va a `weather_samples`.

        Por eso los ejes temporales de la migracion 022 (`ocurrido_*`,
        `publicado_en`, `naturaleza_ventana`) no aplican aca: cada fila de
        `weather_samples` ya lleva su propia `hora`, que es el instante
        pronosticado/observado de la serie. Si algun dia el clima pasara a
        generar observaciones, serian `pronosticada` para las horas futuras y
        `observada` para las pasadas (`HORAS_PASADAS` / `HORAS_FUTURAS`).
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """Aplana el JSON crudo a filas listas para el upsert."""
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        if isinstance(datos, dict):  # Open-Meteo devuelve objeto si hay 1 solo punto
            datos = [datos]

        corredor = (doc.metadatos or {}).get("corredor")
        puntos = (doc.metadatos or {}).get("puntos") or []

        filas: list[tuple] = []
        for idx, bloque in enumerate(datos):
            horario = bloque.get("hourly") or {}
            tiempos = horario.get("time") or []
            offset_s = int(bloque.get("utc_offset_seconds") or 0)
            # Preferimos el punto pedido (el del corredor) sobre el nodo de
            # grilla que devuelve Open-Meteo: el pedido es estable entre
            # corridas y es el que forma la clave (lat_r/lon_r).
            if idx < len(puntos):
                lat, lon = float(puntos[idx][0]), float(puntos[idx][1])
            else:
                lat, lon = float(bloque.get("latitude")), float(bloque.get("longitude"))

            emitido_en = emision_del_documento(doc.metadatos, tiempos, offset_s)

            series = {v: (horario.get(v) or []) for v in VARIABLES}
            for i, texto in enumerate(tiempos):
                valores = [
                    (series[v][i] if i < len(series[v]) else None) for v in VARIABLES
                ]
                filas.append(
                    (corredor, idx, lat, lon, _momento(texto, offset_s), emitido_en, *valores)
                )
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info(
            "clima %s -> %d filas de muestra (%d nuevas)",
            (doc.metadatos or {}).get("corredor"), len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        corredor = meta.get("corredor")
        puntos = len(meta.get("puntos") or [])
        momentos = sorted({f[4] for f in filas})
        emisiones = sorted({f[5] for f in filas})
        pronosticadas = sum(1 for f in filas if f[4] >= f[5])
        print(
            f"\n[dry-run] weather_samples corredor={corredor} puntos={puntos} "
            f"horas={len(momentos)} filas={len(filas)} "
            f"(pronostico={pronosticadas} observacion={len(filas) - pronosticadas})"
        )
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        if emisiones:
            print(f"  emitido_en: {emisiones[0].isoformat()}")
        cabecera = ("punto", "lat", "lon", "medido_en", "pronostico", *COLUMNAS.values())
        print("  " + " ".join(str(c)[:16].ljust(16) for c in cabecera))
        for fila in filas[:5]:
            celdas = [
                fila[1], fila[2], fila[3], fila[4].isoformat(), fila[4] >= fila[5], *fila[6:]
            ]
            print("  " + " ".join(str(c)[:16].ljust(16) for c in celdas))
        if len(filas) > 5:
            print(f"  ... {len(filas) - 5} filas mas (no se escriben en dry-run)")
