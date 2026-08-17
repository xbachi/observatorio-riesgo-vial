"""El match contra `red_vial` está persistido: probar que sigue siendo el match.

`ST_DWithin` sobre `geography` cuesta ~0,43 ms por par con geometrías de miles de
vértices, y ese join se recalculaba cinco veces por carga de `/cobertura`. La
migración 074 lo persiste (`evento_tramo`, `evento_match`, `observacion_match`) y
lo mantiene con triggers.

**Un dato derivado persistido cambia el riesgo de lugar.** Ya no se paga tiempo,
se paga la posibilidad de que lo guardado no sea lo que el predicado diría hoy —
y eso sería peor que la espera, porque un conteo desactualizado se lee igual de
plausible que uno correcto. Este archivo es el único lugar donde ese desfasaje
duele:

  * `test_lo_persistido_es_el_join_en_vivo` compara el contenido de las tres
    tablas contra el `ST_DWithin` recalculado. Es el test que sostiene el archivo.
  * los tests de trigger cubren el ciclo entero de una geometría —aparece, cambia,
    se va— porque el desfasaje no llega de golpe sino por un caso que el trigger
    no atrapa.
  * `test_el_radio_persistido_es_el_del_yaml` cierra la otra puerta: el match
    puede estar perfectamente sincronizado con `red_vial` y calculado con un radio
    que ya no es el que declara el motor.

Necesitan Postgres: usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

import pytest

from core.probabilidad import (
    TOPE_DISTANCIA_DIAGNOSTICO_M,
    cargar_reglas,
    estado_match,
)

# Un punto en el Atlántico Sur: más lejos de la red que el tope de medición.
EN_EL_MAR = "ST_SetSRID(ST_MakePoint(-30, -40), 4326)::geography"


@pytest.fixture()
def radio(cursor):
    cursor.execute("SELECT radio_m FROM match_geo_meta WHERE unica")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("`match_geo_meta` sin sembrar")
    return int(fila["radio_m"])


def _tramo_con_geom(cur) -> dict:
    cur.execute(
        """
        SELECT id, ST_ClosestPoint(geom::geometry, ST_Centroid(geom::geometry))::geography AS punto
          FROM red_vial
         WHERE geom IS NOT NULL
         ORDER BY id
         LIMIT 1
        """
    )
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("`red_vial` sin tramos con geometría")
    return fila


# ------------------------------------------------- el test que sostiene todo


def test_lo_persistido_es_el_join_en_vivo(cursor, radio):
    """Las tres tablas contra el `ST_DWithin` recalculado: cero diferencias.

    Si esto falla, algún camino de escritura mueve una geometría sin que el
    trigger se entere, y todos los contadores de `/cobertura` empiezan a mentir en
    silencio. Se mide sobre una muestra de eventos y observaciones —recalcular la
    red entera cuesta ~50 s— pero la muestra es la más reciente, que es donde un
    trigger roto se manifiesta primero.
    """
    cursor.execute(
        """
        WITH muestra AS (
            SELECT id, geom FROM events
             WHERE geom IS NOT NULL
             ORDER BY id DESC LIMIT 40
        )
        SELECT
          (SELECT count(*) FROM (
             SELECT m.id, r.id AS tramo FROM muestra m
               JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(m.geom, r.geom, %(radio)s)
             EXCEPT
             SELECT et.event_id, et.tramo_id FROM evento_tramo et
              WHERE et.event_id IN (SELECT id FROM muestra)) x)  AS pares_faltan,
          (SELECT count(*) FROM (
             SELECT et.event_id, et.tramo_id FROM evento_tramo et
              WHERE et.event_id IN (SELECT id FROM muestra)
             EXCEPT
             SELECT m.id, r.id FROM muestra m
               JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(m.geom, r.geom, %(radio)s)) x)
                                                                 AS pares_sobran
        """,
        {"radio": radio},
    )
    fila = cursor.fetchone()
    assert fila["pares_faltan"] == 0, "hay pares que el trigger no escribió"
    assert fila["pares_sobran"] == 0, "hay pares persistidos que ya no corresponden"

    # `distancia_m` de los que no matchean: el mismo `min(ST_Distance)` acotado al
    # tope. NULL con fila presente significa "más lejos que el tope", no "sin
    # medir", así que la comparación tiene que ser `IS DISTINCT FROM`.
    cursor.execute(
        """
        SELECT count(*) AS discrepancias FROM (
          SELECT m.distancia_m AS persistida,
                 (SELECT min(ST_Distance(e.geom, r.geom)) FROM red_vial r
                   WHERE r.geom IS NOT NULL AND ST_DWithin(e.geom, r.geom, %s)) AS en_vivo
            FROM evento_match m
            JOIN events e ON e.id = m.event_id
           WHERE m.tramos = 0
           ORDER BY m.event_id DESC LIMIT 20
        ) x WHERE persistida IS DISTINCT FROM en_vivo
        """,
        (TOPE_DISTANCIA_DIAGNOSTICO_M,),
    )
    assert cursor.fetchone()["discrepancias"] == 0

    cursor.execute(
        """
        SELECT count(*) AS discrepancias FROM (
          SELECT om.tramos > 0 AS persistido,
                 EXISTS (SELECT 1 FROM red_vial rv
                          WHERE rv.geom IS NOT NULL AND ST_DWithin(rv.geom, o.geom, %s)) AS en_vivo
            FROM observacion_match om
            JOIN observations o ON o.id = om.observation_id
           ORDER BY om.observation_id DESC LIMIT 40
        ) x WHERE persistido IS DISTINCT FROM en_vivo
        """,
        (radio,),
    )
    assert cursor.fetchone()["discrepancias"] == 0


def test_la_identidad_del_conteo_cierra(cursor):
    """`evento_match.tramos` tiene que ser exactamente la cantidad de pares.

    Es un invariante interno, no una medición: si se rompe es que alguien escribió
    una de las dos tablas sin la otra, y `cobertura_red.eventos_cerca` (que sale de
    los pares) dejaría de coincidir con el conteo que usa el diagnóstico.
    """
    cursor.execute(
        """
        SELECT count(*) AS descuadre
          FROM evento_match m
          LEFT JOIN (SELECT event_id, count(*) AS n FROM evento_tramo GROUP BY event_id) t
                 ON t.event_id = m.event_id
         WHERE m.tramos <> coalesce(t.n, 0)
        """
    )
    assert cursor.fetchone()["descuadre"] == 0

    # Y no puede haber pares de un evento sin fila de cabecera.
    cursor.execute(
        """
        SELECT count(*) AS huerfanos FROM (
          SELECT DISTINCT event_id FROM evento_tramo
           WHERE event_id NOT IN (SELECT event_id FROM evento_match)) x
        """
    )
    assert cursor.fetchone()["huerfanos"] == 0


# ------------------------------------------- el ciclo de vida de una geometría


def test_el_trigger_escribe_al_dar_de_alta_un_evento(cursor):
    """Un evento nuevo sobre la traza tiene su match ANTES de que nadie lo pida.

    Es lo que separa esta solución de "que lo escriba el motor": el match existe
    en la misma transacción que el evento, así que no hay instante en el que el
    evento esté vivo y sin ubicar.
    """
    tramo = _tramo_con_geom(cursor)
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'activo', 'sobre la traza', %s) RETURNING id",
        (tramo["punto"],),
    )
    evento = cursor.fetchone()["id"]

    cursor.execute("SELECT tramos, distancia_m FROM evento_match WHERE event_id = %s", (evento,))
    fila = cursor.fetchone()
    assert fila is not None, "el trigger no escribió la cabecera"
    assert fila["tramos"] > 0
    # La distancia sólo se mide cuando NO matchea: medirla igual costaría hasta
    # 1,7 s por evento grande y no la mira nadie.
    assert fila["distancia_m"] is None

    cursor.execute(
        "SELECT count(*) AS n FROM evento_tramo WHERE event_id = %s AND tramo_id = %s",
        (evento, tramo["id"]),
    )
    assert cursor.fetchone()["n"] == 1


def test_el_trigger_recalcula_cuando_la_geometria_se_mueve(cursor):
    """Mover la geometría reescribe el match; volver a escribir lo mismo no.

    El `UPDATE` con el mismo valor es el caso normal, no el raro: la dedup
    reescribe `events.geom` con `ST_Union` de las mismas observaciones cada vez que
    recalcula el evento. Si eso disparara el recálculo, cada corrida pagaría el
    join espacial de todos los eventos que no cambiaron.
    """
    tramo = _tramo_con_geom(cursor)
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, geom) VALUES "
        "('corte_total', 'activo', 'se va a mover', %s) RETURNING id",
        (tramo["punto"],),
    )
    evento = cursor.fetchone()["id"]
    cursor.execute("SELECT calculado_en FROM evento_match WHERE event_id = %s", (evento,))
    calculado = cursor.fetchone()["calculado_en"]

    # (a) misma geometría: no se toca nada.
    cursor.execute("UPDATE events SET geom = geom WHERE id = %s", (evento,))
    cursor.execute("SELECT calculado_en FROM evento_match WHERE event_id = %s", (evento,))
    assert cursor.fetchone()["calculado_en"] == calculado

    # (b) al mar: pierde los tramos y gana la distancia (NULL = más que el tope).
    cursor.execute(f"UPDATE events SET geom = {EN_EL_MAR} WHERE id = %s", (evento,))
    cursor.execute("SELECT tramos, distancia_m FROM evento_match WHERE event_id = %s", (evento,))
    fila = cursor.fetchone()
    assert fila["tramos"] == 0
    assert fila["distancia_m"] is None
    cursor.execute("SELECT count(*) AS n FROM evento_tramo WHERE event_id = %s", (evento,))
    assert cursor.fetchone()["n"] == 0

    # (c) sin geometría: no hay fila. Su ausencia es lo que lo cuenta como
    # "sin ubicación utilizable"; no se le imputa nada.
    cursor.execute("UPDATE events SET geom = NULL WHERE id = %s", (evento,))
    cursor.execute("SELECT count(*) AS n FROM evento_match WHERE event_id = %s", (evento,))
    assert cursor.fetchone()["n"] == 0


def test_la_observacion_tambien_queda_matcheada_al_insertarla(cursor):
    """`cobertura_fuentes.observaciones_en_tramo` sale de acá.

    Era un `EXISTS` contra `red_vial` por observación: 35 s con 4.609
    observaciones, y el costo crece con la tabla. Se guarda sólo el CONTEO porque
    el único consumidor pregunta si es > 0.
    """
    cursor.execute("SELECT id FROM sources ORDER BY id LIMIT 1")
    fuente = cursor.fetchone()
    if fuente is None:
        pytest.skip("sin fuentes cargadas")
    tramo = _tramo_con_geom(cursor)

    cursor.execute(
        "INSERT INTO observations (source_id, tipo, descripcion_original, geom) "
        "VALUES (%s, 'corte_total', 'sobre la traza', %s) RETURNING id",
        (fuente["id"], tramo["punto"]),
    )
    obs = cursor.fetchone()["id"]
    cursor.execute("SELECT tramos FROM observacion_match WHERE observation_id = %s", (obs,))
    fila = cursor.fetchone()
    assert fila is not None and fila["tramos"] > 0

    cursor.execute(f"UPDATE observations SET geom = {EN_EL_MAR} WHERE id = %s", (obs,))
    cursor.execute("SELECT tramos FROM observacion_match WHERE observation_id = %s", (obs,))
    assert cursor.fetchone()["tramos"] == 0


# --------------------------------- lo que invalida el match sin tocar ninguna fila


def test_el_radio_persistido_es_el_del_yaml(cursor):
    """El match puede estar íntegro y calculado con un radio que ya nadie declara.

    `reglas_probabilidad.yaml` sigue siendo la fuente de verdad; `match_geo_meta`
    es la copia con la que se construyó lo persistido. Si se separan, los conteos
    de la pantalla son de otro radio y nadie se entera — así que se detecta, y
    `matchear_eventos_tramos` reconstruye.
    """
    cfg = cargar_reglas()
    estado = estado_match(cursor, cfg)
    assert estado["radio_m"] == int(cfg.get("matching", {}).get("radio_geom_m", 2000))
    assert estado["tope_m"] == TOPE_DISTANCIA_DIAGNOSTICO_M
    assert estado["desactualizado"] is False, estado["motivo"]


def test_tocar_red_vial_marca_el_match_como_desactualizado(cursor):
    """Recargar la traza de la red invalida el match sin cambiar ningún evento.

    `red_vial` es fija por diseño, pero `red-vial cargar` y la traza del IGN la
    reescriben. El trigger no reconstruye —serían 20.345 reconstrucciones en una
    carga— sino que marca, y quien lee decide: el motor reconstruye y la pantalla
    avisa mientras tanto.
    """
    tramo = _tramo_con_geom(cursor)
    cursor.execute("UPDATE red_vial SET geom = geom WHERE id = %s", (tramo["id"],))

    cursor.execute(
        "SELECT red_vial_tocada_en, reconstruido_en FROM match_geo_meta WHERE unica"
    )
    meta = cursor.fetchone()
    assert meta["red_vial_tocada_en"] is not None
    assert meta["red_vial_tocada_en"] > meta["reconstruido_en"]

    estado = estado_match(cursor, cargar_reglas())
    assert estado["desactualizado"] is True
    assert estado["motivo"] == "red_vial_cambiada"


# ------------------------------------------------- el catálogo de puntos de clima


def test_puntos_clima_esta_completo(cursor):
    """`cobertura_red.tiene_clima` sale del catálogo, no de `weather_samples`.

    Una posición que esté en las muestras y no en el catálogo hace que
    `tiene_clima` diga `false` para tramos que sí tienen clima cerca, y ese error
    va SIEMPRE en la dirección de subestimar la cobertura: se vería como un hueco
    de datos y no como un bug.
    """
    cursor.execute(
        """
        SELECT (SELECT count(DISTINCT (lat_r, lon_r)) FROM weather_samples
                 WHERE lat_r IS NOT NULL AND lon_r IS NOT NULL) AS en_muestras,
               (SELECT count(*) FROM puntos_clima)              AS en_catalogo
        """
    )
    fila = cursor.fetchone()
    assert fila["en_catalogo"] == fila["en_muestras"]


def test_el_trigger_registra_una_posicion_de_clima_nueva(cursor):
    """Una posición nueva entra al catálogo en la misma transacción que su muestra.

    Por eso el catálogo no necesita refresco periódico ni tiene ventana de
    desfasaje: `lat_r`/`lon_r` son columnas generadas y parte de la clave única de
    `weather_samples`, así que una posición nueva llega siempre por un INSERT.
    """
    cursor.execute("SELECT count(*) AS n FROM puntos_clima")
    antes = cursor.fetchone()["n"]
    cursor.execute(
        """
        INSERT INTO weather_samples (lat, lon, medido_en, emitido_en, fuente)
        VALUES (-89.1234, -179.1234, now(), now(), 'test-match-geografico')
        """
    )
    cursor.execute(
        "SELECT count(*) AS n FROM puntos_clima WHERE lat_r = -89.1234 AND lon_r = -179.1234"
    )
    assert cursor.fetchone()["n"] == 1
    cursor.execute("SELECT count(*) AS n FROM puntos_clima")
    assert cursor.fetchone()["n"] == antes + 1
