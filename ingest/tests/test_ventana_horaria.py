"""Ventana horaria de las fuentes y su efecto sobre `atraso_ciclos` (migración 073).

`cobertura_fuentes.atraso_ciclos` dividía el tiempo de RELOJ desde la última
corrida por la frecuencia declarada, y esa cuenta asume que toda fuente corre
24×7. `tomtom` corre 05–21 ART: a las 05 h de un martes, con su última corrida
a las 18:36 del lunes, daba **3,51 ciclos** sin estar atrasada un solo minuto —
por encima del tope de 3 de `cobertura.atraso_maximo_ciclos`, o sea que la
marca `amenazas.cobertura_degradada` (migración 072) ya se estaba prendiendo
sobre una fuente sana.

Lo que se prueba acá:

* que el tiempo fuera de la ventana NO cuenta como atraso;
* que las 30 fuentes SIN ventana siguen dando exactamente el mismo número que
  antes (la rama sin ventana es la resta de siempre y nada más);
* que el horario vive en la BASE y no en Python, cruzando la fila de `tomtom`
  contra la constante del módulo para que las dos copias no se separen en
  silencio.

Los tests que tocan la base usan el fixture `cursor`, que hace rollback. Como
`now()` es el `transaction_timestamp`, es constante durante toda la
transacción: las ventanas se construyen relativas a él y el resultado es
determinista a cualquier hora del día.
"""

from __future__ import annotations

from datetime import time

import pytest

TZ = "America/Argentina/Buenos_Aires"


def _minutos(cur, desde, hasta, ventana_desde, ventana_hasta) -> float:
    cur.execute(
        "SELECT minutos_habiles(%s::timestamptz, %s::timestamptz, %s::time, %s::time, %s)"
        " AS minutos",
        (desde, hasta, ventana_desde, ventana_hasta, TZ),
    )
    return float(cur.fetchone()["minutos"])


def _dentro(cur, momento, ventana_desde, ventana_hasta) -> bool:
    cur.execute(
        "SELECT dentro_de_ventana(%s::timestamptz, %s::time, %s::time, %s) AS toca",
        (momento, ventana_desde, ventana_hasta, TZ),
    )
    return cur.fetchone()["toca"]


# ---------------------------------------------------------------------------
# NO REGRESIÓN: sin ventana, la cuenta es la de siempre
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "desde,hasta,esperado",
    [
        ("2026-08-16 18:36:00-03", "2026-08-17 03:00:00-03", 504.0),   # 8 h 24 min
        ("2026-08-17 02:00:00-03", "2026-08-17 02:30:00-03", 30.0),
        ("2026-08-10 00:00:00-03", "2026-08-17 00:00:00-03", 7 * 24 * 60.0),
    ],
)
def test_sin_ventana_es_la_resta_de_reloj_de_siempre(cursor, desde, hasta, esperado):
    """La rama sin ventana tiene que ser byte por byte la fórmula de la 039.

    Son 30 de las 31 fuentes: si esto se movía, la migración cambiaba la
    métrica de toda la tabla para arreglar una sola fuente.
    """
    assert _minutos(cursor, desde, hasta, None, None) == pytest.approx(esperado)


def test_sin_ventana_la_vista_no_cambia_ni_un_decimal(cursor):
    """Para las fuentes sin ventana, la vista tiene que dar EXACTAMENTE lo de antes.

    Se compara contra la fórmula literal de la migración 039 —tiempo de reloj
    dividido frecuencia, redondeado a 2— evaluada en la misma transacción, así
    que `now()` es el mismo instante en las dos y la igualdad es exacta, no
    aproximada. Es la no-regresión que importa: son 30 de las 31 fuentes.
    """
    cursor.execute(
        """SELECT clave, atraso_min, atraso_habil_min, atraso_ciclos,
                  round((extract(epoch FROM (now() - ultima_corrida)) / 60)::numeric
                        / frecuencia_minutos, 2) AS formula_039
             FROM cobertura_fuentes
            WHERE ventana_desde IS NULL
              AND ultima_corrida IS NOT NULL
              AND frecuencia_minutos > 0"""
    )
    filas = cursor.fetchall()
    assert filas, "no hay fuentes sin ventana con corridas: el test no probó nada"
    for f in filas:
        assert f["atraso_habil_min"] == f["atraso_min"], f["clave"]
        assert f["atraso_ciclos"] == f["formula_039"], f["clave"]


# ---------------------------------------------------------------------------
# EL ARREGLO: fuera de la ventana no se acumula atraso
# ---------------------------------------------------------------------------
def test_el_caso_tomtom_de_las_tres_de_la_manana(cursor):
    """El caso que motivó la migración, con los números reales.

    Última corrida 18:36 del lunes, ventana 05–21. A las 03 h del martes lo
    único hábil que pasó son los 144 min que quedaban de ventana el lunes: la
    fuente no perdió ni una corrida.
    """
    minutos = _minutos(
        cursor, "2026-08-16 18:36:00-03", "2026-08-17 03:00:00-03", time(5), time(21)
    )
    assert minutos == pytest.approx(144.0)
    assert minutos / 180 == pytest.approx(0.8)  # ciclos, contra 2,80 de reloj


def test_a_las_cinco_de_la_manana_recien_empieza_a_correr_el_reloj(cursor):
    """05:07 del martes: los 144 min de ayer más los 7 de hoy."""
    minutos = _minutos(
        cursor, "2026-08-16 18:36:00-03", "2026-08-17 05:07:00-03", time(5), time(21)
    )
    assert minutos == pytest.approx(151.0)


def test_intervalo_entero_fuera_de_la_ventana_da_cero(cursor):
    assert _minutos(
        cursor, "2026-08-17 22:00:00-03", "2026-08-18 04:00:00-03", time(5), time(21)
    ) == pytest.approx(0.0)


def test_intervalo_entero_dentro_de_la_ventana_no_descuenta_nada(cursor):
    assert _minutos(
        cursor, "2026-08-17 09:00:00-03", "2026-08-17 12:30:00-03", time(5), time(21)
    ) == pytest.approx(210.0)


def test_varios_dias_suman_una_ventana_entera_por_dia(cursor):
    """20:00 del lunes a las 06:00 del miércoles con ventana 05–21.

    60 min del lunes + los 960 del martes entero + 60 del miércoles = 1080.
    """
    assert _minutos(
        cursor, "2026-08-17 20:00:00-03", "2026-08-19 06:00:00-03", time(5), time(21)
    ) == pytest.approx(60 + 16 * 60 + 60)


def test_ventana_que_cruza_la_medianoche(cursor):
    """22:00–06:00: la ventana de una fuente que sólo tuviera sentido de noche.

    De 20:00 a 03:00 son hábiles las 5 h desde las 22 en adelante. Que esto
    funcione es lo que hace que la ventana sea un dato y no el horario de
    `tomtom` disfrazado.
    """
    assert _minutos(
        cursor, "2026-08-17 20:00:00-03", "2026-08-18 03:00:00-03", time(22), time(6)
    ) == pytest.approx(5 * 60)


def test_intervalo_invertido_o_vacio_da_cero(cursor):
    assert _minutos(
        cursor, "2026-08-17 12:00:00-03", "2026-08-17 12:00:00-03", time(5), time(21)
    ) == pytest.approx(0.0)
    assert _minutos(
        cursor, "2026-08-17 12:00:00-03", "2026-08-17 09:00:00-03", None, None
    ) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# BORDES DE `dentro_de_ventana`
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "momento,esperado",
    [
        ("2026-08-17 04:59:59-03", False),
        ("2026-08-17 05:00:00-03", True),   # desde es inclusive
        ("2026-08-17 20:59:59-03", True),
        ("2026-08-17 21:00:00-03", False),  # hasta es exclusive
    ],
)
def test_bordes_de_la_ventana(cursor, momento, esperado):
    assert _dentro(cursor, momento, time(5), time(21)) is esperado


def test_sin_ventana_siempre_le_toca(cursor):
    assert _dentro(cursor, "2026-08-17 03:00:00-03", None, None) is True


@pytest.mark.parametrize(
    "momento,esperado",
    [
        ("2026-08-17 23:00:00-03", True),
        ("2026-08-17 03:00:00-03", True),
        ("2026-08-17 12:00:00-03", False),
    ],
)
def test_bordes_de_una_ventana_que_cruza_la_medianoche(cursor, momento, esperado):
    assert _dentro(cursor, momento, time(22), time(6)) is esperado


# ---------------------------------------------------------------------------
# LA VISTA, DE PUNTA A PUNTA
# ---------------------------------------------------------------------------
def _fuente_de_prueba(cur, clave: str, ventana_desde, ventana_hasta) -> int:
    cur.execute(
        """INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                                frecuencia_minutos, activa, linaje_raiz,
                                ventana_desde, ventana_hasta)
           VALUES (%s, %s, 'api', 'oficial', 60, true, 'test',
                   %s::time, %s::time)
        RETURNING id""",
        (clave, f"fuente de prueba {clave}", ventana_desde, ventana_hasta),
    )
    source_id = cur.fetchone()["id"]
    cur.execute(
        """INSERT INTO ingestion_runs (source_id, iniciada_en, estado, dry_run)
           VALUES (%s, now() - interval '90 minutes', 'ok', false)""",
        (source_id,),
    )
    return source_id


def _ciclos(cur, clave: str):
    cur.execute(
        "SELECT atraso_min, atraso_habil_min, atraso_ciclos, en_ventana"
        "  FROM cobertura_fuentes WHERE clave = %s",
        (clave,),
    )
    return cur.fetchone()


def test_la_vista_no_marca_atraso_fuera_de_la_ventana(cursor):
    """Fuente con ventana consultada FUERA de ella: 90 min de reloj, 0 de atraso.

    La ventana se arma relativa a `now()` —la hora que viene dentro de una hora
    y se cierra dentro de dos— así que el test da lo mismo a las 3 de la mañana
    que al mediodía. La gemela sin ventana es el control: 90 min / 60 = 1,5.
    """
    cursor.execute(
        f"""SELECT ((now() AT TIME ZONE '{TZ}') + interval '1 hour')::time AS abre,
                   ((now() AT TIME ZONE '{TZ}') + interval '2 hours')::time AS cierra"""
    )
    v = cursor.fetchone()

    _fuente_de_prueba(cursor, "_test_con_ventana", v["abre"], v["cierra"])
    _fuente_de_prueba(cursor, "_test_sin_ventana", None, None)

    con_ventana = _ciclos(cursor, "_test_con_ventana")
    sin_ventana = _ciclos(cursor, "_test_sin_ventana")

    assert con_ventana["atraso_min"] == 90
    assert con_ventana["atraso_habil_min"] == 0
    assert float(con_ventana["atraso_ciclos"]) == 0.0
    assert con_ventana["en_ventana"] is False

    assert sin_ventana["atraso_min"] == 90
    assert sin_ventana["atraso_habil_min"] == 90
    assert float(sin_ventana["atraso_ciclos"]) == 1.5
    assert sin_ventana["en_ventana"] is True


def test_la_vista_cuenta_solo_el_pedazo_habil(cursor):
    """Ventana abierta hace 30 min: de los 90 de reloj, hábiles son 30."""
    cursor.execute(
        f"""SELECT ((now() AT TIME ZONE '{TZ}') - interval '30 minutes')::time AS abre,
                   ((now() AT TIME ZONE '{TZ}') + interval '30 minutes')::time AS cierra"""
    )
    v = cursor.fetchone()

    _fuente_de_prueba(cursor, "_test_ventana_parcial", v["abre"], v["cierra"])
    fila = _ciclos(cursor, "_test_ventana_parcial")

    assert fila["atraso_min"] == 90
    assert fila["atraso_habil_min"] == 30
    assert float(fila["atraso_ciclos"]) == 0.5
    assert fila["en_ventana"] is True


def test_la_ventana_tiene_que_venir_completa_o_no_venir(cursor):
    """Media ventana no se puede interpretar: la base lo rechaza."""
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):
        _fuente_de_prueba(cursor, "_test_media_ventana", time(5), None)


# ---------------------------------------------------------------------------
# EL HORARIO VIVE EN LA BASE
# ---------------------------------------------------------------------------
def test_tomtom_declara_su_ventana_en_la_base(cursor):
    cursor.execute("SELECT ventana_desde, ventana_hasta FROM sources WHERE clave = 'tomtom'")
    fila = cursor.fetchone()
    assert fila is not None
    assert (fila["ventana_desde"], fila["ventana_hasta"]) == (time(5), time(21))


def test_la_ventana_de_la_base_y_la_del_modulo_no_se_separan(cursor):
    """Guarda contra la deriva entre las dos copias del horario.

    `sources/tomtom/fuente.py` guarda su propia ventana para proteger la cuota
    de la API cuando corre con `respetar_ventana=True`. Si alguien cambia una
    de las dos y no la otra, `atraso_ciclos` vuelve a mentir en silencio —
    exactamente el modo de falla que la migración 073 vino a cerrar. Este test
    lo convierte en un rojo.
    """
    from sources.tomtom.fuente import VENTANA_HORARIA

    cursor.execute("SELECT ventana_desde, ventana_hasta FROM sources WHERE clave = 'tomtom'")
    fila = cursor.fetchone()
    assert (fila["ventana_desde"].hour, fila["ventana_hasta"].hour) == VENTANA_HORARIA
    # El módulo razona en horas enteras; si la base pasa a 05:30 hay que
    # cambiar el módulo, no aflojar el test.
    assert fila["ventana_desde"].minute == 0
    assert fila["ventana_hasta"].minute == 0


def test_solo_las_fuentes_declaradas_tienen_ventana(cursor):
    """Hoy es una sola. Si aparece otra, que sea una decisión y no un accidente."""
    cursor.execute(
        "SELECT clave FROM sources WHERE ventana_desde IS NOT NULL ORDER BY clave"
    )
    assert [f["clave"] for f in cursor.fetchall()] == ["tomtom"]
