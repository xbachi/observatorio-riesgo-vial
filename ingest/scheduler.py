"""Scheduler de ingesta. Uso: uv run scheduler.py"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from core.db import obtener_conexion
from core.dedup import marcar_vencidos
from core.registro import FuenteNoImplementada, fuentes_implementadas, obtener_fuente
from core.runner import ejecutar_fuente
from sources.tomtom.fuente import VENTANA_HORARIA as VENTANA_TOMTOM
from sources.tomtom.fuente import dentro_de_ventana as dentro_de_ventana_tomtom

TZ = ZoneInfo("America/Argentina/Buenos_Aires")

log = logging.getLogger("scheduler")


def leer_fuentes_activas() -> list[dict]:
    """Fuentes activas en DB que además tienen implementación."""
    implementadas = set(fuentes_implementadas())
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT clave, frecuencia_minutos, corredores FROM sources WHERE activa ORDER BY clave"
            )
            filas = cur.fetchall()
    finally:
        con.close()
    return [f for f in filas if f["clave"] in implementadas]


def job_fuente(clave: str, corredores: list[str]) -> None:
    if clave == "tomtom" and not dentro_de_ventana_tomtom():
        log.info("tomtom fuera de ventana 05-21 ART, salteo")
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
            # tomtom respeta la ventana horaria cuando corre desde el scheduler.
            fuente = clase(respetar_ventana=True) if clave == "tomtom" else clase()
            resultado = ejecutar_fuente(fuente, corredor=corredor)
            log.info("%s/%s -> %s", clave, corredor or "-", resultado["estado"])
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

        for clave, fila in fuentes.items():
            if clave in self.actuales:
                continue
            minutos = int(fila["frecuencia_minutos"] or 60)
            self.scheduler.add_job(
                job_fuente,
                trigger=IntervalTrigger(minutes=minutos, timezone=TZ),
                id=f"fuente:{clave}",
                args=[clave, list(fila["corredores"] or [])],
                max_instances=1,
                coalesce=True,
            )
            self.actuales[clave] = minutos
            log.info("job programado: %s cada %d min", clave, minutos)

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
    )
    scheduler.add_job(
        job_amenazas,
        # 5 min despues de marcar_vencidos, para que corra sobre eventos ya cerrados.
        trigger=IntervalTrigger(minutes=30, timezone=TZ, start_date=datetime.now(TZ) + timedelta(minutes=5)),
        id="amenazas",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        programador.sincronizar,
        trigger=IntervalTrigger(minutes=10, timezone=TZ),
        id="sincronizar_fuentes",
        max_instances=1,
        coalesce=True,
    )

    log.info("scheduler arrancado (TZ %s)", TZ)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("scheduler detenido")


if __name__ == "__main__":
    main()
