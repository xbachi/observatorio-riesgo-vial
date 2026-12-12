"""Las 24 provincias del WFS público del IGN, y la provincia de cada tramo.

POR QUÉ EXISTE
==============
`red_vial.provincia` está en NULL en 13.886 de 20.345 tramos. Hasta hoy salía de
`PROVINCIA_POR_FDC` (`carga.py`), un diccionario a mano que traduce el acrónimo
del organismo que publicó la traza — "IDECOR" → Córdoba. Cubre 10 de los 20
acrónimos, y los que faltan son los ilegibles: "AVP", "UNIDE", "DPV".
Adivinarlos sería inventar.

Acá la provincia sale de la **geometría**, que es un hecho y no una lectura de
una sigla, y de una capa **pública sin credencial** (`ign:provincia`, verificada
el 2026-08-18: 200, 24 features). Es la misma decisión que se tomó para la traza
provincial y las zonas del SMN: si hay puerta pública, se usa la pública.

QUÉ NO HACE
===========
No reemplaza `zonas_smn`. Una provincia **no** es una región de umbrales: el SMN
distingue cordillera de llanura dentro de la misma provincia, que es justamente
por qué existen las 168 zonas.

Y no pisa lo que ya estaba: `red_vial.provincia_origen` distingue `fdc` (venía
del acrónimo) de `geom` (calculada acá). Una provincia deducida de una sigla y
una calculada contra el polígono no son la misma afirmación, aunque digan lo
mismo.
"""

from __future__ import annotations

import json
import logging

from core.geoservicios import wfs_getfeature
from core.http import cliente

log = logging.getLogger(__name__)

URL_WFS = "https://wms.ign.gob.ar/geoserver/ows"
CAPA = "ign:provincia"

SQL_UPSERT = """
INSERT INTO provincias (in1, nombre, nombre_completo, geom)
VALUES (%s, %s, %s, ST_Multi(ST_GeomFromGeoJSON(%s))::geography)
ON CONFLICT (in1) DO UPDATE SET
    nombre = EXCLUDED.nombre,
    nombre_completo = EXCLUDED.nombre_completo,
    geom = EXCLUDED.geom,
    cargada_en = now()
  WHERE provincias.nombre IS DISTINCT FROM EXCLUDED.nombre
     OR NOT ST_Equals(provincias.geom::geometry, EXCLUDED.geom::geometry)
"""

# Se asigna la provincia que MÁS se solapa con el tramo, no la primera que
# intersecta: un tramo de 10 km sobre el límite toca dos provincias, y quedarse
# con cualquiera de las dos sería una moneda al aire.
#
# `provincia_origen = 'geom'` deja por escrito que esta fila la resolvió la
# geometría. No se toca lo que ya tenía `origen = 'fdc'`: pisarlo escondería que
# el diccionario de acrónimos y el polígono podrían no coincidir, que es
# precisamente lo que conviene poder mirar.
# Reconstruye `provincias_partes` (migración 096): cada provincia partida con
# `ST_Subdivide`.
#
# **Por qué partir y no simplificar.** `ign:provincia` trae "Tierra del Fuego,
# Antártida e Islas del Atlántico Sur" con 3.269.176 vértices y 50 MB en un solo
# polígono, a detalle de costa. El índice GiST indexa el *bounding box*, así que
# cualquier tramo cuyo bbox lo tocara obligaba a evaluar el polígono entero:
# asignar la provincia a los 20.345 tramos tardaba **más de 10 minutos**.
# `ST_Subdivide` parte en pedazos cuya unión es **idéntica** al original —no se
# pierde ni se mueve un vértice—, y con eso los bboxes pasan a ser chicos.
# Simplificar habría sido más rápido y estaría MAL: mueve los bordes, y el borde
# es justo lo que decide de qué provincia es un tramo.
#
# Medido: construir 24 s (33.941 partes de ≤255 vértices), y el join contra los
# 20.282 tramos con geometría pasa de >10 min a **2,4 s**.
#
# **Lo que NO se hace, y se probó.** El 93,7 % de los vértices de Tierra del
# Fuego (3.063.643 de 3.269.176) cae en el reclamo antártico y las islas del
# Atlántico Sur, donde no hay una sola ruta, así que tentaba borrar las partes
# sin ninguna ruta cerca. Medido: ese `DELETE` tarda **más de 6 minutos** —más
# que todo lo que ahorra— porque es un anti-join espacial sobre las 33.941
# partes. Se quedan: con el bbox chico no le cuestan nada a ninguna consulta.
#
# `provincias` conserva la geometría oficial completa: esto es un derivado.
SQL_PARTES = """
TRUNCATE provincias_partes;
INSERT INTO provincias_partes (in1, geom)
SELECT p.in1, parte
  FROM provincias p, LATERAL ST_Subdivide(p.geom::geometry, 255) AS parte
"""

SQL_ASIGNAR = """
WITH candidatos AS (
    SELECT rv.id AS tramo_id, pp.in1,
           count(*) OVER (PARTITION BY rv.id) AS cuantas
      FROM red_vial rv
      JOIN LATERAL (
          SELECT DISTINCT pp.in1
            FROM provincias_partes pp
           WHERE ST_Intersects(rv.geom::geometry, pp.geom)
      ) pp ON true
     WHERE rv.geom IS NOT NULL
       AND (%(solo_faltantes)s IS FALSE OR rv.provincia IS NULL)
),
resuelto AS (
    -- Una sola provincia candidata: no hay nada que desempatar.
    SELECT c.tramo_id, p.nombre
      FROM candidatos c JOIN provincias p ON p.in1 = c.in1
     WHERE c.cuantas = 1
    UNION ALL
    -- Varias: recién ahí se mide cuánta traza cae en cada una. `ST_Intersection`
    -- contra polígonos provinciales es CARO —el de Tierra del Fuego incluye el
    -- reclamo antártico— y calcularlo para los ~20.000 tramos, cuando casi todos
    -- tienen una sola candidata, hacía que el comando tardara más de diez
    -- minutos. Acotado a los empates, son unos pocos cientos.
    SELECT tramo_id, nombre FROM (
        SELECT c.tramo_id, p.nombre,
               row_number() OVER (
                   PARTITION BY c.tramo_id
                   ORDER BY sum(ST_Length(ST_Intersection(rv.geom::geometry, pp.geom))) DESC
               ) AS puesto
          FROM candidatos c
          JOIN red_vial rv        ON rv.id = c.tramo_id
          JOIN provincias p       ON p.in1 = c.in1
          JOIN provincias_partes pp ON pp.in1 = c.in1
                                   AND ST_Intersects(rv.geom::geometry, pp.geom)
         WHERE c.cuantas > 1
         GROUP BY c.tramo_id, p.nombre
    ) empates WHERE puesto = 1
)
UPDATE red_vial rv
   SET provincia = resuelto.nombre,
       provincia_origen = 'geom'
  FROM resuelto
 WHERE resuelto.tramo_id = rv.id
   AND (rv.provincia IS DISTINCT FROM resuelto.nombre
        OR rv.provincia_origen IS DISTINCT FROM 'geom')
"""


def descargar() -> list[dict]:
    """Las 24 provincias del IGN. Sin credencial."""
    with cliente("red_vial") as cli:
        coleccion = wfs_getfeature(cli, URL_WFS, CAPA, srsName="EPSG:4326")
    rasgos = coleccion.get("features") or []
    log.info("provincias: %d features de %s", len(rasgos), CAPA)
    return rasgos


def cargar(cur, rasgos) -> dict:
    """Upsert de las 24 provincias. Idempotente."""
    escritas = 0
    sin_datos = 0
    for f in rasgos:
        p = f.get("properties") or {}
        in1 = (p.get("in1") or "").strip()
        nombre = (p.get("nam") or "").strip()
        geom = f.get("geometry")
        if not in1 or not nombre or not geom or not geom.get("coordinates"):
            sin_datos += 1
            continue
        cur.execute(SQL_UPSERT, (in1, nombre, (p.get("fna") or "").strip() or None,
                                 json.dumps(geom)))
        if cur.rowcount:
            escritas += 1
    cur.execute("SELECT count(*) AS n FROM provincias")
    total = cur.fetchone()["n"]
    log.info("provincias: %d en la tabla (%d escritas, %d descartadas)",
             total, escritas, sin_datos)
    return {"provincias": total, "escritas": escritas, "descartadas": sin_datos}


def construir_partes(cur) -> dict:
    """Reconstruye `provincias_partes` desde `provincias`. Ver `SQL_PARTES`."""
    cur.execute(SQL_PARTES)
    cur.execute(
        "SELECT count(*) AS partes, max(ST_NPoints(geom)) AS max_vertices "
        "  FROM provincias_partes"
    )
    r = dict(cur.fetchone() or {})
    log.info("provincias_partes: %s partes, máximo %s vértices cada una",
             r.get("partes"), r.get("max_vertices"))
    return r


def asignar_a_red_vial(cur, solo_faltantes: bool = False) -> dict:
    """Resuelve `red_vial.provincia` por geometría, contra `provincias_partes`."""
    cur.execute("SELECT count(*) AS n FROM provincias_partes")
    if not cur.fetchone()["n"]:
        construir_partes(cur)
    cur.execute(SQL_ASIGNAR, {"solo_faltantes": solo_faltantes})
    tocados = cur.rowcount
    cur.execute(
        """
        SELECT count(*) AS tramos,
               count(*) FILTER (WHERE provincia IS NULL)               AS sin_provincia,
               count(*) FILTER (WHERE provincia_origen = 'geom')       AS por_geometria,
               count(*) FILTER (WHERE provincia_origen = 'fdc')        AS por_acronimo
          FROM red_vial WHERE geom IS NOT NULL
        """
    )
    return {"tocados": tocados, **dict(cur.fetchone() or {})}


def discrepancias_fdc_vs_geom(cur, limite: int = 20) -> list[dict]:
    """Tramos donde el acrónimo del organismo y el polígono dicen provincias distintas.

    Es la pregunta que un `UPDATE` ciego habría tapado, y tiene respuesta útil:
    el acrónimo dice **quién publica** la traza y la geometría dice **dónde
    está**. Medido el 2026-08-18: 14 tramos difieren, todos de borde — 5 de la
    vialidad de Jujuy caen en Salta, 7 de Córdoba en Santa Fe / Santiago del
    Estero, 1 de La Rioja en Catamarca, 1 de Salta en Jujuy. Sobre la ubicación
    manda la geometría; el acrónimo sigue siendo cierto sobre el organismo.

    La opinión del acrónimo se deriva de `red_vial.origen` (`rutas_ra:<fdc>` o `ign:<fdc>`) y
    **no** del valor guardado en `provincia`: así el contraste sigue sirviendo
    después de reasignar la columna por geometría, que es lo que deja una sola
    grafía y un solo método. Si se comparara contra lo guardado, el chequeo se
    apagaría solo en cuanto cumpliera su función.
    """
    from .carga import PROVINCIA_POR_FDC

    if not PROVINCIA_POR_FDC:
        return []
    valores = ", ".join(["(%s, %s)"] * len(PROVINCIA_POR_FDC))
    params: list = []
    for fdc, provincia in PROVINCIA_POR_FDC.items():
        params += [fdc, provincia]
    params.append(limite)
    cur.execute(
        f"""
        WITH dicc(fdc, provincia) AS (VALUES {valores})
        SELECT dicc.provincia AS por_acronimo, p.nombre AS por_geometria,
               count(*) AS tramos
          FROM red_vial rv
          JOIN dicc ON rv.origen IN ('rutas_ra:' || dicc.fdc, 'ign:' || dicc.fdc)
          JOIN LATERAL (
              SELECT p.nombre
                FROM provincias p
               WHERE ST_Intersects(rv.geom::geometry, p.geom::geometry)
               ORDER BY ST_Length(ST_Intersection(rv.geom::geometry, p.geom::geometry)) DESC
               LIMIT 1
          ) p ON true
         WHERE rv.geom IS NOT NULL
           AND dicc.provincia IS DISTINCT FROM p.nombre
         GROUP BY 1, 2 ORDER BY 3 DESC LIMIT %s
        """,
        params,
    )
    return [dict(f) for f in cur.fetchall()]
