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
    eventos_recuperados_por_frontera,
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


@pytest.fixture()
def frontera(cursor):
    cursor.execute("SELECT radio_frontera_m FROM match_geo_meta WHERE unica")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("`match_geo_meta` sin sembrar")
    return int(fila["radio_frontera_m"])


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


# --------------------------------------- el catálogo de continuidad vial (077)
#
# Un paso terrestre a distancia intermedia (>radio, <=frontera) se recupera con
# el radio de frontera; uno fluvial NUNCA, aunque esté a la misma distancia; y
# uno que ya matcheaba con el radio estricto no ensancha su footprint. Los tres
# se prueban con datos PROPIOS: un catálogo y un evento por test, nunca el
# estado vivo de la base.


def _catalogar_paso(cur, localidad: str, continuidad: str) -> None:
    """Da de alta una fila mínima de `paso_continuidad_vial` para el test."""
    cur.execute(
        "INSERT INTO paso_continuidad_vial (localidad, paso, nombre, continuidad, motivo) "
        "VALUES (%s, %s, %s, %s, 'fixture de test')",
        (localidad, localidad.replace(" ", "_"), localidad.title(), continuidad),
    )


def _punto_entre(cur, dist_min: float, dist_max: float) -> dict:
    """Un punto REAL cuya distancia al tramo más cercano cae en (dist_min, dist_max].

    Mismo criterio que `test_geom_apenas_afuera_del_radio_trae_la_distancia` del
    archivo hermano: se prueban puntos reales proyectados desde tramos
    existentes, nunca coordenadas hardcodeadas, para no caer sobre otra ruta en
    una red de 20.345 tramos.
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


def test_terrestre_a_distancia_intermedia_matchea_por_el_radio_de_frontera(
    cursor, radio, frontera
):
    """El caso Agua Negra: la traza termina antes del hito, y el segundo intento
    con `radio_frontera_m` lo recupera.

    `radio_aplicado_m` queda en el radio de FRONTERA, no en el estricto, y el
    evento aparece en `eventos_recuperados_por_frontera` — el contrapeso
    obligado de la abstención fluvial.
    """
    punto = _punto_entre(cursor, radio, frontera)
    localidad = "paso test terrestre intermedio a1b2"
    _catalogar_paso(cursor, localidad, "terrestre")
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'terrestre a distancia intermedia', "
        "'  Paso Test Terrestre Intermedio A1B2  ', %s) RETURNING id",
        (punto["punto"],),
    )
    evento = cursor.fetchone()["id"]

    cursor.execute(
        "SELECT tramos, distancia_m, radio_aplicado_m FROM evento_match WHERE event_id = %s",
        (evento,),
    )
    fila = cursor.fetchone()
    assert fila["tramos"] > 0
    assert fila["radio_aplicado_m"] == frontera
    # Matcheó: no hay "más lejos que el tope" que medir.
    assert fila["distancia_m"] is None

    recuperados = {f["id"]: f for f in eventos_recuperados_por_frontera(cursor)}
    assert evento in recuperados
    assert recuperados[evento]["radio_aplicado_m"] == frontera
    assert recuperados[evento]["tramos"] == fila["tramos"]


def test_terrestre_que_ya_matcheaba_no_ensancha_el_footprint(cursor, radio, frontera):
    """El recupero es FALLBACK, no reemplazo.

    Se busca a propósito un punto donde el radio de frontera SÍ agregaría
    tramos de más (si se aplicara siempre), para que la prueba distinga "no
    ensanchó" de "no había nada para ensanchar" — el caso medido en la 077
    (Pehuenche 1→2, evento 2840 5→6) si el radio se aplicara sin condición.
    """
    cursor.execute(
        """
        WITH tramos AS (
            SELECT id, geom FROM red_vial WHERE geom IS NOT NULL ORDER BY id LIMIT 150
        ), puntos AS (
            SELECT t.id,
                   ST_ClosestPoint(t.geom::geometry, ST_Centroid(t.geom::geometry))::geography
                       AS punto
              FROM tramos t
        ), conteos AS (
            SELECT p.id, p.punto,
                   (SELECT count(*) FROM red_vial r WHERE r.geom IS NOT NULL
                     AND ST_DWithin(p.punto, r.geom, %(radio)s)) AS n_estricto,
                   (SELECT count(*) FROM red_vial r WHERE r.geom IS NOT NULL
                     AND ST_DWithin(p.punto, r.geom, %(frontera)s)) AS n_frontera
              FROM puntos p
        )
        SELECT punto, n_estricto, n_frontera FROM conteos
         WHERE n_estricto > 0 AND n_frontera > n_estricto
         ORDER BY id
         LIMIT 1
        """,
        {"radio": radio, "frontera": frontera},
    )
    elegido = cursor.fetchone()
    if elegido is None:
        pytest.skip("no se encontró un tramo con vecinos entre el radio y la frontera")

    localidad = "paso test terrestre ya matcheaba c3d4"
    _catalogar_paso(cursor, localidad, "terrestre")
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'ya matcheaba con el radio estricto', "
        "'Paso Test Terrestre Ya Matcheaba C3D4', %s) RETURNING id",
        (elegido["punto"],),
    )
    evento = cursor.fetchone()["id"]

    cursor.execute(
        "SELECT tramos, radio_aplicado_m FROM evento_match WHERE event_id = %s", (evento,)
    )
    fila = cursor.fetchone()
    assert fila["radio_aplicado_m"] == radio
    assert fila["tramos"] == elegido["n_estricto"]
    assert fila["tramos"] != elegido["n_frontera"]


def test_fluvial_dentro_del_radio_estricto_conserva_su_match(cursor, radio):
    """La abstención es sobre el RECUPERO, no sobre el match estricto.

    Un cruce fluvial que hoy cae dentro de los 2 km sigue matcheando igual que
    cualquier evento: el catálogo sólo decide algo cuando el radio estricto NO
    matcheó nada.
    """
    tramo = _tramo_con_geom(cursor)
    localidad = "paso test fluvial dentro del radio e5f6"
    _catalogar_paso(cursor, localidad, "fluvial")
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'fluvial pero sobre la traza', "
        "'Paso Test Fluvial Dentro Radio E5F6', %s) RETURNING id",
        (tramo["punto"],),
    )
    evento = cursor.fetchone()["id"]

    cursor.execute(
        "SELECT tramos, radio_aplicado_m FROM evento_match WHERE event_id = %s", (evento,)
    )
    fila = cursor.fetchone()
    assert fila["tramos"] > 0
    assert fila["radio_aplicado_m"] == radio


def test_el_trigger_del_catalogo_recalcula_los_eventos_de_esa_localidad(
    cursor, radio, frontera
):
    """Clasificar o reclasificar un paso recalcula sus eventos EN EL ACTO.

    Sin llamar a `matchear_eventos_tramos` ni a ningún reconstruir manual: el
    `UPDATE` sobre el catálogo es la única acción del test, y
    `tr_paso_continuidad_match` hace el resto en la misma transacción — pasar
    de `fluvial` a `terrestre` recupera el match sin correr nada más.
    """
    punto = _punto_entre(cursor, radio, frontera)
    localidad = "paso test trigger catalogo 7c2e"
    _catalogar_paso(cursor, localidad, "fluvial")
    cursor.execute(
        "INSERT INTO events (tipo, estado, resumen, localidad, geom) VALUES "
        "('corte_total', 'activo', 'todavia fluvial', "
        "'  Paso Test Trigger Catalogo 7C2E  ', %s) RETURNING id",
        (punto["punto"],),
    )
    evento = cursor.fetchone()["id"]

    cursor.execute(
        "SELECT tramos, radio_aplicado_m FROM evento_match WHERE event_id = %s", (evento,)
    )
    antes = cursor.fetchone()
    assert antes["tramos"] == 0
    assert antes["radio_aplicado_m"] == radio

    cursor.execute(
        "UPDATE paso_continuidad_vial SET continuidad = 'terrestre' WHERE localidad = %s",
        (localidad,),
    )

    cursor.execute(
        "SELECT tramos, radio_aplicado_m FROM evento_match WHERE event_id = %s", (evento,)
    )
    despues = cursor.fetchone()
    assert despues["tramos"] > 0
    assert despues["radio_aplicado_m"] == frontera


def test_paso_localidad_clave_normaliza_pero_no_pliega_acentos(cursor):
    """Minúsculas y espacios colapsados; los acentos se conservan tal cual.

    No es un `unaccent()`: la función sólo hace `lower()` + `btrim()` +
    colapso de espacios (ver el comentario de la 077 sobre por qué).
    """
    cursor.execute("SELECT paso_localidad_clave('  Paso   DEL   Agua   Negra  ') AS clave")
    assert cursor.fetchone()["clave"] == "paso del agua negra"

    cursor.execute("SELECT paso_localidad_clave('Ñandú - San Ignacio') AS clave")
    clave = cursor.fetchone()["clave"]
    assert clave != "nandu - san ignacio"  # el acento NO se pliega
    assert "ñ" in clave.lower()

    # `nullif(..., '')`: una cadena que queda vacía tras normalizar es NULL, no
    # una llave vacía que cualquier `localidad IS NULL` matchearía por error.
    cursor.execute("SELECT paso_localidad_clave('   ') AS clave")
    assert cursor.fetchone()["clave"] is None


def test_el_check_de_la_pk_rechaza_una_localidad_no_normalizada(cursor):
    """La PK exige que lo guardado sea EXACTAMENTE lo que devuelve la función.

    Sin este CHECK, dos filas con distinta capitalización de la misma grafía
    convivirían como pasos distintos y `evento_continuidad_vial` dejaría de
    encontrar la que corresponde.
    """
    import psycopg

    cursor.execute("SAVEPOINT antes_check_localidad")
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            "INSERT INTO paso_continuidad_vial (localidad, paso, nombre, continuidad, motivo) "
            "VALUES ('Localidad Sin Normalizar', 'test_check', 'Test Check', "
            "'terrestre', 'fixture de test')"
        )
    cursor.execute("ROLLBACK TO SAVEPOINT antes_check_localidad")
