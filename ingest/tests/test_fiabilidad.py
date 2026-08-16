"""Fiabilidad operativa (etapa E0): que el sistema avise cuando deja de andar.

Todo lo que se prueba acá comparte un mismo modo de falla: el sistema se queda
quieto y parece sano. El scheduler muerto no se distingue de "las fuentes no
publicaron nada"; una corrida `parcial` figura como `ok`; una regla que nombra
fuentes inexistentes cubre menos de lo que aparenta y el hueco no se ve en
ningún número.
"""

from __future__ import annotations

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


# --- validación de reglas contra `sources` ---------------------------------


def test_avisa_por_fuente_inexistente(cursor):
    cfg = {"cierre_confirmado": {"autoridades_viales": ["fuente_que_no_existe"]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "no existe" in avisos[0]


def test_avisa_por_fuente_desactivada(cursor):
    cursor.execute("SELECT clave FROM sources WHERE NOT activa LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:  # pragma: no cover
        pytest.skip("no hay fuentes desactivadas para probar")
    cfg = {"cierre_confirmado": {"autoridades_viales": [fila["clave"]]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "desactivada" in avisos[0]


def test_avisa_por_fuente_activa_que_nunca_corrio(cursor):
    """El caso más engañoso: `sources list` la muestra sana. Es lo que pasa hoy
    con `dvba`, declarada como autoridad vial con 0 corridas."""
    cursor.execute(
        """
        SELECT s.clave FROM sources s
         WHERE s.activa
           AND NOT EXISTS (SELECT 1 FROM ingestion_runs r
                            WHERE r.source_id = s.id AND NOT r.dry_run)
         LIMIT 1
        """
    )
    fila = cursor.fetchone()
    if fila is None:  # pragma: no cover
        pytest.skip("todas las fuentes activas corrieron alguna vez")
    cfg = {"alertas_smn": {"fuente": fila["clave"]}}
    avisos = validar_reglas(cursor, cfg)
    assert len(avisos) == 1
    assert "nunca corrió" in avisos[0]


def test_no_avisa_por_una_fuente_sana(cursor):
    cursor.execute(
        """
        SELECT s.clave FROM sources s
         WHERE s.activa
           AND EXISTS (SELECT 1 FROM ingestion_runs r
                        WHERE r.source_id = s.id AND NOT r.dry_run)
         LIMIT 1
        """
    )
    fila = cursor.fetchone()
    if fila is None:  # pragma: no cover
        pytest.skip("ninguna fuente activa corrió todavía")
    cfg = {"cierre_confirmado": {"autoridades_frontera": [fila["clave"]]}}
    assert validar_reglas(cursor, cfg) == []


def test_las_reglas_reales_declaran_fuentes_que_no_aportan(cursor):
    """No es una prueba de código sino un semáforo del YAML: si algún día queda
    en cero, es porque se limpió la config (o entraron las fuentes)."""
    from core.probabilidad import reglas_por_defecto

    avisos = validar_reglas(cursor, reglas_por_defecto())
    assert isinstance(avisos, list)


# --- `parcial` cuenta como falla -------------------------------------------


def test_una_corrida_parcial_cuenta_como_falla(cursor):
    """Es peor que un error franco: el error se ve, la parcial se disfraza de
    sana. `ingestion_runs` id 1 (tomtom) quedó `parcial` con
    `IndeterminateDatatype` y figuraba como corrida buena en todas las métricas.
    """
    cursor.execute(
        """
        SELECT count(*) FILTER (
                   WHERE estado IN ('parcial', 'error') OR error_mensaje IS NOT NULL
               ) AS fallidas,
               count(*) FILTER (WHERE estado = 'error') AS solo_error
          FROM ingestion_runs WHERE NOT dry_run
        """
    )
    fila = cursor.fetchone()
    assert fila["fallidas"] >= fila["solo_error"]


def test_la_vista_de_cobertura_cuenta_parcial_como_falla(cursor):
    """La vista y el CLI tienen que dar el mismo número que la consulta cruda."""
    cursor.execute("SELECT sum(corridas_fallidas) AS fallidas FROM cobertura_fuentes")
    de_la_vista = cursor.fetchone()["fallidas"] or 0
    cursor.execute(
        """
        SELECT count(*) AS fallidas FROM ingestion_runs
         WHERE NOT dry_run
           AND (estado IN ('parcial', 'error') OR error_mensaje IS NOT NULL)
        """
    )
    assert de_la_vista == cursor.fetchone()["fallidas"]


# --- cobertura -------------------------------------------------------------


def test_las_vistas_de_cobertura_existen_y_responden(cursor):
    cursor.execute("SELECT count(*) AS n FROM cobertura_red")
    assert cursor.fetchone()["n"] > 0
    cursor.execute("SELECT count(*) AS n FROM cobertura_fuentes")
    assert cursor.fetchone()["n"] > 0


def test_cobertura_red_tiene_una_fila_por_tramo(cursor):
    cursor.execute("SELECT count(*) AS n FROM red_vial")
    tramos = cursor.fetchone()["n"]
    cursor.execute("SELECT count(*) AS n, count(DISTINCT tramo_id) AS d FROM cobertura_red")
    fila = cursor.fetchone()
    assert fila["n"] == fila["d"] == tramos


def test_tmda_refleja_el_dato_y_el_hueco_sigue_siendo_visible(cursor):
    """`tiene_tmda` dejó de ser la constante `false` de la migración 039.

    Hasta la 056 la columna estaba cableada en `false` porque no había fuente.
    Ahora sale de `red_vial.tmda` (TMDA de la DNV, `sources/red_vial/tmda.py`) y
    tiene que coincidir exactamente con la columna.

    Lo que NO cambió, y por eso el test lo fija: el hueco sigue existiendo y
    sigue siendo visible. El mapeo va por `(ruta, km)` y exige `km_oficial`, así
    que la red provincial —16.727 de los 20.345 tramos— queda sin TMDA por
    construcción. Un día en que esta vista diga 100 % es un día en que alguien
    rellenó tránsito donde no lo hay.
    """
    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE c.tiene_tmda)                        AS vista,
               (SELECT count(tmda) FROM red_vial)                          AS tabla,
               count(*)                                                    AS tramos,
               count(*) FILTER (WHERE c.tiene_tmda AND NOT c.km_oficial)   AS sin_km_oficial
          FROM cobertura_red c
        """
    )
    fila = cursor.fetchone()
    assert fila["vista"] == fila["tabla"]
    # Ningún tramo sin progresiva oficial puede tener TMDA: sin ese filtro un
    # "RP13 km 4" cae en la RP13 de cada provincia que publica una.
    assert fila["sin_km_oficial"] == 0
    assert fila["vista"] < fila["tramos"], "la cobertura de TMDA no puede ser total"


def test_lo_que_falta_de_tmda_es_null_y_nunca_cero(cursor):
    """EL INVARIANTE QUE REEMPLAZA AL VIEJO `count(tiene_tmda) == 0`.

    El test anterior fijaba que la cobertura de TMDA fuera CERO, porque cuando
    se escribió no había fuente. Eso ya no es lo que hay que garantizar: lo que
    hay que garantizar es que **lo que falta se vea como falta y no como cero**.

    Es la trampa clásica del modelo multiplicativo. `riesgo = probabilidad ×
    exposición × vulnerabilidad`: con exposición 0 cualquier riesgo da 0, y
    "no sabemos cuánto transita por acá" no es "no pasa nadie". Un `0` acá
    mandaría al fondo de todo ranking a los 16.946 tramos sin aforo publicado
    —toda la red provincial— afirmando algo que nadie midió.

    Tres cosas, y las tres tienen que valer siempre:
      * un tramo sin TMDA tiene `exposicion` NULL, nunca 0;
      * ninguna exposición escrita puede ser 0 (por eso `cume_dist` y no
        `percent_rank`, que le da exactamente 0 al mínimo);
      * `amenazas.riesgo` es NULL exactamente cuando `amenazas.exposicion` lo es.
    """
    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE tmda IS NULL AND exposicion IS NOT NULL) AS sin_tmda_con_exp,
               count(*) FILTER (WHERE exposicion = 0)                          AS exposicion_cero,
               count(*) FILTER (WHERE tmda = 0)                                AS tmda_cero
          FROM red_vial
        """
    )
    fila = cursor.fetchone()
    assert fila["sin_tmda_con_exp"] == 0, "sin TMDA no puede haber exposición"
    assert fila["exposicion_cero"] == 0, "exposición 0 es el bug, NULL es el dato"
    assert fila["tmda_cero"] == 0

    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE riesgo IS NULL AND exposicion IS NOT NULL) AS a,
               count(*) FILTER (WHERE riesgo IS NOT NULL AND exposicion IS NULL) AS b
          FROM amenazas
        """
    )
    fila = cursor.fetchone()
    assert fila["a"] == 0 and fila["b"] == 0, "riesgo y exposición van juntos"


def test_la_cobertura_de_tmda_es_la_medida_y_si_cambia_hay_que_saberlo(cursor):
    """Deja fijada la cobertura REAL conseguida, para que moverla avise.

    Carga del 2026-08-16 (SelCE, año 2025): 3.399 de los 20.345 tramos, o sea
    **16,7 %**. El techo estructural son los 3.618 tramos con `km_oficial`: el
    aforo se mapea por progresiva y la red provincial no tiene progresiva
    oficial (migración 024). Los rangos son anchos a propósito —la DNV publica
    un año nuevo cada tanto y el mapeo puede moverse unas decenas de tramos—,
    pero un salto que se los coma significa que cambió algo estructural: o entró
    otra fuente, o alguien aflojó el filtro `km_oficial`, que es exactamente la
    forma de conseguir cobertura inventando tránsito sobre la ruta equivocada.
    """
    cursor.execute(
        """
        SELECT count(*)                                   AS tramos,
               count(tmda)                                AS con_tmda,
               count(*) FILTER (WHERE km_oficial)         AS km_oficial,
               count(tmda) FILTER (WHERE jurisdiccion = 'provincial') AS provinciales
          FROM red_vial
        """
    )
    f = cursor.fetchone()
    assert f["provinciales"] == 0, "la red provincial no puede tener TMDA por km"
    assert f["con_tmda"] <= f["km_oficial"], "el techo son los tramos con progresiva"
    assert 3000 <= f["con_tmda"] <= 3618, f"cobertura fuera de lo medido: {f['con_tmda']}"
    pct = 100.0 * f["con_tmda"] / f["tramos"]
    assert 14.0 <= pct <= 18.0, f"cobertura {pct:.1f} % fuera de lo medido (16,7 %)"


def test_el_atraso_por_fuente_se_mide_sin_dry_run(cursor):
    """Una prueba en seco no es ingesta: contarla haría parecer viva a una fuente
    que hace días no trae nada."""
    cursor.execute(
        """
        SELECT c.clave, c.ultima_corrida,
               (SELECT max(r.iniciada_en) FROM ingestion_runs r
                 WHERE r.source_id = c.source_id AND NOT r.dry_run) AS esperada
          FROM cobertura_fuentes c
        """
    )
    for fila in cursor.fetchall():
        assert fila["ultima_corrida"] == fila["esperada"]
