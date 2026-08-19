"""Cuotas mensuales de llamadas a API, por fuente.

Generaliza lo que `sources/tomtom/contador.py` tenía hardcodeado
(`CLAVE_FUENTE = "tomtom"`, ver su git-blame). `api_call_counters`
(`source_clave, periodo 'YYYY-MM', llamadas, tope, UNIQUE(source_clave,
periodo)`, migración 009) ya era genérica desde el principio: lo único
hardcodeado era el módulo que la usaba.

`sources/tomtom/contador.py` pasa a ser un wrapper fino sobre este módulo
(mismas firmas, `CLAVE_FUENTE="tomtom"`, para que `cli.py sources list` y
`tests/test_tomtom.py` sigan andando sin tocarlos). Lo adoptan además
`sources/clima/fuente.py` y `sources/inundacion/fuente.py` (las dos hablan
con Open-Meteo, ver `reservar_llamada_persistida` más abajo para la clave
compartida).

**"Sin tope configurado" es un no-op, no un tope infinito con aviso.**
`reservar_llamada` con `tope=None` (o sin env ni default) devuelve `True` sin
tocar la base: no bloquea NI escribe. Es la lectura literal de "sin default:
si no está definido, no cuotifica" — no "cuotifica igual pero nunca frena".
Para `tomtom`, que siempre tuvo un tope por defecto (2300), el wrapper de
`sources/tomtom/contador.py` resuelve ESE default antes de llamar acá, así
que para tomtom nunca se da el caso de `tope=None`.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from core.db import obtener_conexion

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")


def periodo_actual(ahora: datetime | None = None) -> str:
    """'YYYY-MM' en hora de Argentina (el mes lo define el negocio, no UTC)."""
    return (ahora or datetime.now(TZ_ART)).strftime("%Y-%m")


def tope_mensual(clave: str, *, por_defecto: int | None = None) -> int | None:
    """Tope de llamadas del mes para `clave` (env `TOPE_MENSUAL_<CLAVE_MAYUS>`).

    Compatibilidad hacia atrás: si `clave == "tomtom"` y `TOPE_MENSUAL_TOMTOM`
    no está seteada, también se lee `TOMTOM_TOPE_MENSUAL` (el nombre de antes
    de esta generalización) — así un `.env` de producción ya desplegado sigue
    aplicando el tope sin que nadie tenga que editarlo.

    `None` (el default de `por_defecto`) significa "sin tope configurado":
    quien llama decide si eso equivale a "no cuotificar" (ver el docstring
    del módulo) o a aplicar un valor fijo propio.
    """
    nombre_env = f"TOPE_MENSUAL_{clave.upper()}"
    crudo = (os.getenv(nombre_env) or "").strip()
    if not crudo and clave == "tomtom":
        crudo = (os.getenv("TOMTOM_TOPE_MENSUAL") or "").strip()
    if not crudo:
        return por_defecto
    try:
        return int(crudo)
    except ValueError:
        log.warning("%s='%s' no es un entero; ignorado", nombre_env, crudo)
        return por_defecto


def llamadas_del_mes(cur, clave: str, periodo: str | None = None) -> int:
    cur.execute(
        "SELECT llamadas FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (clave, periodo or periodo_actual()),
    )
    fila = cur.fetchone()
    return int(fila["llamadas"]) if fila else 0


# ---------------------------------------------------------------------------
# Gasto en DÓLARES (migración 100) — hermanas de las de arriba, pero en OTRA
# unidad. `llamadas`/`tope` cuentan llamadas; `gasto_usd`/`tope_usd` cuentan
# dólares. No se mezclan: meter centavos en `llamadas` sería exactamente la
# clase de confusión de unidades que el proyecto evita en todos lados
# (`confianza_extraccion` vs `probabilidad_ocurrencia`, lead time vs distancia
# a la ingesta). Hoy el único consumidor es `core/llm.py` (clave compartida
# `llm`, ver ahí), pero las funciones son genéricas por si otra API con costo
# en dólares las necesita.
#
# A propósito NO llaman a `al_agotar`: agotar el gasto en dólares no pausa ni
# desactiva ninguna fuente (`sources.activa`/`pausada_hasta` siguen intactos).
# El tope en dólares sólo apaga el LLM -- las reglas de cada fuente (y
# cualquier otra API que no sea LLM) siguen andando igual. Quien decide "dejo
# de llamar" es `core/llm.py`, no este módulo.
# ---------------------------------------------------------------------------


def tope_usd_mensual(clave: str, *, por_defecto: float | None = None) -> float | None:
    """Tope de GASTO del mes para `clave`, en dólares (env
    `TOPE_USD_MENSUAL_<CLAVE_MAYUS>`). Hermana de `tope_mensual`, en la otra
    unidad. `None` (el default de `por_defecto`) es "sin tope configurado":
    mismo criterio que `tope_mensual` -- "no cuotifica" es un no-op, no un
    tope infinito con aviso.
    """
    nombre_env = f"TOPE_USD_MENSUAL_{clave.upper()}"
    crudo = (os.getenv(nombre_env) or "").strip()
    if not crudo:
        return por_defecto
    try:
        return float(crudo)
    except ValueError:
        log.warning("%s='%s' no es un numero; ignorado", nombre_env, crudo)
        return por_defecto


def gasto_del_periodo(cur, clave: str, periodo: str | None = None) -> float:
    """Gasto acumulado del mes, en dólares, para `clave`. Hermana de
    `llamadas_del_mes`."""
    cur.execute(
        "SELECT gasto_usd FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (clave, periodo or periodo_actual()),
    )
    fila = cur.fetchone()
    return float(fila["gasto_usd"]) if fila else 0.0


def registrar_gasto(
    cur, clave: str, usd: float, *, tope: float | None = None, periodo: str | None = None
) -> float:
    """Suma `usd` al gasto del mes de `clave`. Devuelve el gasto acumulado
    tras sumar. Atómico (`INSERT ... ON CONFLICT DO UPDATE`, mismo patrón que
    `reservar_llamada`): dos procesos concurrentes no se pisan el acumulado.

    No aplica ningún tope por sí sola -- a diferencia de `reservar_llamada`,
    que bloquea al llegar al tope, acá quien llama ya decidió gastar (el
    costo de una llamada a un LLM se sabe DESPUÉS de hacerla, no antes: no
    hay nada que "reservar"). `tope` es sólo para dejarlo escrito en
    `api_call_counters.tope_usd` (auditoría de con qué tope se gastó cada
    peso); si se omite, no se toca la columna.
    """
    mes = periodo or periodo_actual()
    cur.execute(
        """
        INSERT INTO api_call_counters (source_clave, periodo, gasto_usd, tope_usd)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (source_clave, periodo) DO UPDATE
           SET gasto_usd = api_call_counters.gasto_usd + EXCLUDED.gasto_usd,
               tope_usd = COALESCE(EXCLUDED.tope_usd, api_call_counters.tope_usd),
               actualizado_en = now()
        RETURNING gasto_usd
        """,
        (clave, mes, usd, tope),
    )
    return float(cur.fetchone()["gasto_usd"])


def gasto_del_periodo_persistido(clave: str, periodo: str | None = None) -> float:
    """`gasto_del_periodo` con conexión propia, sin commit (sólo lee)."""
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            return gasto_del_periodo(cur, clave, periodo)
    finally:
        con.close()


def registrar_gasto_persistido(
    clave: str, usd: float, *, tope: float | None = None, periodo: str | None = None
) -> float:
    """`registrar_gasto` con conexión propia y commit (patrón
    `reservar_llamada_persistida`): para llamadores sin cursor ambiente,
    como `core/llm.py`, que se construye antes de que el runner abra la
    transacción del documento."""
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            total = registrar_gasto(cur, clave, usd, tope=tope, periodo=periodo)
        con.commit()
        return total
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def al_agotar(cur, clave: str, *, llamadas: int | None = None, tope: int | None = None) -> None:
    """Qué pasa cuando `reservar_llamada` devuelve `False` para `clave`.

    `tomtom` conserva el comportamiento de siempre (exigido por CLAUDE.md y
    `sources/tomtom/MAPEO.md`): `sources.activa = false` +
    `motivo_desactivacion`, un apagado HUMANO y PERMANENTE — sólo se levanta
    con `cli.py sources activar`.

    Para el resto la pausa es AUTOMÁTICA y TEMPORAL: `sources.pausada_hasta`
    / `pausada_motivo` (migración 082, las mismas columnas que usa el
    cortacircuito de `core/salud_fuentes.py`, con el mismo significado —
    "vuelve sola, no hace falta que un humano se acuerde"). Se levanta el
    primer día del mes que viene, cuando el contador vuelve a cero. Si la
    fuente ya estaba pausada por otro motivo con una `pausada_hasta` más
    lejana (p. ej. el cortacircuito), esa pausa más larga no se acorta.
    """
    hoy = datetime.now(TZ_ART).strftime("%Y-%m-%d %H:%M")
    detalle = f" ({llamadas}/{tope})" if llamadas is not None and tope is not None else ""

    if clave == "tomtom":
        motivo = f"Tope mensual TomTom alcanzado{detalle} el {hoy}"
        cur.execute(
            "UPDATE sources SET activa = false, motivo_desactivacion = %s WHERE clave = %s AND activa",
            (motivo, clave),
        )
        if cur.rowcount:
            log.warning("%s. La fuente tomtom queda desactivada hasta reactivarla a mano.", motivo)
        return

    motivo = "cuota mensual agotada"
    hasta = _fin_de_mes()
    cur.execute(
        """
        UPDATE sources SET pausada_hasta = %s, pausada_motivo = %s
         WHERE clave = %s AND (pausada_hasta IS NULL OR pausada_hasta < %s)
        """,
        (hasta, motivo, clave, hasta),
    )
    if cur.rowcount:
        log.warning("%s: %s%s. Pausada hasta %s.", clave, motivo, detalle, hasta.isoformat())


def _fin_de_mes(ahora: datetime | None = None) -> datetime:
    """Medianoche ART del primer día del mes que viene, como `datetime` aware.

    `sources.pausada_hasta` es `timestamptz`: un `datetime` con tzinfo (ART)
    alcanza, Postgres lo normaliza a UTC solo.
    """
    momento = ahora or datetime.now(TZ_ART)
    anio, mes = momento.year, momento.month
    if mes == 12:
        return datetime(anio + 1, 1, 1, tzinfo=TZ_ART)
    return datetime(anio, mes + 1, 1, tzinfo=TZ_ART)


def reservar_llamada(cur, clave: str, tope: int | None = None, periodo: str | None = None) -> bool:
    """Reserva UNA llamada del mes para `clave`. `False` si ya se llegó al tope.

    El incremento y el chequeo van en la misma sentencia (`ON CONFLICT ... DO
    UPDATE ... WHERE`, el mismo patrón atómico que tenía
    `tomtom/contador.py`), así que dos procesos concurrentes nunca se pasan
    del tope ni se pisan el contador.

    Si `tope` es `None`, se resuelve con `tope_mensual(clave)` (sin
    `por_defecto`: puede volver a dar `None`). Sin tope resuelto, ES UN NO-OP:
    devuelve `True` sin tocar `api_call_counters` — "no cuotifica" no se lleva
    ni la cuenta (ver el docstring del módulo).
    """
    limite = tope if tope is not None else tope_mensual(clave)
    if limite is None:
        return True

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
        (clave, mes, limite),
    )
    fila = cur.fetchone()

    if fila is None:  # el WHERE bloqueó el UPDATE: ya estamos en el tope
        al_agotar(cur, clave, llamadas=llamadas_del_mes(cur, clave, mes), tope=limite)
        return False

    llamadas = int(fila["llamadas"])
    if llamadas >= limite:
        al_agotar(cur, clave, llamadas=llamadas, tope=limite)
    return True


def reservar_llamada_persistida(clave: str, tope: int | None = None) -> bool:
    """`reservar_llamada` con conexión propia y commit.

    Para fuentes cuya `descargar()` corre ANTES de que el runner abra la
    transacción del documento (mismo motivo que documentaba
    `tomtom/contador.py`: la llamada HTTP real hay que hacerla — y la cuota
    se gasta — incluso en `--dry-run`, que hace rollback de todo lo demás).
    `sources/clima/fuente.py` y `sources/inundacion/fuente.py` están en el
    mismo caso.

    Si no hay tope (ni explícito ni por env), NO abre conexión: "no
    cuotifica" tiene que ser gratis en el camino común, no sólo "no bloquea".
    """
    limite = tope if tope is not None else tope_mensual(clave)
    if limite is None:
        return True

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            permitida = reservar_llamada(cur, clave, limite)
        con.commit()
        return permitida
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
