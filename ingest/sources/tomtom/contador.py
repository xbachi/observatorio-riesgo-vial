"""Contador mensual de llamadas a TomTom, con tope que desactiva la fuente.

Wrapper fino sobre `core/cuotas.py`, que generaliza lo que este módulo tenía
hardcodeado (`CLAVE_FUENTE = "tomtom"`). Se mantienen el nombre del módulo y
las firmas de siempre porque `cli.py sources list` y `tests/test_tomtom.py`
las importan de acá; la lógica real (y las otras fuentes con cuota —
`clima`/`inundacion`, clave compartida `open_meteo`) vive en `core/cuotas.py`.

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

from datetime import datetime

from core import cuotas

CLAVE_FUENTE = "tomtom"
TZ_ART = cuotas.TZ_ART
TOPE_POR_DEFECTO = 2300


def tope_mensual() -> int:
    """Tope de llamadas del mes (env `TOMTOM_TOPE_MENSUAL`)."""
    return cuotas.tope_mensual(CLAVE_FUENTE, por_defecto=TOPE_POR_DEFECTO)


def periodo_actual(ahora: datetime | None = None) -> str:
    """'YYYY-MM' en hora de Argentina (el mes lo define el negocio, no UTC)."""
    return cuotas.periodo_actual(ahora)


def llamadas_del_mes(cur, periodo: str | None = None) -> int:
    return cuotas.llamadas_del_mes(cur, CLAVE_FUENTE, periodo)


def reservar_llamada(cur, tope: int | None = None, periodo: str | None = None) -> bool:
    """Reserva UNA llamada del mes. False si ya se llego al tope.

    El incremento y el chequeo van en la misma sentencia (`ON CONFLICT ...
    DO UPDATE ... WHERE`), asi que dos procesos concurrentes nunca se pasan
    del tope ni se pisan el contador (ver `core.cuotas.reservar_llamada`).
    A diferencia de `core.cuotas.reservar_llamada` genérico, acá SIEMPRE hay
    un tope resuelto (2300 por defecto): tomtom nunca cae en el caso
    "sin tope configurado, no cuotifica".
    """
    limite = tope if tope is not None else tope_mensual()
    return cuotas.reservar_llamada(cur, CLAVE_FUENTE, limite, periodo)


def reservar_llamada_persistida(tope: int | None = None) -> bool:
    """`reservar_llamada` con conexion propia y commit.

    Se usa siempre desde la fuente (tambien en dry-run): ver el docstring del
    modulo. Si la reserva falla, igual se commitea la desactivacion.
    """
    limite = tope if tope is not None else tope_mensual()
    return cuotas.reservar_llamada_persistida(CLAVE_FUENTE, limite)
