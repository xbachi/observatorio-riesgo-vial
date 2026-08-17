"""Validación de configuración que bloquea el arranque.

POR QUÉ EXISTE
===============
`web/middleware.ts` dejaba pasar el dashboard SIN autenticar cuando faltaba
`DASHBOARD_PASSWORD`: avisaba una vez por consola (`console.warn`) y seguía
sirviendo, `/api/*` incluido. El riesgo del lado de `ingest` es el mismo con
otro disfraz — un `.env` incompleto o con un valor de ejemplo (una `API_KEY`
copiada de un README, un webhook apuntando a un host que nadie autorizó) no
debería enterarse el operador mirando un log entre miles de líneas: el
proceso no debería llegar a arrancar.

Portado del patrón `validate_runtime_config` de la app paralela
(`app/config.py:265-340`), con las tres decisiones que sostienen el patrón y
se conservan intactas acá:

  1. Se acumulan TODOS los errores y se reportan JUNTOS, deduplicados
     preservando el orden (`dict.fromkeys`). No es fail-on-first: quien lee
     el mensaje arregla el `.env` en un solo ciclo, no uno por corrida del
     scheduler.
  2. El corte por entorno va EN EL MEDIO de la función, no al principio. Lo
     que vale siempre —la API key de TomTom, el destino del webhook de
     alertas— se valida incluso en `development`; sólo lo de infraestructura
     COMPARTIDA (un `DATABASE_URL` que no sea el de este equipo) se saltea. Y
     la condición es `entorno == "development" and not errores`: si ya rompió
     algo universal, `development` tampoco salva — se siguen acumulando los
     errores de infraestructura también, porque decisión (1) dice "todos
     juntos", no "el primero que aparezca".
  3. Se llama al IMPORTAR `core/db.py`, no en un hook de arranque del CLI o
     del scheduler: el proceso muere antes de tocar la base, en vez de quedar
     a medio arrancar (que es más débil: un hook puede correr después de que
     otro módulo ya haya hecho algo con la configuración rota).

ENTORNO
=======
Este proyecto es, hoy, un despliegue único en una sola máquina (Postgres
local puerto 5433, scheduler supervisado por launchd en la misma máquina): no
existe todavía un "entorno compartido" real. `ENTORNO` (default
`development`) queda preparado para el día en que sí lo haya, sin castigar el
único despliegue que existe ahora — por eso el chequeo de `DATABASE_URL` NO
es universal (a diferencia de la app de referencia, donde si lo era): acá
correr contra `localhost:5433` es la operación normal y a propósito (ver
CLAUDE.md), no un error a atrapar en cualquier entorno.

REGLA DE FORMA (verificada en cada rama de acá abajo)
======================================================
Los mensajes nombran variables y requisitos, NUNCA valores ni URLs: tienen
que poder pegarse en un ticket sin filtrar un secreto. Por eso, cuando la
guarda que ya existe (`core.alertas.validar_destino`) devuelve un mensaje que
sí puede llevar un hostname configurado, ese detalle va al log de arranque
—no a la excepción— y la excepción se queda con la frase genérica.
"""

from __future__ import annotations

import logging
import os
from urllib.parse import parse_qs, unquote, urlparse

from core.alertas import DestinoInvalido, cargar_config, validar_destino

log = logging.getLogger(__name__)

# Portada casi literal de `app/config.py::_PLACEHOLDER_SECRETS`: son los
# valores que alguien pega en un `.env` de arranque rápido para "que ande" y
# se olvida de reemplazar antes de dejarlo corriendo de verdad.
_SECRETOS_DE_EJEMPLO = frozenset(
    {
        "",
        "change-me",
        "changeme",
        "local-only-change-me",
        "minio-local",
        "minioadmin",
        "password",
        "risk",
        "secret",
    }
)

_SSLMODES_VALIDOS = frozenset({"require", "verify-ca", "verify-full"})
_HOSTS_LOCALES = frozenset({"localhost", "127.0.0.1", "::1"})


class ErrorConfiguracion(RuntimeError):
    """El proceso no puede arrancar: la configuración es insegura o está incompleta."""


def _es_placeholder(valor: str | None) -> bool:
    return valor is None or valor.strip().lower() in _SECRETOS_DE_EJEMPLO


# ---------------------------------------------------------------------------
# TomTom — vale siempre, incluso en development
# ---------------------------------------------------------------------------


def _errores_tomtom() -> list[str]:
    """`TOMTOM_API_KEY`, si está declarada, no puede ser un valor vacío o de
    ejemplo. Y el endpoint al que se le manda esa key tiene que seguir siendo
    el de TomTom.

    No se exige que la key EXISTA: acá no hay un interruptor `TOMTOM_ENABLED`
    como en la app de referencia — TomTom se invoca por corrida
    (`cli.py run --source tomtom`), y una key ausente ya la reporta
    `sources.tomtom.cliente.leer_api_key()` en el momento de usarla. Lo que
    este chequeo agrega es lo que esa función no puede ver: una key presente
    pero inservible no vuelve a fallar hasta la próxima corrida de TomTom,
    horas después, y gastando la cuota mensual contada en el intento.
    """
    errores: list[str] = []
    clave = os.getenv("TOMTOM_API_KEY")
    if clave is not None and clave.strip() and _es_placeholder(clave):
        errores.append("TOMTOM_API_KEY no puede ser un valor vacío o de ejemplo")

    # AQUÍ NO SE VALIDA EL ENDPOINT, y es deliberado.
    #
    # En la app de referencia el endpoint de TomTom es una variable de entorno y
    # por eso su guard de arranque lo valida. Acá no: es la constante `URL_BASE`
    # de `sources.tomtom.cliente`, fija en el código. Un guard de arranque existe
    # para atajar CONFIGURACIÓN mala, que cambia de un despliegue a otro; una
    # constante del código no cambia entre despliegues, así que comprobarla en
    # cada arranque no puede detectar nada que un test no detecte antes, y a
    # cambio obliga a que `core/config_guard.py` —que importa `core/db.py`, de
    # los módulos más fundacionales— arrastre módulos de `sources/`. Esa
    # inversión de dependencia se paga en cada `uv run cli.py` y en cada test que
    # toque la base.
    #
    # La comprobación vive donde corresponde: `tests/test_tomtom.py`.
    return errores


# ---------------------------------------------------------------------------
# Webhook de alertas — vale siempre, incluso en development
# ---------------------------------------------------------------------------


def _errores_webhook() -> list[str]:
    """Reusa `core.alertas.validar_destino`: la MISMA guarda, corrida antes.

    Hoy esa guarda corre recién al enviar (`core.alertas.enviar_webhook`), que
    atrapa `DestinoInvalido` y sólo la loguea — a propósito, porque el
    registro de una alerta puntual no puede depender de que el canal ande.
    Correcto para UNA alerta; equivocado para la configuración de base: si el
    destino está mal, TODA corrida futura del productor de alertas la va a
    volver a fallar en silencio. Mejor que el proceso no arranque a que la
    cola de avisos se pierda sin que nadie lo note.

    No se duplica la lógica de la guarda: se la llama tal cual, con la misma
    config (`alertas.yaml`) y el mismo flag de escape que usa
    `enviar_webhook`.
    """
    url = os.getenv("ALERTAS_WEBHOOK_URL", "").strip()
    if not url:
        return []
    permitir_http_local = os.getenv("ALERTAS_WEBHOOK_PERMITIR_HTTP_LOCAL") == "1"
    wcfg = (cargar_config() or {}).get("webhook") or {}
    try:
        validar_destino(url, wcfg, permitir_http_local)
    except DestinoInvalido as exc:
        # El detalle de `DestinoInvalido` puede llevar el hostname configurado
        # (para poder diagnosticarlo) — eso es exactamente lo que la regla de
        # forma prohíbe en el mensaje que termina en una excepción que
        # cualquiera puede pegar en un ticket. El detalle completo queda en el
        # log de arranque, que no se pega a ningún lado por reflejo.
        log.error("ALERTAS_WEBHOOK_URL no pasa las guardas del webhook: %s", exc)
        return ["ALERTAS_WEBHOOK_URL no pasa las guardas del webhook (detalle en el log de arranque)"]
    return []


# ---------------------------------------------------------------------------
# DATABASE_URL — infraestructura compartida: se saltea en development
# ---------------------------------------------------------------------------


def _errores_database_url(url: str) -> list[str]:
    """Portada de `_database_errors` de la app de referencia, con dos cambios:

    * agrega el chequeo de `sslmode` que ahí faltaba (`require`, `verify-ca`
      o `verify-full`: nada de conexión en claro fuera de este equipo);
    * el chequeo de "no localhost" no es universal — vive ACÁ, en el bloque
      que `development` saltea entero, porque este proyecto corre contra
      Postgres local a propósito (ver CLAUDE.md) y ese no es un error, es la
      operación normal.
    """
    partes = urlparse(url)
    errores: list[str] = []
    if partes.scheme not in {"postgresql", "postgresql+psycopg"}:
        errores.append("DATABASE_URL debe usar el esquema postgresql")
    if not partes.username or not partes.password:
        errores.append("DATABASE_URL debe incluir usuario y contraseña")
    elif _es_placeholder(unquote(partes.password)):
        # `unquote()` primero: un placeholder URL-encodeado (`change%2Dme`)
        # sigue siendo el mismo placeholder, y comparar contra la cadena cruda
        # lo dejaría pasar.
        errores.append("DATABASE_URL no puede usar una contraseña de ejemplo")
    sslmode = parse_qs(partes.query).get("sslmode", [""])[0].lower()
    if sslmode not in _SSLMODES_VALIDOS:
        errores.append("DATABASE_URL debe declarar sslmode=require, verify-ca o verify-full")
    if partes.hostname in _HOSTS_LOCALES:
        errores.append("DATABASE_URL no puede apuntar a localhost fuera de development")
    return errores


# ---------------------------------------------------------------------------
# El arranque
# ---------------------------------------------------------------------------


def validar_arranque(*, database_url: str) -> None:
    """Corre todos los checks y tira `ErrorConfiguracion` con todo junto, o nada.

    `database_url` lo pasa `core/db.py` ya resuelto (`DATABASE_URL` del
    entorno o el default local): así este módulo no necesita importar
    `core.db` —que es justamente quien importa `config_guard`— sólo para leer
    una constante, y no hay ciclo que armar.
    """
    entorno = (os.getenv("ENTORNO") or "development").strip().lower()
    errores: list[str] = []

    # Vale SIEMPRE, incluso en development: son afirmaciones sobre secretos y
    # destinos externos, no sobre la infraestructura compartida de este
    # equipo.
    errores.extend(_errores_tomtom())
    errores.extend(_errores_webhook())

    if entorno == "development" and not errores:
        return

    # De acá para abajo: infraestructura compartida. Se saltea en
    # development, salvo que arriba ya haya roto algo universal — en ese caso
    # se sigue acumulando (decisión 1: todos los errores juntos), no se
    # devuelve temprano.
    errores.extend(_errores_database_url(database_url))

    if errores:
        raise ErrorConfiguracion(
            "Configuración insegura para el arranque: " + "; ".join(dict.fromkeys(errores))
        )
