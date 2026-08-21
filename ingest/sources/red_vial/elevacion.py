"""Altura de cada tramo, para que la nieve distinga el paso del valle.

    GET https://api.open-meteo.com/v1/elevation?latitude=..&longitude=..

EL PROBLEMA QUE RESUELVE
========================
`clima_nieve` llega al tramo por `tramo_celda_clima`, sobre una grilla de 0,35°
con radio de 30 km. En la cordillera esa celda cubre a la vez un paso a 3.500 m
y un camino de valle a 1.200 m, y hoy los dos reciben el mismo pronóstico.

De las 154 amenazas WATCH+ que el motor infiere SOLO de medición (2026-08-21),
47 son de nieve y son las únicas 11 que llegan a WARNING. O sea: éste es el
error que más pesa sobre lo único que el sistema produce y que no existe en
ninguna fuente.

QUÉ NO SE HACE
==============
Inventar un umbral de altura ("arriba de 2.000 m nieva"). Sería exactamente lo
que este proyecto no hace con umbrales.

QUÉ SE HACE
===========
Guardar la altura, para que después la corrección use el **gradiente térmico
vertical estándar** (6,5 °C/km, física de atmósfera, no un número nuestro) sobre
dos datos que la propia fuente publica: la `elevation` de su celda y la
`temperature_2m` que ya se ingiere.

    T_tramo ≈ T_celda − 6,5 × (elev_tramo − elev_celda) / 1000

Ningún número de esa cuenta lo elegimos nosotros. **Este módulo sólo carga la
altura**; usarla en el peso de nieve es un paso posterior y con su propia
evidencia escrita.

EL PUNTO MEDIO, Y LO QUE ESO NO DICE
====================================
Un tramo de 10 km en montaña no tiene UNA altura. Se guarda la del punto medio
(`ST_LineInterpolatePoint(..., 0.5)`), que alcanza para separar un paso de un
valle dentro de la misma celda de 30 km — que es para lo único que se usa — y
**no describe el perfil**. Un tramo que sube 800 m de punta a punta queda
representado por su mitad, y eso está escrito en el COMMENT de la columna.

POR QUÉ OPEN-METEO Y NO UN DEM
==============================
Un DEM propio (SRTM, GEBCO) es más preciso y no depende de nadie, pero trae
`postgis_raster`, un archivo de varios GB y una dependencia nueva — y el
proyecto pide preguntar antes de agregar dependencias. La Elevation API es
gratis, entra en la cuota `open_meteo` que ya se maneja, devuelve hasta 100
puntos por llamada y es una carga ESTÁTICA de una sola vez: 20.345 tramos son
~204 llamadas. Si algún día hace falta más precisión, `elevacion_origen`
distingue las dos cargas.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import httpx

from core.cuotas import reservar_llamada_persistida
from core.db import obtener_conexion

log = logging.getLogger(__name__)

CLAVE_CUOTA = "open_meteo"
URL_BASE = "https://api.open-meteo.com/v1/elevation"
ORIGEN = "open-meteo"

TIMEOUT_S = 60.0
REINTENTOS = 1

# Tope documentado de la API. No se sube "por las dudas": pedir 200 devuelve un
# error y perdería el lote entero.
LOTE_PUNTOS = 100

# Mismo ritmo que `clima`: el tope de 600/min es del proveedor.
TOPE_POR_MINUTO = 600
MARGEN_RITMO = 0.85
SEGUNDOS_POR_PUNTO = 60.0 / (TOPE_POR_MINUTO * MARGEN_RITMO)
ESPERA_429_S = 62.0

# Banda de plausibilidad, en metros. El Aconcagua son 6.961 m y ninguna ruta
# argentina pasa de ~5.000 (Abra del Acay, 4.972). El piso es negativo a
# propósito: hay rutas bajo el nivel del mar en el mundo y la Laguna del Carbón
# está a −105 m, aunque no tenga ruta encima. Un valor fuera de banda es un
# centinela o una coordenada rota, no una montaña.
ELEV_MIN_M = -200.0
ELEV_MAX_M = 7000.0


class ErrorElevacion(RuntimeError):
    """Error no recuperable de la API de elevación."""


class CuotaDiariaAgotada(RuntimeError):
    """La API no acepta más llamadas hoy. NO es un fallo: es una frontera.

    El plan gratuito de Open-Meteo tiene 10.000 llamadas por día y esta carga son
    ~225. Sola no lo agota; lo agota SUMADA a lo demás que se pidió ese día
    (medido el 2026-08-21: dos backfills de `pronostico_pasado` de 667 y 1.049
    coordenadas más las corridas de `clima` y `clima_ensemble` lo dejaron sin
    margen, y esta carga murió al 26 %).

    Se distingue de un error de verdad porque la respuesta es distinta: no hay
    nada que arreglar, hay que volver mañana. Y la carga es reanudable —commit
    por lote y `WHERE elevacion_m IS NULL`—, así que volver mañana cuesta
    exactamente lo que falta.
    """


# `ST_LineInterpolatePoint` sobre `geometry`: acá NO hay cruce contra otra tabla
# ni índice espacial en juego, es una operación sobre la propia fila, así que el
# cast no anula nada (la regla de CLAUDE.md es sobre los joins con ST_DWithin).
SQL_TRAMOS = """
SELECT id,
       ST_Y(ST_LineInterpolatePoint(geom::geometry, 0.5)) AS lat,
       ST_X(ST_LineInterpolatePoint(geom::geometry, 0.5)) AS lon
  FROM red_vial
 WHERE geom IS NOT NULL
   AND (%(recargar)s OR elevacion_m IS NULL)
 ORDER BY id
"""

SQL_ACTUALIZAR = """
UPDATE red_vial SET elevacion_m = v.elev, elevacion_origen = %(origen)s
  FROM unnest(%(ids)s::bigint[], %(elevs)s::numeric[]) AS v(id, elev)
 WHERE red_vial.id = v.id
"""

# Las celdas de clima: la altura que el MODELO le asigna a cada una. Es la otra
# mitad de la diferencia y por eso se carga en la misma pasada.
SQL_CELDAS = """
SELECT id, lat, lon FROM celdas_clima
 WHERE (%(recargar)s OR elevacion_m IS NULL)
 ORDER BY id
"""

SQL_ACTUALIZAR_CELDAS = """
UPDATE celdas_clima SET elevacion_m = v.elev
  FROM unnest(%(ids)s::bigint[], %(elevs)s::numeric[]) AS v(id, elev)
 WHERE celdas_clima.id = v.id
"""


def pedir_elevacion(puntos: list[tuple[float, float]]) -> list[float | None]:
    """Devuelve la elevación de cada punto, EN EL MISMO ORDEN que se pidió.

    El orden es el único vínculo: la API devuelve un array de números sin
    coordenadas, así que si alguna vez devolviera otra cantidad no se puede
    saber cuál falta. En ese caso se descarta el lote entero antes que asignarle
    a un tramo la altura de otro.
    """
    parametros = {
        "latitude": ",".join(f"{lat:.5f}" for lat, _ in puntos),
        "longitude": ",".join(f"{lon:.5f}" for _, lon in puntos),
    }
    ultimo: Exception | None = None
    for _ in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cli:
                r = cli.get(URL_BASE, params=parametros)
            if r.status_code == 429:
                # El 429 por MINUTO se despeja esperando; el DIARIO no. Esperar
                # 62 s por un tope que se resetea a medianoche es tirar tiempo, y
                # peor: hace que la carga muera con un mensaje de error cuando lo
                # que hay que hacer es volver mañana.
                if "daily" in r.text.lower() or "day" in r.text.lower():
                    raise CuotaDiariaAgotada(r.text[:200])
                log.warning("elevacion: 429 por minuto, se espera %.0f s", ESPERA_429_S)
                time.sleep(ESPERA_429_S)
                ultimo = ErrorElevacion(f"429: {r.text[:200]}")
                continue
            r.raise_for_status()
            datos = r.json()
            elevs = datos.get("elevation")
            if not isinstance(elevs, list) or len(elevs) != len(puntos):
                raise ErrorElevacion(
                    f"la API devolvió {len(elevs) if isinstance(elevs, list) else '?'} "
                    f"alturas para {len(puntos)} puntos: el orden es el único "
                    "vínculo, así que se descarta el lote entero"
                )
            return [None if v is None else float(v) for v in elevs]
        except CuotaDiariaAgotada:
            # NO entra al reintento: el tope diario no se despeja reintentando,
            # y atraparla acá era lo que hacía que la carga muriera con cara de
            # fallo en vez de decir "volvé mañana". Se propaga tal cual.
            raise
        except Exception as exc:  # noqa: BLE001
            ultimo = exc
    raise ErrorElevacion(f"elevación falló tras {REINTENTOS + 1} intentos: {ultimo}")


def elevacion_plausible(valor: float) -> bool:
    return ELEV_MIN_M <= valor <= ELEV_MAX_M


@dataclass
class Resultado:
    tramos: int = 0
    celdas: int = 0
    tramos_escritos: int = 0
    celdas_escritas: int = 0
    fuera_de_banda: int = 0
    sin_dato: int = 0
    sin_cuota: int = 0
    cuota_diaria_agotada: bool = False
    llamadas: int = 0
    muestra: list[dict] = field(default_factory=list)
    dry_run: bool = False


def _cargar_lote(cur, filas: list[dict], sql: str, res: Resultado) -> int:
    puntos = [(float(f["lat"]), float(f["lon"])) for f in filas]
    elevs = pedir_elevacion(puntos)
    res.llamadas += 1
    ids: list[int] = []
    valores: list[float] = []
    for fila, elev in zip(filas, elevs):
        if elev is None:
            res.sin_dato += 1
            continue
        if not elevacion_plausible(elev):
            res.fuera_de_banda += 1
            log.warning("elevacion: %s m fuera de banda (id %s), se descarta",
                        elev, fila["id"])
            continue
        ids.append(int(fila["id"]))
        valores.append(round(elev, 1))
    if not ids:
        return 0
    parametros = {"ids": ids, "elevs": valores}
    if "red_vial" in sql:
        parametros["origen"] = ORIGEN
    cur.execute(sql, parametros)
    return len(ids)


def cargar(
    *, recargar: bool = False, limite: int | None = None, dry_run: bool = False
) -> Resultado:
    """Carga la altura de los tramos sin ella y la de las celdas de clima."""
    res = Resultado(dry_run=dry_run)
    with obtener_conexion() as con, con.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '300s'")
        cur.execute(SQL_TRAMOS, {"recargar": recargar})
        tramos = [dict(f) for f in cur.fetchall()]
        cur.execute(SQL_CELDAS, {"recargar": recargar})
        celdas = [dict(f) for f in cur.fetchall()]

    if limite:
        tramos = tramos[:limite]
        celdas = celdas[:limite]
    res.tramos, res.celdas = len(tramos), len(celdas)
    if dry_run:
        return res

    for filas, sql, contador in (
        (tramos, SQL_ACTUALIZAR, "tramos_escritos"),
        (celdas, SQL_ACTUALIZAR_CELDAS, "celdas_escritas"),
    ):
        if res.cuota_diaria_agotada:
            break
        lotes = [filas[i:i + LOTE_PUNTOS] for i in range(0, len(filas), LOTE_PUNTOS)]
        with obtener_conexion() as con, con.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '300s'")
            for n, lote in enumerate(lotes):
                arranque = time.monotonic()
                if not all(reservar_llamada_persistida(CLAVE_CUOTA) for _ in lote):
                    res.sin_cuota += len(lote)
                    log.warning("elevacion: cuota %s agotada en el lote %d",
                                CLAVE_CUOTA, n)
                    break
                try:
                    escritas = _cargar_lote(cur, lote, sql, res)
                except CuotaDiariaAgotada:
                    res.cuota_diaria_agotada = True
                    log.warning("elevacion: cuota DIARIA agotada, se corta y se "
                                "retoma mañana desde donde quedó")
                    break
                setattr(res, contador, getattr(res, contador) + escritas)
                # Commit por lote: una carga larga que se corta no pierde lo que
                # ya bajó, y `elevacion_m IS NULL` retoma sola desde ahí.
                con.commit()
                piso = len(lote) * SEGUNDOS_POR_PUNTO
                resto = piso - (time.monotonic() - arranque)
                if resto > 0 and n < len(lotes) - 1:
                    time.sleep(resto)

    with obtener_conexion() as con, con.cursor() as cur:
        # Sanity check con puntos conocidos: si el orden se corriera, esto es lo
        # que lo delata. Cristo Redentor ~3.200 m, Rosario ~25 m.
        cur.execute("""
            SELECT ruta, km_desde, elevacion_m
              FROM red_vial
             WHERE elevacion_m IS NOT NULL
             ORDER BY elevacion_m DESC NULLS LAST
             LIMIT 3
        """)
        res.muestra = [dict(f) for f in cur.fetchall()]
    return res


__all__ = [
    "CLAVE_CUOTA", "CuotaDiariaAgotada", "ELEV_MAX_M", "ELEV_MIN_M",
    "ErrorElevacion", "LOTE_PUNTOS",
    "ORIGEN", "Resultado", "URL_BASE", "cargar", "elevacion_plausible",
    "pedir_elevacion",
]
