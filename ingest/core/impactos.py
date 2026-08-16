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

LO QUE ESTE MODULO **NO** HACE (todavia)
========================================
La MITAD NEGATIVA del catalogo —los casos donde se cruzo un umbral y NO paso
nada— necesita los umbrales oficiales del SMN (migracion 041), que hoy no estan.
El enganche esta documentado en `registrar_no_impactos`, sin cuerpo.

Vale la pena entender por que esa mitad importa, porque condiciona todo el
diseño de aca: el cuello de botella real no es "no sabemos cuando se corto la
ruta", es **"no sabemos a que magnitud NO paso nada"**. Un catalogo con solo la
mitad positiva son anecdotas de eventos extremos y no calibra ningun umbral:
para saber que 80 km/h cortan hacen falta las filas de los 60 que no cortaron.
Por eso `consecuencia` incluye `sin_impacto` desde el dia uno y `hecho_id` es
nullable: esas filas tienen que poder entrar sin tocar el esquema.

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
from datetime import datetime, timedelta, timezone

from core.probabilidad import reglas_por_defecto

log = logging.getLogger(__name__)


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
          FROM events e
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
    radio = _radio_geom_m(cfg)

    cur.execute(
        """
        SELECT e.id AS event_id, r.id AS tramo_id
          FROM events e
          JOIN red_vial r ON ST_DWithin(e.geom, r.geom, %(radio)s)
         WHERE e.id = ANY(%(ids)s) AND e.geom IS NOT NULL AND r.geom IS NOT NULL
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
        {"radio": radio, "ids": ids},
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


def registrar_no_impactos(cur, *args, **kwargs):  # pragma: no cover - enganche
    """LA MITAD NEGATIVA DEL CATALOGO. Enganche listo, sin implementar.

    Que tendria que hacer
    ---------------------
    Recorrer las ventanas en que sobre un tramo se CRUZO un umbral oficial del
    SMN (fenomeno + zona + nivel, migracion 041 / `config/umbrales_smn.yaml`) y
    NO hubo ningun hecho reportado sobre ese tramo, e insertar:

        consecuencia = 'sin_impacto', hecho_id = NULL,
        magnitud     = la que se midio, fenomeno = el del umbral

    El esquema ya lo admite tal cual: `impactos_unico_sin_hecho
    (tramo_id, fenomeno, desde)` es la clave de idempotencia de esta mitad.

    Por que NO se implementa ahora
    ------------------------------
    Hace falta el umbral OFICIAL, no uno inventado: sin el, "cruzo un umbral"
    seria un percentil elegido por nosotros y la calibracion resultante estaria
    midiendo nuestra propia eleccion. Los umbrales del SMN los esta ingiriendo
    otra pieza (`sources/smn/`, `config/umbrales_smn.yaml`).

    Por que importa mas que la mitad positiva
    -----------------------------------------
    El cuello de botella real no es "no sabemos cuando se corto la ruta": es
    **no sabemos a que magnitud NO paso nada**. Con solo la mitad positiva se
    miden los falsos positivos y nunca los falsos negativos, y cualquier umbral
    que se derive de ahi va a estar sesgado hacia abajo (todo parece cortar,
    porque solo se miran los casos en que corto).
    """
    raise NotImplementedError(
        "la mitad negativa del catalogo necesita los umbrales oficiales del SMN "
        "(migracion 041); ver el docstring"
    )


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
        "  FROM impactos WHERE magnitud IS NOT NULL"
    )
    fila = cur.fetchone()
    if not fila or fila["primera"] is None:
        return 0.0
    ultima = min(fila["ultima"], datetime.now(timezone.utc))
    return max(0.0, (ultima - fila["primera"]).total_seconds() / 86400.0)
