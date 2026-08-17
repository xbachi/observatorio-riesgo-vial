"""El OTRO hueco: eventos que TIENEN ubicación y tampoco llegan a un tramo.

`test_cobertura_eventos.py` cubre a los que no tenían dónde caer (ni `geom` ni
`km_desde`). Pero la resta no cerraba: sobre los eventos que alimentan el motor,
los que no llegan a ningún tramo son bastantes más que ésos. La diferencia son
eventos que **sí traen el dato** —geometría, o ruta más kilómetro— y para los
que el puente hacia `red_vial` igual falla.

EL TEST QUE JUSTIFICA EL ARCHIVO es `test_la_resta_cierra`: matcheados + sin
ubicación + con ubicación y sin tramo == eventos que alimentan el motor. Mientras
esa identidad se cumple, no puede haber un cuarto grupo cayéndose en silencio,
que es exactamente lo que pasó hasta ahora (se contó una mitad del hueco y se
creyó que era todo). Los demás tests son uno por causa: cada uno exige que un
evento con esa característica caiga en ESE contador y no entre los matcheados.

La causa importa tanto como el conteo. `geom_lejos`, `ruta_desconocida` y
`ruta_sin_km_oficial` se arreglan en tres lugares distintos —el radio del motor,
el scraper que publica el nombre de ruta, la carga de la red— y un solo número
"no matchea" borra justo la información que decide qué hacer.

Y como en el archivo hermano: acá se MIDE, no se arregla. Si alguna vez alguien
hace bajar estos contadores agrandando el radio, normalizando nombres de ruta o
imputando geometría, va a parecer una mejora y no lo es: cambia qué eventos
entran a la inferencia, y eso se decide explícitamente (`CLAUDE.md`: **nunca
inferir km**).

Necesitan Postgres: usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

import re

import pytest

from core.db import RAIZ_REPO
from core.probabilidad import (
    CAUSA_GEOM_LEJOS,
    CAUSA_KM_FUERA_DE_RANGO,
    CAUSA_KM_SIN_RUTA,
    CAUSA_RUTA_DESCONOCIDA,
    CAUSA_RUTA_SIN_KM_OFICIAL,
    CAUSA_SIN_CONTINUIDAD_VIAL,
    CAUSAS_SIN_TRAMO,
    TOPE_DISTANCIA_DIAGNOSTICO_M,
    cargar_reglas,
    contar_por_causa,
    eventos_con_ubicacion_sin_tramo,
    eventos_sin_ubicacion_utilizable,
    matchear_eventos_tramos,
)


@pytest.fixture()
def cfg():
    return cargar_reglas()


# ---------------------------------------------------------------- utilidades


def _insertar(cur, sql: str, params: tuple) -> int:
    cur.execute(sql + " RETURNING id", params)
    return cur.fetchone()["id"]


def _ruta_sin_km_oficial(cur) -> str:
    """Una ruta que `red_vial` conoce y en la que NINGÚN tramo tiene km oficial."""
    cur.execute(
        """
        SELECT ruta FROM red_vial
         WHERE ruta IS NOT NULL
         GROUP BY ruta
        HAVING count(*) FILTER (WHERE km_oficial) = 0
         ORDER BY count(*) DESC
         LIMIT 1
        """
    )
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("`red_vial` sin rutas que carezcan por completo de km oficial")
    return fila["ruta"]


def _ruta_con_km_oficial(cur) -> dict:
    """Una ruta con km oficial, y hasta dónde llega su progresiva."""
    cur.execute(
        """
        SELECT ruta, max(km_hasta) AS km_max FROM red_vial
         WHERE ruta IS NOT NULL AND km_oficial
         GROUP BY ruta
         ORDER BY count(*) DESC
         LIMIT 1
        """
    )
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("`red_vial` sin rutas con km oficial")
    return fila


def _causa_de(filas: list[dict], event_id: int) -> str:
    fila = next((f for f in filas if f["id"] == event_id), None)
    assert fila is not None, f"el evento {event_id} no aparece en el hueco"
    return fila["causa"]


def _matcheados(indice) -> set[int]:
    return {ev for pares in indice.values() for ev, _ in pares}


# ------------------------------------------------- el test que sostiene todo


def test_la_resta_cierra(cursor, cfg):
    """matcheados + sin ubicación + con ubicación y sin tramo == los que alimentan.

    La identidad es la garantía de que no queda un cuarto grupo invisible. Fue
    precisamente al no cerrar que apareció este hueco: se estaba midiendo la
    mitad y se leía como el total.
    """
    _, metricas = matchear_eventos_tramos(cursor, cfg)
    suma = (
        metricas["eventos_matcheados"]
        + metricas["eventos_sin_ubicacion"]
        + metricas["eventos_con_ubicacion_sin_tramo"]
    )
    assert suma == metricas["eventos_activos"]


def test_la_resta_sigue_cerrando_con_un_evento_de_cada_causa(cursor, cfg):
    """Los grupos son disjuntos: un evento cae en uno y sólo en uno."""
    ruta_sin_km = _ruta_sin_km_oficial(cursor)
    con_km = _ruta_con_km_oficial(cursor)
    nuevos = {
        _insertar(
            cursor,
            "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
            "('corte_total', 'activo', 'lejos de todo', "
            "ST_SetSRID(ST_MakePoint(-30, -40), 4326)::geography)",
            (),
        ),
        _insertar(
            cursor,
            "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
            "('corte_total', %s, 10, 'activo', 'ruta provincial sin km oficial')",
            (ruta_sin_km,),
        ),
        _insertar(
            cursor,
            "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
            "('corte_total', 'RUTA-QUE-NO-EXISTE', 10, 'activo', 'nombre desconocido')",
            (),
        ),
        _insertar(
            cursor,
            "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
            "('corte_total', %s, %s, 'activo', 'km más allá del final')",
            (con_km["ruta"], float(con_km["km_max"]) + 5000),
        ),
        _insertar(
            cursor,
            "INSERT INTO events (tipo, km_desde, estado, resumen) VALUES "
            "('corte_total', 10, 'activo', 'km sin ruta')",
            (),
        ),
    }

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    huecos = {d["id"] for d in metricas["detalle_con_ubicacion_sin_tramo"]}
    sin_ubicacion = {d["id"] for d in metricas["detalle_sin_ubicacion"]}

    # (a) los cinco están en ESTE hueco...
    assert nuevos <= huecos
    # (b) ...y en ninguno de los otros dos grupos.
    assert not (nuevos & _matcheados(indice))
    assert not (nuevos & sin_ubicacion)
    # (c) la identidad sigue cerrando: cinco eventos, cinco lugares.
    assert (
        metricas["eventos_matcheados"]
        + metricas["eventos_sin_ubicacion"]
        + metricas["eventos_con_ubicacion_sin_tramo"]
        == metricas["eventos_activos"]
    )


# --------------------------------------------- un golden test por cada causa


def _catalogar_paso(cur, localidad: str, continuidad: str) -> None:
    """Da de alta una fila mínima de `paso_continuidad_vial` (migración 077)."""
    cur.execute(
        "INSERT INTO paso_continuidad_vial (localidad, paso, nombre, continuidad, motivo) "
        "VALUES (%s, %s, %s, %s, 'fixture de test')",
        (localidad, localidad.replace(" ", "_"), localidad.title(), continuidad),
    )


def _punto_entre(cur, dist_min: float, dist_max: float) -> dict:
    """Un punto REAL cuya distancia al tramo más cercano cae en (dist_min, dist_max].

    Mismo criterio que `test_geom_apenas_afuera_del_radio_trae_la_distancia`: se
    prueban puntos reales proyectados desde tramos existentes, nunca
    coordenadas hardcodeadas, para no caer sobre otra ruta en una red de
    20.345 tramos.
    """
    cur.execute(
        """
        WITH tramos AS (
            SELECT geom FROM red_vial WHERE geom IS NOT NULL ORDER BY id LIMIT 15
        ), candidatos AS (
            SELECT ST_Project(ST_Centroid(t.geom::geometry)::geography, dist, radians(rumbo)) AS punto
              FROM tramos t, unnest(%(distancias)s::float8[]) AS dist,
                   generate_series(0, 300, 60) AS rumbo
        ), medidos AS (
            SELECT c.punto,
                   (SELECT min(ST_Distance(c.punto, r.geom)) FROM red_vial r
                     WHERE r.geom IS NOT NULL AND ST_DWithin(c.punto, r.geom, %(tope)s)) AS d
              FROM candidatos c
        )
        SELECT punto, d FROM medidos
         WHERE d IS NOT NULL AND d > %(dist_min)s AND d <= %(dist_max)s
         LIMIT 1
        """,
        {
            "distancias": [dist_min + (dist_max - dist_min) * f for f in (0.25, 0.5, 0.75)],
            "tope": TOPE_DISTANCIA_DIAGNOSTICO_M,
            "dist_min": dist_min,
            "dist_max": dist_max,
        },
    )
    fila = cur.fetchone()
    if fila is None:
        pytest.skip(f"no se encontró un punto entre {dist_min} y {dist_max} m")
    return fila


def test_causa_sin_continuidad_vial(cursor, cfg):
    """Paso fluvial catalogado: causa `sin_continuidad_vial`, NO `geom_lejos`.

    La abstención es DECISIÓN, no imposibilidad: el punto elegido está a una
    distancia intermedia (más que el radio estricto, no más que el de
    frontera) donde un paso TERRESTRE sí recuperaría el match — la distancia
    se sigue midiendo justamente para mostrar eso.
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_geom_m", 2000))
    frontera = int(m.get("radio_frontera_m", radio))
    punto = _punto_entre(cursor, radio, frontera)

    localidad = "puerto test causa fluvial 3d9a"
    _catalogar_paso(cursor, localidad, "fluvial")
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'cruce fluvial catalogado', "
        "'  Puerto Test Causa Fluvial 3D9A  ', %s)",
        (punto["punto"],),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    assert evento not in _matcheados(indice)
    assert _causa_de(filas, evento) == CAUSA_SIN_CONTINUIDAD_VIAL
    fila = next(f for f in filas if f["id"] == evento)
    assert fila["distancia_m"] is not None
    assert radio < fila["distancia_m"] <= frontera
    assert metricas["sin_tramo_por_causa"][CAUSA_SIN_CONTINUIDAD_VIAL] >= 1


def test_causa_geom_lejos(cursor, cfg):
    """Geometría a más del radio: se cuenta como `geom_lejos`, no como "sin ubicación".

    El punto está en el Atlántico Sur, a más de `TOPE_DISTANCIA_DIAGNOSTICO_M`
    de cualquier tramo, así que `distancia_m` viene en NULL. Ese NULL significa
    **más lejos que el tope de medición**, no "no se pudo medir": el tope existe
    para acotar el costo de `ST_Distance` sobre `geography`.
    """
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'activo', 'punto en el mar', "
        "ST_SetSRID(ST_MakePoint(-30, -40), 4326)::geography)",
        (),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    # Se reusa el match ya calculado: repetirlo cuesta ~10 s de join espacial y
    # `test_ids_matcheados_es_una_optimizacion_no_una_variante` ya garantiza que
    # el atajo da el mismo resultado.
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    assert _causa_de(filas, evento) == CAUSA_GEOM_LEJOS
    assert evento not in _matcheados(indice)
    fila = next(f for f in filas if f["id"] == evento)
    assert fila["tiene_geom"] is True
    assert fila["distancia_m"] is None  # más lejos que el tope, no "sin dato"
    assert metricas["sin_tramo_por_causa"][CAUSA_GEOM_LEJOS] >= 1


def test_geom_apenas_afuera_del_radio_trae_la_distancia(cursor, cfg):
    """La distancia es lo que separa "el radio no alcanzó" de "no hay ruta ahí".

    Sin ella `geom_lejos` es un cajón donde conviven un puerto fluvial a 2,4 km
    —donde la ruta existe y el radio no llegó— con el centroide de una zona
    cordillerana a 47 km, que es un hueco de la RED. Son dos problemas distintos
    y la tarjeta tiene que poder distinguirlos.
    """
    radio = int(cfg.get("matching", {}).get("radio_geom_m", 2000))
    # Se busca un punto REAL cuya distancia caiga entre el radio y el tope, en vez
    # de hardcodear coordenadas: en una red de 20.345 tramos cualquier offset fijo
    # puede caer sobre otra ruta y el test mentiría.
    cursor.execute(
        """
        WITH candidatos AS (
          SELECT ST_Project(ST_Centroid(r.geom::geometry)::geography,
                            %s, radians(rumbo)) AS punto
            FROM (SELECT geom FROM red_vial
                   WHERE geom IS NOT NULL ORDER BY id LIMIT 40) r,
                 generate_series(0, 330, 30) AS rumbo
        )
        SELECT c.punto,
               (SELECT min(ST_Distance(c.punto, r.geom)) FROM red_vial r
                 WHERE r.geom IS NOT NULL
                   AND ST_DWithin(c.punto, r.geom, %s)) AS d
          FROM candidatos c
         ORDER BY d DESC NULLS LAST
         LIMIT 1
        """,
        (radio * 3, TOPE_DISTANCIA_DIAGNOSTICO_M),
    )
    elegido = cursor.fetchone()
    if elegido is None or elegido["d"] is None or elegido["d"] <= radio:
        pytest.skip("no se encontró un punto entre el radio y el tope de medición")

    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'activo', 'apenas afuera del radio', %s)",
        (elegido["punto"],),
    )

    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg)
    fila = next(f for f in filas if f["id"] == evento)
    assert fila["causa"] == CAUSA_GEOM_LEJOS
    assert fila["distancia_m"] is not None
    assert radio < fila["distancia_m"] <= TOPE_DISTANCIA_DIAGNOSTICO_M


def test_causa_geom_lejos_sin_catalogar_o_desconocida(cursor, cfg):
    """Sin fila en el catálogo (o `desconocida`) no hay trato especial.

    A la MISMA distancia a la que `test_causa_sin_continuidad_vial` recupera
    un paso terrestre, un evento sin clasificar y uno clasificado
    `desconocida` siguen cayendo en `geom_lejos`. La ausencia de fila —o una
    fila que dice explícitamente "no se pudo decidir"— no habilita ningún
    radio ampliado: es la falla segura de la migración 077.
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_geom_m", 2000))
    frontera = int(m.get("radio_frontera_m", radio))
    punto = _punto_entre(cursor, radio, frontera)

    sin_fila = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'sin clasificar', "
        "'localidad que no esta en el catalogo 9k2p', %s)",
        (punto["punto"],),
    )
    localidad_desconocida = "paso test desconocido 4h7q"
    _catalogar_paso(cursor, localidad_desconocida, "desconocida")
    desconocido = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'clasificado desconocida', "
        "'  Paso Test Desconocido 4H7Q  ', %s)",
        (punto["punto"],),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    for evento in (sin_fila, desconocido):
        assert evento not in _matcheados(indice)
        assert _causa_de(filas, evento) == CAUSA_GEOM_LEJOS
        fila = next(f for f in filas if f["id"] == evento)
        assert fila["distancia_m"] is not None
        assert radio < fila["distancia_m"] <= frontera
    assert metricas["sin_tramo_por_causa"][CAUSA_GEOM_LEJOS] >= 2


def test_causa_ruta_sin_km_oficial(cursor, cfg):
    """Ruta que existe en `red_vial` y no admite match por progresiva.

    No es un bug del match: es la contención deliberada de
    `matchear_eventos_tramos`. En la red provincial el km de un tramo es un
    desplazamiento sobre la traza, no una progresiva oficial, y aceptarlo pondría
    el mismo "km 4" en la RP13 de cada provincia que tiene una RP13. Aparece como
    causa propia justamente porque el arreglo NO es tocar el match.
    """
    ruta = _ruta_sin_km_oficial(cursor)
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado, resumen) VALUES "
        "('corte_total', %s, 10, 12, 'activo', 'ruta provincial sin km oficial')",
        (ruta,),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    # Se reusa el match ya calculado: repetirlo cuesta ~10 s de join espacial y
    # `test_ids_matcheados_es_una_optimizacion_no_una_variante` ya garantiza que
    # el atajo da el mismo resultado.
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    assert _causa_de(filas, evento) == CAUSA_RUTA_SIN_KM_OFICIAL
    assert evento not in _matcheados(indice)
    # Sin geometría no hay distancia que informar, y eso NO es lo mismo que
    # "más lejos que el tope".
    assert next(f for f in filas if f["id"] == evento)["distancia_m"] is None
    assert next(f for f in filas if f["id"] == evento)["tiene_geom"] is False
    assert metricas["sin_tramo_por_causa"][CAUSA_RUTA_SIN_KM_OFICIAL] >= 1


def test_causa_ruta_desconocida(cursor, cfg):
    """El nombre de ruta no existe en `red_vial`: problema de NOMBRE, no de km."""
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
        "('corte_total', 'RUTA-QUE-NO-EXISTE-EN-LA-RED', 10, 'activo', 'nombre raro')",
        (),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    # Se reusa el match ya calculado: repetirlo cuesta ~10 s de join espacial y
    # `test_ids_matcheados_es_una_optimizacion_no_una_variante` ya garantiza que
    # el atajo da el mismo resultado.
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    assert _causa_de(filas, evento) == CAUSA_RUTA_DESCONOCIDA
    assert evento not in _matcheados(indice)
    assert metricas["sin_tramo_por_causa"][CAUSA_RUTA_DESCONOCIDA] >= 1


def test_causa_km_fuera_de_rango(cursor, cfg):
    """La ruta tiene km oficial y el km del evento cae más allá del final.

    Se separa de `ruta_desconocida` porque dice otra cosa: la ruta la tenemos
    bien, lo que está mal es el kilómetro (o el tramo que falta cargar).
    """
    con_km = _ruta_con_km_oficial(cursor)
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
        "('corte_total', %s, %s, 'activo', 'km más allá del final de la ruta')",
        (con_km["ruta"], float(con_km["km_max"]) + 5000),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    # Se reusa el match ya calculado: repetirlo cuesta ~10 s de join espacial y
    # `test_ids_matcheados_es_una_optimizacion_no_una_variante` ya garantiza que
    # el atajo da el mismo resultado.
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))

    assert _causa_de(filas, evento) == CAUSA_KM_FUERA_DE_RANGO
    assert evento not in _matcheados(indice)
    assert metricas["sin_tramo_por_causa"][CAUSA_KM_FUERA_DE_RANGO] >= 1


def test_causa_km_sin_ruta(cursor, cfg):
    """Hay `km_desde` y no hay `ruta`: no hay sobre qué interpretar el kilómetro.

    Distinto del hueco "sin ubicación": ahí no había NADA. Acá hay medio dato, y
    medio dato no ubica nada — pero se cuenta aparte porque el arreglo es que la
    fuente publique la ruta, no que publique el km.
    """
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, km_desde, estado, resumen) VALUES "
        "('corte_total', 42, 'activo', 'km sin ruta')",
        (),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    # Se reusa el match ya calculado: repetirlo cuesta ~10 s de join espacial y
    # `test_ids_matcheados_es_una_optimizacion_no_una_variante` ya garantiza que
    # el atajo da el mismo resultado.
    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=_matcheados(indice))
    sin_ubicacion = {f["id"] for f in eventos_sin_ubicacion_utilizable(cursor)}

    assert _causa_de(filas, evento) == CAUSA_KM_SIN_RUTA
    assert evento not in _matcheados(indice)
    assert evento not in sin_ubicacion  # tiene medio dato: no es el otro hueco
    assert metricas["sin_tramo_por_causa"][CAUSA_KM_SIN_RUTA] >= 1


# ------------------------------------------------------------- no-regresión


def test_un_evento_que_matchea_no_entra_al_hueco(cursor, cfg):
    """Declarar el hueco no puede llevarse puesto a nadie que sí llega."""
    cursor.execute(
        """
        SELECT id, ruta, km_desde, km_hasta FROM red_vial
         WHERE km_oficial AND geom IS NOT NULL AND ruta IS NOT NULL
         ORDER BY id LIMIT 1
        """
    )
    tramo = cursor.fetchone()
    if tramo is None:
        pytest.skip("`red_vial` sin tramos con geometría y km oficial")
    medio = (float(tramo["km_desde"]) + float(tramo["km_hasta"])) / 2
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado, resumen, geom) "
        "VALUES ('corte_total', %s, %s, %s, 'activo', 'sobre la traza', "
        "(SELECT ST_ClosestPoint(geom::geometry, ST_Centroid(geom::geometry))::geography "
        "   FROM red_vial WHERE id = %s))",
        (tramo["ruta"], medio, medio, tramo["id"]),
    )

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    assert evento in _matcheados(indice)
    assert evento not in {d["id"] for d in metricas["detalle_con_ubicacion_sin_tramo"]}
    assert evento not in {d["id"] for d in metricas["detalle_sin_ubicacion"]}


def test_el_estado_decide_quien_entra_al_hueco(cursor, cfg):
    """Sólo `activo` y `dudoso`: el hueco es de lo que el motor DEBERÍA mirar.

    Los dos eventos son idénticos salvo el estado, y van en el mismo test para
    que la comparación sea contra el MISMO match: un `vencido` ya terminó y no
    es un hueco, un `dudoso` alimenta la inferencia con su confianza penalizada
    y su hueco es exactamente el mismo que el de un activo.
    """
    indice, _ = matchear_eventos_tramos(cursor, cfg)
    ids = _matcheados(indice)
    antes = {f["id"] for f in eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=ids)}

    vencido = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'vencido', 'vencido lejos de todo', "
        "ST_SetSRID(ST_MakePoint(-30, -40), 4326)::geography)",
        (),
    )
    dudoso = _insertar(
        cursor,
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'dudoso', 'dudoso lejos de todo', "
        "ST_SetSRID(ST_MakePoint(-30, -40), 4326)::geography)",
        (),
    )

    filas = eventos_con_ubicacion_sin_tramo(cursor, cfg, ids_matcheados=ids)
    ahora = {f["id"] for f in filas}
    assert vencido not in ahora
    assert dudoso in ahora
    assert ahora == antes | {dudoso}
    assert _causa_de(filas, dudoso) == CAUSA_GEOM_LEJOS


def test_el_detalle_dice_de_que_fuente_viene(cursor, cfg):
    """El conteo por causa dice qué pasa; la fuente dice a quién reclamarle."""
    cursor.execute("SELECT id, clave FROM sources ORDER BY id LIMIT 1")
    fuente = cursor.fetchone()
    if fuente is None:
        pytest.skip("sin fuentes cargadas")
    evento = _insertar(
        cursor,
        "INSERT INTO events (tipo, ruta, km_desde, estado, resumen) VALUES "
        "('corte_total', 'RUTA-QUE-NO-EXISTE-EN-LA-RED', 7, 'activo', 'con fuente')",
        (),
    )
    cursor.execute(
        "INSERT INTO observations (source_id, event_id, tipo, descripcion_original) "
        "VALUES (%s, %s, 'corte_total', 'ruta rara')",
        (fuente["id"], evento),
    )

    fila = next(f for f in eventos_con_ubicacion_sin_tramo(cursor, cfg) if f["id"] == evento)
    assert fuente["clave"] in fila["fuentes"]
    assert fila["km_desde"] == 7
    assert fila["causa"] == CAUSA_RUTA_DESCONOCIDA


def test_contar_por_causa_deja_los_ceros(cursor, cfg):
    """Las cinco claves siempre presentes: hay que poder ver que una causa APARECIÓ.

    Un tablero que sólo lista las causas con filas no distingue "esa causa no
    pasa" de "esa causa dejó de medirse".
    """
    conteo = contar_por_causa([])
    assert set(conteo) == set(CAUSAS_SIN_TRAMO)
    assert all(v == 0 for v in conteo.values())
    assert list(conteo) == list(CAUSAS_SIN_TRAMO)  # orden fijo, comparable entre corridas

    _, metricas = matchear_eventos_tramos(cursor, cfg)
    assert set(metricas["sin_tramo_por_causa"]) == set(CAUSAS_SIN_TRAMO)


def test_ids_matcheados_es_una_optimizacion_no_una_variante(cursor, cfg):
    """Pasar el match ya calculado no puede cambiar el resultado, sólo el costo."""
    indice, _ = matchear_eventos_tramos(cursor, cfg)
    con_atajo = eventos_con_ubicacion_sin_tramo(
        cursor, cfg, ids_matcheados=_matcheados(indice)
    )
    sin_atajo = eventos_con_ubicacion_sin_tramo(cursor, cfg)
    assert [(f["id"], f["causa"]) for f in con_atajo] == [
        (f["id"], f["causa"]) for f in sin_atajo
    ]


# ------------------------------------------- el espejo del dashboard vs. YAML


def test_el_dashboard_no_se_desfasa_del_motor():
    """`/cobertura` duplica los umbrales del match; que se desfasen tiene que romper.

    La pantalla habla con Postgres directo y no lee `reglas_probabilidad.yaml`,
    así que copia `radio_geom_m`, `tolerancia_km_refuerzo` y el tope de medición.
    Si el YAML cambia y la copia no, los números de la pantalla dejan de ser los
    del motor y NADIE se entera: el conteo sigue siendo un número plausible. Este
    test es el único lugar donde ese desfasaje duele.
    """
    consultas = (RAIZ_REPO / "web" / "lib" / "consultas.ts").read_text(encoding="utf-8")

    def constante(nombre: str) -> float:
        m = re.search(
            rf"^(?:export )?const {nombre} = ([\d.]+);", consultas, re.MULTILINE
        )
        assert m, f"no se encontró `const {nombre}` en web/lib/consultas.ts"
        return float(m.group(1))

    matching = cargar_reglas().get("matching", {})
    assert constante("RADIO_GEOM_M") == float(matching.get("radio_geom_m", 2000))
    assert constante("TOLERANCIA_KM_REFUERZO") == float(
        matching.get("tolerancia_km_refuerzo", 0)
    )
    assert constante("TOPE_DISTANCIA_M") == float(TOPE_DISTANCIA_DIAGNOSTICO_M)


def test_el_dashboard_lista_las_mismas_causas_y_en_el_mismo_orden():
    """Las causas de la pantalla son las del motor: mismo conjunto, mismo orden.

    El orden es parte del contrato: es lo que hace comparable la lectura de la
    tarjeta entre dos corridas.
    """
    consultas = (RAIZ_REPO / "web" / "lib" / "consultas.ts").read_text(encoding="utf-8")
    bloque = re.search(
        r"export const CAUSAS_SIN_TRAMO = \[(.*?)\] as const;", consultas, re.DOTALL
    )
    assert bloque, "no se encontró `CAUSAS_SIN_TRAMO` en web/lib/consultas.ts"
    assert re.findall(r'"([a-z_]+)"', bloque.group(1)) == list(CAUSAS_SIN_TRAMO)
