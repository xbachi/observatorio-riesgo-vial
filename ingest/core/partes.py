"""Recepciones y respaldo de las afirmaciones de cierre.

El evento consolidado orienta la búsqueda. La prueba de autoridad se toma de
la observación individual y se localiza para cada tramo antes de puntuar.
"""
from datetime import datetime
from functools import lru_cache
from unicodedata import combining, normalize

from core.dedup import es_ruta_provincial, evidencia_sostiene_el_evento
from core.geo import normalizar_ruta


@lru_cache(maxsize=8192)
def rutas_compatibles(ruta_a: str | None, ruta_b: str | None) -> bool:
    """Conservar jurisdicción y letras. Solo AU y RN admiten el mismo número."""
    a, b = normalizar_ruta(ruta_a), normalizar_ruta(ruta_b)
    if not a or not b or a == b:
        return True
    if {a[:2], b[:2]} == {"AU", "RN"}:
        return bool(a[2:]) and a[2:] == b[2:]
    return False


def _provincia(nombre: str) -> str:
    return "".join(c for c in normalize("NFD", nombre.casefold().strip()) if not combining(c))


def registrar_recepcion(cur, raw_id: int, corrida_id: int | None, snapshot: bool) -> list[int]:
    """Distinguir A→A de A→B→A sin volver a crear observaciones.

    Una copia vieja no resuelve cuál versión regía en el origen. Conservar
    ambas para la revisión, y no acreditar frescura a B por haber recibido A.
    """
    ambiguos = []
    if snapshot:
        cur.execute("""
            WITH discrepantes AS (
                SELECT DISTINCT o.event_id
                  FROM observations o
                  JOIN LATERAL (
                    SELECT n.* FROM observations n
                     WHERE n.event_id = o.event_id AND n.source_id = o.source_id
                       AND n.id_externo IS NOT DISTINCT FROM o.id_externo
                       AND n.raw_document_id IS DISTINCT FROM o.raw_document_id
                       AND (n.creado_en, n.id) > (o.creado_en, o.id)
                     ORDER BY n.creado_en DESC, n.id DESC LIMIT 1
                  ) ultimo ON true
                 WHERE o.raw_document_id = %s AND o.event_id IS NOT NULL
                   AND (o.tipo, o.ruta, o.km_desde, o.km_hasta, o.ocurrido_desde, o.ocurrido_hasta,
                        o.sentido, o.geom::text, o.descripcion_original)
                       IS DISTINCT FROM
                       (ultimo.tipo, ultimo.ruta, ultimo.km_desde, ultimo.km_hasta,
                        ultimo.ocurrido_desde, ultimo.ocurrido_hasta, ultimo.sentido,
                        ultimo.geom::text, ultimo.descripcion_original)
            ), registrar AS (
                INSERT INTO revision_partes (event_id, motivo, raw_document_id)
                SELECT event_id, 'reaparicion', %s FROM discrepantes
                ON CONFLICT (event_id, motivo) WHERE resuelta_en IS NULL DO UPDATE
                   SET raw_document_id = EXCLUDED.raw_document_id
            )
            SELECT event_id FROM discrepantes ORDER BY event_id
        """, (raw_id, raw_id))
        ambiguos = [r["event_id"] for r in cur.fetchall()]
    if corrida_id is not None:
        cur.execute("""
            INSERT INTO recepciones_parte(raw_document_id, corrida_id, eventos_ambiguos)
            SELECT %s,%s,%s WHERE EXISTS (SELECT FROM observations WHERE raw_document_id=%s)
            ON CONFLICT DO NOTHING
        """, (raw_id, corrida_id, ambiguos, raw_id))
    return ambiguos


def revisar_tras_desmentido(cur, raw_id: int) -> None:
    cur.execute("""
        INSERT INTO revision_partes(event_id,motivo,raw_document_id)
        SELECT DISTINCT e.id,'nuevo_tras_desmentido',o.raw_document_id
          FROM observations o JOIN events e ON e.id=o.event_id
         WHERE o.raw_document_id=%s AND e.estado='desmentido'
           AND o.creado_en > e.revisado_en
        ON CONFLICT (event_id, motivo) WHERE resuelta_en IS NULL DO UPDATE
           SET raw_document_id=EXCLUDED.raw_document_id
    """, (raw_id,))


def leer_partes_cierre(cur, cfg: dict, corte: datetime) -> dict[tuple[int, int], list[dict]]:
    """Última versión por elemento de la fuente, *antes* del filtro por tipo.

    Solo se comprueba la red ya asociada a un evento. Una geometría en otro
    tramo no presta su autoridad a un punto de la misma vía. Usar km solo
    cuando son oficiales y la fuente identifica la ruta.
    """
    cc = cfg.get("cierre_confirmado", {})
    viales = set(cc.get("autoridades_viales") or [])
    fronteras = set(cc.get("autoridades_frontera") or []) | viales
    tipos_viales = set(cc.get("tipos_cierre_vial", [])) | set(
        cfg.get("puentes", {}).get("tipos_confirmacion", [])
    )
    cur.execute("""
        WITH ultimas AS MATERIALIZED (
            SELECT DISTINCT ON (o.event_id, o.source_id, o.id_externo)
                   o.*, s.clave, e.tipo AS tipo_evento, e.provincia AS provincia_evento,
                   s.frecuencia_minutos, s.ventana_desde, s.ventana_hasta
              FROM events e JOIN observations o ON o.event_id=e.id
              JOIN sources s ON s.id=o.source_id
             WHERE e.estado IN ('activo','dudoso') AND e.tipo::text = ANY(%(tipos)s)
               AND s.clave=ANY(%(fuentes)s) AND o.creado_en <= %(corte)s
             ORDER BY o.event_id,o.source_id,o.id_externo,o.creado_en DESC,o.id DESC
        ), partes AS (
            SELECT o.*, GREATEST(o.creado_en, (
                      SELECT rp.recibido_en FROM recepciones_parte rp
                       WHERE rp.raw_document_id=o.raw_document_id AND rp.recibido_en <= %(corte)s
                         AND NOT (o.event_id = ANY(rp.eventos_ambiguos))
                       ORDER BY rp.recibido_en DESC LIMIT 1
                   )) AS visto_en
              FROM ultimas o
             WHERE o.tipo=o.tipo_evento AND (o.publicado_en IS NULL OR o.publicado_en <= %(corte)s)
        )
        SELECT o.event_id, o.id, o.raw_document_id, o.source_id, o.clave, o.tipo::text,
               o.ruta, o.provincia, o.provincia_evento, o.descripcion_original,
               o.ocurrido_desde, o.ocurrido_hasta, o.vigencia_hasta, o.publicado_en,
               o.visto_en AS creado_en, o.naturaleza_ventana::text, o.frecuencia_minutos,
               o.ventana_desde, o.ventana_hasta,
               r.id AS tramo_id, r.ruta AS ruta_tramo, r.provincia AS provincia_tramo,
               CASE WHEN r.km_oficial AND o.km_desde IS NOT NULL AND o.ruta IS NOT NULL THEN
                   r.km_desde <= greatest(o.km_desde, o.km_hasta)
                   AND r.km_hasta > least(o.km_desde, o.km_hasta)
                   ELSE ST_DWithin(o.geom,r.geom,coalesce(em.radio_aplicado_m,%(radio)s))
               END AS cerca
          FROM partes o JOIN tramos_del_hecho et ON et.event_id=o.event_id
          JOIN red_vial r ON r.id=et.tramo_id
          LEFT JOIN evento_match em ON em.event_id=o.event_id
         ORDER BY o.visto_en DESC,o.id DESC
    """, {
        "tipos": sorted(tipos_viales | set(cc.get("tipos_cierre_frontera", []))),
        "fuentes": sorted(fronteras), "corte": corte,
        "radio": int(cfg.get("matching", {}).get("radio_geom_m", 2000)),
    })
    salida = {}
    vigencias = {}
    for p in cur.fetchall():
        permitidas = viales if p["tipo"] in tipos_viales else fronteras
        if p["clave"] not in permitidas or not p["cerca"]:
            continue
        if not rutas_compatibles(p["ruta"], p["ruta_tramo"]):
            continue
        if es_ruta_provincial(p["ruta_tramo"]):
            provincias = {_provincia(x) for x in
                          (p["provincia"], p["provincia_evento"], p["provincia_tramo"]) if x}
            if len(provincias) > 1:
                continue
        if p["id"] not in vigencias:
            vigencias[p["id"]] = evidencia_sostiene_el_evento(p, corte, cur=cur)
        if vigencias[p["id"]]:
            salida.setdefault((p["event_id"], p["tramo_id"]), []).append(p)
    return salida


def respaldo_en_ventana(partes: list[dict], evento: dict, desde: datetime, hasta: datetime) -> dict | None:
    """Seleccionar un parte que afirma el hecho en el intervalo que se evalúa."""
    if evento.get("naturaleza_ventana") == "pronosticada":
        return None
    for p in partes:
        if p.get("naturaleza_ventana") == "pronosticada":
            continue
        inicio = max(desde, evento.get("ocurrido_desde") or desde, p.get("ocurrido_desde") or desde)
        fin = min(hasta, evento.get("ocurrido_hasta") or hasta, p.get("ocurrido_hasta") or hasta)
        if inicio < fin:
            return p
    return None
