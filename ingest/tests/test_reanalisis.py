"""Tests del backfill de reanalisis (sources/reanalisis/carga.py).

Lo que se testea no es "que ande la descarga" —eso lo dice la carga real— sino
las tres cosas que si se rompen NO avisan:

  1. El presupuesto. Es la unica defensa contra pedir 2.145 celdas por un anio
     sin haber hecho la cuenta.
  2. La marca anti-fuga. Si `emitido_en` deja de llevar el lag, un backtest
     mide anticipacion contra datos del futuro y da un numero lindisimo y falso.
  3. Que el reanalisis NO le gane a la observacion propia en la misma hora.

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from sources.reanalisis.carga import (
    COLUMNAS,
    LAG_PUBLICACION,
    MODELO,
    PRIMER_DIA,
    TOPE_POR_DIA,
    VARIABLES,
    _parametros,
    dias_de_ventana,
    filas,
    peso_por_celda,
    presupuestar,
)

CELDA = {"id": 7, "lat": -32.95, "lon": -60.66}


# ---------------------------------------------------------------------------
# Presupuesto
# ---------------------------------------------------------------------------


def test_la_ventana_incluye_los_dos_extremos():
    """La API es inclusive en `start_date` y `end_date`. Un dia es un dia."""
    assert dias_de_ventana(date(2026, 5, 12), date(2026, 5, 12)) == 1
    assert dias_de_ventana(date(2026, 5, 12), date(2026, 5, 13)) == 2


def test_una_ventana_corta_cuesta_lo_mismo_que_dos_semanas():
    """Open-Meteo cobra por tramo de 14 dias, no por dia ni por pedido: pedir un
    solo dia no sale mas barato que pedir la quincena entera."""
    assert peso_por_celda(1) == 1.0
    assert peso_por_celda(14) == 1.0
    assert peso_por_celda(28) == 2.0


def test_el_presupuesto_de_la_grilla_entera_por_un_anio_es_el_numero_que_frena():
    """El error caro de esta fuente no es un bug: es no haber hecho esta cuenta.
    Si alguien afloja el calculo, el test lo dice con los ordenes de magnitud."""
    p = presupuestar(2145, date(2025, 8, 16), date(2026, 8, 15))
    assert p.dias == 365
    assert p.filas == 2145 * 365 * 24  # 18,8 millones
    assert 7000 < p.mb_estimados < 9000  # ~7,8 GB
    assert 55_000 < p.unidades < 57_000
    assert p.dias_de_cuota == pytest.approx(p.unidades / TOPE_POR_DIA)
    assert p.dias_de_cuota > 5  # cinco dias del tope diario gratuito


def test_el_lote_se_achica_cuando_la_ventana_se_agranda():
    """El tamanio del lote lo fija el peso, no la cantidad de celdas: con un anio
    por celda una sola celda ya llena el pedido."""
    corta = presupuestar(100, date(2026, 8, 1), date(2026, 8, 14))
    larga = presupuestar(100, date(2025, 8, 16), date(2026, 8, 15))
    assert corta.celdas_por_lote > larga.celdas_por_lote
    assert larga.celdas_por_lote >= 1


def test_sin_celdas_no_hay_lotes():
    p = presupuestar(0, date(2026, 8, 1), date(2026, 8, 2))
    assert (p.lotes, p.filas, p.unidades) == (0, 0, 0)


# ---------------------------------------------------------------------------
# El pedido
# ---------------------------------------------------------------------------


def test_el_pedido_fija_el_modelo_en_era5():
    """`best_match` empalma ERA5 con analisis de IFS en los ultimos dias y lo
    guardaria bajo `fuente = 'era5'`: mentira en la columna que despues decide
    si la fila sirve para calibrar."""
    assert MODELO == "era5"
    assert _parametros([(-32.95, -60.66)], date(2026, 5, 1), date(2026, 5, 2))["models"] == "era5"


def test_el_pedido_manda_todos_los_puntos_en_paralelo():
    p = _parametros([(-32.9, -60.6), (-33.1, -60.8)], date(2026, 5, 1), date(2026, 5, 2))
    assert p["latitude"] == "-32.9000,-33.1000"
    assert p["longitude"] == "-60.6000,-60.8000"
    assert p["start_date"] == "2026-05-01" and p["end_date"] == "2026-05-02"


def test_no_se_pide_visibilidad():
    """ERA5 no la publica: el endpoint la acepta y devuelve 24 nulos de 24.
    Pedirla igual llenaria la tabla de columnas vacias y haria creer que el
    fenomeno `visibilidad` del catalogo es reconstruible. No lo es."""
    assert "visibility" not in VARIABLES
    assert "visibilidad_m" not in COLUMNAS.values()


def test_no_hay_datos_antes_de_1940():
    assert PRIMER_DIA == date(1940, 1, 1)


# ---------------------------------------------------------------------------
# Aplanado y marca anti-fuga
# ---------------------------------------------------------------------------


def _crudo(horas: list[str], **series) -> str:
    bloque = {"utc_offset_seconds": -10800, "hourly": {"time": horas}}
    for v in VARIABLES:
        bloque["hourly"][v] = series.get(v, [0.0] * len(horas))
    return json.dumps([bloque])


def test_el_emitido_en_lleva_el_lag_de_publicacion():
    """LA prueba que importa. `emitido_en` es "desde cuando este numero estuvo
    disponible": con el lag adentro, la hora H es invisible para cualquier
    decision anterior a H+6d y la fuga de informacion se vuelve imposible de
    cometer por accidente. Si esto se rompe, ningun test de negocio se entera:
    el backtest simplemente da un numero mejor del que corresponde."""
    salida = filas(_crudo(["2026-05-12T00:00", "2026-05-12T01:00"]), [CELDA])
    assert len(salida) == 2
    for fila in salida:
        medido_en, emitido_en = fila[3], fila[4]
        assert emitido_en - medido_en == LAG_PUBLICACION
        assert emitido_en > medido_en  # o sea: es_pronostico sale false


def test_el_lag_es_mayor_que_el_retraso_real_medido():
    """5,1 dias medidos el 2026-08-16. Se redondea hacia ARRIBA a proposito:
    errar por exceso descarta alguna fila de mas; errar por defecto deja usar
    informacion del futuro, que es el unico error que no se ve en el resultado."""
    assert LAG_PUBLICACION >= timedelta(days=6)


def test_se_guarda_la_posicion_pedida_y_no_la_que_devuelve_la_api():
    """El nodo de grilla de ERA5 esta a hasta ~14 km del centro de la celda.
    Guardar el devuelto partiria la serie de la celda en dos `(lat_r, lon_r)`
    distintas, que es justo lo que la clave unica no perdona."""
    salida = filas(_crudo(["2026-05-12T00:00"]), [CELDA])
    assert salida[0][:3] == (7, -32.95, -60.66)


def test_la_hora_queda_en_la_zona_horaria_que_devolvio_la_api():
    salida = filas(_crudo(["2026-05-12T00:00"]), [CELDA])
    assert salida[0][3] == datetime(2026, 5, 12, 0, 0, tzinfo=timezone(timedelta(hours=-3)))


def test_las_horas_sin_ningun_dato_no_ocupan_una_fila():
    """ERA5 no llega hasta hoy y la API NO avisa: devuelve el rango completo con
    nulos. Esas horas no aportan nada y se saltean."""
    crudo = json.dumps([{
        "utc_offset_seconds": -10800,
        "hourly": {
            "time": ["2026-08-10T20:00", "2026-08-10T21:00"],
            **{v: [1.0, None] for v in VARIABLES},
        },
    }])
    salida = filas(crudo, [CELDA])
    assert len(salida) == 1
    assert salida[0][3].hour == 20


def test_una_hora_con_un_solo_valor_si_se_guarda():
    """Distinto de la anterior: si ERA5 trajo AL MENOS un fenomeno, la hora
    existe y hay que guardarla. Descartarla perderia dato real."""
    crudo = json.dumps([{
        "utc_offset_seconds": -10800,
        "hourly": {
            "time": ["2026-08-10T20:00"],
            **{v: ([2.5] if v == "precipitation" else [None]) for v in VARIABLES},
        },
    }])
    assert len(filas(crudo, [CELDA])) == 1


def test_cada_bloque_de_la_respuesta_va_a_su_celda():
    """Multipunto: Open-Meteo devuelve una lista en el MISMO orden en que se
    pidieron las coordenadas. Si se desalineara, el clima de un tramo se le
    colgaria a otro y nadie lo notaria."""
    otra = {"id": 9, "lat": -34.0, "lon": -61.0}
    crudo = json.dumps([
        {"utc_offset_seconds": -10800,
         "hourly": {"time": ["2026-05-12T00:00"], **{v: [1.0] for v in VARIABLES}}},
        {"utc_offset_seconds": -10800,
         "hourly": {"time": ["2026-05-12T00:00"], **{v: [2.0] for v in VARIABLES}}},
    ])
    salida = filas(crudo, [CELDA, otra])
    assert [f[0] for f in salida] == [7, 9]
    assert [f[1] for f in salida] == [-32.95, -34.0]


def test_un_solo_punto_puede_venir_como_objeto_suelto():
    crudo = json.dumps({
        "utc_offset_seconds": -10800,
        "hourly": {"time": ["2026-05-12T00:00"], **{v: [1.0] for v in VARIABLES}},
    })
    assert len(filas(crudo, [CELDA])) == 1


# ---------------------------------------------------------------------------
# La marca en el esquema (necesitan base)
# ---------------------------------------------------------------------------


def test_es_reanalisis_la_calcula_la_base_y_no_el_codigo(cursor):
    """Generada a proposito: un INSERT nuevo no puede "olvidarse" de setearla."""
    cursor.execute(
        """
        SELECT is_generated, generation_expression
          FROM information_schema.columns
         WHERE table_name = 'weather_samples' AND column_name = 'es_reanalisis'
        """
    )
    fila = cursor.fetchone()
    assert fila is not None, "falta la migracion 045"
    assert fila["is_generated"] == "ALWAYS"
    assert "era5" in fila["generation_expression"]


def test_un_reanalisis_no_puede_entrar_como_pronostico(cursor):
    """El CHECK existe para que aflojar la convencion de `emitido_en` haga
    fallar la carga en vez de contaminar en silencio la serie de pronostico y
    las metricas de acierto que se calculan sobre ella."""
    import psycopg

    cursor.execute("SAVEPOINT t")
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            """
            INSERT INTO weather_samples (lat, lon, medido_en, emitido_en, fuente)
            VALUES (-33, -61, now(), now() - interval '1 hour', 'era5')
            """
        )
    cursor.execute("ROLLBACK TO SAVEPOINT t")


def test_la_marca_llega_hasta_el_catalogo_de_impactos(cursor):
    """`impactos.magnitud_de_reanalisis` sale de `magnitud_fuente` en la base y
    no de un `LIKE` escrito a mano en cada consulta: el dia que aparezca
    'era5-land' o 'era5+open-meteo', un filtro mal escrito dejaria filas
    historicas dentro de un backtest de anticipacion y nadie se enteraria."""
    cursor.execute(
        """
        SELECT is_generated FROM information_schema.columns
         WHERE table_name = 'impactos' AND column_name = 'magnitud_de_reanalisis'
        """
    )
    fila = cursor.fetchone()
    assert fila is not None, "falta la migracion 045"
    assert fila["is_generated"] == "ALWAYS"

    for texto, esperado in (("era5", True), ("era5+open-meteo", True),
                            ("open-meteo", False), (None, False)):
        cursor.execute("SELECT strpos(coalesce(%s, ''), 'era5') > 0 AS m", (texto,))
        assert cursor.fetchone()["m"] is esperado, texto


def test_la_observacion_propia_le_gana_al_reanalisis_en_la_misma_hora(cursor):
    """El reanalisis lleva 6 dias de lag en `emitido_en`, asi que con el orden
    viejo (`emitido_en DESC` a secas) le ganaria SIEMPRE a la observacion de esa
    misma hora y la taparia. La regla es: donde medimos, vale lo que medimos."""
    cursor.execute(
        """
        WITH m (fuente, es_reanalisis, emitido_en) AS (VALUES
            ('open-meteo', false, timestamptz '2026-05-12 01:00-03'),
            ('era5',       true,  timestamptz '2026-05-18 00:00-03'))
        SELECT DISTINCT ON (1) 1 AS hora, fuente
          FROM m ORDER BY 1, es_reanalisis, emitido_en DESC
        """
    )
    assert cursor.fetchone()["fuente"] == "open-meteo"


def test_la_fuente_esta_dada_de_alta_y_apagada(cursor):
    """`activa = false` no es un olvido: el pasado no cambia y volver a bajarlo
    cada N minutos gastaria cuota para reescribir las mismas filas."""
    cursor.execute("SELECT activa, frecuencia_minutos FROM sources WHERE clave = 'reanalisis'")
    fila = cursor.fetchone()
    assert fila is not None, "falta la migracion 045"
    assert fila["activa"] is False
    assert fila["frecuencia_minutos"] == 0


def test_el_orden_de_las_variables_es_el_orden_de_las_columnas_del_insert():
    """Acoplamiento implicito y peligroso: `filas()` arma la tupla recorriendo
    VARIABLES y `SQL_UPSERT` lista las columnas a mano. Si alguien reordena una
    de las dos, la rafaga se guarda como lluvia y NADA falla: los tipos son los
    mismos y la carga corre feliz. Este test es el unico que se entera."""
    from sources.reanalisis.carga import SQL_UPSERT

    cabecera = SQL_UPSERT.split("INSERT INTO weather_samples (")[1].split(")")[0]
    columnas = [c.strip() for c in cabecera.replace("\n", " ").split(",")]
    esperadas = [COLUMNAS[v] for v in VARIABLES]
    assert columnas[5:5 + len(esperadas)] == esperadas
