"""Cerrar un tramo que dejó de tener señal (A-4, 2026-08-19).

`amenazas` es un REGISTRO DE CAMBIOS que se lee por la última fila. Hasta este
arreglo, un tramo que salía del cálculo —porque el evento que lo sostenía pasó
a `vencido`— no escribía nada, y su última fila (CRITICAL, probabilidad 1,00,
`forzada_por_cierre`) quedaba vigente para siempre. El heartbeat tampoco lo
corregía: también exige que el tramo se evalúe. Medido el 19/08: **126 filas
vigentes CRITICAL forzadas por cierre sobre 26 tramos y 13 eventos ya
`vencido`**; el tramo 8504 (RP214) llevaba 28 h en CRITICAL con el evento
106696 cerrado.

Lo que estos tests fijan es que la fila de cierre **no es una amenaza**: es la
afirmación de que ya no hay ninguna, y tiene que poder distinguirse de una
amenaza real de probabilidad baja. Por eso `composicion` en NULL, `senales` en
`{}`, cero filas de evidencia y el motivo en un vocabulario cerrado.

Los que tocan Postgres usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    CIERRE_SIN_SENAL,
    MOTIVOS_CIERRE,
    _persistir,
    _ultimas_no_info,
    amenaza_de_cierre,
    cambio_significativo,
    cargar_reglas,
    hash_reglas_contenido,
)

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)

# Una ventana que no existe en la configuración real, para que los tests que
# escriben en `amenazas` no se crucen con las filas que el scheduler produce
# cada 30 min mientras la suite corre. El rollback del fixture las borra igual;
# esto evita además que las lecturas vean datos ajenos al caso.
VENTANA_DE_PRUEBA = 999


@pytest.fixture()
def cfg():
    return cargar_reglas()


def anterior(estado: str = "CRITICAL", **kwargs) -> dict:
    base = {
        "tramo_id": 1,
        "estado": estado,
        "probabilidad": 1.0,
        "calculado_en": AHORA - timedelta(hours=28),
        "hasta": AHORA - timedelta(hours=22),
        "forzada_por_cierre": True,
    }
    return base | kwargs


# ---------------------------------------------------------------------------
# La forma de la fila de cierre
# ---------------------------------------------------------------------------


def test_la_fila_de_cierre_no_afirma_ninguna_amenaza():
    cierre = amenaza_de_cierre(1, 6, AHORA, anterior())
    assert cierre.estado == "INFO"
    assert cierre.probabilidad == 0.0
    assert cierre.senales == {}
    assert cierre.aportes == []
    assert cierre.lecturas == []
    assert cierre.forzada_por_cierre is False
    # `exposicion`/`riesgo` en NULL: un tramo sin amenaza no tiene riesgo que
    # priorizar, y el CHECK de la 059 exige que los dos vayan juntos.
    assert cierre.exposicion is None and cierre.riesgo is None
    # Nadie evaluó la cobertura de esta fila. `None` no es `False`.
    assert cierre.cobertura_degradada is None


def test_la_fila_de_cierre_no_inventa_una_composicion():
    """Sin señales no hay de qué esté hecha: NULL, no uno de los cuatro valores.

    Decir `mixta` o `solo_juicio_propio` sería afirmar algo sobre una amenaza
    que no existe, y esos cuatro valores son justamente los que se cuentan para
    saber cuánto de la red se apoya en criterio propio.
    """
    cierre = amenaza_de_cierre(1, 6, AHORA, anterior())
    assert cierre.composicion is None


def test_la_fila_de_cierre_declara_por_que_existe_y_que_cerro():
    """Cerrar un CRITICAL forzado por autoridad y cerrar un WATCH del modelo no
    son el mismo hecho: la fila tiene que decir cuál de los dos fue."""
    cierre = amenaza_de_cierre(1, 6, AHORA, anterior())
    detalle = cierre.procedencia["cierre"]
    assert detalle["motivo"] == CIERRE_SIN_SENAL
    assert detalle["motivo"] in MOTIVOS_CIERRE
    assert detalle["estado_anterior"] == "CRITICAL"
    assert detalle["probabilidad_anterior"] == 1.0
    assert detalle["forzada_por_cierre_anterior"] is True
    assert detalle["horas_sin_evaluar"] == 28.0


def test_la_ventana_de_la_fila_de_cierre_es_la_de_ahora():
    """No se hereda la ventana vieja: la afirmación 'no hay señal' es de ahora."""
    cierre = amenaza_de_cierre(1, 12, AHORA, anterior())
    assert cierre.desde == AHORA
    assert cierre.hasta == AHORA + timedelta(hours=12)


def test_la_fila_de_cierre_pasa_el_filtro_de_cambio_significativo(cfg):
    """Va por la misma puerta que las demás y no por un atajo.

    Si `cambio_significativo` la rechazara, el arreglo entero no escribiría
    nada. Pasa porque el estado cambia de no-INFO a INFO, que es exactamente el
    cambio que hay que registrar.
    """
    previa = {
        "estado": "CRITICAL",
        "probabilidad": 1.0,
        "calculado_en": AHORA - timedelta(hours=28),
        "riesgo": None,
        "composicion": "solo_origen_oficial",
        "cobertura_degradada": "false",
    }
    assert cambio_significativo(previa, amenaza_de_cierre(1, 6, AHORA, anterior()), AHORA, cfg)


def test_no_se_cierra_dos_veces_el_mismo_tramo(cfg):
    """Después de cerrar, la última fila ya es INFO y no hay nada que cerrar.

    Es lo que impide que el arreglo se convierta en una fila por corrida y por
    tramo: `_ultimas_no_info` sólo devuelve tramos cuya fila MÁS NUEVA no es
    INFO, así que un tramo cerrado sale del conjunto en la corrida siguiente.
    """
    cierre = amenaza_de_cierre(1, 6, AHORA, anterior())
    previa_ya_cerrada = {
        "estado": "INFO",
        "probabilidad": 0.0,
        "calculado_en": AHORA - timedelta(minutes=30),
        "riesgo": None,
        "composicion": None,
        "cobertura_degradada": None,
    }
    assert not cambio_significativo(previa_ya_cerrada, cierre, AHORA, cfg)


# ---------------------------------------------------------------------------
# Contra Postgres
# ---------------------------------------------------------------------------


def _tramo(cur) -> int:
    cur.execute("SELECT id FROM red_vial ORDER BY id LIMIT 1")
    fila = cur.fetchone()
    if fila is None:
        pytest.skip("red_vial vacía")
    return fila["id"]


def _insertar(cur, tramo_id: int, estado: str, calculado_en: datetime, prob: float):
    cur.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, forzada_por_cierre, senales,
                              version_reglas)
        VALUES (%s, %s, %s, %s, %s + interval '6 hours', %s, %s::estado_amenaza,
                false, '{}'::jsonb, 'test')
        """,
        (tramo_id, VENTANA_DE_PRUEBA, calculado_en, calculado_en, calculado_en,
         prob, estado),
    )


def test_ultimas_no_info_mira_la_fila_mas_nueva_y_no_el_historico(cursor):
    tramo = _tramo(cursor)
    _insertar(cursor, tramo, "CRITICAL", AHORA - timedelta(hours=3), 1.0)
    assert _ultimas_no_info(cursor, VENTANA_DE_PRUEBA).get(tramo) is not None

    # Una INFO más nueva encima: el tramo ya está cerrado.
    _insertar(cursor, tramo, "INFO", AHORA - timedelta(hours=1), 0.0)
    assert _ultimas_no_info(cursor, VENTANA_DE_PRUEBA).get(tramo) is None

    # Y una no-INFO más nueva todavía lo vuelve a poner en el conjunto.
    _insertar(cursor, tramo, "WATCH", AHORA, 0.5)
    devuelto = _ultimas_no_info(cursor, VENTANA_DE_PRUEBA)[tramo]
    assert devuelto["estado"] == "WATCH"


def test_la_fila_de_cierre_se_escribe_y_no_deja_evidencia(cursor, cfg):
    """El INSERT real: `composicion` NULL pasa el CHECK del vocabulario, la
    probabilidad 0 pasa el de rango, y `amenaza_evidencia` queda intacta.

    Lo último no es un detalle: la evidencia de una amenaza es lo que la
    sostiene, y una ausencia no está sostenida por nada. Escribirle una fila
    sería inventar un negativo observado, que es exactamente la distinción que
    el catálogo de impactos y el Brier no pueden perder.
    """
    tramo = _tramo(cursor)
    _insertar(cursor, tramo, "CRITICAL", AHORA - timedelta(hours=28), 1.0)
    previa = _ultimas_no_info(cursor, VENTANA_DE_PRUEBA)[tramo]

    cursor.execute("SELECT count(*) AS n FROM amenaza_evidencia")
    evidencia_antes = cursor.fetchone()["n"]

    escritas = _persistir(
        cursor,
        [amenaza_de_cierre(tramo, VENTANA_DE_PRUEBA, AHORA, previa)],
        AHORA,
        "test",
        # La 134 sumo `hash_reglas` a la firma y este test quedo llamando con la
        # vieja. Va el hash REAL de `cfg` y no un literal: lo que la columna tiene
        # que poder contestar es con que reglas se calculo esta fila.
        hash_reglas_contenido(cfg),
        cfg,
        VENTANA_DE_PRUEBA,
    )
    assert escritas == 1

    cursor.execute(
        """
        SELECT estado::text AS estado, probabilidad, senales, composicion,
               forzada_por_cierre, procedencia, cobertura_degradada, riesgo
          FROM amenazas
         WHERE tramo_id = %s AND ventana_horas = %s AND calculado_en = %s
        """,
        (tramo, VENTANA_DE_PRUEBA, AHORA),
    )
    fila = cursor.fetchone()
    assert fila["estado"] == "INFO"
    assert float(fila["probabilidad"]) == 0.0
    assert fila["senales"] == {}
    assert fila["composicion"] is None
    assert fila["forzada_por_cierre"] is False
    assert fila["cobertura_degradada"] is None
    assert fila["riesgo"] is None
    assert fila["procedencia"]["cierre"]["motivo"] == CIERRE_SIN_SENAL
    assert fila["procedencia"]["cierre"]["estado_anterior"] == "CRITICAL"

    cursor.execute("SELECT count(*) AS n FROM amenaza_evidencia")
    assert cursor.fetchone()["n"] == evidencia_antes

    # Y el tramo sale del conjunto de "hay que cerrar".
    assert _ultimas_no_info(cursor, VENTANA_DE_PRUEBA).get(tramo) is None
