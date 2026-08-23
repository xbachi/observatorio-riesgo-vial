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
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from core.db import obtener_conexion

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")


def periodo_actual(ahora: datetime | None = None) -> str:
    """'YYYY-MM' en hora de Argentina (el mes lo define el negocio, no UTC)."""
    return (ahora or datetime.now(TZ_ART)).strftime("%Y-%m")


def periodo_hoy(ahora: datetime | None = None) -> str:
    """El dia de hoy en hora ART, como `YYYY-MM-DD`.

    Va a la MISMA columna `api_call_counters.periodo` que el mes. La columna es
    `text` y la clave es `(source_clave, periodo)`, asi que '2026-08' y
    '2026-08-21' conviven sin pisarse y se distinguen a simple vista.
    """
    return (ahora or datetime.now(TZ_ART)).strftime("%Y-%m-%d")


def tope_diario(clave: str, *, por_defecto: int | None = None) -> int | None:
    """Tope de llamadas del DIA para `clave` (env `TOPE_DIARIO_<CLAVE_MAYUS>`).

    POR QUE HIZO FALTA, Y NO ES TEORICO
    El plan gratuito de Open-Meteo tiene tres topes: 600 por minuto, **10.000
    por dia** y 300.000 por mes. Hasta el 2026-08-21 aca solo existia el
    mensual, asi que el diario no lo vigilaba nadie: ese dia dos backfills de
    `pronostico_pasado` (667 y 1.049 coordenadas) mas las corridas de `clima` y
    `clima_ensemble` lo agotaron, y la carga de elevacion murio al 26 % con un
    HTTP 429 del proveedor. Nos freno la API, no nosotros -- y el proveedor
    frena cortando, sin decir cuanto queda.

    El mensual no lo habria evitado: 10.000 al dia caben treinta veces en
    300.000, asi que se puede quemar el dia sin acercarse al mes.

    `None` significa "sin tope diario configurado", igual que en `tope_mensual`.
    """
    crudo = (os.getenv(f"TOPE_DIARIO_{clave.upper()}") or "").strip()
    if not crudo:
        return por_defecto
    try:
        return int(crudo)
    except ValueError:
        log.warning("TOPE_DIARIO_%s='%s' no es un entero; ignorado", clave.upper(), crudo)
        return por_defecto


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


def desglose_gasto(cur, clave: str, periodo: str | None = None) -> dict:
    """Las DOS mitades del gasto del período, sin sumarlas todavía.

    `medido` es lo que el contador vio pasar en vivo (`registrar_gasto`);
    `semilla` es lo que se reconstruyó después desde `ingestion_runs` para el
    tramo del mes en que el contador todavía no existía (migración 105). No es
    lo mismo y por eso viajan separadas: una es medición, la otra es
    reconstrucción, y `semilla_hasta` dice hasta dónde llega la segunda.
    """
    cur.execute(
        """SELECT gasto_usd, gasto_semilla_usd, semilla_hasta, semilla_motivo, tope_usd
             FROM api_call_counters WHERE source_clave = %s AND periodo = %s""",
        (clave, periodo or periodo_actual()),
    )
    fila = cur.fetchone()
    if not fila:
        return {
            "medido": 0.0,
            "semilla": 0.0,
            "total": 0.0,
            "semilla_hasta": None,
            "semilla_motivo": None,
            "tope_usd": None,
        }
    medido = float(fila["gasto_usd"] or 0)
    semilla = float(fila["gasto_semilla_usd"] or 0)
    return {
        "medido": medido,
        "semilla": semilla,
        "total": medido + semilla,
        "semilla_hasta": fila["semilla_hasta"],
        "semilla_motivo": fila["semilla_motivo"],
        "tope_usd": float(fila["tope_usd"]) if fila["tope_usd"] is not None else None,
    }


def gasto_del_periodo(cur, clave: str, periodo: str | None = None) -> float:
    """Gasto acumulado del mes, en dólares, para `clave`. Hermana de
    `llamadas_del_mes`.

    Suma las dos mitades: lo que el contador MIDIÓ en vivo (`gasto_usd`) y lo
    que se RECONSTRUYÓ desde `ingestion_runs` para el tramo anterior a que el
    contador existiera (`gasto_semilla_usd`, migración 105). Devolver sólo la
    primera fue el bug del 2026-08: el tope de US$15 se comparaba contra US$1,31
    cuando el mes llevaba US$6,98 gastados. Las dos mitades no se solapan
    (`semilla_hasta` es el corte), así que sumarlas no cuenta nada dos veces.
    """
    return desglose_gasto(cur, clave, periodo)["total"]


def sembrar_gasto_desde_corridas(
    cur,
    clave: str = "llm",
    *,
    periodo: str | None = None,
    corte: datetime | None = None,
) -> dict:
    """Reconstruye `gasto_semilla_usd` de un período desde `ingestion_runs`.

    Para qué: `api_call_counters` sólo sabe lo que pasó por él, y nació a mitad
    del mes de agosto de 2026 (migración 100, aplicada el 18/08 19:28). Todo el
    gasto anterior le es invisible, y el tope mensual —que es la única defensa
    contra quedarse sin saldo en medio de una corrida— se calculaba sobre esa
    verdad parcial.

    Es IDEMPOTENTE porque SETEA la columna, nunca la acumula: sembrar dos veces
    con el mismo corte da el mismo número. Y no puede contar doble contra
    `gasto_usd` porque los dos tramos son disjuntos: la semilla cubre
    `iniciada_en < corte` y el contador en vivo, de ahí en adelante.

    `corte` por defecto es el que ya tiene la fila (`semilla_hasta`): volver a
    sembrar no corre el límite sin que alguien lo pida. Si no hay fila y no se
    pasa corte, se usa cuándo se aplicó la migración 100.

    Cuenta también las corridas `--dry-run`, y no es un descuido: en dry-run
    Sonnet no se llama pero **Haiku sí** (ver `core/llm.ClienteLLM`), así que esa
    plata salió de la cuenta igual que cualquier otra. El tope mensual defiende
    un saldo real, no una contabilidad de corridas productivas.
    """
    mes = periodo or periodo_actual()
    if corte is None:
        cur.execute(
            "SELECT semilla_hasta FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
            (clave, mes),
        )
        fila = cur.fetchone()
        corte = fila["semilla_hasta"] if fila else None
    if corte is None:
        cur.execute(
            "SELECT aplicada_en FROM schema_migrations WHERE nombre = '100_cache_extraccion_llm.sql'"
        )
        fila = cur.fetchone()
        corte = fila["aplicada_en"] if fila else datetime.now(TZ_ART)

    cur.execute(
        """
        SELECT coalesce(round(sum(costo_llm_usd)::numeric, 6), 0) AS total,
               count(*) AS corridas
          FROM ingestion_runs
         WHERE costo_llm_usd IS NOT NULL AND costo_llm_usd > 0
           AND iniciada_en < %(corte)s
           AND to_char(iniciada_en AT TIME ZONE 'America/Argentina/Buenos_Aires',
                       'YYYY-MM') = %(mes)s
        """,
        {"corte": corte, "mes": mes},
    )
    fila = cur.fetchone()
    semilla = float(fila["total"])
    corridas = int(fila["corridas"])

    motivo = (
        f"sembrado desde ingestion_runs: {corridas} corridas anteriores a "
        f"{corte.isoformat()}"
    )
    cur.execute(
        """
        INSERT INTO api_call_counters
               (source_clave, periodo, gasto_semilla_usd, semilla_hasta, semilla_motivo)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (source_clave, periodo) DO UPDATE
           SET gasto_semilla_usd = EXCLUDED.gasto_semilla_usd,
               semilla_hasta     = EXCLUDED.semilla_hasta,
               semilla_motivo    = EXCLUDED.semilla_motivo,
               actualizado_en    = now()
        """,
        (clave, mes, semilla, corte, motivo),
    )
    salida = desglose_gasto(cur, clave, mes)
    salida["periodo"] = mes
    salida["corridas_sembradas"] = corridas
    return salida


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


def al_agotar(cur, clave: str, *, llamadas: int | None = None,
              tope: int | None = None, diario: bool = False) -> None:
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
        cual = "diario" if diario else "mensual"
        motivo = f"Tope {cual} TomTom alcanzado{detalle} el {hoy}"
        cur.execute(
            "UPDATE sources SET activa = false, motivo_desactivacion = %s WHERE clave = %s AND activa",
            (motivo, clave),
        )
        if cur.rowcount:
            log.warning("%s. La fuente tomtom queda desactivada hasta reactivarla a mano.", motivo)
        return

    if diario:
        # La pausa es hasta MAÑANA, no hasta fin de mes: el contador diario
        # vuelve a cero a medianoche y pausar 20 dias por un tope que se
        # resetea en horas apagaria la fuente por nada.
        motivo = "cuota diaria agotada"
        hasta = _fin_del_dia()
    else:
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


def _fin_del_dia(ahora: datetime | None = None) -> datetime:
    """Medianoche ART de mañana. El contador diario vuelve a cero ahí."""
    hoy = (ahora or datetime.now(TZ_ART)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return hoy + timedelta(days=1)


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


def reservar_llamada(cur, clave: str, tope: int | None = None,
                     periodo: str | None = None, *, diario: bool = False) -> bool:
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
        al_agotar(cur, clave, llamadas=llamadas_del_mes(cur, clave, mes),
                  tope=limite, diario=diario)
        return False

    llamadas = int(fila["llamadas"])
    if llamadas >= limite:
        al_agotar(cur, clave, llamadas=llamadas, tope=limite, diario=diario)
    return True


def sumar_llamadas(cur, clave: str, n: int, periodo: str | None = None) -> None:
    """Registra que ya se gastaron `n` llamadas. NO reserva ni bloquea.

    `reservar_llamada` pide UNA por adelantado y devuelve `False` al tope, que
    es lo correcto para una fuente que hace un pedido por vez. Un backfill hace
    cientos de pedidos por corrida y decide su presupuesto ANTES de arrancar
    (`sources/reanalisis/backfill`), así que lo que necesita es lo contrario:
    dejar asentado lo consumido para que la próxima corrida --- y cualquier otra
    fuente que mire el contador --- vea la cuota real que queda.

    POR QUÉ HIZO FALTA (2026-08-23): `sources/reanalisis/carga` pega contra
    Open-Meteo con `httpx` crudo y **nunca tocaba `api_call_counters`**. Medido:
    una corrida gastó ~4.098 unidades y el contador del día siguió marcando
    1.633. O sea que el gasto del backfill era invisible, y cualquier cálculo de
    "cuánto queda" lo subestimaba --- justo el error que en agosto agotó la
    cuota y frenó la carga de elevación con un 429.

    Se escribe en el período diario Y en el mensual, porque los dos topes
    existen y el diario se agota primero (10.000 al día caben treinta veces en
    300.000 al mes). Sin tope configurado igual se cuenta: acá no se está
    pidiendo permiso, se está llevando la cuenta.
    """
    if n <= 0:
        return
    for p in (periodo or periodo_hoy(), periodo_actual()):
        cur.execute(
            """
            INSERT INTO api_call_counters (source_clave, periodo, llamadas)
            VALUES (%s, %s, %s)
            ON CONFLICT (source_clave, periodo) DO UPDATE
               SET llamadas = api_call_counters.llamadas + EXCLUDED.llamadas,
                   actualizado_en = now()
            """,
            (clave, p, int(n)),
        )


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
    mensual = tope if tope is not None else tope_mensual(clave)
    # El diario NO se puede pasar por `tope`: ese parametro existe para que un
    # caller fije el mensual a mano (lo usa tomtom). El diario sale siempre del
    # entorno.
    diario = tope_diario(clave)
    if mensual is None and diario is None:
        return True

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            # El DIARIO primero, porque es el que se agota antes: 10.000 al dia
            # caben treinta veces en 300.000 al mes, asi que se puede quemar el
            # dia sin acercarse al mes (medido el 2026-08-21 con Open-Meteo).
            #
            # ⚠️ Si el diario pasa y el mensual bloquea, el contador diario queda
            # con una llamada de mas: se conto una que no se hizo. Se acepta a
            # proposito porque el error va hacia el lado SEGURO -- sobrestima el
            # consumo, nunca lo subestima -- y arreglarlo pediria una
            # transaccion con rollback parcial sobre dos filas distintas, que es
            # mucho aparato para un caso que solo ocurre el ultimo dia del mes.
            permitida = True
            if diario is not None:
                permitida = reservar_llamada(cur, clave, diario,
                                             periodo=periodo_hoy(), diario=True)
            if permitida and mensual is not None:
                permitida = reservar_llamada(cur, clave, mensual)
        con.commit()
        return permitida
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
