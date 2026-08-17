"""Itinerarios: secuencias ordenadas de tramos de `red_vial` (migracion 081).

Que problema resuelve: el observatorio infiere riesgo por TRAMO (ver
`core.probabilidad`) y no tenia ninguna entidad que represente una ruta en el
sentido en que la pediria un cliente ("salgo de Rosario a Cordoba por la
RN9"). `corredores` son 3 filas fijas pensadas como ETIQUETA de monitoreo, no
como itinerario: no tienen orden ni km acumulado.

Decisiones de diseno documentadas:

  - Un itinerario se define por una lista de (ruta, km_desde, km_hasta) -- NO
    por origen/destino con ruteo. No hay grafo de calles cargado y armar uno
    no esta en el alcance (CLAUDE.md: "no dejar preparado" GPS/TMS). Quien
    arma el itinerario dice por que rutas pasa; este modulo solo lo resuelve
    a tramos concretos de `red_vial`, en orden.

  - El orden de `km_desde`/`km_hasta` de cada leg NO tiene que ser ascendente:
    ES el sentido de recorrido. Medido: la RN33 se recorre de Rosario (km
    790) a Bahia Blanca (km 0) -- la progresiva BAJA en el sentido del viaje
    -- asi que `LegDefinicion('RN33', 790, 0)` es tan valido como uno
    ascendente. `red_vial.km_desde/km_hasta` en si nunca cambian de sentido
    (CHECK km_hasta > km_desde): lo que se invierte es el ORDEN en que se
    recorren esos tramos dentro de este itinerario (`sentido` en
    `itinerario_tramo`), no la tabla.

  - TRAMOS PROVINCIALES: SI pueden entrar en un itinerario, declarando que
    ese "km" no es progresiva oficial. Ya esta medido (CLAUDE.md,
    db/migrations/024_red_vial.sql) que tratar el km provincial como
    progresiva tiene un error mediano de 311 km. `TramoResuelto.km_oficial`
    sale de `red_vial.km_oficial` sin tocarlo, tramo por tramo: el consumidor
    no puede perderlo de vista aunque quisiera.

  - AMBIGUEDAD DE RUTA PROVINCIAL: la red provincial repite nombres entre
    provincias -- medido contra la base real: "RP2" tiene 17 organismos de
    origen distintos, los 17 arrancando en su propio km 0 (`red_vial.origen`
    empieza con `rutas_ra:<organismo>`). Resolver un leg `('RP2', 0, 10)` sin
    mas dato mezclaria hasta 17 rutas homonimas -- exactamente el error de
    311 km del parrafo anterior, pero por mezclar provincias en vez de leer
    el km como progresiva. Por eso `LegDefinicion` acepta un `provincia`
    opcional que filtra `red_vial.provincia`; si falta y el leg matchea mas
    de un origen, `resolver_definicion` levanta `AmbiguedadRuta` en vez de
    adivinar (CLAUDE.md: nunca inferir). La red nacional no tiene este
    problema (medido: ningun nombre de ruta aparece en las dos redes a la
    vez), asi que `provincia` se ignora ahi.

  - CONTINUIDAD: se REPORTA, no se arregla en silencio. Dos tramos
    consecutivos "se tocan" si sus geometrias distan menos de
    `TOLERANCIA_CONTINUIDAD_M` -- ver la constante para la medicion que fija
    ese numero. Un hueco no invalida el itinerario: se guarda `hueco_antes` y,
    si se pudo medir, `distancia_hueco_m` + `motivo_hueco`.

Uso tipico::

    tramos = resolver_definicion(cur, [LegDefinicion("RN9", 240, 730)])
    itinerario_id = guardar_itinerario(cur, "Rosario - Cordoba", "spelella",
                                        [LegDefinicion("RN9", 240, 730)])
    tramos_de_itinerario(cur, itinerario_id)  # el contrato con el motor
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from core.geo import normalizar_ruta

log = logging.getLogger(__name__)


class AmbiguedadRuta(ValueError):
    """Un leg matchea mas de un origen de red provincial y no se desambiguo.

    No es un error de programacion: es la senal de que hace falta el dato
    `provincia` para no mezclar rutas homonimas de provincias distintas
    (CLAUDE.md: nunca inferir).
    """


# Distancia (metros) por debajo de la cual dos tramos consecutivos se
# consideran "tocados". Medido contra la base real: los tramos ADYACENTES de
# una MISMA ruta comparten el vertice EXACTO -- distancia 0,0 m, porque se
# cortan de la misma polilinea (mojones de DNV para la red nacional,
# `core.geo.partir_linea_por_km` para la provincial) -- asi que este margen
# solo absorbe ruido de punto flotante, nunca un empalme "aproximado". Prueba
# de que el margen esta bien puesto en 5 m y no mas ancho: el cruce RN33/RN35
# en Bahia Blanca (corredor c2, sembrado en `SEEDS_CORREDORES`), las dos
# digitalizadas por separado pero describiendo el mismo nudo vial, queda a
# 183,6 m -- si la tolerancia fuera de, digamos, 200 m se tragaria esa
# discrepancia y el itinerario reportaria "continuo" algo que la cartografia
# no confirma.
TOLERANCIA_CONTINUIDAD_M = 5.0


@dataclass(frozen=True)
class LegDefinicion:
    """Un tramo de la definicion de un itinerario: ruta + rango de km.

    El orden de `km_desde`/`km_hasta` es el sentido de recorrido (ver el
    docstring del modulo), no importa cual de los dos es numericamente mayor.
    """

    ruta: str
    km_desde: float
    km_hasta: float
    # Desambigua rutas provinciales homonimas (ver `AmbiguedadRuta`).
    # Ignorado en la red nacional, donde el nombre de ruta ya es unico.
    provincia: str | None = None


@dataclass(frozen=True)
class TramoResuelto:
    """Un tramo de `red_vial` ya ubicado dentro de un itinerario, en orden."""

    tramo_id: int
    ruta: str
    km_desde: float
    km_hasta: float
    km_oficial: bool
    sentido: str  # 'creciente' | 'decreciente'
    offset_desde_km: float
    offset_hasta_km: float
    hueco_antes: bool
    distancia_hueco_m: float | None
    motivo_hueco: str | None


def _tramos_del_leg(cur, leg: LegDefinicion) -> tuple[list, bool]:
    """Filas de `red_vial` que resuelven un leg, ya en el orden de recorrido.

    Devuelve `(filas, creciente)`. `filas` viene vacia -- no un error -- si
    el rango no matchea nada: no se inventan tramos (CLAUDE.md). Levanta
    `AmbiguedadRuta` si el leg matchea mas de un organismo de origen de red
    provincial sin que `leg.provincia` alcance para desambiguar.
    """
    ruta = normalizar_ruta(leg.ruta)
    if not ruta:
        return [], True

    creciente = leg.km_desde <= leg.km_hasta
    lo, hi = sorted((leg.km_desde, leg.km_hasta))
    orden_sql = "ASC" if creciente else "DESC"

    # La ambiguedad solo existe en la red provincial: en la nacional (`origen
    # = 'mojones_km'`) el nombre de ruta ya es unico (medido, ver el
    # docstring del modulo), asi que este chequeo extra no le cuesta nada a
    # ese caso -- simplemente no encuentra mas de un origen.
    cur.execute(
        """
        SELECT DISTINCT origen, provincia
          FROM red_vial
         WHERE ruta = %s AND km_hasta > %s AND km_desde < %s AND NOT km_oficial
        """,
        (ruta, lo, hi),
    )
    origenes = cur.fetchall()
    if len(origenes) > 1 and leg.provincia is None:
        detalle = ", ".join(
            sorted(o["provincia"] or o["origen"] for o in origenes)
        )
        raise AmbiguedadRuta(
            f"{leg.ruta} km {leg.km_desde}-{leg.km_hasta} matchea {len(origenes)} "
            f"rutas provinciales homonimas ({detalle}): falta `provincia` en el "
            "leg para desambiguar, y no se adivina cual (CLAUDE.md)."
        )

    filtro_provincia = ""
    params: tuple = (ruta, lo, hi)
    if leg.provincia is not None:
        filtro_provincia = "AND provincia = %s"
        params = (ruta, lo, hi, leg.provincia)

    cur.execute(
        f"""
        SELECT id, ruta, km_desde::float8 AS km_desde, km_hasta::float8 AS km_hasta,
               km_oficial, (geom IS NOT NULL) AS tiene_geom
          FROM red_vial
         WHERE ruta = %s AND km_hasta > %s AND km_desde < %s {filtro_provincia}
         ORDER BY km_desde {orden_sql}
        """,
        params,
    )
    return cur.fetchall(), creciente


def _distancia_entre_tramos(cur, tramo_id_a: int, tramo_id_b: int) -> float | None:
    """Distancia geografica en metros entre dos tramos, o None sin geometria."""
    cur.execute(
        """
        SELECT ST_Distance(a.geom, b.geom) AS distancia_m
          FROM red_vial a, red_vial b
         WHERE a.id = %s AND b.id = %s
        """,
        (tramo_id_a, tramo_id_b),
    )
    fila = cur.fetchone()
    valor = fila["distancia_m"] if fila else None
    return float(valor) if valor is not None else None


def resolver_definicion(cur, legs: Sequence[LegDefinicion]) -> list[TramoResuelto]:
    """Resuelve una definicion de itinerario a tramos de `red_vial`, en orden.

    Logica pura de orquestacion sobre consultas a la base (necesita `cur`
    para leer `red_vial` y medir distancias con PostGIS; no escribe nada).

    No inventa tramos: un leg cuyo rango de km no matchea ninguna fila de
    `red_vial` simplemente no aporta nada al resultado (se loguea un
    warning). Levanta `AmbiguedadRuta` si algun leg provincial matchea mas de
    un organismo de origen sin `provincia` para desambiguar.
    """
    resueltos: list[TramoResuelto] = []
    offset = 0.0
    tramo_anterior_id: int | None = None
    tramo_anterior_tiene_geom = False

    for leg in legs:
        filas, creciente = _tramos_del_leg(cur, leg)
        if not filas:
            log.warning(
                "itinerario: %s km %s-%s no matchea ningun tramo de red_vial",
                leg.ruta, leg.km_desde, leg.km_hasta,
            )
            continue

        for fila in filas:
            largo = float(fila["km_hasta"]) - float(fila["km_desde"])
            hueco_antes = False
            distancia_m: float | None = None
            motivo: str | None = None

            if tramo_anterior_id is not None:
                if not fila["tiene_geom"] or not tramo_anterior_tiene_geom:
                    hueco_antes = True
                    motivo = "sin_geometria"
                else:
                    distancia_m = _distancia_entre_tramos(cur, tramo_anterior_id, fila["id"])
                    if distancia_m is None:
                        hueco_antes = True
                        motivo = "sin_geometria"
                    elif distancia_m > TOLERANCIA_CONTINUIDAD_M:
                        hueco_antes = True
                        motivo = f"distancia {distancia_m:.1f} m"

            resueltos.append(
                TramoResuelto(
                    tramo_id=fila["id"],
                    ruta=fila["ruta"],
                    km_desde=float(fila["km_desde"]),
                    km_hasta=float(fila["km_hasta"]),
                    km_oficial=bool(fila["km_oficial"]),
                    sentido="creciente" if creciente else "decreciente",
                    offset_desde_km=offset,
                    offset_hasta_km=offset + largo,
                    hueco_antes=hueco_antes,
                    distancia_hueco_m=distancia_m if hueco_antes else None,
                    motivo_hueco=motivo,
                )
            )
            offset += largo
            tramo_anterior_id = fila["id"]
            tramo_anterior_tiene_geom = bool(fila["tiene_geom"])

    return resueltos


def guardar_itinerario(
    cur,
    nombre: str,
    definido_por: str,
    legs: Sequence[LegDefinicion],
    *,
    corredor_id: str | None = None,
    reemplazar: bool = False,
) -> int:
    """Resuelve `legs` y los persiste como un itinerario. Devuelve el id.

    Si ya existe un itinerario con `nombre`: con `reemplazar=False` (default)
    levanta `ValueError` -- `nombre` es la clave humana del itinerario y
    pisarlo en silencio perderia el rastro de que se estaba reconstruyendo.
    Con `reemplazar=True` reconstruye sus tramos manteniendo el mismo id (lo
    usa `sembrar_corredores` para que la siembra sea idempotente).
    """
    tramos = resolver_definicion(cur, legs)

    cur.execute("SELECT id FROM itinerarios WHERE nombre = %s", (nombre,))
    existente = cur.fetchone()
    if existente and not reemplazar:
        raise ValueError(
            f"ya existe un itinerario llamado {nombre!r} (id {existente['id']}); "
            "pasa reemplazar=True si la intencion es reconstruirlo"
        )

    if existente:
        itinerario_id = existente["id"]
        cur.execute(
            "UPDATE itinerarios SET corredor_id = %s, definido_por = %s WHERE id = %s",
            (corredor_id, definido_por, itinerario_id),
        )
        cur.execute("DELETE FROM itinerario_tramo WHERE itinerario_id = %s", (itinerario_id,))
    else:
        cur.execute(
            "INSERT INTO itinerarios (nombre, corredor_id, definido_por) "
            "VALUES (%s, %s, %s) RETURNING id",
            (nombre, corredor_id, definido_por),
        )
        itinerario_id = cur.fetchone()["id"]

    for orden, t in enumerate(tramos):
        cur.execute(
            """
            INSERT INTO itinerario_tramo
                (itinerario_id, orden, tramo_id, sentido, offset_desde_km,
                 offset_hasta_km, hueco_antes, distancia_hueco_m, motivo_hueco)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                itinerario_id, orden, t.tramo_id, t.sentido, t.offset_desde_km,
                t.offset_hasta_km, t.hueco_antes, t.distancia_hueco_m, t.motivo_hueco,
            ),
        )

    return itinerario_id


def tramos_de_itinerario(cur, itinerario_id: int) -> list[dict]:
    """El contrato con el motor de probabilidad: tramos en orden + metadatos.

    Devuelve una fila por tramo, ordenada por `orden`, con:

      * `tramo_id`                            -- id de `red_vial`. La lista
        `[f["tramo_id"] for f in tramos_de_itinerario(cur, id)]` ES el
        `tramos: list[int]` que espera el cruce itinerario x ventana temporal.
      * `offset_desde_km` / `offset_hasta_km` -- km acumulados desde el origen.
      * `km_oficial`                          -- si la progresiva del tramo es
        oficial (red nacional) o un desplazamiento sobre la traza (red
        provincial, ver el docstring del modulo). Se lee en vivo de
        `red_vial` via JOIN, no de una copia: no puede desincronizarse.
      * `hueco_antes` / `distancia_hueco_m` / `motivo_hueco` -- si este tramo
        no toca geometricamente al anterior de la lista, y por que.

    No inventa otro formato (es el contrato fijado con el resto del sistema).
    """
    cur.execute(
        """
        SELECT it.orden, it.tramo_id, r.ruta,
               it.offset_desde_km::float8 AS offset_desde_km,
               it.offset_hasta_km::float8 AS offset_hasta_km,
               r.km_oficial, it.sentido, it.hueco_antes,
               it.distancia_hueco_m, it.motivo_hueco
          FROM itinerario_tramo it
          JOIN red_vial r ON r.id = it.tramo_id
         WHERE it.itinerario_id = %s
         ORDER BY it.orden
        """,
        (itinerario_id,),
    )
    return [dict(f) for f in cur.fetchall()]


# ---------------------------------------------------------------------------
# Siembra de los 3 corredores existentes (ver ingest/config/corredores.yaml)
# ---------------------------------------------------------------------------
# Los km de cada leg salen de MEDIR los tramos de `red_vial` cuya geometria
# cae dentro del bbox de cada corredor (`corredores.bboxes`, `ST_Intersects`
# contra `ST_MakeEnvelope`), no de inventar una progresiva. El sentido
# (creciente/decreciente) sale de comparar las coordenadas de las puntas
# contra el recorrido que describe `corredores.yaml`. Huecos medidos
# corriendo `sembrar_corredores` contra la base real (2026-08-17):
#
#   * c1 (RN9 Rosario-Cordoba): un solo leg, km 240 a 730 -- 49 tramos, 30
#     huecos. Sorpresa medida (no la esperaba al disenar esto): la inmensa
#     mayoria NO son huecos de red sino huecos DENTRO de una misma ruta
#     nacional con progresiva oficial -- `mojones_km` cubre solo 1.387 de los
#     ~1.980 km de la RN9, y donde el mojon mas cercano a un lado y al otro
#     de un borde de tramo queda lejos, los dos tramos que "deberian" tocarse
#     (comparten el numero de km) en los hechos NO comparten vertice: saltos
#     de cientos a ~9.300 m. Es decir: `km_oficial = true` garantiza que la
#     PROGRESIVA es real, no que la GEOMETRIA de tramos consecutivos se toque
#     -- son dos afirmaciones distintas, y antes de esta entidad nadie las
#     habia comparado tramo contra tramo (red_vial se consulta suelto, no en
#     secuencia). Dos de los 30 son el caso ya documentado (tramo sin
#     geometria por falta de mojones, km 690-700, mismo patron que la RN3
#     677-696 de `core.geo`); los otros 28 son este hallazgo nuevo.
#   * c2 (RN33/RN35 Rosario-Bahia Blanca): DOS legs, no uno -- 107 tramos
#     (79 + 28), 9 huecos. RN33 se recorre de Rosario (km 790) a Bahia Blanca
#     (km 0): decreciente. RN35 continua de Bahia Blanca (km 0) hacia Gral.
#     Acha (km 280): creciente -- la orientacion que MINIMIZA el salto en el
#     empalme frente a la alternativa (280 km), no una eleccion arbitraria.
#     De los 9 huecos, 1 es justamente esa union: los dos km-0 de RN33 y RN35
#     comparten el nudo de Bahia Blanca pero, digitalizados por separado,
#     quedan a 183,6 m entre si -- mas que `TOLERANCIA_CONTINUIDAD_M`, asi que
#     se reporta como hueco en vez de asumir un empalme que la cartografia no
#     confirma. Los otros 8 son el mismo patron de mojones dispersos que c1.
#   * c3 (Accesos AMBA): CUATRO legs, uno por acceso (RN9, RN8, RN7, RN3),
#     todos crecientes -- medido, el km de las cuatro rutas sube alejandose
#     de CABA -- 36 tramos, 4 huecos. Tres son las uniones ENTRE accesos:
#     medido, quedan entre 66 y 87 km de distancia (los cuatro son accesos
#     RADIALES independientes, no un camino unico, y encadenarlos en un solo
#     itinerario para sembrar el corredor asi lo expone). El cuarto es un
#     salto de ~3,9 km dentro de la RN3 -- el mismo patron de c1 y c2.
#     "Accesos AMBA" es una etiqueta que agrupa 4 rutas para monitoreo, no un
#     itinerario real (CLAUDE.md: los corredores existen como etiqueta, no
#     como limite), y la medicion lo confirma sin que haga falta declararlo
#     a mano.
SEEDS_CORREDORES: dict[str, tuple[str, list[LegDefinicion]]] = {
    "c1": (
        "Corredor 1: Rosario - Cordoba (RN9)",
        [LegDefinicion("RN9", 240, 730)],
    ),
    "c2": (
        "Corredor 2: Rosario - Bahia Blanca (RN33/RN35)",
        [
            LegDefinicion("RN33", 790, 0),
            LegDefinicion("RN35", 0, 280),
        ],
    ),
    "c3": (
        "Corredor 3: Accesos AMBA (RN9/RN8/RN7/RN3)",
        [
            LegDefinicion("RN9", 10, 120),
            LegDefinicion("RN8", 30, 120),
            LegDefinicion("RN7", 10, 110),
            LegDefinicion("RN3", 10, 70),
        ],
    ),
}


def sembrar_corredores(cur) -> list[dict]:
    """Crea/reconstruye un itinerario por cada corredor de `SEEDS_CORREDORES`.

    Idempotente: si el itinerario ya existe lo reconstruye (`reemplazar=True`)
    en vez de duplicarlo. Devuelve, por corredor, cuantos tramos resolvio y
    cuantos huecos declaro -- la primera medicion de si la entidad sirve.
    """
    resultado = []
    for corredor_id, (nombre, legs) in SEEDS_CORREDORES.items():
        itinerario_id = guardar_itinerario(
            cur,
            nombre,
            definido_por="seed:sembrar_corredores",
            legs=legs,
            corredor_id=corredor_id,
            reemplazar=True,
        )
        tramos = tramos_de_itinerario(cur, itinerario_id)
        resultado.append(
            {
                "corredor_id": corredor_id,
                "itinerario_id": itinerario_id,
                "nombre": nombre,
                "tramos": len(tramos),
                "huecos": sum(1 for t in tramos if t["hueco_antes"]),
            }
        )
    return resultado
