"""`ign:vial_provincial` al lado de nuestra traza, para poder decidir con un número.

POR QUÉ
=======
16.727 de los 20.345 tramos de `red_vial` (82,2 %) tienen su geometría de
`Rutas_RA`, que entra con la credencial SINAME. El IGN publica su propia
compilación provincial en un WFS abierto, así que existe un camino público —
pero **es otra compilación, no la misma**, y recargar `red_vial` a ciegas
reasigna `evento_tramo`, `tramo_zona_smn`, `tramo_celda_clima`,
`tramo_vigilancia` y `amenazas`. Descubrir después cuánto se movió es el orden
equivocado.

Este módulo baja la capa a `red_vial_ign_sombra` y mide, tramo por tramo, a qué
distancia está la línea del IGN más cercana. Con eso se contesta lo que decide:
cuánto de nuestra traza reproduce el IGN, dónde no llega, y qué provincias cubre
una y no la otra.

NO toca `red_vial`. NO tiene fila en `sources`. Se corre a mano.

SOBRE EL TOPE DE BÚSQUEDA
=========================
`TOPE_BUSQUEDA_M` no es una tolerancia de "coinciden": es hasta dónde se busca.
Un tramo cuya línea más cercana está a 4 km no es un tramo cubierto con 4 km de
error, es un tramo que el IGN no tiene. La convención es la de `evento_match`
(migración 074): fila presente con `distancia_m` en NULL significa **más lejos
que el tope**, que es distinto de "no se midió".
"""

from __future__ import annotations

import json
import logging
from typing import Iterable

from core.geoservicios import wfs_getfeature
from core.http import cliente

log = logging.getLogger(__name__)

URL_WFS = "https://wms.ign.gob.ar/geoserver/ows"
CAPA_PROVINCIAL = "ign:vial_provincial"

#: Hasta dónde se busca la línea más cercana. 2 km es holgado a propósito: la
#: pregunta no es "¿coincide?" sino "¿existe algo del IGN por acá?", y con un
#: radio corto un desplazamiento de compilación se leería como ausencia.
TOPE_BUSQUEDA_M = 2000

SQL_VACIAR = "TRUNCATE red_vial_ign_sombra CASCADE"

SQL_INSERTAR = """
INSERT INTO red_vial_ign_sombra (gid, rtn, fdc, sag, typ, rst, hct, geom)
VALUES (%s, %s, %s, %s, %s, %s, %s,
        ST_Multi(ST_GeomFromGeoJSON(%s))::geography)
ON CONFLICT (gid) DO UPDATE SET
    rtn = EXCLUDED.rtn, fdc = EXCLUDED.fdc, sag = EXCLUDED.sag,
    typ = EXCLUDED.typ, rst = EXCLUDED.rst, hct = EXCLUDED.hct,
    geom = EXCLUDED.geom, cargado_en = now()
"""

# El `LATERAL` trae SIEMPRE la línea más cercana por KNN (`ORDER BY <->`) y el
# tope se aplica DESPUÉS, sobre la distancia ya calculada.
#
# El orden importa y costó medirlo: con `WHERE ST_DWithin(...)` DENTRO del
# subquery, el planificador no puede usar el índice GiST para el KNN y la
# consulta pasó de 4 minutos a más de 13 sin terminar. Con KNN solo, el plan es
# `Index Scan ... Order By: (geom <-> geom)` y son ~11 ms por tramo.
#
# El tope sigue significando lo mismo: `distancia_m` en NULL con la fila presente
# es "más lejos que el tope", no "sin medir" — pero ahora se guarda también el
# `gid` de la línea más cercana aunque esté lejos, que es información útil para
# mirar un caso a mano.
SQL_COMPARAR = """
INSERT INTO red_vial_ign_cobertura (tramo_id, gid_mas_cerca, distancia_m, fdc, rtn)
SELECT rv.id,
       cerca.gid,
       CASE WHEN cerca.dist <= %(tope)s THEN round(cerca.dist::numeric, 1) END,
       cerca.fdc,
       cerca.rtn
  FROM red_vial rv
  LEFT JOIN LATERAL (
      SELECT i.gid, i.fdc, i.rtn, ST_Distance(i.geom, rv.geom) AS dist
        FROM red_vial_ign_sombra i
       ORDER BY i.geom <-> rv.geom
       LIMIT 1
  ) cerca ON true
 WHERE rv.geom IS NOT NULL
ON CONFLICT (tramo_id) DO UPDATE SET
    gid_mas_cerca = EXCLUDED.gid_mas_cerca,
    distancia_m   = EXCLUDED.distancia_m,
    fdc           = EXCLUDED.fdc,
    rtn           = EXCLUDED.rtn,
    calculado_en  = now()
"""


def descargar(max_paginas: int = 50) -> list[dict]:
    """Baja `ign:vial_provincial` del WFS público del IGN. Sin credencial."""
    with cliente("red_vial") as cli:
        coleccion = wfs_getfeature(
            cli, URL_WFS, CAPA_PROVINCIAL, max_paginas=max_paginas, srsName="EPSG:4326", exigir_completa=True,
        )
    rasgos = coleccion.get("features") or []
    log.info("ign_sombra: %d features de %s", len(rasgos), CAPA_PROVINCIAL)
    return rasgos


def _entero(valor) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def cargar(cur, rasgos: Iterable[dict], vaciar: bool = True) -> dict:
    """Persiste los features en `red_vial_ign_sombra`."""
    if vaciar:
        cur.execute(SQL_VACIAR)
    filas = []
    sin_geom = 0
    for f in rasgos:
        p = f.get("properties") or {}
        gid = _entero(p.get("gid"))
        geom = f.get("geometry")
        if gid is None or not geom or not geom.get("coordinates"):
            sin_geom += 1
            continue
        filas.append((
            gid, p.get("rtn"), p.get("fdc"), p.get("sag"),
            _entero(p.get("typ")), _entero(p.get("rst")), _entero(p.get("hct")),
            json.dumps(geom),
        ))
    # `executemany` en un solo viaje: fila por fila con round-trip tardaba más
    # de diez minutos para 12.928 features.
    cur.executemany(SQL_INSERTAR, filas)
    cur.execute("SELECT count(*) AS n, round(sum(largo_km)) AS km FROM red_vial_ign_sombra")
    r = cur.fetchone()
    log.info("ign_sombra: %d filas cargadas (%s km), %d descartadas", r["n"], r["km"], sin_geom)
    return {"cargadas": r["n"], "km": r["km"], "descartadas": sin_geom}


def comparar(cur, tope_m: int = TOPE_BUSQUEDA_M) -> dict:
    """Recalcula `red_vial_ign_cobertura` y devuelve el resumen.

    Es el paso CARO (~4 minutos: un KNN por cada uno de los 20.345 tramos). Para
    volver a leer lo ya calculado está `resumen()`, que no recalcula nada.
    """
    cur.execute("TRUNCATE red_vial_ign_cobertura")
    cur.execute(SQL_COMPARAR, {"tope": tope_m})
    return resumen(cur, tope_m=tope_m)


def resumen(cur, tope_m: int = TOPE_BUSQUEDA_M) -> dict:
    """Lee `red_vial_ign_cobertura` sin recalcularla."""
    cur.execute(
        """
        SELECT
            count(*)                                            AS tramos,
            count(*) FILTER (WHERE rv.origen LIKE 'ign:%')      AS del_ign,
            count(*) FILTER (WHERE distancia_m IS NOT NULL)      AS con_linea_ign,
            count(*) FILTER (WHERE distancia_m <= 100)           AS a_100m,
            count(*) FILTER (WHERE distancia_m <= 250)           AS a_250m,
            count(*) FILTER (WHERE distancia_m <= 500)           AS a_500m,
            round(percentile_cont(0.5) WITHIN GROUP (
                ORDER BY distancia_m)::numeric, 1)               AS mediana_m
          FROM red_vial_ign_cobertura c
          JOIN red_vial rv ON rv.id = c.tramo_id
         WHERE rv.jurisdiccion = 'provincial'
        """
    )
    provincial = dict(cur.fetchone() or {})

    cur.execute(
        """
        SELECT rv.origen AS ide,
               count(*) AS tramos,
               count(*) FILTER (WHERE c.distancia_m <= 250) AS cubiertos
          FROM red_vial rv
          JOIN red_vial_ign_cobertura c ON c.tramo_id = rv.id
         WHERE rv.jurisdiccion = 'provincial'
         GROUP BY 1 ORDER BY 2 DESC
        """
    )
    por_ide = [dict(f) for f in cur.fetchall()]

    # La dirección INVERSA: qué trae el IGN que nuestra red no cubre.
    #
    # ⚠️ NO se puede contestar con `gid_mas_cerca`, y la primera versión lo
    # intentaba: esa columna guarda UNA línea por tramo, así que una línea del
    # IGN que está cerca de varios tramos pero nunca es LA más cercana aparecía
    # como "sin tramo". Daba 30-70 % por vialidad y no significaba nada —
    # con 12.928 líneas y 20.345 tramos, la mayoría nunca puede ser la ganadora.
    #
    # La pregunta correcta es "¿hay ALGÚN tramo nuestro cerca de esta línea?", y
    # eso es un `EXISTS` con `ST_DWithin` desde el lado del IGN, que usa el
    # índice de `red_vial`.
    cur.execute(
        """
        SELECT i.fdc,
               count(*)                        AS features,
               round(sum(i.largo_km))          AS km,
               count(*) FILTER (WHERE NOT EXISTS (
                   SELECT 1 FROM red_vial rv
                    WHERE rv.geom IS NOT NULL
                      AND ST_DWithin(rv.geom, i.geom, %(tope)s))) AS sin_tramo_cerca
          FROM red_vial_ign_sombra i
         GROUP BY 1 ORDER BY 2 DESC
        """,
        {"tope": 250},
    )
    por_fdc = [dict(f) for f in cur.fetchall()]

    return {"provincial": provincial, "por_ide": por_ide, "por_fdc": por_fdc, "tope_m": tope_m}
