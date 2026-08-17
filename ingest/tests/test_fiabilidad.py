"""Fiabilidad operativa (etapa E0): que el sistema avise cuando deja de andar.

Todo lo que se prueba acá comparte un mismo modo de falla: el sistema se queda
quieto y parece sano. El scheduler muerto no se distingue de "las fuentes no
publicaron nada"; una corrida `parcial` figura como `ok`; una regla que nombra
fuentes inexistentes cubre menos de lo que aparenta y el hueco no se ve en
ningún número.

ESTE ARCHIVO PRUEBA CÓDIGO, NO DATOS. Los escenarios contra la base se arman con
fuentes y corridas PROPIAS (clave única, dentro de la transacción del fixture
`cursor`, que siempre hace rollback) y se afirma sólo sobre lo que el escenario
escribió. Antes varios tests salían a buscar una fila real que sirviera
—`SELECT ... FROM sources WHERE NOT activa LIMIT 1`— o comparaban agregados
globales de `ingestion_runs`: eso los volvía dependientes de la hora y de lo que
el scheduler supervisado acabara de ingerir, y encima los hacía saltearse en
silencio el día que la fila buscada no existiera.

Las auditorías de DATOS que vivían acá (goldens de cobertura y de TMDA, reglas
reales contra `sources`) se mudaron a `tests/test_auditoria_datos.py`, marcadas
`auditoria` y fuera de la corrida por defecto. No se borró ninguna: se corren con
`uv run pytest -m auditoria`.
"""

from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest

from core.probabilidad import validar_reglas
from scheduler import COMPONENTE_HEARTBEAT, gracia_misfire, job_heartbeat


# --- misfire_grace_time ----------------------------------------------------


def test_la_gracia_es_medio_ciclo():
    """El default de APScheduler es 1 SEGUNDO: un job que llega un segundo tarde
    se saltea en silencio. Medio ciclo es lo que evita eso sin amontonar dos
    corridas casi juntas."""
    assert gracia_misfire(30) == 900
    assert gracia_misfire(180) == 5400
    assert gracia_misfire(720) == 21600


def test_la_gracia_tiene_piso_de_cinco_minutos():
    """Para frecuencias cortas medio ciclo se vuelve chico y volveríamos al
    problema original."""
    assert gracia_misfire(1) == 300
    assert gracia_misfire(5) == 300
    assert gracia_misfire(10) == 300


def test_la_gracia_nunca_es_el_default_de_un_segundo():
    for minutos in (1, 5, 10, 30, 60, 120, 180, 480, 720, 1440):
        assert gracia_misfire(minutos) >= 300


# --- heartbeat -------------------------------------------------------------


# Componente propio del test. NO se usa `COMPONENTE_HEARTBEAT`: este job
# commitea de verdad (un latido con rollback no probaría nada) y con el nombre
# real pisaba el latido del scheduler que corre bajo launchd, dejando registrado
# un `pid` que ya no existía. Una prueba que corrompe la señal de vida del
# sistema es peor que no tener la prueba.
COMPONENTE_DE_PRUEBA = "test:heartbeat"


def test_el_heartbeat_escribe_y_es_idempotente():
    """Una fila por componente: la pregunta es "¿cuánto hace que no late?", que
    sólo necesita el último valor."""
    from core.db import obtener_conexion

    try:
        con = obtener_conexion()
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"sin base de datos: {exc}")
    con.close()

    try:
        job_heartbeat(COMPONENTE_DE_PRUEBA)
        job_heartbeat(COMPONENTE_DE_PRUEBA)

        con = obtener_conexion()
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT count(*) AS filas,
                       max(now() - latido_en) AS atraso,
                       max(pid) AS pid
                  FROM heartbeats WHERE componente = %s
                """,
                (COMPONENTE_DE_PRUEBA,),
            )
            fila = cur.fetchone()
        con.close()

        assert fila["filas"] == 1
        assert fila["pid"] is not None
        assert fila["atraso"].total_seconds() < 60
    finally:
        con = obtener_conexion()
        with con.cursor() as cur:
            cur.execute("DELETE FROM heartbeats WHERE componente = %s", (COMPONENTE_DE_PRUEBA,))
        con.commit()
        con.close()


def test_el_scheduler_late_bajo_el_nombre_canonico():
    """El nombre que consulta el operador no puede depender de una constante que
    alguien renombre sin darse cuenta."""
    assert COMPONENTE_HEARTBEAT == "scheduler"


# --- escenario propio (fuente + corridas de prueba) ------------------------


def _fuente_de_prueba(cursor, *, activa: bool = True, corridas: tuple = ()) -> dict:
    """Una fuente con clave única y sus corridas, dentro de la transacción.

    `corridas` es una tupla de `(estado, error_mensaje, dry_run)`. Devuelve
    `{"id", "clave"}`.

    Existe para que estos tests dejen de salir a buscar una fila real que sirva.
    `validar_reglas` y la vista `cobertura_fuentes` resuelven todo por
    `sources.clave` -> `sources.id` -> `ingestion_runs`, así que con una fuente
    propia lo único que pueden ver es lo que el escenario escribió: ni el
    scheduler ni la hora del día cambian el resultado.
    """
    clave = f"_test_fiabilidad_{uuid4().hex[:8]}"
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES (%s, 'Fuente de prueba (fiabilidad)', 'api', 'oficial', 60, %s)
        RETURNING id
        """,
        (clave, activa),
    )
    source_id = cursor.fetchone()["id"]
    for estado, error, dry_run in corridas:
        cursor.execute(
            """
            INSERT INTO ingestion_runs (source_id, iniciada_en, terminada_en,
                                        estado, error_mensaje, dry_run)
            VALUES (%s, now() - interval '10 minutes', now(), %s, %s, %s)
            """,
            (source_id, estado, error, dry_run),
        )
    return {"id": source_id, "clave": clave}


# Las cinco corridas con las que se prueba el criterio de falla: una sana, una
# `parcial` (el caso que se disfrazaba de buena), un error franco, una que dice
# `ok` pero dejó `error_mensaje`, y una prueba en seco que no es ingesta.
CORRIDAS_MIXTAS = (
    ("ok", None, False),
    ("parcial", None, False),
    ("error", "se cayó el WFS", False),
    ("ok", "quedó un PDF sin parsear", False),
    ("ok", None, True),
)


# --- validación de reglas contra `sources` ---------------------------------


def test_avisa_por_fuente_inexistente(cursor):
    cfg = {"cierre_confirmado": {"autoridades_viales": ["fuente_que_no_existe"]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "no existe" in avisos[0]


def test_avisa_por_fuente_desactivada(cursor):
    fuente = _fuente_de_prueba(cursor, activa=False)
    cfg = {"cierre_confirmado": {"autoridades_viales": [fuente["clave"]]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "desactivada" in avisos[0]


def test_avisa_por_fuente_activa_que_nunca_corrio(cursor):
    """El caso más engañoso: `sources list` la muestra sana. Es lo que pasa hoy
    con `dvba`, declarada como autoridad vial con 0 corridas.

    La fuente de prueba tiene UNA corrida en seco, que es la vuelta de tuerca:
    una prueba no es ingesta, así que sigue siendo "nunca corrió". Sin el filtro
    `NOT r.dry_run` de `validar_reglas` este test se cae, y es justo el filtro
    que hace que la fuente muerta no pase por viva.
    """
    fuente = _fuente_de_prueba(cursor, corridas=(("ok", None, True),))
    cfg = {"alertas_smn": {"fuente": fuente["clave"]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "nunca corrió" in avisos[0]


def test_no_avisa_por_una_fuente_sana(cursor):
    fuente = _fuente_de_prueba(cursor, corridas=(("ok", None, False),))
    cfg = {"cierre_confirmado": {"autoridades_frontera": [fuente["clave"]]}}
    assert validar_reglas(cursor, cfg) == []


# --- `parcial` cuenta como falla -------------------------------------------


def test_una_corrida_parcial_cuenta_como_falla(cursor):
    """Es peor que un error franco: el error se ve, la parcial se disfraza de
    sana. `ingestion_runs` id 1 (tomtom) quedó `parcial` con
    `IndeterminateDatatype` y figuraba como corrida buena en todas las métricas.

    La aserción anterior era `fallidas >= solo_error` sobre `ingestion_runs`
    ENTERA: un filtro que es superconjunto del otro, o sea verdadera para
    cualquier dato y por lo tanto incapaz de fallar. Con el escenario propio las
    dos cuentas son exactas y la desigualdad es ESTRICTA: si mañana alguien saca
    `parcial` o `error_mensaje` del criterio, el número baja y el test se cae.
    """
    fuente = _fuente_de_prueba(cursor, corridas=CORRIDAS_MIXTAS)
    cursor.execute(
        """
        SELECT count(*) FILTER (
                   WHERE estado IN ('parcial', 'error') OR error_mensaje IS NOT NULL
               ) AS fallidas,
               count(*) FILTER (WHERE estado = 'error') AS solo_error,
               count(*)                                 AS todas
          FROM ingestion_runs WHERE NOT dry_run AND source_id = %s
        """,
        (fuente["id"],),
    )
    fila = cursor.fetchone()
    assert fila["todas"] == 4, "la corrida en seco no es ingesta y no se cuenta"
    assert fila["solo_error"] == 1
    # `parcial` + `error` + la que dice `ok` pero dejó `error_mensaje`.
    assert fila["fallidas"] == 3
    assert fila["fallidas"] > fila["solo_error"]


def test_la_vista_de_cobertura_cuenta_parcial_como_falla(cursor):
    """La vista y el CLI tienen que dar el mismo número que la consulta cruda.

    Antes se comparaba `sum(corridas_fallidas)` de toda la vista contra el
    agregado global de `ingestion_runs`, en DOS consultas. En READ COMMITTED cada
    consulta ve un snapshot nuevo, así que una corrida del scheduler insertada
    entre las dos movía un lado y no el otro: el test podía ponerse rojo sin que
    nadie hubiera tocado el código. Acotado a una fuente propia, la comparación
    es la misma y ya no hay tercero escribiendo.
    """
    fuente = _fuente_de_prueba(cursor, corridas=CORRIDAS_MIXTAS)
    cursor.execute(
        "SELECT corridas, corridas_fallidas FROM cobertura_fuentes WHERE clave = %s",
        (fuente["clave"],),
    )
    vista = cursor.fetchone()
    cursor.execute(
        """
        SELECT count(*) AS corridas,
               count(*) FILTER (
                   WHERE estado IN ('parcial', 'error') OR error_mensaje IS NOT NULL
               ) AS fallidas
          FROM ingestion_runs
         WHERE NOT dry_run AND source_id = %s
        """,
        (fuente["id"],),
    )
    crudo = cursor.fetchone()
    assert vista["corridas_fallidas"] == crudo["fallidas"] == 3
    assert vista["corridas"] == crudo["corridas"] == 4


# --- cobertura -------------------------------------------------------------


def test_cobertura_red_tiene_una_fila_por_tramo(cursor):
    """Una fila por tramo, ni una de más: si algún join de la vista duplicara
    filas, `/cobertura` contaría el mismo tramo dos veces y todo porcentaje de
    cobertura quedaría mal por debajo.

    Las tres cuentas van en UNA sola consulta a propósito: un único snapshot, así
    que no hay ventana para que algo escriba `red_vial` entre medio. No es una
    auditoría de datos —no afirma cuántos tramos hay— sino del `JOIN` de la
    vista: vale para cualquier contenido de `red_vial`.
    """
    cursor.execute(
        """
        SELECT (SELECT count(*) FROM red_vial)                      AS tramos,
               (SELECT count(*) FROM cobertura_red)                 AS filas,
               (SELECT count(DISTINCT tramo_id) FROM cobertura_red) AS distintos
        """
    )
    fila = cursor.fetchone()
    assert fila["filas"] == fila["distintos"] == fila["tramos"]


def test_el_atraso_por_fuente_se_mide_sin_dry_run(cursor):
    """Una prueba en seco no es ingesta: contarla haría parecer viva a una fuente
    que hace días no trae nada.

    El escenario propio es el que discrimina: la fuente tiene una ingesta real de
    hace 3 h y una prueba en seco de hace 1 min. Si la vista contara la seca,
    `ultima_corrida` sería la de hace un minuto y la fuente pasaría por al día.
    Antes el test sólo recorría las filas reales, donde el `dry_run` casi nunca es
    el más reciente y la comparación se cumplía sola.

    El barrido global se conserva porque **no es frágil**: la vista y la subconsulta
    de control van en UNA sola sentencia, y en READ COMMITTED una sentencia ve un
    único snapshot, así que una corrida del scheduler no puede caer entre las dos
    mitades de la comparación.
    """
    fuente = _fuente_de_prueba(cursor)
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, dry_run)
        VALUES (%(id)s, now() - interval '3 hours', 'ok', false),
               (%(id)s, now() - interval '1 minute', 'ok', true)
        """,
        {"id": fuente["id"]},
    )

    cursor.execute(
        """
        SELECT c.clave, c.ultima_corrida,
               (SELECT max(r.iniciada_en) FROM ingestion_runs r
                 WHERE r.source_id = c.source_id AND NOT r.dry_run) AS esperada
          FROM cobertura_fuentes c
        """
    )
    filas = cursor.fetchall()
    for fila in filas:
        assert fila["ultima_corrida"] == fila["esperada"]

    propia = [f for f in filas if f["clave"] == fuente["clave"]]
    assert len(propia) == 1
    atraso = propia[0]
    assert atraso["ultima_corrida"] is not None
    # Sin el filtro `NOT dry_run` esto daría ~1 min y no ~180.
    cursor.execute(
        "SELECT extract(epoch FROM (now() - %s)) / 60 AS minutos", (atraso["ultima_corrida"],)
    )
    assert cursor.fetchone()["minutos"] > 120
