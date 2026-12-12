"""Cortacircuito por fuente: pausa automática y temporal cuando los DATOS lo piden.

Por qué es un cortacircuito **por datos** y no por excepción: este módulo
nunca atrapa nada en el momento del fallo. Lee `ingestion_runs`, la tabla que
ya guarda cada corrida (`core/runner.py`), y decide sobre lo que esa tabla
dice — no sobre una excepción que tuvo que capturar de pasada. Cualquier
lugar que alguna vez inserte una fila ahí alimenta el mismo criterio sin que
`salud_fuentes.py` tenga que enterarse de que existe. El caso que lo motiva
está medido: `tomtom` acumuló 12-13 corridas `error` seguidas por un 401
(credencial inválida) y nada la pausó — el scheduler reintentó cada ciclo,
cada intento gastó cuota mensual de la API y `cobertura_fuentes` contaba esas
corridas como "el proceso corrió" (ver migración 078 y 082).

Por qué AUTH pausa LARGO y SIN esperar una racha: una credencial inválida no
se arregla con el tiempo ni con más intentos — el próximo request va a fallar
exactamente igual hasta que alguien la cambie en `.env`. Nada transitorio
puede compensar eso, así que ni siquiera vale la pena esperar los
`umbral_fallos` de la clase transitoria: con el primer 401 ya se sabe.

Por qué `parcial` NO cuenta como fallo de la fuente: una corrida parcial trajo
ALGO — perdió documentos puntuales (`core/dlq.py` los registra), no perdió la
fuente entera. Contarla junto a un error franco pausaría una fuente que en
los hechos está funcionando, aunque sea a medias.

Por qué SCHEMA no pausa nada: un JSON con una forma inesperada es un problema
de PARSEO de un documento puntual, no de la fuente como canal — el flujo para
eso es `extraction_failures`/`parse_failures` (DLQ), no un cortacircuito que
deja de pedir datos.

Por qué NO se toca `sources.activa`: esa columna es un apagado HUMANO y
PERMANENTE (lo escribe un operador con `cli.py sources desactivar`, o
`sources/tomtom/contador.py` cuando se agota el tope mensual por cuota). La
pausa de este módulo es AUTOMÁTICA y TEMPORAL, vive en columnas aparte
(`sources.pausada_hasta` / `pausada_motivo`, migración 082) y se levanta sola
con el primer resultado "ok" o al vencer el plazo — sin que nadie tenga que
acordarse de reactivarla. Son dos ejes independientes: una fuente puede estar
`activa=true` y `pausada` a la vez, y viceversa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from core.http import RUTA_CONFIG

# Clases de `core.http.ClaseFallo` que son TRANSITORIAS: no dependen de que
# alguien intervenga, pueden resolverse solas en el próximo intento (una
# ráfaga de 429, un timeout de red, un 5xx del proveedor). Es el criterio que
# separa "pausar recién tras `umbral_fallos` seguidos" (estas) de "pausar ya,
# largo, sin esperar racha" (AUTH) de "no pausar nunca por esto" (SCHEMA,
# CIRCUIT_OPEN: ese último ya ES un breaker, de `core/http.py`).
CLASES_TRANSITORIAS = frozenset({"RATE_LIMIT", "TIMEOUT", "NETWORK", "PROVIDER", "UNKNOWN"})

_RE_PAUSA_NUMERO = re.compile(r"pausa #(\d+)")


@dataclass(frozen=True)
class PoliticaCortacircuito:
    """Umbral y cooldowns del cortacircuito, calcados del bloque `cortacircuito` del YAML."""

    umbral_fallos: int = 3
    cooldown_min: int = 30
    cooldown_max_min: int = 360
    auth_pausa_min: int = 360


def leer_politica(path: Path | str | None = None) -> PoliticaCortacircuito:
    """Política del cortacircuito desde `config/politicas_http.yaml["cortacircuito"]`.

    Si el archivo no existe o el bloque no está (entorno nuevo, YAML viejo),
    devuelve los defaults de la dataclass — que son, a propósito, los mismos
    valores que hoy tiene el YAML — en vez de fallar: este módulo tiene que
    poder usarse aunque el YAML todavía no declare el bloque.
    """
    ruta = Path(path) if path else RUTA_CONFIG
    crudo: dict = {}
    if ruta.exists():
        crudo = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    bloque = crudo.get("cortacircuito") or {}
    return PoliticaCortacircuito(**bloque)


def cooldown_escalonado(politica: PoliticaCortacircuito, racha: int) -> int:
    """Minutos de pausa para la `racha`-ésima pausa consecutiva (0 = la primera).

    `cooldown_min * 2**racha`, con techo en `cooldown_max_min`. Con los
    defaults del YAML: 30, 60, 120, 240, 360 (tope), 360, 360…
    """
    return min(politica.cooldown_min * (2**racha), politica.cooldown_max_min)


def _racha_desde_motivo(motivo_previo: str | None) -> int:
    """Cuántas pausas consecutivas por fallo TRANSITORIO ya aplicó esta fuente.

    Se lee del propio `pausada_motivo` en vez de vivir en una columna aparte:
    agregar una columna sólo para un entero que ningún otro lugar consulta no
    ameritaba otra migración, y el motivo ya es el registro humano-legible de
    "qué pasó la última vez". `esta_pausada` limpia `pausada_hasta` al vencer
    pero DEJA el motivo — por eso este número sobrevive al ciclo half-open
    (pausa vencida → corre una vez → vuelve a fallar) y el cooldown escala en
    vez de repetir siempre el mínimo. Un resultado "ok" limpia los dos campos
    y la racha vuelve a 0. Un motivo de otra clase (por ejemplo AUTH, que no
    tiene "pausa #N") tampoco matchea y también reinicia en 0: son fallas de
    naturaleza distinta, no tiene sentido que compartan la escalada.
    """
    if not motivo_previo:
        return 0
    coincidencia = _RE_PAUSA_NUMERO.search(motivo_previo)
    return int(coincidencia.group(1)) if coincidencia else 0


def esta_pausada(cur, clave: str) -> str | None:
    """Motivo de la pausa vigente de `clave`, o `None` si puede correr.

    Llamarlo con `pausada_hasta` en el pasado la LIMPIA ahí mismo (deja
    `pausada_hasta` en NULL) y devuelve `None`: es el "half-open" del
    cortacircuito, se deja correr una vez más en vez de exigir que alguien
    reanude a mano. `pausada_motivo` NO se limpia en este paso a propósito
    (ver `_racha_desde_motivo`): si esa corrida de prueba vuelve a fallar,
    `registrar_resultado` necesita saber que ya hubo una pausa antes para
    escalar el cooldown.
    """
    cur.execute(
        """SELECT pausada_motivo, (pausada_hasta > now()) AS vigente
             FROM sources
            WHERE clave = %s AND pausada_hasta IS NOT NULL""",
        (clave,),
    )
    fila = cur.fetchone()
    if fila is None:
        return None
    if fila["vigente"]:
        return fila["pausada_motivo"]
    cur.execute("UPDATE sources SET pausada_hasta = NULL WHERE clave = %s", (clave,))
    return None


MOTIVO_PROVEEDOR = "Pausa solicitada por el proveedor (Retry-After)"


def respetar_pausa_proveedor(cur, clave: str, hasta: datetime) -> None:
    """Ni un lote parcial ni una corrida manual pueden acortar esta espera."""
    cur.execute(
        """UPDATE sources SET pausada_hasta = %s, pausada_motivo = %s
            WHERE clave = %s AND %s > now()
              AND (pausada_hasta IS NULL OR pausada_hasta < %s)""",
        (hasta, MOTIVO_PROVEEDOR, clave, hasta, hasta),
    )


def _pausar(cur, clave: str, minutos: int, motivo: str) -> None:
    cur.execute(
        """UPDATE sources
              SET pausada_hasta = now() + (%s || ' minutes')::interval,
                  pausada_motivo = %s
            WHERE clave = %s
              AND (pausada_hasta IS NULL OR pausada_hasta <= now()
                   OR (pausada_motivo IS DISTINCT FROM %s
                       AND pausada_hasta < now() + (%s || ' minutes')::interval))""",
        (minutos, motivo, clave, MOTIVO_PROVEEDOR, minutos),
    )


def registrar_resultado(
    cur,
    clave: str,
    estado: str,
    clase_fallo: str | None,
    politica: PoliticaCortacircuito | None = None,
) -> str | None:
    """Aplica el resultado de UNA corrida a la pausa de `clave`.

    `estado` es el de `ejecutar_fuente` (`ok|parcial|error`); `clase_fallo`
    es `core.http.ClaseFallo` como texto, o `None` si la corrida no falló.
    Devuelve el motivo aplicado si pausó la fuente, si no `None`. Todo con SQL
    directo sobre `sources`/`ingestion_runs`; nunca toca `sources.activa`.

    - `ok` ⇒ limpia las pausas propias. Se conserva un Retry-After vigente.
    - `parcial` ⇒ no hace nada: no es un fallo de la fuente entera.
    - `error` con `AUTH` ⇒ pausa fija `auth_pausa_min`, sin esperar racha.
    - `error` con clase transitoria (`CLASES_TRANSITORIAS`) ⇒ sólo si las
      últimas `umbral_fallos` corridas (sin dry-run) son TODAS `error`, pausa
      `cooldown_escalonado(...)` minutos.
    - `error` con `SCHEMA`/`CIRCUIT_OPEN`/otra clase fuera de vocabulario ⇒
      no pausa: no es algo que una pausa de fuente resuelva.
    """
    pol = politica or leer_politica()

    if estado == "ok":
        cur.execute(
            """UPDATE sources SET pausada_hasta = NULL, pausada_motivo = NULL
                 WHERE clave = %s AND (pausada_motivo IS DISTINCT FROM %s
                     OR pausada_hasta IS NULL OR pausada_hasta <= now())""",
            (clave, MOTIVO_PROVEEDOR),
        )
        return None

    if estado != "error":
        return None

    if clase_fallo == "AUTH":
        motivo = "AUTH: credencial rechazada; revisar .env"
        _pausar(cur, clave, pol.auth_pausa_min, motivo)
        return motivo

    if clase_fallo not in CLASES_TRANSITORIAS:
        return None

    cur.execute("SELECT id, pausada_motivo FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    if fila is None:
        return None

    cur.execute(
        """SELECT estado FROM ingestion_runs
            WHERE source_id = %s AND NOT dry_run
            ORDER BY iniciada_en DESC
            LIMIT %s""",
        (fila["id"], pol.umbral_fallos),
    )
    recientes = cur.fetchall()
    if len(recientes) < pol.umbral_fallos or any(r["estado"] != "error" for r in recientes):
        return None

    racha = _racha_desde_motivo(fila["pausada_motivo"])
    minutos = cooldown_escalonado(pol, racha)
    motivo = (
        f"{pol.umbral_fallos} errores seguidos ({clase_fallo}); "
        f"pausa #{racha + 1} de {minutos} min"
    )
    _pausar(cur, clave, minutos, motivo)
    return motivo


# ---------------------------------------------------------------------------
# La fuente que falla seguido pero nunca seguido de corrido
# ---------------------------------------------------------------------------
# El cortacircuito de arriba dispara con N errores CONSECUTIVOS. Es la regla
# correcta para "el upstream se cayo": pausar, esperar, medio abrir. Pero deja
# un hueco entero, y no es teorico.
#
# Medido el 2026-08-23 sobre las ultimas 24 h:
#
#     ina_wfs           7 corridas, 2 errores  -> 28,6 % NO pausada
#     ina_pluviometros 15 corridas, 4 errores  -> 26,7 % NO pausada
#     pasos_gna        22 corridas, 2 errores  ->  9,1 % pausada (el breaker si)
#
# Una fuente que falla una de cada cuatro corridas pierde una de cada cuatro
# ventanas de datos --- y en `tiepre`, cuyo archivo se borra al dia siguiente,
# una ventana perdida no se recupera NUNCA. Pero como nunca falla dos veces
# seguidas, el breaker no la toca, `sources list` la muestra activa, y la unica
# huella son lineas de ERROR sueltas en un log que nadie lee entero.
#
# Este detector no pausa ni reintenta nada: mide la TASA y la dice. Misma
# familia que `core/salud_alertas` y `core/dlq.aviso_de_fallos_pendientes`, y
# cuelga del mismo latido por el mismo motivo.

HORAS_INTERMITENCIA = 24
CORRIDAS_MINIMAS = 5
# 20 %: una de cada cinco. Por debajo hay que convivir con el ruido de red de
# cualquier upstream publico; por arriba la fuente esta perdiendo datos de forma
# sistematica aunque nunca falle dos veces seguidas.
UMBRAL_NO_OK = 0.20


def aviso_de_fuentes_intermitentes(
    cur,
    horas: int = HORAS_INTERMITENCIA,
    umbral: float = UMBRAL_NO_OK,
    corridas_minimas: int = CORRIDAS_MINIMAS,
) -> str | None:
    """Las fuentes que fallan seguido sin llegar a que el breaker las pause.

    Excluye a las que YA estan pausadas: de esas el cortacircuito ya avisa
    (`scheduler.py`), y repetirlo seria contar el mismo problema dos veces.

    Cuenta `error` y NO `parcial`. Un `parcial` es una corrida que trajo parte
    del dominio y en varias fuentes es lo esperado --- `tomtom` va por bbox, asi
    que una corrida SIEMPRE cubre un pedazo ---, de modo que meterlo en la tasa
    convertiria un diseno en una alarma permanente. Va aparte, sin alarmar.
    """
    cur.execute(
        """
        SELECT s.clave,
               count(*)                                        AS corridas,
               count(*) FILTER (WHERE ir.estado = 'error')      AS errores,
               count(*) FILTER (WHERE ir.estado = 'parcial')    AS parciales
          FROM sources s
          JOIN ingestion_runs ir ON ir.source_id = s.id
         WHERE s.activa
           AND (s.pausada_hasta IS NULL OR s.pausada_hasta <= now())
           AND ir.iniciada_en > now() - make_interval(hours => %s)
         GROUP BY 1
        HAVING count(*) >= %s
           AND count(*) FILTER (WHERE ir.estado = 'error') > 0
         ORDER BY (count(*) FILTER (WHERE ir.estado = 'error'))::numeric / count(*) DESC
        """,
        (horas, corridas_minimas),
    )
    filas = [f for f in cur.fetchall() if f["errores"] / f["corridas"] >= umbral]
    if not filas:
        return None

    detalle = "; ".join(
        f"{f['clave']} {f['errores']}/{f['corridas']} "
        f"({100 * f['errores'] / f['corridas']:.0f} %)"
        for f in filas[:5]
    )
    resto = f" (+{len(filas) - 5} mas)" if len(filas) > 5 else ""
    return (
        f"FUENTES QUE FALLAN SEGUIDO SIN PAUSARSE: {detalle}{resto} en las ultimas "
        f"{horas} h. El cortacircuito dispara con errores CONSECUTIVOS, asi que "
        f"una falla intermitente no lo activa nunca: la fuente figura activa y "
        f"pierde una de cada pocas ventanas en silencio. Revisar contra su portal "
        f"(`cli.py fallos listar`, `sources list`) antes de dar el dato por completo."
    )
