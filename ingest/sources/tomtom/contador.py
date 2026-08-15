"""Contador mensual de llamadas a TomTom, con tope que desactiva la fuente.

Excepcion documentada a la regla "`--dry-run` no escribe en DB":
    el contador SI se persiste aunque la corrida sea dry-run. El motivo es que
    en dry-run la llamada HTTP a TomTom se hace igual (necesitamos la respuesta
    real para mostrar que extraeriamos), asi que la cuota mensual se consume de
    verdad. No contarla nos dejaria pasarnos del tope sin darnos cuenta.
    Por eso `reservar_llamada_persistida` abre su propia conexion y commitea,
    en vez de usar la del runner (que en dry-run hace rollback).
    Ver tambien MAPEO.md.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from core.db import obtener_conexion

log = logging.getLogger(__name__)

CLAVE_FUENTE = "tomtom"
TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
TOPE_POR_DEFECTO = 2300


def tope_mensual() -> int:
    """Tope de llamadas del mes (env `TOMTOM_TOPE_MENSUAL`)."""
    crudo = (os.getenv("TOMTOM_TOPE_MENSUAL") or "").strip()
    if not crudo:
        return TOPE_POR_DEFECTO
    try:
        return int(crudo)
    except ValueError:
        log.warning("TOMTOM_TOPE_MENSUAL='%s' no es un entero; uso %d", crudo, TOPE_POR_DEFECTO)
        return TOPE_POR_DEFECTO


def periodo_actual(ahora: datetime | None = None) -> str:
    """'YYYY-MM' en hora de Argentina (el mes lo define el negocio, no UTC)."""
    return (ahora or datetime.now(TZ_ART)).strftime("%Y-%m")


def llamadas_del_mes(cur, periodo: str | None = None) -> int:
    cur.execute(
        "SELECT llamadas FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (CLAVE_FUENTE, periodo or periodo_actual()),
    )
    fila = cur.fetchone()
    return int(fila["llamadas"]) if fila else 0


def _desactivar_fuente(cur, llamadas: int, tope: int) -> None:
    hoy = datetime.now(TZ_ART).strftime("%Y-%m-%d %H:%M")
    motivo = f"Tope mensual TomTom alcanzado ({llamadas}/{tope}) el {hoy}"
    cur.execute(
        """
        UPDATE sources SET activa = false, motivo_desactivacion = %s
         WHERE clave = %s AND activa
        """,
        (motivo, CLAVE_FUENTE),
    )
    if cur.rowcount:
        log.warning("%s. La fuente tomtom queda desactivada hasta reactivarla a mano.", motivo)


def reservar_llamada(cur, tope: int | None = None, periodo: str | None = None) -> bool:
    """Reserva UNA llamada del mes. False si ya se llego al tope.

    El incremento y el chequeo van en la misma sentencia (`ON CONFLICT ...
    DO UPDATE ... WHERE`), asi que dos procesos concurrentes nunca se pasan
    del tope ni se pisan el contador.
    """
    limite = tope if tope is not None else tope_mensual()
    mes = periodo or periodo_actual()

    cur.execute(
        """
        INSERT INTO api_call_counters (source_clave, periodo, llamadas, tope)
        VALUES (%s, %s, 1, %s)
        ON CONFLICT (source_clave, periodo) DO UPDATE
           SET llamadas = api_call_counters.llamadas + 1,
               tope = EXCLUDED.tope,
               actualizado_en = now()
         WHERE api_call_counters.llamadas < EXCLUDED.tope
        RETURNING llamadas
        """,
        (CLAVE_FUENTE, mes, limite),
    )
    fila = cur.fetchone()

    if fila is None:  # el WHERE bloqueo el UPDATE: ya estamos en el tope
        _desactivar_fuente(cur, llamadas_del_mes(cur, mes), limite)
        return False

    llamadas = int(fila["llamadas"])
    if llamadas >= limite:
        _desactivar_fuente(cur, llamadas, limite)
    return True


def reservar_llamada_persistida(tope: int | None = None) -> bool:
    """`reservar_llamada` con conexion propia y commit.

    Se usa siempre desde la fuente (tambien en dry-run): ver el docstring del
    modulo. Si la reserva falla, igual se commitea la desactivacion.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            permitida = reservar_llamada(cur, tope)
        con.commit()
        return permitida
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
