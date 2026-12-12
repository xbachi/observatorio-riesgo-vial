"""Fuente inundacion: pronostico de caudal a 15 dias (GloFAS v4 via Open-Meteo).

Ver FUENTE.md para el contrato del servicio, la tabla de puntos, el metodo de
calibracion y las limitaciones; docs/glofas.md para por que no se usa Copernicus
directo; db/migrations/027_pronostico_caudal.sql para el modelo de datos.

Decision de diseño (la misma que `sources/clima` y `sources/ana`): un caudal
pronosticado NO es un evento ni una observacion, es una serie temporal. Por eso
`extraer` devuelve siempre `[]` y las filas se escriben en `pronostico_caudal`
desde el hook `persistir_extra(cur, doc)`. En dry-run el runner pasa `cur=None`
y aca solo se imprime lo que se escribiria.

UN solo `DocumentoCrudo` por corrida (no uno por punto, a diferencia de `ana`):
la API acepta todos los puntos en una llamada multi-punto y devolverlos juntos
es lo mas amable con un servicio gratuito. Si un punto viene mal, se marca esa
fila `sospechoso` sin arrastrar a los demas.

Cuota (tarea 1.5, `core/cuotas.py`): clave `open_meteo`, COMPARTIDA con
`clima` -- no `inundacion` -- porque el tope de 10.000 llamadas/dia es del
PROVEEDOR (Open-Meteo), no de esta fuente en particular; ver el docstring de
`sources/clima/fuente.py` para el razonamiento completo. Se activa con
`TOPE_MENSUAL_OPEN_METEO`; sin esa env, no cuotifica.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

import httpx
import yaml

from core.cuotas import reservar_llamada_persistida
from core.db import DIR_INGEST
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

# Ver el docstring del modulo: clave COMPARTIDA con `clima`, no "inundacion".
CLAVE_CUOTA = "open_meteo"

ARCHIVO_PUNTOS = DIR_INGEST / "config" / "puntos_hidro_pronostico.yaml"

URL_FLOOD = "https://flood-api.open-meteo.com/v1/flood"

TIMEOUT_S = 60.0
REINTENTOS = 1

# El control forecast y los estadisticos del ensamble de 50 miembros vienen en
# la MISMA llamada sin costo extra (809 bytes en vez de 587), asi que se piden
# todos: p25/p75 es la unica medida de incertidumbre que ofrece la API.
# Open-Meteo NO publica periodos de retorno ni umbrales de inundacion: se
# verifico, no existen en este endpoint.
VARIABLES = [
    "river_discharge",
    "river_discharge_mean",
    "river_discharge_median",
    "river_discharge_min",
    "river_discharge_max",
    "river_discharge_p25",
    "river_discharge_p75",
]

# La API devuelve el CENTRO de la celda de 0,05 grados, que puede diferir del
# valor pedido en hasta media celda. Mas que eso significa que la respuesta no
# corresponde al punto que pedimos (orden alterado, o coordenada mal escrita).
TOLERANCIA_CELDA = 0.06

FACTOR_CORDURA_DEFAULT = 10.0

SQL_UPSERT = f"""
INSERT INTO pronostico_caudal (
    punto, nombre_punto, rio, lat, lon, fecha, emitido_en,
    caudal_m3s, caudal_media_m3s, caudal_mediana_m3s,
    caudal_min_m3s, caudal_max_m3s, caudal_p25_m3s, caudal_p75_m3s,
    caudal_referencia_m3s, sospechoso, capturado_en, geom
) VALUES (
    %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s,
    %s, %s, %s, %s,
    %s, %s, {SQL_CAPTURADO_EN},
    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
)
ON CONFLICT (punto, fecha, emitido_en) DO UPDATE SET
    caudal_m3s         = EXCLUDED.caudal_m3s,
    caudal_media_m3s   = EXCLUDED.caudal_media_m3s,
    caudal_mediana_m3s = EXCLUDED.caudal_mediana_m3s,
    caudal_min_m3s     = EXCLUDED.caudal_min_m3s,
    caudal_max_m3s     = EXCLUDED.caudal_max_m3s,
    caudal_p25_m3s     = EXCLUDED.caudal_p25_m3s,
    caudal_p75_m3s     = EXCLUDED.caudal_p75_m3s,
    sospechoso         = EXCLUDED.sospechoso,
    capturado_en       = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


class ErrorInundacion(RuntimeError):
    """Error no recuperable de la fuente de pronostico de caudal."""


# --------------------------------------------------------------------- config


def cargar_config(archivo: Path | None = None) -> dict:
    ruta = archivo or ARCHIVO_PUNTOS
    with ruta.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def puntos_activos(config: dict) -> list[dict]:
    return [p for p in (config.get("puntos") or []) if p.get("activo")]


def factor_cordura(punto: dict, config: dict) -> float:
    """Factor del punto, si no el global, si no el default."""
    valor = punto.get("factor_cordura") or config.get("factor_cordura")
    return float(valor or FACTOR_CORDURA_DEFAULT)


# ------------------------------------------------------- verificacion de cordura


def es_sospechoso(caudal: float | None, referencia: float | None, factor: float) -> bool:
    """True si el caudal se aparto mas de `factor` veces de la referencia.

    Es LA contramedida contra la trampa de la grilla: GloFAS devuelve el caudal
    de la celda vecina sin error, sin null y sin aviso, y esa celda vecina esta
    tipicamente 3 o 4 ordenes de magnitud por debajo del cauce (0,20 m3/s en
    Rosario contra 13.898 reales). Un dato ausente es mejor que un dato falso.

    Sin referencia no se puede decidir: se marca sospechoso, porque el punto
    quedo sin calibrar y no hay contra que comparar.
    """
    if caudal is None:
        return False  # ausente no es falso: la fila se guarda con NULL
    if referencia is None or referencia <= 0:
        return True
    if caudal <= 0:
        return True
    return caudal > referencia * factor or caudal < referencia / factor


def hora_de_emision(ahora: datetime | None = None) -> datetime:
    """Instante de emision de la corrida: el minuto en punto, en UTC.

    Igual para todas las filas del documento (no como `capturado_en`, que es
    `now()` fila por fila). Se trunca al minuto y no a la hora —a diferencia de
    `clima`, ver 025— porque aca cada corrida es una emision distinta y no hay
    razon para fusionar dos corridas de la misma hora. Ver el comentario de
    `emitido_en` en db/migrations/027_pronostico_caudal.sql.
    """
    momento = ahora or datetime.now(timezone.utc)
    return momento.astimezone(timezone.utc).replace(second=0, microsecond=0)


def emision_del_documento(metadatos: dict | None) -> datetime:
    """`emitido_en` del documento, para que `filas()` sea reproducible.

    Se guarda en los metadatos al descargar: reprocesar un `raw_document` tiene
    que reescribir las MISMAS filas, no inventar una emision nueva.
    """
    guardada = (metadatos or {}).get("emitido_en")
    if guardada:
        return datetime.fromisoformat(guardada).astimezone(timezone.utc)
    return hora_de_emision()


# -------------------------------------------------------------------- descarga


def pedir_pronostico(puntos: list[dict], dias: int) -> tuple[str, str]:
    """Baja los N puntos en UNA llamada. Devuelve (json_crudo, url)."""
    parametros = {
        "latitude": ",".join(str(p["lat"]) for p in puntos),
        "longitude": ",".join(str(p["lon"]) for p in puntos),
        "daily": ",".join(VARIABLES),
        "forecast_days": str(dias),
    }
    url = f"{URL_FLOOD}?{httpx.QueryParams(parametros)}"

    ultimo_error: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(URL_FLOOD, params=parametros)
            if respuesta.status_code >= 500:
                ultimo_error = ErrorInundacion(f"Open-Meteo respondio {respuesta.status_code}")
                log.warning("open-meteo flood %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            if respuesta.status_code >= 400:
                # 400 con `reason` es error nuestro de parametros: no se reintenta.
                raise ErrorInundacion(
                    f"Open-Meteo respondio {respuesta.status_code}: "
                    f"{(respuesta.text or '')[:300]}"
                )
            return respuesta.text, url
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo_error = exc
            log.warning("open-meteo flood sin respuesta (intento %d): %s", intento + 1, exc)

    raise ErrorInundacion(
        f"Open-Meteo flood fallo tras {REINTENTOS + 1} intentos: {ultimo_error}"
    )


# --------------------------------------------------------------------- parseo


def _bloques(crudo: str) -> list[dict]:
    """La API devuelve una lista con multi-punto y un objeto con uno solo."""
    datos = json.loads(crudo)
    if isinstance(datos, dict):
        return [datos]
    return list(datos)


def _serie(bloque: dict, variable: str, largo: int) -> list[float | None]:
    valores = (bloque.get("daily") or {}).get(variable) or []
    valores = list(valores)
    return valores + [None] * (largo - len(valores))


def parsear(crudo: str, puntos: list[dict]) -> list[dict]:
    """JSON -> una fila por (punto, dia), emparejando por posicion.

    Open-Meteo respeta el orden de las coordenadas pedidas, pero eso no se
    verifica solo: se chequea que la celda devuelta este a menos de media celda
    de la pedida. Si no lo esta, el emparejamiento es erroneo y la corrida tiene
    que fallar entera, porque escribiria el caudal del Uruguay bajo el nombre
    del Parana.
    """
    bloques = _bloques(crudo)
    if len(bloques) != len(puntos):
        raise ErrorInundacion(
            f"Open-Meteo devolvio {len(bloques)} bloques para {len(puntos)} puntos"
        )

    filas: list[dict] = []
    for punto, bloque in zip(puntos, bloques):
        lat_dev, lon_dev = bloque.get("latitude"), bloque.get("longitude")
        if lat_dev is None or lon_dev is None:
            raise ErrorInundacion(f"{punto['clave']}: la respuesta no trae lat/lon")
        if (
            abs(float(lat_dev) - float(punto["lat"])) > TOLERANCIA_CELDA
            or abs(float(lon_dev) - float(punto["lon"])) > TOLERANCIA_CELDA
        ):
            raise ErrorInundacion(
                f"{punto['clave']}: la API devolvio la celda "
                f"{lat_dev},{lon_dev} para el punto {punto['lat']},{punto['lon']}: "
                "el emparejamiento punto->respuesta no es confiable"
            )

        fechas = (bloque.get("daily") or {}).get("time") or []
        largo = len(fechas)
        series = {v: _serie(bloque, v, largo) for v in VARIABLES}

        for i, texto_fecha in enumerate(fechas):
            filas.append(
                {
                    "punto": punto["clave"],
                    "fecha": date.fromisoformat(texto_fecha),
                    "caudal": series["river_discharge"][i],
                    "media": series["river_discharge_mean"][i],
                    "mediana": series["river_discharge_median"][i],
                    "minimo": series["river_discharge_min"][i],
                    "maximo": series["river_discharge_max"][i],
                    "p25": series["river_discharge_p25"][i],
                    "p75": series["river_discharge_p75"][i],
                }
            )
    return filas


# --------------------------------------------------------------------- fuente


class FuenteInundacion(FuenteBase):
    """Un solo `DocumentoCrudo`; sin observaciones, solo `pronostico_caudal`."""

    requiere_mediciones = True
    clave = "inundacion"
    itera_corredores = False  # los cruces de rio (RN11/12/14/136) no son c1/c2/c3

    def __init__(self, archivo_config: Path | None = None):
        self.config = cargar_config(archivo_config)
        self.dias = int(self.config.get("dias_pronostico") or 15)
        self._puntos_ok = 0
        self._filas = 0
        self._sospechosas: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        puntos = puntos_activos(self.config)
        if not puntos:
            raise ErrorInundacion(
                "no hay puntos activos en config/puntos_hidro_pronostico.yaml"
            )

        # Sin tope configurado (`TOPE_MENSUAL_OPEN_METEO`) esto es un no-op
        # que no toca la base -- ver `core.cuotas.reservar_llamada_persistida`.
        if not reservar_llamada_persistida(CLAVE_CUOTA):
            log.warning("tope mensual de %s alcanzado: no se descarga inundacion", CLAVE_CUOTA)
            return

        crudo, url = pedir_pronostico(puntos, self.dias)
        log.info("inundacion -> %d puntos x %d dias en una llamada", len(puntos), self.dias)
        yield DocumentoCrudo(
            url=url,
            contenido_texto=crudo,
            content_type="application/json",
            metadatos={
                # Las coordenadas calibradas viajan en el crudo: si mañana se
                # recalibra un punto, el reproceso de este documento tiene que
                # seguir usando las de ESTA corrida.
                "puntos": [
                    {
                        "clave": p["clave"],
                        "nombre": p.get("nombre"),
                        "rio": p.get("rio"),
                        "provincia": p.get("provincia"),
                        "lat": p["lat"],
                        "lon": p["lon"],
                        "lat_nominal": p.get("lat_nominal"),
                        "lon_nominal": p.get("lon_nominal"),
                        "caudal_referencia_m3s": p.get("caudal_referencia_m3s"),
                        "factor_cordura": factor_cordura(p, self.config),
                        "rutas_afectadas": p.get("rutas_afectadas") or [],
                    }
                    for p in puntos
                ],
                "dias_pronostico": self.dias,
                "emitido_en": hora_de_emision().isoformat(),
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un caudal pronosticado no es un hecho vial reportado.

        Va a `pronostico_caudal`. Que 20.000 m3/s en Rosario impliquen algo para
        la RN174 lo decide el motor de probabilidad leyendo la serie, no esta
        fuente. Ver db/migrations/027_pronostico_caudal.sql.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """JSON crudo -> filas listas para el upsert de `pronostico_caudal`."""
        if not doc.contenido_texto:
            return []
        meta = doc.metadatos or {}
        puntos = meta.get("puntos") or []
        if not puntos:
            raise ErrorInundacion("el documento no trae la lista de puntos en metadatos")
        emitido_en = emision_del_documento(meta)
        por_clave = {p["clave"]: p for p in puntos}

        filas: list[tuple] = []
        for m in parsear(doc.contenido_texto, puntos):
            punto = por_clave[m["punto"]]
            referencia = punto.get("caudal_referencia_m3s")
            factor = float(punto.get("factor_cordura") or FACTOR_CORDURA_DEFAULT)
            sospechoso = es_sospechoso(m["caudal"], referencia, factor)
            filas.append(
                (
                    punto["clave"], punto.get("nombre"), punto.get("rio"),
                    punto["lat"], punto["lon"], m["fecha"], emitido_en,
                    m["caudal"], m["media"], m["mediana"],
                    m["minimo"], m["maximo"], m["p25"], m["p75"],
                    referencia, sospechoso,
                    punto["lon"], punto["lat"],
                )
            )
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        self._filas += len(filas)
        self._puntos_ok = len({f[0] for f in filas})
        for fila in filas:
            if fila[15]:  # sospechoso
                # WARNING por punto, no por fila: 15 dias del mismo punto mal
                # calibrado son 15 lineas identicas.
                if fila[0] not in self._sospechosas:
                    self._sospechosas.append(fila[0])
                    log.warning(
                        "inundacion %s: caudal %s m3/s se aparta del de referencia "
                        "%s m3/s mas de lo tolerable; la celda pudo dejar de estar "
                        "sobre el cauce. Filas marcadas sospechoso=true (ver "
                        "ingest/sources/inundacion/FUENTE.md)",
                        fila[0], fila[7], fila[14],
                    )

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info(
            "inundacion -> %d pronosticos de %d punto(s) (%d nuevos, %d sospechosos)",
            len(filas), self._puntos_ok, insertadas, len(self._sospechosas),
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    # ------------------------------------------------------------------ cierre

    def nota(self) -> str | None:
        partes = [f"puntos: {self._puntos_ok}", f"pronosticos: {self._filas}"]
        if self._sospechosas:
            # Tiene que verse en la salud de fuentes sin leer logs: un punto
            # sospechoso es un punto que quedo sin dato util.
            partes.append(f"SOSPECHOSOS (descalibrados?): {','.join(self._sospechosas)}")
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "inundacion: %d punto(s), %d pronosticos, %d punto(s) sospechoso(s)",
            self._puntos_ok, self._filas, len(self._sospechosas),
        )

    @staticmethod
    def _imprimir_dry_run(filas: list[tuple]) -> None:
        print(f"\n[dry-run] pronostico_caudal filas={len(filas)}")
        print(f"  emitido_en: {filas[0][6].isoformat()}")
        actual = None
        for fila in filas:
            if fila[0] != actual:
                actual = fila[0]
                print(f"\n  {fila[0]} ({fila[2]}) celda {fila[3]},{fila[4]} "
                      f"ref={fila[14]} m3/s")
                print(f"    {'fecha':<12} {'caudal_m3s':>12} {'p25':>10} {'p75':>10}  sosp.")
            print(f"    {fila[5].isoformat():<12} {str(fila[7]):>12} "
                  f"{str(fila[12]):>10} {str(fila[13]):>10}  {'SI' if fila[15] else '-'}")
        print()
