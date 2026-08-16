"""Backtest del motor de amenazas contra el catalogo de impactos.

QUE PREGUNTA CONTESTA
=====================
Para cada amenaza en WATCH o peor: ¿aparecio despues un impacto de
`restriccion` o peor sobre ese tramo, dentro de la ventana que la amenaza
declaraba? De ahi salen precision y recall por ventana, por fenomeno y por
region del SMN.

Hasta ahora esto no se podia hacer, y no por falta de ganas: faltaban las
cuatro piezas que aparecieron recien.

  * `amenazas.calculado_en` (030)              — cuando se emitio la inferencia.
  * `event_revisiones` (053)                   — como se veia un evento en T.
  * `amenaza_evidencia.event_revision_id` (054)— que version uso el motor.
  * `impactos` (043 + la mitad negativa)       — que paso despues.

TRES RESULTADOS QUE NO SON EL MISMO
===================================
Mezclarlos es la forma mas comun de publicar un numero espectacular y falso.

  * DETECCION  — ¿supimos que el hecho EXISTIA, y a tiempo? Es una propiedad de
                 la INGESTA, no del motor. Se mide preguntando, en el instante
                 en que arranco el impacto, si ya habia alguna revision no
                 `backfill` del evento que lo produjo.
  * PREDICCION — ¿anticipamos que iba a afectar ESE TRAMO? Es el recall del
                 motor: existia una amenaza WATCH+ sobre el tramo, emitida
                 ANTES del inicio del impacto, cuya ventana lo cubria.
  * ACIERTO    — de las amenazas que emitimos, ¿cuantas terminaron en un
                 impacto real? Es la precision.

Una ingesta perfecta con un motor inutil da deteccion 1 y prediccion 0. Un
motor que grita en todos los tramos da prediccion 1 y acierto 0.

LA REGLA QUE HACE HONESTO UN BACKTEST
=====================================
Solo vale lo que era SABIBLE en el instante simulado:

  * clima: `capturado_en <= T` y `emitido_en <= T`. Una muestra bajada despues
    de la decision no estaba disponible cuando se decidio.
  * eventos: revisiones con `conocido_desde <= T` **y `motivo <> 'backfill'`**.

La segunda condicion es la que mas duele y la que mas importa. Las revisiones
`backfill` las escribio la migracion 053 proyectando hacia atras el estado de
HOY de cada evento: dicen que a las 3 de la mañana ya sabiamos todo lo que
sabemos ahora. Si el backtest no las excluye, va a informar que anticipamos
maravillosamente cosas que en realidad ya habian pasado. Por eso se excluyen
siempre y el numero de amenazas que se caen al excluirlas se REPORTA: es la
medida de cuanto de la historia todavia no es historia de verdad.

CUANDO NO SE PUEDE, SE BLOQUEA (no se aclara)
=============================================
Con pocos dias de historia el resultado esperado es "no calculable", y eso es
un resultado, no un error. Pero **decirlo en un mensaje no alcanza**: un
`precision: 0.62` acompanado de una nota al pie se copia a una planilla sin la
nota. Por eso la metrica misma es `None` y viene con una lista de motivos
MACHINE-READABLE (`motivos`, vocabulario cerrado en `MOTIVOS`). La diferencia no
es de estilo: es la diferencia entre "el sistema dice que no sabe" y "el sistema
no puede mentir".

Cuando la metrica esta bloqueada se publica igual la cuenta cruda, pero con el
nombre de lo que realmente es —una COTA— y en el sentido correcto, que no es el
mismo para las dos:

  * `precision_cota_inferior`  — con el corpus incompleto, una amenaza contada
    como fallada puede haber pegado en un impacto que nadie registro. La
    precision real solo puede ser MAYOR.
  * `recall_cota_superior`     — los impactos que no registramos son
    justamente los que no anticipamos. El recall real solo puede ser MENOR.

LA COMPLETITUD DEL CORPUS ES UNA AFIRMACION, NO UNA INFERENCIA
==============================================================
El recall pregunta "de lo que paso, cuanto habiamos avisado". El denominador es
"lo que paso" y lo unico que tenemos es "lo que REGISTRAMOS que paso". Si nadie
firmo que el catalogo esta completo para el periodo, no se puede distinguir "no
paso" de "no lo registramos", y no hay recall.

Eso NO se puede deducir de los datos: "hay muchas filas" no es completitud y
"hay filas todos los dias" tampoco. Es una afirmacion sobre el MUNDO, no sobre
la tabla. Vive en `afirmaciones_completitud` (migracion 061), con `afirmado_por`
NOT NULL y un CHECK que impide que el propio sistema firme por si mismo. Hoy la
tabla esta vacia y eso es lo correcto: nadie salio a verificar nada todavia.

`calculable = false` con sus motivos es una salida legitima y se persiste igual
en `backtest_corridas`: la serie de intentos fallidos es lo que despues muestra
a partir de que semana los numeros empezaron a significar algo.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

# Escala ordinal de `consecuencia_impacto`. El corte de verdad de campo es
# `restriccion`: por debajo (`precaucion`) el camion pasa igual, y contar eso
# como acierto inflaria la precision con hechos que no cambian ninguna decision.
CONSECUENCIA_MINIMA = "restriccion"
ORDEN_CONSECUENCIA = {
    "sin_impacto": 0,
    "precaucion": 1,
    "restriccion": 2,
    "corte_parcial": 3,
    "corte_total": 4,
}

# Estados de amenaza que cuentan como "el sistema aviso". INFO no avisa: es la
# tasa base que el motor le pone a cualquier tramo.
ESTADOS_AVISO = ("WATCH", "WARNING", "CRITICAL")

# Minimos por debajo de los cuales los numeros son ruido. No son de gusto:
#   * 42 dias es el mismo umbral que ya usa `cli.py impactos` para decir que el
#     catalogo no calibra nada todavia (seis semanas).
#   * 30 impactos de verdad de campo es el piso para que una proporcion tenga un
#     intervalo de confianza mas angosto que el propio efecto que se quiere ver.
DIAS_MINIMOS = 42
IMPACTOS_MINIMOS = 30

# Tolerancia al comparar la ventana de la amenaza con la del impacto. Misma
# gracia que usa la mitad negativa del catalogo, por el mismo motivo: el hecho
# se reporta despues de ocurrir.
GRACIA_HORAS = 6

# ---------------------------------------------------------------------------
# VOCABULARIO CERRADO DE MOTIVOS
# ---------------------------------------------------------------------------
# Enums y no frases: el consumidor tiene que poder ramificar sobre esto sin
# parsear castellano. La frase para humanos se arma con `GLOSA_MOTIVO` y va
# aparte; si algun dia se reescribe la frase, el codigo que decide no se entera.
MOTIVOS = (
    "historia_insuficiente",
    "verdad_de_campo_insuficiente",
    "sin_verdad_firmada_por_humano",
    "completitud_del_corpus_no_afirmada",
    "completitud_del_corpus_negada",
    "sin_denominador",
)

GLOSA_MOTIVO = {
    "historia_insuficiente":
        "no hay suficientes dias de historia de amenazas para que una "
        "proporcion deje de ser ruido",
    "verdad_de_campo_insuficiente":
        "no hay suficientes impactos de restriccion o peor en la ventana",
    "sin_verdad_firmada_por_humano":
        "ningun impacto de la ventana lo firmo un humano: la verdad de campo es "
        "derivacion automatica y hereda los errores de la fuente",
    "completitud_del_corpus_no_afirmada":
        "nadie afirmo que el catalogo de impactos este completo para este "
        "periodo, asi que no se puede distinguir 'no paso' de 'no lo registramos'",
    "completitud_del_corpus_negada":
        "hay una afirmacion humana que dice que el catalogo NO esta completo "
        "para este periodo",
    "sin_denominador":
        "no hay denominador: la proporcion no existe",
}

# Motivos que excluyen una fila de verdad de campo del denominador. Salen CON la
# fila, no se descartan en silencio: una fila que no entra al calculo es una
# decision del backtest y tiene que poder auditarse.
MOTIVOS_EXCLUSION = (
    "consecuencia_bajo_umbral",
    "negativo_declarado",
    "sin_ventana_temporal",
    "sin_tramo",
)


# ---------------------------------------------------------------------------
# Lo que era sabible en el instante T
# ---------------------------------------------------------------------------


def revisiones_sabibles(
    cur, event_ids: list[int], instante: datetime, incluir_backfill: bool = False
) -> dict[int, dict]:
    """Como se veia cada evento EN EL INSTANTE `instante`. Punto en el tiempo real.

    Devuelve `{event_id: revision}` con la revision vigente en ese momento
    (`conocido_desde <= T < conocido_hasta`), o la ultima anterior si la
    historia esta abierta.

    `incluir_backfill=False` (el default y el unico modo honesto) descarta las
    revisiones que escribio la migracion 053 proyectando el estado de hoy hacia
    atras. Se deja el interruptor para poder MEDIR la diferencia, que es el
    numero que dice cuanto del backtest es todavia ilusion.
    """
    if not event_ids:
        return {}
    condiciones = ["r.event_id = ANY(%(ids)s)", "r.conocido_desde <= %(t)s"]
    if not incluir_backfill:
        condiciones.append("r.motivo <> 'backfill'")
    cur.execute(
        f"""
        SELECT DISTINCT ON (r.event_id)
               r.id, r.event_id, r.motivo::text AS motivo, r.conocido_desde,
               r.conocido_hasta, r.tipo::text AS tipo, r.estado::text AS estado,
               r.severidad::text AS severidad, r.confianza, r.cantidad_fuentes,
               r.ocurrido_desde, r.ocurrido_hasta, r.primera_vez_visto
          FROM event_revisiones r
         WHERE {' AND '.join(condiciones)}
         ORDER BY r.event_id, r.conocido_desde DESC
        """,
        {"ids": event_ids, "t": instante},
    )
    return {f["event_id"]: f for f in cur.fetchall()}


def clima_sabible(
    cur,
    celda_id: int,
    desde: datetime,
    hasta: datetime,
    instante: datetime,
) -> list[dict]:
    """Muestras de clima que YA ESTABAN disponibles en `instante`.

    Los dos filtros son distintos y hacen falta los dos:
      * `capturado_en <= T`: la fila existia en nuestra base.
      * `emitido_en <= T`: el pronostico ya lo habia publicado el proveedor.

    Sin el segundo entraria un pronostico emitido despues de la decision aunque
    lo hayamos bajado tarde, que es exactamente la fuga de futuro que hace que
    un backtest se vea espectacular.
    """
    cur.execute(
        """
        SELECT DISTINCT ON (medido_en)
               medido_en, fuente, precipitacion_mm, rafaga_kmh, nieve_cm,
               visibilidad_m, temperatura_c, emitido_en, capturado_en
          FROM weather_samples
         WHERE celda_id = %(celda)s
           AND medido_en >= %(desde)s AND medido_en < %(hasta)s
           AND capturado_en <= %(t)s AND emitido_en <= %(t)s
         ORDER BY medido_en, es_reanalisis, emitido_en DESC
        """,
        {"celda": celda_id, "desde": desde, "hasta": hasta, "t": instante},
    )
    return cur.fetchall()


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


def _leer_amenazas(cur, desde: datetime, hasta: datetime) -> list[dict]:
    cur.execute(
        """
        SELECT a.id, a.tramo_id, a.ventana_horas, a.calculado_en, a.desde, a.hasta,
               a.estado::text AS estado, a.probabilidad
          FROM amenazas a
         WHERE a.estado = ANY(%(estados)s::estado_amenaza[])
           AND a.calculado_en >= %(desde)s AND a.calculado_en < %(hasta)s
         ORDER BY a.calculado_en
        """,
        {"estados": list(ESTADOS_AVISO), "desde": desde, "hasta": hasta},
    )
    return cur.fetchall()


def _auditar_evidencia(cur, desde: datetime, hasta: datetime) -> dict[int, dict]:
    """Por amenaza: en que evidencia se apoyo y si esa evidencia era sabible.

    Tres cosas que hay que poder separar:
      * `con_revision`  — evidencia de evento (la que se puede fechar).
      * `backfill`      — cuantas de esas revisiones son proyecciones de hoy.
      * `del_futuro`    — revisiones cuyo `conocido_desde` es POSTERIOR al
                          `calculado_en` de la amenaza. Deberia ser 0 siempre;
                          si no lo es, hay una fuga de futuro en el motor y el
                          backtest tiene que gritarlo en vez de promediarla.
    """
    cur.execute(
        """
        SELECT ae.amenaza_id,
               count(*)                                                    AS evidencias,
               count(ae.event_revision_id)                                 AS con_revision,
               count(*) FILTER (WHERE r.motivo = 'backfill')               AS backfill,
               count(*) FILTER (WHERE r.motivo <> 'backfill')              AS reales,
               count(*) FILTER (WHERE r.conocido_desde > a.calculado_en)   AS del_futuro,
               array_agg(DISTINCT ae.fenomeno)
                   FILTER (WHERE ae.fenomeno IS NOT NULL)                  AS fenomenos,
               array_agg(DISTINCT ae.senal)                                AS senales
          FROM amenaza_evidencia ae
          JOIN amenazas a ON a.id = ae.amenaza_id
          LEFT JOIN event_revisiones r ON r.id = ae.event_revision_id
         WHERE a.estado = ANY(%(estados)s::estado_amenaza[])
           AND a.calculado_en >= %(desde)s AND a.calculado_en < %(hasta)s
         GROUP BY ae.amenaza_id
        """,
        {"estados": list(ESTADOS_AVISO), "desde": desde, "hasta": hasta},
    )
    return {f["amenaza_id"]: f for f in cur.fetchall()}


def _leer_impactos(cur, desde: datetime, hasta: datetime) -> list[dict]:
    """Verdad de campo: los impactos de `restriccion` o peor.

    Se leen TODOS los origenes (`automatico` incluido) pero se cuenta aparte
    cuantos firmo un humano: solo esos son verdad de campo de verdad, el resto
    hereda los errores de la fuente. La distincion va al resumen y no se
    esconde en un promedio.
    """
    cur.execute(
        """
        SELECT i.id, i.tramo_id, i.hecho_id, i.fenomeno, i.desde, i.hasta,
               i.consecuencia::text AS consecuencia, i.origen::text AS origen,
               i.verificado_en IS NOT NULL AS verificado,
               -- La NATURALEZA del hecho, que es el eje causal. `fenomeno` no
               -- lo es: la mitad positiva escribe una fila por cada fenomeno
               -- MEDIDO en la ventana (lluvia, rafaga, nieve, visibilidad,
               -- temperatura), no por el que causo el corte. Ver el comentario
               -- del desglose en `correr`.
               i.detalle->>'tipo_evento' AS tipo_hecho,
               z.region AS region
          FROM impactos i
          LEFT JOIN tramo_zona_smn tz ON tz.tramo_id = i.tramo_id AND tz.principal
          LEFT JOIN zonas_smn z ON z.id_smn = tz.zona_id
         WHERE i.desde < %(hasta)s AND i.hasta >= %(desde)s
         ORDER BY i.desde
        """,
        {"desde": desde, "hasta": hasta},
    )
    return cur.fetchall()


def agrupar_en_episodios(filas: list[dict]) -> list[dict]:
    """De filas de `impactos` a EPISODIOS de verdad de campo. Funcion pura.

    Sin esto el denominador del recall miente, y por bastante: la mitad positiva
    del catalogo escribe UNA FILA POR FENOMENO (lluvia, rafaga, nieve,
    visibilidad, temperatura_min) para el mismo (hecho, tramo). Un solo corte de
    ruta aparece cinco veces y cuenta como cinco impactos que habia que
    anticipar. En la corrida real eso convertia 311 episodios en 1.545
    "impactos".

    Un episodio es un (tramo, hecho): la unidad sobre la que el motor podia
    avisar. Se queda con la consecuencia mas grave, la ventana mas amplia y el
    conjunto de fenomenos medidos, que es lo que despues abre el desglose.

    Las filas negativas (`hecho_id IS NULL`) no se agrupan: cada una es su
    propio episodio, con clave (tramo, fenomeno, desde).
    """
    grupos: dict[tuple, dict] = {}
    for f in filas:
        clave = (
            ("hecho", f["tramo_id"], f["hecho_id"])
            if f["hecho_id"] is not None
            else ("sin_hecho", f["tramo_id"], f["fenomeno"], f["desde"])
        )
        ep = grupos.get(clave)
        if ep is None:
            grupos[clave] = {
                "tramo_id": f["tramo_id"],
                "hecho_id": f["hecho_id"],
                "desde": f["desde"],
                "hasta": f["hasta"],
                "consecuencia": f["consecuencia"],
                "region": f["region"],
                "tipo_hecho": f["tipo_hecho"],
                "fenomenos": {f["fenomeno"]},
                "verificado": f["verificado"],
            }
            continue
        ep["desde"] = min(ep["desde"], f["desde"])
        ep["hasta"] = max(ep["hasta"], f["hasta"])
        if ORDEN_CONSECUENCIA.get(f["consecuencia"], 0) > ORDEN_CONSECUENCIA.get(
            ep["consecuencia"], 0
        ):
            ep["consecuencia"] = f["consecuencia"]
        ep["fenomenos"].add(f["fenomeno"])
        ep["verificado"] = ep["verificado"] or f["verificado"]
    return list(grupos.values())


def completitud_afirmada(cur, desde: datetime, hasta: datetime) -> dict:
    """¿Firmo alguien que el corpus de verdad esta completo en `[desde, hasta)`?

    Devuelve `{afirmada: bool, completo: bool|None, ...}`. NUNCA infiere: si no
    hay una fila HUMANA que CUBRA ENTERA la ventana pedida, la respuesta es "no
    afirmada" y el recall se bloquea.

    Se exige cobertura completa (`d.desde <= desde AND d.hasta >= hasta`) y no
    solape: una afirmacion sobre la primera semana no dice nada sobre la
    tercera, y aceptar el solape convertiria una firma chica en una licencia
    grande. Es la lectura conservadora y es la unica que no se puede abusar.

    Si la tabla no existe (base sin migrar) la respuesta es la misma que si
    estuviera vacia: no afirmada. Que falte la infraestructura no puede
    traducirse en "esta completo".
    """
    cur.execute("SELECT to_regclass('public.afirmaciones_completitud') AS t")
    if cur.fetchone()["t"] is None:
        return {
            "afirmada": False,
            "completo": None,
            "motivo": "la tabla `afirmaciones_completitud` no existe (base sin migrar)",
        }
    cur.execute(
        """
        SELECT id, desde, hasta, alcance, completo, afirmado_por, afirmado_en,
               metodo, nota
          FROM afirmaciones_completitud
         WHERE alcance = 'global'
           AND desde <= %(desde)s AND hasta >= %(hasta)s
         ORDER BY afirmado_en DESC
         LIMIT 1
        """,
        {"desde": desde, "hasta": hasta},
    )
    fila = cur.fetchone()
    if fila is None:
        return {
            "afirmada": False,
            "completo": None,
            "motivo": "no hay ninguna afirmacion humana que cubra la ventana entera",
        }
    return {
        "afirmada": True,
        "completo": bool(fila["completo"]),
        "afirmado_por": fila["afirmado_por"],
        "afirmado_en": fila["afirmado_en"],
        "alcance": fila["alcance"],
        "cubre": [fila["desde"], fila["hasta"]],
        "metodo": fila["metodo"],
        "nota": fila["nota"],
    }


def clasificar_verdad(episodios: list[dict]) -> tuple[list[dict], list[dict]]:
    """(admitidos, excluidos) — funcion pura. Cada exclusion sale CON su motivo.

    Hasta ahora los episodios que no llegaban a `restriccion` se filtraban con
    una comprension y desaparecian: el denominador quedaba mas chico y nadie
    podia saber por que. Un episodio que no entra al recall es una DECISION del
    backtest —y una discutible: `precaucion` no corta el paso hoy, pero manana
    el corte podria bajarse— asi que tiene que quedar registrada con su causa.

    Los cuatro motivos son distintos entre si y ninguno es un error:
      * `negativo_declarado`      — la mitad negativa del catalogo. Es verdad de
        campo valiosa (dice que NO paso nada), pero no es algo que hubiera que
        anticipar: no va al denominador del recall.
      * `consecuencia_bajo_umbral`— `precaucion`: el camion pasa igual.
      * `sin_ventana_temporal`    — sin `desde`/`hasta` no hay con que comparar
        la ventana de la amenaza.
      * `sin_tramo`               — sin tramo no hay sobre que haber avisado.
    """
    admitidos: list[dict] = []
    excluidos: list[dict] = []

    def excluir(ep: dict, motivo: str) -> None:
        excluidos.append(
            {
                "motivo": motivo,
                "tramo_id": ep.get("tramo_id"),
                "hecho_id": ep.get("hecho_id"),
                "consecuencia": ep.get("consecuencia"),
                "desde": ep.get("desde"),
                "hasta": ep.get("hasta"),
            }
        )

    for ep in episodios:
        if ep.get("tramo_id") is None:
            excluir(ep, "sin_tramo")
        elif ep.get("desde") is None or ep.get("hasta") is None:
            excluir(ep, "sin_ventana_temporal")
        elif ep.get("consecuencia") == "sin_impacto":
            excluir(ep, "negativo_declarado")
        elif ORDEN_CONSECUENCIA.get(ep.get("consecuencia"), 0) < ORDEN_CONSECUENCIA[
            CONSECUENCIA_MINIMA
        ]:
            excluir(ep, "consecuencia_bajo_umbral")
        else:
            admitidos.append(ep)
    return admitidos, excluidos


def _resumen_exclusiones(excluidos: list[dict], muestra: int = 5) -> dict:
    """Exclusiones agrupadas por motivo, con una muestra auditable de cada una."""
    salida: dict[str, dict] = {}
    for fila in excluidos:
        item = salida.setdefault(fila["motivo"], {"total": 0, "ejemplos": []})
        item["total"] += 1
        if len(item["ejemplos"]) < muestra:
            item["ejemplos"].append(
                {k: v for k, v in fila.items() if k != "motivo"}
            )
    return dict(sorted(salida.items()))


def _regiones_de_tramos(cur, tramos: list[int]) -> dict[int, str | None]:
    if not tramos:
        return {}
    cur.execute(
        """
        SELECT tz.tramo_id, z.region
          FROM tramo_zona_smn tz
          JOIN zonas_smn z ON z.id_smn = tz.zona_id
         WHERE tz.principal AND tz.tramo_id = ANY(%(ids)s)
        """,
        {"ids": tramos},
    )
    return {f["tramo_id"]: f["region"] for f in cur.fetchall()}


# ---------------------------------------------------------------------------
# Metricas
# ---------------------------------------------------------------------------


def _tasa(aciertos: int, total: int) -> float | None:
    """Proporcion, o `None` si no hay denominador.

    `None` y no 0.0 a proposito: una precision de 0 sobre 0 amenazas es una
    afirmacion falsa ("el motor nunca acierta") y ademas promedia distinto. Sin
    denominador no hay metrica, y eso tiene que viajar hasta el informe.
    """
    if total <= 0:
        return None
    return round(aciertos / total, 4)


class _Contador:
    """Acumulador de (aciertos, total) por clave, con su tasa al final."""

    def __init__(self) -> None:
        self.datos: dict[str, list[int]] = {}

    def sumar(self, clave: str | None, acierto: bool) -> None:
        par = self.datos.setdefault(str(clave or "sin_clasificar"), [0, 0])
        par[1] += 1
        if acierto:
            par[0] += 1

    def resultado(self, bloqueado: bool = False) -> dict[str, dict]:
        """`bloqueado` anula TAMBIEN las tasas del desglose, no solo la global.

        Sin esto quedaba la puerta abierta mas facil de cruzar: la metrica
        principal en `None` y, dos lineas mas abajo, `por_region: {nea: {tasa:
        0.71}}`. Ese 0,71 se lee igual de bien y esta igual de mal. Las cuentas
        crudas se conservan —son ciertas— y lo que desaparece es la proporcion,
        que es lo que no se puede afirmar.
        """
        return {
            k: {
                "aciertos": v[0],
                "total": v[1],
                "tasa": None if bloqueado else _tasa(v[0], v[1]),
            }
            for k, v in sorted(self.datos.items())
        }


def _motivos_de_bloqueo(
    total: int,
    dias_reales: float,
    dias_minimos: int,
    impactos: int,
    impactos_minimos: int,
    verificados: int,
    completitud: dict,
) -> list[str]:
    """Todos los motivos por los que una proporcion NO es afirmable. Enums.

    Se devuelven TODOS y no el primero: "faltan dias" y "ademas nadie firmo la
    completitud" son dos huecos distintos que se cierran por caminos distintos y
    en momentos distintos. Quedarse con el primero haria que cerrar uno pareciera
    desbloquear la metrica.

    Las condiciones de completitud aplican a las TRES metricas, no solo al
    recall, y conviene decir por que no es obvio para la precision: con el corpus
    incompleto, una amenaza contada como fallada pudo haber pegado en un impacto
    que nadie registro. Lo que se mide es una cota, no la precision.
    """
    motivos: list[str] = []
    if total <= 0:
        motivos.append("sin_denominador")
    if dias_reales < dias_minimos:
        motivos.append("historia_insuficiente")
    if impactos < impactos_minimos:
        motivos.append("verdad_de_campo_insuficiente")
    if verificados <= 0:
        motivos.append("sin_verdad_firmada_por_humano")
    if not completitud.get("afirmada"):
        motivos.append("completitud_del_corpus_no_afirmada")
    elif completitud.get("completo") is False:
        motivos.append("completitud_del_corpus_negada")
    return motivos


def correr(
    cur,
    desde: datetime,
    hasta: datetime | None = None,
    incluir_backfill: bool = False,
    gracia_horas: float = GRACIA_HORAS,
    dias_minimos: int = DIAS_MINIMOS,
    impactos_minimos: int = IMPACTOS_MINIMOS,
) -> dict:
    """Corre el backtest sobre `[desde, hasta)`. No escribe nada.

    `incluir_backfill=True` NO es un modo de uso: es la contraprueba. Sirve para
    medir cuanto sube el resultado cuando se deja entrar el conocimiento de hoy
    proyectado hacia atras, o sea cuanto habria mentido el backtest. La
    diferencia entre las dos corridas es un numero para el informe, no un
    resultado.
    """
    hasta = hasta or datetime.now(timezone.utc)
    gracia = timedelta(hours=gracia_horas)

    amenazas = _leer_amenazas(cur, desde, hasta)
    evidencia = _auditar_evidencia(cur, desde, hasta)
    filas_impacto = _leer_impactos(cur, desde, hasta)
    impactos = agrupar_en_episodios(filas_impacto)

    # Las filas de verdad que NO entran al denominador salen con su motivo. Un
    # episodio descartado es una decision del backtest, no un dato ausente.
    reales, excluidos = clasificar_verdad(impactos)
    negativos = [i for i in impactos if i["consecuencia"] == "sin_impacto"]

    # ¿Firmo alguien que el corpus esta completo? No se infiere de nada.
    completitud = completitud_afirmada(cur, desde, hasta)

    regiones = _regiones_de_tramos(cur, sorted({a["tramo_id"] for a in amenazas}))

    # ------------------------------------------------------------------
    # Honestidad: que amenazas se apoyan en conocimiento que no existia
    # ------------------------------------------------------------------
    con_backfill = 0
    del_futuro = 0
    admisibles: list[dict] = []
    for a in amenazas:
        ev = evidencia.get(a["id"])
        if ev and ev["del_futuro"]:
            del_futuro += 1
        if ev and ev["backfill"] and not ev["reales"]:
            # Toda su evidencia de evento es proyeccion de hoy. Sin backfill,
            # esta amenaza no se habria emitido tal cual: no entra.
            con_backfill += 1
            if not incluir_backfill:
                continue
        admisibles.append(a)

    honestidad = {
        "amenazas_aviso": len(amenazas),
        "amenazas_solo_con_backfill": con_backfill,
        "amenazas_con_revision_del_futuro": del_futuro,
        "amenazas_admisibles": len(admisibles),
        "backfill_incluido": incluir_backfill,
        "revisiones_backfill_en_base": _contar_backfill(cur),
    }

    # ------------------------------------------------------------------
    # ACIERTO (precision): de lo que avisamos, cuanto termino en impacto
    # ------------------------------------------------------------------
    por_tramo: dict[int, list[dict]] = {}
    for i in reales:
        por_tramo.setdefault(i["tramo_id"], []).append(i)

    acierto_ventana, acierto_region, acierto_estado = _Contador(), _Contador(), _Contador()
    acierto_fenomeno = _Contador()
    aciertos = 0
    for a in admisibles:
        ini, fin = a["desde"] - gracia, a["hasta"] + gracia
        pego = any(
            i["desde"] < fin and i["hasta"] >= ini
            for i in por_tramo.get(a["tramo_id"], [])
        )
        aciertos += bool(pego)
        acierto_ventana.sumar(f"{a['ventana_horas']}h", pego)
        acierto_region.sumar(regiones.get(a["tramo_id"]), pego)
        acierto_estado.sumar(a["estado"], pego)
        ev = evidencia.get(a["id"])
        # `amenaza_evidencia.fenomeno` es NULL en las señales de evento
        # (`evento_corte_total`, `cierre_confirmado`...): esas amenazas no
        # nacieron de un fenomeno meteorologico. Se agrupan como
        # `sin_fenomeno` en vez de repartirlas, que seria inventar la causa.
        for fen in (ev["fenomenos"] if ev and ev["fenomenos"] else ["sin_fenomeno"]):
            acierto_fenomeno.sumar(fen, pego)

    # ------------------------------------------------------------------
    # PREDICCION (recall): de lo que paso, cuanto habiamos avisado ANTES
    # ------------------------------------------------------------------
    avisos_por_tramo: dict[int, list[dict]] = {}
    for a in admisibles:
        avisos_por_tramo.setdefault(a["tramo_id"], []).append(a)

    pred_ventana, pred_region, pred_tipo = _Contador(), _Contador(), _Contador()
    anticipados = 0
    cubiertos_sin_anticipar = 0
    for i in reales:
        avisos = avisos_por_tramo.get(i["tramo_id"], [])
        # Anticipado = emitido ANTES de que empiece el impacto y con la ventana
        # cubriendolo. Sin la primera condicion esto mide "nos enteramos", que
        # es otra cosa (y la que infla todos los backtests).
        anticipo = any(
            a["calculado_en"] <= i["desde"] and a["hasta"] + gracia >= i["desde"]
            for a in avisos
        )
        cubierto = any(a["desde"] - gracia < i["hasta"] and a["hasta"] + gracia >= i["desde"]
                       for a in avisos)
        anticipados += bool(anticipo)
        cubiertos_sin_anticipar += bool(cubierto and not anticipo)
        pred_region.sumar(i["region"], anticipo)
        # El desglose "por fenomeno" del recall NO se hace sobre
        # `impactos.fenomeno`: ahi la mitad positiva escribe una fila por cada
        # fenomeno MEDIDO en la ventana, asi que todo episodio trae las cinco y
        # el desglose sale identico en todas (108/311 en lluvia, en nieve, en
        # rafaga...). No es un eje causal. El eje causal del lado de la verdad
        # de campo es el TIPO del hecho; el fenomeno como causa recien va a
        # existir cuando la mitad negativa tenga volumen, porque ahi si la fila
        # nace de un fenomeno concreto que cruzo su umbral.
        pred_tipo.sumar(i["tipo_hecho"], anticipo)
        # Por ventana: para CADA horizonte que emitio algo sobre este tramo, si
        # alguna de sus amenazas lo anticipo. Sumar una vez por amenaza (como
        # hacia la primera version) daba el mismo numero en todos los
        # horizontes y no medía nada.
        for horas in sorted({a["ventana_horas"] for a in avisos}):
            pred_ventana.sumar(
                f"{horas}h",
                any(
                    a["ventana_horas"] == horas
                    and a["calculado_en"] <= i["desde"]
                    and a["hasta"] + gracia >= i["desde"]
                    for a in avisos
                ),
            )

    # ------------------------------------------------------------------
    # DETECCION: en el instante en que arranco el impacto, ¿sabiamos que el
    # hecho existia? Propiedad de la INGESTA. Aca es donde muerde la exclusion
    # de `backfill`: sin ella, todo impacto figura como detectado siempre.
    # ------------------------------------------------------------------
    detectados = 0
    detectables = 0
    det_region = _Contador()
    for i in reales:
        if i["hecho_id"] is None:
            continue
        detectables += 1
        vistos = revisiones_sabibles(
            cur, [i["hecho_id"]], i["desde"], incluir_backfill=incluir_backfill
        )
        visto = i["hecho_id"] in vistos
        detectados += bool(visto)
        det_region.sumar(i["region"], visto)

    # ------------------------------------------------------------------
    # ¿Se puede concluir algo?
    # ------------------------------------------------------------------
    dias = (hasta - desde).total_seconds() / 86400.0
    dias_reales = _dias_de_historia(cur)
    verificados = sum(1 for i in reales if i["verificado"])

    def motivos_de(total: int) -> list[str]:
        return _motivos_de_bloqueo(
            total, dias_reales, dias_minimos, len(reales), impactos_minimos,
            verificados, completitud,
        )

    m_acierto = motivos_de(len(admisibles))
    m_prediccion = motivos_de(len(reales))
    m_deteccion = motivos_de(detectables)

    # `motivos` (enums) es lo que hay que consumir; `motivo_no_calculable` es la
    # frase para humanos y se conserva porque `cli.py backtest` la imprime.
    motivos = sorted(set(m_acierto) | set(m_prediccion) | set(m_deteccion),
                     key=MOTIVOS.index)
    motivo = "; ".join(GLOSA_MOTIVO[m] for m in motivos) or None

    return {
        "ventana": [desde.isoformat(), hasta.isoformat()],
        "dias_ventana": round(dias, 2),
        "dias_historia_amenazas": round(dias_reales, 2),
        "calculable": not motivos,
        # Enums, vocabulario cerrado (`MOTIVOS`). Es lo que permite ramificar sin
        # parsear castellano y lo que hace que el bloqueo sea del TIPO DE
        # RETORNO y no de un comentario.
        "motivos": motivos,
        "motivo_no_calculable": motivo,
        "glosa_motivos": {m: GLOSA_MOTIVO[m] for m in motivos},
        # La afirmacion humana entera, con quien firmo. Viaja aunque no exista:
        # `afirmada: false` es un dato, no un hueco.
        "completitud_corpus": completitud,
        "parametros": {
            "estados_aviso": list(ESTADOS_AVISO),
            "consecuencia_minima": CONSECUENCIA_MINIMA,
            "gracia_horas": gracia_horas,
            "incluir_backfill": incluir_backfill,
            "dias_minimos": dias_minimos,
            "impactos_minimos": impactos_minimos,
        },
        "honestidad": honestidad,
        "verdad_de_campo": {
            "filas_de_impactos": len(filas_impacto),
            "episodios": len(impactos),
            "restriccion_o_peor": len(reales),
            "sin_impacto": len(negativos),
            "verificados_por_humano": verificados,
            "tramos_con_impacto": len(por_tramo),
            # Lo que NO entro al denominador, con su motivo y una muestra
            # auditable. Antes desaparecia en una comprension de lista.
            "excluidas": _resumen_exclusiones(excluidos),
            "excluidas_total": len(excluidos),
        },
        "acierto": {
            "definicion": "de las amenazas WATCH+ emitidas, cuantas terminaron en "
                          "un impacto de restriccion o peor sobre el mismo tramo",
            "aciertos": aciertos,
            "total": len(admisibles),
            # `None` cuando falta cualquiera de las condiciones que la hacen
            # valida. No es "cero" ni "todavia no": es que no existe.
            "precision": None if m_acierto else _tasa(aciertos, len(admisibles)),
            "motivos": m_acierto,
            # La cuenta cruda sigue publicandose, con el nombre de lo que es. Con
            # el corpus incompleto una amenaza contada como fallada pudo haber
            # pegado en un impacto no registrado: la precision real solo puede
            # ser MAYOR que esto.
            "precision_cota_inferior": _tasa(aciertos, len(admisibles)),
            "por_ventana": acierto_ventana.resultado(bool(m_acierto)),
            "por_fenomeno": acierto_fenomeno.resultado(bool(m_acierto)),
            "por_region": acierto_region.resultado(bool(m_acierto)),
            "por_estado": acierto_estado.resultado(bool(m_acierto)),
        },
        "prediccion": {
            "definicion": "de los impactos reales, cuantos tenian una amenaza WATCH+ "
                          "sobre el tramo EMITIDA ANTES de que el impacto empezara",
            "anticipados": anticipados,
            "total": len(reales),
            "recall": None if m_prediccion else _tasa(anticipados, len(reales)),
            "motivos": m_prediccion,
            # Sentido contrario al de la precision, y no es simetria rota: los
            # impactos que no registramos son justamente los que no anticipamos,
            # asi que entran al denominador sin entrar al numerador. El recall
            # real solo puede ser MENOR que esto.
            "recall_cota_superior": _tasa(anticipados, len(reales)),
            "cubiertos_sin_anticipar": cubiertos_sin_anticipar,
            "por_ventana": pred_ventana.resultado(bool(m_prediccion)),
            "por_tipo_de_hecho": pred_tipo.resultado(bool(m_prediccion)),
            "por_region": pred_region.resultado(bool(m_prediccion)),
        },
        "deteccion": {
            "definicion": "de los impactos con hecho detras, cuantos ya tenian una "
                          "revision NO backfill al momento de empezar el impacto",
            "detectados": detectados,
            "total": detectables,
            "tasa": None if m_deteccion else _tasa(detectados, detectables),
            "motivos": m_deteccion,
            "tasa_cota_superior": _tasa(detectados, detectables),
            "por_region": det_region.resultado(bool(m_deteccion)),
        },
    }


def _contar_backfill(cur) -> dict:
    cur.execute(
        "SELECT motivo::text AS motivo, count(*) AS n FROM event_revisiones GROUP BY 1"
    )
    return {f["motivo"]: f["n"] for f in cur.fetchall()}


def _dias_de_historia(cur) -> float:
    """Dias de historia REAL de amenazas: desde la primera emision hasta ahora.

    Es el numero que decide `calculable`, y se mide sobre `amenazas` y no sobre
    la ventana pedida: pedir `--desde 2020-01-01` no crea historia.
    """
    cur.execute("SELECT min(calculado_en) AS primera, max(calculado_en) AS ultima FROM amenazas")
    fila = cur.fetchone()
    if not fila or fila["primera"] is None:
        return 0.0
    return max(0.0, (fila["ultima"] - fila["primera"]).total_seconds() / 86400.0)


def guardar(cur, resultado: dict) -> int:
    """Persiste la corrida en `backtest_corridas`. Devuelve el id.

    Se guarda tambien cuando `calculable` es false: la serie de intentos es lo
    que despues muestra a partir de que semana los numeros empezaron a decir
    algo, y esa serie no se puede reconstruir despues.
    """
    cur.execute(
        """
        INSERT INTO backtest_corridas
               (desde, hasta, parametros, resultados, calculable, motivo_no_calculable)
        VALUES (%(desde)s, %(hasta)s, %(par)s::jsonb, %(res)s::jsonb, %(calc)s, %(motivo)s)
        RETURNING id
        """,
        {
            "desde": resultado["ventana"][0],
            "hasta": resultado["ventana"][1],
            "par": json.dumps(resultado["parametros"], default=str),
            "res": json.dumps(
                {k: v for k, v in resultado.items() if k not in ("parametros",)},
                default=str,
            ),
            "calc": resultado["calculable"],
            "motivo": resultado["motivo_no_calculable"],
        },
    )
    return (cur.fetchone() or {}).get("id")
