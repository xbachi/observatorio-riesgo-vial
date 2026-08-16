"""Siembra de `red_vial`: parte la red vial en tramos fijos y comparables.

`red_vial` es la unidad espacial estable del observatorio: cada evento cae en
un tramo y contando eventos por tramo a lo largo del tiempo sale la
probabilidad por segmento. El largo del tramo (10 km por defecto,
`core.geo.LARGO_TRAMO_KM`) y la justificacion estan en
`db/migrations/024_red_vial.sql`.

No es una `source` del pipeline: es dato derivado de dos capas estaticas, se
carga con `uv run cli.py red-vial cargar` y se recarga solo si cambia alguna de
las dos capas. La recarga es un UPSERT sobre `(ruta, km_desde, km_hasta,
origen)`, asi que los `id` de los tramos que ya existian sobreviven y con ellos
el historico que se les haya colgado.

Dos origenes, en este orden de preferencia:

1. `mojones_km` (27.140 puntos, 107 rutas nacionales). Las progresivas son las
   oficiales de DNV, asi que `km_desde`/`km_hasta` son PROGRESIVAS REALES:
   sirven para asociar por km lo que informa una fuente ("corte en el km 692 de
   la RN3"). La geometria la arma `core.geo.geom_por_ruta_km`, que ya sabe unir
   los mojones del rango en un `LINESTRING` (no se reescribe esa logica aca).

2. La capa `Rutas_RA` del portal SINAME, solo para las rutas PROVINCIALES, que
   no tienen mojones. Ahi no hay progresivas: la capa publica la polilinea y
   nada mas. El km de esos tramos es un DESPLAZAMIENTO medido sobre la traza
   desde el inicio de la ruta, no una progresiva oficial, y por eso NO se debe
   usar para matchear el km que informa una fuente (ver `origen`, que empieza
   con `rutas_ra:`). Sirve igual para lo que importa: tener un segmento estable
   al que colgarle frecuencias, que se asocia por geometria.
"""

from __future__ import annotations

import logging
import math
import re

from core.db import obtener_conexion
from core.geo import (
    LARGO_TRAMO_KM,
    cortar_en_tramos,
    geom_por_ruta_km,
    haversine_km,
    normalizar_ruta,
    partir_linea_por_km,
)

log = logging.getLogger(__name__)

URL_CAPA_RUTAS = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/Rutas_RA/FeatureServer/0"
)
WHERE_PROVINCIALES = "tipo='Ruta Provincial'"

# Pedazos sueltos mas cortos que esto no se cargan como tramo. La capa
# provincial viene muy fragmentada (hay features de 11 metros): un "tramo" de
# 11 m no es una unidad util para acumular frecuencias, es ruido de la capa.
# Solo se descartan los fragmentos que quedan sueltos DESPUES de pegar los
# pedazos contiguos (`linemerge`), no ruta real.
LARGO_MIN_LINEA_KM = 1.0

# `fdc` de la capa Rutas_RA -> provincia, solo cuando el organismo que publica
# la traza identifica una provincia sin ambiguedad. `OpenStreetMap` y `AVP`
# cubren varias provincias: ahi la provincia queda en NULL antes que inventarla.
PROVINCIA_POR_FDC = {
    "IDECOR": "Córdoba",
    "IDESF": "Santa Fe",
    "IDESA": "Salta",
    "IDEJ": "Jujuy",
    "IDEF": "Formosa",
    "IDELaRioja": "La Rioja",
    "IDE-TDF": "Tierra del Fuego",
    "Infraestructura de Datos Espaciales CABA (IDECABA)": "CABA",
    "DVP Neuquén": "Neuquén",
    "DVP Chaco": "Chaco",
}

SQL_UPSERT = """
INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, jurisdiccion, provincia,
                      km_oficial, origen)
VALUES (%s, %s, %s,
        CASE WHEN %s::text IS NULL THEN NULL
             ELSE ST_GeogFromText('SRID=4326;' || %s::text) END,
        %s, %s, %s, %s)
ON CONFLICT (ruta, km_desde, km_hasta, origen) DO UPDATE SET
    geom = EXCLUDED.geom,
    jurisdiccion = EXCLUDED.jurisdiccion,
    provincia = EXCLUDED.provincia,
    km_oficial = EXCLUDED.km_oficial,
    cargado_en = now()
RETURNING (xmax = 0) AS insertado
"""


# --------------------------------------------------------------------------
# Red nacional, desde `mojones_km`
# --------------------------------------------------------------------------


def tramos_nacionales(cur, largo_km: float = LARGO_TRAMO_KM) -> list[tuple]:
    """Un tramo por cada `largo_km` de cada ruta con mojones.

    La geometria sale de `geom_por_ruta_km`, que devuelve `LINESTRING` cuando
    hay 2 o mas mojones en el rango. Si hay menos (hueco de la capa) el tramo se
    carga igual con `geom` en NULL: el tramo existe aunque no sepamos dibujarlo.
    Los mojones del borde entran en los dos tramos vecinos, asi que las trazas
    quedan pegadas y sin huecos.
    """
    cur.execute(
        """
        SELECT ruta,
               min(km)::float8 AS km_min,
               max(km)::float8 AS km_max
          FROM mojones_km
         GROUP BY ruta
         ORDER BY ruta
        """
    )
    rutas = cur.fetchall()
    filas: list[tuple] = []
    for fila in rutas:
        ruta = fila["ruta"]
        for desde, hasta in cortar_en_tramos(fila["km_min"], fila["km_max"], largo_km):
            wkt = geom_por_ruta_km(cur, ruta, desde, hasta)
            if wkt is not None and not wkt.startswith("LINESTRING"):
                # `geom_por_ruta_km` cae a POINT cuando no hay 2 mojones: un
                # punto no es la traza de un tramo, se descarta la geometria.
                wkt = None
            # km_oficial=True: las progresivas de los mojones son las de DNV.
            filas.append(
                (ruta, desde, hasta, wkt, wkt, "nacional", None, True, "mojones_km")
            )
    log.info("red_vial: %d tramos nacionales de %d rutas", len(filas), len(rutas))
    return filas


# --------------------------------------------------------------------------
# Red provincial, desde la capa Rutas_RA
# --------------------------------------------------------------------------


def ruta_provincial(nrotext, nro) -> str | None:
    """`'2'` -> `'RP2'`; `'E57'` -> `'RPE57'`. None si la capa no trae numero.

    Muchas provincias nombran sus rutas con letra (E57 en Cordoba, 26s en Santa
    Fe): no hay equivalente en la convencion RN/RP, se prefija `RP` y se
    normaliza a mayusculas sin puntuacion.
    """
    texto = (nrotext or "").strip()
    if not texto and isinstance(nro, (int, float)) and nro:
        texto = str(int(nro))
    if not texto:
        return None
    if texto.isdigit():
        return normalizar_ruta(f"Ruta Provincial {int(texto)}")
    limpio = re.sub(r"[^0-9A-Za-z]+", "", texto).upper()
    return f"RP{limpio}" if limpio else None


def _lineas_de_feature(geometria: dict | None) -> list[list[tuple[float, float]]]:
    if not geometria:
        return []
    tipo = geometria.get("type")
    coords = geometria.get("coordinates") or []
    if tipo == "LineString":
        crudas = [coords]
    elif tipo == "MultiLineString":
        crudas = list(coords)
    else:
        return []
    return [
        [(float(p[0]), float(p[1])) for p in linea] for linea in crudas if len(linea) >= 2
    ]


def _orientar(linea: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Deja la linea arrancando siempre por su extremo menor (lon, lat).

    La capa no garantiza el sentido de digitalizacion. Fijarlo hace que el eje
    de kilometros derivado sea el mismo en cada recarga.
    """
    return linea if linea[0] <= linea[-1] else list(reversed(linea))


def _largo_km(linea: list[tuple[float, float]]) -> float:
    return sum(
        haversine_km(a[1], a[0], b[1], b[0]) for a, b in zip(linea, linea[1:])
    )


def _lineas_continuas(lineas: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Pega los pedazos contiguos y devuelve las lineas resultantes ordenadas."""
    from shapely.geometry import LineString, MultiLineString
    from shapely.ops import linemerge

    if not lineas:
        return []
    if len(lineas) == 1:
        unidas = [lineas[0]]
    else:
        fusionada = linemerge(MultiLineString([LineString(l) for l in lineas]))
        if isinstance(fusionada, LineString):
            unidas = [list(fusionada.coords)]
        else:
            unidas = [list(g.coords) for g in fusionada.geoms]
    orientadas = [_orientar([(float(x), float(y)) for x, y, *_ in l]) for l in unidas]
    return sorted(orientadas, key=lambda l: (l[0], l[-1], len(l)))


def tramos_provinciales(
    features,
    rutas_excluidas: set[str] | None = None,
    largo_km: float = LARGO_TRAMO_KM,
) -> list[tuple]:
    """Tramos de la red provincial a partir de los features de `Rutas_RA`.

    Logica pura (no toca la base) para poder testearla. Agrupa por
    (ruta, organismo que publica la traza), pega los pedazos contiguos y corta
    cada linea continua cada `largo_km` sobre la traza. El eje de kilometros
    avanza de una linea a la siguiente y arranca cada linea en un multiplo del
    largo, de modo que todos los bordes caen en la misma grilla y dos pedazos
    distintos nunca se pelean el mismo tramo.
    """
    excluidas = rutas_excluidas or set()
    grupos: dict[tuple[str, str], list[list[tuple[float, float]]]] = {}
    for feature in features or []:
        props = feature.get("properties") or {}
        ruta = ruta_provincial(props.get("nrotext"), props.get("nro"))
        if not ruta or ruta in excluidas:
            continue
        fdc = (props.get("fdc") or "?").strip()
        grupos.setdefault((ruta, fdc), []).extend(_lineas_de_feature(feature.get("geometry")))

    filas: list[tuple] = []
    for (ruta, fdc), lineas in sorted(grupos.items()):
        provincia = PROVINCIA_POR_FDC.get(fdc)
        origen = f"rutas_ra:{fdc}"
        km_acumulado = 0.0
        for linea in _lineas_continuas(lineas):
            largo = _largo_km(linea)
            if largo < LARGO_MIN_LINEA_KM:
                continue
            km_inicial = math.ceil(km_acumulado / largo_km - 1e-9) * largo_km
            for desde, hasta, puntos in partir_linea_por_km(linea, largo_km, km_inicial):
                wkt = "LINESTRING(" + ", ".join(f"{x} {y}" for x, y in puntos) + ")"
                filas.append(
                    (
                        ruta,
                        round(desde, 6),
                        round(hasta, 6),
                        wkt,
                        wkt,
                        "provincial",
                        provincia,
                        # El km es un desplazamiento sobre la traza, no una
                        # progresiva oficial: no se puede comparar con el km
                        # que informa una fuente (ver la migracion 024).
                        False,
                        origen,
                    )
                )
            km_acumulado = km_inicial + largo
    log.info("red_vial: %d tramos provinciales de %d rutas", len(filas), len(grupos))
    return filas


def descargar_provinciales(cliente=None) -> list[dict]:
    """Baja los tramos provinciales de la capa `Rutas_RA` (autenticada)."""
    from ..siname.cliente import ClienteSiname, consultar_geojson

    propio = cliente is None
    cli = cliente or ClienteSiname()
    try:
        coleccion = consultar_geojson(cli, URL_CAPA_RUTAS, where=WHERE_PROVINCIALES)
    finally:
        if propio:
            cli.cerrar()
    features = coleccion.get("features") or []
    log.info("red_vial: %d features provinciales en Rutas_RA", len(features))
    return features


# --------------------------------------------------------------------------
# Carga
# --------------------------------------------------------------------------


def cargar_red_vial(
    forzar: bool = False,
    largo_km: float = LARGO_TRAMO_KM,
    incluir_provinciales: bool = True,
    features_provinciales=None,
) -> dict:
    """Arma `red_vial` desde `mojones_km` y `Rutas_RA`. Idempotente.

    Si la tabla ya tiene filas y `forzar` es False, no hace nada (igual que
    `mojones cargar`). Con `forzar` vuelve a calcular todo y hace UPSERT: los
    tramos que ya existian conservan su `id`.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM red_vial")
            existentes = cur.fetchone()["n"]
            if existentes and not forzar:
                return {"estado": "ya_cargada", "existentes": existentes}

            cur.execute("SELECT count(*) AS n FROM mojones_km")
            if not cur.fetchone()["n"]:
                raise RuntimeError(
                    "mojones_km esta vacia: corre antes `cli.py mojones cargar`."
                )

            distinto = 0
            if existentes:
                cur.execute(
                    "SELECT count(*) AS n FROM red_vial "
                    " WHERE origen = 'mojones_km' AND (km_hasta - km_desde) <> %s",
                    (largo_km,),
                )
                distinto = cur.fetchone()["n"]
                if distinto:
                    log.warning(
                        "red_vial: %d tramos cargados con otro largo. Cambiar el largo "
                        "del tramo PIERDE el historico acumulado: borralos a mano si es "
                        "lo que queres.",
                        distinto,
                    )

            filas = tramos_nacionales(cur, largo_km)
            nacionales = len(filas)

            provinciales = 0
            if incluir_provinciales:
                features = (
                    features_provinciales
                    if features_provinciales is not None
                    else descargar_provinciales()
                )
                cur.execute("SELECT DISTINCT ruta FROM mojones_km")
                con_mojones = {f["ruta"] for f in cur.fetchall()}
                nuevas = tramos_provinciales(features, con_mojones, largo_km)
                provinciales = len(nuevas)
                filas.extend(nuevas)

            insertados = 0
            for fila in filas:
                cur.execute(SQL_UPSERT, fila)
                if cur.fetchone()["insertado"]:
                    insertados += 1

            cur.execute(
                "SELECT count(*) AS total, count(geom) AS con_geom, "
                "       count(DISTINCT ruta) AS rutas FROM red_vial"
            )
            resumen = cur.fetchone()
        con.commit()
        return {
            "estado": "ok",
            "largo_km": largo_km,
            "nacionales": nacionales,
            "provinciales": provinciales,
            "insertados": insertados,
            "actualizados": len(filas) - insertados,
            "tramos_otro_largo": distinto,
            **resumen,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
