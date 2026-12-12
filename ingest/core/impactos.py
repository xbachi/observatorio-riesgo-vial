"""Catalogo historico magnitud -> consecuencia (tabla `impactos`).

QUE PROBLEMA RESUELVE
=====================
La OMM (WMO-No. 1150) identifica como cuello de botella universal del pronostico
basado en impacto la falta de un catalogo que vincule la MAGNITUD del fenomeno
con la CONSECUENCIA observada. Sin eso los umbrales no se calibran y todo queda
en percentil climatologico, que no dice si el camion pasa. El SMN construyo uno
asi, pero SOLO para la Patagonia (Anaya et al., 2020): por eso los umbrales
patagonicos son los unicos calibrados contra impacto real y el resto del pais es
climatologia. Este modulo intenta llenar ese hueco para las rutas.

EL DISEÑO CLAVE: ES DERIVADO, NO CARGADO A MANO
===============================================
Nadie va a cargar un catalogo a mano todos los dias; los catalogos que se cargan
a mano se abandonan en tres semanas. Aca el catalogo se DERIVA: por cada hecho
de calzada que se cierra (`events.estado = 'vencido'`) se busca el tramo, la
ventana, y la magnitud que hubo de cada fenomeno medido sobre ese tramo en esa
ventana. El humano solo FIRMA, que es media hora por dia y no una jornada.

Ese join ya es posible por dos cosas que pasaron antes:
  * la migracion 025 garantiza que las observaciones de `weather_samples` no se
    borran nunca (conviven pronostico y observacion de la misma hora, y se toma
    siempre la emision mas reciente: para una ventana pasada esa es la observada);
  * la grilla de clima (migracion 040 + `tramo_celda_clima`) llevo la cobertura
    meteorologica del 8,5 % al 97,5 % de los tramos.

LA MITAD NEGATIVA (`registrar_no_impactos`, ya implementada)
============================================================
El cuello de botella real no es "no sabemos cuando se corto la ruta", es **"no
sabemos a que magnitud NO paso nada"**. Un catalogo con solo la mitad positiva
son anecdotas de eventos extremos y no calibra ningun umbral: para saber que
80 km/h cortan hacen falta las filas de los 60 que no cortaron. Por eso
`consecuencia` incluye `sin_impacto` desde el dia uno y `hecho_id` es nullable.

Esa mitad se escribe cuando se cruza un umbral OFICIAL del SMN (migracion 041 +
`sources/smn/umbrales.py`) y ninguna fuente vial reporto nada. La condicion que
la hace valida —y la que se agrego para esto— es la OBSERVABILIDAD: hay que
probar que habia quien mirara. Sin eso, un tramo que nadie vigila produciria una
fila diciendo "con 80 mm no pasa nada" cuando lo que pasa es que no nos
enteramos, que es el peor error posible en esta tabla. Ver `tramo_vigilancia`
(migracion 057) y `config/no_impactos.yaml`.

HONESTIDAD SOBRE EL HORIZONTE
=============================
Con dias de historia este modulo produce pocas filas y ninguna conclusion. Es el
resultado esperado y no un bug: el valor de la tabla es acumulativo y seis meses
de catalogo no se compran despues. Se arranca ahora porque no se puede arrancar
retroactivamente.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml

from core.probabilidad import reglas_por_defecto
from sources.smn import umbrales as umbrales_smn

log = logging.getLogger(__name__)

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_NO_IMPACTOS = DIR_CONFIG / "no_impactos.yaml"


# ---------------------------------------------------------------------------
# Catalogos
# ---------------------------------------------------------------------------

# Fenomenos que hoy se pueden medir: columna de `weather_samples`, como se
# agrega dentro de la ventana, y unidad.
#
# La agregacion NO es uniforme y no puede serlo: la lluvia que importa es la
# ACUMULADA (30 mm en seis horas no es lo mismo que 30 mm en una, pero el
# maximo horario esconde el total que satura el suelo), la rafaga y la nieve son
# el MAXIMO (el pico es el que vuelca el camion), y la visibilidad y la
# temperatura son el MINIMO (lo peor de la ventana es lo que corta).
FENOMENOS: dict[str, tuple[str, str, str]] = {
    #  nombre            columna              agregacion  unidad
    "lluvia": ("precipitacion_mm", "sum", "mm"),
    "rafaga": ("rafaga_kmh", "max", "km/h"),
    "nieve": ("nieve_cm", "max", "cm"),
    "visibilidad": ("visibilidad_m", "min", "m"),
    "temperatura_min": ("temperatura_c", "min", "C"),
}

# Marcador explicito de "no habia NINGUNA medicion sobre este tramo en esta
# ventana". No es un fenomeno. Se guarda igual para que el hueco de cobertura
# sea contable en vez de invisible: un hecho que no se puede explicar porque no
# hay dato tiene que verse distinto de un hecho que ocurrio con buen tiempo.
SIN_MEDICION = "sin_medicion"

# Consecuencia derivada del `tipo` del evento. Es un mapeo sobre el enum
# `tipo_evento` de Postgres y vive al lado del codigo (y no en un YAML) porque
# tiene que romperse ruidosamente el dia que alguien agregue un tipo nuevo: un
# tipo sin mapear NO entra al catalogo y el job lo reporta.
#
# Los dos `None` son deliberados y no huecos:
#   * `conflicto_anunciado` es un ANUNCIO, no un hecho consumado. Meterlo seria
#     catalogar como consecuencia algo que quiza nunca paso.
#   * `otro` significa literalmente "no sabemos que fue". Asignarle una
#     consecuencia seria inventarla.
CONSECUENCIA_POR_TIPO: dict[str, str | None] = {
    "corte_total": "corte_total",
    "frontera_cerrada": "corte_total",
    "corte_parcial": "corte_parcial",
    "restriccion_vehicular": "restriccion",
    "frontera_demora": "restriccion",
    "obra": "restriccion",
    "manifestacion_en_curso": "restriccion",
    "agua_sobre_calzada": "precaucion",
    "lluvia": None,
    "tormenta": None,
    "crecida": None,
    "nieve_hielo": "precaucion",
    "viento_fuerte": "precaucion",
    "visibilidad_reducida": "precaucion",
    "accidente": "precaucion",
    "conflicto_anunciado": None,
    "otro": None,
}

CONSECUENCIAS = (
    "sin_impacto",
    "precaucion",
    "restriccion",
    "corte_parcial",
    "corte_total",
)


def consecuencia_de_tipo(tipo: str | None) -> str | None:
    """Consecuencia sobre la calzada que implica un `tipo_evento`.

    `None` = ese tipo no describe una consecuencia observada y no entra al
    catalogo. Ojo: esto NO es verdad de campo, es una traduccion mecanica de lo
    que dijo la fuente. Por eso la fila nace con `origen = 'automatico'` y solo
    vale de verdad cuando un humano la firma.
    """
    if tipo is None:
        return None
    return CONSECUENCIA_POR_TIPO.get(tipo)


# ---------------------------------------------------------------------------
# Funciones puras
# ---------------------------------------------------------------------------


def ventana_de_hecho(evento: dict) -> tuple[datetime, datetime]:
    """Ventana `[desde, hasta]` de un hecho ya cerrado.

    Se prefiere SIEMPRE lo que informo la fuente (`ocurrido_desde` /
    `ocurrido_hasta`) y recien despues lo que sabemos nosotros
    (`primera_vez_visto` / `ultima_actualizacion`, o sea "desde que lo vimos
    hasta que lo cerramos"). Nunca se infiere un horario: si la fuente no lo
    dijo, la ventana es la de nuestra observacion y eso queda anotado en
    `detalle.ventana_origen`.
    """
    desde = evento.get("ocurrido_desde") or evento.get("primera_vez_visto")
    hasta = evento.get("ocurrido_hasta") or evento.get("ultima_actualizacion")
    if desde is None:
        desde = hasta
    if hasta is None or hasta < desde:
        hasta = desde
    return desde, hasta


def origen_de_ventana(evento: dict) -> str:
    """`fuente` si la ventana la informo la fuente, `observada` si es la nuestra."""
    if evento.get("ocurrido_desde") is not None and evento.get("ocurrido_hasta") is not None:
        return "fuente"
    if evento.get("ocurrido_desde") is not None or evento.get("ocurrido_hasta") is not None:
        return "mixta"
    return "observada"


# Tope de la ventana de medicion, en horas desde el inicio del hecho.
#
# NO es una constante de gusto: sin tope, una obra de tres meses acumula la
# lluvia de tres meses y produce una "magnitud" de 400 mm que no describe nada
# mas que la DURACION del evento. Calibrar contra eso daria la conclusion
# perfectamente circular de que los eventos largos ocurren con mucha lluvia.
# La magnitud que puede explicar una consecuencia es la de su INICIO.
MAX_HORAS_MEDICION = 24


def ventana_de_medicion(desde: datetime, hasta: datetime) -> tuple[datetime, datetime]:
    """Ventana redondeada a horas enteras (y topeada) para consultar el clima.

    Dos correcciones sobre la ventana cruda del hecho:

    1. REDONDEO. `weather_samples` es HORARIO: un hecho de 17:55 a 18:55 no
       contiene ninguna marca horaria exacta y consultado tal cual devolveria
       cero muestras, o sea un `sin_medicion` falso. Se baja `desde` a la hora
       en punto y se sube `hasta` a la siguiente, con un minimo de una hora. El
       precio (hasta una hora de mas) queda anotado en `detalle`: una lluvia
       levemente sobrestimada sigue siendo calibrable, un `sin_medicion`
       inventado no.

    2. TOPE. Se miden como maximo `MAX_HORAS_MEDICION` desde el inicio. Sin
       esto la magnitud de un hecho largo mide su duracion y no su intensidad
       (ver el comentario de la constante). Tambien queda anotado en `detalle`.
    """
    piso = desde.replace(minute=0, second=0, microsecond=0)
    techo = hasta.replace(minute=0, second=0, microsecond=0)
    if techo <= hasta:
        techo = techo + timedelta(hours=1)
    if techo <= piso:
        techo = piso + timedelta(hours=1)
    tope = piso + timedelta(hours=MAX_HORAS_MEDICION)
    return piso, min(techo, tope)


# ---------------------------------------------------------------------------
# Lectura de magnitudes
# ---------------------------------------------------------------------------


def _radio_weather_m(cfg: dict | None = None) -> int:
    cfg = cfg if cfg is not None else reglas_por_defecto()
    return int(cfg.get("matching", {}).get("radio_weather_m", 30000))


def _radio_geom_m(cfg: dict | None = None) -> int:
    cfg = cfg if cfg is not None else reglas_por_defecto()
    return int(cfg.get("matching", {}).get("radio_geom_m", 2000))


def magnitudes_en_ventana(
    cur,
    tramo_id: int,
    desde: datetime,
    hasta: datetime,
    cfg: dict | None = None,
) -> dict[str, dict]:
    """Magnitud de CADA fenomeno sobre un tramo en una ventana, en una consulta.

    Devuelve `{fenomeno: {magnitud, unidad, fuente, agregacion, celda,
    distancia_km, muestras, ventana_medicion}}`. Vacio = no habia ninguna
    medicion (ni celda cerca, ni muestras en la ventana).

    Dos decisiones cableadas, las mismas que usa el motor de probabilidad:
      * `DISTINCT ON (medido_en) ... ORDER BY es_reanalisis, emitido_en DESC`:
        desde la migracion 025 conviven la prediccion y la observacion de la
        misma hora, y desde la 045 tambien el reanalisis historico. Para una
        ventana PASADA la emision mas reciente es la observada, que es justo la
        que hay que catalogar. Sumarlas duplicaria la precipitacion.
        `es_reanalisis` va PRIMERO en el orden (false < true) porque el
        reanalisis lleva `emitido_en = medido_en + 5 dias` y si no ganaria
        siempre, tapando la observacion propia de esa misma hora. La regla es:
        donde medimos, vale lo que medimos; el reanalisis solo rellena el hueco.
      * `fuente` se agrega con `string_agg(DISTINCT ...)` y no con `min()`: una
        ventana a caballo del borde toma horas de las dos y la fila tiene que
        decirlo ('era5+open-meteo'), porque de ahi sale
        `impactos.magnitud_de_reanalisis`, la marca que separa lo que sirve
        para calibrar umbrales de lo que sirve para medir anticipacion.
      * la celda sale de `tramo_celda_clima` (migracion 040) y no de un
        `ST_DWithin` contra toda la grilla: ese mapeo es cuasi-estatico y
        recalcularlo por hecho costaria minutos.
    """
    radio = _radio_weather_m(cfg)
    medicion_desde, medicion_hasta = ventana_de_medicion(desde, hasta)

    # Los nombres de columna salen de FENOMENOS, un dict cerrado del modulo:
    # nunca de un dato externo. No hay parametro que bindear para un nombre de
    # columna en SQL.
    columnas = ", ".join(f"w.{col}" for col, _, _ in FENOMENOS.values())
    agregados = ", ".join(
        f"{agg}({col}) AS {nombre}" for nombre, (col, agg, _) in FENOMENOS.items()
    )

    cur.execute(
        f"""
        WITH celda AS (
            SELECT t.celda_id, t.metros, c.lat_r, c.lon_r
              FROM tramo_celda_clima t
              JOIN celdas_clima c ON c.id = t.celda_id
             WHERE t.tramo_id = %(tramo)s
               AND t.metros <= %(radio)s
        ),
        muestras AS (
            SELECT DISTINCT ON (w.medido_en)
                   w.medido_en, w.fuente, {columnas}
              FROM celda cd
              JOIN weather_samples w ON w.celda_id = cd.celda_id
             WHERE w.medido_en >= %(desde)s
               AND w.medido_en < %(hasta)s
             ORDER BY w.medido_en, w.es_reanalisis, w.emitido_en DESC
        )
        SELECT (SELECT metros FROM celda)                    AS metros,
               (SELECT lat_r  FROM celda)                    AS lat_r,
               (SELECT lon_r  FROM celda)                    AS lon_r,
               count(*)                                      AS muestras,
               string_agg(DISTINCT fuente, '+' ORDER BY fuente) AS fuente,
               {agregados}
          FROM muestras
        """,
        {
            "tramo": tramo_id,
            "radio": radio,
            "desde": medicion_desde,
            "hasta": medicion_hasta,
        },
    )
    fila = cur.fetchone()
    if fila is None or not fila["muestras"]:
        return {}

    comun = {
        "celda": (
            f"{fila['lat_r']},{fila['lon_r']}" if fila["lat_r"] is not None else None
        ),
        "distancia_km": (
            round(float(fila["metros"]) / 1000.0, 2) if fila["metros"] is not None else None
        ),
        "muestras": int(fila["muestras"]),
        "ventana_medicion": [medicion_desde.isoformat(), medicion_hasta.isoformat()],
        "ventana_redondeada_a_hora": (medicion_desde, medicion_hasta) != (desde, hasta),
        # La magnitud cubre solo el arranque del hecho, no toda su duracion.
        # Sin esta marca, una fila de una obra de tres meses seria
        # indistinguible de una de una tormenta de seis horas.
        "ventana_recortada_horas": (
            MAX_HORAS_MEDICION
            if (hasta - desde) > timedelta(hours=MAX_HORAS_MEDICION)
            else None
        ),
        "duracion_hecho_horas": round((hasta - desde).total_seconds() / 3600.0, 2),
    }

    salida: dict[str, dict] = {}
    for nombre, (_, agg, unidad) in FENOMENOS.items():
        valor = fila[nombre]
        if valor is None:
            continue
        salida[nombre] = comun | {
            "magnitud": float(valor),
            "unidad": unidad,
            "fuente": fila["fuente"],
            "agregacion": agg,
        }
    return salida


def magnitud_en_ventana(
    cur,
    tramo_id: int,
    fenomeno: str,
    desde: datetime,
    hasta: datetime,
    cfg: dict | None = None,
) -> dict | None:
    """Magnitud de UN fenomeno sobre un tramo en una ventana. Consulta pura.

    Reutilizable fuera del job: es la funcion que hay que llamar para preguntar
    "cuanto llovio sobre el tramo 1234 entre estas dos horas" sin cargar nada.
    Devuelve `None` si no hay medicion o si el fenomeno no esta en `FENOMENOS`.
    """
    if fenomeno not in FENOMENOS:
        return None
    return magnitudes_en_ventana(cur, tramo_id, desde, hasta, cfg).get(fenomeno)


# ---------------------------------------------------------------------------
# Lectura de hechos cerrados y sus tramos
# ---------------------------------------------------------------------------


def _leer_hechos_cerrados(
    cur, desde: datetime | None = None, solo_nuevos: bool = True
) -> list[dict]:
    """Eventos `vencido` candidatos a entrar al catalogo.

    Solo `vencido`: un evento `desmentido` es un hecho que resulto falso (no
    hubo consecuencia que catalogar) y uno `activo` todavia no termino, asi que
    su ventana no esta cerrada y la magnitud seria parcial. `dudoso` queda fuera
    por lo mismo que `desmentido`: no se sabe si paso.
    """
    condiciones = ["e.estado = 'vencido'"]
    parametros: dict = {}
    if desde is not None:
        condiciones.append("coalesce(e.ocurrido_hasta, e.ultima_actualizacion) >= %(desde)s")
        parametros["desde"] = desde
    if solo_nuevos:
        condiciones.append("NOT EXISTS (SELECT 1 FROM impactos i WHERE i.hecho_id = e.id)")

    cur.execute(
        f"""
        SELECT e.id, e.tipo::text AS tipo, e.ruta, e.resumen, e.severidad::text AS severidad,
               e.ocurrido_desde, e.ocurrido_hasta,
               e.primera_vez_visto, e.ultima_actualizacion,
               e.geom IS NOT NULL AS tiene_geom
          FROM hechos_viales_evaluables e
         WHERE {' AND '.join(condiciones)}
         ORDER BY e.id
        """,
        parametros,
    )
    return cur.fetchall()


def _tramos_de_hechos(cur, ids: list[int], cfg: dict | None = None) -> dict[int, list[int]]:
    """`{event_id -> [tramo_id]}` con el MISMO criterio que el motor.

    Geometria como camino principal (radio `matching.radio_geom_m`) y km como
    refuerzo solo sobre tramos con `km_oficial`. Se copia el criterio de
    `probabilidad.matchear_eventos_tramos` en vez de reusarlo porque aquella
    consulta filtra `estado = 'activo'` por diseño y aca hacen falta justo los
    cerrados. Lo que NO puede pasar es que el catalogo use un criterio de
    localizacion distinto del que usa el motor al que despues va a calibrar.
    """
    if not ids:
        return {}

    cur.execute(
        """
        -- La rama geometrica sale de `evento_tramo` (migracion 074) y NO se
        -- recalcula con `ST_DWithin`.
        --
        -- POR QUE ES MAS BARATO: recalcularla cruzaba `events` contra los 20.345
        -- tramos de `red_vial` en CADA llamada, y con la base creciendo cruzo el
        -- `statement_timeout` de 30 s. Medido el 2026-08-21: volteaba 3 tests de
        -- `test_impactos.py` con `QueryCanceled`, y en produccion se lleva puesto
        -- el catalogo de impactos — que es lo unico del sistema que NO se puede
        -- reconstruir despues.
        --
        -- POR QUE ES MAS CORRECTO, que es la razon de fondo: el docstring de esta
        -- funcion exige que el catalogo use el MISMO criterio de localizacion que
        -- el motor al que va a calibrar, y el motor lee `evento_tramo`.
        -- Recalcular a `radio_geom_m` pelado se perdia el recupero de frontera
        -- (`radio_frontera_m`, migracion 077). Verificado sobre TODOS los eventos
        -- con geometria el 2026-08-22: las dos formas dan los mismos pares
        -- (61.636 calculados, 0 que la tabla no tenga) y `evento_tramo` agrega
        -- exactamente 2 —los pasos recuperados a 5.000 m— que el motor SI ve y
        -- este catalogo no veia. Es un superconjunto estricto, no un atajo.
        --
        -- La tabla la mantienen triggers en la misma transaccion que cambia la
        -- geometria, y cubre los eventos CERRADOS igual que los activos, que es
        -- lo que aca hace falta (por eso esta funcion no reusa
        -- `probabilidad.matchear_eventos_tramos`, que filtra `estado = activo`).
        SELECT et.event_id, et.tramo_id
          FROM evento_tramo et
         WHERE et.event_id = ANY(%(ids)s)
        UNION
        SELECT e.id AS event_id, r.id AS tramo_id
          FROM events e
          JOIN red_vial r
            ON r.km_oficial
           AND r.ruta = e.ruta
           AND coalesce(e.km_hasta, e.km_desde) >= r.km_desde
           AND e.km_desde < r.km_hasta
         WHERE e.id = ANY(%(ids)s) AND e.ruta IS NOT NULL AND e.km_desde IS NOT NULL
        """,
        # Ya no viaja `radio`: el radio lo aplico el trigger al construir
        # `evento_tramo`, y `match_geo_meta` guarda con cual. Dejarlo aca era
        # tener el numero declarado en dos lugares que pueden divergir.
        {"ids": ids},
    )
    indice: dict[int, list[int]] = {}
    for fila in cur.fetchall():
        indice.setdefault(fila["event_id"], []).append(fila["tramo_id"])
    return indice


# ---------------------------------------------------------------------------
# El job
# ---------------------------------------------------------------------------


def _upsert_impacto(cur, fila: dict) -> str:
    """Inserta o actualiza una fila del catalogo. Devuelve 'nueva'|'actualizada'|'intacta'.

    IDEMPOTENTE por `impactos_unico_por_hecho (hecho_id, tramo_id, fenomeno)`:
    correr el job dos veces sobre el mismo hecho reescribe los mismos valores,
    no duplica.

    El `WHERE` del `DO UPDATE` es lo importante: **nunca** pisa una fila que un
    humano toco. Media hora por dia de verificacion es el recurso mas caro del
    sistema y un job que la borra en silencio la vuelve inutil.
    """
    cur.execute(
        """
        INSERT INTO impactos (tramo_id, hecho_id, fenomeno, desde, hasta,
                              magnitud, magnitud_unidad, magnitud_fuente,
                              consecuencia, origen, detalle)
        VALUES (%(tramo_id)s, %(hecho_id)s, %(fenomeno)s, %(desde)s, %(hasta)s,
                %(magnitud)s, %(unidad)s, %(fuente)s,
                %(consecuencia)s::consecuencia_impacto, 'automatico',
                %(detalle)s::jsonb)
        ON CONFLICT (hecho_id, tramo_id, fenomeno) WHERE hecho_id IS NOT NULL
        DO UPDATE SET desde           = EXCLUDED.desde,
                      hasta           = EXCLUDED.hasta,
                      magnitud        = EXCLUDED.magnitud,
                      magnitud_unidad = EXCLUDED.magnitud_unidad,
                      magnitud_fuente = EXCLUDED.magnitud_fuente,
                      consecuencia    = EXCLUDED.consecuencia,
                      detalle         = EXCLUDED.detalle
                WHERE impactos.origen = 'automatico'
                  AND impactos.verificado_en IS NULL
                  AND (impactos.magnitud     IS DISTINCT FROM EXCLUDED.magnitud
                    OR impactos.consecuencia IS DISTINCT FROM EXCLUDED.consecuencia
                    OR impactos.desde        IS DISTINCT FROM EXCLUDED.desde
                    OR impactos.hasta        IS DISTINCT FROM EXCLUDED.hasta)
        RETURNING (xmax = 0) AS es_nueva
        """,
        fila,
    )
    resultado = cur.fetchone()
    if resultado is None:
        # El ON CONFLICT no devolvio nada: la fila ya existia y no cambio (o la
        # protege una verificacion humana). Es el caso normal de la segunda
        # corrida y NO es un error.
        return "intacta"
    return "nueva" if resultado["es_nueva"] else "actualizada"


def _limpiar_fenomenos_obsoletos(
    cur, hecho_id: int, tramo_id: int, vigentes: list[str]
) -> int:
    """Borra las filas de este (hecho, tramo) que la derivacion actual ya no produce.

    Sin esto el catalogo acumula fantasmas en las DOS direcciones, y las dos
    pasan de verdad:

      * el hecho se cierra antes de que llegue la corrida de clima que cubre su
        ventana, queda como `sin_medicion`, y al dia siguiente el dato existe.
        Si el marcador no se borra, el mismo hecho cuenta a la vez como cubierto
        y como hueco, y el porcentaje de cobertura del catalogo (una de las dos
        cosas que esta tabla tiene que poder responder) queda mal;
      * al reves: cambia la regla de derivacion —paso justo al agregar el tope
        de `MAX_HORAS_MEDICION`— y filas que antes tenian magnitud ahora no
        deberian tenerla. El `ON CONFLICT` solo pisa las filas que la nueva
        derivacion vuelve a producir; las que dejo de producir sobrevivian con
        el valor viejo y contaminaban el rango de magnitudes en silencio.

    Solo borra filas automaticas sin verificar: lo que firmo un humano se queda.
    """
    cur.execute(
        """
        DELETE FROM impactos
         WHERE hecho_id = %(hecho)s AND tramo_id = %(tramo)s
           AND NOT (fenomeno = ANY(%(vigentes)s))
           AND origen = 'automatico' AND verificado_en IS NULL
        """,
        {"hecho": hecho_id, "tramo": tramo_id, "vigentes": list(vigentes)},
    )
    return cur.rowcount or 0


def registrar_impactos_de_hechos_cerrados(
    cur,
    desde: datetime | None = None,
    solo_nuevos: bool = True,
    cfg: dict | None = None,
) -> dict:
    """Deriva el catalogo desde los hechos ya cerrados. Idempotente.

    Por cada evento `vencido`: se traduce su `tipo` a una consecuencia, se
    buscan los tramos que toca, y sobre cada tramo se mide la magnitud de cada
    fenomeno en la ventana del hecho. Una fila de `impactos` por
    (hecho, tramo, fenomeno).

    `solo_nuevos=True` (el modo de `impactos registrar`) saltea los hechos que
    ya tienen filas: es el modo incremental barato para correr detras de la
    ingesta. `solo_nuevos=False` (el modo `backfill`) los vuelve a derivar, que
    es lo que hay que hacer cuando llegan mediciones tarde o cambia el mapeo de
    consecuencias.

    Devuelve un resumen con los numeros que importan, incluidos los DESCARTES:
    un catalogo que no dice cuanto dejo afuera miente sobre su propia cobertura.
    """
    hechos = _leer_hechos_cerrados(cur, desde=desde, solo_nuevos=solo_nuevos)
    resumen: dict = {
        "hechos_considerados": len(hechos),
        "hechos_catalogados": 0,
        "filas_nuevas": 0,
        "filas_actualizadas": 0,
        "filas_intactas": 0,
        "filas_obsoletas_borradas": 0,
        "por_fenomeno": {},
        "por_consecuencia": {},
        "descartados_sin_consecuencia": 0,
        "descartados_sin_tramo": 0,
        "tramos_sin_medicion": 0,
        "tipos_sin_mapear": [],
    }
    if not hechos:
        return resumen

    indice = _tramos_de_hechos(cur, [h["id"] for h in hechos], cfg)
    sin_mapear: set[str] = set()

    for hecho in hechos:
        tipo = hecho["tipo"]
        if tipo not in CONSECUENCIA_POR_TIPO:
            # Tipo nuevo en el enum sin entrada en el mapeo: se descarta y se
            # avisa fuerte. Adivinar la consecuencia seria peor que no tenerla.
            sin_mapear.add(tipo)
            resumen["descartados_sin_consecuencia"] += 1
            continue
        consecuencia = consecuencia_de_tipo(tipo)
        if consecuencia is None:
            resumen["descartados_sin_consecuencia"] += 1
            continue

        tramos = indice.get(hecho["id"]) or []
        if not tramos:
            # Sin tramo no hay nada que calibrar: `impactos.tramo_id` es NOT NULL
            # a proposito. El descarte se cuenta para que el hueco se vea.
            resumen["descartados_sin_tramo"] += 1
            continue

        desde_h, hasta_h = ventana_de_hecho(hecho)
        base_detalle = {
            "tipo_evento": tipo,
            "severidad": hecho["severidad"],
            "ruta": hecho["ruta"],
            "ventana_origen": origen_de_ventana(hecho),
        }
        catalogado = False

        for tramo_id in tramos:
            magnitudes = magnitudes_en_ventana(cur, tramo_id, desde_h, hasta_h, cfg)
            if not magnitudes:
                magnitudes = {
                    SIN_MEDICION: {
                        "magnitud": None,
                        "unidad": None,
                        "fuente": None,
                        "motivo": "sin celda de clima cerca o sin muestras en la ventana",
                    }
                }
                resumen["tramos_sin_medicion"] += 1

            for fenomeno, datos in magnitudes.items():
                estado = _upsert_impacto(
                    cur,
                    {
                        "tramo_id": tramo_id,
                        "hecho_id": hecho["id"],
                        "fenomeno": fenomeno,
                        "desde": desde_h,
                        "hasta": hasta_h,
                        "magnitud": datos.get("magnitud"),
                        "unidad": datos.get("unidad"),
                        "fuente": datos.get("fuente"),
                        "consecuencia": consecuencia,
                        "detalle": json.dumps(
                            base_detalle | {k: v for k, v in datos.items()
                                            if k not in ("magnitud", "unidad", "fuente")},
                            default=str,
                        ),
                    },
                )
                if estado == "nueva":
                    resumen["filas_nuevas"] += 1
                elif estado == "actualizada":
                    resumen["filas_actualizadas"] += 1
                else:
                    resumen["filas_intactas"] += 1
                resumen["por_fenomeno"][fenomeno] = (
                    resumen["por_fenomeno"].get(fenomeno, 0) + 1
                )
                catalogado = True

            resumen["filas_obsoletas_borradas"] += _limpiar_fenomenos_obsoletos(
                cur, hecho["id"], tramo_id, list(magnitudes)
            )

        if catalogado:
            resumen["hechos_catalogados"] += 1
            resumen["por_consecuencia"][consecuencia] = (
                resumen["por_consecuencia"].get(consecuencia, 0) + 1
            )

    resumen["tipos_sin_mapear"] = sorted(sin_mapear)
    for tipo in sorted(sin_mapear):
        log.warning(
            "tipo_evento '%s' no esta en CONSECUENCIA_POR_TIPO: sus hechos NO "
            "entran al catalogo de impactos",
            tipo,
        )
    return resumen


# ===========================================================================
# LA MITAD NEGATIVA: "se cruzo el umbral oficial y NO paso nada"
# ===========================================================================
#
# Tres condiciones tienen que darse a la vez para escribir una fila. Las tres
# son igual de necesarias y la segunda es la que nadie mide:
#
#   1. MAGNITUD: sobre el tramo se cruzo un umbral OFICIAL del SMN (no un
#      percentil nuestro; ver `sources/smn/umbrales.py`).
#   2. OBSERVABILIDAD: habia al menos una fuente VIAL que cubre ese tramo y que
#      ademas estaba andando durante la ventana. Sin esto la fila afirma "no
#      paso nada" cuando lo que pasa es "no habia quien mirara", y un umbral
#      entrenado con puntos ciegos aprende exactamente al reves.
#   3. SILENCIO: ninguna de esas fuentes reporto nada sobre el tramo en la
#      ventana ampliada con las gracias.
#
# Todo lo configurable esta en `config/no_impactos.yaml`, con la justificacion
# de cada numero al lado.


@lru_cache(maxsize=4)
def config_no_impactos(ruta: str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_NO_IMPACTOS
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


# ---------------------------------------------------------------------------
# Vigilancia: quien mira cada tramo
# ---------------------------------------------------------------------------


# Cada cuanto se rehace el calculo COMPLETO aunque nada haya cambiado. El
# camino incremental suma pero no puede restar: una observacion que la dedup
# borro despues sigue contada en `observaciones`, y el `desde` mas viejo no
# retrocede. Nada de eso cambia QUE tramos son observables (que es lo unico que
# consume `_universo_observable`), pero la deriva tiene que tener cota conocida
# y no "hasta que alguien se acuerde". 24 h cuesta ~20 s por dia.
HORAS_REBUILD_COMPLETO = 24

# El completo cruza ~370 geometrias distintas contra los 20.345 tramos con
# `ST_DWithin` de 25 km: medido 2026-08-19 en 21 s. No entra en los 30 s que la
# migracion 102 puso de default, y es una de las poquisimas operaciones que
# legitimamente los necesita (misma figura que
# `core.probabilidad.reconstruir_match`). `SET LOCAL`: dura esta transaccion,
# nunca la conexion.
TIMEOUT_VIGILANCIA_COMPLETA = "10min"
# El incremental sólo mira las observaciones nuevas (decenas por corrida).
# Si tarda mas de esto, algo se rompio y es mejor enterarse.
TIMEOUT_VIGILANCIA_INCREMENTAL = "2min"


def _huella_vigilancia_declarada(cur, claves: list[str], radio_cor: int) -> str:
    """Huella de TODO lo que decide la via `declarada`, para no recalcularla al pedo.

    La via declarada no depende de las observaciones: sale de que fuentes son
    viales, que corredores declara cada una, la traza de cada corredor, el radio
    y la red. Recalcularla cuesta 4,7 s (medido) y casi nunca cambia, asi que se
    hace sólo cuando esta huella se mueve.

    Incluye `red_vial` (conteo y ultima carga) porque un `red-vial cargar` con
    tramos nuevos tiene que volver a repartir cobertura: los tramos borrados se
    van solos por el `ON DELETE CASCADE` del FK, pero los nuevos nacen sin nadie
    mirandolos y eso hay que arreglarlo, no heredarlo.
    """
    cur.execute(
        """
        SELECT md5(string_agg(t.linea, '|' ORDER BY t.linea)) AS huella
          FROM (
            SELECT 's:' || s.clave || ':' ||
                   coalesce(array_to_string(s.corredores, ','), '') AS linea
              FROM sources s WHERE s.clave = ANY(%(claves)s)
            UNION ALL
            SELECT 'c:' || c.id || ':' || c.activo::text || ':' ||
                   coalesce(md5(ST_AsBinary(c.traza::geometry)), '-') AS linea
              FROM corredores c
            UNION ALL
            SELECT 'r:' || count(*)::text || ':' ||
                   coalesce(max(rv.cargado_en)::text, '-') AS linea
              FROM red_vial rv
            UNION ALL
            SELECT 'radio:' || %(radio_cor)s::text AS linea
          ) t
        """,
        {"claves": claves, "radio_cor": radio_cor},
    )
    return (cur.fetchone() or {}).get("huella") or ""


def _meta_vigilancia(cur) -> dict | None:
    cur.execute("SELECT * FROM vigilancia_meta WHERE unica")
    return cur.fetchone()


def _motivo_rebuild_completo(
    meta: dict | None,
    claves: list[str],
    radio_obs: int,
    radio_cor: int,
    huella: str,
    forzado: bool,
) -> str | None:
    """Por que hay que rehacer TODO. `None` = alcanza con lo incremental.

    Devuelve el motivo y no un booleano a proposito: queda en el resumen y en el
    log, asi que un rebuild de 20 s siempre dice por que ocurrio.
    """
    if forzado:
        return "pedido explicito"
    if meta is None:
        return "primera corrida (sin vigilancia_meta)"
    if sorted(meta["fuentes"] or []) != sorted(claves):
        return "cambio la lista de fuentes_viales"
    if int(meta["radio_obs_m"]) != radio_obs or int(meta["radio_cor_m"]) != radio_cor:
        return "cambiaron los radios del YAML"
    if (meta["declarada_huella"] or "") != huella:
        return "cambiaron corredores, trazas o red_vial"
    vencido = meta["recalculado_en"] + timedelta(hours=HORAS_REBUILD_COMPLETO)
    if vencido < datetime.now(timezone.utc):
        return f"pasaron mas de {HORAS_REBUILD_COMPLETO} h del ultimo completo"
    return None


# La via `demostrada`, con las geometrias DEDUPLICADAS antes del cruce. Es la
# diferencia entre 10 min y 15 s, y no es una micro-optimizacion: las fuentes de
# snapshot republican el mismo segmento en cada corrida, asi que de 4.229
# observaciones con geometria salen **374 geometrias distintas** (medido
# 2026-08-19) y 1.075.610 vertices se vuelven ~95.000. Cruzar la misma
# LineString de 5.531 vertices once veces contra `red_vial` no agrega ni un par.
_SQL_DEMOSTRADA = """
    WITH geoms AS (
        SELECT o.source_id, o.geom,
               min(o.creado_en) AS desde,
               max(o.creado_en) AS hasta,
               count(*)::int    AS observaciones
          FROM observations o
          JOIN sources s ON s.id = o.source_id
         WHERE o.geom IS NOT NULL
           AND s.clave = ANY(%(claves)s)
           AND o.id > %(desde_id)s
           AND o.id <= %(hasta_id)s
         GROUP BY o.source_id, o.geom
    )
    SELECT rv.id AS tramo_id, g.source_id,
           min(ST_Distance(g.geom, rv.geom))::float8 AS metros,
           min(g.desde) AS desde,
           max(g.hasta) AS hasta,
           sum(g.observaciones)::int AS observaciones
      FROM geoms g
      JOIN red_vial rv ON rv.geom IS NOT NULL
                      AND ST_DWithin(g.geom, rv.geom, %(radio_obs)s)
     GROUP BY rv.id, g.source_id
"""


def refrescar_vigilancia(
    cur, cfg_ni: dict | None = None, *, completo: bool = False
) -> dict:
    """(Re)calcula `tramo_vigilancia`. Corre detras de cada ingesta (cada 30 min).

    Dos vias, con valor distinto (ver migracion 057):

      * `declarada`: la fuente barre un area definida por construccion
        (`sources.corredores` -> traza del corredor). Su SILENCIO es
        informacion, haya reportado o no. Es la via fuerte.
      * `demostrada`: la fuente reporto algo a menos de `radio_vigilancia_m`.
        Prueba alcance pero subestima la cobertura, porque solo aparecen los
        lugares donde ademas hubo un hecho. El sesgo deja negativos afuera, que
        es la direccion segura.

    POR QUE YA NO SE RECALCULA ENTERA CADA VEZ
    ------------------------------------------
    Lo hacia, y el motivo era bueno: si una fuente se desactiva o sale de
    `fuentes_viales`, su cobertura TIENE que desaparecer — una vigilancia vieja
    es peor que ninguna, porque hace pasar por observado un tramo que ya nadie
    mira. Lo que estaba mal era el precio. El `DELETE` + `INSERT ... SELECT`
    cruzaba TODAS las observaciones de las fuentes viales contra `red_vial` y
    tardaba **mas de 10 minutos** (medido 2026-08-19; el log tiene corridas de 7
    a 10 min). Desde que la migracion 102 puso `statement_timeout = 30 s`,
    fallaba en TODAS las corridas — y como `job_impactos` la corria en el mismo
    `try` que `registrar_no_impactos`, se llevaba puesta la mitad negativa del
    catalogo, que es lo unico del sistema que no se puede reconstruir despues.

    El invariante se conserva entero; lo que cambia es cuando se paga:

      * cada corrida se procesan SOLO las observaciones nuevas (`id >` la marca
        de agua de `vigilancia_meta`) y se borran las filas de fuentes que ya no
        son viales. Costo: decimas de segundo.
      * el calculo COMPLETO se rehace cuando cambia algo que lo invalida —lista
        de fuentes, radios, corredores, trazas, `red_vial`— y ademas cada
        `HORAS_REBUILD_COMPLETO`, para que la deriva del incremental (que suma y
        no resta) tenga cota. Costo: ~21 s, con su `SET LOCAL statement_timeout`.

    La marca de agua es `observations.id` y NO `creado_en`: un `reprocess`
    reinserta la observacion con el `creado_en` del crudo, o sea hacia ATRAS, y
    una marca temporal se saltearia esas filas para siempre. El id siempre
    avanza. El precio de esa eleccion es que un reproceso cuenta la observacion
    dos veces en la columna `observaciones` hasta el proximo completo; no afecta
    a ningun consumidor (los tres leen `tramo_id`, `source_id` y `via`) y por eso
    se acepta a cambio de no perder filas nunca.

    `completo=True` fuerza el rebuild entero (lo usa `cli.py impactos vigilancia`).
    """
    cfg_ni = cfg_ni or config_no_impactos()
    claves = list(cfg_ni.get("fuentes_viales") or [])
    radio_obs = int(cfg_ni.get("radio_vigilancia_m", 25000))
    radio_cor = int(cfg_ni.get("radio_corredor_m", 2000))

    meta = _meta_vigilancia(cur)
    huella = _huella_vigilancia_declarada(cur, claves, radio_cor)
    motivo = _motivo_rebuild_completo(meta, claves, radio_obs, radio_cor, huella, completo)

    # El tope se fija ANTES de leer nada: lo que entre mientras corre esta
    # transaccion queda para la proxima, y no se pierde porque la marca de agua
    # queda en este tope y no en `max(id)` de despues.
    cur.execute("SELECT coalesce(max(id), 0) AS tope FROM observations")
    hasta_id = int((cur.fetchone() or {}).get("tope") or 0)

    cur.execute(
        "SELECT set_config('statement_timeout', %s, true)",
        (TIMEOUT_VIGILANCIA_COMPLETA if motivo else TIMEOUT_VIGILANCIA_INCREMENTAL,),
    )

    if motivo:
        desde_id = 0
        cur.execute("DELETE FROM tramo_vigilancia")
        escritas = _insertar_declarada(cur, claves, radio_cor)
        escritas += _insertar_demostrada(cur, claves, radio_obs, 0, hasta_id)
    else:
        desde_id = int(meta["ultima_observacion_id"])
        # Una fuente que salio de `fuentes_viales` (o que se borro) deja de
        # mirar HOY, no en el proximo rebuild completo: es la mitad del
        # invariante que no admite atraso.
        cur.execute(
            """DELETE FROM tramo_vigilancia tv
                USING sources s
                WHERE s.id = tv.source_id AND NOT (s.clave = ANY(%(claves)s))""",
            {"claves": claves},
        )
        escritas = _insertar_demostrada(cur, claves, radio_obs, desde_id, hasta_id)

    cur.execute(
        """
        INSERT INTO vigilancia_meta
               (unica, recalculado_en, actualizado_en, ultima_observacion_id,
                radio_obs_m, radio_cor_m, fuentes, declarada_huella)
        VALUES (true, now(), now(), %(hasta_id)s, %(radio_obs)s, %(radio_cor)s,
                %(claves)s, %(huella)s)
        ON CONFLICT (unica) DO UPDATE
           SET recalculado_en = CASE WHEN %(completo)s THEN now()
                                     ELSE vigilancia_meta.recalculado_en END,
               actualizado_en = now(),
               ultima_observacion_id = EXCLUDED.ultima_observacion_id,
               radio_obs_m = EXCLUDED.radio_obs_m,
               radio_cor_m = EXCLUDED.radio_cor_m,
               fuentes = EXCLUDED.fuentes,
               declarada_huella = EXCLUDED.declarada_huella
        """,
        {
            "hasta_id": hasta_id,
            "radio_obs": radio_obs,
            "radio_cor": radio_cor,
            "claves": claves,
            "huella": huella,
            "completo": bool(motivo),
        },
    )

    # `fuentes` se cuenta por `source_id` A PROPOSITO, no por
    # `sources.linaje_raiz` (migracion 067). El linaje colapsa TESTIGOS: sirve
    # para no pagar corroboracion dos veces por la misma noticia
    # (`core/dedup.confianza_de_filas`). Aca la pregunta es otra y es de
    # COBERTURA: cuantas fuentes viales quedaron cubriendo algo, o sea cuantos
    # scrapers hay que tener andando y contra cuantos se cuenta `pares (tramo,
    # fuente)` en la linea de al lado. Un espejo tiene su propio scraper, su
    # propia latencia y sus propias corridas (`_corridas_por_fuente` mira
    # `ingestion_runs` por `source_id`), asi que para observabilidad cuenta
    # aparte aunque su testimonio sea el mismo. Colapsar aca desalinearia este
    # numero de las filas de `tramo_vigilancia` que resume.
    cur.execute(
        """
        SELECT count(*) AS pares,
               count(DISTINCT tramo_id) AS tramos,
               count(DISTINCT tramo_id) FILTER (WHERE via = 'declarada') AS declarados,
               count(DISTINCT source_id) AS fuentes
          FROM tramo_vigilancia
        """
    )
    fila = cur.fetchone() or {}
    cur.execute("SELECT count(*) AS total FROM red_vial")
    total = (cur.fetchone() or {}).get("total") or 0
    return {
        # `pares` sigue siendo el TOTAL de la tabla y no lo que escribio esta
        # corrida: es la cobertura, y con el camino incremental las dos cosas
        # dejaron de coincidir. Lo que escribio esta corrida va aparte.
        "pares": fila.get("pares") or 0,
        "pares_tocados": escritas,
        "modo": "completo" if motivo else "incremental",
        "motivo_completo": motivo,
        "desde_observacion_id": desde_id,
        "hasta_observacion_id": hasta_id,
        "tramos_observables": fila.get("tramos") or 0,
        "tramos_declarados": fila.get("declarados") or 0,
        "fuentes": fila.get("fuentes") or 0,
        "tramos_totales": total,
        "fuentes_viales": claves,
    }


def _insertar_declarada(cur, claves: list[str], radio_cor: int) -> int:
    """La via DECLARADA: los tramos que caen sobre la traza de un corredor que
    la fuente declara barrer. Gana siempre sobre `demostrada` (es la fuerte),
    asi que pisa cualquier fila previa del mismo par."""
    cur.execute(
        """
        INSERT INTO tramo_vigilancia
               (tramo_id, source_id, via, metros, desde, hasta, observaciones)
        SELECT rv.id, v.id, 'declarada', 0, NULL, NULL, 0
          FROM sources v
          JOIN corredores c ON c.id = ANY(v.corredores) AND c.activo AND c.traza IS NOT NULL
          JOIN red_vial rv ON rv.geom IS NOT NULL
                          AND ST_DWithin(rv.geom, c.traza, %(radio_cor)s)
         WHERE v.clave = ANY(%(claves)s)
         GROUP BY rv.id, v.id
            ON CONFLICT (tramo_id, source_id) DO UPDATE
           SET via = 'declarada', metros = 0, desde = NULL, hasta = NULL,
               observaciones = 0, calculado_en = now()
        """,
        {"claves": claves, "radio_cor": radio_cor},
    )
    return cur.rowcount or 0


def _insertar_demostrada(
    cur, claves: list[str], radio_obs: int, desde_id: int, hasta_id: int
) -> int:
    """La via DEMOSTRADA para las observaciones `(desde_id, hasta_id]`.

    El `ON CONFLICT` es lo que hace que el camino incremental de el mismo
    resultado que el completo:

      * contra una fila `declarada` no hace NADA. Es lo mismo que decia el
        `DISTINCT ON (tramo_id, source_id) ORDER BY via` de la version entera:
        'declarada' gana entero, con su `metros = 0` y sus fechas en NULL.
      * contra una fila `demostrada` combina los agregados como si las dos
        tandas hubieran entrado juntas: la distancia mas corta, la primera y la
        ultima observacion, y la suma de los conteos.
    """
    cur.execute(
        f"""
        INSERT INTO tramo_vigilancia
               (tramo_id, source_id, via, metros, desde, hasta, observaciones)
        SELECT tramo_id, source_id, 'demostrada', metros, desde, hasta, observaciones
          FROM ({_SQL_DEMOSTRADA}) d
            ON CONFLICT (tramo_id, source_id) DO UPDATE
           SET metros = LEAST(tramo_vigilancia.metros, EXCLUDED.metros),
               desde  = LEAST(tramo_vigilancia.desde, EXCLUDED.desde),
               hasta  = GREATEST(tramo_vigilancia.hasta, EXCLUDED.hasta),
               observaciones = tramo_vigilancia.observaciones + EXCLUDED.observaciones,
               calculado_en = now()
         WHERE tramo_vigilancia.via = 'demostrada'
        """,
        {
            "claves": claves,
            "radio_obs": radio_obs,
            "desde_id": desde_id,
            "hasta_id": hasta_id,
        },
    )
    return cur.rowcount or 0


# ---------------------------------------------------------------------------
# Funciones puras: ventanas moviles, niveles y episodios
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Episodio:
    """Una racha de horas en que un fenomeno estuvo por encima del umbral SMN."""

    fenomeno: str
    desde: datetime           # primera hora de la racha (hora en punto)
    hasta: datetime           # fin exclusivo: ultima hora + 1 h
    nivel: str                # el MAXIMO nivel alcanzado (amarillo|naranja|rojo)
    magnitud: float           # la magnitud de la hora pico
    unidad: str
    ventana_horas: int        # ventana del umbral que produjo el nivel (1|12|24)
    pico_en: datetime
    horas: int
    horas_con_dato: int
    truncado: bool = False    # se corto por `episodio_maximo_horas`


def ventana_movil(
    serie: dict[datetime, float],
    horas: int,
    agregacion: str,
) -> dict[datetime, tuple[float, int]]:
    """Agregado movil hacia atras: `{hora -> (valor, horas_con_dato)}`.

    La ventana de la hora H cubre `[H - (horas-1), H]`, o sea la acumulacion
    que el SMN mide "en 12 h" evaluada al cierre de cada hora.

    Los huecos NO se rellenan ni se interpolan. Para la suma un hueco solo puede
    SUBESTIMAR el acumulado, o sea dejar de cruzar un umbral que se cruzo: el
    error va hacia menos negativos, que es la direccion segura. `horas_con_dato`
    queda en el `detalle` para que la fila se pueda descartar despues si hace
    falta.
    """
    if horas < 1:
        raise ValueError("la ventana movil necesita al menos una hora")
    salida: dict[datetime, tuple[float, int]] = {}
    for hora in serie:
        valores = [
            serie[hora - timedelta(hours=k)]
            for k in range(horas)
            if (hora - timedelta(hours=k)) in serie
        ]
        if not valores:
            continue
        valor = sum(valores) if agregacion == "suma" else max(valores)
        salida[hora] = (float(valor), len(valores))
    return salida


ORDEN_NIVELES = {n: i for i, n in enumerate(umbrales_smn.NIVELES)}


def episodios_de_niveles(
    fenomeno: str,
    unidad: str,
    niveles: list[tuple[datetime, str, float, int, int]],
    hueco_maximo_horas: int = 3,
    episodio_maximo_horas: int = 24,
    nivel_minimo: str = "amarillo",
) -> list[Episodio]:
    """Agrupa horas por encima del umbral en EPISODIOS. Funcion pura.

    `niveles` es `[(hora, nivel, magnitud, ventana_horas, horas_con_dato)]`, no
    necesariamente ordenada ni completa.

    Por que por episodio y no por hora: una fila por hora y por tramo daria
    ~20.000 x 24 filas por dia y ademas mediria la cosa equivocada. El SMN emite
    un alerta por episodio y la pregunta que calibra un umbral es "cuando paso
    esta tormenta, ¿corto la ruta?", no "¿corto a las 14 y a las 15?".

    Dos parametros y los dos hacen falta:
      * `hueco_maximo_horas` une la tormenta que afloja una hora y vuelve. Sin
        esto un mismo temporal se parte en cinco filas y cada una se compara
        contra el mismo (unico) corte, inflando artificialmente los negativos.
      * `episodio_maximo_horas` corta el episodio interminable. Es el mismo
        motivo que `MAX_HORAS_MEDICION` en la mitad positiva: un episodio sin
        tope termina midiendo su duracion y no su intensidad.
    """
    minimo = ORDEN_NIVELES.get(nivel_minimo, 1)
    activos = sorted(
        (h for h in niveles if ORDEN_NIVELES.get(h[1], 0) >= minimo),
        key=lambda h: h[0],
    )
    if not activos:
        return []

    salida: list[Episodio] = []
    grupo: list[tuple[datetime, str, float, int, int]] = []

    def cerrar(grupo: list, truncado: bool) -> None:
        pico = max(grupo, key=lambda h: (ORDEN_NIVELES.get(h[1], 0), h[2]))
        salida.append(
            Episodio(
                fenomeno=fenomeno,
                desde=grupo[0][0],
                hasta=grupo[-1][0] + timedelta(hours=1),
                nivel=pico[1],
                magnitud=pico[2],
                unidad=unidad,
                ventana_horas=pico[3],
                pico_en=pico[0],
                horas=len(grupo),
                horas_con_dato=max(h[4] for h in grupo),
                truncado=truncado,
            )
        )

    for hora in activos:
        if not grupo:
            grupo = [hora]
            continue
        salto = (hora[0] - grupo[-1][0]).total_seconds() / 3600.0
        largo = (hora[0] - grupo[0][0]).total_seconds() / 3600.0
        if salto > hueco_maximo_horas + 1:
            cerrar(grupo, truncado=False)
            grupo = [hora]
        elif largo >= episodio_maximo_horas:
            cerrar(grupo, truncado=True)
            grupo = [hora]
        else:
            grupo.append(hora)
    if grupo:
        cerrar(grupo, truncado=False)
    return salida


def niveles_de_serie(
    fenomeno: str,
    serie: dict[datetime, float],
    region: str | None,
    altitud: str,
    zonda: bool,
    ventanas_horas: list[int],
    agregacion: str,
) -> list[tuple[datetime, str, float, int, int]]:
    """Clasifica cada hora con el umbral OFICIAL del SMN. Devuelve el nivel maximo.

    Para lluvia el SMN publica dos ventanas (12 h y 24 h) con escalas distintas
    y **no se interpolan entre si**: se evaluan las dos y gana la mas alta,
    quedando anotado cual fue (`ventana_horas`) porque la magnitud de un rojo de
    24 h no es comparable con la de un amarillo de 12 h.

    POR QUE NO SE USA LA ESCALA DE ZONDA, aunque la zona tenga `zonda = true`
    ------------------------------------------------------------------------
    El criterio IANIGLA arranca en `amarillo: 0` (el PDF define el amarillo como
    "rafagas < 65 km/h"), asi que aplicado a una serie horaria clasifica CADA
    hora con cualquier viento como amarillo. La primera corrida con la escala de
    zonda produjo 166 filas en Cuyo con rafagas triviales.

    No es que la escala este mal: es que presupone que el evento ES un zonda, y
    eso no se puede saber desde `weather_samples`. El zonda se identifica por la
    firma foehn —salto de temperatura, caida brusca de humedad y componente
    oeste— y ninguna de las tres esta en la tabla. Aplicarla igual seria inferir
    el fenomeno, que es exactamente lo que CLAUDE.md prohibe.

    Asi que se clasifica siempre con la tabla de VIENTO de la region, y
    `zonda: true` queda en el `detalle` como marca de que ahi puede haber
    episodios de zonda que este catalogo no distingue. El dia que entre una
    fuente con humedad y direccion, la escala correcta se aplica sola.
    """
    salida: list[tuple[datetime, str, float, int, int]] = []
    for horas in ventanas_horas:
        movil = ventana_movil(serie, horas, agregacion)
        for hora, (valor, con_dato) in movil.items():
            try:
                if fenomeno == "lluvia":
                    nivel = umbrales_smn.clasificar("lluvia", valor, region, altitud, horas=horas)
                elif fenomeno == "rafaga":
                    # `zonda` NO se pasa a proposito: ver el docstring.
                    nivel = umbrales_smn.clasificar_viento(
                        region, altitud, rafaga_kmh=valor
                    )
                elif fenomeno == "nieve":
                    nivel = umbrales_smn.clasificar_nieve(region, altitud, cm_24h=valor)
                else:
                    continue
            except umbrales_smn.SinUmbral:
                # Region sin tabla: NO se clasifica y NO se registra nada. Un
                # tramo sin umbral es un tramo del que no sabemos si 40 mm son
                # mucho; inventarle un `verde` seria afirmar que no paso nada.
                continue
            salida.append((hora, nivel, valor, horas, con_dato))

    # Una hora puede aparecer por 12 h y por 24 h: se queda el nivel mas alto.
    mejor: dict[datetime, tuple[datetime, str, float, int, int]] = {}
    for fila in salida:
        previo = mejor.get(fila[0])
        if previo is None or (ORDEN_NIVELES.get(fila[1], 0), fila[2]) > (
            ORDEN_NIVELES.get(previo[1], 0),
            previo[2],
        ):
            mejor[fila[0]] = fila
    return sorted(mejor.values(), key=lambda f: f[0])


def hay_solape(
    intervalos: list[tuple[datetime, datetime]], desde: datetime, hasta: datetime
) -> bool:
    """¿Alguno de los intervalos toca `[desde, hasta)`? Funcion pura."""
    return any(ini < hasta and fin > desde for ini, fin in intervalos)


# ---------------------------------------------------------------------------
# Lectura del universo observable
# ---------------------------------------------------------------------------


@dataclass
class TramoObservable:
    tramo_id: int
    celda_id: int
    region: str | None
    altitud: str
    zonda: bool
    fuentes: list[int] = field(default_factory=list)
    ruta: str | None = None
    zona: str | None = None


def _universo_observable(
    cur, cfg: dict | None = None, tramos: list[int] | None = None
) -> dict[int, TramoObservable]:
    """Tramos que tienen a la vez fuente vial, celda de clima y zona del SMN.

    Los tres joins son obligatorios y cada uno recorta por una razon distinta:
    sin fuente vial no hay negativo posible (punto ciego), sin celda no hay
    magnitud, y sin zona no hay umbral oficial contra el cual comparar.
    """
    radio = _radio_weather_m(cfg)
    cur.execute(
        """
        SELECT DISTINCT ON (v.tramo_id)
               v.tramo_id, rv.ruta,
               tc.celda_id, z.nombre AS zona, z.region,
               coalesce(z.altitud, 'llanura') AS altitud, z.zonda
          FROM tramo_vigilancia v
          JOIN red_vial rv        ON rv.id = v.tramo_id
          JOIN tramo_celda_clima tc ON tc.tramo_id = v.tramo_id AND tc.metros <= %(radio)s
          JOIN tramo_zona_smn tz  ON tz.tramo_id = v.tramo_id AND tz.principal
          JOIN zonas_smn z        ON z.id_smn = tz.zona_id
         WHERE z.region IS NOT NULL
           AND (%(tramos)s::bigint[] IS NULL OR v.tramo_id = ANY(%(tramos)s))
         ORDER BY v.tramo_id, tc.metros
        """,
        {"radio": radio, "tramos": tramos},
    )
    universo: dict[int, TramoObservable] = {
        f["tramo_id"]: TramoObservable(
            tramo_id=f["tramo_id"],
            celda_id=f["celda_id"],
            region=f["region"],
            altitud=f["altitud"],
            zonda=bool(f["zonda"]),
            ruta=f["ruta"],
            zona=f["zona"],
        )
        for f in cur.fetchall()
    }
    if not universo:
        return universo

    cur.execute(
        "SELECT tramo_id, source_id FROM tramo_vigilancia WHERE tramo_id = ANY(%(ids)s)",
        {"ids": list(universo)},
    )
    for fila in cur.fetchall():
        universo[fila["tramo_id"]].fuentes.append(fila["source_id"])
    return universo


def _series_de_celdas(
    cur, celdas: list[int], desde: datetime, hasta: datetime, columnas: list[str]
) -> dict[int, dict[str, dict[datetime, float]]]:
    """Serie horaria OBSERVADA por celda. Una sola consulta para todo el job.

    `NOT es_pronostico` es la diferencia que hace honesta a esta mitad: si para
    una hora pasada solo existe el pronostico que se emitio antes, usarlo seria
    registrar como "cruzo el umbral" algo que quiza nunca ocurrio, y despues
    contarlo como negativo. La mitad positiva puede permitirselo (ya sabe que el
    hecho ocurrio); esta no.
    """
    if not celdas:
        return {}
    proyeccion = ", ".join(f"w.{c}" for c in columnas)
    cur.execute(
        f"""
        SELECT DISTINCT ON (w.celda_id, w.medido_en)
               w.celda_id, w.medido_en, w.fuente, {proyeccion}
          FROM weather_samples w
         WHERE w.celda_id = ANY(%(celdas)s)
           AND w.medido_en >= %(desde)s AND w.medido_en < %(hasta)s
           AND NOT w.es_pronostico
         ORDER BY w.celda_id, w.medido_en, w.es_reanalisis, w.emitido_en DESC
        """,
        {"celdas": celdas, "desde": desde, "hasta": hasta},
    )
    series: dict[int, dict[str, dict[datetime, float]]] = {}
    for fila in cur.fetchall():
        # `_fuente` guarda de donde salio CADA hora. No es cosmetica: de ahi se
        # arma `impactos.magnitud_fuente`, la marca que separa lo medido de lo
        # reconstruido con reanalisis, y esa marca decide si la fila sirve para
        # calibrar umbrales o solo para medir anticipacion.
        por_columna = series.setdefault(
            fila["celda_id"], {c: {} for c in columnas} | {"_fuente": {}}
        )
        hora = fila["medido_en"].replace(minute=0, second=0, microsecond=0)
        por_columna["_fuente"][hora] = fila["fuente"]
        for col in columnas:
            valor = fila[col]
            if valor is not None:
                por_columna[col][hora] = float(valor)
    return series


def fuentes_de_episodio(
    fuentes_por_hora: dict[datetime, str], desde: datetime, hasta: datetime
) -> str | None:
    """De donde salio la medicion DEL EPISODIO (no la de toda la corrida).

    Se agrega con '+' y no con la primera que aparezca: un episodio a caballo
    del borde del reanalisis toma horas de las dos y la fila tiene que decirlo
    ('era5+open-meteo'). Mismo criterio que `magnitudes_en_ventana`.
    """
    usadas = sorted({f for h, f in fuentes_por_hora.items() if desde <= h < hasta and f})
    return "+".join(usadas) or None


def _corridas_por_fuente(
    cur, fuentes: list[int], desde: datetime, hasta: datetime
) -> dict[int, list[tuple[datetime, datetime]]]:
    """Intervalos en que cada fuente vial estuvo ANDANDO. La otra mitad de la
    observabilidad, y la que decide que el reanalisis no genere negativos.

    Cobertura espacial sin liveness no alcanza: que ruta0 cubra el tramo no dice
    nada si ruta0 estuvo caida las seis horas del temporal. Y al reves: donde no
    hay ninguna corrida —todo el pasado anterior a que estas fuentes existieran,
    que es justo donde llega el reanalisis ERA5— no hay observabilidad y no hay
    negativo, por mas magnitud que haya. El limite historico de esta mitad del
    catalogo lo pone `ingestion_runs`, no `weather_samples`.

    `dry_run` afuera: una corrida que no escribio no prueba que se hubiera visto
    un hecho. `estado = 'error'` afuera por lo mismo.
    """
    if not fuentes:
        return {}
    cur.execute(
        """
        SELECT source_id, iniciada_en, coalesce(terminada_en, iniciada_en) AS terminada_en
          FROM ingestion_runs
         WHERE source_id = ANY(%(fuentes)s)
           AND estado IN ('ok', 'parcial')
           AND NOT dry_run
           AND iniciada_en < %(hasta)s
           AND coalesce(terminada_en, iniciada_en) >= %(desde)s
        """,
        {"fuentes": fuentes, "desde": desde, "hasta": hasta},
    )
    salida: dict[int, list[tuple[datetime, datetime]]] = {}
    for fila in cur.fetchall():
        salida.setdefault(fila["source_id"], []).append(
            (fila["iniciada_en"], fila["terminada_en"])
        )
    return salida


def _hechos_viales_por_tramo(
    cur, fuentes: list[int], desde: datetime, hasta: datetime, cfg: dict | None = None
) -> tuple[dict[int, list[tuple[datetime, datetime]]], dict[str, list], list]:
    """Que reporto cada fuente vial, y donde. Tres salidas, las tres necesarias.

    1. `por_tramo`: ventanas de hechos LOCALIZADOS sobre cada tramo. Un episodio
       que solape una de estas no es un negativo.
    2. `por_ruta`: hechos de fuente vial que traen `ruta` pero no se pueden
       ubicar (sin geometria y sin km, que es el caso de `vialidad_nacional`,
       con 0 de 115 observaciones georreferenciadas). Bloquean TODA su ruta: si
       DNV dice que hay un corte en la RN9 y no sabemos donde, cualquier
       "sin_impacto" sobre la RN9 en esa ventana puede ser justo ese corte.
    3. `por_fuente`: hechos viales sin ubicacion Y sin ruta (tipicamente una
       nota de `medios`). Bloquean lo que MIRA LA FUENTE QUE LOS REPORTO, o sea
       sus tramos de `tramo_vigilancia`, y no el pais entero.

       La primera version bloqueaba todo, y con tres notas de `medios` sin ruta
       la mitad negativa de una semana entera se caia a cero. Bloquear el pais
       porque un diario menciono un corte en algun lado no es prudencia: es
       tirar la unica senal que teniamos. Lo proporcionado es bloquear el area
       que esa fuente cubre — la nota habla de algun lugar de su cobertura — y
       dejar el numero a la vista en el resumen.

    Se toman los hechos de CUALQUIER estado, incluidos `desmentido` y `dudoso`:
    para descartar un negativo alcanza con que alguien haya dicho algo. Un
    "quiza paso" no es un "no paso nada".

    `fuentes` se agrega por `source_id` y NO por `sources.linaje_raiz`
    (migracion 067): no es un conteo de testigos independientes sino la lista de
    QUIEN publico el hecho, y se usa como clave para cruzarla contra
    `tramo_vigilancia` (que es por `source_id`). Colapsar por linaje aca no
    ahorraria una corroboracion mal pagada —esta consulta no calcula
    confianza—, romperia el cruce y ademas achicaria el area bloqueada: el
    espejo cubre los tramos que cubre el espejo.
    """
    if not fuentes:
        return {}, {}, {}
    radio = _radio_geom_m(cfg)
    parametros = {"fuentes": fuentes, "desde": desde, "hasta": hasta, "radio": radio}

    cur.execute(
        """
        WITH hechos AS (
            SELECT e.id, e.ruta, e.km_desde, e.km_hasta, e.geom,
                   coalesce(e.ocurrido_desde, e.primera_vez_visto)    AS ini,
                   greatest(coalesce(e.ocurrido_hasta, e.ultima_actualizacion),
                            e.primera_vez_visto)                       AS fin,
                   array_agg(DISTINCT o.source_id)                     AS fuentes
              FROM events e
              JOIN observations o ON o.event_id = e.id
             WHERE o.source_id = ANY(%(fuentes)s)
               AND coalesce(e.ocurrido_desde, e.primera_vez_visto) < %(hasta)s
               AND greatest(coalesce(e.ocurrido_hasta, e.ultima_actualizacion),
                            e.primera_vez_visto) >= %(desde)s
             GROUP BY e.id
        )
        SELECT h.id, h.ini, h.fin, h.ruta, h.fuentes,
               h.geom IS NOT NULL OR h.km_desde IS NOT NULL AS localizable,
               rv.id AS tramo_id
          FROM hechos h
          LEFT JOIN red_vial rv
            ON (h.geom IS NOT NULL AND rv.geom IS NOT NULL
                AND ST_DWithin(h.geom, rv.geom, %(radio)s))
            OR (rv.km_oficial AND h.km_desde IS NOT NULL AND rv.ruta = h.ruta
                AND coalesce(h.km_hasta, h.km_desde) >= rv.km_desde
                AND h.km_desde < rv.km_hasta)
        """,
        parametros,
    )
    por_tramo: dict[int, list[tuple[datetime, datetime]]] = {}
    por_ruta: dict[str, list[tuple[datetime, datetime]]] = {}
    por_fuente: dict[int, list[tuple[datetime, datetime]]] = {}
    for fila in cur.fetchall():
        ventana = (fila["ini"], fila["fin"])
        if fila["tramo_id"] is not None:
            por_tramo.setdefault(fila["tramo_id"], []).append(ventana)
        elif fila["ruta"]:
            por_ruta.setdefault(fila["ruta"], []).append(ventana)
        elif not fila["localizable"]:
            for sid in fila["fuentes"] or []:
                por_fuente.setdefault(sid, []).append(ventana)
    return por_tramo, por_ruta, por_fuente


# ---------------------------------------------------------------------------
# El job de la mitad negativa
# ---------------------------------------------------------------------------


def _upsert_no_impacto(cur, fila: dict) -> str:
    """Inserta o actualiza una fila negativa. IDEMPOTENTE por
    `impactos_unico_externo (tramo_id, fenomeno, desde)`.

    Mismo `WHERE` protector que la mitad positiva: nunca pisa lo que firmo un
    humano. Y `hecho_id` es NULL por construccion — no es "no se sabe", es "no
    hubo hecho", que es literalmente lo que la fila afirma.
    """
    cur.execute(
        """
        INSERT INTO impactos (tramo_id, hecho_id, fenomeno, desde, hasta,
                              magnitud, magnitud_unidad, magnitud_fuente,
                              consecuencia, origen, detalle)
        VALUES (%(tramo_id)s, NULL, %(fenomeno)s, %(desde)s, %(hasta)s,
                %(magnitud)s, %(unidad)s, %(fuente)s,
                'sin_impacto'::consecuencia_impacto, 'automatico',
                %(detalle)s::jsonb)
        ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL AND alerta_id IS NULL
        DO UPDATE SET hasta           = EXCLUDED.hasta,
                      magnitud        = EXCLUDED.magnitud,
                      magnitud_unidad = EXCLUDED.magnitud_unidad,
                      magnitud_fuente = EXCLUDED.magnitud_fuente,
                      detalle         = EXCLUDED.detalle
                WHERE impactos.origen = 'automatico'
                  AND impactos.verificado_en IS NULL
                  AND (impactos.magnitud IS DISTINCT FROM EXCLUDED.magnitud
                    OR impactos.hasta    IS DISTINCT FROM EXCLUDED.hasta)
        RETURNING (xmax = 0) AS es_nueva
        """,
        fila,
    )
    resultado = cur.fetchone()
    if resultado is None:
        return "intacta"
    return "nueva" if resultado["es_nueva"] else "actualizada"


def registrar_no_impactos(
    cur,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    cfg: dict | None = None,
    cfg_ni: dict | None = None,
    dry_run: bool = False,
    ahora: datetime | None = None,
    tramos: list[int] | None = None,
) -> dict:
    """LA MITAD NEGATIVA DEL CATALOGO: "se cruzo el umbral y NO paso nada".

    Una fila por (tramo, fenomeno, episodio) donde:
      1. se cruzo un umbral OFICIAL del SMN sobre ese tramo (magnitud),
      2. habia una fuente VIAL cubriendolo Y andando en la ventana
         (observabilidad), y
      3. ninguna fuente vial reporto nada ahi en la ventana + gracias (silencio).

    `dry_run=True` recorre todo, cuenta y no escribe: es como hay que estimar el
    volumen ANTES de llenar la tabla. `tramos` acota el universo a una lista
    concreta (util para revisar un caso o para los tests); `None` = toda la red.

    Devuelve el resumen con los DOS numeros que importan y que son igual de
    importantes: cuantas filas negativas se escribieron, y cuantos tramos
    quedaron afuera por no ser observables. El segundo es el que dice de que
    tamaño es el punto ciego del observatorio.
    """
    cfg_ni = cfg_ni or config_no_impactos()
    ahora = ahora or datetime.now(timezone.utc)
    gracia_prev = timedelta(hours=float(cfg_ni.get("gracia_previa_horas", 3)))
    gracia_post = timedelta(hours=float(cfg_ni.get("gracia_posterior_horas", 6)))
    espera = timedelta(hours=float(cfg_ni.get("espera_cierre_horas", 6)))
    tope_filas = int(cfg_ni.get("max_filas_por_corrida", 50000))
    fenomenos_cfg: dict = cfg_ni.get("fenomenos") or {}

    if hasta is None:
        hasta = ahora
    if desde is None:
        desde = hasta - timedelta(days=7)

    cur.execute(
        "SELECT count(*) AS total FROM red_vial "
        " WHERE %(tramos)s::bigint[] IS NULL OR id = ANY(%(tramos)s)",
        {"tramos": tramos},
    )
    tramos_totales = (cur.fetchone() or {}).get("total") or 0

    universo = _universo_observable(cur, cfg, tramos)
    resumen: dict = {
        "ventana": [desde.isoformat(), hasta.isoformat()],
        "tramos_totales": tramos_totales,
        "tramos_observables": len(universo),
        "tramos_excluidos_sin_observabilidad": tramos_totales - len(universo),
        "celdas": 0,
        "episodios": 0,
        "candidatos": 0,
        "filas_nuevas": 0,
        "filas_actualizadas": 0,
        "filas_intactas": 0,
        "por_fenomeno": {},
        "por_nivel": {},
        "por_region": {},
        "descartados_por_hecho": 0,
        "descartados_por_ruta_bloqueada": 0,
        "descartados_por_hecho_sin_ubicar": 0,
        "descartados_sin_fuente_andando": 0,
        "descartados_episodio_abierto": 0,
        "tope_alcanzado": False,
        "dry_run": dry_run,
    }
    if not universo:
        return resumen

    # -- fuentes viales y su liveness
    claves = list(cfg_ni.get("fuentes_viales") or [])
    cur.execute("SELECT id, clave FROM sources WHERE clave = ANY(%(c)s)", {"c": claves})
    ids_viales = [f["id"] for f in cur.fetchall()]
    corridas = _corridas_por_fuente(cur, ids_viales, desde - gracia_prev, hasta + gracia_post)

    # -- hechos reportados por esas fuentes
    hechos_tramo, hechos_ruta, hechos_fuente = _hechos_viales_por_tramo(
        cur, ids_viales, desde - gracia_prev, hasta + gracia_post, cfg
    )

    # -- series horarias observadas
    columnas = sorted({d["columna"] for d in fenomenos_cfg.values()})
    celdas = sorted({t.celda_id for t in universo.values()})
    # Se pide un margen hacia atras para que la ventana movil de 24 h de la
    # primera hora del periodo este completa y no arranque subestimada.
    margen = timedelta(hours=max((max(d["ventanas_horas"]) for d in fenomenos_cfg.values()), default=24))
    series = _series_de_celdas(cur, celdas, desde - margen, hasta, columnas)
    resumen["celdas"] = len(series)

    # -- claves de las fuentes viales, para que el `detalle` sea legible dentro
    # de seis meses sin tener que resolver ids contra `sources`.
    cur.execute("SELECT id, clave FROM sources WHERE id = ANY(%(ids)s)", {"ids": ids_viales})
    clave_de_fuente = {f["id"]: f["clave"] for f in cur.fetchall()}

    # -- episodios por "unidad": misma celda + mismo umbral => misma respuesta.
    # Sin esto se reclasificaria la misma serie una vez por tramo (hasta 20.000
    # veces la misma cuenta). Con esto, una vez por celda.
    unidades: dict[tuple, list[TramoObservable]] = {}
    for tramo in universo.values():
        unidades.setdefault(
            (tramo.celda_id, tramo.region, tramo.altitud, tramo.zonda), []
        ).append(tramo)

    limite_cierre = ahora - espera
    escritas = 0

    for (celda_id, region, altitud, zonda), tramos in unidades.items():
        por_columna = series.get(celda_id)
        if not por_columna:
            continue
        for fenomeno, datos in fenomenos_cfg.items():
            serie = por_columna.get(datos["columna"]) or {}
            if not serie:
                continue
            niveles = niveles_de_serie(
                fenomeno,
                serie,
                region,
                altitud,
                zonda,
                list(datos["ventanas_horas"]),
                datos["agregacion"],
            )
            episodios = episodios_de_niveles(
                fenomeno,
                datos["unidad"],
                [n for n in niveles if n[0] >= desde],
                hueco_maximo_horas=int(cfg_ni.get("hueco_maximo_horas", 3)),
                episodio_maximo_horas=int(cfg_ni.get("episodio_maximo_horas", 24)),
                nivel_minimo=str(cfg_ni.get("nivel_minimo", "amarillo")),
            )
            for episodio in episodios:
                if episodio.hasta + gracia_post > limite_cierre:
                    # Todavia puede aparecer un corte de este episodio: no es un
                    # negativo cerrado. Se cuenta y se vuelve a mirar mañana.
                    resumen["descartados_episodio_abierto"] += len(tramos)
                    continue
                resumen["episodios"] += 1
                ini_control = episodio.desde - gracia_prev
                fin_control = episodio.hasta + gracia_post

                for tramo in tramos:
                    resumen["candidatos"] += 1

                    # (2) observabilidad temporal: alguna fuente que cubre este
                    # tramo tiene que haber corrido dentro de la ventana.
                    if not any(
                        hay_solape(corridas.get(sid, []), ini_control, fin_control)
                        for sid in tramo.fuentes
                    ):
                        resumen["descartados_sin_fuente_andando"] += 1
                        continue

                    # (3) silencio
                    if hay_solape(hechos_tramo.get(tramo.tramo_id, []), ini_control, fin_control):
                        resumen["descartados_por_hecho"] += 1
                        continue
                    if tramo.ruta and hay_solape(
                        hechos_ruta.get(tramo.ruta, []), ini_control, fin_control
                    ):
                        resumen["descartados_por_ruta_bloqueada"] += 1
                        continue
                    # Una fuente que cubre este tramo reporto algo que no supo
                    # ubicar: puede haber sido justo aca.
                    if any(
                        hay_solape(hechos_fuente.get(sid, []), ini_control, fin_control)
                        for sid in tramo.fuentes
                    ):
                        resumen["descartados_por_hecho_sin_ubicar"] += 1
                        continue

                    if escritas >= tope_filas:
                        resumen["tope_alcanzado"] = True
                        break

                    detalle = {
                        "nivel_smn": episodio.nivel,
                        "region_smn": region,
                        "altitud": altitud,
                        "zona_smn": tramo.zona,
                        "criterio": "smn",
                        # Marca informativa, NO se uso para clasificar: en estas
                        # zonas puede haber zonda y este catalogo no lo
                        # distingue (falta humedad y direccion de viento).
                        "zona_con_zonda": zonda,
                        "ventana_umbral_horas": episodio.ventana_horas,
                        "agregacion": datos["agregacion"],
                        "celda_id": celda_id,
                        "horas_episodio": episodio.horas,
                        "horas_con_dato": episodio.horas_con_dato,
                        "pico_en": episodio.pico_en.isoformat(),
                        "episodio_truncado": episodio.truncado,
                        "ventana_control": [ini_control.isoformat(), fin_control.isoformat()],
                        "gracia_previa_horas": gracia_prev.total_seconds() / 3600,
                        "gracia_posterior_horas": gracia_post.total_seconds() / 3600,
                        "fuentes_vigilando": [
                            clave_de_fuente.get(s, s) for s in tramo.fuentes
                        ],
                        "observabilidad": "fuente vial cubriendo el tramo y con "
                                          "corrida ok dentro de la ventana",
                    }
                    if dry_run:
                        estado = "nueva"
                    else:
                        estado = _upsert_no_impacto(
                            cur,
                            {
                                "tramo_id": tramo.tramo_id,
                                "fenomeno": fenomeno,
                                "desde": episodio.desde,
                                "hasta": episodio.hasta,
                                "magnitud": episodio.magnitud,
                                "unidad": episodio.unidad,
                                "fuente": fuentes_de_episodio(
                                    por_columna.get("_fuente") or {},
                                    episodio.desde,
                                    episodio.hasta,
                                ),
                                "detalle": json.dumps(detalle, default=str),
                            },
                        )
                    escritas += 1
                    if estado == "nueva":
                        resumen["filas_nuevas"] += 1
                    elif estado == "actualizada":
                        resumen["filas_actualizadas"] += 1
                    else:
                        resumen["filas_intactas"] += 1
                    resumen["por_fenomeno"][fenomeno] = (
                        resumen["por_fenomeno"].get(fenomeno, 0) + 1
                    )
                    resumen["por_nivel"][episodio.nivel] = (
                        resumen["por_nivel"].get(episodio.nivel, 0) + 1
                    )
                    clave_region = region or "sin_region"
                    resumen["por_region"][clave_region] = (
                        resumen["por_region"].get(clave_region, 0) + 1
                    )
                if resumen["tope_alcanzado"]:
                    break
            if resumen["tope_alcanzado"]:
                break
        if resumen["tope_alcanzado"]:
            break

    if resumen["tope_alcanzado"]:
        log.warning(
            "se alcanzo el tope de %s filas por corrida: la mitad negativa quedo "
            "incompleta. Revisar umbrales/ventana antes de subirlo.",
            tope_filas,
        )
    return resumen


# ---------------------------------------------------------------------------
# Verificacion humana
# ---------------------------------------------------------------------------


def firmar_impactos_de_hecho(
    cur,
    hecho_id: int,
    consecuencia: str,
    verificado_por: str,
    nota: str | None = None,
) -> int:
    """Un humano firma que consecuencia tuvo un hecho. Devuelve filas tocadas.

    Toca TODAS las filas del hecho (una por fenomeno y tramo): el humano opina
    sobre el hecho, no sobre cada fenomeno por separado, y pedirle una respuesta
    por fila convertiria media hora de trabajo en cinco.

    `origen` pasa a `corroborado` aunque no haya cambiado la consecuencia: lo
    que distingue a una fila valiosa no es que el humano haya corregido algo,
    sino que la haya MIRADO. Una automatica confirmada vale exactamente igual
    que una corregida para calibrar.

    La escritura equivalente desde el dashboard vive en `web/lib/consultas.ts`
    (`firmarConsecuenciaDeHecho`); esta version es para el CLI y los tests.
    """
    if consecuencia not in CONSECUENCIAS:
        raise ValueError(f"consecuencia invalida: {consecuencia}")
    cur.execute(
        """
        UPDATE impactos
           SET consecuencia   = %(consecuencia)s::consecuencia_impacto,
               origen         = 'corroborado',
               verificado_por = %(por)s,
               verificado_en  = now(),
               nota           = coalesce(%(nota)s, nota)
         WHERE hecho_id = %(hecho)s
           AND EXISTS (SELECT FROM hechos_viales_evaluables e WHERE e.id = impactos.hecho_id)
        """,
        {
            "consecuencia": consecuencia,
            "por": verificado_por,
            "nota": nota,
            "hecho": hecho_id,
        },
    )
    return cur.rowcount or 0


def resumen_catalogo(cur) -> list[dict]:
    """Estado del catalogo (vista `catalogo_impactos`), para el CLI."""
    cur.execute(
        """
        SELECT fenomeno, consecuencia, filas, con_magnitud, verificadas,
               sin_hecho, magnitud_min, magnitud_max, primera, ultima
          FROM catalogo_impactos
         ORDER BY fenomeno, consecuencia
        """
    )
    return cur.fetchall()


def dias_de_catalogo(cur) -> float:
    """Dias de catalogo UTIL. El numero que dice si ya sirve para algo.

    Se cuentan solo las filas CON MAGNITUD, y ese detalle es el que hace que el
    numero sea honesto: un hecho anunciado en abril y cerrado hoy le da al
    catalogo una extension de 100 dias, pero de esos 100 dias hay medicion en
    uno solo, y una fila sin magnitud no calibra nada. Medir la extension sobre
    todas las filas mostraria "95 dias de historia" con menos de dos dias de
    dato real, que es justo la clase de numero que invita a calibrar con ruido.

    Se expone siempre en la salida del CLI, no solo cuando es malo.
    """
    cur.execute(
        "SELECT min(desde) AS primera, max(hasta) AS ultima "
        "  FROM impactos_evaluables WHERE magnitud IS NOT NULL"
    )
    fila = cur.fetchone()
    if not fila or fila["primera"] is None:
        return 0.0
    ultima = min(fila["ultima"], datetime.now(timezone.utc))
    return max(0.0, (ultima - fila["primera"]).total_seconds() / 86400.0)
