"""Ensemble de Open-Meteo: probabilidad de superar un umbral, no un número solo.

    GET https://ensemble-api.open-meteo.com/v1/ensemble
        ?latitude=..&longitude=..&hourly=precipitation
        &models=ecmwf_ifs025&forecast_hours=168

QUÉ ES Y POR QUÉ IMPORTA MÁS QUE UNA FUENTE MÁS
===============================================
Un ensemble son 50 corridas del mismo modelo con condiciones iniciales apenas
distintas. No dice "van a caer 30 mm": dice "de 50 futuros posibles, 12 pasan
los 20 mm".

Todo el motor produce una PROBABILIDAD, y hasta hoy esa probabilidad sale de
pesos elegidos por criterio operativo sobre un pronóstico DETERMINISTA. El
propio JSON de `amenazas` lo confiesa en cada fila:
`"peso": "juicio_propio_sin_calibrar"`.

Esto cambia eso en un punto, y sólo en uno, pero es el que importa: la
probabilidad de que se **supere un umbral meteorológico** deja de ser un número
inventado y pasa a ser una frecuencia contada sobre miembros. Y el umbral con el
que se cuenta es **oficial** (los del SMN, `config/umbrales_smn.yaml`), así que
ninguna de las dos mitades la ponemos nosotros.

LO QUE SIGUE SIN SER
====================
Probabilidad de que la ruta se corte. Que llueva más de 20 mm y que la RN9 quede
intransitable son dos hechos distintos, y el segundo necesita `impactos`, no
meteorología. Esta fuente acerca la primera mitad y no toca la segunda.
Confundirlas sería exactamente el error que el proyecto viene evitando capa por
capa.

Por eso **no enciende ninguna señal todavía**: encenderla cambia lo que el
tablero dice, y eso se hace con evidencia escrita, como se hizo con
`rio_pronostico` el 2026-08-20.

POR QUÉ NO CORRE SOBRE LAS 2.163 CELDAS
=======================================
Medido el 2026-08-21: la respuesta de ECMWF IFS025 con 50 miembros, 168 h y una
variable pesa **49 kB por punto**. Sobre la grilla entera son 106 MB de crudo
por corrida, y `raw_documents` no se borra nunca: 77 GB al año. Es el mismo
motivo por el que `ina_wfs` no pide la serie embebida en cada corrida.

Pero el recorte no es por recortar. Un ensemble sólo **informa donde el
resultado es incierto**: donde el determinista dice 0 mm, los 50 miembros dicen
0 mm y no hay nada que contar. Así que la fuente corre sobre las celdas que el
pronóstico determinista de `clima` marca con lluvia en la ventana. Medido el
2026-08-21: **82 celdas de 2.163** con ≥1 mm en 72 h, o sea 4 MB por corrida en
vez de 106. En un día de temporal serán más, que es justo cuando se lo quiere.

`ensemble_clima.umbral_disparo_mm` deja escrito en cada fila qué corte la hizo
entrar, para que **la ausencia sea legible**: una celda sin fila no dice que el
ensemble haya pronosticado seco, dice que no se le preguntó.

POR QUÉ ACUMULADOS Y NO HORAS
=============================
Guardar 50 miembros × 168 h × N celdas es la misma explosión por otro lado. Y el
motor no lee horas: lee ACUMULADOS en ventanas. Así que se acumula por miembro
ANTES de guardar, que es la cantidad que después se consulta.

`miembros` se guarda **entero**, no sólo los percentiles: los umbrales del SMN
son regionales y pueden cambiar, y con percentiles no se puede recalcular la
frecuencia de excedencia contra un umbral nuevo. Con los 50 números, sí.

CUOTA
=====
Clave `open_meteo`, compartida con `clima`, `inundacion` y `reanalisis`. Cada
coordenada cuenta como una llamada, así que una corrida son ~82 unidades contra
las 600/min y 10.000/día del plan gratuito — al lado de las 2.163 de `clima`, es
ruido. Se respeta el mismo ritmo por punto que `clima` porque el tope por minuto
es del proveedor, no de la fuente.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.cuotas import reservar_llamada_persistida
from core.db import obtener_conexion
from core.modelos import Observacion
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

CLAVE_CUOTA = "open_meteo"

URL_BASE = "https://ensemble-api.open-meteo.com/v1/ensemble"

TIMEOUT_S = 120.0
REINTENTOS = 1
TZ_ART = "America/Argentina/Buenos_Aires"

# ECMWF IFS025 y no ICON ni GFS: es el que más miembros da (50 contra 39 y 30,
# medido 2026-08-21) y el único que cubre 168 h, que es exactamente la ventana
# más larga del motor. No se mezclan modelos en una misma fila: `modelo` es
# parte de la clave, así que sumar otro después es agregar filas, no migrar.
MODELO = "ecmwf_ifs025"

# Hoy sólo lluvia. Es la variable con umbral oficial del SMN acumulable en
# ventana y la que sostiene la señal `lluvia` del motor. Viento y nieve tienen
# umbral oficial también, pero el de viento es de ráfaga instantánea (no se
# acumula, así que la cuenta sobre miembros es otra) y agregar variables
# multiplica el crudo por punto. Se suman de a una y con su propia decisión.
VARIABLES = ("precipitation",)

# Ventanas de acumulación. Son las del motor (`amenazas calcular --ventana`).
VENTANAS_HORAS = (6, 12, 24, 72, 168)
HORAS_PEDIDAS = max(VENTANAS_HORAS)

# Corte del determinista para que una celda entre. 1 mm en la ventana: por
# debajo de eso el ensemble no tiene nada que contar y la celda es crudo puro.
# Es un corte OPERATIVO nuestro, no un umbral de organismo, y por eso viaja
# escrito en cada fila (`umbral_disparo_mm`).
UMBRAL_DISPARO_MM = 1.0
VENTANA_DISPARO_HORAS = 72

# Puntos por llamada y ritmo: los mismos de `clima`, porque el tope es del
# proveedor. Ver sources/clima/fuente.py.
LOTE_PUNTOS = 50
TOPE_POR_MINUTO = 600
MARGEN_RITMO = 0.85
SEGUNDOS_POR_PUNTO = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)
ESPERA_429_S = 62.0


class ErrorEnsemble(RuntimeError):
    """Error no recuperable de la API de ensemble."""


# ------------------------------------------------------------ celdas a pedir

# Las celdas con lluvia pronosticada por el DETERMINISTA en la ventana de
# disparo. `es_pronostico` es la columna generada de `weather_samples`
# (`medido_en >= emitido_en`): se mira el futuro, no lo ya observado.
SQL_CELDAS = """
SELECT lat_r::float8 AS lat, lon_r::float8 AS lon, sum(precipitacion_mm) AS mm
  FROM weather_samples
 WHERE fuente = 'open-meteo'
   AND es_pronostico
   AND precipitacion_mm IS NOT NULL
   AND medido_en BETWEEN now() AND now() + make_interval(hours => %s)
 GROUP BY lat_r, lon_r
HAVING sum(precipitacion_mm) >= %s
 ORDER BY sum(precipitacion_mm) DESC
"""

SQL_TODAS = """
SELECT lat::float8 AS lat, lon::float8 AS lon, NULL::float8 AS mm
  FROM celdas_clima
 ORDER BY lat, lon
"""


def celdas_a_pedir(cur, todas: bool = False) -> list[dict]:
    if todas:
        cur.execute(SQL_TODAS)
    else:
        cur.execute(SQL_CELDAS, (VENTANA_DISPARO_HORAS, UMBRAL_DISPARO_MM))
    return [dict(f) for f in cur.fetchall()]


# --------------------------------------------------------------------- pedido


def _parametros(puntos: list[tuple[float, float]]) -> dict:
    return {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in puntos),
        "hourly": ",".join(VARIABLES),
        "models": MODELO,
        "forecast_hours": HORAS_PEDIDAS,
        "timezone": TZ_ART,
        "timeformat": "iso8601",
    }


def pedir_ensemble(puntos: list[tuple[float, float]]) -> tuple[str, str]:
    """Un pedido con todos los puntos del lote. Devuelve `(json_crudo, url)`."""
    parametros = _parametros(puntos)
    url = f"{URL_BASE}?{httpx.QueryParams(parametros)}"
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cli:
                r = cli.get(URL_BASE, params=parametros)
            if r.status_code == 429:
                # El tope es por MINUTO: esperar el minuto entero es lo único
                # que lo despeja. Mismo criterio que `clima`.
                log.warning("clima_ensemble: 429, se espera %.0f s", ESPERA_429_S)
                time.sleep(ESPERA_429_S)
                ultimo = ErrorEnsemble(f"429: {r.text[:200]}")
                continue
            r.raise_for_status()
            return r.text, url
        except Exception as exc:  # noqa: BLE001 - se reenvuelve abajo
            ultimo = exc
    raise ErrorEnsemble(f"ensemble falló tras {REINTENTOS + 1} intentos: {ultimo}")


# --------------------------------------------------------------------- parseo


@dataclass
class Acumulado:
    lat: float
    lon: float
    variable: str
    ventana_horas: int
    emitido_en: datetime
    desde: datetime
    hasta: datetime
    miembros: list[float]
    # La celda de `celdas_clima` por la que se pidió. NO es (lat, lon): la API
    # devuelve el punto de la grilla DEL MODELO que la contiene (0,25° de ECMWF
    # contra 0,35° nuestros), así que dos celdas nuestras pueden caer en el
    # mismo punto. Ver migración 126.
    lat_pedida: float | None = None
    lon_pedida: float | None = None
    umbral_disparo_mm: float | None = None

    @property
    def n(self) -> int:
        return len(self.miembros)

    def percentil(self, q: float) -> float:
        """Percentil por posición sobre los miembros ordenados.

        Sin interpolar: un miembro ES un escenario completo y coherente, y
        promediar dos escenarios da uno que ningún modelo produjo. Para 50
        miembros la diferencia con interpolar es despreciable; la razón de
        elegir así no es numérica sino de significado.
        """
        if not self.miembros:
            raise ValueError("acumulado sin miembros")
        orden = sorted(self.miembros)
        i = min(len(orden) - 1, max(0, int(round(q * (len(orden) - 1)))))
        return orden[i]

    def probabilidad_de_superar(self, mm: float) -> float:
        """Fracción de miembros que pasan `mm`. Es LA razón de esta tabla."""
        if not self.miembros:
            raise ValueError("acumulado sin miembros")
        return sum(1 for v in self.miembros if v >= mm) / len(self.miembros)


@dataclass
class Parseo:
    acumulados: list[Acumulado] = field(default_factory=list)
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


def _miembros_de(horario: dict, variable: str) -> list[str]:
    """Las claves de los miembros, en orden estable.

    La API devuelve `precipitation` (el control) y `precipitation_memberNN`.
    El control **no** entra: es una corrida más determinista, y contarla junto a
    los miembros perturbados le daría a un escenario el doble de peso que a los
    otros en cualquier frecuencia que se calcule después.
    """
    return sorted(k for k in horario if k.startswith(f"{variable}_member"))


def parsear(crudo: str, pedidos: list[dict] | None = None) -> Parseo:
    """Respuesta de la API -> acumulados por punto, variable y ventana.

    `pedidos` son las celdas que se pidieron, EN ORDEN. Se aparean por posición
    y no por coordenada, que es la única forma que funciona: la API devuelve el
    punto de la grilla del modelo, no el que se le pidió (ver migración 126).
    """
    salida = Parseo()
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError) as exc:
        raise ErrorEnsemble(f"la API no devolvió JSON: {exc}") from exc
    # Con varias coordenadas la API devuelve una lista; con una sola, un dict.
    bloques = datos if isinstance(datos, list) else [datos]
    salida.puntos = len(bloques)

    if pedidos is not None and len(pedidos) != len(bloques):
        # Sin la correspondencia por posición no se puede saber qué celda
        # originó cada bloque, y adivinarla por cercanía sería inventar. Se
        # sigue sin la celda pedida antes que con una equivocada.
        log.warning("clima_ensemble: %d bloques para %d pedidos, se pierde la "
                    "celda de origen", len(bloques), len(pedidos))
        pedidos = None

    for i, bloque in enumerate(bloques):
        lat, lon = bloque.get("latitude"), bloque.get("longitude")
        horario = bloque.get("hourly") or {}
        tiempos = [_momento(t) for t in (horario.get("time") or [])]
        if lat is None or lon is None or not tiempos:
            salida._contar("bloque_incompleto")
            continue
        pedido = pedidos[i] if pedidos else {}
        lat_pedida, lon_pedida = pedido.get("lat"), pedido.get("lon")
        disparo = pedido.get("mm")

        for variable in VARIABLES:
            claves = _miembros_de(horario, variable)
            if not claves:
                salida._contar("sin_miembros")
                continue
            for ventana in VENTANAS_HORAS:
                if len(tiempos) < ventana:
                    # La corrida no llega tan lejos: no se inventa el resto.
                    salida._contar(f"ventana_{ventana}_incompleta")
                    continue
                acum: list[float] = []
                incompleto = False
                for k in claves:
                    serie = horario.get(k) or []
                    if len(serie) < ventana:
                        incompleto = True
                        break
                    # Un `None` en el medio es un hueco del modelo, no un 0:
                    # sumarlo como 0 subestimaría la lluvia del miembro.
                    tramo = serie[:ventana]
                    if any(v is None for v in tramo):
                        incompleto = True
                        break
                    acum.append(round(float(sum(tramo)), 2))
                if incompleto or not acum:
                    salida._contar("miembro_incompleto")
                    continue
                salida.acumulados.append(Acumulado(
                    lat=float(lat), lon=float(lon),
                    variable=variable, ventana_horas=ventana,
                    emitido_en=tiempos[0],
                    desde=tiempos[0],
                    hasta=tiempos[0] + timedelta(hours=ventana),
                    miembros=acum,
                    lat_pedida=lat_pedida, lon_pedida=lon_pedida,
                    umbral_disparo_mm=disparo,
                ))
    salida.acumulados.sort(key=lambda a: (a.lat, a.lon, a.variable, a.ventana_horas))
    return salida


# --------------------------------------------------------------- persistencia

SQL_UPSERT = """
INSERT INTO ensemble_clima (
    modelo, lat, lon, variable, ventana_horas, emitido_en, desde, hasta,
    n_miembros, miembros, minimo, p10, p50, p90, maximo, media,
    umbral_disparo_mm, lat_pedida, lon_pedida
) VALUES (
    %(modelo)s, %(lat)s, %(lon)s, %(variable)s, %(ventana)s, %(emitido)s,
    %(desde)s, %(hasta)s, %(n)s, %(miembros)s, %(minimo)s, %(p10)s, %(p50)s,
    %(p90)s, %(maximo)s, %(media)s, %(disparo)s, %(lat_pedida)s, %(lon_pedida)s
)
ON CONFLICT (modelo, lat_r, lon_r, variable, ventana_horas, emitido_en)
DO UPDATE SET
    n_miembros        = EXCLUDED.n_miembros,
    miembros          = EXCLUDED.miembros,
    minimo            = EXCLUDED.minimo,
    p10               = EXCLUDED.p10,
    p50               = EXCLUDED.p50,
    p90               = EXCLUDED.p90,
    maximo            = EXCLUDED.maximo,
    media             = EXCLUDED.media,
    umbral_disparo_mm = EXCLUDED.umbral_disparo_mm,
    lat_pedida        = EXCLUDED.lat_pedida,
    lon_pedida        = EXCLUDED.lon_pedida,
    capturado_en      = now()
RETURNING (xmax = 0) AS insertada
"""


def escribir(cur, acumulados: list[Acumulado]) -> tuple[int, int]:
    """Upsert idempotente. Devuelve `(escritas, nuevas)`."""
    escritas = nuevas = 0
    vistas: set[tuple] = set()
    for a in acumulados:
        clave = (MODELO, round(a.lat, 4), round(a.lon, 4), a.variable,
                 a.ventana_horas, a.emitido_en)
        if clave in vistas:
            log.warning("clima_ensemble: clave repetida %s, se saltea", clave)
            continue
        vistas.add(clave)
        cur.execute(SQL_UPSERT, {
            "modelo": MODELO, "lat": a.lat, "lon": a.lon,
            "variable": a.variable, "ventana": a.ventana_horas,
            "emitido": a.emitido_en, "desde": a.desde, "hasta": a.hasta,
            "n": a.n, "miembros": a.miembros,
            "minimo": min(a.miembros), "p10": a.percentil(0.10),
            "p50": a.percentil(0.50), "p90": a.percentil(0.90),
            "maximo": max(a.miembros),
            "media": round(sum(a.miembros) / a.n, 2),
            "disparo": a.umbral_disparo_mm,
            "lat_pedida": a.lat_pedida, "lon_pedida": a.lon_pedida,
        })
        escritas += 1
        if cur.fetchone()["insertada"]:
            nuevas += 1
    return escritas, nuevas


# --------------------------------------------------------------------- fuente


class FuenteClimaEnsemble(FuenteBase):
    """Un `DocumentoCrudo` por lote de celdas; sólo `ensemble_clima`."""

    clave = "clima_ensemble"
    itera_corredores = False  # la grilla es nacional

    def __init__(self, todas: bool = False) -> None:
        self.todas = todas
        self.celdas = 0
        self.escritas = 0
        self.nuevas = 0
        self.descartes: dict = {}
        self.sin_cuota = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("clima_ensemble: la grilla es nacional, se ignora --corredor %s", corredor)
        with obtener_conexion() as con, con.cursor() as cur:
            celdas = celdas_a_pedir(cur, todas=self.todas)
        self.celdas = len(celdas)
        if not celdas:
            # Un día sin lluvia pronosticada NO es un fallo: es la respuesta.
            # Se emite un documento vacío para que la corrida quede en `ok` con
            # la nota explicando por qué no hay filas, en vez de un error.
            log.info("clima_ensemble: ninguna celda supera %s mm en %s h, no se pide nada",
                     UMBRAL_DISPARO_MM, VENTANA_DISPARO_HORAS)
            return

        lotes = [celdas[i:i + LOTE_PUNTOS] for i in range(0, len(celdas), LOTE_PUNTOS)]
        log.info("clima_ensemble: %d celdas en %d lotes de hasta %d",
                 len(celdas), len(lotes), LOTE_PUNTOS)

        for n, lote in enumerate(lotes):
            arranque = time.monotonic()
            # Cada coordenada cuenta como una llamada para la cuota del
            # proveedor. Si no hay tope configurado esto es un no-op que no
            # toca la base (ver `core.cuotas.reservar_llamada_persistida`).
            if not all(reservar_llamada_persistida(CLAVE_CUOTA) for _ in lote):
                self.sin_cuota += len(lote)
                log.warning("clima_ensemble: cuota %s agotada, se corta en el lote %d",
                            CLAVE_CUOTA, n)
                break
            puntos = [(c["lat"], c["lon"]) for c in lote]
            crudo, url = pedir_ensemble(puntos)
            yield DocumentoCrudo(
                url=url,
                contenido_texto=crudo,
                content_type="application/json",
                id_externo=(f"ensemble-{MODELO}-{n}-"
                            f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H')}"),
                # Las celdas pedidas van EN ORDEN en el crudo: es la única
                # forma de saber después qué celda originó cada bloque de la
                # respuesta (ver migración 126). Sin esto un reproceso pierde
                # la correspondencia.
                metadatos={"modelo": MODELO, "lote": n, "puntos": len(puntos),
                           "pedidos": [{"lat": c["lat"], "lon": c["lon"],
                                        "mm": c["mm"]} for c in lote]},
            )
            # Ritmo por punto, no pausa fija: el tope es por minuto y la API
            # tarda distinto cada vez. Mismo criterio que `clima`.
            piso = len(puntos) * SEGUNDOS_POR_PUNTO
            resto = piso - (time.monotonic() - arranque)
            if resto > 0 and n < len(lotes) - 1:
                time.sleep(resto)

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un pronóstico no es un hecho vial reportado: va a `ensemble_clima`."""
        return []

    # ----------------------------------------------------------- persistencia

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        if not doc.contenido_texto:
            return {"encontrados": 0, "nuevos": 0}
        pedidos = (doc.metadatos or {}).get("pedidos")
        parseo = parsear(doc.contenido_texto, pedidos)
        for motivo, n in parseo.descartes.items():
            self.descartes[motivo] = self.descartes.get(motivo, 0) + n
        if not parseo.acumulados:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run
            self._imprimir_dry_run(parseo)
            return {"encontrados": len(parseo.acumulados), "nuevos": 0}

        escritas, nuevas = escribir(cur, parseo.acumulados)
        self.escritas += escritas
        self.nuevas += nuevas
        return {"encontrados": escritas, "nuevos": nuevas}

    def nota(self) -> str | None:
        if not self.celdas:
            return (f"ninguna celda con >= {UMBRAL_DISPARO_MM} mm pronosticados en "
                    f"{VENTANA_DISPARO_HORAS} h: no se pidió nada (no es un fallo)")
        partes = [f"celdas pedidas: {self.celdas} (de las que el determinista marca "
                  f">= {UMBRAL_DISPARO_MM} mm en {VENTANA_DISPARO_HORAS} h)",
                  f"acumulados: {self.escritas}, {self.nuevas} nuevos",
                  f"modelo: {MODELO}"]
        if self.sin_cuota:
            partes.append(f"{self.sin_cuota} celdas SIN PEDIR por cuota agotada")
        if self.descartes:
            partes.append("descartados: " + ", ".join(
                f"{k} {v}" for k, v in sorted(self.descartes.items())))
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info("clima_ensemble: %d celdas, %d acumulados, %d nuevos, descartes=%s",
                 self.celdas, self.escritas, self.nuevas, self.descartes)

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(parseo: Parseo) -> None:
        de24 = [a for a in parseo.acumulados if a.ventana_horas == 24]
        print(f"\n[dry-run] ensemble_clima modelo={MODELO} puntos={parseo.puntos} "
              f"acumulados={len(parseo.acumulados)} descartes={parseo.descartes or '-'}")
        if not de24:
            return
        print(f"  ventana 24 h — {de24[0].n} miembros — emitido {de24[0].emitido_en.isoformat()}")
        print(f"  {'lat':>9} {'lon':>9} {'p10':>7} {'p50':>7} {'p90':>7} {'max':>7}"
              f" {'P(>=10mm)':>10} {'P(>=20mm)':>10}")
        for a in sorted(de24, key=lambda a: -a.percentil(0.90))[:10]:
            print(f"  {a.lat:>9.3f} {a.lon:>9.3f} {a.percentil(.1):>7.1f} "
                  f"{a.percentil(.5):>7.1f} {a.percentil(.9):>7.1f} {max(a.miembros):>7.1f}"
                  f" {a.probabilidad_de_superar(10):>9.0%} {a.probabilidad_de_superar(20):>9.0%}")
        if len(de24) > 10:
            print(f"  ... {len(de24) - 10} celdas más (no se escriben en dry-run)")


__all__ = [
    "Acumulado", "CLAVE_CUOTA", "ErrorEnsemble", "FuenteClimaEnsemble",
    "MODELO", "Parseo", "UMBRAL_DISPARO_MM", "URL_BASE", "VARIABLES",
    "VENTANAS_HORAS", "VENTANA_DISPARO_HORAS", "celdas_a_pedir", "escribir",
    "parsear", "pedir_ensemble",
]
