"""Scheduler de ingesta. Uso: uv run scheduler.py

En producción NO se arranca a mano: lo supervisa launchd con
`ops/observatorio.scheduler.plist` (`KeepAlive`), que lo relanza si muere y lo
arranca solo al bootear. Ver ese archivo para el porqué de launchd y no cron.
"""

from __future__ import annotations

import json
import logging
import os
import signal
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from core.db import obtener_conexion
from core.dedup import marcar_vencidos
from core.registro import FuenteNoImplementada, fuentes_implementadas, obtener_fuente
from core.runner import ejecutar_fuente
from core.salud_fuentes import esta_pausada, registrar_resultado

TZ = ZoneInfo("America/Argentina/Buenos_Aires")

log = logging.getLogger("scheduler")

# Cada cuánto late el proceso. 5 min es un compromiso: suficientemente seguido
# para que "hace más de 15 min que no late" sea un diagnóstico rápido, y
# suficientemente espaciado para que el costo sea un UPDATE cada 300 s.
MINUTOS_HEARTBEAT = 5
COMPONENTE_HEARTBEAT = "scheduler"

ARRANCADO_EN = datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# MISFIRE_GRACE_TIME — el default de APScheduler es 1 SEGUNDO
# ---------------------------------------------------------------------------
# Ningún job declaraba `misfire_grace_time`, así que regía el default de
# APScheduler: **1 segundo**. Un job que llega un segundo tarde —por un GIL
# ocupado, una consulta lenta, el pool de hilos lleno con otra fuente— no se
# ejecuta y no avisa: APScheduler loguea el misfire en su propio logger y sigue.
# Es candidato directo a los atrasos de 2 a 6 h que hoy tienen fuentes de 30
# min, porque cada salteo silencioso corre el próximo intento un ciclo entero.
#
# Criterio elegido: **medio ciclo, con piso de 5 minutos**.
#   * Medio ciclo porque si el atraso pasa de eso ya estamos más cerca del
#     próximo turno que del que se perdió; correr ahí amontonaría dos corridas
#     casi juntas y después dejaría un hueco largo. Con `coalesce=True` el
#     salteo cuesta como mucho un ciclo.
#   * Piso de 5 min porque para las fuentes rápidas (30 min) medio ciclo son 15
#     min, pero para cualquier futura fuente de frecuencia corta medio ciclo
#     podría quedar en segundos y volveríamos al problema original.
def gracia_misfire(frecuencia_minutos: int) -> int:
    """Segundos de tolerancia para un job que llega tarde."""
    return max(300, int(frecuencia_minutos) * 60 // 2)


def leer_fuentes_activas() -> list[dict]:
    """Fuentes activas en DB que además tienen implementación.

    Trae también `ultima_corrida` (`max(ingestion_runs.iniciada_en)`), que es lo
    que le permite a `sincronizar` reanclar cada intervalo donde iba y no en
    `ahora + frecuencia`. Ver `proximo_disparo`.
    """
    implementadas = set(fuentes_implementadas())
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT s.clave, s.frecuencia_minutos, s.corredores,
                       (SELECT max(r.iniciada_en) FROM ingestion_runs r
                         WHERE r.source_id = s.id AND NOT r.dry_run) AS ultima_corrida
                  FROM sources s
                 WHERE s.activa
                 ORDER BY s.clave
                """
            )
            filas = cur.fetchall()
    finally:
        con.close()
    return [f for f in filas if f["clave"] in implementadas]


# ---------------------------------------------------------------------------
# A-1: EL PRIMER DISPARO DE CADA INTERVALO
# ---------------------------------------------------------------------------
# `IntervalTrigger(minutes=N)` sin `next_run_time` arranca en `ahora + N`. Con
# un proceso que vive semanas eso es inofensivo; con 13 reinicios en 72 h
# (medido 16–19/08/2026) es una pérdida de datos silenciosa, porque cada
# reinicio TIRA la parte del ciclo que ya había transcurrido y vuelve a empezar
# de cero. Las fuentes de período largo casi no llegan a correr:
#
#   * `conae` (1440 min): CERO corridas entre el 16/08 16:21 y el 19/08.
#   * `fwi`, `dvba`, `fadeeac`, `inundacion`, `sernageomin_alertas` (720 min):
#     UNA corrida en 72 h, las cinco a la misma hora (el último arranque + 12 h).
#   * `tiepre` (60 min y SIN backfill posible: el archivo del SMN se borra al
#     día siguiente): 63 de 168 corridas en 7 días. Esas horas no vuelven.
#
# El arreglo es anclar el primer disparo a la ÚLTIMA CORRIDA REAL y no al
# arranque del proceso: el reloj de la fuente vive en `ingestion_runs`, que
# sobrevive a los reinicios, y no en la memoria de APScheduler, que no.


# Separación mínima entre los primeros disparos de dos fuentes vencidas. Sin
# esto, un arranque después de una noche caída largaría las ~20 fuentes en el
# mismo segundo: 20 descargas y 20 conexiones compitiendo, con el pool de hilos
# lleno y el resto misfireando. 20 s las escalona en ~7 min, que para una fuente
# que ya venía atrasada horas no cambia nada.
SEGUNDOS_ENTRE_ARRANQUES = 20

# Retraso aleatorio que APScheduler suma a CADA disparo. Medido: 18-20 jobs
# vencían en el mismo segundo en cada múltiplo de hora desde el arranque,
# porque todas las frecuencias son divisores de 60 min. Un minuto de jitter los
# desparrama sin correr ninguna cadencia.
JITTER_SEGUNDOS = 60


def proximo_disparo(
    ultima: datetime | None,
    minutos: int,
    ahora: datetime,
    orden: int = 0,
) -> datetime:
    """Cuándo tiene que correr esta fuente por primera vez tras un arranque.

    Tres casos, y los tres importan:

      * **sin corridas previas** (fuente nueva, base recién creada): YA, apenas
        escalonada por `orden`. Esperar un ciclo entero para la primera corrida
        de una fuente que nunca corrió no protege de nada.
      * **corrida reciente**: en `ultima + frecuencia`, que es exactamente donde
        iba antes del reinicio. Esto es todo el arreglo de A-1.
      * **corrida vencida** (pasó más de una frecuencia): YA, escalonada. No
        dentro de N minutos: si `tiepre` lleva 3 h sin correr, la hora que se
        está por perder es ésta.

    `orden` es la posición de la fuente en la tanda que arranca ya, y se
    traduce en `orden * SEGUNDOS_ENTRE_ARRANQUES` de separación. La devuelve el
    llamador (`Programador.sincronizar`), que es quien ve a todas juntas.

    Función pura y separada del scheduler a propósito: es la única lógica
    interesante de la reprogramación y se prueba sin base ni APScheduler
    (`tests/test_scheduler_reanclado.py`).
    """
    if ultima is None:
        return ahora + timedelta(seconds=orden * SEGUNDOS_ENTRE_ARRANQUES)
    debido = ultima + timedelta(minutes=int(minutos))
    if debido <= ahora:
        return ahora + timedelta(seconds=orden * SEGUNDOS_ENTRE_ARRANQUES)
    return debido


def le_toca_correr(clave: str) -> bool:
    """¿La fuente está dentro de su ventana horaria declarada en `sources`?

    La ventana vive en `sources.ventana_desde/hasta` (migración 073) y se
    evalúa con la función SQL `dentro_de_ventana`, la MISMA que usa
    `cobertura_fuentes.atraso_ciclos` para no contar como atraso las horas en
    que a la fuente no le tocaba correr. Antes esto era
    `if clave == "tomtom" and not dentro_de_ventana_tomtom()`: dos copias del
    horario —una en Python, otra implícita en la métrica— que al separarse
    dejaban la métrica mintiendo. Con el dato en la base, cambiar el horario de
    `tomtom` o darle ventana a otra fuente es un UPDATE y nada más.

    Ante una fuente sin fila (imposible, pero el scheduler no es lugar para
    fallar por eso) devuelve True: no correr por las dudas es peor que correr
    de más, y si la base está caída la corrida va a fallar sola.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """SELECT dentro_de_ventana(now(), ventana_desde, ventana_hasta) AS toca,
                          ventana_desde, ventana_hasta
                     FROM sources WHERE clave = %s""",
                (clave,),
            )
            fila = cur.fetchone()
    finally:
        con.close()
    if fila is None:
        return True
    if not fila["toca"]:
        log.info(
            "%s fuera de su ventana horaria (%s-%s ART), salteo",
            clave,
            fila["ventana_desde"],
            fila["ventana_hasta"],
        )
    return bool(fila["toca"])


def _esta_pausada(clave: str) -> str | None:
    """Envoltorio de `salud_fuentes.esta_pausada` con conexión corta, igual criterio
    que `le_toca_correr`. Puede escribir (limpia `pausada_hasta` vencida, ver
    `salud_fuentes.esta_pausada`), así que necesita `commit`.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            motivo = esta_pausada(cur, clave)
        con.commit()
    finally:
        con.close()
    return motivo


def _registrar_resultado_breaker(clave: str, resultado: dict) -> None:
    """Aplica el resultado de la corrida al cortacircuito (`core/salud_fuentes.py`).

    Nunca propaga: un fallo acá (por ejemplo, la base momentáneamente
    ocupada) no puede tumbar el job después de que ya se hizo lo caro, que es
    correr la fuente. La corrida ya quedó registrada en `ingestion_runs`
    aunque el cortacircuito no se entere esta vez.
    """
    try:
        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                motivo = registrar_resultado(
                    cur, clave, resultado["estado"], resultado.get("clase_fallo")
                )
            con.commit()
        finally:
            con.close()
        if motivo:
            log.warning("%s pausada por el cortacircuito: %s", clave, motivo)
    except Exception:
        log.exception("Falló registrar_resultado del cortacircuito para %s", clave)


def job_fuente(clave: str, corredores: list[str]) -> None:
    try:
        motivo = _esta_pausada(clave)
    except Exception:
        # Un fallo consultando la pausa no puede impedir que la fuente corra:
        # es peor que un cortacircuito roto bloquee todo el pipeline a que dé
        # un falso negativo ocasional.
        motivo = None
        log.exception("Falló la consulta de pausa de %s; se deja correr", clave)
    if motivo:
        log.info("%s pausada: %s", clave, motivo)
        return
    if not le_toca_correr(clave):
        return
    try:
        clase = obtener_fuente(clave)
    except FuenteNoImplementada as exc:
        log.warning("%s", exc)
        return
    # Solo las fuentes cuya descarga depende del corredor se corren una vez por
    # corredor (ver `FuenteBase.itera_corredores`). El resto baja siempre lo
    # mismo: iterar multiplicaria descargas y gasto de LLM por nada.
    a_correr = list(corredores or []) if clase.itera_corredores else []
    for corredor in a_correr or [None]:
        try:
            # Segundo cerrojo, sólo para tomtom: su propia guarda interna
            # (`respetar_ventana`) protege la cuota mensual de la API si alguna
            # vez `le_toca_correr` dijera que sí por un desfasaje de reloj. El
            # CLI la deja en False para poder probar a cualquier hora.
            fuente = clase(respetar_ventana=True) if clave == "tomtom" else clase()
            resultado = ejecutar_fuente(fuente, corredor=corredor)
            log.info("%s/%s -> %s", clave, corredor or "-", resultado["estado"])
            # El scheduler nunca corre con `--dry-run` (eso es sólo del CLI),
            # así que `resultado` siempre corresponde a una corrida real.
            _registrar_resultado_breaker(clave, resultado)
        except Exception:
            log.exception("Falló la corrida de %s (%s)", clave, corredor)


def job_marcar_vencidos() -> None:
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cantidad = marcar_vencidos(cur)
        con.commit()
        log.info("eventos marcados vencidos: %d", cantidad)
    except Exception:
        con.rollback()
        log.exception("Falló marcar_vencidos")
    finally:
        con.close()


def job_heartbeat(componente: str = COMPONENTE_HEARTBEAT) -> None:
    """Deja constancia de que el proceso está vivo AHORA.

    Sin esto, la única evidencia de que el scheduler corre era que aparecieran
    `ingestion_runs` nuevas, y eso no distingue "el proceso murió" de "las
    fuentes no publicaron nada": el sistema se queda quieto y parece sano. Con
    `tiepre` (SMN) eso deja de ser un detalle — su archivo se borra al día
    siguiente y no admite backfill, así que un día sin correr se pierde para
    siempre. Lo mismo `ina_pluviometros` (INA): la vista horaria retiene 24 h.

    Escribe también `pid`: si el latido está al día pero el pid cambia todo el
    tiempo, el proceso se está muriendo y `KeepAlive` lo relanza en loop, que es
    una falla distinta de "murió y no volvió" y se arregla distinto.

    Nunca propaga: un fallo escribiendo el latido no puede tirar el scheduler.

    `componente` es parámetro y no una constante fija por un motivo concreto: el
    test de este job lo llamaba con el nombre real y **pisaba el latido del
    scheduler de producción**, dejando un `pid` que no existía. Una prueba que
    corrompe la señal de vida del sistema es peor que no tener la prueba.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO heartbeats (componente, latido_en, pid, arrancado_en, detalle)
                VALUES (%s, now(), %s, %s, %s::jsonb)
                ON CONFLICT (componente) DO UPDATE SET
                    latido_en = excluded.latido_en,
                    pid = excluded.pid,
                    arrancado_en = excluded.arrancado_en,
                    detalle = excluded.detalle
                """,
                (
                    componente,
                    os.getpid(),
                    ARRANCADO_EN,
                    json.dumps({"intervalo_min": MINUTOS_HEARTBEAT}),
                ),
            )
        con.commit()
        log.debug("latido de %s (pid %s)", componente, os.getpid())
    except Exception:
        con.rollback()
        log.exception("Falló el heartbeat")
    finally:
        con.close()


def job_amenazas() -> None:
    """Motor de probabilidad por tramo. Corre DESPUES de la ingesta.

    Cada 30 min y no por corredor: lee todo lo que hay en base (eventos, clima,
    nivel de rio) y no descarga nada, asi que iterar corredores solo duplicaria
    trabajo. Va junto a `marcar_vencidos` porque necesita el estado de los
    eventos ya actualizado: una amenaza sostenida por un evento que en realidad
    vencio es exactamente el falso positivo que hay que evitar.
    """
    from core.probabilidad import calcular_amenazas

    con = obtener_conexion()
    try:
        resumen = calcular_amenazas(con)
        for ventana, datos in sorted(resumen["ventanas"].items()):
            log.info("amenazas %sh: %s", ventana, datos["distribucion"])
    except Exception:
        con.rollback()
        log.exception("Falló el cálculo de amenazas")
    finally:
        con.close()


def job_alertas() -> None:
    """Emite las alertas de las corridas de amenazas que todavia no se miraron.

    Va DESPUES de `job_amenazas` y no adentro: el productor de alertas lee un
    cursor propio (`alertas_corridas`) y se banca perfectamente que el motor
    haya corrido tres veces sin que este job pasara. Separarlos ademas evita que
    un webhook lento atrase el calculo de la probabilidad, que es lo caro.

    Nunca propaga: una falla del canal no puede tirar el scheduler, y la alerta
    ya quedo registrada antes de intentar entregarla.
    """
    from core.alertas import evaluar

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resumen = evaluar(cur)
        con.commit()
        log.info(
            "alertas: emitidas=%s candidatos=%s grupos=%s suprimidas=%s entrega=%s",
            resumen["emitidas"],
            resumen["candidatos"],
            resumen["grupos"],
            resumen["suprimidas"],
            resumen["entrega"],
        )
    except Exception:
        con.rollback()
        log.exception("Falló la emisión de alertas")
    finally:
        con.close()


def job_impactos() -> None:
    """Cataloga que consecuencia tuvo cada hecho de calzada que se cerro.

    Va DESPUES de `marcar_vencidos`, porque deriva de los hechos que acaban de
    pasar a `vencido`: un hecho todavia abierto no tiene consecuencia que
    registrar. Y va antes que nada mas en el orden de valor a largo plazo: es la
    unica tabla del sistema cuyo contenido no se puede recuperar despues. Sin
    catalogo no hay calibracion posible de ningun umbral, solo anecdotas de
    eventos extremos (WMO-No. 1150).
    """
    from core.impactos import (
        refrescar_vigilancia,
        registrar_impactos_de_hechos_cerrados,
        registrar_no_impactos,
    )

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            resumen = registrar_impactos_de_hechos_cerrados(cur)
        con.commit()
        log.info("impactos: %s", resumen)

        # La mitad NEGATIVA: se cruzo el umbral oficial y no paso nada. Es la
        # que la OMM identifica como el cuello de botella de la calibracion —
        # sin ella solo se miden falsos positivos— y no cuesta ninguna ingesta
        # extra: los datos ya estan en la base.
        #
        # La vigilancia va PRIMERO y en su propia transaccion: define que
        # tramos son observables, y sin eso un tramo que nadie mira se
        # registraria como "no paso nada" cuando en realidad nadie estaba
        # mirando. Su cobertura demostrada crece con cada reporte nuevo, asi
        # que se refresca seguido y no una vez.
        with con.cursor() as cur:
            vigilancia = refrescar_vigilancia(cur)
        con.commit()
        log.info("vigilancia: %s", vigilancia)

        with con.cursor() as cur:
            negativos = registrar_no_impactos(cur)
        con.commit()
        log.info("no-impactos: %s", negativos)
    except Exception:
        con.rollback()
        log.exception("Falló el registro de impactos")
    finally:
        con.close()


def job_cipet() -> None:
    """Vigilante de carpeta del catálogo de servicios de emergencia (CIPET).

    **No es una fuente de ingesta**: no tiene fila en `sources`, no produce
    `events` y no toca `amenazas`. Es un catálogo estático (hospitales,
    comisarías, bomberos) con un vigilante de carpeta encima, y hace falta el
    vigilante porque los KMZ llegan por mail todos los días y la carga no puede
    depender de que alguien se acuerde.

    El dato tiene tres años (la `fecha_de_a` más nueva es de 2023), así que lo
    esperado es `sin_novedad` en las tres categorías casi todos los días. Que sea
    lo esperado es justamente el motivo de registrarlo: `servicios_cargas` es lo
    único que puede contestar si el archivo alguna vez cambia.

    Cada archivo se mueve a `procesados/AAAA-MM-DD/` (o a `fallidos/` si revienta)
    y uno que falla no frena a los demás. Nunca propaga: un KMZ roto no puede
    tirar el scheduler.
    """
    from sources.cipet.carga import cargar_directorio

    try:
        resultados = cargar_directorio(mover=True)
    except Exception:
        log.exception("Falló la carga de servicios de emergencia (CIPET)")
        return

    if not resultados:
        log.debug("cipet: sin archivos nuevos")
        return
    for r in resultados:
        if "error" in r:
            log.error("cipet: %s falló: %s", r["archivo"], r["error"])
        else:
            log.info("cipet: %s", r)


class Programador:
    """Reprograma los jobs de fuentes cada 10 min para tomar cambios en `activa`."""

    def __init__(self, scheduler: BlockingScheduler):
        self.scheduler = scheduler
        self.actuales: dict[str, int] = {}

    def sincronizar(self) -> None:
        fuentes = {f["clave"]: f for f in leer_fuentes_activas()}

        for clave in list(self.actuales):
            if clave not in fuentes or fuentes[clave]["frecuencia_minutos"] != self.actuales[clave]:
                self.scheduler.remove_job(f"fuente:{clave}")
                del self.actuales[clave]
                log.info("job removido: %s", clave)

        ahora = datetime.now(TZ)
        nuevas = [(c, f) for c, f in fuentes.items() if c not in self.actuales]
        # Las que ya están vencidas arrancan YA y se escalonan entre sí; el
        # turno se reparte por cuánto hace que no corren, así que la más
        # atrasada es la primera de la fila. Las que todavía no vencieron se
        # programan donde iban y no consumen turno.
        _NUNCA = datetime.min.replace(tzinfo=timezone.utc)
        nuevas.sort(key=lambda par: par[1]["ultima_corrida"] or _NUNCA)

        turno = 0
        for clave, fila in nuevas:
            minutos = int(fila["frecuencia_minutos"] or 60)
            gracia = gracia_misfire(minutos)
            arranque = proximo_disparo(fila["ultima_corrida"], minutos, ahora)
            if arranque <= ahora:
                arranque = proximo_disparo(fila["ultima_corrida"], minutos, ahora, turno)
                turno += 1
            self.scheduler.add_job(
                job_fuente,
                trigger=IntervalTrigger(
                    minutes=minutos,
                    timezone=TZ,
                    jitter=JITTER_SEGUNDOS,
                ),
                id=f"fuente:{clave}",
                args=[clave, list(fila["corredores"] or [])],
                max_instances=1,
                coalesce=True,
                misfire_grace_time=gracia,
                # Acá está el arreglo de A-1: el primer disparo sale de la
                # última corrida real, no de `ahora + frecuencia`.
                next_run_time=arranque,
            )
            self.actuales[clave] = minutos
            log.info(
                "job programado: %s cada %d min (gracia %d s, primer disparo %s, "
                "última corrida %s)",
                clave, minutos, gracia,
                arranque.astimezone(TZ).strftime("%d/%m %H:%M:%S"),
                fila["ultima_corrida"].astimezone(TZ).strftime("%d/%m %H:%M:%S")
                if fila["ultima_corrida"] else "nunca",
            )

        if not self.actuales:
            log.warning("no hay fuentes implementadas activas para programar")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    scheduler = BlockingScheduler(timezone=TZ)
    programador = Programador(scheduler)
    programador.sincronizar()

    scheduler.add_job(
        job_marcar_vencidos,
        trigger=IntervalTrigger(minutes=30, timezone=TZ),
        id="marcar_vencidos",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(30),
    )
    scheduler.add_job(
        job_amenazas,
        # 5 min despues de marcar_vencidos, para que corra sobre eventos ya cerrados.
        trigger=IntervalTrigger(minutes=30, timezone=TZ, start_date=datetime.now(TZ) + timedelta(minutes=5)),
        id="amenazas",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(30),
    )
    scheduler.add_job(
        job_impactos,
        # 3 min despues de marcar_vencidos y antes de amenazas: cataloga lo que
        # acaba de cerrarse, sin competir con el motor por la misma conexion.
        trigger=IntervalTrigger(
            minutes=30, timezone=TZ, start_date=datetime.now(TZ) + timedelta(minutes=3)
        ),
        id="impactos",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(30),
    )
    scheduler.add_job(
        job_alertas,
        # 8 min despues de `marcar_vencidos`, o sea 3 min despues de que arranque
        # `amenazas`: alcanza para que la corrida del motor ya haya escrito sus
        # cambios de estado. Si no llego, no se pierde nada — el cursor de
        # `alertas_corridas` la toma en la vuelta siguiente.
        trigger=IntervalTrigger(
            minutes=30, timezone=TZ, start_date=datetime.now(TZ) + timedelta(minutes=8)
        ),
        id="alertas",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(30),
    )
    scheduler.add_job(
        job_cipet,
        # Cada 60 min. No hay nada que perder si se saltea una vuelta: los KMZ
        # se quedan en la carpeta hasta que alguien los procese, al revés que
        # `tiepre`, cuyo archivo se borra al día siguiente.
        trigger=IntervalTrigger(minutes=60, timezone=TZ),
        id="cipet",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(60),
    )
    scheduler.add_job(
        programador.sincronizar,
        trigger=IntervalTrigger(minutes=10, timezone=TZ),
        id="sincronizar_fuentes",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(10),
    )
    scheduler.add_job(
        job_heartbeat,
        trigger=IntervalTrigger(minutes=MINUTOS_HEARTBEAT, timezone=TZ),
        id="heartbeat",
        max_instances=1,
        coalesce=True,
        # Única excepción a la regla de medio ciclo: el latido se ejecuta SIEMPRE,
        # por tarde que llegue (`None` = sin límite). Un latido atrasado no es un
        # dato viejo, es la prueba de que el proceso sigue vivo aunque venga
        # peleando; saltearlo lo haría parecer muerto justo cuando el sistema
        # está bajo presión, que es cuando más importa saberlo.
        misfire_grace_time=None,
        # Primer latido inmediato: si arrancás con launchd y querés confirmar en
        # 10 s que quedó vivo, no se puede depender de esperar 5 minutos.
        next_run_time=datetime.now(TZ),
    )

    log.info("scheduler arrancado (TZ %s, pid %s)", TZ, os.getpid())

    # SIGTERM es como launchd pide que un proceso termine (`launchctl stop`,
    # `unload`, apagado). Sin esto el default de Python mata el proceso en el
    # acto y una corrida a medias queda con la transaccion abierta hasta que
    # Postgres la limpia. `shutdown()` deja terminar lo que esta corriendo.
    def apagar(_sig, _frame):
        log.info("SIGTERM recibido: apagando ordenadamente")
        scheduler.shutdown(wait=True)

    signal.signal(signal.SIGTERM, apagar)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("scheduler detenido")


if __name__ == "__main__":
    main()
