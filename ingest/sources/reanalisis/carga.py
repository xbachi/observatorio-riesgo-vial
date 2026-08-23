"""Carga historica de clima desde el reanalisis ERA5 (Open-Meteo Archive API).

Ver FUENTE.md para el contrato de la API, los limites verificados y el
veredicto sobre que se puede y que no se puede reconstruir.

QUE HACE
========
Baja la serie HORARIA del pasado sobre las MISMAS celdas de `celdas_clima` que
muestrea `sources/clima`, y la escribe en `weather_samples` con
`fuente = 'era5'`. Con eso, un hecho de mayo —que hoy entra al catalogo de
impactos como `sin_medicion` porque `weather_samples` arranca el 2026-08-15—
pasa a tener magnitud y empieza a calibrar.

POR QUE NO ES UNA `FuenteBase`
==============================
Las fuentes del runner son periodicas: corren cada N minutos y traen la novedad.
Esta trae el PASADO, que no cambia. Volver a bajarlo cada N minutos gastaria
cuota para reescribir filas identicas. Es un backfill manual, del mismo tipo que
`red_vial/carga.py` o `mojones`: se corre a mano, con una ventana y un conjunto
de celdas elegidos, desde `cli.py reanalisis cargar`.

Por lo mismo NO se guarda `raw_documents`. En las fuentes en vivo el crudo es
irrecuperable (el pronostico de ayer ya no lo sirve nadie) y por eso se guarda
siempre. El reanalisis es lo contrario: es DETERMINISTA y reproducible, la misma
consulta devuelve el mismo JSON dentro de cinco anios. Guardarlo duplicaria el
costo en disco para poder reconstruir algo que se reconstruye con un GET.

LA MARCA ANTI-FUGA
==================
`emitido_en = medido_en + LAG_PUBLICACION` (6 dias, el retraso de publicacion de
ERA5T redondeado hacia arriba).
No es un detalle de implementacion: es lo que hace imposible usar estas filas
para medir anticipacion. Un backtest honesto filtra `emitido_en <= momento de la
decision`; con el lag adentro, la fila de la hora H no existe para ninguna
decision anterior a H+6d. Ademas deja `es_pronostico` en `false` sola (es
generada como `medido_en >= emitido_en`). La migracion 045 lo explica largo y lo
cierra con un CHECK.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import httpx

from core.cuotas import sumar_llamadas

#: Clave del contador de `api_call_counters`. Es la del PROVEEDOR y no la de
#: esta fuente: el tope de 10.000/dia es de Open-Meteo y lo comparten las siete
#: fuentes que le pegan, asi que contar por separado las subestimaria a todas.
CLAVE_CUOTA = "open_meteo"

log = logging.getLogger(__name__)

URL_BASE = "https://archive-api.open-meteo.com/v1/archive"

TIMEOUT_S = 180.0
REINTENTOS = 2

TZ_ART = "America/Argentina/Buenos_Aires"

# Rango que acepta la API, verificado contra el error que devuelve ella misma:
#   {"error":true,"reason":"Parameter 'start_date' is out of allowed range from
#    1940-01-01 to <hoy>"}
PRIMER_DIA = date(1940, 1, 1)

# El modelo se FIJA en era5 en vez de dejar el default `best_match`. No es
# preferencia: `best_match` empalma ERA5 con el analisis de IFS para tapar los
# ultimos dias, y ese empalme rompe las dos cosas que sostienen esta fuente.
# Primero la etiqueta: con `best_match` las filas de los ultimos cinco dias
# serian analisis de IFS guardadas bajo `fuente = 'era5'`, o sea una mentira en
# la columna que despues decide si la fila sirve para calibrar. Segundo el lag:
# `LAG_PUBLICACION` vale para ERA5T y no para IFS, que llega en horas.
#
# Medido el 2026-08-16 sobre la misma celda y el mismo rango:
#     models=best_match -> 120 de 120 horas con dato (hasta 2026-08-16 23:00)
#     models=era5       ->   0 de 120 horas con dato
# y pidiendo 2026-08-01..2026-08-16 con `models=era5`, el ultimo dato es
# 2026-08-10 20:00. Con `best_match` eso no se ve: la respuesta viene llena y
# nada distingue las horas reanalizadas de las que no lo son.
MODELO = "era5"

# Retraso de publicacion de ERA5T (el reanalisis preliminar de ECMWF). La
# documentacion de Open-Meteo declara "Daily with 5 days delay"; el corte
# medido arriba da 5,1 dias reales. Se redondea a 6 A PROPOSITO: `emitido_en`
# tiene que ser una cota SUPERIOR de "cuando pudimos haber sabido esto", nunca
# inferior. Errar por exceso hace que un backtest descarte alguna fila que
# quizas ya estaba; errar por defecto le deja usar informacion del futuro, que
# es el unico error que no se puede detectar mirando el resultado.
LAG_PUBLICACION = timedelta(days=6)

# Variables. Es el mismo conjunto que `sources/clima` MENOS la visibilidad:
# ERA5 no publica visibilidad y el endpoint la acepta pero devuelve 24 nulos de
# 24 (verificado). O sea que el fenomeno `visibilidad` del catalogo de impactos
# NO se puede reconstruir hacia atras con esta fuente, y la unica fuente de
# visibilidad observada del pais (`smn-tiepre`) borra su archivo al dia
# siguiente. Ese hueco no se tapa: se declara.
VARIABLES = (
    "precipitation",
    "wind_gusts_10m",
    "wind_speed_10m",
    "snowfall",
    "temperature_2m",
    # De donde VIENE el viento (migracion 138). ERA5 la publica y `archive-api`
    # la devuelve --- verificado el 2026-08-23. Sin esto, los meses de backfill
    # no sirven para el viento transversal.
    "wind_direction_10m",
)

# variable de Open-Meteo -> columna de weather_samples. Mismas unidades que la
# fuente en vivo (mm, km/h, km/h, cm, C): verificado en `hourly_units` de la
# respuesta del archivo, son identicas a las del endpoint de pronostico.
COLUMNAS = {
    "precipitation": "precipitacion_mm",
    "wind_gusts_10m": "rafaga_kmh",
    "wind_speed_10m": "viento_kmh",
    "snowfall": "nieve_cm",
    "temperature_2m": "temperatura_c",
    "wind_direction_10m": "direccion_viento_grados",
}

# Como cuenta Open-Meteo (https://open-meteo.com/en/pricing, verificado):
# "Requests for data covering more than 10 weather variables or extending over a
# period of more than 2 weeks for a single location are considered multiple API
# calls". O sea el peso por celda es `max(1, dias/14)` (usamos 5 variables, asi
# que el factor de variables es 1). Lotear coordenadas NO cambia el consumo: lo
# que se cobra es celda x tramo-de-14-dias, en cualquier reparto.
DIAS_POR_UNIDAD = 14

# Topes del plan gratuito, los mismos que documenta `sources/clima/FUENTE.md`.
TOPE_POR_MINUTO = 600
TOPE_POR_DIA = 10_000
MARGEN_RITMO = 0.85
SEGUNDOS_POR_UNIDAD = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)

# Unidades de cuota por pedido HTTP. No es un limite de la API: es el tamanio de
# la respuesta. Una celda con un anio horario y 5 variables son ~43.800 numeros
# (~400 kB de JSON); a 100 unidades por pedido, ninguna respuesta pasa de unos
# pocos MB y un timeout no tira abajo mas que un lote.
UNIDADES_POR_LOTE = 100

ESPERA_429_S = 62.0

SQL_UPSERT = """
INSERT INTO weather_samples (
    celda_id, lat, lon, medido_en, emitido_en,
    precipitacion_mm, rafaga_kmh, viento_kmh, nieve_cm, temperatura_c,
    direccion_viento_grados, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
          -- Mismo motivo que en `sources/clima`: 360 = 0 = norte.
          (%s::int %% 360)::smallint,
          'era5', now())
ON CONFLICT (fuente, lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    precipitacion_mm = EXCLUDED.precipitacion_mm,
    rafaga_kmh       = EXCLUDED.rafaga_kmh,
    viento_kmh       = EXCLUDED.viento_kmh,
    nieve_cm         = EXCLUDED.nieve_cm,
    temperatura_c    = EXCLUDED.temperatura_c,
    direccion_viento_grados = EXCLUDED.direccion_viento_grados,
    capturado_en     = now()
"""


class ErrorReanalisis(RuntimeError):
    """Error no recuperable de la Archive API de Open-Meteo."""


# ---------------------------------------------------------------------------
# Presupuesto (funciones puras)
# ---------------------------------------------------------------------------


def dias_de_ventana(desde: date, hasta: date) -> int:
    """Dias inclusive de `[desde, hasta]`. La API incluye los dos extremos."""
    return (hasta - desde).days + 1


def peso_por_celda(dias: int) -> float:
    """Unidades de cuota que consume UNA celda por `dias` dias.

    `max(1, dias/14)`: la API cobra por tramo de dos semanas y por celda, no por
    pedido HTTP. Un dia y catorce dias cuestan lo mismo.
    """
    return max(1.0, dias / DIAS_POR_UNIDAD)


@dataclass
class Presupuesto:
    """Lo que va a costar una carga, calculado ANTES de bajar nada.

    Existe porque el error caro de esta fuente no es un bug: es pedir 2.145
    celdas por un anio sin haber hecho la cuenta (56.000 unidades de cuota,
    18,8 M de filas, ~8 GB) y descubrirlo cuando la base se llena.
    """

    celdas: int
    dias: int
    unidades: float
    filas: int
    mb_estimados: float
    lotes: int
    celdas_por_lote: int
    minutos_estimados: float
    dias_de_cuota: float

    def imprimir(self, prefijo: str = "") -> None:
        print(
            f"{prefijo}celdas={self.celdas} dias={self.dias} "
            f"filas={self.filas:,} (~{self.mb_estimados:,.0f} MB) "
            f"unidades_de_cuota={self.unidades:,.0f} "
            f"({self.dias_de_cuota:.2f} dias del tope de {TOPE_POR_DIA:,}/dia) "
            f"lotes={self.lotes} de {self.celdas_por_lote} celdas "
            f"~{self.minutos_estimados:.1f} min"
        )


# Bytes por fila de `weather_samples`, medido con indices en la base real
# (ver "Retencion" en sources/clima/FUENTE.md). Se usa para que el presupuesto
# hable en MB y no en filas: 18 millones de filas no le dicen nada a nadie,
# 8 GB si.
BYTES_POR_FILA = 415


def presupuestar(celdas: int, desde: date, hasta: date) -> Presupuesto:
    dias = dias_de_ventana(desde, hasta)
    peso = peso_por_celda(dias)
    unidades = celdas * peso
    filas = celdas * dias * 24
    por_lote = max(1, int(UNIDADES_POR_LOTE / peso))
    lotes = (celdas + por_lote - 1) // por_lote if celdas else 0
    return Presupuesto(
        celdas=celdas,
        dias=dias,
        unidades=unidades,
        filas=filas,
        mb_estimados=filas * BYTES_POR_FILA / 1024 / 1024,
        lotes=lotes,
        celdas_por_lote=por_lote,
        minutos_estimados=unidades * SEGUNDOS_POR_UNIDAD / 60.0,
        dias_de_cuota=unidades / TOPE_POR_DIA,
    )


# ---------------------------------------------------------------------------
# Que celdas
# ---------------------------------------------------------------------------

# Celdas que le sirven al catalogo de impactos para ESTA ventana: las que cubren
# un tramo tocado por un hecho ya cerrado cuya ventana cae adentro. No es un
# filtro de ahorro: es lo que hace que `reanalisis cargar --desde --hasta` baje
# exactamente lo que el catalogo va a poder usar y ni una celda mas.
#
# El criterio de localizacion (geometria a `radio_geom_m`, mas km sobre tramos
# con `km_oficial`) es COPIA del de `core/impactos._tramos_de_hechos`, por la
# misma razon por la que aquel copia al del motor: si el backfill bajara clima
# para un conjunto de celdas distinto del que el catalogo consulta, la mitad de
# los hechos seguiria saliendo `sin_medicion` y nadie entenderia por que.
SQL_CELDAS_CON_HECHOS = """
WITH hechos AS (
    SELECT e.id, e.geom, e.ruta, e.km_desde, e.km_hasta
      FROM events e
     WHERE e.estado = 'vencido'
       AND coalesce(e.ocurrido_hasta, e.ultima_actualizacion) >= %(desde)s
       AND coalesce(e.ocurrido_desde, e.primera_vez_visto)    <  %(hasta)s
),
tramos AS (
    SELECT h.id AS hecho, r.id AS tramo
      FROM hechos h JOIN red_vial r ON ST_DWithin(h.geom, r.geom, %(radio)s)
     WHERE h.geom IS NOT NULL AND r.geom IS NOT NULL
    UNION
    SELECT h.id, r.id
      FROM hechos h
      JOIN red_vial r ON r.km_oficial AND r.ruta = h.ruta
       AND coalesce(h.km_hasta, h.km_desde) >= r.km_desde
       AND h.km_desde < r.km_hasta
     WHERE h.ruta IS NOT NULL AND h.km_desde IS NOT NULL
    UNION
    -- Los partes oficiales historicos (`origen='parte_oficial'`), que YA traen
    -- `tramo_id` resuelto por el importador y no necesitan volver a matchearse.
    --
    -- Sin esto el selector era ciego al unico corpus que llega al pasado:
    -- `events` arranca en 2026-05 (medido), asi que pedir marzo de 2025 daba
    -- "0 celdas objetivo" y el backfill no tenia adonde apuntar. Justo la
    -- ventana que el reanalisis existe para cubrir.
    SELECT -i.id, i.tramo_id
      FROM impactos i
     WHERE i.origen = 'parte_oficial' AND i.tramo_id IS NOT NULL
       AND i.hasta >= %(desde)s AND i.desde < %(hasta)s
)
SELECT c.id, c.lat, c.lon, count(DISTINCT t.hecho) AS hechos
  FROM tramos t
  JOIN tramo_celda_clima tc ON tc.tramo_id = t.tramo AND tc.metros <= %(radio_clima)s
  JOIN celdas_clima c ON c.id = tc.celda_id AND c.vigente
 GROUP BY c.id, c.lat, c.lon
 ORDER BY hechos DESC, c.id
"""

SQL_TODAS_LAS_CELDAS = """
SELECT id, lat, lon, 0 AS hechos
  FROM celdas_clima
 WHERE vigente
 ORDER BY i DESC, j
"""


def celdas_objetivo(
    cur,
    desde: date,
    hasta: date,
    limite: int | None = None,
    todas: bool = False,
    radio_geom_m: int = 2000,
    radio_clima_m: int = 30000,
) -> list[dict]:
    """Celdas a descargar, las mas utiles primero.

    Por defecto, las que cubren un hecho cerrado de la ventana, ordenadas por
    cuantos hechos cubren: con `--celdas N` se queda con las N que mas rinden.
    `todas=True` pide la grilla entera (2.145 celdas), que es la unica forma de
    construir la MITAD NEGATIVA del catalogo (las magnitudes altas donde NO paso
    nada) pero cuesta ~26 veces mas.
    """
    if todas:
        cur.execute(SQL_TODAS_LAS_CELDAS)
    else:
        cur.execute(
            SQL_CELDAS_CON_HECHOS,
            {
                "desde": datetime.combine(desde, datetime.min.time(), tzinfo=timezone.utc),
                "hasta": datetime.combine(hasta, datetime.min.time(), tzinfo=timezone.utc)
                + timedelta(days=1),
                "radio": radio_geom_m,
                "radio_clima": radio_clima_m,
            },
        )
    celdas = [dict(f) for f in cur.fetchall()]
    return celdas[:limite] if limite else celdas


def primera_observacion_viva(cur, celdas: list[int] | None = None) -> datetime | None:
    """Hora mas vieja medida en vivo SOBRE LAS CELDAS QUE SE VAN A ESCRIBIR.

    Es el borde: el reanalisis existe para lo que esta ANTES. Ver el guard de
    `cargar` para por que solapar no es gratis.

    DOS COSAS QUE ESTA CONSULTA APRENDIO A NO HACER (2026-08-22)
    ===========================================================
    1. **`celda_id IS NOT NULL`.** Antes miraba TODA la tabla, y
       `weather_samples` guarda dos cosas distintas: las celdas de la grilla
       (`celda_id` puesto) y las estaciones de superficie (`celda_id` en NULL,
       migracion 042 lo dejo asi a proposito). Una lectura de estacion NO es
       una medicion de la celda que este cargador va a escribir, asi que no
       puede fijarle el borde.
    2. **Por celda, no global.** Antes tomaba el minimo de la tabla entera: una
       sola celda observada le ponia el borde a las 2.163.

    Costo medido de no hacerlo: el borde global lo fijaban **7 filas sueltas de
    estaciones `ohmc` con `celda_id` NULL** --- una de 2019-03-07 --- y eso
    bloqueaba la reconstruccion de SIETE ANIOS sobre toda la grilla. El
    diagnostico era ademas enganiador: el mensaje decia "la ventana pisa lo que
    ya medimos en vivo" y no habia ninguna medicion de grilla en esa ventana.
    """
    sql = (
        "SELECT min(medido_en) AS m FROM weather_samples "
        " WHERE NOT es_pronostico AND NOT es_reanalisis AND celda_id IS NOT NULL"
    )
    params: dict = {}
    if celdas is not None:
        if not celdas:
            return None
        sql += " AND celda_id = ANY(%(celdas)s)"
        params["celdas"] = list(celdas)
    cur.execute(sql, params)
    fila = cur.fetchone()
    return fila["m"] if fila else None


# ---------------------------------------------------------------------------
# Descarga
# ---------------------------------------------------------------------------


def _parametros(puntos: list[tuple[float, float]], desde: date, hasta: date) -> dict:
    return {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in puntos),
        "start_date": desde.isoformat(),
        "end_date": hasta.isoformat(),
        "hourly": ",".join(VARIABLES),
        "timezone": TZ_ART,
        "timeformat": "iso8601",
        "models": MODELO,
    }


def pedir_archivo(
    puntos: list[tuple[float, float]], desde: date, hasta: date, cliente=None
) -> str:
    """Un pedido con todos los puntos del lote. Devuelve el JSON crudo."""
    parametros = _parametros(puntos, desde, hasta)
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            if cliente is not None:
                respuesta = cliente.get(URL_BASE, params=parametros)
            else:
                with httpx.Client(timeout=TIMEOUT_S) as c:
                    respuesta = c.get(URL_BASE, params=parametros)
            if respuesta.status_code == 429:
                ultimo = ErrorReanalisis("Open-Meteo respondio 429 (tope por minuto)")
                log.warning("429 (intento %d): se espera %.0f s", intento + 1, ESPERA_429_S)
                time.sleep(ESPERA_429_S)
                continue
            if 400 <= respuesta.status_code < 500:
                raise ErrorReanalisis(
                    f"Open-Meteo archive respondio {respuesta.status_code}: "
                    f"{(respuesta.text or '')[:300]}"
                )
            if respuesta.status_code >= 500:
                ultimo = ErrorReanalisis(f"Open-Meteo archive respondio {respuesta.status_code}")
                log.warning("archive %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            return respuesta.text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("archive sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorReanalisis(f"Open-Meteo archive fallo tras {REINTENTOS + 1} intentos: {ultimo}")


def _momento(texto: str, offset_s: int) -> datetime:
    return datetime.fromisoformat(texto).replace(tzinfo=timezone(timedelta(seconds=offset_s)))


def filas(crudo: str, celdas: list[dict]) -> list[tuple]:
    """Aplana el JSON del archivo a filas listas para `SQL_UPSERT`.

    La posicion que se guarda es la PEDIDA (el centro de la celda), no la que
    devuelve Open-Meteo: el nodo de grilla de ERA5-Land esta a hasta 5 km y usar
    el devuelto partiria la serie de la celda en dos posiciones distintas, que
    es exactamente lo que la clave `(lat_r, lon_r)` no perdona (ver la
    advertencia sobre el paso de grilla en sources/clima/FUENTE.md).
    """
    datos = json.loads(crudo)
    if isinstance(datos, dict):  # un solo punto -> objeto suelto
        datos = [datos]

    salida: list[tuple] = []
    for idx, bloque in enumerate(datos):
        if idx >= len(celdas):
            break
        celda = celdas[idx]
        horario = bloque.get("hourly") or {}
        tiempos = horario.get("time") or []
        offset_s = int(bloque.get("utc_offset_seconds") or 0)
        series = {v: (horario.get(v) or []) for v in VARIABLES}
        lat, lon = float(celda["lat"]), float(celda["lon"])
        for i, texto in enumerate(tiempos):
            medido_en = _momento(texto, offset_s)
            valores = [(series[v][i] if i < len(series[v]) else None) for v in VARIABLES]
            if all(v is None for v in valores):
                # Hora sin ningun dato: no aporta y ocupa una fila. ERA5 las
                # devuelve en el borde del rango disponible.
                continue
            salida.append(
                (
                    int(celda["id"]), lat, lon,
                    medido_en, medido_en + LAG_PUBLICACION,
                    *valores,
                )
            )
    return salida


# ---------------------------------------------------------------------------
# El job
# ---------------------------------------------------------------------------


@dataclass
class Resultado:
    presupuesto: Presupuesto
    filas_escritas: int = 0
    filas_nuevas: int = 0
    lotes_ok: int = 0
    horas_sin_dato: int = 0
    lotes_fallados: int = 0
    celdas: list[dict] = field(default_factory=list)
    muestra: list[tuple] = field(default_factory=list)
    dry_run: bool = False


def cargar(
    cur,
    desde: date,
    hasta: date,
    limite_celdas: int | None = None,
    todas: bool = False,
    dry_run: bool = False,
    permitir_solape: bool = False,
    cfg: dict | None = None,
    cliente=None,
    celdas: list[dict] | None = None,
) -> Resultado:
    """Baja `[desde, hasta]` sobre las celdas elegidas y las escribe.

    Idempotente: la clave `(fuente, lat_r, lon_r, medido_en, emitido_en)` y el
    `emitido_en` DETERMINISTA (`medido_en + LAG_PUBLICACION`) hacen que correr
    la misma carga dos veces reescriba las mismas filas en vez de duplicarlas.
    Eso no es gratis por casualidad: si `emitido_en` fuera la hora de la corrida
    —como en las fuentes en vivo, donde es lo correcto— cada rescate de la misma
    ventana crearia una serie paralela nueva.
    """
    if desde > hasta:
        raise ValueError(f"ventana invertida: {desde} > {hasta}")
    if desde < PRIMER_DIA:
        raise ValueError(f"la API no tiene datos antes de {PRIMER_DIA.isoformat()}")

    if celdas is None:
        radio_geom = int((cfg or {}).get("matching", {}).get("radio_geom_m", 2000))
        radio_clima = int((cfg or {}).get("matching", {}).get("radio_weather_m", 30000))
        celdas = celdas_objetivo(
            cur, desde, hasta, limite=limite_celdas, todas=todas,
            radio_geom_m=radio_geom, radio_clima_m=radio_clima,
        )

    # El guard va DESPUES de elegir las celdas, y no antes, porque la pregunta
    # que tiene que contestar es "¿ya medimos EN VIVO alguna de las celdas que
    # estoy por escribir?". Preguntado antes, sobre la tabla entera, una celda
    # observada le ponia el borde a las 2.163 y volvia imposible reconstruir el
    # pasado de las otras 2.162.
    borde = primera_observacion_viva(cur, [c["id"] for c in celdas] if celdas else None)
    if borde is not None and not permitir_solape:
        limite = borde.date() - timedelta(days=1)
        if hasta > limite:
            raise ValueError(
                f"la ventana pisa lo que ya medimos en vivo en alguna de las "
                f"{len(celdas)} celdas pedidas (primera observacion de grilla "
                f"{borde.isoformat()}). El reanalisis es para reconstruir el PASADO "
                f"que no tenemos: donde hay observacion propia, esa es la buena. "
                f"Usa --hasta {limite.isoformat()} o --permitir-solape si sabes lo "
                f"que estas haciendo."
            )
    presupuesto = presupuestar(len(celdas), desde, hasta)
    resultado = Resultado(presupuesto=presupuesto, celdas=celdas, dry_run=dry_run)
    if not celdas:
        return resultado

    lotes = [
        celdas[i:i + presupuesto.celdas_por_lote]
        for i in range(0, len(celdas), presupuesto.celdas_por_lote)
    ]
    if dry_run:
        # Se baja UN lote y nada mas: alcanza para mostrar filas reales (que es
        # lo que un dry-run tiene que dejar ver) sin gastar la cuota entera de
        # una carga que no se va a escribir.
        lotes = lotes[:1]

    # Se cuenta UNA vez al principio y otra al final, no por lote: con la grilla
    # entera son 18 M de filas y un `count(*)` por lote convertiria el backfill
    # en un escaneo repetido de la tabla.
    antes = 0 if dry_run or cur is None else _contar_era5(cur)

    listo_en = 0.0
    for numero, lote in enumerate(lotes, start=1):
        espera = listo_en - time.monotonic()
        if espera > 0:
            time.sleep(espera)
        listo_en = time.monotonic() + len(lote) * peso_por_celda(presupuesto.dias) * SEGUNDOS_POR_UNIDAD
        puntos = [(float(c["lat"]), float(c["lon"])) for c in lote]
        # La cuota se asienta ANTES de mirar si el lote salio bien: la llamada a
        # la API ya se hizo y ya se conto del lado del proveedor. Registrarla
        # solo en el camino feliz haria que un lote fallido gastara invisible,
        # que es justo el bug que este registro vino a tapar.
        #
        # Va ACA, en `cargar()`, y no en quien la llama: `carga.py` pega con
        # `httpx` crudo --- es la unica de las siete fuentes de Open-Meteo que no
        # pasa por `reservar_llamada_persistida` --- y hasta el 2026-08-23 su
        # gasto era INVISIBLE. Se arreglo primero solo en `backfill.py`, con lo
        # cual `cli.py reanalisis cargar` llamado directo seguia sin contar. Un
        # solo lugar donde se cuenta, y es este.
        if cur is not None and not dry_run:
            sumar_llamadas(cur, CLAVE_CUOTA, round(peso_por_celda(presupuesto.dias) * len(lote)))
        try:
            crudo = pedir_archivo(puntos, desde, hasta, cliente=cliente)
        except ErrorReanalisis as exc:
            # Un lote que falla no tira abajo la carga: lo que ya se escribio
            # sirve igual y el lote se recupera volviendo a correr el comando
            # (es idempotente).
            log.error("lote %d/%d fallo: %s", numero, len(lotes), exc)
            resultado.lotes_fallados += 1
            continue

        del_lote = filas(crudo, lote)
        resultado.lotes_ok += 1
        # ERA5 no llega hasta hoy y la API NO avisa: devuelve el rango completo
        # con nulos. Si no se dijera aca, una carga de una ventana demasiado
        # reciente terminaria con "lotes ok=1" y cero filas, que se lee como
        # exito. El hueco se ve como filas faltantes contra el presupuesto.
        esperadas = len(lote) * presupuesto.dias * 24
        if len(del_lote) < esperadas:
            resultado.horas_sin_dato += esperadas - len(del_lote)
            log.warning(
                "lote %d/%d: %d de %d horas sin dato (ERA5 publica con ~%d dias de "
                "retraso; las horas mas recientes de la ventana todavia no existen)",
                numero, len(lotes), esperadas - len(del_lote), esperadas,
                LAG_PUBLICACION.days,
            )
        if not resultado.muestra:
            resultado.muestra = del_lote[:5]
        if dry_run or cur is None:
            resultado.filas_escritas += len(del_lote)
            continue

        cur.executemany(SQL_UPSERT, del_lote)
        resultado.filas_escritas += len(del_lote)
        log.info(
            "reanalisis lote %d/%d -> %d celdas, %d filas",
            numero, len(lotes), len(lote), len(del_lote),
        )
    if not dry_run and cur is not None:
        resultado.filas_nuevas = _contar_era5(cur) - antes
    return resultado


def _contar_era5(cur) -> int:
    """Cuantas filas de reanalisis hay. Lo sirve el indice parcial de la 045."""
    cur.execute("SELECT count(*) AS n FROM weather_samples WHERE es_reanalisis")
    return int(cur.fetchone()["n"])
