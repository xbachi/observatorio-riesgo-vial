"""Traza de la red vial nacional del IGN, y relleno de los huecos de `red_vial`.

Contexto: `red_vial` corta la red nacional cada 10 km usando `mojones_km` (las
progresivas oficiales de DNV). Esa capa tiene huecos, y en cada hueco el tramo
queda con `geom` en NULL: como el matching evento->tramo es principalmente
`ST_DWithin` sobre la geometria, ese tramo es un punto ciego.

El IGN publica la traza de la red nacional en un WFS abierto y sin
credenciales. La capa tiene la polilinea pero **no tiene progresiva** (esquema
real en `FUENTE_IGN.md`), asi que por si sola no ubica un km.

Este modulo hace dos cosas:

1. `cargar_traza_ign`: baja la capa y la guarda en `traza_ign`, tal cual viene,
   indexada por ruta normalizada. Es la traza de la ruta completa.

2. `rellenar_geometrias`: completa la `geom` de los tramos nacionales que estan
   en NULL, **cortando la traza entre dos mojones reales**. Nunca mide la traza
   completa para deducir un km: eso seria inventar la progresiva (ver la nota
   larga en `db/migrations/036_traza_ign.sql`).
"""

from __future__ import annotations

import logging

import httpx

from core.db import obtener_conexion
from core.geo import normalizar_ruta
from core.geoservicios import wfs_getfeature

log = logging.getLogger(__name__)

URL_WFS = "https://wms.ign.gob.ar/geoserver/ows"
CAPA_NACIONAL = "ign:vial_nacional"

# Pasos de frontera internacionales del IGN (verificado 2026-08-17): 158
# features, `gid`/`cod_pfi`/`nom_pfi`/`prov`/`lat_pfi`/`lon_pfi`/`cruce_pfi`
# (TERRESTRE|FLUVIAL|LACUSTRE, y un caso combinado "TERRESTRE, FLUVIAL"),
# geometría Point. Usada por `cli.py pasos-ign cargar` (ver ese comando para
# el diff contra `config/pasos_fronterizos.yaml`).
CAPA_PASOS = "ign:pasos_de_fronteras_internacionales"

# GeoServer exige orden explicito para paginar una capa sin clave primaria
# declarada (misma trampa que sigvial): `gid` es el id que ya usa
# `filas_de_features` para deduplicar, asi que sirve de sortBy.
CAMPO_ID = "gid"
PAGINA = 10_000

# --------------------------------------------------------------------------
# Umbrales del relleno. Los tres se aplican juntos: el primero acota cuanto se
# puede interpolar, el segundo verifica que la traza sea la misma ruta, y el
# tercero descarta el resultado si igual salio absurdo.
# --------------------------------------------------------------------------

# Distancia maxima (medida en PROGRESIVA) entre los dos mojones que encierran
# el hueco. Fuera de esta ventana no se rellena: interpolar 500 km entre dos
# mojones es inventar la progresiva de todo lo que hay en el medio.
#
# Por que 30 km: junto con `TOLERANCIA_ARCO_REL` (2 %) acota el error de
# posicion a ~0,6 km, bastante menos que `core.geo.UMBRAL_MOJON_KM` (3 km), que
# es el error que el proyecto ya acepta al ubicar un km sobre la ruta. Y cubre
# los huecos reales de la capa (el de la RN3 en Bahia Blanca son 19 km).
BRECHA_MAX_KM = 30.0

# Cuanto puede estar un mojon de la traza del IGN para considerar que hablan de
# la misma calzada. El mojon es un cartel al costado de la ruta y la traza es el
# eje: la diferencia real es de decenas de metros. 300 m tolera la
# generalizacion de la capa sin llegar a emparejar con una ruta paralela.
DISTANCIA_SNAP_M = 300.0

# La verificacion que hace honesto al relleno: el largo de la traza del IGN
# entre los dos mojones tiene que coincidir con la diferencia de progresivas.
# Si coinciden, la traza y las progresivas hablan de la misma distancia y
# repartir el km a lo largo del arco es MEDIR. Si no coinciden (variante,
# km ficticio, traza de otra ruta), no se rellena.
TOLERANCIA_ARCO_REL = 0.02
TOLERANCIA_ARCO_MIN_KM = 0.5

# Ultimo filtro de cordura: un tramo de 10 km no puede quedar de 2 ni de 40.
TOLERANCIA_LARGO_TRAMO_REL = 0.20


# --------------------------------------------------------------------------
# Descarga
# --------------------------------------------------------------------------


def descargar_capa(capa: str = CAPA_NACIONAL, timeout: float = 300.0) -> dict:
    """Baja la capa entera del WFS del IGN como GeoJSON en EPSG:4326.

    El servicio es publico (no requiere credenciales) y soporta
    `outputFormat=application/json`, verificado en el GetCapabilities. La
    paginacion (WFS 2.0.0, `typeNames`/`count`/`startIndex`/`sortBy`) es
    `core.geoservicios.wfs_getfeature`, compartida con `sigvial`: antes esta
    funcion pedia todo en una sola llamada sin `count`, confiando en que el
    servidor no recortara la respuesta; con el helper se pagina de forma
    explicita y segura si la capa alguna vez supera una pagina.
    """
    with httpx.Client(timeout=timeout, follow_redirects=True) as cliente:
        datos = wfs_getfeature(
            cliente,
            URL_WFS,
            capa,
            version="2.0.0",
            pagina=PAGINA,
            sort_by=CAMPO_ID,
            srsName="EPSG:4326",
        )
    log.info("ign: %d features en %s", len(datos.get("features") or []), capa)
    return datos


def descargar_pasos(timeout: float = 60.0) -> dict:
    """Baja `ign:pasos_de_fronteras_internacionales` (158 features, sin paginar).

    Reusa `descargar_capa`: misma paginación WFS 2.0.0, otra capa. No hace
    falta `sort_by` (menos de una página) pero `descargar_capa` lo sigue
    pidiendo con `CAMPO_ID`, que también existe en esta capa (`gid`).
    """
    return descargar_capa(CAPA_PASOS, timeout=timeout)


# --------------------------------------------------------------------------
# Normalizacion del numero de ruta (logica pura, testeable)
# --------------------------------------------------------------------------


def rutas_de_rtn(rtn: str | None) -> list[str]:
    """`rtn` del IGN -> rutas en nuestra convencion. Puede devolver varias.

    El campo viene de tres formas:
      * numero pelado: `'9'` -> `RN9` (la capa es la red nacional, asi que el
        numero pelado es una ruta nacional).
      * codigo de DNV: `'A008'`, `'1V09'`, `'24CA'` -> se dejan igual, que es
        como los nombra `mojones_km`.
      * concurrencia: `'9-34'`, `'3V09-64'` -> las dos rutas comparten calzada,
        asi que esa geometria es traza de las dos. Se devuelven ambas.

    En todos los casos el string final lo produce `core.geo.normalizar_ruta`
    (no se escribe otro parser aca).
    """
    texto = (rtn or "").strip()
    if not texto:
        return []
    rutas: list[str] = []
    for parte in texto.split("-"):
        parte = parte.strip()
        if not parte:
            continue
        # Un numero pelado en una capa de red nacional es una ruta nacional;
        # se lo decimos a `normalizar_ruta` con el prefijo, en vez de armar el
        # string "RN..." a mano.
        crudo = f"Ruta Nacional {int(parte)}" if parte.isdigit() else parte
        ruta = normalizar_ruta(crudo)
        if ruta and ruta not in rutas:
            rutas.append(ruta)
    return rutas


def _wkt_multilinea(geometria: dict | None) -> str | None:
    """GeoJSON (Multi)LineString -> WKT MULTILINESTRING. None si no sirve."""
    if not geometria:
        return None
    tipo = geometria.get("type")
    coords = geometria.get("coordinates") or []
    if tipo == "LineString":
        lineas = [coords]
    elif tipo == "MultiLineString":
        lineas = list(coords)
    else:
        return None
    partes = [
        "(" + ", ".join(f"{float(p[0])} {float(p[1])}" for p in linea) + ")"
        for linea in lineas
        if len(linea) >= 2
    ]
    return f"MULTILINESTRING({', '.join(partes)})" if partes else None


def filas_de_features(features) -> list[tuple]:
    """Features del IGN -> filas de `traza_ign`. Logica pura, testeable."""
    filas: list[tuple] = []
    for feature in features or []:
        props = feature.get("properties") or {}
        wkt = _wkt_multilinea(feature.get("geometry"))
        if wkt is None:
            continue
        gid = props.get("gid")
        if gid is None:
            continue
        rtn = props.get("rtn")
        for ruta in rutas_de_rtn(rtn):
            filas.append((CAPA_NACIONAL, int(gid), ruta, rtn, props.get("fdc"), wkt))
    return filas


SQL_UPSERT_TRAZA = """
INSERT INTO traza_ign (capa, gid, ruta, rtn_original, fdc, geom, largo_km)
VALUES (%s, %s, %s, %s, %s,
        ST_GeogFromText('SRID=4326;' || %s::text),
        (ST_Length(ST_GeogFromText('SRID=4326;' || %s::text)) / 1000.0)::numeric)
ON CONFLICT (capa, gid, ruta) DO UPDATE SET
    rtn_original = EXCLUDED.rtn_original,
    fdc = EXCLUDED.fdc,
    geom = EXCLUDED.geom,
    largo_km = EXCLUDED.largo_km,
    cargado_en = now()
RETURNING (xmax = 0) AS insertado
"""


def cargar_traza_ign(features=None, forzar: bool = False) -> dict:
    """Baja `ign:vial_nacional` y la guarda en `traza_ign`. Idempotente.

    Como todo lo estatico del proyecto: si la tabla ya tiene filas y no se pide
    `--forzar`, no hace nada. Con `--forzar` es un UPSERT sobre
    `(capa, gid, ruta)`, asi que recargar no duplica.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM traza_ign WHERE capa = %s", (CAPA_NACIONAL,))
            existentes = cur.fetchone()["n"]
            if existentes and not forzar:
                return {"estado": "ya_cargada", "existentes": existentes}

            crudos = features if features is not None else descargar_capa()["features"]
            filas = filas_de_features(crudos)
            insertados = 0
            for capa, gid, ruta, rtn, fdc, wkt in filas:
                cur.execute(SQL_UPSERT_TRAZA, (capa, gid, ruta, rtn, fdc, wkt, wkt))
                if cur.fetchone()["insertado"]:
                    insertados += 1

            cur.execute(
                "SELECT count(*) AS total, count(DISTINCT ruta) AS rutas, "
                "       round(sum(largo_km)) AS largo_km "
                "  FROM traza_ign WHERE capa = %s",
                (CAPA_NACIONAL,),
            )
            resumen = cur.fetchone()
        con.commit()
        return {
            "estado": "ok",
            "features": len(crudos),
            "filas": len(filas),
            "insertados": insertados,
            "actualizados": len(filas) - insertados,
            **resumen,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# --------------------------------------------------------------------------
# Relleno de los huecos de `red_vial`
# --------------------------------------------------------------------------

# Un tramo sin geometria se rellena cortando la traza del IGN entre el mojon
# ANTERIOR y el POSTERIOR al hueco. La fraccion de linea que corresponde a un km
# se reparte linealmente ENTRE ESOS DOS MOJONES (no sobre la traza completa), y
# solo despues de comprobar que el arco entre ellos mide lo que dice la
# diferencia de progresivas.
SQL_RELLENO = """
WITH candidatos AS (
    SELECT r.id, r.ruta, r.km_desde::float8 AS km_desde, r.km_hasta::float8 AS km_hasta
      FROM red_vial r
     WHERE r.origen = 'mojones_km'
       AND (r.geom IS NULL OR r.origen_geom = 'ign:vial_nacional')
),
anclas AS (
    SELECT c.*,
           a.km AS km_a, a.geom AS geom_a,
           b.km AS km_b, b.geom AS geom_b
      FROM candidatos c
      -- mojon real inmediatamente ANTERIOR al hueco
      LEFT JOIN LATERAL (
          SELECT m.km::float8 AS km, m.geom::geometry AS geom
            FROM mojones_km m
           WHERE m.ruta = c.ruta AND m.km <= c.km_desde
           ORDER BY m.km DESC LIMIT 1
      ) a ON true
      -- mojon real inmediatamente POSTERIOR al hueco
      LEFT JOIN LATERAL (
          SELECT m.km::float8 AS km, m.geom::geometry AS geom
            FROM mojones_km m
           WHERE m.ruta = c.ruta AND m.km >= c.km_hasta
           ORDER BY m.km ASC LIMIT 1
      ) b ON true
     WHERE a.km IS NOT NULL AND b.km IS NOT NULL
       AND b.km - a.km > 0
       AND b.km - a.km <= %(brecha_max)s
),
-- La capa del IGN viene fragmentada (la RN3 son 151 features): se pegan los
-- pedazos contiguos de cada ruta y se trabaja sobre cada linea continua.
lineas AS (
    SELECT ruta, (ST_Dump(ST_LineMerge(ST_Union(geom::geometry)))).geom AS linea
      FROM traza_ign
     WHERE capa = 'ign:vial_nacional'
     GROUP BY ruta
),
emparejadas AS (
    SELECT a.*, l.linea,
           ST_LineLocatePoint(l.linea, a.geom_a) AS frac_a,
           ST_LineLocatePoint(l.linea, a.geom_b) AS frac_b
      FROM anclas a
      JOIN lineas l ON l.ruta = a.ruta
     WHERE ST_DWithin(l.linea::geography, a.geom_a::geography, %(snap_m)s)
       AND ST_DWithin(l.linea::geography, a.geom_b::geography, %(snap_m)s)
),
medidas AS (
    SELECT e.*,
           ST_Length(
               ST_LineSubstring(e.linea, least(e.frac_a, e.frac_b),
                                greatest(e.frac_a, e.frac_b))::geography
           ) / 1000.0 AS arco_km
      FROM emparejadas e
     WHERE e.frac_a <> e.frac_b
),
-- LA VERIFICACION: el arco entre los dos mojones tiene que medir lo que dice
-- la diferencia de progresivas. Si no, la traza no es esa ruta o la progresiva
-- tiene un salto, y no se rellena.
validas AS (
    SELECT m.*
      FROM medidas m
     WHERE abs(m.arco_km - (m.km_b - m.km_a))
           <= greatest(%(tol_min)s, %(tol_rel)s * (m.km_b - m.km_a))
),
-- Si varias lineas de la ruta pasan por los dos mojones, gana la que mejor
-- reproduce la distancia oficial.
mejor AS (
    SELECT DISTINCT ON (id) *
      FROM validas
     ORDER BY id, abs(arco_km - (km_b - km_a))
),
cortadas AS (
    SELECT mejor.id, mejor.km_hasta - mejor.km_desde AS largo_nominal,
           ST_LineSubstring(
               mejor.linea,
               least(f_desde, f_hasta), greatest(f_desde, f_hasta)
           ) AS recorte
      FROM mejor,
           LATERAL (
               SELECT frac_a + (frac_b - frac_a) * (km_desde - km_a) / (km_b - km_a) AS f_desde,
                      frac_a + (frac_b - frac_a) * (km_hasta - km_a) / (km_b - km_a) AS f_hasta
           ) f
),
-- Cordura final: un tramo de 10 km no puede quedar de 2 ni de 40.
finales AS (
    SELECT c.id, c.recorte
      FROM cortadas c
     WHERE ST_GeometryType(c.recorte) = 'ST_LineString'
       AND ST_NPoints(c.recorte) >= 2
       AND abs(ST_Length(c.recorte::geography) / 1000.0 - c.largo_nominal)
           <= %(tol_largo)s * c.largo_nominal
)
UPDATE red_vial r
   SET geom = f.recorte::geography,
       origen_geom = 'ign:vial_nacional'
  FROM finales f
 WHERE r.id = f.id
   AND (r.geom IS NULL OR NOT ST_Equals(r.geom::geometry, f.recorte))
RETURNING r.id
"""


def rellenar_geometrias(
    brecha_max_km: float = BRECHA_MAX_KM,
    distancia_snap_m: float = DISTANCIA_SNAP_M,
    dry_run: bool = False,
) -> dict:
    """Completa la `geom` de los tramos nacionales sin geometria. Idempotente.

    Solo toca tramos con `origen = 'mojones_km'` cuya geometria esta en NULL
    (o que ya se habian rellenado desde el IGN, para poder recalcular). Nunca
    pisa una geometria hecha con mojones: esa es mejor, viene de la capa que
    define el tramo.

    Con `dry_run` calcula todo y hace rollback, sin escribir.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT count(*) AS n FROM red_vial "
                " WHERE origen = 'mojones_km' AND geom IS NULL"
            )
            huecos_antes = cur.fetchone()["n"]

            cur.execute(
                SQL_RELLENO,
                {
                    "brecha_max": brecha_max_km,
                    "snap_m": distancia_snap_m,
                    "tol_min": TOLERANCIA_ARCO_MIN_KM,
                    "tol_rel": TOLERANCIA_ARCO_REL,
                    "tol_largo": TOLERANCIA_LARGO_TRAMO_REL,
                },
            )
            actualizados = len(cur.fetchall())

            cur.execute(
                "SELECT count(*) FILTER (WHERE geom IS NULL) AS huecos, "
                "       count(*) FILTER (WHERE origen_geom = 'ign:vial_nacional') AS desde_ign "
                "  FROM red_vial WHERE origen = 'mojones_km'"
            )
            resumen = cur.fetchone()
        if dry_run:
            con.rollback()
        else:
            con.commit()
        return {
            "estado": "ok",
            "dry_run": dry_run,
            "huecos_antes": huecos_antes,
            "actualizados": actualizados,
            "huecos_despues": resumen["huecos"],
            "desde_ign": resumen["desde_ign"],
            "brecha_max_km": brecha_max_km,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
