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
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from core.config_frescura import aviso_de_config_vieja
from core.db import obtener_conexion
from core.dlq import aviso_de_fallos_pendientes
from core.dedup import marcar_vencidos
from core.registro import FuenteNoImplementada, fuentes_implementadas, obtener_fuente
from core.runner import ejecutar_fuente
from core.salud_alertas import aviso_de_canal_mudo
from core.salud_fuentes import (
    aviso_de_fuentes_intermitentes,
    esta_pausada,
    registrar_resultado,
)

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


def _claves_del_registro_en_disco() -> set[str]:
    """Claves del dict `FUENTES` leyendo el ARCHIVO de `core.registro`, no el modulo.

    Se parsea con `ast` en vez de importar o recargar: importar ya se hizo al
    arrancar (y eso es justo lo que quedo viejo), y `importlib.reload` sobre el
    registro obligaria a recargar cada modulo de fuente. Acá sólo hace falta
    saber QUE claves declara el archivo de hoy, no construir las clases.

    Ante cualquier problema devuelve el conjunto vacío: este helper existe para
    afinar una advertencia, y una advertencia no puede voltear al scheduler.
    """
    try:
        import ast
        from pathlib import Path
        import core.registro as registro_modulo

        arbol = ast.parse(Path(registro_modulo.__file__).read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.AnnAssign | ast.Assign):
                continue
            destinos = [nodo.target] if isinstance(nodo, ast.AnnAssign) else nodo.targets
            if not any(isinstance(d, ast.Name) and d.id == "FUENTES" for d in destinos):
                continue
            if isinstance(nodo.value, ast.Dict):
                return {
                    c.value for c in nodo.value.keys
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)
                }
    except Exception:  # noqa: BLE001 - ver docstring
        log.debug("no se pudo leer el registro en disco para el aviso de fuentes", exc_info=True)
    return set()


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

    # LO QUE ESTA DB DICE QUE HAY QUE CORRER Y ESTE PROCESO NO PUEDE.
    #
    # `implementadas` sale de `core.registro.FUENTES`, un dict de modulo que se
    # arma con los imports **al arrancar el proceso**. `sincronizar` corre cada
    # 10 min y relee la DB, pero NO relee el codigo: una fuente agregada al
    # registro despues del arranque queda `activa` en `sources`, no esta en
    # `FUENTES`, y este filtro la descarta **en silencio**. La fuente nunca
    # corre y nada avisa.
    #
    # Medido el 2026-08-21: `pna_web` entro al registro el 20/08 a las 12:17 y
    # el scheduler venia corriendo desde las 08:02. Resultado: 20 h sin correr
    # con cadencia de 6 h, `alturas_pna` con un dia de atraso, y CERO lineas de
    # `job programado: pna_web` en el log. Lo mismo con `vialidad_neuquen`,
    # `vialidad_santa_cruz_agvp` y `vialidad_san_juan`, dadas de alta ese dia.
    #
    # No se recarga el modulo a proposito: `importlib.reload` sobre el registro
    # obligaria a recargar tambien cada modulo de fuente, y un registro a medio
    # recargar es peor que uno viejo. Lo que se arregla es el SILENCIO — el
    # scheduler corre supervisado con `KeepAlive`, asi que reiniciarlo es barato;
    # lo caro era no enterarse.
    # Se avisa SOLO de las que el registro EN DISCO ya conoce: una fuente activa
    # sin implementacion en ningun lado (`manual`, que se carga desde /carga y
    # el scheduler no ingiere) no es un problema y avisar de ella seria ruido
    # cada 10 minutos. La diferencia entre "todavia no existe" y "existe pero
    # este proceso no la tiene cargada" es justo la que hay que ver.
    faltantes = sorted(
        ({f["clave"] for f in filas} - implementadas) & _claves_del_registro_en_disco()
    )
    if faltantes:
        log.warning(
            "%d fuente(s) activa(s) que este proceso NO puede correr: %s. Estan en el "
            "registro EN DISCO pero no en memoria, o sea que entraron despues del "
            "arranque. No se van a ejecutar hasta reiniciar el scheduler "
            "(launchctl kickstart -k gui/$UID/observatorio.scheduler).",
            len(faltantes), ", ".join(faltantes),
        )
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
            if (resultado.get("clase_fallo") in {"RATE_LIMIT", "CIRCUIT_OPEN", "AUTH"}
                    or resultado.get("pausa_hasta")):
                break  # el límite es de la fuente, no sólo de este corredor
        except Exception:
            log.exception("Falló la corrida de %s (%s)", clave, corredor)


#: Cuántas filas borra cada lote de la purga de evidencia. El DELETE con join
#: sobre la tabla entera arma un hash join que pide un archivo temporal enorme:
#: el 2026-08-21, con el disco lleno, fallaba con "could not create temporary
#: file". Por lotes acotados usa el índice `ix_amenazas_info_calculado_en` y no
#: necesita temporal.
LOTE_PURGA_EVIDENCIA = 50_000
#: Tope de lotes por corrida. La purga es de mantenimiento: si hay más para
#: borrar, lo termina la corrida siguiente en vez de tomarse la conexión una hora.
MAX_LOTES_PURGA = 20
#: Retención del PRONÓSTICO en `weather_samples`. El número es el que declara
#: `sources/clima/FUENTE.md`: 180 días «alcanzan para medir el sesgo del
#: pronóstico sobre dos estaciones completas, que es para lo único que sirve
#: guardarlo». No toca las observaciones, que crecen para siempre a propósito.
DIAS_PRONOSTICO_WEATHER = 180


#: Días de autonomía por debajo de los cuales se avisa aunque SOBRE espacio.
#:
#: Un umbral de nivel ("10 GB libres") no dice si eso son tres días o tres años.
#: Medido el 2026-08-23: `amenazas` crece 150.000-215.000 filas por día, o sea
#: 300-500 MB diarios, y por diseño NO se purga (es el insumo del backtest). Con
#: 58 GB libres eso da ~150 días, pero entre el WARNING de 10 GB y el CRITICO de
#: 3 GB hay apenas **18 días** --- muy poco para decidir e implementar una
#: política de retención sobre la tabla que el proyecto declara intocable.
#: Avisar por TENDENCIA convierte un nivel en una fecha, que es lo accionable.
DIAS_DE_AUTONOMIA_AVISO = 60

#: Umbrales de espacio libre en el volumen donde vive Postgres. El WARNING
#: existe para enterarse ANTES: el 2026-08-21 el disco llego a 137 MB y nos
#: enteramos porque `psql` no podia crear un archivo temporal — y con el disco
#: lleno ni siquiera se podia correr el DELETE que lo habria limpiado.
GB_LIBRES_AVISO = 10.0
GB_LIBRES_CRITICO = 3.0


def job_espacio_en_disco() -> None:
    """Avisa cuando queda poco disco donde vive la base.

    No borra nada ni pausa nada: sólo mira y grita. Las tablas que crecen tienen
    su propia política de retención (`job_purgar_evidencia`), y las que NO se
    pueden purgar —`amenazas`, que es el insumo del backtest— necesitan una
    decisión humana, no una automática.
    """
    try:
        import shutil

        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                directorio = os.environ.get("OBSERVATORIO_DISCO_PG")
                if not directorio:
                    cur.execute("SHOW data_directory")
                    fila = cur.fetchone()
                    directorio = (fila or {}).get("data_directory") or "/"
                cur.execute("SELECT pg_database_size(current_database()) AS n")
                base_bytes = int((cur.fetchone() or {}).get("n") or 0)
        finally:
            con.close()

        uso = shutil.disk_usage(directorio)
        libres_gb = uso.free / 1024**3
        base_gb = base_bytes / 1024**3

        # Cuanto dura lo que queda. Se estima con el crecimiento REAL de los
        # ultimos 7 dias de `amenazas`, que es lo que empuja la base, en vez de
        # un numero fijo que envejece.
        dias = None
        try:
            con = obtener_conexion()
            try:
                with con.cursor() as cur:
                    cur.execute(
                        """
                        SELECT count(*) AS filas,
                               pg_total_relation_size('amenazas')::float
                                 / NULLIF((SELECT count(*) FROM amenazas), 0) AS bytes_fila
                          FROM amenazas
                         WHERE calculado_en > now() - interval '7 days'
                        """
                    )
                    f = cur.fetchone() or {}
            finally:
                con.close()
            por_dia_gb = (f.get("filas") or 0) * (f.get("bytes_fila") or 0) / 7 / 1024**3
            if por_dia_gb > 0:
                dias = (libres_gb - GB_LIBRES_CRITICO) / por_dia_gb
        except Exception:  # noqa: BLE001 - la proyeccion no puede tirar el aviso
            log.debug("no se pudo proyectar el crecimiento del disco", exc_info=True)

        if dias is not None and dias < DIAS_DE_AUTONOMIA_AVISO and libres_gb >= GB_LIBRES_AVISO:
            log.warning(
                "disco: quedan %.1f GB (base %.1f GB) y al ritmo de los ultimos 7 dias "
                "eso son ~%.0f dias. `amenazas` no se purga por diseño (es el insumo "
                "del backtest), asi que la retencion es una decision humana y conviene "
                "tomarla ANTES de que el aviso por nivel deje 18 dias de margen.",
                libres_gb, base_gb, dias,
            )

        if libres_gb < GB_LIBRES_CRITICO:
            log.error(
                "DISCO CRITICO: %.1f GB libres en %s (la base ocupa %.1f GB). Postgres "
                "puede quedarse sin espacio para archivos temporales y fallar a mitad "
                "de transaccion.", libres_gb, directorio, base_gb,
            )
        elif libres_gb < GB_LIBRES_AVISO:
            log.warning(
                "poco disco: %.1f GB libres en %s (la base ocupa %.1f GB)",
                libres_gb, directorio, base_gb,
            )
        else:
            log.debug("disco: %.1f GB libres, base %.1f GB, ~%s dias de autonomia",
                      libres_gb, base_gb, f"{dias:.0f}" if dias else "?")
    except Exception:
        log.exception("Falló el chequeo de espacio en disco")


def job_purgar_evidencia() -> None:
    """Borra la evidencia de las amenazas INFO más viejas que la retención.

    POR QUÉ ESTE JOB EXISTE
    `purgar_evidencia_amenazas()` está en la base desde la migración 034 y
    **nunca la llamó nadie** — la propia migración lo dice: *"La purga NO está
    automatizada a propósito […] se corre a mano o desde el scheduler cuando el
    volumen moleste"*. El volumen molestó: el 2026-08-21 `amenaza_evidencia`
    llegó a **2,88 GB con 2,34 M filas en 6 días** y **llenó el disco de la
    máquina** (137 MB libres), lo que además dejó a Postgres sin espacio para
    los archivos temporales del propio DELETE que la habría limpiado. Purgada a
    mano bajó a 783 MB y la base de 7,7 GB a 5,6 GB.

    QUÉ BORRA Y QUÉ NO (la política es de la migración 034, no de acá)
    Sólo `amenaza_evidencia` de amenazas en **INFO** más viejas que `dias`.
    Nunca la evidencia de WATCH/WARNING/CRITICAL —esa es la que hay que poder
    auditar— y **nunca una fila de `amenazas`**, que es la serie de predicciones
    y el insumo del backtest.

    Se hace por lotes: ver `LOTE_PURGA_EVIDENCIA`.
    """
    from core.probabilidad import cargar_reglas

    _ret = cargar_reglas().get("retencion") or {}
    dias = int(_ret.get("dias_evidencia_info", 30))
    # Más corto que la evidencia (30 d) a propósito: `senales` pesa ~1,4 kB por
    # fila INFO contra los ~180 bytes de lo que la pantalla realmente usa, así
    # que es lo que más rápido crece y lo que menos se mira.
    dias_senales = int(_ret.get("dias_senales_info", 14))
    borradas = 0
    con = obtener_conexion()
    try:
        for _ in range(MAX_LOTES_PURGA):
            with con.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM amenaza_evidencia
                     WHERE ctid IN (
                        SELECT ev.ctid
                          FROM amenaza_evidencia ev
                          JOIN amenazas a ON a.id = ev.amenaza_id
                         WHERE a.estado = 'INFO'
                           AND a.calculado_en < now() - make_interval(days => %s)
                         LIMIT %s)
                    """,
                    (dias, LOTE_PURGA_EVIDENCIA),
                )
                en_el_lote = cur.rowcount or 0
            con.commit()
            borradas += en_el_lote
            if en_el_lote < LOTE_PURGA_EVIDENCIA:
                break
        if borradas:
            log.info(
                "purga de evidencia: %d filas de amenazas INFO de mas de %d dias",
                borradas, dias,
            )

        # SEGUNDA FUNCION HUERFANA, misma historia que la primera.
        #
        # `purgar_pronosticos_weather(dias=180)` esta en la base desde la
        # migracion 025 y la citan `tests/` y `sources/clima/FUENTE.md`, que
        # ademas declara el presupuesto suponiendo que corre: *"55,6 M filas
        # ~= 23 GB que se mantienen PLANOS"*. Nunca la llamo nadie: ni el
        # scheduler ni el CLI. El plano no era plano.
        #
        # Borra solo `weather_samples` con `es_pronostico` emitidos hace mas de
        # `dias`, y **nunca toca observaciones**, que son la serie contra la que
        # se mide todo lo demas.
        with con.cursor() as cur:
            cur.execute("SELECT purgar_pronosticos_weather(%s) AS n", (DIAS_PRONOSTICO_WEATHER,))
            pronosticos = int((cur.fetchone() or {}).get("n") or 0)
        con.commit()
        if pronosticos:
            log.info(
                "purga de pronostico: %d filas de weather_samples de mas de %d dias",
                pronosticos, DIAS_PRONOSTICO_WEATHER,
            )

        # TERCER BLOQUE: el jsonb explicativo de los INFO viejos (migración 141).
        #
        # Mismo argumento que el primero, aplicado una tabla más arriba. Medido
        # el 2026-08-23: de los 3.412 MB de `amenazas`, 2,36 GB eran `senales` +
        # `composicion` + `procedencia` de filas INFO --- el 69 % de la tabla
        # explicando tramos donde no pasaba nada --- y se escribían 206.433 INFO
        # por día, acelerando.
        #
        # NO borra filas: la serie de predicciones que lee el backtest queda
        # entera, y `senales_nombres` / `solo_medicion` sobreviven porque desde
        # la 141 las mantiene un trigger en vez de ser columnas generadas.
        senales_purgadas = 0
        for _ in range(MAX_LOTES_PURGA):
            with con.cursor() as cur:
                cur.execute(
                    "SELECT purgar_senales_info(%s, %s) AS n",
                    (dias_senales, LOTE_PURGA_EVIDENCIA),
                )
                en_el_lote = int((cur.fetchone() or {}).get("n") or 0)
            con.commit()
            senales_purgadas += en_el_lote
            if en_el_lote < LOTE_PURGA_EVIDENCIA:
                break
        if senales_purgadas:
            log.info(
                "purga de senales: %d amenazas INFO de mas de %d dias perdieron su "
                "jsonb explicativo (la prediccion queda intacta)",
                senales_purgadas, dias_senales,
            )
    except Exception:
        con.rollback()
        # No se re-lanza: es mantenimiento. Que falle una vuelta no puede
        # voltear al scheduler ni impedir que corran las fuentes.
        log.exception("Falló la purga de retención")
    finally:
        con.close()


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
    # La config que se editó DESPUÉS de que arrancara este proceso no se está
    # usando, y peor: este proceso puede deshacer el cambio en su próxima
    # corrida (ver `core/config_frescura`). Va colgado del latido porque el
    # latido es lo único que corre SIEMPRE, pase lo que pase con las fuentes.
    try:
        aviso = aviso_de_config_vieja(ARRANCADO_EN)
        if aviso:
            log.warning("%s", aviso)
    except Exception:  # noqa: BLE001 — un detector no puede tirar el scheduler
        log.exception("Falló el chequeo de frescura de config")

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
            # ¿Le está llegando a alguien lo que emitimos? Va acá, con el
            # cursor del latido ya abierto, por la misma razón que el chequeo
            # de config: el latido es lo único que corre SIEMPRE. Medido el
            # 2026-08-23: 391 alertas en ocho días, CERO entregadas, y ni una
            # línea lo decía. Un canal mudo se ve igual que uno sano.
            try:
                aviso = aviso_de_canal_mudo(cur)
                if aviso:
                    log.warning("%s", aviso)
            except Exception:  # noqa: BLE001 — un detector no puede tirar el latido
                log.exception("Falló el chequeo del canal de alertas")

            # Y el otro silencio de la misma clase: un parser que revienta deja
            # el documento a salvo en `raw_documents` y la corrida sigue en `ok`,
            # así que la fuente parece andando mientras no entra nada. Se
            # descubrió el 2026-08-23 mirando otra cosa, con un fallo de tres
            # minutos de antigüedad.
            try:
                aviso = aviso_de_fallos_pendientes(cur)
                if aviso:
                    log.warning("%s", aviso)
            except Exception:  # noqa: BLE001 — un detector no puede tirar el latido
                log.exception("Falló el chequeo del DLQ")

            # Y el tercero: el cortacircuito dispara con errores CONSECUTIVOS,
            # así que una fuente que falla el 27 % de las veces —pero nunca dos
            # seguidas— figura activa para siempre mientras pierde una de cada
            # cuatro ventanas. En `tiepre` eso no se recupera nunca.
            try:
                aviso = aviso_de_fuentes_intermitentes(cur)
                if aviso:
                    log.warning("%s", aviso)
            except Exception:  # noqa: BLE001 — un detector no puede tirar el latido
                log.exception("Falló el chequeo de intermitencia de fuentes")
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


def job_reanalisis_backfill() -> None:
    """Gasta el SOBRANTE de cuota del dia bajando el pasado de ERA5.

    POR QUE EXISTE
    La lluvia del pasado no esta: `weather_samples` tiene 7 filas anteriores a
    2026. Sin eso, ninguno de los 738 hechos historicos del corpus se puede
    explicar por el clima que habia. ERA5 la tiene, pero un anio de la grilla
    entera cuesta 55.923 unidades --- 5,6 dias del tope diario. De una no entra;
    de a poco, si.

    ⛔ NUNCA le saca cuota al scheduler. Consume `tope - gastado - reserva` y ni
    una llamada mas. La prioridad no es discutible: las fuentes en vivo publican
    datos que DESAPARECEN (`tiepre` borra su archivo al dia siguiente y no
    admite backfill), mientras que el reanalisis es el pasado --- determinista,
    reproducible, y sigue estando maniana. Un dia que no entre no cuesta nada.

    Corre UNA vez al dia y de madrugada: a esa hora el resto de las fuentes ya
    hizo su ciclo y el sobrante es el mas grande del dia.

    Nunca propaga: un backfill que falla no puede tirar el scheduler.
    """
    from sources.reanalisis.backfill import backfill

    con = obtener_conexion()
    try:
        hasta = datetime.now(TZ).date()
        with con.cursor() as cur:
            p = backfill(cur, hasta - timedelta(days=730), hasta, con=con)
        con.commit()
        log.info(
            "reanalisis backfill: %.1f%% (%d de %d pares celda-mes), "
            "%d unidades usadas, %d filas",
            p.pct, p.meses_hechos, p.meses_totales, p.unidades_gastadas,
            p.filas_escritas,
        )
    except Exception:
        con.rollback()
        log.exception("Fallo el backfill de reanalisis")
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
    # En la guardia sólo se consultan los proveedores elegidos en sources.
    # Evitar que la tarea histórica consuma la cuota de un proveedor inactivo.
    if os.environ.get("OBSERVATORIO_GUARDIA") != "1":
        scheduler.add_job(
            job_reanalisis_backfill,
            # Una vez al dia, 04:10 ART: a esa hora el resto de las fuentes ya hizo
            # su ciclo y el sobrante de cuota es el mas grande del dia.
            trigger=CronTrigger(hour=4, minute=10, timezone=TZ),
            id="reanalisis_backfill",
            max_instances=1,
            coalesce=True,
            # Si se lo saltea, que espere a maniana: la cuota es diaria y correrlo
            # tarde le sacaria llamadas al ciclo que ya arranco.
            misfire_grace_time=3600,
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
        job_espacio_en_disco,
        trigger=IntervalTrigger(minutes=30, timezone=TZ),
        id="espacio_en_disco",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(30),
        # Primer chequeo inmediato: si arrancas con el disco al limite, querés
        # saberlo ahora y no en media hora.
        next_run_time=datetime.now(TZ),
    )
    scheduler.add_job(
        job_purgar_evidencia,
        # Cada 6 h y no cada 30 min: es mantenimiento, no una lectura del mundo.
        # Con `dias_evidencia_info: 30` casi siempre no hay nada que borrar y el
        # job termina en un SELECT vacio.
        trigger=IntervalTrigger(hours=6, timezone=TZ),
        id="purgar_evidencia",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=gracia_misfire(360),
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
