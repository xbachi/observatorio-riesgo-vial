"""Postura de licencia de lo que el sistema efectivamente publica.

EL PROBLEMA, MEDIDO EL 2026-08-23
`sources.reuso_comercial` y `sources.redistribucion` existen desde la migracion
085, `docs/licencias_fuentes.md` tiene el relevamiento hecho con cuidado, y
**NINGUNA linea de codigo lee esas columnas** --- ni el motor, ni el CLI, ni el
dashboard (`grep -rn "reuso_comercial" core/ cli.py web/` no devuelve nada fuera
de la migracion y de un test que "nunca falla: informa por log").

Y la exposicion no es teorica. Eventos de los ultimos 14 dias, por lo que la
fuente permite:

    requiere_autorizacion   678
    permitido               317
    desconocido             366
    prohibido               252

O sea que **solo el 20 % de lo que entra viene de una fuente con reuso comercial
permitido**, y 252 eventos vienen de fuentes donde esta explicitamente prohibido.

QUE ES Y QUE NO ES ESTE MODULO
Es un REPORTE, no un guardia. No bloquea ninguna ingesta ni tacha ningun evento:
hoy el observatorio es interno y mirar datos publicos para uso interno no es lo
mismo que redistribuirlos. La linea se cruza el dia que algo de esto se publique
o se venda, y para entonces hay que poder contestar "de donde salio cada dato y
que permite su fuente" sin reconstruirlo a mano.

Tampoco es una alarma recurrente: es una condicion ESTANDO, no un evento. Un
WARNING por corrida sobre algo que no cambia se vuelve ruido y tapa a los que si
son novedad --- ver `core/salud_alertas`, `core/dlq` y `core/salud_fuentes`, que
avisan de cosas que SI cambian.

`desconocido` NO es `permitido`. Es el DEFAULT de la columna, asi que una fuente
nueva se suma a la lista sin que nadie lo decida; por eso la auditoria compara
contra una lista registrada en vez de imprimirla.
"""

from __future__ import annotations

VOCABULARIO = ("permitido", "requiere_autorizacion", "prohibido", "desconocido")


def postura(cur, dias: int = 14) -> list[dict]:
    """Por clase de licencia: cuantas fuentes activas y cuanto aportaron.

    El conteo de eventos es lo que convierte una tabla de cumplimiento en una
    medida de EXPOSICION: veinte fuentes prohibidas que no traen nada pesan menos
    que una que trae la mitad del corpus.
    """
    cur.execute(
        """
        SELECT s.reuso_comercial::text  AS reuso,
               s.redistribucion::text   AS redistribucion,
               count(DISTINCT s.clave)  AS fuentes,
               count(DISTINCT e.id)     AS eventos,
               array_agg(DISTINCT s.clave ORDER BY s.clave) AS claves
          FROM sources s
          LEFT JOIN observations o
                 ON o.source_id = s.id
                AND o.creado_en > now() - make_interval(days => %(dias)s)
          LEFT JOIN events e ON e.id = o.event_id
         WHERE s.activa
         GROUP BY 1, 2
         ORDER BY 4 DESC
        """,
        {"dias": dias},
    )
    return list(cur.fetchall())


def sin_relevar(cur) -> list[str]:
    """Fuentes activas cuyo reuso comercial nadie relevo todavia."""
    cur.execute(
        "SELECT clave FROM sources "
        " WHERE activa AND reuso_comercial = 'desconocido' ORDER BY clave"
    )
    return [f["clave"] for f in cur.fetchall()]
