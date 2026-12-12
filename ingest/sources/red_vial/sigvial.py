"""Anclas progresiva <-> coordenada del GeoServer PROPIO de Vialidad Nacional.

Se lee el WFS 2.0 de la DNV. Cada edición tiene su propio catálogo y esquema.
La versión de 2025 se verificó contra GetCapabilities y los campos de cada capa.
Ver SIGVIAL.md y la migración 062 para la validación del catálogo anterior.

Es dato ESTATICO (una alcantarilla no se mueve): no es una `source` del pipeline
ni tiene corrida periodica. Se carga con

    cd ingest && uv run python -m sources.red_vial.sigvial cargar

Que se cargan y que no esta decidido con numeros en la migracion 062: entran las
capas cuyo error medido contra los postes es de decenas de metros (p99 <= 240 m,
0 % por encima de 2 km) y quedan afuera las tres mas densas (señales,
intersecciones, cruces de FFCC), que tienen ~6 % de anclas con mas de 2 km de
error y solo aportarian 8 tramos de 511.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass

import httpx

from core import http as http_pol
from core.db import obtener_conexion
from core.geoservicios import wfs_getfeature

# El campo `cod_ruta` de DNV es el MISMO codigo con ceros a la izquierda que ya
# parsea la capa de SINAME ('0003' -> 'RN3'). Se reusa ese parser a proposito:
# escribir otro seria abrir la puerta a que las dos capas normalicen distinto y
# dejen de cruzarse.
from ..siname.mojones import _coordenada_valida, normalizar_cod_ruta

log = logging.getLogger(__name__)

URL_WFS = "https://sigvial.vialidad.gob.ar/geoserver/dnv/ows"

# GeoServer devuelve 400 ("Cannot do natural order without a primary key") al
# pedir la segunda pagina de una capa sin PK, asi que el orden es obligatorio y
# va por capa.
PAGINA = 10_000

# Reintentos, backoff y timeout salen de `config/politicas_http.yaml` (clave
# `sigvial`), aplicados por `core.http.cliente`.


@dataclass(frozen=True)
class Capa:
    """Una capa del GeoServer y como leerle el ancla.

    El nombre del campo de progresiva CAMBIA por capa (`progresiva`,
    `progresiva_i`, `Prog_inicial`, y con mayusculas distintas), igual que el
    del codigo de ruta (`cod_ruta` o `RTN`) y el del id: por eso el catalogo es
    explicito y no se adivina nada.
    """

    nombre: str  # como queda en anclas_km.capa
    tipo: str  # typeName del WFS
    campo_km: str
    campo_ruta: str
    campo_id: str
    categoria: str  # 'oficial' | 'estructura'
    usable: bool = True
    motivo: str = ""


# Orden de carga = orden de confianza. `usable=False` se documenta pero no se
# baja: el motivo esta medido en la migracion 062.
CATALOGO: tuple[Capa, ...] = (
    Capa("postes", "dnv:Postes_Kilometricos_2025", "progresiva", "cod_ruta", "id_mojon", "oficial"),
    Capa("drenajes", "dnv:Drenajes_Transversales_2025", "progresiva_i", "cod_ruta", "id_estructura", "estructura"),
    # La capa de puentes publica CADA puente exactamente dos veces: 10.800
    # features para 5.400 `id_estructura`, y los 5.400 pares son identicos
    # (misma coordenada al metro y misma progresiva, verificado sobre los 5.400).
    # La clave `(capa, id_externo)` los colapsa sola y de forma determinista.
    Capa("puentes", "dnv:Puentes_2025", "Prog_inicial", "RTN", "id_estructura", "estructura"),
    # La DNV retiró Conteos_vehiculares_2024. Las filas históricas se conservan.
    # TMDA_2025_DNV es una colección de líneas y no sirve como ancla puntual.
    Capa("tuneles", "dnv:Tuneles_2025", "Prog_inicial", "RTN", "id_tunel", "estructura"),
    Capa(
        "senales", "dnv:Señales_2025", "progresiva", "cod_ruta", "id_senal", "estructura",
        usable=False,
        motivo="5,70 % de las anclas a mas de 2 km del poste que las encierra "
               "(la progresiva de una señal suele ser la del hecho que anuncia)",
    ),
    Capa(
        "intersecciones", "dnv:Intersecciones_2025", "progresiva", "cod_ruta", "id_interseccion", "estructura",
        usable=False, motivo="7,47 % de las anclas a mas de 2 km",
    ),
    Capa(
        "cruces_ffcc", "dnv:Cruces_FFCC_a_nivel_2025", "progresiva", "cod_ruta", "id_cruce", "estructura",
        usable=False, motivo="6,34 % de las anclas a mas de 2 km",
    ),
)

CAPAS_USABLES = tuple(c for c in CATALOGO if c.usable)


def capa_por_nombre(nombre: str) -> Capa:
    """El registro del catalogo para `nombre` (p.ej. `'puentes'`).

    `KeyError` si no existe: preferible a devolver `None` y que el llamador se
    olvide de chequearlo.
    """
    for capa in CATALOGO:
        if capa.nombre == nombre:
            return capa
    raise KeyError(f"sigvial: no hay capa {nombre!r} en el catalogo")


# --------------------------------------------------------------------------
# Descarga
# --------------------------------------------------------------------------


def descargar_capa(capa: Capa, http: httpx.Client | None = None, pagina: int = PAGINA) -> list[dict]:
    """Baja una capa entera paginando con `startIndex` / `count`.

    La paginacion (WFS 2.0.0, `typeNames`/`count`/`startIndex`/`sortBy`) es
    `core.geoservicios.wfs_getfeature`, compartida con otras capas WFS. El
    `sortBy` sigue siendo obligatorio: sin orden explicito GeoServer falla al
    paginar las capas sin clave primaria.
    """
    propio = http is None
    cliente = http or http_pol.cliente("sigvial")
    try:
        try:
            coleccion = wfs_getfeature(
                cliente,
                URL_WFS,
                capa.tipo,
                version="2.0.0",
                pagina=pagina,
                sort_by=capa.campo_id,
                exigir_completa=True,
            )
        except Exception as error:  # noqa: BLE001 - se relanza con contexto
            raise RuntimeError(f"sigvial: fallo bajando {capa.tipo}: {error}") from error
        features = list(coleccion.get("features") or [])
        log.info("sigvial %s: %d acumulados", capa.nombre, len(features))
    finally:
        if propio:
            cliente.close()
    return features


# --------------------------------------------------------------------------
# Normalizacion (logica pura, testeable sin red ni base)
# --------------------------------------------------------------------------


def ancla_de_feature(feature: dict, capa: Capa) -> tuple | None:
    """`(ruta, km, lon, lat, capa, categoria, id_externo)`, o None si no sirve.

    Se descarta lo que no se puede ubicar sin inventar: sin codigo de ruta, sin
    progresiva, sin punto, o con coordenadas fuera de Argentina.

    LA TERCERA COORDENADA SE DESCARTA. Las capas de DNV vienen en 3D y traen la
    altura en metros (`[-58.363212, -34.624769, 7.4195]`). `anclas_km.geom` es
    `geography(POINT, 4326)` igual que `mojones_km`, asi que la Z no entra: si
    entrara, la misma red quedaria mitad 2D y mitad 3D y las distancias dejarian
    de ser comparables. Queda dicho que el dato EXISTE y que re-bajarlo es
    gratis: hoy no tenemos altimetria por ninguna otra via.
    """
    props = feature.get("properties") or {}
    geometria = feature.get("geometry") or {}
    if geometria.get("type") != "Point":
        return None
    coords = geometria.get("coordinates") or []
    if len(coords) < 2:
        return None
    ruta = normalizar_cod_ruta(props.get(capa.campo_ruta))
    km = props.get(capa.campo_km)
    if not ruta or not isinstance(km, (int, float)) or isinstance(km, bool):
        return None
    lon, lat = coords[0], coords[1]  # la Z, si viene, se ignora aca
    if not _coordenada_valida(lat, lon):
        return None
    id_crudo = props.get(capa.campo_id)
    if id_crudo is None:
        return None
    return (ruta, float(km), float(lon), float(lat), capa.nombre, capa.categoria, str(id_crudo))


def anclas_de_features(features, capa: Capa) -> list[tuple]:
    """Anclas validas de una lista de features. Logica pura."""
    return [a for a in (ancla_de_feature(f, capa) for f in features or []) if a is not None]


def anclas_puentes(http: httpx.Client | None = None) -> list[tuple]:
    """Anclas de `dnv:Puentes_2025`: baja la capa y la normaliza.

    Wrapper de una linea sobre `descargar_capa` + `anclas_de_features` para la
    capa `'puentes'` del catalogo. Existe para que quien solo necesita
    geolocalizar puentes (`sources/vialidad_nacional/puentes.py`, el join de
    `puentes_limitados` contra el WFS) no tenga que reimplementar la misma
    normalizacion que ya usa `cargar_anclas` — dos formas de leer la misma capa
    divergirian tarde o temprano.
    """
    capa = capa_por_nombre("puentes")
    return anclas_de_features(descargar_capa(capa, http=http), capa)


# --------------------------------------------------------------------------
# Carga
# --------------------------------------------------------------------------

SQL_UPSERT = """
INSERT INTO anclas_km (ruta, km, geom, capa, categoria, id_externo, edicion)
VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s, %s, %s)
ON CONFLICT (capa, id_externo) DO UPDATE SET
    ruta = EXCLUDED.ruta,
    km = EXCLUDED.km,
    geom = EXCLUDED.geom,
    categoria = EXCLUDED.categoria,
    edicion = EXCLUDED.edicion,
    cargado_en = now()
"""


def cargar_anclas(capas=CAPAS_USABLES, features_por_capa: dict | None = None) -> dict:
    """Descarga las capas usables y las mete en `anclas_km`. Idempotente.

    La clave natural es `(capa, id_externo)`, asi que correrlo dos veces no
    duplica nada ni cambia ningun `id`. `features_por_capa` es para los tests:
    permite cargar sin salir a la red.
    """
    resumen: dict[str, dict] = {}
    con = obtener_conexion()
    try:
        for capa in capas:
            crudos = (
                features_por_capa.get(capa.nombre, [])
                if features_por_capa is not None
                else descargar_capa(capa)
            )
            anclas = anclas_de_features(crudos, capa)
            if features_por_capa is None and not anclas:
                raise RuntimeError(f"{capa.tipo} no devolvió anclas válidas. Revisá la edición y sus campos.")
            with con.cursor() as cur:
                cur.executemany(SQL_UPSERT, [(*fila, capa.tipo) for fila in anclas])
                cur.execute("SELECT count(*) AS n FROM anclas_km WHERE capa = %s", (capa.nombre,))
                total = cur.fetchone()["n"]
            resumen[capa.nombre] = {
                "bajadas": len(crudos),
                "validas": len(anclas),
                "descartadas": len(crudos) - len(anclas),
                "en_tabla": total,
                "categoria": capa.categoria,
            }
            log.info("sigvial %s: %s", capa.nombre, resumen[capa.nombre])
        with con.cursor() as cur:
            cur.execute(
                "SELECT count(*) AS anclas, count(DISTINCT ruta) AS rutas FROM anclas_km"
            )
            total = cur.fetchone()
        con.commit()
        return {"estado": "ok", "por_capa": resumen, **total}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _main(argv=None) -> int:
    """`uv run python -m sources.red_vial.sigvial cargar`.

    No se agrega a `cli.py` a proposito: es dato estatico y de carga unica.
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="sources.red_vial.sigvial")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("cargar", help="baja las capas de anclas de DNV y llena anclas_km")
    sub.add_parser("capas", help="lista el catalogo y cuales se usan")
    args = parser.parse_args(argv)

    if args.cmd == "capas":
        for capa in CATALOGO:
            estado = "usable" if capa.usable else f"DESCARTADA ({capa.motivo})"
            print(f"{capa.nombre:15s} {capa.tipo:38s} km={capa.campo_km:13s} {capa.categoria:10s} {estado}")
        return 0

    resultado = cargar_anclas()
    for nombre, datos in resultado["por_capa"].items():
        print(
            f"{nombre:15s} bajadas={datos['bajadas']:6d} validas={datos['validas']:6d} "
            f"descartadas={datos['descartadas']:5d} en_tabla={datos['en_tabla']:6d}"
        )
    print(f"anclas_km: {resultado['anclas']} anclas, {resultado['rutas']} rutas")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
