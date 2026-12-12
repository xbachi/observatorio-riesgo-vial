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

Las métricas v2 conservan los conteos de la muestra incluso cuando la tasa
está bloqueada. Los campos históricos de cota superior se dejan en null si
no se conoce la completitud. No hay manera de saber cuántos de los incidentes
ausentes habrían tenido una predicción. El diagnóstico de emisión y respuesta
de alertas se calcula por separado del desempeño del motor.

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

TRES METRICAS DE CALIDAD: CUANDO, DONDE Y CON QUE CONFIANZA
==========================================================
Deteccion / prediccion / acierto contestan SI el motor dijo algo. Estas tres
contestan si eso SIRVE. Las definiciones exactas, porque cada una tiene un borde
donde es facil publicar un numero que no significa lo que parece:

1. LEAD TIME (`lead_time`) — anticipacion real, en horas.
   Para un episodio de verdad de campo: `impacto.desde − min(calculado_en)`
   sobre las amenazas WATCH+ del MISMO tramo emitidas antes del inicio y con la
   ventana cubriendolo (el primer cruce a WATCH+ que habria servido). Se publica
   como DISTRIBUCION (p10, mediana, p90) y desglosada por fenomeno y por rol,
   nunca como promedio: un pronostico de nieve a 48 h y un corte reportado 10
   minutos antes no se promedian, y el promedio de los dos no describe a
   ninguno.

   El borde que decide si el numero vale algo: **de que eje temporal sale
   `impacto.desde`**. `core/impactos.ventana_de_hecho` usa `ocurrido_desde` si la
   fuente lo informo y si no cae a `primera_vez_visto`. En el segundo caso la
   resta no mide anticipacion de nada: mide la distancia entre la corrida del
   motor y NUESTRA propia ingesta, y sale positiva por el solo hecho de que el
   motor corrio antes de que bajaramos el documento. Por eso el lead time se
   parte en dos y solo la primera mitad es la metrica:
     * `declarada`          — existe una revision NO backfill del hecho cuyo
       `ocurrido_desde` es exactamente ese instante: la fuente declaro cuando
       empezo el fenomeno (valid time). Es el unico lead time que es lead time.
     * `de_nuestra_lectura` — el instante es `primera_vez_visto` (transaction
       time). Se publica aparte, con su nombre, y NO se promedia con el otro.
   La clasificacion se lee de `event_revisiones` (motivo <> 'backfill') y no de
   `events`: el estado de hoy no puede decidir que significaba una ventana.

2. ERROR ESPACIAL (`error_espacial`) — cuanto se equivoco de LUGAR, en km.
   La amenaza es por tramo de `red_vial` (10 km fijos), asi que la unidad es la
   distancia entre el tramo que el motor marco y el tramo donde el impacto
   ocurrio. Definicion exacta:
     * distancia entre los PUNTOS MEDIOS de los dos tramos. El punto medio y no
       la geometria: dos tramos contiguos comparten un extremo, asi que
       `ST_Distance` entre las lineas da 0 tanto para el acierto exacto como
       para el vecino. Con puntos medios el acierto exacto es 0 y el vecino ~10
       km, que es la resolucion real de la unidad.
     * VARIOS TRAMOS MARCADOS: se toma el MAS CERCANO. Es la lectura piadosa y
       por lo tanto una COTA INFERIOR del error. Para que una escopeta no pase
       por puntería se publica al lado `tramos_marcados`: cuantos tramos
       distintos dentro del radio llevaban un aviso que calificaba. Error 0 con
       10 tramos marcados no es lo mismo que error 0 con 1.
     * SOLO cuentan los avisos que, salvo por el lugar, habrian anticipado ese
       impacto (emitidos antes del inicio, con la ventana cubriendolo). Comparar
       contra un aviso de otro momento no mide un error de lugar.
     * FUERA DEL RADIO (`RADIO_ERROR_ESPACIAL_KM`) no hay error espacial: hay
       ausencia de aviso, que es asunto del recall. Se cuenta aparte
       (`sin_aviso_en_el_radio`) en vez de inventar una distancia de 900 km.
     * IMPACTO SIN TRAMO: no existe. `impactos.tramo_id` es NOT NULL, y un hecho
       que no matcheo ningun tramo **no entra al catalogo** (migracion 043), asi
       que es invisible para esta metrica. El sesgo es optimista y no se puede
       corregir desde aca: los episodios sin tramo que si llegan a `impactos`
       (ninguno hoy) salen excluidos con motivo `sin_tramo` y se cuentan en
       `verdad_de_campo.excluidas`.

3. BRIER (`brier`) — calibracion de `amenazas.probabilidad`.
   `mean((p − y)^2)` sobre pares (probabilidad predicha, resultado 0/1). De
   donde sale el resultado, que es toda la discusion:
     * `y = 1` exige un corte total con inicio confirmado, posterior al
       cálculo y dentro del horizonte en el mismo tramo.
     * `y = 0` exige intervalos verificados sin impacto que cubran toda
       la ventana. Los huecos en la vigilancia se conservan.
     * `None` — todo lo demas, y es la mayoria. **La AUSENCIA de una fila de
       impacto NO es un 0.** Tratar "no sabemos" como negativo es el error
       clasico que infla la calibracion: un negativo no observado no es un
       negativo, es un punto ciego. Los pares sin resolver se cuentan
       (`sin_resolver`) y quedan afuera del puntaje.
   Con el corpus de hoy los resueltos son casi todos 1, y sobre un conjunto de
   puros positivos el Brier premia predecir alto (un modelo que dice p=1 siempre
   saca 0). Por eso el puntaje viaja como `brier_sobre_pares_resueltos` con
   `sesgo = "optimista"` y la metrica afirmable es `None` hasta que haya ceros.
   No es una cota matematica y no se la llama asi.

Las tres usan un subconjunto MAS ESTRICTO de amenazas que las tres originales:
tambien se descartan las que se apoyan en una revision cuyo `conocido_desde` es
POSTERIOR al `calculado_en` de la amenaza (`del_futuro`). Ese caso deberia ser
imposible y hoy es 0, pero si aparece fabrica anticipacion de la nada, que es
exactamente lo que estas metricas miden. Las tres originales se dejaron como
estaban para que su serie siga siendo comparable entre corridas.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

# Escala ordinal de `consecuencia_impacto`. El corte de verdad de campo es
# `restriccion`: por debajo (`precaucion`) el camion pasa igual, y contar eso
# como acierto inflaria la precision con hechos que no cambian ninguna decision.
CONSECUENCIA_MINIMA = "restriccion"

# LAS CONSECUENCIAS EN LAS QUE LA RUTA QUEDO NO TRANSITABLE.
#
# `amenazas.probabilidad` significa **P(TRAMO NO TRANSITABLE)** --- esta escrito
# en mayusculas en `config/reglas_probabilidad.yaml` y es lo unico del sistema
# que algun dia se puede verificar contra la realidad. Pero el corpus de verdad
# de campo corta en `restriccion`, y una `restriccion` es, por definicion, una
# ruta que SI se puede transitar (con tonelaje, con cadenas, por un carril).
#
# Medido el 2026-08-23: de 2.979 episodios, 1.169 (39 %) son `obra`, y las obras
# son 100 % `restriccion` --- 84 episodios en 30 dias, ninguno `corte_*`. El
# motor les da `obra: 0.10` A PROPOSITO ("casi toda obra deja un carril"), asi
# que nunca llegan a WATCH. O sea que el recall global mete en el denominador
# 1.169 episodios que el motor esta DISENADO para no marcar, y lo castiga por
# tener razon: anticipa 35 de 1.169 obras (3 %) contra 125 de 746 cortes totales
# (16,8 %).
#
# El umbral en `restriccion` NO esta mal para la PRECISION --- una restriccion
# le cambia la decision al operador y contarla como acierto es correcto ---, y
# por eso no se toca. Lo que estaba mal era publicar UN solo recall sobre una
# mezcla de dos preguntas. Ahora van los dos, con nombre.
#
# ⚠️ SOLO `corte_total`, Y ESTO ES FACIL DE ESCRIBIR MAL.
# La primera version de esta constante decia `(corte_parcial, corte_total)`, que
# suena razonable y es incorrecto: la migracion 043 define la escala palabra por
# palabra y solo `corte_total` es **"no se pasa"**. `corte_parcial` es "una parte
# de la calzada esta cortada" --- la ruta sigue siendo transitable, igual que
# `restriccion`. Meterlo aca habria repetido el mismo error de categoria que esta
# constante existe para arreglar, y con el agravante de quedar documentado como
# si fuera la correccion.
#
# El desglose por consecuencia lo muestra solo: `corte_total` 171/895 (19,1 %)
# contra `corte_parcial` 10/901 (1,1 %). Son diecisiete veces, y no son la misma
# pregunta.
CONSECUENCIA_NO_TRANSITABLE = ("corte_total",)
ORDEN_CONSECUENCIA = {
    "sin_impacto": 0,
    "precaucion": 1,
    "restriccion": 2,
    "corte_parcial": 3,
    "corte_total": 4,
}

# Estados candidatos del modelo. La emisión y la entrega se cuentan por separado.
ESTADOS_AVISO = ("WATCH", "WARNING", "CRITICAL")

# Minimos por debajo de los cuales los numeros son ruido. No son de gusto:
#   * 42 dias es el mismo umbral que ya usa `cli.py impactos` para decir que el
#     catalogo no calibra nada todavia (seis semanas).
#   * 30 impactos de verdad de campo es el piso para que una proporcion tenga un
#     intervalo de confianza mas angosto que el propio efecto que se quiere ver.
DIAS_MINIMOS = 42
IMPACTOS_MINIMOS = 30

# Se admite el parámetro histórico para leer corridas anteriores y usarlo
# como diagnóstico de proximidad. Nunca amplía una ventana puntuable.
GRACIA_HORAS = 6
VERSION_METRICAS = 2

# Minimo de observaciones para publicar percentiles. No es el mismo piso que
# `IMPACTOS_MINIMOS`: una proporcion necesita 30 para tener un intervalo mas
# angosto que el efecto, pero un p10 y un p90 antes de 10 observaciones no
# describen una cola, describen los dos extremos de la muestra (con 4 datos, p10
# ES el minimo). Debajo de esto los percentiles salen en `None`.
MUESTRA_MINIMA_DISTRIBUCION = 10

# Pares (probabilidad, resultado) minimos para que un Brier signifique algo, y
# minimo de CEROS entre ellos. El segundo es el que importa: 500 pares que son
# todos 1 dan un Brier bajisimo para cualquier modelo que prediga alto, sin que
# eso diga nada sobre la calibracion.
PARES_MINIMOS_BRIER = 30
NEGATIVOS_MINIMOS_BRIER = 5

# Radio dentro del cual un aviso sobre OTRO tramo se lee como error de LUGAR.
# 100 km = 10 tramos de `red_vial`. Mas lejos que eso no es que el motor apunto
# mal: es que no aviso, y eso ya lo mide el recall.
RADIO_ERROR_ESPACIAL_KM = 100.0

# Bordes de los bins de la curva de calibracion. Fijos y no cuantiles de la
# muestra: con cuantiles los bins se mueven en cada corrida y la serie de
# calibracion deja de ser comparable con la de la semana anterior.
BINS_PROBABILIDAD = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)

# ---------------------------------------------------------------------------
# VOCABULARIO CERRADO DE MOTIVOS
# ---------------------------------------------------------------------------
# Enums y no frases: el consumidor tiene que poder ramificar sobre esto sin
# parsear castellano. La frase para humanos se arma con `GLOSA_MOTIVO` y va
# aparte; si algun dia se reescribe la frase, el codigo que decide no se entera.
MOTIVOS = (
    "contraprueba_backfill",
    "historia_insuficiente",
    "verdad_de_campo_insuficiente",
    "sin_verdad_firmada_por_humano",
    "completitud_del_corpus_no_afirmada",
    "completitud_del_corpus_negada",
    "sin_denominador",
    # Los cinco de abajo bloquean SOLO a las tres metricas de calidad (lead
    # time, error espacial, Brier). No entran al `motivos` global —y por lo
    # tanto no tocan `calculable`— porque son huecos de otra naturaleza: se
    # cierran juntando datos de otro tipo, no esperando mas dias. Cada bloque
    # publica los suyos y `calculable_por_metrica` los resume.
    "muestra_insuficiente",
    "sin_ventana_declarada_por_la_fuente",
    "horizonte_censurado_por_historia",
    "negativos_observados_insuficientes",
    "pares_resueltos_insuficientes",
    "pares_resueltos_circulares",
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
    "contraprueba_backfill": "corrida de contraste con conocimiento proyectado hacia atrás",
    "sin_denominador":
        "no hay denominador: la proporcion no existe",
    "muestra_insuficiente":
        "hay menos observaciones que el minimo para que un p10 y un p90 "
        "describan una cola en vez de los extremos de la muestra",
    "sin_ventana_declarada_por_la_fuente":
        "ningun episodio tiene su inicio declarado por la fuente "
        "(`ocurrido_desde`): la resta mide la distancia a nuestra propia "
        "ingesta, no anticipacion del fenomeno",
    "horizonte_censurado_por_historia":
        "la historia de amenazas es mas corta que la ventana mas larga que el "
        "motor emitio, asi que los lead times largos son inobservables por "
        "construccion y la distribucion esta censurada por la derecha",
    "negativos_observados_insuficientes":
        "hay menos ceros observados que el minimo: sobre puros positivos el "
        "Brier premia predecir siempre alto y no mide calibracion",
    "pares_resueltos_insuficientes":
        "hay menos pares (probabilidad, resultado) resueltos que el minimo; la "
        "ausencia de una fila de impacto no cuenta como cero",
    "pares_resueltos_circulares":
        "la mayoria de los pares resueltos son amenazas forzadas por un cierre "
        "confirmado, o resueltas por el MISMO hecho que las origino: el puntaje "
        "mide el pipeline coincidiendo consigo mismo, no la calibracion",
}

# Motivos que excluyen una fila de verdad de campo del denominador. Salen CON la
# fila, no se descartan en silencio: una fila que no entra al calculo es una
# decision del backtest y tiene que poder auditarse.
MOTIVOS_EXCLUSION = (
    "consecuencia_bajo_umbral",
    "negativo_declarado",
    "sin_ventana_temporal",
    "sin_tramo",
    "sin_firma",
    "sin_inicio_confirmado",
    "inicio_fuera_del_periodo",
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
               a.estado::text AS estado, a.probabilidad, a.forzada_por_cierre,
               a.cobertura_degradada
          FROM amenazas a
         WHERE a.estado = ANY(%(estados)s::estado_amenaza[])
           AND a.hasta > %(desde)s AND a.calculado_en < %(hasta)s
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
               -- `rol` (migracion 046) es el otro eje del desglose: pronostico
               -- (lo que va a pasar) / observacion (lo que se esta midiendo) /
               -- reporte (lo que alguien dice que pasa). Un lead time de 30 h
               -- solo puede venir de un pronostico; si aparece en un reporte, o
               -- el reporte era un anuncio o hay algo mal.
               array_agg(DISTINCT ae.rol)
                   FILTER (WHERE ae.rol IS NOT NULL)                        AS roles,
               -- Los hechos en los que se apoyo. Sirve para una pregunta sola y
               -- es la mas incomoda del Brier: si el impacto que da el
               -- resultado 1 se derivo de ESTE mismo hecho, el puntaje mide el
               -- pipeline coincidiendo consigo mismo.
               array_agg(DISTINCT ae.event_id)
                   FILTER (WHERE ae.event_id IS NOT NULL)                    AS eventos,
               array_agg(DISTINCT ae.senal)                                AS senales
          FROM amenaza_evidencia ae
          JOIN amenazas a ON a.id = ae.amenaza_id
          LEFT JOIN event_revisiones r ON r.id = ae.event_revision_id
         WHERE a.estado = ANY(%(estados)s::estado_amenaza[])
           AND a.hasta > %(desde)s AND a.calculado_en < %(hasta)s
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
               i.verificado_en IS NOT NULL AND nullif(btrim(i.verificado_por),'') IS NOT NULL AS verificado,
               i.alerta_id, i.observado_desde, i.observado_hasta,
               i.inicio_confirmado, i.tramo_confirmado,
               i.origen = 'manual' AND i.hecho_id IS NULL AS testimonio,
               -- La NATURALEZA del hecho, que es el eje causal. `fenomeno` no
               -- lo es: la mitad positiva escribe una fila por cada fenomeno
               -- MEDIDO en la ventana (lluvia, rafaga, nieve, visibilidad,
               -- temperatura), no por el que causo el corte. Ver el comentario
               -- del desglose en `correr`.
               i.detalle->>'tipo_evento' AS tipo_hecho,
               z.region AS region
          FROM impactos_evaluables i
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

    Los testimonios se identifican por alerta. Las series externas sin
    hecho usan (tramo, fenómeno, desde). El instante técnico de registro
    de un testimonio nunca se interpreta como hora del incidente.
    """
    grupos: dict[tuple, dict] = {}
    for f in filas:
        clave = (
            ("hecho", f["tramo_id"], f["hecho_id"])
            if f["hecho_id"] is not None
            else ("sin_hecho", f["tramo_id"], f["fenomeno"], f["desde"])
        )
        testimonio = f.get("testimonio", False)
        if testimonio:
            clave = ("alerta", f["alerta_id"]) if f.get("alerta_id") else ("legado", f["id"])
        ep = grupos.get(clave)
        if ep is None:
            grupos[clave] = {
                "tramo_id": f["tramo_id"],
                "hecho_id": f["hecho_id"],
                "alerta_id": f.get("alerta_id"),
                "desde": f.get("observado_desde") if testimonio else f["desde"],
                "hasta": f.get("observado_hasta") if testimonio else f["hasta"],
                "ubicado": not testimonio or bool(f.get("alerta_id") and f.get("tramo_confirmado")),
                "inicio_confirmado": bool(testimonio and f.get("inicio_confirmado")),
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


def completitud_afirmada(
    cur, desde: datetime, hasta: datetime, alcance: str = "global"
) -> dict:
    """¿Firmo alguien que el corpus de verdad esta completo en `[desde, hasta)`?

    Devuelve `{afirmada: bool, completo: bool|None, ...}`. NUNCA infiere: si no
    hay una fila HUMANA que CUBRA ENTERA la ventana pedida, la respuesta es "no
    afirmada" y el recall se bloquea.

    Se exige cobertura completa (`d.desde <= desde AND d.hasta >= hasta`) y no
    solape: una afirmacion sobre la primera semana no dice nada sobre la
    tercera, y aceptar el solape convertiria una firma chica en una licencia
    grande. Es la lectura conservadora y es la unica que no se puede abusar.

    `alcance` se compara EXACTO y no se hereda en ninguna direccion. Una firma
    `global` no habilita a `provincia:San Juan` --- suena obvio ---, pero tampoco
    al reves, que es lo que uno estaria tentado de hacer: tres provincias
    firmadas no son el pais. Si algun dia se quiere componer alcances, eso es una
    decision aparte y con su propia evidencia, no un `OR` en esta consulta.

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
         WHERE alcance = %(alcance)s
           AND desde <= %(desde)s AND hasta >= %(hasta)s
         ORDER BY afirmado_en DESC
         LIMIT 1
        """,
        {"desde": desde, "hasta": hasta, "alcance": alcance},
    )
    fila = cur.fetchone()
    if fila is None:
        return {
            "afirmada": False,
            "completo": None,
            "motivo": (
                f"no hay ninguna afirmacion humana de alcance {alcance!r} que "
                "cubra la ventana entera"
            ),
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


def clasificar_verdad(
    episodios: list[dict], desde: datetime | None = None,
) -> tuple[list[dict], list[dict]]:
    """(admitidos, excluidos) — funcion pura. Cada exclusion sale CON su motivo.

    Hasta ahora los episodios que no llegaban a `restriccion` se filtraban con
    una comprension y desaparecian: el denominador quedaba mas chico y nadie
    podia saber por que. Un episodio que no entra al recall es una DECISION del
    backtest —y una discutible: `precaucion` no corta el paso hoy, pero manana
    el corte podria bajarse— asi que tiene que quedar registrada con su causa.

    Para medir el anticipo hacen falta ubicación, firma, inicio efectivo
    en el período y una consecuencia que supere el umbral. El negativo
    firmado puede servir para calibrar sin entrar en el denominador.
    """
    admitidos: list[dict] = []
    excluidos: list[dict] = []

    def excluir(ep: dict, motivo: str) -> None:
        excluidos.append(
            {
                "motivo": motivo,
                "tramo_id": ep.get("tramo_id"),
                "hecho_id": ep.get("hecho_id"),
                "alerta_id": ep.get("alerta_id"),
                "consecuencia": ep.get("consecuencia"),
                "desde": ep.get("desde"),
                "hasta": ep.get("hasta"),
            }
        )

    for ep in episodios:
        if ep.get("tramo_id") is None or not ep.get("ubicado", True):
            excluir(ep, "sin_tramo")
        elif ep.get("desde") is None or ep.get("hasta") is None:
            excluir(ep, "sin_ventana_temporal")
        elif not ep.get("verificado", True):
            excluir(ep, "sin_firma")
        elif ep.get("consecuencia") == "sin_impacto":
            excluir(ep, "negativo_declarado")
        elif ORDEN_CONSECUENCIA.get(ep.get("consecuencia"), 0) < ORDEN_CONSECUENCIA[
            CONSECUENCIA_MINIMA
        ]:
            excluir(ep, "consecuencia_bajo_umbral")
        elif not ep.get("inicio_confirmado", True):
            excluir(ep, "sin_inicio_confirmado")
        elif desde is not None and ep["desde"] < desde:
            excluir(ep, "inicio_fuera_del_periodo")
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


def episodios_con_inicio_declarado(
    cur, episodios: list[dict], hasta: datetime | None = None
) -> set[tuple[int, datetime]]:
    """Que episodios tienen su `desde` DECLARADO POR LA FUENTE.

    Es la pregunta que decide si el lead time es lead time. `impactos.desde` sale
    de `core/impactos.ventana_de_hecho`: `ocurrido_desde` si la fuente lo
    informo, y si no `primera_vez_visto`. En el segundo caso la resta
    `impacto.desde − calculado_en` no mide anticipacion del fenomeno, mide la
    distancia entre la corrida del motor y NUESTRA ingesta.

    Se contesta contra `event_revisiones` y NO contra `events`: el estado de hoy
    no puede decidir que significaba una ventana. Y se excluye `motivo =
    'backfill'` porque su contenido son los valores de HOY proyectados hacia
    atras: una revision backfill "declarando" un `ocurrido_desde` no es una
    declaracion de la fuente, es una reconstruccion nuestra. `latido` y
    `reproceso` si entran: su contenido salio de leer un documento de la fuente
    (el filtro `motivo IN ('alta','cambio')` de CLAUDE.md es para contar CAMBIOS
    del mundo, que es otra pregunta).

    El sesgo de un evento cuya unica revision es `backfill` va en la direccion
    segura: se clasifica como no declarado y su lead time no cuenta.
    """
    pares = [
        (e["hecho_id"], e["desde"])
        for e in episodios
        if e.get("hecho_id") is not None and e.get("desde") is not None
    ]
    if not pares:
        return set()
    cur.execute(
        """
        SELECT DISTINCT p.hecho_id, p.desde
          FROM unnest(%(ids)s::bigint[], %(desdes)s::timestamptz[])
                    AS p(hecho_id, desde)
          JOIN event_revisiones r
            ON r.event_id = p.hecho_id
           AND r.motivo <> 'backfill'
           AND r.ocurrido_desde = p.desde
           AND (%(hasta)s::timestamptz IS NULL OR r.conocido_desde < %(hasta)s)
        """,
        {"ids": [p[0] for p in pares], "desdes": [p[1] for p in pares], "hasta": hasta},
    )
    return {(f["hecho_id"], f["desde"]) for f in cur.fetchall()}


def distancias_entre_tramos(
    cur,
    tramos_impacto: list[int],
    tramos_aviso: list[int],
    radio_km: float = RADIO_ERROR_ESPACIAL_KM,
) -> tuple[dict[int, list[tuple[int, float]]], set[int]]:
    """Vecinos avisados de cada tramo con impacto, en km, y los tramos sin geometria.

    Distancia entre PUNTOS MEDIOS y no entre las lineas: dos tramos contiguos
    comparten un extremo, asi que `ST_Distance` sobre las geometrias daria 0
    tanto para el acierto exacto como para el vecino de al lado, y el error
    espacial no podria distinguirlos. Con puntos medios el acierto exacto es 0 y
    el vecino ~10 km, que es la resolucion real de la unidad (`LARGO_TRAMO_KM`).

    Un tramo sin `geom` no se puede medir y sale en el segundo elemento: es un
    hueco contable y no un error de 0 km.
    """
    if not tramos_impacto or not tramos_aviso:
        return {}, set()
    cur.execute(
        """
        WITH imp AS (
            SELECT rv.id, ST_LineInterpolatePoint(rv.geom::geometry, 0.5)::geography AS p
              FROM red_vial rv
             WHERE rv.id = ANY(%(imp)s) AND rv.geom IS NOT NULL
        ), avi AS (
            SELECT rv.id, ST_LineInterpolatePoint(rv.geom::geometry, 0.5)::geography AS p
              FROM red_vial rv
             WHERE rv.id = ANY(%(avi)s) AND rv.geom IS NOT NULL
        )
        SELECT i.id AS tramo_impacto, a.id AS tramo_aviso,
               ST_Distance(i.p, a.p) / 1000.0 AS km
          FROM imp i
          JOIN avi a ON ST_DWithin(i.p, a.p, %(radio)s)
         ORDER BY i.id, km
        """,
        {"imp": tramos_impacto, "avi": tramos_aviso, "radio": radio_km * 1000.0},
    )
    vecinos: dict[int, list[tuple[int, float]]] = {}
    for f in cur.fetchall():
        vecinos.setdefault(f["tramo_impacto"], []).append(
            (f["tramo_aviso"], float(f["km"]))
        )
    cur.execute(
        "SELECT id FROM red_vial WHERE id = ANY(%(ids)s) AND geom IS NULL",
        {"ids": tramos_impacto},
    )
    return vecinos, {f["id"] for f in cur.fetchall()}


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


# ---------------------------------------------------------------------------
# Distribuciones (lead time, error espacial)
# ---------------------------------------------------------------------------


def percentil(ordenados: list[float], q: float) -> float | None:
    """`percentile_cont` de Postgres, en Python. Funcion pura.

    Se replica la interpolacion lineal de Postgres a proposito: el mismo dato
    consultado con SQL y con este modulo tiene que dar el mismo numero, o cada
    tablero va a mostrar un percentil distinto y nadie va a saber cual creer.

    `ordenados` tiene que venir ordenado; `None` si esta vacio.
    """
    if not ordenados:
        return None
    if len(ordenados) == 1:
        return float(ordenados[0])
    pos = (len(ordenados) - 1) * q
    bajo = int(math.floor(pos))
    alto = min(bajo + 1, len(ordenados) - 1)
    return float(ordenados[bajo]) + (
        float(ordenados[alto]) - float(ordenados[bajo])
    ) * (pos - bajo)


def resumen_distribucion(valores: list[float]) -> dict:
    """`{n, minimo, p10, mediana, p90, maximo}`. Funcion pura.

    Nunca un promedio. Un promedio de lead times mezcla un pronostico de nieve a
    48 h con un corte reportado 10 minutos antes y no describe a ninguno de los
    dos; la mediana con p10/p90 si.
    """
    orden = sorted(float(v) for v in valores)
    if not orden:
        return {"n": 0, "minimo": None, "p10": None, "mediana": None,
                "p90": None, "maximo": None}
    red = lambda x: None if x is None else round(x, 2)  # noqa: E731
    return {
        "n": len(orden),
        "minimo": red(orden[0]),
        "p10": red(percentil(orden, 0.10)),
        "mediana": red(percentil(orden, 0.50)),
        "p90": red(percentil(orden, 0.90)),
        "maximo": red(orden[-1]),
    }


class _Distribucion:
    """Acumulador de VALORES por clave, con su distribucion al final.

    Hermano de `_Contador` y con la misma disciplina: cuando la metrica esta
    bloqueada desaparecen los percentiles y sobreviven las cuentas crudas, que
    son ciertas. Ademas cada celda del desglose se bloquea por su propio `n`:
    una region con 3 observaciones no publica p10 aunque el resto de la corrida
    sea calculable, porque ese p10 es el minimo de tres numeros.
    """

    def __init__(self) -> None:
        self.datos: dict[str, list[float]] = {}

    def sumar(self, clave: str | None, valor: float) -> None:
        self.datos.setdefault(str(clave or "sin_clasificar"), []).append(float(valor))

    def resultado(
        self, bloqueado: bool = False, minimo: int = MUESTRA_MINIMA_DISTRIBUCION
    ) -> dict[str, dict]:
        salida: dict[str, dict] = {}
        for clave, valores in sorted(self.datos.items()):
            observado = resumen_distribucion(valores)
            oculto = bloqueado or observado["n"] < minimo
            salida[clave] = {
                "n": observado["n"],
                "p10": None if oculto else observado["p10"],
                "mediana": None if oculto else observado["mediana"],
                "p90": None if oculto else observado["p90"],
                # La muestra cruda, siempre, con el nombre de lo que es.
                "observado": observado,
            }
        return salida


# ---------------------------------------------------------------------------
# Calibracion (Brier)
# ---------------------------------------------------------------------------


def puntaje_brier(pares: list[tuple[float, int]]) -> float | None:
    """`mean((p − y)^2)`. Funcion pura. `None` sin pares (no 0: 0 seria perfecto).

    Solo entran pares RESUELTOS. La ausencia de una fila de impacto no es un
    cero y no llega hasta aca: la decide `desenlace_de_amenaza`.
    """
    if not pares:
        return None
    return round(sum((float(p) - y) ** 2 for p, y in pares) / len(pares), 4)


def bin_de_probabilidad(p: float) -> str:
    """Etiqueta del bin de calibracion al que cae `p`. Funcion pura."""
    valor = float(p)
    for i in range(len(BINS_PROBABILIDAD) - 1):
        bajo, alto = BINS_PROBABILIDAD[i], BINS_PROBABILIDAD[i + 1]
        if valor < alto or i == len(BINS_PROBABILIDAD) - 2:
            return f"{bajo:.1f}-{alto:.1f}"
    return f"{BINS_PROBABILIDAD[-2]:.1f}-{BINS_PROBABILIDAD[-1]:.1f}"


def _solapa(episodio: dict, ini: datetime, fin: datetime) -> bool:
    """Ventanas [inicio, fin). Una observación puntual sí puede estar al inicio."""
    desde, hasta = episodio.get("desde"), episodio.get("hasta")
    return (desde is not None and hasta is not None and desde < fin
            and (hasta > ini or hasta == desde == ini))


def desenlace_de_amenaza(
    amenaza: dict,
    positivos: list[dict],
    negativos: list[dict],
    gracia: timedelta,
) -> int | None:
    """`1` (paso), `0` (alguien miraba y no paso) o `None` (no sabemos). Pura.

    El `None` es la mitad del valor de esta funcion. La tentacion es leer "no
    hay fila de impacto" como "no hubo impacto" y con eso el denominador se
    multiplica por cinco y la calibracion mejora sola. Pero un negativo no
    observado no es un negativo: es un punto ciego, y la migracion 057 existe
    justamente para poder escribir ceros solo donde alguien estaba mirando.

    Si solapan las dos cosas gana el positivo: algo paso.
    """
    ini, fin = amenaza["desde"], amenaza["hasta"]
    if fin <= ini:
        return None
    if any(_solapa(e, ini, fin) for e in positivos):
        # Un incidente que ya había comenzado no prueba capacidad predictiva.
        return 1 if any(ini <= e["desde"] < fin and
                        ("calculado_en" not in amenaza or amenaza["calculado_en"] < e["desde"])
                        for e in positivos if e.get("desde") is not None) else None
    # Sólo una unión continua de intervalos verificados puede certificar
    # toda la ventana. La demora de carga no ensancha el período observado.
    cubierto = ini
    for a, b in sorted(
        (e["desde"], e["hasta"]) for e in negativos
        if e.get("verificado", True) and e.get("ubicado", True) and _solapa(e, ini, fin)
    ):
        if a > cubierto:
            break
        cubierto = max(cubierto, b)
        if cubierto >= fin:
            return 0
    return None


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


def _avisos_que_habrian_anticipado(
    episodio: dict, avisos: list[dict], gracia: timedelta
) -> list[dict]:
    """Los avisos que, SALVO POR EL LUGAR, habrian anticipado ese episodio.

    Emitidos antes de que el impacto empiece y con la ventana cubriendo ese
    inicio. Es exactamente el predicado `anticipo` del recall, extraido para que
    el lead time y el error espacial no puedan usar otro por descuido: si el
    error espacial admitiera avisos emitidos DESPUES del impacto, mediria la
    puntería de un tiro hecho con el resultado a la vista.
    """
    return [
        a
        for a in avisos
        if not a.get("forzada_por_cierre")
        and a["calculado_en"] < episodio["desde"]
        and a["desde"] <= episodio["desde"] < a["hasta"]
        and episodio.get("hecho_id") not in a.get("eventos_de_origen", ())
    ]


def _ejes_de(ev: dict | None) -> tuple[list[str], list[str]]:
    """(fenomenos, roles) de la evidencia de una amenaza, con su hueco nombrado.

    `fenomeno` es NULL en las señales de evento (`evento_corte_total`,
    `cierre_confirmado`): esas amenazas no nacieron de un fenomeno
    meteorologico. Se agrupan como `sin_fenomeno` en vez de repartirlas, que
    seria inventar la causa. Igual con `rol` en la evidencia anterior a la
    migracion 046.
    """
    fenomenos = list(ev["fenomenos"]) if ev and ev.get("fenomenos") else ["sin_fenomeno"]
    roles = list(ev["roles"]) if ev and ev.get("roles") else ["sin_rol"]
    return fenomenos, roles


def calcular_lead_time(
    reales: list[dict],
    avisos_por_tramo: dict[int, list[dict]],
    evidencia: dict[int, dict],
    declarados: set[tuple[int, datetime]],
    *,
    gracia: timedelta,
    horas_de_historia: float,
    ventana_maxima_horas: int | None,
    motivos_base: list[str],
    minimo: int = MUESTRA_MINIMA_DISTRIBUCION,
) -> dict:
    """Cuanta anticipacion REAL dio el sistema, en horas. Funcion pura.

    Ver la definicion completa en el docstring del modulo. Lo que hay que tener
    a mano al leer el resultado: la muestra esta partida en `declarada` (el
    inicio del impacto lo declaro la fuente: es anticipacion del fenomeno) y
    `de_nuestra_lectura` (el inicio es nuestro `primera_vez_visto`: la resta mide
    la distancia a nuestra propia ingesta y no es anticipacion de nada). Las dos
    NO se promedian.
    """
    horas_declaradas: list[float] = []
    horas_de_lectura: list[float] = []
    por_fenomeno, por_rol = _Distribucion(), _Distribucion()
    sin_aviso_previo = 0
    episodios_declarados = 0

    for ep in reales:
        declarada = ep.get("inicio_confirmado") or (ep.get("hecho_id"), ep.get("desde")) in declarados
        episodios_declarados += bool(declarada)
        avisos = _avisos_que_habrian_anticipado(
            ep, avisos_por_tramo.get(ep["tramo_id"], []), gracia
        )
        if not avisos:
            sin_aviso_previo += 1
            continue
        horas = (ep["desde"] - min(a["calculado_en"] for a in avisos)).total_seconds() / 3600.0
        if not declarada:
            horas_de_lectura.append(horas)
            continue
        horas_declaradas.append(horas)
        # El desglose no reparte el lead time del episodio entre los ejes: para
        # CADA fenomeno (y cada rol) se mide el primer cruce sostenido por ese
        # eje. Asi "la nieve nos dio 30 h y la crecida 4" es una afirmacion
        # sobre cada señal y no un promedio de las dos.
        for eje, acumulador in (
            (0, por_fenomeno),
            (1, por_rol),
        ):
            visto: dict[str, datetime] = {}
            for a in avisos:
                for clave in _ejes_de(evidencia.get(a["id"]))[eje]:
                    anterior = visto.get(clave)
                    if anterior is None or a["calculado_en"] < anterior:
                        visto[clave] = a["calculado_en"]
            for clave, primero in visto.items():
                acumulador.sumar(
                    clave, (ep["desde"] - primero).total_seconds() / 3600.0
                )

    observado = resumen_distribucion(horas_declaradas)
    censurado = bool(
        ventana_maxima_horas and horas_de_historia < float(ventana_maxima_horas)
    )
    motivos = list(motivos_base)
    if not episodios_declarados:
        motivos.append("sin_ventana_declarada_por_la_fuente")
    if observado["n"] < minimo:
        motivos.append("muestra_insuficiente")
    if censurado:
        motivos.append("horizonte_censurado_por_historia")
    motivos = sorted(set(motivos), key=MOTIVOS.index)
    bloqueado = bool(motivos)

    return {
        "definicion": "horas entre el PRIMER cruce a WATCH+ sobre el tramo (con la "
                      "ventana cubriendo el inicio del impacto) y el inicio del "
                      "impacto. Solo cuenta si ese inicio lo declaro la fuente "
                      "(`ocurrido_desde` en una revision no backfill)",
        "unidad": "horas",
        "n": observado["n"],
        "p10": None if bloqueado else observado["p10"],
        "mediana": None if bloqueado else observado["mediana"],
        "p90": None if bloqueado else observado["p90"],
        "motivos": motivos,
        "observado": observado,
        "por_fenomeno": por_fenomeno.resultado(bloqueado, minimo),
        "por_rol": por_rol.resultado(bloqueado, minimo),
        "episodios_con_inicio_declarado": episodios_declarados,
        "episodios_sin_aviso_previo": sin_aviso_previo,
        # La otra mitad, con su nombre. No es lead time y no se promedia con el
        # de arriba: mide la distancia entre la corrida del motor y nuestra
        # propia ingesta, y sale positiva por el solo hecho de que el motor
        # corrio antes de que bajaramos el documento.
        "de_nuestra_lectura": {
            "que_mide": "distancia entre la corrida del motor y NUESTRA ingesta "
                        "del hecho (el impacto no tiene inicio declarado por la "
                        "fuente): no es anticipacion del fenomeno",
            "observado": resumen_distribucion(horas_de_lectura),
        },
        "horizonte": {
            "horas_de_historia_de_amenazas": round(horas_de_historia, 2),
            "ventana_maxima_emitida_horas": ventana_maxima_horas,
            # Con 38 h de historia no se puede observar un lead time de 72 h ni
            # aunque el motor lo haya dado: la distribucion esta censurada por la
            # derecha y su p90 es un artefacto de cuando arranco el sistema.
            "censurado": censurado,
        },
    }


def calcular_error_espacial(
    reales: list[dict],
    avisos_por_tramo: dict[int, list[dict]],
    evidencia: dict[int, dict],
    vecinos: dict[int, list[tuple[int, float]]],
    tramos_sin_geometria: set[int],
    *,
    gracia: timedelta,
    radio_km: float = RADIO_ERROR_ESPACIAL_KM,
    motivos_base: list[str] | None = None,
    minimo: int = MUESTRA_MINIMA_DISTRIBUCION,
) -> dict:
    """Cuanto se equivoco el motor de LUGAR, en km. Funcion pura.

    Definicion completa en el docstring del modulo. Los tres bordes:
    varios tramos marcados ⇒ se toma el mas cercano (cota inferior del error) y
    se publica `tramos_marcados` al lado; fuera del radio ⇒ no es error de lugar
    sino ausencia de aviso; impacto sin tramo ⇒ no llega hasta aca (ver
    `clasificar_verdad`).
    """
    kilometros: list[float] = []
    marcados: list[float] = []
    por_fenomeno, por_rol = _Distribucion(), _Distribucion()
    exactos = 0
    sin_aviso_en_el_radio = 0
    sin_geometria = 0

    for ep in reales:
        tramo = ep["tramo_id"]
        if tramo in tramos_sin_geometria:
            sin_geometria += 1
            continue
        candidatos: list[tuple[float, dict]] = []
        for tramo_aviso, km in vecinos.get(tramo, []):
            avisos = _avisos_que_habrian_anticipado(
                ep, avisos_por_tramo.get(tramo_aviso, []), gracia
            )
            if avisos:
                candidatos.append((km, min(avisos, key=lambda a: a["calculado_en"])))
        if not candidatos:
            sin_aviso_en_el_radio += 1
            continue
        km_min, aviso = min(candidatos, key=lambda c: c[0])
        kilometros.append(km_min)
        marcados.append(len(candidatos))
        exactos += km_min == 0.0
        fenomenos, roles = _ejes_de(evidencia.get(aviso["id"]))
        for f in fenomenos:
            por_fenomeno.sumar(f, km_min)
        for r in roles:
            por_rol.sumar(r, km_min)

    observado = resumen_distribucion(kilometros)
    motivos = list(motivos_base or [])
    if observado["n"] < minimo:
        motivos.append("muestra_insuficiente")
    motivos = sorted(set(motivos), key=MOTIVOS.index)
    bloqueado = bool(motivos)

    return {
        "definicion": "km entre el punto medio del tramo donde ocurrio el impacto y "
                      "el del tramo mas cercano que llevaba un aviso WATCH+ capaz "
                      "de anticiparlo (emitido antes, ventana cubriendolo), "
                      f"buscando solo dentro de {radio_km:.0f} km",
        "unidad": "km",
        "n": observado["n"],
        "p10": None if bloqueado else observado["p10"],
        "mediana": None if bloqueado else observado["mediana"],
        "p90": None if bloqueado else observado["p90"],
        "motivos": motivos,
        "observado": observado,
        "por_fenomeno": por_fenomeno.resultado(bloqueado, minimo),
        "por_rol": por_rol.resultado(bloqueado, minimo),
        "radio_km": radio_km,
        # Error 0 sobre el tramo exacto. Coincide con `prediccion.anticipados`
        # por construccion: son las dos caras del mismo acierto.
        "exactos": exactos,
        # Cuantos tramos distintos del radio llevaban un aviso que calificaba.
        # Es el antidoto a la lectura piadosa del minimo: error 0 marcando 10
        # tramos no es punteria, es una escopeta.
        "tramos_marcados": resumen_distribucion(marcados),
        # Ni error de lugar ni acierto: no hubo aviso cerca. Es asunto del
        # recall y se cuenta aparte en vez de inventar una distancia.
        "sin_aviso_en_el_radio": sin_aviso_en_el_radio,
        "episodios_sin_geometria_de_tramo": sin_geometria,
    }


def calcular_brier(
    amenazas: list[dict],
    positivos_por_tramo: dict[int, list[dict]],
    negativos_por_tramo: dict[int, list[dict]],
    *,
    gracia: timedelta,
    eventos_por_amenaza: dict[int, set[int]] | None = None,
    motivos_base: list[str] | None = None,
    pares_minimos: int = PARES_MINIMOS_BRIER,
    negativos_minimos: int = NEGATIVOS_MINIMOS_BRIER,
) -> dict:
    """Calibracion de `amenazas.probabilidad`. Funcion pura.

    La probabilidad se contrasta con un corte total o una ventana completa
    sin impacto. Las observaciones parciales quedan sin resolver.

    Se cuenta aparte cuantos pares son CIRCULARES, que es la otra mitad de "de
    donde sale el resultado". Un par es circular cuando:
      * la amenaza fue forzada por un cierre confirmado (`forzada_por_cierre`):
        el motor no predijo, le dijeron. La regla no esta mal —un cierre
        confirmado ES un cierre— pero puntuarla como prediccion mide la ingesta
        coincidiendo consigo misma; o
      * el impacto que la resuelve se derivo del MISMO hecho que figura en su
        evidencia. `impactos` (mitad positiva) se deriva de `events`, y el motor
        lee `events`: sin este control el Brier calibra el modelo contra su
        propia entrada, que es lo que la migracion 043 pide no hacer.
    """
    pares: list[tuple[float, int]] = []
    sin_resolver = 0
    circulares = 0
    forzados = 0
    mismo_hecho = 0
    # Los mismos pares, sacando los unos que el pipeline se regalo a si mismo.
    # Es el unico Brier que dice algo sobre la CALIBRACION: con 7.244 de 7.459
    # unos circulares (97 %, medido el 2026-08-23), el puntaje global mide
    # cuanto coincide el sistema consigo mismo.
    pares_no_circulares: list[tuple[float, int]] = []
    bins: dict[str, dict] = {}
    por_estado: dict[str, dict] = {}
    eventos_por_amenaza = eventos_por_amenaza or {}

    for a in amenazas:
        positivos = [i for i in positivos_por_tramo.get(a["tramo_id"], [])
                     if i.get("consecuencia", "corte_total") in CONSECUENCIA_NO_TRANSITABLE]
        y = desenlace_de_amenaza(
            a, positivos, negativos_por_tramo.get(a["tramo_id"], []), gracia
        )
        if y is None:
            sin_resolver += 1
            continue
        p = float(a["probabilidad"])
        pares.append((p, y))
        es_circular = False
        if y == 1:
            ini, fin = a["desde"], a["hasta"]
            propios = eventos_por_amenaza.get(a["id"]) or set()
            del_mismo_hecho = any(
                _solapa(e, ini, fin) and e.get("hecho_id") in propios
                for e in positivos
            )
            mismo_hecho += bool(del_mismo_hecho)
            forzados += bool(a.get("forzada_por_cierre"))
            es_circular = bool(del_mismo_hecho or a.get("forzada_por_cierre"))
            circulares += es_circular
        # El MISMO par, sin los unos que el pipeline se regalo a si mismo. Los
        # ceros entran todos: un negativo observado nunca es circular --- lo
        # escribio una fuente vial que estaba mirando y no vio nada (migracion
        # 057), no una amenaza confirmandose sola.
        if not es_circular:
            pares_no_circulares.append((p, y))
        for clave, tabla in (
            (bin_de_probabilidad(p), bins),
            (a["estado"], por_estado),
        ):
            celda = tabla.setdefault(
                str(clave), {"n": 0, "positivos": 0, "suma_probabilidad": 0.0}
            )
            celda["n"] += 1
            celda["positivos"] += y
            celda["suma_probabilidad"] += p

    negativos = sum(1 for _, y in pares if y == 0)
    motivos = list(motivos_base or [])
    if len(pares) < pares_minimos:
        motivos.append("pares_resueltos_insuficientes")
    if negativos < negativos_minimos:
        motivos.append("negativos_observados_insuficientes")
    if pares and circulares > len(pares) / 2:
        motivos.append("pares_resueltos_circulares")
    motivos = sorted(set(motivos), key=MOTIVOS.index)
    bloqueado = bool(motivos)
    puntaje = puntaje_brier(pares)

    def cerrar(tabla: dict[str, dict]) -> dict[str, dict]:
        return {
            k: {
                "n": v["n"],
                "positivos": v["positivos"],
                "probabilidad_media": round(v["suma_probabilidad"] / v["n"], 4),
                # La frecuencia observada ES la calibracion: publicarla con la
                # muestra sesgada a positivos afirmaria que el motor acierta
                # siempre. Las cuentas crudas quedan; la proporcion no.
                "frecuencia_observada": None if bloqueado else _tasa(v["positivos"], v["n"]),
            }
            for k, v in sorted(tabla.items())
        }

    return {
        "definicion": "mean((probabilidad − resultado)^2) sobre pares resueltos. "
                      "resultado 1 = corte total observado en la "
                      "ventana en el mismo tramo. El cero exige cobertura verificada "
                      "de toda la ventana sin impacto.",
        "pares_resueltos": len(pares),
        "positivos": len(pares) - negativos,
        "negativos_observados": negativos,
        # La mayoria, y por eso va arriba: son las amenazas sobre las que el
        # catalogo no dice nada. Contarlas como 0 duplicaria el denominador y
        # mejoraria la calibracion sola, que es el error clasico.
        "sin_resolver": sin_resolver,
        # De donde sale el 1, dicho en numeros: cuantos de los aciertos son el
        # motor prediciendo y cuantos son el pipeline coincidiendo consigo mismo.
        "circulares": {
            "que_mide": "pares con resultado 1 que no son una prediccion "
                        "verificada: la amenaza fue forzada por un cierre "
                        "confirmado, o el impacto se derivo del MISMO hecho que "
                        "figura en su evidencia",
            "total": circulares,
            "forzados_por_cierre": forzados,
            "del_mismo_hecho": mismo_hecho,
        },
        # EL BRIER QUE MIDE CALIBRACION, sacando los unos circulares.
        #
        # Con 7.244 de 7.459 unos circulares (97 %, medido el 2026-08-23), el
        # puntaje global mide cuanto coincide el sistema consigo mismo. Este mide
        # lo otro. Se publica SIEMPRE al lado del global y con su propio conteo,
        # porque un Brier sobre 269 pares y uno sobre 7.513 no son comparables
        # aunque los dos sean numeros entre 0 y 1.
        #
        # Los ceros entran todos: un negativo observado nunca es circular ---
        # lo escribio una fuente vial que estaba mirando y no vio nada
        # (migracion 057), no una amenaza confirmandose sola.
        "no_circular": {
            "que_mide": "Brier sobre los pares que NO son el pipeline "
                        "coincidiendo consigo mismo. Es el unico que dice algo "
                        "sobre si la probabilidad esta calibrada",
            "pares": len(pares_no_circulares),
            "unos": sum(1 for _, y in pares_no_circulares if y == 1),
            "ceros": sum(1 for _, y in pares_no_circulares if y == 0),
            "brier": (
                None
                if bloqueado or len(pares_no_circulares) < pares_minimos
                or sum(1 for _, y in pares_no_circulares if y == 0) < negativos_minimos
                else puntaje_brier(pares_no_circulares)
            ),
            "brier_sobre_pares_resueltos": puntaje_brier(pares_no_circulares),
        },
        "brier": None if bloqueado else puntaje,
        "motivos": motivos,
        # El numero crudo, con su sesgo declarado. NO se lo llama cota: no es una
        # cota matematica. Con los resueltos casi todos en 1, un modelo que
        # prediga siempre alto saca un Brier bajo sin estar calibrado.
        "brier_sobre_pares_resueltos": puntaje,
        "sesgo": "optimista" if negativos < negativos_minimos else "sin_sesgo_conocido",
        "por_bin": cerrar(bins),
        "por_estado": cerrar(por_estado),
    }


def _actividad_de_avisos(cur, desde, hasta, tramos: list[int] | None) -> dict:
    """Avisos únicos del período, incluso si abarcan más de un tramo del alcance."""
    cur.execute(
        """
        SELECT count(*) AS emitidos,
               count(*) FILTER (WHERE a.entrega='entregada' AND a.entregada_en < %(hasta)s) AS entregados,
               count(*) FILTER (WHERE r.respondida_en < %(hasta)s) AS con_decision,
               count(*) FILTER (WHERE i.verificado_en < %(hasta)s AND i.tramo_confirmado
                                  AND i.observado_desde IS NOT NULL) AS con_observacion_situada
          FROM alertas a
          LEFT JOIN alerta_respuestas r ON r.alerta_id=a.id
          LEFT JOIN impactos i ON i.id=r.impacto_id AND i.alerta_id=a.id
         WHERE a.emitida_en >= %(desde)s AND a.emitida_en < %(hasta)s
           AND (%(tramos)s::bigint[] IS NULL OR a.tramo_id=ANY(%(tramos)s)
                OR EXISTS (SELECT FROM alerta_amenaza m WHERE m.alerta_id=a.id
                           AND m.tramo_id=ANY(%(tramos)s)))
        """, {"desde": desde, "hasta": hasta, "tramos": tramos},
    )
    return dict(cur.fetchone())


def correr(
    cur,
    desde: datetime,
    hasta: datetime | None = None,
    incluir_backfill: bool = False,
    gracia_horas: float = GRACIA_HORAS,
    dias_minimos: int = DIAS_MINIMOS,
    impactos_minimos: int = IMPACTOS_MINIMOS,
    alcance: str = "global",
) -> dict:
    """Corre el backtest sobre `[desde, hasta)`. No escribe nada.

    `incluir_backfill=True` NO es un modo de uso: es la contraprueba. Sirve para
    medir cuanto sube el resultado cuando se deja entrar el conocimiento de hoy
    proyectado hacia atras, o sea cuanto habria mentido el backtest. La
    diferencia entre las dos corridas es un numero para el informe, no un
    resultado.
    """
    hasta = hasta or datetime.now(timezone.utc)
    if desde.utcoffset() is None or hasta.utcoffset() is None or hasta <= desde or gracia_horas < 0:
        raise ValueError("Se necesita un período ordenado con zona horaria y tolerancia no negativa")
    gracia = timedelta(hours=gracia_horas)

    amenazas = _leer_amenazas(cur, desde, hasta)
    evidencia = _auditar_evidencia(cur, desde, hasta)
    filas_impacto = _leer_impactos(cur, desde, hasta)

    # ACOTAR EL CORPUS AL ALCANCE FIRMADO.
    #
    # Se filtran las DOS mitades con el mismo conjunto de tramos, y eso no es
    # cosmetico: acotar solo los impactos dejaria avisos de todo el pais contra
    # una verdad de campo de una provincia, o sea una precision inventada.
    #
    # `None` es "sin filtro" y `[]` es "ningun tramo": son opuestos y hay que
    # ramificar sobre `is None`. Ver `completitud.tramos_del_alcance`.
    from .completitud import tramos_del_alcance

    tramos = tramos_del_alcance(cur, alcance)
    if tramos is not None:
        del_alcance = set(tramos)
        amenazas = [a for a in amenazas if a["tramo_id"] in del_alcance]
        filas_impacto = [i for i in filas_impacto if i["tramo_id"] in del_alcance]
        evidencia = {a["id"]: ev for a in amenazas if (ev := evidencia.get(a["id"]))}

    impactos = agrupar_en_episodios(filas_impacto)

    # Las filas de verdad que NO entran al denominador salen con su motivo. Un
    # episodio descartado es una decision del backtest, no un dato ausente.
    declarados = episodios_con_inicio_declarado(cur, impactos, hasta)
    for i in impactos:
        if i["hecho_id"] is not None:
            i["inicio_confirmado"] = (i["hecho_id"], i["desde"]) in declarados
    reales, excluidos = clasificar_verdad(impactos, desde)
    # Una firma sobre la consecuencia de un hecho no certifica que un
    # tramo estuvo vigilado sin interrupciones en la ventana inferida.
    negativos = [
        i for i in impactos if i["consecuencia"] == "sin_impacto"
        and i["verificado"] and i["ubicado"] and i["alerta_id"] is not None
        and i["desde"] is not None and i["hasta"] is not None and i["hasta"] <= hasta
    ]

    # ¿Firmo alguien que el corpus esta completo? No se infiere de nada.
    completitud = completitud_afirmada(cur, desde, hasta, alcance)

    regiones = _regiones_de_tramos(cur, sorted({a["tramo_id"] for a in amenazas}))

    # ------------------------------------------------------------------
    # Honestidad: que amenazas se apoyan en conocimiento que no existia
    # ------------------------------------------------------------------
    con_backfill = del_futuro = forzadas = circulares = abiertas = 0
    con_backfill_mixto = 0
    admisibles: list[dict] = []
    para_anticipo: list[dict] = []
    # Vincular una fila de resultado al mismo evento que originó la
    # estimación mide detección. Eliminarla de todas las medidas predictivas.
    por_hecho: dict[tuple[int, int], dict] = {
        (i["tramo_id"], i["hecho_id"]): i for i in reales if i["hecho_id"] is not None
    }
    for a in amenazas:
        ev = evidencia.get(a["id"]) or {}
        proyectada = bool(ev.get("backfill") and not ev.get("reales"))
        con_backfill += proyectada
        con_backfill_mixto += bool(ev.get("backfill") and ev.get("reales"))
        del_futuro += bool(ev.get("del_futuro"))
        forzadas += bool(a["forzada_por_cierre"])
        if (ev.get("del_futuro") or a["forzada_por_cierre"]
                or (ev.get("backfill") and not incluir_backfill)):
            continue
        a["eventos_de_origen"] = set(ev.get("eventos") or ())
        if any((ep := por_hecho.get((a["tramo_id"], hecho))) and _solapa(ep, a["desde"], a["hasta"])
               for hecho in a["eventos_de_origen"]):
            circulares += 1
            continue
        # Cohorte por inicio del incidente. Una estimación independiente
        # anterior al período o todavía abierta sí pudo anticiparlo.
        para_anticipo.append(a)
        # Cohorte por emisión. Sólo las ventanas cerradas y enteras
        # pueden calificarse como acierto o falso positivo.
        if a["calculado_en"] < desde or a["desde"] < desde:
            continue
        if a["hasta"] > hasta:
            abiertas += 1
            continue
        admisibles.append(a)

    honestidad = {
        "amenazas_aviso": len(amenazas),
        "amenazas_solo_con_backfill": con_backfill,
        "amenazas_con_backfill_mixto": con_backfill_mixto,
        "admisibles_para_anticipo": len(para_anticipo),
        "admisibles_con_cobertura_degradada": sum(bool(a["cobertura_degradada"]) for a in admisibles),
        "amenazas_con_revision_del_futuro": del_futuro,
        "forzadas_por_cierre": forzadas,
        "resultado_del_mismo_hecho": circulares,
        "ventanas_aun_abiertas": abiertas,
        "amenazas_admisibles": len(admisibles),
        "backfill_incluido": incluir_backfill,
        "revisiones_backfill_en_base": _contar_backfill(cur, hasta),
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
        pego = any(
            _avisos_que_habrian_anticipado(i, [a], gracia)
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
    for a in para_anticipo:
        avisos_por_tramo.setdefault(a["tramo_id"], []).append(a)

    pred_ventana, pred_region, pred_tipo = _Contador(), _Contador(), _Contador()
    pred_consecuencia = _Contador()
    # El recall sobre lo que `probabilidad` DE VERDAD afirma. Ver
    # `CONSECUENCIA_NO_TRANSITABLE`.
    no_transitables = 0
    no_transitables_anticipados = 0
    anticipados = 0
    cubiertos_sin_anticipar = 0
    cerca_fuera_de_ventana = 0
    horizontes = sorted({a["ventana_horas"] for a in amenazas})
    for i in reales:
        avisos = avisos_por_tramo.get(i["tramo_id"], [])
        previos = _avisos_que_habrian_anticipado(i, avisos, gracia)
        anticipo = bool(previos)
        cubierto = any(_solapa(i, a["desde"], a["hasta"]) for a in avisos)
        if not cubierto and any(_solapa(i, a["desde"] - gracia, a["hasta"] + gracia) for a in avisos):
            cerca_fuera_de_ventana += 1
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
        # Por CONSECUENCIA, que es el eje que el desglose por tipo no cubre:
        # `obra` y `nieve` pueden dar los dos una `restriccion`, y lo que
        # decide si el motor deberia haberla marcado no es el tipo del hecho
        # sino si la ruta quedo transitable o no.
        pred_consecuencia.sumar(i["consecuencia"], anticipo)
        if i["consecuencia"] in CONSECUENCIA_NO_TRANSITABLE:
            no_transitables += 1
            no_transitables_anticipados += bool(anticipo)
        # El denominador de cada horizonte también incluye los episodios
        # sin alerta. Comparar únicamente los tramos marcados ocultaba omisiones.
        horas_con_anticipo = {a["ventana_horas"] for a in previos}
        for horas in horizontes:
            pred_ventana.sumar(f"{horas}h", horas in horas_con_anticipo)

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
    dias_reales = _dias_de_historia(cur, hasta, tramos)
    verificados = sum(1 for i in reales if i["verificado"])

    def motivos_de(total: int) -> list[str]:
        return (["contraprueba_backfill"] if incluir_backfill else []) + _motivos_de_bloqueo(
            total, dias_reales, dias_minimos, len(reales), impactos_minimos,
            verificados, completitud,
        )

    m_acierto = motivos_de(len(admisibles))
    m_prediccion = motivos_de(len(reales))
    m_deteccion = motivos_de(detectables)

    # ------------------------------------------------------------------
    # LEAD TIME / ERROR ESPACIAL / BRIER
    # ------------------------------------------------------------------
    # Se aplica el mismo filtro de evidencia a las dos cohortes.
    negativos_por_tramo: dict[int, list[dict]] = {}
    for i in negativos:
        negativos_por_tramo.setdefault(i["tramo_id"], []).append(i)

    horas_historia = dias_reales * 24.0
    ventana_maxima = max((a["ventana_horas"] for a in para_anticipo), default=None)

    lead = calcular_lead_time(
        reales,
        avisos_por_tramo,
        evidencia,
        declarados,
        gracia=gracia,
        horas_de_historia=horas_historia,
        ventana_maxima_horas=ventana_maxima,
        motivos_base=motivos_de(len(reales)),
    )

    vecinos, sin_geometria = distancias_entre_tramos(
        cur,
        sorted({i["tramo_id"] for i in reales}),
        sorted(avisos_por_tramo),
        radio_km=RADIO_ERROR_ESPACIAL_KM,
    )
    espacial = calcular_error_espacial(
        reales,
        avisos_por_tramo,
        evidencia,
        vecinos,
        sin_geometria,
        gracia=gracia,
        motivos_base=motivos_de(len(reales)),
    )

    # La probabilidad estima intransitabilidad. Una restricción de peso
    # puede importar al operador, pero no es un corte total.
    cortes_por_tramo = {
        t: [i for i in filas if i["consecuencia"] in CONSECUENCIA_NO_TRANSITABLE]
        for t, filas in por_tramo.items()
    }
    calibracion = calcular_brier(
        admisibles,
        cortes_por_tramo,
        negativos_por_tramo,
        gracia=gracia,
        eventos_por_amenaza={
            k: set(v["eventos"] or ()) for k, v in evidencia.items()
        },
        motivos_base=motivos_de(len(admisibles)),
    )
    for bloque in (lead, espacial, calibracion):
        bloque["amenazas_usadas"] = len(admisibles if bloque is calibracion else para_anticipo)
        bloque["amenazas_descartadas_por_evidencia_del_futuro"] = del_futuro

    motivos = sorted(set(m_acierto) | set(m_prediccion) | set(m_deteccion),
                     key=MOTIVOS.index)
    motivo = "; ".join(GLOSA_MOTIVO[m] for m in motivos) or None

    return {
        "version_metricas": VERSION_METRICAS,
        "avisos_y_decisiones": _actividad_de_avisos(cur, desde, hasta, tramos),
        "ventana": [desde.isoformat(), hasta.isoformat()],
        "dias_ventana": round(dias, 2),
        "dias_historia_amenazas": round(dias_reales, 2),
        # `calculable` habla de las TRES metricas originales (deteccion,
        # prediccion, acierto). Las tres de calidad se bloquean por huecos de
        # otra naturaleza —falta de ceros observados, falta de ventanas
        # declaradas— que no se cierran esperando dias, y meterlas aca haria que
        # una corrida con precision afirmable dijera "no calculable" y se
        # descartara entera. Cada una publica sus motivos y el resumen
        # machine-readable esta en `calculable_por_metrica`.
        "calculable": not motivos,
        "calculable_por_metrica": {
            "deteccion": not m_deteccion,
            "prediccion": not m_prediccion,
            "acierto": not m_acierto,
            "lead_time": not lead["motivos"],
            "error_espacial": not espacial["motivos"],
            "brier": not calibracion["motivos"],
        },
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
            # Va en `parametros` y no suelto: se guarda en `backtest_corridas` y
            # sin el, dos corridas con numeros distintos serian indistinguibles.
            "alcance": alcance,
            "tramos_del_alcance": None if tramos is None else len(tramos),
            "estados_aviso": list(ESTADOS_AVISO),
            "consecuencia_minima": CONSECUENCIA_MINIMA,
            "gracia_horas": gracia_horas,
            "incluir_backfill": incluir_backfill,
            "dias_minimos": dias_minimos,
            "impactos_minimos": impactos_minimos,
            "muestra_minima_distribucion": MUESTRA_MINIMA_DISTRIBUCION,
            "pares_minimos_brier": PARES_MINIMOS_BRIER,
            "negativos_minimos_brier": NEGATIVOS_MINIMOS_BRIER,
            "radio_error_espacial_km": RADIO_ERROR_ESPACIAL_KM,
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
            "definicion": "estimaciones WATCH+ independientes y vencidas que anticiparon "
                          "una restricción verificada o peor sobre el mismo tramo",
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
            "definicion": "episodios verificados con inicio conocido que tenían una "
                          "estimación WATCH+ anterior, en el tramo y dentro del horizonte",
            "anticipados": anticipados,
            "total": len(reales),
            "recall": None if m_prediccion else _tasa(anticipados, len(reales)),
            "motivos": m_prediccion,
            # Sentido contrario al de la precision, y no es simetria rota: los
            # impactos que no registramos son justamente los que no anticipamos,
            # asi que entran al denominador sin entrar al numerador. El recall
            # real solo puede ser MENOR que esto.
            "recall_cota_superior": None if m_prediccion else _tasa(anticipados, len(reales)),
            "cubiertos_sin_anticipar": cubiertos_sin_anticipar,
            "cercanos_fuera_de_ventana": cerca_fuera_de_ventana,
            "por_ventana": pred_ventana.resultado(bool(m_prediccion)),
            "por_tipo_de_hecho": pred_tipo.resultado(bool(m_prediccion)),
            "por_consecuencia": pred_consecuencia.resultado(bool(m_prediccion)),
            "por_region": pred_region.resultado(bool(m_prediccion)),
            # EL RECALL SOBRE LO QUE `probabilidad` AFIRMA, que no es el de arriba.
            # Ver `CONSECUENCIA_NO_TRANSITABLE`: el de arriba mete en el
            # denominador episodios donde la ruta quedo TRANSITABLE, que el motor
            # esta disenado para NO marcar. Los dos se publican; ninguno reemplaza
            # al otro.
            "no_transitable": {
                "definicion": "de los episodios donde NO SE PASABA (`corte_total`), "
                              "cuantos se anticiparon. `corte_parcial` y "
                              "`restriccion` NO entran: la ruta seguia transitable",
                "anticipados": no_transitables_anticipados,
                "total": no_transitables,
                "recall": (None if m_prediccion or no_transitables < max(1, impactos_minimos)
                           else _tasa(no_transitables_anticipados, no_transitables)),
                "recall_cota_superior": (None if m_prediccion or no_transitables < impactos_minimos
                                         else _tasa(no_transitables_anticipados, no_transitables)),
            },
        },
        "deteccion": {
            "definicion": "de los impactos con hecho detras, cuantos ya tenian una "
                          "revision NO backfill al momento de empezar el impacto",
            "detectados": detectados,
            "total": detectables,
            "tasa": None if m_deteccion else _tasa(detectados, detectables),
            "motivos": m_deteccion,
            "tasa_cota_superior": None if m_deteccion else _tasa(detectados, detectables),
            "por_region": det_region.resultado(bool(m_deteccion)),
        },
        # Las tres metricas de calidad: cuando aviso, donde aviso y con que
        # confianza. Ver el docstring del modulo para las definiciones exactas.
        "lead_time": lead,
        "error_espacial": espacial,
        "brier": calibracion,
    }


def _contar_backfill(cur, hasta: datetime) -> dict:
    cur.execute(
        "SELECT motivo::text AS motivo, count(*) AS n FROM event_revisiones "
        "WHERE conocido_desde < %s GROUP BY 1", (hasta,)
    )
    return {f["motivo"]: f["n"] for f in cur.fetchall()}


def _dias_de_historia(cur, hasta: datetime, tramos: list[int] | None) -> float:
    """Dias de historia REAL de amenazas: desde la primera emision hasta ahora.

    Es el numero que decide `calculable`, y se mide sobre `amenazas` y no sobre
    la ventana pedida: pedir `--desde 2020-01-01` no crea historia.
    """
    cur.execute(
        "SELECT min(calculado_en) AS primera, max(calculado_en) AS ultima FROM amenazas "
        "WHERE calculado_en < %s AND (%s::bigint[] IS NULL OR tramo_id=ANY(%s))",
        (hasta, tramos, tramos),
    )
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
