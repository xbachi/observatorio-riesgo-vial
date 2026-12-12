"""Humo y polvo: lo único que vería la ceniza llegar a la calzada.

    GET https://air-quality-api.open-meteo.com/v1/air-quality
        ?latitude=..&longitude=..&hourly=pm10,pm2_5,dust,european_aqi,us_aqi

EL HUECO QUE CUBRE
==================
El motor tiene señal de `fuego` (`foco_calor` de VIIRS a ≤20 km, `indice_fuego`
del FWI) y señal de `visibilidad` (estaciones de superficie contra el umbral de
NIEBLA de la OMM, 1.000 m). Lo que **no** tiene es nada que diga si el humo de
ese fuego está llegando a la ruta.

No es un detalle: las quemas del Delta del Paraná cortaron la RN168 y la RN174
**por humo**, no por fuego. El foco estaba a kilómetros; lo que cortó la ruta fue
la pluma.

Y el pronóstico de visibilidad que ya tenemos es ciego a eso:
`clima_visibilidad` sale del campo `visibility` del modelo meteorológico, que
diagnostica niebla y nube. El humo de incendio es un aerosol que transporta otro
modelo (CAMS), y no entra en ese diagnóstico.

POR QUÉ NO ENCIENDE NINGUNA SEÑAL
=================================
Por dos caminos, y los dos se cierran:

1. Los índices AQI (`european_aqi` de la EEA, `us_aqi` de la EPA) son
   **oficiales pero de SALUD**. Un AQI 150 dice que el aire hace mal a la
   gente, no que un camión no vea la banquina. Usarlo como umbral vial sería el
   mismo error de categoría que este proyecto viene evitando capa por capa.
2. Convertir PM2,5 a **metros de visibilidad** —que es la unidad en la que el
   motor ya razona, y donde sí hay umbral oficial (OMM, 1.000 m)— se puede con
   la ecuación de Koschmieder, pero necesita una eficiencia de extinción másica
   que varía con la humedad y el tipo de aerosol (~3 a 5 m²/g). Elegir un valor
   de ese rango es elegir un número nuestro, y ahí el umbral dejaría de ser
   oficial aunque siguiera diciendo "1.000 m".

Así que entra como MEDICIÓN, igual que el caudal del INA y la PMA areal. Pero es
la única de las tres con un **camino concreto para encenderse**: las estaciones
de superficie que ya ingerimos miden visibilidad EN METROS, así que el día que
haya suficientes horas con humo se puede medir la relación PM → visibilidad
observada, y el coeficiente deja de ser elegido y pasa a ser medido.

DÓNDE CORRE, Y POR QUÉ NO EN TODOS LADOS
========================================
Sólo sobre las celdas de `celdas_clima` que tienen un foco de calor cerca. Mismo
criterio que `clima_ensemble`: donde no hay fuego, el aerosol no dice nada que
el pronóstico de visibilidad no diga ya, y pedirlo sería guardar crudo por nada
(`raw_documents` no se borra). En un día sin incendios no se pide nada, y eso
no es un fallo: es la respuesta.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable


from core.cuotas import reservar_llamada_persistida
from core.db import obtener_conexion
from core.modelos import Observacion
from core.calidad import BalanceDescarga
from core.http import cliente as cliente_http
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

CLAVE_CUOTA = "open_meteo"
FUENTE = "cams"
URL_BASE = "https://air-quality-api.open-meteo.com/v1/air-quality"

TZ_ART = "America/Argentina/Buenos_Aires"

VARIABLES = ("pm10", "pm2_5", "dust", "european_aqi", "us_aqi")

# variable de la API -> columna de `calidad_aire`
COLUMNAS = {
    "pm10": "pm10",
    "pm2_5": "pm2_5",
    "dust": "polvo",
    "european_aqi": "aqi_europeo",
    "us_aqi": "aqi_eeuu",
}

DIAS_PRONOSTICO = 3

# Los mismos de `clima`: el tope por minuto es del proveedor, no de la fuente.
LOTE_PUNTOS = 100
TOPE_POR_MINUTO = 600
MARGEN_RITMO = 0.85
SEGUNDOS_POR_PUNTO = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)

# A qué distancia de un foco se pide. 50 km y no los 20 km de `foco_calor`: ese
# radio es el de la PLUMA que puede llegar a la ruta, y acá lo que se quiere
# medir es justamente si llegó — pedirlo sólo donde el foco ya dispara la señal
# dejaría afuera el caso interesante, que es el humo que viaja.
RADIO_FOCO_M = 50000

# Banda de plausibilidad para el particulado, en µg/m³. El récord mundial ronda
# los ~1.000 µg/m³ de PM2,5 en incendios extremos; 5.000 deja lugar de sobra y
# ataja el centinela y el error de unidad. Un negativo es sensor roto, no aire
# más limpio que el vacío.
PM_MAX = 5000.0


class ErrorCalidadAire(RuntimeError):
    """Error no recuperable de la API de calidad de aire."""


# Las celdas con un foco de calor VIVO cerca. `ST_DWithin` sobre `geography` y
# sin cast (CLAUDE.md).
SQL_CELDAS = """
SELECT DISTINCT c.id, c.lat, c.lon
  FROM celdas_clima c
  JOIN focos_calor f
    ON ST_DWithin(c.geom, f.geom, %(radio)s)
 WHERE c.vigente
   AND f.medido_en >= now() - make_interval(hours => %(horas)s)
 ORDER BY c.id
"""


def celdas_con_humo(cur, horas: int = 24, radio_m: int = RADIO_FOCO_M) -> list[dict]:
    cur.execute("SELECT to_regclass('public.focos_calor') AS t")
    if cur.fetchone()["t"] is None:
        return []
    cur.execute(SQL_CELDAS, {"radio": radio_m, "horas": horas})
    return [dict(f) for f in cur.fetchall()]


def _parametros(puntos: list[tuple[float, float]]) -> dict:
    return {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in puntos),
        "hourly": ",".join(VARIABLES),
        "forecast_days": DIAS_PRONOSTICO,
        "timezone": TZ_ART,
        "timeformat": "iso8601",
    }


def pedir(puntos: list[tuple[float, float]]) -> tuple[str, str]:
    parametros = _parametros(puntos)
    with cliente_http("calidad_aire") as cliente:
        respuesta = cliente.get(URL_BASE, params=parametros)
        respuesta.raise_for_status()
        return respuesta.text, str(respuesta.url)


@dataclass
class Lectura:
    lat: float
    lon: float
    celda_id: int | None
    medido_en: datetime
    valores: dict


@dataclass
class Parseo:
    lecturas: list[Lectura] = field(default_factory=list)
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


def _numero(v) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parsear(crudo: str, celdas: list[dict] | None = None) -> Parseo:
    """Respuesta -> lecturas horarias.

    `celdas` son las que se pidieron, EN ORDEN: la API devuelve el punto de la
    grilla del modelo y no el pedido, así que la correspondencia va por posición
    (mismo caso que las migraciones 126 y 128).
    """
    salida = Parseo()
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError) as exc:
        raise ErrorCalidadAire(f"la API no devolvió JSON: {exc}") from exc
    bloques = datos if isinstance(datos, list) else [datos]
    salida.puntos = len(bloques)

    if celdas is not None and len(celdas) != len(bloques):
        log.warning("calidad_aire: %d bloques para %d pedidos, se pierde la celda",
                    len(bloques), len(celdas))
        celdas = None

    for i, bloque in enumerate(bloques):
        lat, lon = bloque.get("latitude"), bloque.get("longitude")
        horario = bloque.get("hourly") or {}
        tiempos = [_momento(t) for t in (horario.get("time") or [])]
        if lat is None or lon is None or not tiempos:
            salida._contar("bloque_incompleto")
            continue
        celda_id = (celdas[i] or {}).get("id") if celdas else None
        for j, t in enumerate(tiempos):
            if t is None:
                salida._contar("hora_invalida")
                continue
            valores: dict = {}
            for variable, columna in COLUMNAS.items():
                serie = horario.get(variable) or []
                v = _numero(serie[j]) if j < len(serie) else None
                if v is None:
                    continue
                # Un negativo no es aire más limpio que el vacío, y un valor
                # absurdo es un centinela: ninguno de los dos entra.
                if v < 0 or (columna in ("pm10", "pm2_5", "polvo") and v > PM_MAX):
                    salida._contar(f"fuera_de_banda_{columna}")
                    continue
                valores[columna] = round(v, 2)
            if not valores:
                continue
            salida.lecturas.append(Lectura(
                lat=float(lat), lon=float(lon), celda_id=celda_id,
                medido_en=t, valores=valores,
            ))
    return salida


SQL_UPSERT = f"""
INSERT INTO calidad_aire (fuente, lat, lon, celda_id, medido_en, emitido_en,
                          pm10, pm2_5, polvo, aqi_europeo, aqi_eeuu, capturado_en)
VALUES (%(fuente)s, %(lat)s, %(lon)s, %(celda_id)s, %(medido_en)s, %(emitido_en)s,
        %(pm10)s, %(pm2_5)s, %(polvo)s, %(aqi_europeo)s, %(aqi_eeuu)s,
        {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, lat_r, lon_r, medido_en) DO UPDATE SET
    pm10        = EXCLUDED.pm10,
    pm2_5       = EXCLUDED.pm2_5,
    polvo       = EXCLUDED.polvo,
    aqi_europeo = EXCLUDED.aqi_europeo,
    aqi_eeuu    = EXCLUDED.aqi_eeuu,
    celda_id    = COALESCE(EXCLUDED.celda_id, calidad_aire.celda_id),
    emitido_en  = EXCLUDED.emitido_en,
    capturado_en = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


def escribir(cur, lecturas: list[Lectura], emitido_en: datetime) -> tuple[int, int]:
    escritas = nuevas = 0
    vistas: set[tuple] = set()
    for l in lecturas:
        clave = (FUENTE, round(l.lat, 4), round(l.lon, 4), l.medido_en)
        if clave in vistas:
            continue
        vistas.add(clave)
        cur.execute(SQL_UPSERT, {
            "fuente": FUENTE, "lat": l.lat, "lon": l.lon,
            "celda_id": l.celda_id, "medido_en": l.medido_en,
            "emitido_en": emitido_en,
            "pm10": l.valores.get("pm10"),
            "pm2_5": l.valores.get("pm2_5"),
            "polvo": l.valores.get("polvo"),
            "aqi_europeo": l.valores.get("aqi_europeo"),
            "aqi_eeuu": l.valores.get("aqi_eeuu"),
        })
        escritas += 1
        if cur.fetchone()["insertada"]:
            nuevas += 1
    return escritas, nuevas


def contenido_snapshot(crudo: str) -> str:
    """El crudo, sin lo volátil y con las claves ordenadas.

    DOS COSAS QUE NO SE HACEN, y las dos costaron un bug:

    * **No se cambia la FORMA.** El primer intento envolvía la respuesta en un
      `FeatureCollection` (el patrón de las fuentes WFS) y `parsear` recibía una
      estructura que no era la de la API: los 100 puntos se leían como un solo
      bloque sin coordenadas y no salía ni una lectura.
    * **No se REORDENAN los bloques.** La API los devuelve en el orden en que se
      pidieron, y ese orden es el único vínculo con las celdas que viajan en
      `metadatos.celdas` (mismo caso que las migraciones 126 y 128: la respuesta
      trae el punto de la grilla del modelo, no el pedido). Ordenar por
      coordenada daría un hash más estable y rompería la correspondencia.

    Lo único que se saca es `generationtime_ms`, que cambia en cada pedido
    aunque el dato sea idéntico.
    """
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError):
        return crudo
    bloques = datos if isinstance(datos, list) else [datos]
    limpios = [
        {k: v for k, v in b.items() if k != "generationtime_ms"} for b in bloques
    ]
    salida = limpios if isinstance(datos, list) else limpios[0]
    return json.dumps(salida, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class FuenteCalidadAire(FuenteBase):
    """Un documento por lote de celdas con humo cerca; sólo `calidad_aire`."""

    clave = "calidad_aire"
    requiere_mediciones = True
    itera_corredores = False

    def __init__(self) -> None:
        self.celdas = 0
        self.escritas = 0
        self.nuevas = 0
        self.sin_cuota = 0
        self.descartes: dict = {}

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("calidad_aire: la grilla es nacional, se ignora --corredor %s", corredor)
        with obtener_conexion() as con, con.cursor() as cur:
            celdas = celdas_con_humo(cur)
        self.celdas = len(celdas)
        if not celdas:
            self.balance_descarga = BalanceDescarga(previstos=0)
            # Un día sin incendios NO es un fallo: es la respuesta. Sin esto el
            # cortacircuito pausaría la fuente por buen tiempo.
            log.info("calidad_aire: ninguna celda con foco de calor a %d km, "
                     "no se pide nada", RADIO_FOCO_M // 1000)
            return

        lotes = [celdas[i:i + LOTE_PUNTOS] for i in range(0, len(celdas), LOTE_PUNTOS)]
        self.balance_descarga = BalanceDescarga(previstos=len(lotes))
        for n, lote in enumerate(lotes):
            arranque = time.monotonic()
            if not all(reservar_llamada_persistida(CLAVE_CUOTA) for _ in lote):
                self.balance_descarga.cuota_agotada = True
                self.sin_cuota += sum(map(len, lotes[n:]))
                log.warning("calidad_aire: cuota %s agotada en el lote %d", CLAVE_CUOTA, n)
                break
            with self.balance_descarga.solicitud():
                crudo, url = pedir([(c["lat"], c["lon"]) for c in lote])
            yield DocumentoCrudo(
                url=url,
                contenido_texto=contenido_snapshot(crudo),
                content_type="application/json",
                id_externo=(f"calidad-aire-{n}-"
                            f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H')}"),
                metadatos={"lote": n, "puntos": len(lote),
                           "celdas": [c["id"] for c in lote]},
            )
            piso = len(lote) * SEGUNDOS_POR_PUNTO
            resto = piso - (time.monotonic() - arranque)
            if resto > 0 and n < len(lotes) - 1:
                time.sleep(resto)

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un aerosol pronosticado no es un hecho vial: va a `calidad_aire`."""
        return []

    def filas(self, doc: DocumentoCrudo) -> list:
        if not doc.contenido_texto:
            return []
        ids = (doc.metadatos or {}).get("celdas") or []
        celdas = [{"id": i} for i in ids] if ids else None
        return parsear(doc.contenido_texto, celdas).lecturas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        if not doc.contenido_texto:
            return {"encontrados": 0, "nuevos": 0}
        ids = (doc.metadatos or {}).get("celdas") or []
        celdas = [{"id": i} for i in ids] if ids else None
        parseo = parsear(doc.contenido_texto, celdas)
        for k, v in parseo.descartes.items():
            self.descartes[k] = self.descartes.get(k, 0) + v
        if not parseo.lecturas:
            return {"encontrados": 0, "nuevos": 0}
        if cur is None:  # dry-run
            self._imprimir_dry_run(parseo)
            return {"encontrados": len(parseo.lecturas), "nuevos": 0}
        escritas, nuevas = escribir(cur, parseo.lecturas, doc.capturado_en or
                                    datetime.now(timezone.utc))
        self.escritas += escritas
        self.nuevas += nuevas
        return {"encontrados": escritas, "nuevos": nuevas}

    def nota(self) -> str | None:
        if not self.celdas:
            return (f"ninguna celda con foco de calor a {RADIO_FOCO_M // 1000} km: "
                    "no se pidió nada (no es un fallo)")
        partes = [f"celdas con humo cerca: {self.celdas}",
                  f"lecturas: {self.escritas}, {self.nuevas} nuevas"]
        if self.sin_cuota:
            partes.append(f"{self.sin_cuota} celdas SIN PEDIR por cuota agotada")
        if self.descartes:
            partes.append("descartadas: " + ", ".join(
                f"{k} {v}" for k, v in sorted(self.descartes.items())))
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info("calidad_aire: %d celdas, %d lecturas, %d nuevas, descartes=%s",
                 self.celdas, self.escritas, self.nuevas, self.descartes)

    @staticmethod
    def _imprimir_dry_run(parseo: Parseo) -> None:
        peores = sorted(parseo.lecturas,
                        key=lambda l: -(l.valores.get("pm2_5") or 0))[:8]
        print(f"\n[dry-run] calidad_aire puntos={parseo.puntos} "
              f"lecturas={len(parseo.lecturas)} descartes={parseo.descartes or '-'}")
        print(f"  {'lat':>9} {'lon':>9} {'hora':<17} {'pm2_5':>7} {'pm10':>7} "
              f"{'polvo':>7} {'aqi_eu':>7}")
        for l in peores:
            v = l.valores
            print(f"  {l.lat:>9.3f} {l.lon:>9.3f} {l.medido_en.strftime('%m-%d %H:%M'):<17} "
                  f"{v.get('pm2_5', '-'):>7} {v.get('pm10', '-'):>7} "
                  f"{v.get('polvo', '-'):>7} {v.get('aqi_europeo', '-'):>7}")


__all__ = [
    "CLAVE_CUOTA", "COLUMNAS", "ErrorCalidadAire", "FUENTE", "FuenteCalidadAire",
    "Lectura", "PM_MAX", "Parseo", "RADIO_FOCO_M", "URL_BASE", "VARIABLES",
    "celdas_con_humo", "contenido_snapshot", "escribir", "parsear", "pedir",
]
