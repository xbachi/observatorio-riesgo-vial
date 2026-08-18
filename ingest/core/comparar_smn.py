"""Comparar los dos caminos al SMN: `smn_alertas` (credencial) y `smn_cap` (público).

POR QUÉ EXISTE
==============
`smn_alertas` entra por el portal del MinSeg con la credencial SINAME y es, por
lejos, la señal más grande del motor: `alerta_smn` son 358.764 filas de
`amenaza_evidencia` sobre ~205.000 amenazas. `smn_cap` lee los feeds CAP
públicos del propio SMN (`ssl.smn.gob.ar`, CC BY 4.0) y ya está andando.

Reemplazar una por la otra es el paso más grande hacia la independencia del
portal, y **no se puede decidir de memoria**: las dos publican los mismos avisos
del mismo organismo, pero con geometrías distintas. `smn_alertas` pinta ZONAS
enteras del SMN (168 polígonos que teselan el país); `smn_cap` trae el polígono
del aviso, que es más chico. Cuál de los dos tiene razón no es una pregunta de
cobertura sino de precisión, y contestarla necesita verdad de campo.

Este módulo publica el número, no la decisión.

QUÉ COMPARA, Y QUÉ NO
=====================
Compara **cobertura espacial vigente**: cuántos tramos de `red_vial` marca cada
camino ahora mismo, por fenómeno, y cuántos marca uno y no el otro. Es la
pregunta que decide qué pierde el motor, porque el motor consume tramos.

NO compara latencia ni contenido del texto: para eso hace falta seguir el mismo
aviso por los dos canales, y `smn_cap` no expone el identificador de zona que
usa `smn_alertas`. Queda anotado como límite, no disimulado.

**Una foto no alcanza.** Con una sola corrida se ve el estado del momento; la
pregunta ("¿es sistemático que uno cubra más?") necesita la serie. Por eso el
comando se puede correr todos los días y guarda cada medición.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

#: Las dos claves que se comparan. `smn_acp` queda afuera a propósito, y NO
#: porque sea inerte: entra con `tipo='otro'` y `severidad NULL`, así que no
#: alimenta ningún fenómeno, pero un aporte sin fenómeno igual se combina por
#: noisy-OR (ver `probabilidad.py:599`) y empuja el número con hasta 0,031 en
#: 4.250 filas de evidencia. Queda afuera porque su linaje es propio y su
#: geometría no es comparable con la de una zona: meterlo acá mezclaría tres
#: cosas. Arreglar su parseo sin unificar el linaje recrearía además el bug de
#: corroboración de `e315ac6` — el mismo aviso contado como dos testigos.
CLAVE_PORTAL = "smn_alertas"
CLAVE_PUBLICA = "smn_cap"

SQL_COBERTURA = """
WITH cobertura AS (
    SELECT s.clave, e.tipo::text AS tipo, et.tramo_id, e.id AS event_id
      FROM events e
      JOIN observations o    ON o.event_id = e.id
      JOIN raw_documents rd  ON rd.id = o.raw_document_id
      JOIN sources s         ON s.id = rd.source_id
      JOIN evento_tramo et   ON et.event_id = e.id
     WHERE s.clave IN (%(portal)s, %(publica)s)
       AND e.estado = 'activo'
)
SELECT
    tipo,
    count(DISTINCT tramo_id) FILTER (WHERE clave = %(portal)s)  AS tramos_portal,
    count(DISTINCT tramo_id) FILTER (WHERE clave = %(publica)s) AS tramos_publica,
    count(DISTINCT event_id) FILTER (WHERE clave = %(portal)s)  AS eventos_portal,
    count(DISTINCT event_id) FILTER (WHERE clave = %(publica)s) AS eventos_publica
  FROM cobertura
 GROUP BY tipo
 ORDER BY tramos_portal DESC NULLS LAST
"""

SQL_CONJUNTOS = """
WITH cobertura AS (
    SELECT s.clave, et.tramo_id
      FROM events e
      JOIN observations o    ON o.event_id = e.id
      JOIN raw_documents rd  ON rd.id = o.raw_document_id
      JOIN sources s         ON s.id = rd.source_id
      JOIN evento_tramo et   ON et.event_id = e.id
     WHERE s.clave IN (%(portal)s, %(publica)s)
       AND e.estado = 'activo'
),
portal  AS (SELECT DISTINCT tramo_id FROM cobertura WHERE clave = %(portal)s),
publica AS (SELECT DISTINCT tramo_id FROM cobertura WHERE clave = %(publica)s)
SELECT
    (SELECT count(*) FROM portal)                                  AS solo_o_ambos_portal,
    (SELECT count(*) FROM publica)                                 AS solo_o_ambos_publica,
    (SELECT count(*) FROM (SELECT * FROM portal  EXCEPT SELECT * FROM publica) t) AS solo_portal,
    (SELECT count(*) FROM (SELECT * FROM publica EXCEPT SELECT * FROM portal)  t) AS solo_publica,
    (SELECT count(*) FROM (SELECT * FROM portal  INTERSECT SELECT * FROM publica) t) AS ambos
"""

SQL_CORRIDAS = """
SELECT s.clave,
       count(*) FILTER (WHERE r.estado = 'ok' AND NOT r.dry_run) AS corridas_ok,
       max(r.iniciada_en) FILTER (WHERE r.estado = 'ok')         AS ultima_ok
  FROM sources s
  LEFT JOIN ingestion_runs r ON r.source_id = s.id
 WHERE s.clave IN (%(portal)s, %(publica)s)
 GROUP BY s.clave
"""


def comparar(cur) -> dict:
    """Foto de la cobertura de los dos caminos. No escribe nada."""
    params = {"portal": CLAVE_PORTAL, "publica": CLAVE_PUBLICA}

    cur.execute(SQL_CORRIDAS, params)
    corridas = {f["clave"]: f for f in cur.fetchall()}

    cur.execute(SQL_COBERTURA, params)
    por_tipo = [dict(f) for f in cur.fetchall()]

    cur.execute(SQL_CONJUNTOS, params)
    conjuntos = dict(cur.fetchone() or {})

    portal = conjuntos.get("solo_o_ambos_portal") or 0
    publica = conjuntos.get("solo_o_ambos_publica") or 0
    solo_portal = conjuntos.get("solo_portal") or 0
    solo_publica = conjuntos.get("solo_publica") or 0

    # El veredicto de la foto, con vocabulario cerrado. NO dice cuál es mejor:
    # dice qué forma tiene la diferencia, que es lo único que se puede afirmar
    # sin verdad de campo.
    if portal == 0 and publica == 0:
        forma = "sin_cobertura_de_ninguno"
    elif solo_publica == 0 and solo_portal == 0:
        forma = "identicas"
    elif solo_publica == 0:
        forma = "publica_es_subconjunto_del_portal"
    elif solo_portal == 0:
        forma = "portal_es_subconjunto_de_la_publica"
    else:
        forma = "se_cruzan_parcialmente"

    return {
        "corridas": corridas,
        "por_tipo": por_tipo,
        "conjuntos": conjuntos,
        "forma": forma,
        "perdida_al_migrar_tramos": solo_portal,
        "ganancia_al_migrar_tramos": solo_publica,
    }


def glosa(forma: str) -> str:
    """Qué significa cada forma, en términos de qué se puede y qué no se puede decidir."""
    return {
        "publica_es_subconjunto_del_portal": (
            "Todo lo que marca el feed público lo marca también el portal, y el portal "
            "marca además otros tramos. NO significa que el portal sea mejor: pinta ZONAS "
            "enteras del SMN, así que sobre-marca por construcción. Cuál de los dos tiene "
            "razón es precisión, no cobertura, y sin verdad de campo no se decide."
        ),
        "portal_es_subconjunto_de_la_publica": (
            "El feed público marca todo lo del portal y más. Migrar no perdería cobertura."
        ),
        "identicas": "Los dos marcan exactamente los mismos tramos.",
        "se_cruzan_parcialmente": (
            "Cada uno marca tramos que el otro no. Migrar cambia QUÉ se cubre, no sólo "
            "cuánto: hay que mirar los casos, no el total."
        ),
        "sin_cobertura_de_ninguno": (
            "Ninguno de los dos tiene eventos activos con tramos ahora mismo. La foto no "
            "dice nada; repetirla cuando haya alertas vigentes."
        ),
    }.get(forma, forma)
