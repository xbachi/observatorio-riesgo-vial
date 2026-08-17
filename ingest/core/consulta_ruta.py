"""Cruza un ITINERARIO (lista de tramos de `red_vial`, en orden de recorrido)
con una VENTANA TEMPORAL y devuelve todo lo que lo toca, con la cadena de
evidencia. Es la pieza que le permite al sistema pasar de "el tramo 8.412 tiene
probabilidad 0,61 en las proximas 24 h" a "si salis mañana a las 6 y tardas
14 h, te vas a cruzar con esto".

===============================================================================
LA FORMA DE LA SALIDA (fijada; no cambiarla sin avisar a quien consume esto)
===============================================================================
`consultar_ruta(cur, tramos, desde, hasta, ...)` devuelve un dict con:

  tramos                  list[int]     — el itinerario, deduplicado preservando
                                           el orden de entrada.
  desde, hasta             datetime      — la ventana pedida, tal cual se recibio.
  instante_conocimiento    datetime|None — el parametro de "que sabiamos" (ver
                                           abajo). `None` en modo prospectivo.
  modo                     str           — "prospectiva" | "retrospectiva".
  amenazas                 list[dict]    — una fila por (tramo, ventana_horas)
    cuya ventana [ventana_desde, ventana_hasta] CUBRE ENTERO [desde, hasta).
    Una amenaza que solo se solapa mas no cubre el intervalo pedido NO aparece
    aca: ver `abstenciones` con tipo `ventana_no_cubre_el_intervalo`. Campos:
      tramo_id, ventana_horas, amenaza_id, calculado_en,
      ventana_desde, ventana_hasta, probabilidad, estado,
      forzada_por_cierre, cobertura_degradada, exposicion, vulnerabilidad,
      riesgo, composicion, version_reglas,
      mas_fina_para_este_tramo (bool: es la de menor ventana_horas entre las
        que cubren el intervalo para ESE tramo; la mas util para decidir).
  eventos                  list[dict]    — los HECHOS reportados (no las senales
    de clima/tasa base/etc, que no tienen `event_id`) que sostienen las
    amenazas de `amenazas`, reconstruidos TAL COMO SE VEIAN cuando el motor
    los uso (`event_revisiones`, no `events` de hoy). Campos:
      event_id, event_id_usado, event_revision_id, revision_motivo,
      conocido_desde, conocido_hasta,
      tal_como_se_veia: dict|None con tipo/severidad/estado/ruta/km_desde/
        km_hasta/confianza/probabilidad_ocurrencia/vigencia_desde/
        vigencia_hasta/ocurrido_desde/ocurrido_hasta/publicado_en/
        primera_vez_visto/ultima_actualizacion, o None si no se pudo
        reconstruir (ver abstenciones),
      evidencias: list[dict] con amenaza_id/senal/fenomeno/rol/aporte/
        observation_id/detalle — la cadena hasta la fila de origen.
  abstenciones              list[dict]   — TODO lo que la consulta NO pudo
    afirmar, con vocabulario cerrado en `tipo`:
      tramo_nunca_observado         — el tramo nunca tuvo ninguna senal
                                       (`cobertura_red.tuvo_senal = false`).
      tramo_sin_amenaza_calculada   — tuvo senal alguna vez pero no hay
                                       ninguna amenaza calculada hasta el
                                       instante consultado.
      ventana_no_cubre_el_intervalo — hay amenazas para el tramo pero ninguna
                                       cubre [desde, hasta) entero.
      riesgo_no_calculable          — la amenaza cubre pero `riesgo` es NULL
                                       (sin TMDA no hay exposicion).
      evidencia_no_sabible_en_instante — evidencia de un evento cuya revision
                                       tiene `conocido_desde > instante` o
                                       `motivo = 'backfill'`: no se puede usar
                                       sin fuga de futuro (solo en modo
                                       retrospectivo).
      evidencia_sin_revision         — el enlace a `event_revisiones` se
                                       perdio (evento borrado o reprocesado
                                       antes de la migracion 054): no hay
                                       snapshot que reconstruir.
    Cada abstencion trae `tramo_id` (puede ser `None` si es de evidencia) y un
    `detalle` en castellano para humanos, ademas de los campos propios del
    tipo.
  procedencia               dict         — de que esta hecha la respuesta:
    parametros, resolucion (ver mas abajo), cobertura_red, cobertura_degradada,
    riesgo, forzadas_por_cierre. Ver el cuerpo de la funcion para el detalle
    exacto de cada bloque.

===============================================================================
PROBLEMA 1: LAS VENTANAS SIEMPRE ARRANCAN AHORA
===============================================================================
Medido en `core/probabilidad.py`: `amenazas.desde = calculado_en` y
`amenazas.hasta = calculado_en + ventana_horas`, para las cinco ventanas
(6/12/24/72/168 h). El motor nunca emite "riesgo el martes de 6 a 12": emite
"riesgo en las proximas N horas desde ahora". Esta funcion NO arregla eso (es
una decision de producto que el usuario no tomo) — lo MIDE con
`resolucion_de_ventana`, funcion pura: dado en cuantas horas sale el viaje
(`horas_hasta_salida`) y cuanto dura (`duracion_horas`), que ventana del menu
del motor CUBRE ese intervalo y que fraccion de esa ventana es efectivamente
el viaje (el resto es "tiempo muerto" antes de salir, que la ventana igual
declara). Los numeros de la corrida real contra el corredor c1 estan en el
docstring de `ingest/tests/test_consulta_ruta.py` y en el informe entregado
junto con este modulo.

===============================================================================
PROBLEMA 2: NO PUEDE HABER FUGA DE FUTURO
===============================================================================
`instante_conocimiento` esta en la firma desde el dia uno, aunque hoy solo lo
use el modo retrospectivo (`modo = "retrospectiva"`). Con el parametro en
`None` (modo prospectivo, el uso normal: "que va a pasar en mi viaje") la
funcion lee el estado VIGENTE de la base sin restriccion adicional — no hay
"futuro" del que fugarse porque se esta consultando hacia adelante desde ahora.
Con el parametro puesto en un instante `T` (el uso que le va a dar el backtest:
"que sabiamos el martes"):
  * solo se consideran amenazas con `calculado_en <= T` (nunca la version de
    hoy de una amenaza que en `T` todavia no se habia calculado);
  * la reconstruccion de cada evento usa `amenaza_evidencia.event_revision_id`
    (migracion 054), NUNCA `events` de hoy, y descarta las revisiones con
    `motivo = 'backfill'` (proyeccion retroactiva, no un estado observado) o
    con `conocido_desde > T` — el mismo criterio que
    `core/backtest.revisiones_sabibles`. Lo que se descarta no desaparece: sale
    en `abstenciones` con tipo `evidencia_no_sabible_en_instante`, y las
    amenazas en si NO se excluyen por esto (su `probabilidad`/`estado` ya
    estaban fijados en `calculado_en`; lo que se pierde es poder narrar el
    hecho que las origino).
Esta funcion REUSA el criterio de `core/backtest.py` en vez de duplicarlo: ver
`_reconstruir_eventos`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core.probabilidad import reglas_por_defecto

# Menu de ventanas del motor si no se puede leer de `reglas_probabilidad.yaml`
# (mismo fallback que usa `core/probabilidad.calcular_amenazas`, salvo que ese
# tambien recorta a [6,12,24] — aca se listan las cinco porque el proposito de
# esta funcion es justamente medir el hueco entre ellas).
VENTANAS_DEFECTO: tuple[int, ...] = (6, 12, 24, 72, 168)


# ---------------------------------------------------------------------------
# Funciones puras (sin cursor): las que se pueden testear sin Postgres.
# ---------------------------------------------------------------------------


def cubre_intervalo(
    ventana_desde: datetime, ventana_hasta: datetime, desde: datetime, hasta: datetime
) -> bool:
    """¿[ventana_desde, ventana_hasta] contiene ENTERO a [desde, hasta)?

    No es solape: una amenaza que solo toca una punta del viaje no sirve para
    decidir nada sobre el resto. `>=`/`<=` a proposito: los bordes exactos
    cuentan como cobertura (una amenaza que termina justo cuando arranca el
    viaje SI lo cubre).
    """
    return ventana_desde <= desde and ventana_hasta >= hasta


def resolucion_de_ventana(
    ventanas_horas: list[int] | tuple[int, ...],
    horas_hasta_salida: float,
    duracion_horas: float,
) -> dict[str, Any]:
    """Que ventana del motor cubre un viaje que sale en `horas_hasta_salida` h
    desde ahora y dura `duracion_horas`, y que tan gruesa es esa respuesta.

    Como las ventanas del motor siempre arrancan en `calculado_en` (~ahora) y
    terminan en `calculado_en + ventana_horas` (ver el docstring del modulo),
    la UNICA ventana que cubre el intervalo [horas_hasta_salida,
    horas_hasta_salida + duracion_horas] es la MENOR ventana del menu tal que
    `ventana_horas >= horas_hasta_salida + duracion_horas`. Funcion pura: no
    toca la base. Sirve para razonar el problema de resolucion sin correr el
    motor, y la usa `consultar_ruta` para anotar `procedencia.resolucion`.
    """
    fin = horas_hasta_salida + duracion_horas
    candidatas = sorted(v for v in ventanas_horas if v >= fin)
    if not candidatas:
        return {
            "horas_hasta_salida": round(horas_hasta_salida, 2),
            "duracion_horas": round(duracion_horas, 2),
            "ventana_horas": None,
            "cubre": False,
            "detalle": (
                "ninguna ventana del motor llega tan lejos: la mas larga es "
                f"{max(ventanas_horas) if ventanas_horas else 0} h y el viaje "
                f"termina a las {fin:.1f} h desde ahora"
            ),
        }
    ventana = candidatas[0]
    fraccion_util = duracion_horas / ventana if ventana else None
    return {
        "horas_hasta_salida": round(horas_hasta_salida, 2),
        "duracion_horas": round(duracion_horas, 2),
        "ventana_horas": ventana,
        "cubre": True,
        # Cuanto de la ventana declarada NO es el viaje: tiempo muerto (antes de
        # salir) que la amenaza igual arrastra en su probabilidad.
        "horas_de_la_ventana_ajenas_al_viaje": round(ventana - duracion_horas, 2),
        # Que fraccion de lo que la ventana declara es realmente el viaje. Mas
        # bajo = mas grueso: la ventana de 168 h respondiendo sobre 14 h de
        # viaje da 0,083 (menos del 10% del numero es sobre el viaje).
        "fraccion_de_la_ventana_que_es_el_viaje": (
            round(fraccion_util, 4) if fraccion_util is not None else None
        ),
    }


def _snapshot(fila: dict) -> dict[str, Any]:
    """El evento TAL COMO SE VEIA, leido de `event_revisiones`. Funcion pura."""
    return {
        "tipo": fila["tipo"],
        "severidad": fila["severidad"],
        "estado": fila["estado"],
        "ruta": fila["ruta"],
        "km_desde": float(fila["km_desde"]) if fila["km_desde"] is not None else None,
        "km_hasta": float(fila["km_hasta"]) if fila["km_hasta"] is not None else None,
        "confianza": float(fila["confianza"]) if fila["confianza"] is not None else None,
        "probabilidad_ocurrencia": (
            float(fila["probabilidad_ocurrencia"])
            if fila["probabilidad_ocurrencia"] is not None
            else None
        ),
        "vigencia_desde": fila["vigencia_desde"],
        "vigencia_hasta": fila["vigencia_hasta"],
        "ocurrido_desde": fila["ocurrido_desde"],
        "ocurrido_hasta": fila["ocurrido_hasta"],
        "publicado_en": fila["publicado_en"],
        "primera_vez_visto": fila["primera_vez_visto"],
        "ultima_actualizacion": fila["ultima_actualizacion"],
    }


def _evento_base(fila: dict, snapshot: dict | None) -> dict[str, Any]:
    return {
        "event_id": fila["event_id_hoy"],
        "event_id_usado": fila["event_id_usado"],
        "event_revision_id": fila["event_revision_id"],
        "revision_motivo": fila["revision_motivo"],
        "conocido_desde": fila["conocido_desde"],
        "conocido_hasta": fila["conocido_hasta"],
        "tal_como_se_veia": snapshot,
        "evidencias": [],
    }


def reconstruir_eventos(
    filas_evidencia: list[dict],
    instante: datetime,
    incluir_backfill: bool,
    modo: str,
) -> tuple[list[dict], list[dict]]:
    """(eventos, abstenciones) a partir de filas crudas de evidencia. Funcion pura.

    Sigue EXACTAMENTE el criterio de `core/backtest.revisiones_sabibles`: en
    modo retrospectivo, una revision solo se usa si `motivo <> 'backfill'`
    (salvo `incluir_backfill`) y `conocido_desde <= instante`. En modo
    prospectivo no hay instante del que fugarse: se usa lo que la base tiene
    resuelto, sea cual sea su `motivo`.

    Las filas SIN `event_id` (senales de clima, tasa base, etc. — no nacen de
    un reporte) no producen entrada en `eventos`: no son hechos, son series de
    medicion o juicio propio, y ya viajan en el desglose de `amenazas`.
    """
    eventos: dict[Any, dict] = {}
    abstenciones: list[dict] = []

    for fila in filas_evidencia:
        if fila["event_id_hoy"] is None:
            continue

        if fila["event_revision_id"] is None:
            abstenciones.append(
                {
                    "tipo": "evidencia_sin_revision",
                    "tramo_id": fila["tramo_id"],
                    "ventana_horas": fila["ventana_horas"],
                    "amenaza_id": fila["amenaza_id"],
                    "event_id": fila["event_id_hoy"],
                    "detalle": (
                        "el enlace a event_revisiones se perdio (evento "
                        "borrado o reprocesado antes de la migracion 054): "
                        "no se puede reconstruir que version uso el motor"
                    ),
                }
            )
            clave = ("sin_revision", fila["event_id_hoy"])
            eventos.setdefault(clave, _evento_base(fila, snapshot=None))
        else:
            sabible = modo == "prospectiva" or (
                (incluir_backfill or fila["revision_motivo"] != "backfill")
                and fila["conocido_desde"] <= instante
            )
            if not sabible:
                motivo = (
                    "backfill"
                    if fila["revision_motivo"] == "backfill"
                    else "del_futuro"
                )
                detalle = (
                    "la revision es una proyeccion retroactiva (backfill de la "
                    "migracion 053), no un estado observado en ese momento"
                    if motivo == "backfill"
                    else (
                        f"la revision empieza a conocerse en "
                        f"{fila['conocido_desde'].isoformat()}, posterior al "
                        f"instante consultado {instante.isoformat()}"
                    )
                )
                abstenciones.append(
                    {
                        "tipo": "evidencia_no_sabible_en_instante",
                        "tramo_id": fila["tramo_id"],
                        "ventana_horas": fila["ventana_horas"],
                        "amenaza_id": fila["amenaza_id"],
                        "event_id": fila["event_id_hoy"],
                        "event_revision_id": fila["event_revision_id"],
                        "motivo": motivo,
                        "detalle": detalle,
                    }
                )
                continue
            clave = fila["event_revision_id"]
            eventos.setdefault(clave, _evento_base(fila, snapshot=_snapshot(fila)))

        eventos[clave]["evidencias"].append(
            {
                "amenaza_id": fila["amenaza_id"],
                "tramo_id": fila["tramo_id"],
                "ventana_horas": fila["ventana_horas"],
                "senal": fila["senal"],
                "fenomeno": fila["fenomeno"],
                "rol": fila["rol"],
                "aporte": float(fila["aporte"]) if fila["aporte"] is not None else None,
                "observation_id": fila["observation_id"],
                "detalle": fila["detalle"],
            }
        )

    return list(eventos.values()), abstenciones


# ---------------------------------------------------------------------------
# Lectura (necesitan cursor)
# ---------------------------------------------------------------------------


def _amenazas_vigentes_en(cur, tramos: list[int], instante: datetime) -> list[dict]:
    """La ultima amenaza de cada (tramo, ventana_horas) con `calculado_en <= instante`.

    Es el equivalente de la vista `amenazas_vigentes` pero:
      (a) acotado a los tramos del itinerario, y
      (b) resuelto contra `instante` y no contra "la ultima corrida en
          absoluto" — asi sirve tanto para prospectiva (instante = ahora) como
          para retrospectiva (instante = T). No se usa `amenazas_vigentes`
          porque esa vista quedo congelada en la lista de columnas de la
          migracion 056 y no incluye `composicion`/`cobertura_degradada`
          (agregadas por 061/072 sin un `CREATE OR REPLACE` posterior): leer
          `amenazas` directo es ademas la unica forma de no perder esas
          columnas.
    """
    if not tramos:
        return []
    cur.execute(
        """
        SELECT DISTINCT ON (tramo_id, ventana_horas)
               id, tramo_id, ventana_horas, calculado_en, desde, hasta,
               probabilidad, estado::text AS estado, forzada_por_cierre,
               version_reglas, exposicion, vulnerabilidad, riesgo,
               composicion, cobertura_degradada
          FROM amenazas
         WHERE tramo_id = ANY(%(tramos)s) AND calculado_en <= %(instante)s
         ORDER BY tramo_id, ventana_horas, calculado_en DESC
        """,
        {"tramos": tramos, "instante": instante},
    )
    return cur.fetchall()


def _cobertura_de_tramos(cur, tramos: list[int]) -> dict[int, dict]:
    """`{tramo_id: fila de cobertura_red}` para los tramos del itinerario.

    De aca sale `tuvo_senal` (el 82,7 % de la red sin ninguna fuente que la
    observe) y `km_oficial`/`tiene_tmda` (por que `riesgo` es NULL: sin
    progresiva oficial no hay como cruzar el TMDA).
    """
    if not tramos:
        return {}
    cur.execute(
        """
        SELECT tramo_id, ruta, km_desde, km_hasta, provincia, jurisdiccion,
               km_oficial, tiene_tmda, tuvo_senal, eventos_cerca,
               amenazas_calculadas, amenazas_no_info, ultima_amenaza
          FROM cobertura_red
         WHERE tramo_id = ANY(%(tramos)s)
        """,
        {"tramos": tramos},
    )
    return {f["tramo_id"]: f for f in cur.fetchall()}


def _evidencia_de(cur, amenaza_ids: list[int]) -> list[dict]:
    """Evidencia cruda de un conjunto de amenazas, con el evento TAL COMO SE VEIA.

    El JOIN a `event_revisiones` es por `amenaza_evidencia.event_revision_id`
    (migracion 054) y NUNCA por `event_id` contra `events`: es exactamente la
    diferencia que evita la fuga de futuro (ver el docstring del modulo).
    `r.*` sale NULL para las senales que no nacen de un reporte (clima, tasa
    base): esas filas tienen `event_id IS NULL` desde que las escribe
    `core/probabilidad._persistir`.
    """
    if not amenaza_ids:
        return []
    cur.execute(
        """
        SELECT ae.id AS evidencia_id, ae.amenaza_id, a.tramo_id, a.ventana_horas,
               ae.senal, ae.fenomeno, ae.rol, ae.aporte, ae.detalle,
               ae.event_id AS event_id_hoy, ae.observation_id,
               ae.event_revision_id,
               r.event_id AS event_id_usado, r.motivo::text AS revision_motivo,
               r.conocido_desde, r.conocido_hasta,
               r.tipo::text AS tipo, r.severidad::text AS severidad,
               r.estado::text AS estado, r.ruta, r.km_desde, r.km_hasta,
               r.confianza, r.probabilidad_ocurrencia,
               r.vigencia_desde, r.vigencia_hasta, r.ocurrido_desde,
               r.ocurrido_hasta, r.publicado_en, r.primera_vez_visto,
               r.ultima_actualizacion
          FROM amenaza_evidencia ae
          JOIN amenazas a ON a.id = ae.amenaza_id
          LEFT JOIN event_revisiones r ON r.id = ae.event_revision_id
         WHERE ae.amenaza_id = ANY(%(ids)s)
        """,
        {"ids": amenaza_ids},
    )
    return cur.fetchall()


# ---------------------------------------------------------------------------
# La consulta
# ---------------------------------------------------------------------------


def consultar_ruta(
    cur,
    tramos: list[int],
    desde: datetime,
    hasta: datetime,
    *,
    instante_conocimiento: datetime | None = None,
    incluir_backfill: bool = False,
    cfg: dict | None = None,
) -> dict[str, Any]:
    """Cruza un itinerario con una ventana temporal. Ver el docstring del modulo
    para la forma exacta de la salida.

    Args:
        cur: cursor de psycopg (dict_row) ya abierto.
        tramos: ids de `red_vial`, en orden de recorrido. No vacio.
        desde, hasta: la ventana del viaje. `timestamptz` (con tzinfo).
        instante_conocimiento: `None` (defecto) = modo PROSPECTIVO, "que se
            sabe ahora sobre el viaje". Un instante concreto = modo
            RETROSPECTIVO, "que se sabia en ese momento" (el uso que le da el
            backtest). Ver la seccion "PROBLEMA 2" del docstring del modulo.
        incluir_backfill: solo tiene efecto en modo retrospectivo. `True` es
            la CONTRAPRUEBA de `core/backtest.py` (medir cuanto miente incluir
            las revisiones backfill), no un modo de uso.
        cfg: reglas de `reglas_probabilidad.yaml` ya cargadas; si no se pasa,
            se cargan (para leer `ventanas_horas`, el menu del motor).

    Raises:
        ValueError: `tramos` vacio, `hasta <= desde`, o algun datetime sin
            tzinfo (el proyecto es `timestamptz` en todos lados; un naive
            comparado contra columnas timestamptz falla en Postgres de forma
            confusa, mejor fallar rapido y claro aca).
    """
    if not tramos:
        raise ValueError("`tramos` no puede estar vacío: no hay itinerario que consultar")
    for nombre, valor in (("desde", desde), ("hasta", hasta)):
        if valor.tzinfo is None:
            raise ValueError(f"`{nombre}` tiene que ser timestamptz (con tzinfo)")
    if hasta <= desde:
        raise ValueError("`hasta` tiene que ser posterior a `desde`")
    if instante_conocimiento is not None and instante_conocimiento.tzinfo is None:
        raise ValueError("`instante_conocimiento` tiene que ser timestamptz (con tzinfo)")

    cfg = cfg if cfg is not None else reglas_por_defecto()
    ventanas_disponibles = sorted(
        int(v) for v in (cfg.get("ventanas_horas") or VENTANAS_DEFECTO)
    )

    modo = "retrospectiva" if instante_conocimiento is not None else "prospectiva"
    instante = instante_conocimiento or datetime.now(timezone.utc)

    tramos_unicos = list(dict.fromkeys(tramos))
    orden = {t: i for i, t in enumerate(tramos_unicos)}

    vigentes = _amenazas_vigentes_en(cur, tramos_unicos, instante)
    por_tramo: dict[int, list[dict]] = {}
    for fila in vigentes:
        por_tramo.setdefault(fila["tramo_id"], []).append(fila)

    cobertura = _cobertura_de_tramos(cur, tramos_unicos)

    amenazas_salida: list[dict] = []
    abstenciones: list[dict] = []
    cubren_ids: list[int] = []

    for tramo_id in tramos_unicos:
        filas = por_tramo.get(tramo_id, [])
        if not filas:
            cob = cobertura.get(tramo_id)
            nunca_observado = not (cob and cob["tuvo_senal"])
            abstenciones.append(
                {
                    "tipo": (
                        "tramo_nunca_observado"
                        if nunca_observado
                        else "tramo_sin_amenaza_calculada"
                    ),
                    "tramo_id": tramo_id,
                    "detalle": (
                        "ninguna fuente aporto nunca una señal a este tramo: "
                        "no es un tramo tranquilo, es un tramo que nadie mira"
                        if nunca_observado
                        else (
                            "el tramo tuvo señal alguna vez pero no hay ninguna "
                            f"amenaza calculada hasta {instante.isoformat()}"
                        )
                    ),
                }
            )
            continue

        cubren = [
            f for f in filas if cubre_intervalo(f["desde"], f["hasta"], desde, hasta)
        ]
        if not cubren:
            mejor = max(filas, key=lambda f: f["ventana_horas"])
            horas_sin_cubrir = max(
                0.0, (hasta - mejor["hasta"]).total_seconds() / 3600.0
            )
            abstenciones.append(
                {
                    "tipo": "ventana_no_cubre_el_intervalo",
                    "tramo_id": tramo_id,
                    "ventanas_vigentes_horas": sorted(
                        f["ventana_horas"] for f in filas
                    ),
                    "mayor_ventana_disponible_horas": mejor["ventana_horas"],
                    "mayor_ventana_hasta": mejor["hasta"],
                    "horas_sin_cubrir": round(horas_sin_cubrir, 2),
                    "detalle": (
                        "ninguna ventana calculada para este tramo cubre "
                        f"[{desde.isoformat()}, {hasta.isoformat()}); la mas "
                        f"amplia ({mejor['ventana_horas']} h) llega hasta "
                        f"{mejor['hasta'].isoformat()}"
                    ),
                }
            )
            continue

        ventana_minima = min(f["ventana_horas"] for f in cubren)
        for fila in sorted(cubren, key=lambda f: f["ventana_horas"]):
            cubren_ids.append(fila["id"])
            riesgo = float(fila["riesgo"]) if fila["riesgo"] is not None else None
            if riesgo is None:
                cob = cobertura.get(tramo_id) or {}
                motivo_riesgo = (
                    "sin_progresiva_oficial"
                    if not cob.get("km_oficial")
                    else "sin_estacion_tmda"
                )
                abstenciones.append(
                    {
                        "tipo": "riesgo_no_calculable",
                        "tramo_id": tramo_id,
                        "ventana_horas": fila["ventana_horas"],
                        "amenaza_id": fila["id"],
                        "motivo": motivo_riesgo,
                        "detalle": (
                            "sin exposición (TMDA) no hay riesgo calculable: la "
                            "probabilidad de corte sigue siendo válida, lo que "
                            "no se puede afirmar es cuánto importa ese corte"
                        ),
                    }
                )
            amenazas_salida.append(
                {
                    "tramo_id": tramo_id,
                    "ventana_horas": fila["ventana_horas"],
                    "amenaza_id": fila["id"],
                    "calculado_en": fila["calculado_en"],
                    "ventana_desde": fila["desde"],
                    "ventana_hasta": fila["hasta"],
                    "probabilidad": float(fila["probabilidad"]),
                    "estado": fila["estado"],
                    "forzada_por_cierre": fila["forzada_por_cierre"],
                    "cobertura_degradada": fila["cobertura_degradada"],
                    "exposicion": (
                        float(fila["exposicion"])
                        if fila["exposicion"] is not None
                        else None
                    ),
                    "vulnerabilidad": (
                        float(fila["vulnerabilidad"])
                        if fila["vulnerabilidad"] is not None
                        else None
                    ),
                    "riesgo": riesgo,
                    "composicion": fila["composicion"],
                    "version_reglas": fila["version_reglas"],
                    "mas_fina_para_este_tramo": fila["ventana_horas"] == ventana_minima,
                }
            )

    eventos_salida: list[dict] = []
    if cubren_ids:
        filas_evidencia = _evidencia_de(cur, cubren_ids)
        eventos_salida, abstenciones_evidencia = reconstruir_eventos(
            filas_evidencia, instante, incluir_backfill, modo
        )
        abstenciones.extend(abstenciones_evidencia)

    amenazas_salida.sort(key=lambda f: (orden[f["tramo_id"]], f["ventana_horas"]))
    abstenciones.sort(key=lambda f: orden.get(f.get("tramo_id"), len(orden)))

    horas_hasta_salida = (desde - instante).total_seconds() / 3600.0
    duracion_horas = (hasta - desde).total_seconds() / 3600.0
    resolucion = resolucion_de_ventana(
        ventanas_disponibles, horas_hasta_salida, duracion_horas
    )

    nunca_observados = [
        t for t in tramos_unicos if not (cobertura.get(t) or {}).get("tuvo_senal")
    ]
    degradadas = [a for a in amenazas_salida if a["cobertura_degradada"]]
    riesgo_null = [a for a in amenazas_salida if a["riesgo"] is None]
    forzadas = [a for a in amenazas_salida if a["forzada_por_cierre"]]

    procedencia = {
        "parametros": {
            "tramos": tramos_unicos,
            "desde": desde,
            "hasta": hasta,
            "instante_conocimiento": instante_conocimiento,
            "modo": modo,
            "incluir_backfill": incluir_backfill,
            "ventanas_disponibles_horas": ventanas_disponibles,
        },
        # Problema 1 (resolucion): ver el docstring del modulo.
        "resolucion": resolucion,
        # El 82,7 % de la red sin ninguna fuente que la observe: un tramo del
        # itinerario sin amenaza puede ser ese tramo, y no uno tranquilo.
        "cobertura_red": {
            "tramos_consultados": len(tramos_unicos),
            "tramos_nunca_observados": len(nunca_observados),
            "pct_nunca_observados": (
                round(100.0 * len(nunca_observados) / len(tramos_unicos), 1)
                if tramos_unicos
                else None
            ),
            "detalle_nunca_observados": nunca_observados,
        },
        # `cobertura_degradada` NO cambia el estado ni la probabilidad (ver
        # migracion 072): declara que al menos una fuente detras del numero
        # esta ciega. Tiene que poder verse sin tener que recorrer `amenazas`.
        "cobertura_degradada": {
            "amenazas_afectadas": len(degradadas),
            "de_total_cubriendo": len(amenazas_salida),
            "detalle": [
                {"tramo_id": a["tramo_id"], "ventana_horas": a["ventana_horas"]}
                for a in degradadas
            ],
        },
        "riesgo": {
            "amenazas_sin_riesgo": len(riesgo_null),
            "de_total_cubriendo": len(amenazas_salida),
        },
        # Una amenaza forzada por cierre NO es una prediccion del motor: es la
        # republicacion de un cierre que una autoridad ya anuncio. Se distingue
        # aca ademas del campo por-amenaza para que un consumidor apurado no
        # confunda las dos cosas al mirar solo el resumen.
        "forzadas_por_cierre": {
            "cantidad": len(forzadas),
            "detalle": [
                {
                    "tramo_id": a["tramo_id"],
                    "ventana_horas": a["ventana_horas"],
                    "probabilidad": a["probabilidad"],
                }
                for a in forzadas
            ],
        },
    }

    return {
        "tramos": tramos_unicos,
        "desde": desde,
        "hasta": hasta,
        "instante_conocimiento": instante_conocimiento,
        "modo": modo,
        "amenazas": amenazas_salida,
        "eventos": eventos_salida,
        "abstenciones": abstenciones,
        "procedencia": procedencia,
    }
