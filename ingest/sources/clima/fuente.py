"""Fuente clima: series horarias de Open-Meteo sobre la grilla de la red.

Ver FUENTE.md para el contrato de la API, la licencia y el limite de uso.

Que se muestrea (cambio de la migracion 040): la GRILLA `celdas_clima`, no la
traza de `corredores.yaml`. El muestreo viejo daba 53 puntos, todos dentro de
los 3 corredores originales, y dejaba al 91,5 % de `red_vial` sin ningun punto
de clima a menos de 30 km: las señales `clima_lluvia` y `clima_rafaga` del
motor no podian aportar nunca. La grilla son 2.145 celdas de 0,35 grados
ancladas al origen, restringidas a las celdas por las que pasa la red; se
muestrea el centro de cada una. La justificacion del paso esta en
db/migrations/040_grilla_clima.sql y en `core/geo.PASO_GRILLA_CLIMA`.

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

Cuota (tarea 1.5, `core/cuotas.py`): Open-Meteo tiene 10.000 llamadas/dia
gratis. La clave de cuota es `open_meteo`, COMPARTIDA con `inundacion`
(tambien habla con Open-Meteo, GloFAS) -- no `clima` -- porque el tope es del
PROVEEDOR, no de esta fuente: dos claves separadas dejarian que cada una
gaste hasta su propio tope sin que ninguna vea que la otra ya uso la cuota
real. Se activa con `TOPE_MENSUAL_OPEN_METEO`; sin esa env, no cuotifica (no
escribe nada en `api_call_counters`, ver `core.cuotas.reservar_llamada`).
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.cuotas import reservar_llamada_persistida
from core.db import obtener_conexion
from core.geo import PASO_GRILLA_CLIMA, celdas_de_red
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

# Ver el docstring del modulo: clave COMPARTIDA con `inundacion`, no "clima".
CLAVE_CUOTA = "open_meteo"

URL_BASE = "https://api.open-meteo.com/v1/forecast"

TIMEOUT_S = 90.0
REINTENTOS = 1

TZ_ART = "America/Argentina/Buenos_Aires"

# Frecuencia de la fuente, en minutos. La autoritativa es `sources.frecuencia_minutos`
# (migracion 040); esta copia existe para que un test pueda verificar que la
# ventana de descarga la cubre.
FRECUENCIA_MIN = 480

# Ventana de cada corrida. `HORAS_PASADAS` tiene que cubrir el hueco entre
# corridas (480 min = 8 h, fila `sources`) o la serie horaria OBSERVADA queda
# con agujeros y el acumulado de lluvia del motor subestima. 9 = 8 + 1 h de
# margen.
#
# `HORAS_FUTURAS` = 48 existe para la ventana de 24 h del motor, que es la
# operativamente importante y hasta ahora se evaluaba a ciegas. El minimo
# ESTRICTO para cubrirla es 32 h: justo antes de la corrida siguiente, "las
# proximas 24 h" son [T+8, T+32] contadas desde la ultima corrida. 48 deja
# margen y cubre ademas los primeros dos tercios de la ventana de 72 h.
#
# Ninguno de los dos cuesta cuota: Open-Meteo recien cobra doble a partir de dos
# SEMANAS de datos por punto (ver FUENTE.md). Lo que cuestan es FILAS, y el
# pronostico es la parte cara (48 h x 3 corridas = cada hora pronosticada por 6
# corridas distintas). Es un costo acotado y recuperable porque el pronostico se
# purga a 180 dias; la observacion, que no se borra nunca, no depende de este
# numero. Ver "Retencion" en FUENTE.md antes de tocarlo.
HORAS_PASADAS = 9
HORAS_FUTURAS = 48

# Puntos por llamada. Verificado contra la API: 200 coordenadas dan una URL de
# 4,6 kB y responden en ~18 s. Cada coordenada cuenta como una llamada para la
# cuota, asi que lotear NO cambia el consumo diario (2.145 unidades por corrida
# en cualquier reparto); lotear es lo que evita la URL de 38 kB que armaria un
# unico pedido con las 2.145 celdas, y lo que permite espaciar el gasto.
LOTE_PUNTOS = 200

# Tope de unidades por minuto del plan gratuito y margen con el que lo usamos.
# Open-Meteo lo aplica en serio: el primer intento de esta grilla mandaba los
# lotes tan rapido como respondia la API (2-6 s cada uno) y al tercero devolvio
# `429 Minutely API request limit exceeded` -- exactamente en la unidad 600.
#
# Por eso el ritmo NO se controla con una pausa fija (la pausa que alcanza
# cuando la API tarda 18 s sobra por completo cuando tarda 2), sino con un piso
# de duracion por lote: cada lote de N puntos no puede empezar antes de
# `N * SEGUNDOS_POR_PUNTO` desde el anterior. Con 200 puntos y el 85 % del tope
# son 23,5 s por lote y la corrida entera tarda ~4,5 min.
TOPE_POR_MINUTO = 600
MARGEN_RITMO = 0.85
SEGUNDOS_POR_PUNTO = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)

# Espera tras un 429 antes de reintentar. El tope es por minuto, asi que
# esperar el minuto entero es lo unico que lo despeja.
ESPERA_429_S = 62.0

# Orden importante: es el mismo que se pide en `hourly` y el que se mapea a
# las columnas de weather_samples.
VARIABLES = (
    "precipitation",
    "wind_gusts_10m",
    "wind_speed_10m",
    "visibility",
    "snowfall",
    "temperature_2m",
    # De donde VIENE el viento. Habilita la componente transversal a la calzada,
    # que es lo que voltea un camion --- no la velocidad. Ver migracion 138.
    "wind_direction_10m",
)

# variable de Open-Meteo -> columna de weather_samples
COLUMNAS = {
    "precipitation": "precipitacion_mm",
    "wind_gusts_10m": "rafaga_kmh",
    "wind_speed_10m": "viento_kmh",
    "visibility": "visibilidad_m",
    "snowfall": "nieve_cm",  # Open-Meteo ya devuelve snowfall en cm
    "temperature_2m": "temperatura_c",
    "wind_direction_10m": "direccion_viento_grados",
}

# La clave es la FUENTE + la posicion real (lat_r/lon_r, generadas por
# redondeo) + la hora medida + la hora de EMISION, no `punto_idx`: ver las
# migraciones 015, 025 y 042.
#
# `fuente` entro en la clave con la migracion 042, cuando `smn-tiepre` (121
# estaciones de superficie) empezo a escribir en la misma tabla: dos fuentes que
# midieran el mismo punto se pisaban en silencio, y una es un modelo global y la
# otra es observacion en tierra. Postgres NO infiere el indice unico con un
# prefijo de columnas, asi que el ON CONFLICT tiene que nombrarlas todas.
# `emitido_en` esta en la clave para que la prediccion no se pise con la
# observacion cuando la hora finalmente ocurre (ver `HORAS_PASADAS` /
# `HORAS_FUTURAS`). Por eso el UPDATE no toca `lat`/`lon` (moverlas moveria la
# clave) ni los metadatos de posicion (`corredor`/`punto_idx`/`celda_id`): para
# una posicion dada son siempre los mismos, y en las filas viejas conservan el
# corredor que muestreo ese punto.
SQL_UPSERT = f"""
INSERT INTO weather_samples (
    corredor, punto_idx, celda_id, lat, lon, medido_en, emitido_en,
    precipitacion_mm, rafaga_kmh, viento_kmh, visibilidad_m, nieve_cm,
    temperatura_c, direccion_viento_grados, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
          -- 360 y 0 son el MISMO rumbo (norte) y Open-Meteo publica los dos.
          -- El CHECK de la 138 exige [0,359] a proposito: dos representaciones
          -- del mismo angulo parten cualquier `GROUP BY direccion` en dos.
          (%s::int %% 360)::smallint,
          'open-meteo', {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    precipitacion_mm = EXCLUDED.precipitacion_mm,
    rafaga_kmh = EXCLUDED.rafaga_kmh,
    viento_kmh = EXCLUDED.viento_kmh,
    visibilidad_m = EXCLUDED.visibilidad_m,
    nieve_cm = EXCLUDED.nieve_cm,
    temperatura_c = EXCLUDED.temperatura_c,
    direccion_viento_grados = EXCLUDED.direccion_viento_grados,
    capturado_en = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""

# Posiciones dentro de la tupla que arma `filas()`, en el orden del INSERT de
# arriba: (corredor, punto_idx, celda_id, lat, lon, medido_en, emitido_en, *valores).
# Con nombre para que agregar una columna no obligue a cazar indices magicos.
I_CELDA, I_MEDIDO, I_EMITIDO = 2, 5, 6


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
            if respuesta.status_code == 429:
                # No es un error de la consulta: es el tope por minuto. Se
                # espera el minuto y se reintenta, no se pierde el lote.
                ultimo_error = ErrorClima("Open-Meteo respondio 429 (tope por minuto)")
                log.warning(
                    "Open-Meteo 429 (intento %d): se espera %.0f s", intento + 1, ESPERA_429_S
                )
                time.sleep(ESPERA_429_S)
                continue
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
    """Un `DocumentoCrudo` por LOTE de celdas; sin observaciones, solo `weather_samples`."""

    requiere_mediciones = True
    clave = "clima"
    # La grilla es nacional y no depende del corredor: iterar corredores
    # repetiria la misma descarga una vez por corredor.
    itera_corredores = False

    # ---------------------------------------------------------------- descarga

    def _celdas(self) -> list[dict]:
        """Celdas vigentes de `celdas_clima` (la reconstruye si hace falta).

        Abre su propia conexion, como `red_vial/carga.py` o `tomtom/contador.py`:
        `descargar` corre antes de que el runner abra la transaccion del
        documento, asi que no hay cursor disponible todavia.
        """
        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                celdas = celdas_de_red(cur, PASO_GRILLA_CLIMA)
            con.commit()
        finally:
            con.close()
        return celdas

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("clima: la grilla es nacional, se ignora --corredor %s", corredor)

        celdas = self._celdas()
        if not celdas:
            log.warning("celdas_clima esta vacia: no hay red_vial cargada")
            return

        # Una sola emision para TODA la corrida: los lotes tardan minutos y si
        # cada uno calculara la suya, una corrida que cruza la hora en punto
        # partiria la misma serie en dos emisiones distintas.
        emitido_en = hora_de_emision().isoformat()
        lotes = [celdas[i:i + LOTE_PUNTOS] for i in range(0, len(celdas), LOTE_PUNTOS)]
        log.info(
            "clima -> %d celdas en %d lotes de hasta %d puntos",
            len(celdas), len(lotes), LOTE_PUNTOS,
        )

        listo_en = 0.0  # instante (monotonico) a partir del cual se puede pedir
        for numero, lote in enumerate(lotes, start=1):
            espera = listo_en - time.monotonic()
            if espera > 0:
                time.sleep(espera)
            listo_en = time.monotonic() + len(lote) * SEGUNDOS_POR_PUNTO
            # Igual que `tomtom/contador.py`: se valida antes de gastar la
            # llamada. Sin tope configurado (`TOPE_MENSUAL_OPEN_METEO`) esto
            # es un no-op que no toca la base (ver `core.cuotas`).
            if not reservar_llamada_persistida(CLAVE_CUOTA):
                log.warning(
                    "tope mensual de %s alcanzado: corto clima en el lote %d/%d",
                    CLAVE_CUOTA, numero, len(lotes),
                )
                return
            puntos = [(float(c["lat"]), float(c["lon"])) for c in lote]
            crudo, url = pedir_pronostico(puntos)
            yield DocumentoCrudo(
                url=url,
                contenido_texto=crudo,
                content_type="application/json",
                metadatos={
                    "lote": numero,
                    "lotes": len(lotes),
                    # `celdas` y `puntos` van en el mismo orden que la respuesta:
                    # es lo que hace reproducible a `filas()` al reprocesar.
                    "celdas": [int(c["id"]) for c in lote],
                    "puntos": [[round(lat, 5), round(lon, 5)] for lat, lon in puntos],
                    # Instante de emision de esta corrida: queda en el crudo
                    # para que reprocesar el documento reescriba las MISMAS
                    # filas y no invente una corrida nueva.
                    "emitido_en": emitido_en,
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
        """Aplana el JSON crudo a filas listas para el upsert.

        Soporta las dos generaciones de metadatos: los documentos anteriores a
        la migracion 040 traen `corredor` + `punto_idx` y ninguna celda, los
        nuevos traen `celdas`. `raw_documents` no se modifica nunca, asi que
        reprocesar un documento viejo tiene que seguir funcionando.
        """
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        if isinstance(datos, dict):  # Open-Meteo devuelve objeto si hay 1 solo punto
            datos = [datos]

        meta = doc.metadatos or {}
        corredor = meta.get("corredor")
        puntos = meta.get("puntos") or []
        celdas = meta.get("celdas") or []

        if celdas and len(datos) != len(celdas):
            # Las celdas se asignan por posición. Si falta un bloque sería
            # imposible saber si los siguientes pertenecen al lugar correcto.
            raise ErrorClima(f"Se esperaban {len(celdas)} celdas y llegaron {len(datos)}")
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
            # Con grilla no hay corredor ni un `punto_idx` con significado
            # estable (el indice dentro del lote cambia si cambia el lote): la
            # posicion la da la celda.
            celda_id = int(celdas[idx]) if idx < len(celdas) else None
            punto_idx = None if celda_id is not None else idx

            series = {v: (horario.get(v) or []) for v in VARIABLES}
            for i, texto in enumerate(tiempos):
                valores = [
                    (series[v][i] if i < len(series[v]) else None) for v in VARIABLES
                ]
                for j, valor in enumerate(valores):
                    if valor is None:
                        continue
                    if (type(valor) not in (int, float) or not math.isfinite(valor)
                            or (VARIABLES[j] != "temperature_2m" and valor < 0)
                            or (VARIABLES[j] == "wind_direction_10m" and valor > 360)):
                        valores[j] = None
                if all(v is None for v in valores):
                    continue
                filas.append(
                    (
                        corredor, punto_idx, celda_id, lat, lon,
                        _momento(texto, offset_s), emitido_en, *valores,
                    )
                )
        return filas

    def cobertura_serie(
        self, doc: DocumentoCrudo, extra: dict | None, inicio: datetime
    ) -> tuple[int, int]:
        """El mismo bloque horario repetido no prolonga su horizonte."""
        filas = self.filas(doc)
        celdas = (doc.metadatos or {}).get("celdas") or []
        if not celdas:  # crudo histórico por corredor
            return len(filas), 0
        inicio = hora_de_emision(inicio)
        fin = inicio + timedelta(hours=HORAS_FUTURAS)
        indices = [I_EMITIDO + 1 + VARIABLES.index(v) for v in
                   ("precipitation", "wind_gusts_10m", "snowfall", "temperature_2m")]
        completas = {
            (f[I_CELDA], f[I_MEDIDO]) for f in filas
            if inicio <= f[I_MEDIDO] < fin and f[I_MEDIDO].minute == f[I_MEDIDO].second == 0
            and all(f[i] is not None for i in indices)
        }
        return len(filas), max(0, len(celdas) * HORAS_FUTURAS - len(completas))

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
            "clima lote %s -> %d filas de muestra (%d nuevas)",
            (doc.metadatos or {}).get("lote", (doc.metadatos or {}).get("corredor")),
            len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        origen = (
            f"lote={meta.get('lote')}/{meta.get('lotes')}"
            if meta.get("lote")
            else f"corredor={meta.get('corredor')}"
        )
        puntos = len(meta.get("puntos") or [])
        momentos = sorted({f[I_MEDIDO] for f in filas})
        emisiones = sorted({f[I_EMITIDO] for f in filas})
        pronosticadas = sum(1 for f in filas if f[I_MEDIDO] >= f[I_EMITIDO])
        print(
            f"\n[dry-run] weather_samples {origen} puntos={puntos} "
            f"horas={len(momentos)} filas={len(filas)} "
            f"(pronostico={pronosticadas} observacion={len(filas) - pronosticadas})"
        )
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        if emisiones:
            print(f"  emitido_en: {emisiones[0].isoformat()}")
        cabecera = ("celda", "lat", "lon", "medido_en", "pronostico", *COLUMNAS.values())
        print("  " + " ".join(str(c)[:16].ljust(16) for c in cabecera))
        for fila in filas[:5]:
            columnas = [
                fila[I_CELDA], fila[3], fila[4], fila[I_MEDIDO].isoformat(),
                fila[I_MEDIDO] >= fila[I_EMITIDO], *fila[I_EMITIDO + 1:],
            ]
            print("  " + " ".join(str(c)[:16].ljust(16) for c in columnas))
        if len(filas) > 5:
            print(f"  ... {len(filas) - 5} filas mas (no se escriben en dry-run)")
