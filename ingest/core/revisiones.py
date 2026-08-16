"""Historial de revisiones de un evento: que sabia el sistema en cada instante.

La tabla y el trigger que la llenan estan en `db/migrations/053_event_revisiones.sql`,
que es donde vive la justificacion completa. Este modulo es solo la interfaz
Python: marcar el contexto de la corrida y consultar el historial.

Por que el registro lo escribe un TRIGGER y no este modulo: `events` se escribe
desde `dedup.recalcular_evento`, `dedup.marcar_vencidos` (UPDATE masivo),
`dedup.eliminar_eventos_huerfanos`, la reapertura por `clave_estable`, el
veredicto humano de la web y cualquier UPDATE a mano. Un registro de cambios
que dependa de que cada llamador se acuerde de invocarlo miente en silencio el
dia que alguien agrega un UPDATE nuevo. Lo unico que el trigger no puede
adivinar es el CONTEXTO (que corrida lo provoco, si fue un reproceso), y para
eso estan los GUC de transaccion que pone `marcar_contexto`.
"""

from __future__ import annotations

import logging
from datetime import datetime

log = logging.getLogger(__name__)

# Motivos que representan un cambio del HECHO en el mundo (o su alta). Un
# `reproceso` no: ahi cambiamos nosotros de lectura sobre el mismo documento.
# Un `latido` no cambio nada y un `backfill` es una reconstruccion, no una
# observacion. Ver la migracion 053.
MOTIVOS_CAMBIO_REAL = ("alta", "cambio")

# El único valor que hoy toma `observatorio.revision_motivo`. Se nombra acá y no
# como literal suelto porque desde la migración 054 lo leen dos consumidores
# (el trigger del historial y `dedup._evento_por_clave_estable`) y un typo en
# uno de los dos no falla: simplemente deja de reconocer el reproceso.
MOTIVO_REPROCESO = "reproceso"

# Nombre del GUC. Es de transacción y local: ver `marcar_contexto`.
GUC_MOTIVO = "observatorio.revision_motivo"


def marcar_contexto(
    cur,
    motivo: str | None = None,
    run_id: int | None = None,
    heartbeat_horas: float | None = None,
) -> None:
    """Deja el contexto de la transaccion para el trigger de revisiones.

    `motivo` se usa hoy con un unico valor: `"reproceso"`, que le dice al
    trigger que lo que sigue es una RE-LECTURA de un documento ya guardado y no
    un cambio del mundo. Con eso el trigger (a) no emite latidos y (b) marca la
    revision como `reproceso` si igual cambiaron valores, para que un backtest
    que cuente cambios reales pueda filtrarla.

    Son GUC LOCALES (`is_local = true`): mueren con la transaccion. Es
    imprescindible, porque la conexion se reusa entre documentos y un
    `reproceso` pegado a la conexion contaminaria las corridas siguientes.
    """
    cur.execute(
        """
        SELECT set_config('observatorio.revision_motivo', %s, true),
               set_config('observatorio.revision_run_id', %s, true),
               set_config('observatorio.revision_heartbeat_horas', %s, true)
        """,
        (
            motivo or "",
            "" if run_id is None else str(run_id),
            "" if heartbeat_horas is None else str(heartbeat_horas),
        ),
    )


def motivo_actual(cur) -> str | None:
    """Qué contexto marcó esta transacción, o `None` si es una ingesta normal.

    Contraparte de lectura de `marcar_contexto`. Existe porque el trigger de
    revisiones no es el único que necesita distinguir "el mundo cambió" de
    "volvimos a leer lo mismo": `dedup._evento_por_clave_estable` reabre eventos
    vencidos, y en un reproceso eso resucita hechos que terminaron hace semanas
    (medido: el reproceso del `raw_document` 25 pasó los eventos 182, 439 y 441
    de `vencido` a `activo` sin que nadie los volviera a reportar).

    Se reusa el MISMO GUC en vez de inventar un segundo marcador: dos banderas
    para el mismo hecho se desincronizan el día que alguien setea una sola.
    """
    cur.execute("SELECT NULLIF(current_setting(%s, true), '') AS motivo", (GUC_MOTIVO,))
    fila = cur.fetchone()
    return (fila or {}).get("motivo")


def es_reproceso(cur) -> bool:
    """True si esta transacción es una RE-LECTURA de un documento ya guardado."""
    return motivo_actual(cur) == MOTIVO_REPROCESO


def como_se_veia(cur, event_id: int, instante: datetime) -> dict | None:
    """Como se veia UN evento en `instante`, o `None` si todavia no existia.

    Es LA pregunta del backtest: "que sabia el sistema en el momento T". Sin
    esto solo se podia responder "que sabe ahora", que es justamente la
    respuesta que invalida cualquier medicion de precision (usa informacion
    que en T no teniamos).
    """
    cur.execute(
        "SELECT * FROM evento_como_se_veia(%s, %s)", (event_id, instante)
    )
    fila = cur.fetchone()
    # La funcion devuelve un registro compuesto: cuando no hay revision, la
    # fila existe pero con todas las columnas en NULL.
    if fila is None or fila.get("id") is None:
        return None
    return fila


def estado_del_sistema(cur, instante: datetime) -> list[dict]:
    """Todo lo que el sistema sabia en `instante`: una fila por evento vivo.

    La primitiva del backtest de verdad: se cruza contra las `amenazas`
    calculadas en ese mismo momento sin usar ni un dato de los que llegaron
    despues.
    """
    cur.execute(
        "SELECT * FROM eventos_como_se_veian(%s) ORDER BY event_id", (instante,)
    )
    return cur.fetchall()


def historial(cur, event_id: int, limite: int | None = None) -> list[dict]:
    """Las revisiones de un evento, de la mas nueva a la mas vieja."""
    cur.execute(
        """
        SELECT * FROM event_revisiones
         WHERE event_id = %s
         ORDER BY conocido_desde DESC
         LIMIT %s
        """,
        (event_id, limite),
    )
    return cur.fetchall()


def evento_usado_por_evidencia(cur, evidencia_id: int) -> dict | None:
    """El evento COMO SE VEIA cuando el motor calculo esa fila de evidencia.

    Es `como_se_veia` pero sin adivinar el instante ni depender de que
    `amenaza_evidencia.event_id` siga vivo: la version quedo anotada en
    `event_revision_id` al construir la evidencia (migracion 054). `None` si la
    señal no nace de un reporte (clima, rio, tasa base) o si el enlace se habia
    perdido antes de esa migracion.
    """
    cur.execute(
        "SELECT * FROM amenaza_evidencia_como_se_veia WHERE evidencia_id = %s",
        (evidencia_id,),
    )
    fila = cur.fetchone()
    if fila is None or fila.get("event_revision_id") is None:
        return None
    return fila


def verificar_continuidad(cur) -> list[dict]:
    """Revisiones con hueco o solape. Lista vacia = el historial es sano.

    El solape ya lo impide la restriccion de exclusion
    `event_revisiones_sin_solape`, asi que en la practica esto busca huecos
    (que ninguna restriccion declarativa puede prohibir) y cadenas mal
    terminadas (mas de una revision abierta, o ninguna).
    """
    cur.execute(
        """
        WITH encadenadas AS (
            SELECT event_id, conocido_desde, conocido_hasta,
                   lead(conocido_desde) OVER (
                       PARTITION BY event_id ORDER BY conocido_desde
                   ) AS siguiente
              FROM event_revisiones
        )
        SELECT event_id, conocido_desde, conocido_hasta, siguiente,
               CASE WHEN siguiente IS NULL AND conocido_hasta IS NOT NULL
                        THEN 'cadena cerrada sin revision vigente'
                    WHEN siguiente IS NOT NULL AND conocido_hasta IS NULL
                        THEN 'revision abierta con otra posterior'
                    ELSE 'hueco entre revisiones' END AS problema
          FROM encadenadas
         WHERE (siguiente IS NULL AND conocido_hasta IS NOT NULL)
            OR (siguiente IS NOT NULL AND conocido_hasta IS DISTINCT FROM siguiente)
         ORDER BY event_id, conocido_desde
        """
    )
    return cur.fetchall()
