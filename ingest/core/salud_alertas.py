"""¿Alguien está recibiendo las alertas?

LO MEDIDO (2026-08-23)
391 alertas emitidas entre el 2026-08-15 y hoy 10:35. Entregadas: **cero**. Las
391 con `entrega = 'sin_canal'`, porque `ALERTAS_WEBHOOK_URL` no está definida.

El registro no miente --- el enum dice exactamente lo que pasó --- pero **nadie
lo dice en voz alta**. `enviar_webhook` devuelve `sin_canal` sin loguear nada, y
un observatorio que emite ocho días al vacío se ve igual que uno que funciona:
el dashboard muestra las alertas, la corrida termina en `ok`, y no hay una sola
línea que diga que del otro lado no hay nadie.

LA TRAMPA DIFERIDA, QUE ES PEOR
`config/alertas.yaml` tiene `hosts_permitidos: []`. La allowlist vacía falla
cerrado a propósito, y está bien --- pero significa que el día que alguien
defina `ALERTAS_WEBHOOK_URL` **toda** alerta va a salir `fallida` por la guarda.
O sea: el sistema va a parecer configurado y va a seguir sin entregar, y el
diagnóstico va a llegar recién con la primera alerta, que puede ser horas
después y de madrugada. Configurar el canal en dos lugares y enterarse en uno
solo es exactamente la forma de falla que este módulo existe para adelantar.

QUÉ HACE Y QUÉ NO
NO envía nada, NO toca la configuración y NO reintenta entregas viejas: mira el
estado y devuelve una frase accionable, o `None` si no hay nada que decir. Es un
detector, igual que `core/config_frescura.py`, y por el mismo motivo va colgado
del **latido**: es lo único que corre siempre, pase lo que pase con las fuentes.

Tampoco imprime nunca la URL. El hostname sí --- es lo que hay que poner en la
allowlist, así que sin él el aviso no sería accionable --- pero el resto de la
URL puede llevar un token en el path, y eso no va a un log.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# Cuánto para atrás se mira. Un día cubre el ciclo completo del scheduler sin
# arrastrar el ruido de la semana pasada: lo que importa es si el canal está
# mudo AHORA, no si alguna vez lo estuvo.
HORAS = 24


def _sin_imprimir_la_url(url: str) -> str:
    """Lo único que se puede decir de una URL que no se vio: si está."""
    return "definida" if url else "sin definir"


def aviso_de_canal_mudo(cur, cfg: dict | None = None, horas: int = HORAS) -> str | None:
    """Una frase accionable si las alertas no le están llegando a nadie.

    Devuelve `None` cuando no hay nada que avisar --- que incluye el caso "no
    hay canal y tampoco hubo alertas": sin alertas que perder, la ausencia de
    canal es una decisión, no una falla.
    """
    from .alertas import DestinoInvalido, config_por_defecto, validar_destino

    cfg = cfg if cfg is not None else config_por_defecto()
    wcfg = (cfg or {}).get("webhook") or {}
    permitidos = [str(h).lower() for h in (wcfg.get("hosts_permitidos") or [])]
    url = os.getenv("ALERTAS_WEBHOOK_URL", "").strip()

    cur.execute(
        """
        SELECT count(*) AS emitidas,
               count(*) FILTER (WHERE entrega = 'entregada')  AS entregadas,
               count(*) FILTER (WHERE entrega = 'sin_canal')  AS sin_canal,
               count(*) FILTER (WHERE entrega = 'fallida')    AS fallidas,
               count(*) FILTER (WHERE estado IN ('WARNING','CRITICAL')) AS altas
          FROM alertas
         WHERE emitida_en >= now() - make_interval(hours => %s)
        """,
        (horas,),
    )
    r = cur.fetchone()
    emitidas = r["emitidas"]
    # Cuántas quedaron sin entregar DESDE SIEMPRE. Se pregunta aparte porque el
    # caso que importa --- "este canal no entrego nunca nada" --- no se ve en
    # una ventana de 24 h: se ve en el total.
    cur.execute("SELECT count(*) AS n FROM alertas WHERE entrega = 'entregada'")
    entregadas_alguna_vez = cur.fetchone()["n"]

    # 1. El peor caso, y el que hay que adelantar: PARECE configurado.
    #    Se chequea aunque no haya alertas en la ventana --- justamente para
    #    enterarse antes de la primera y no durante.
    if url:
        try:
            host = validar_destino(
                url, wcfg, os.getenv("ALERTAS_WEBHOOK_PERMITIR_HTTP_LOCAL") == "1"
            )
        except DestinoInvalido as exc:
            faltante = "la allowlist esta VACIA" if not permitidos else f"la allowlist tiene {permitidos}"
            return (
                f"CANAL DE ALERTAS ROTO: hay ALERTAS_WEBHOOK_URL pero el destino "
                f"no pasa las guardas ({exc}). {faltante.capitalize()}, asi que "
                f"TODA alerta va a salir 'fallida'. Arreglo: agregar el hostname a "
                f"`webhook.hosts_permitidos` en config/alertas.yaml y reiniciar el "
                f"scheduler (launchctl kickstart -k gui/$UID/observatorio.scheduler)."
            )
        if r["fallidas"]:
            return (
                f"CANAL DE ALERTAS: {r['fallidas']} de {emitidas} alertas de las "
                f"ultimas {horas} h fallaron el envio a {host}. La alerta quedo "
                f"registrada igual (el dashboard la muestra), pero nadie la recibio. "
                f"Ver `alertas.entrega_detalle` para el motivo."
            )
        return None

    # 2. No hay URL. Sin alertas que perder, es una decision y no una falla.
    if emitidas == 0:
        return None

    # 3. No hay URL Y se estan emitiendo alertas: eso hay que decirlo.
    #    Se nombra aparte cuantas eran WARNING/CRITICAL porque "31 alertas sin
    #    entregar" y "31 alertas sin entregar, 12 de ellas altas" no son la
    #    misma noticia.
    nunca = " (este canal no entrego NINGUNA alerta jamas)" if entregadas_alguna_vez == 0 else ""
    return (
        f"CANAL DE ALERTAS MUDO: {emitidas} alertas emitidas en las ultimas "
        f"{horas} h --- {r['altas']} de ellas WARNING o CRITICAL --- y NINGUNA se "
        f"entrego: ALERTAS_WEBHOOK_URL esta {_sin_imprimir_la_url(url)}{nunca}. "
        f"Quedan registradas y visibles en el dashboard, pero no le llegan a nadie. "
        f"Una alerta emitida NO es una alerta recibida: si alguien tiene que "
        f"actuar, hoy se entera solo si mira. Arreglo: definir ALERTAS_WEBHOOK_URL "
        f"en el .env y agregar su hostname a `webhook.hosts_permitidos` en "
        f"config/alertas.yaml --- las DOS cosas, o sigue sin entregar."
    )
