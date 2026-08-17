"""Tests del backtest (`core/backtest.py`).

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.backtest import (
    CONSECUENCIA_MINIMA,
    ESTADOS_AVISO,
    MOTIVOS,
    MOTIVOS_EXCLUSION,
    ORDEN_CONSECUENCIA,
    _Contador,
    _tasa,
    clasificar_verdad,
    completitud_afirmada,
    correr,
    guardar,
    revisiones_sabibles,
)

AHORA = datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Puras
# ---------------------------------------------------------------------------


def test_tasa_sin_denominador_es_none_y_no_cero():
    """0 sobre 0 no es 'nunca acierta': es 'no hay metrica'. Devolver 0.0
    afirmaria algo falso y ademas promediaria distinto."""
    assert _tasa(0, 0) is None
    assert _tasa(3, 4) == 0.75


def test_contador_agrupa_y_calcula_la_tasa():
    c = _Contador()
    c.sumar("24h", True)
    c.sumar("24h", False)
    c.sumar(None, True)
    resultado = c.resultado()
    assert resultado["24h"] == {"aciertos": 1, "total": 2, "tasa": 0.5}
    assert resultado["sin_clasificar"]["total"] == 1


def test_el_corte_de_verdad_de_campo_es_restriccion():
    """Por debajo de `restriccion` el camion pasa igual: contarlo como acierto
    inflaria la precision con hechos que no cambian ninguna decision."""
    assert CONSECUENCIA_MINIMA == "restriccion"
    assert ORDEN_CONSECUENCIA["precaucion"] < ORDEN_CONSECUENCIA["restriccion"]
    assert ORDEN_CONSECUENCIA["corte_total"] > ORDEN_CONSECUENCIA["corte_parcial"]


def test_info_no_cuenta_como_aviso():
    """INFO es la tasa base que el motor le pone a cualquier tramo: contarla
    como aviso haria que el sistema 'avise' de toda la red."""
    assert "INFO" not in ESTADOS_AVISO
    assert set(ESTADOS_AVISO) == {"WATCH", "WARNING", "CRITICAL"}


# ---------------------------------------------------------------------------
# Contra la base
# ---------------------------------------------------------------------------


def test_las_revisiones_backfill_no_son_conocimiento(cursor):
    """La regla que hace honesto un backtest. Las revisiones `backfill` las
    escribio la migracion 053 proyectando el estado de HOY hacia atras: dicen
    que a las 3 de la mañana ya sabiamos todo lo que sabemos ahora."""
    cursor.execute(
        "SELECT event_id, conocido_desde FROM event_revisiones "
        " WHERE motivo = 'backfill' LIMIT 1"
    )
    fila = cursor.fetchone()
    if fila is None:
        return  # base sin backfill: nada que probar
    instante = fila["conocido_desde"] + timedelta(hours=1)
    sin = revisiones_sabibles(cursor, [fila["event_id"]], instante)
    con = revisiones_sabibles(cursor, [fila["event_id"]], instante, incluir_backfill=True)
    assert fila["event_id"] not in sin
    assert fila["event_id"] in con


def test_correr_devuelve_los_tres_resultados_separados(cursor):
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    for clave in ("deteccion", "prediccion", "acierto"):
        assert clave in r
        assert "definicion" in r[clave]
    # Nunca se mezclan: cada uno tiene su propio denominador.
    assert r["acierto"]["total"] == r["honestidad"]["amenazas_admisibles"]
    assert r["prediccion"]["total"] == r["verdad_de_campo"]["restriccion_o_peor"]


def test_correr_reporta_cuanto_pierde_al_excluir_backfill(cursor):
    """El numero que dice cuanto del backtest es todavia ilusion."""
    honesto = correr(cursor, desde=AHORA - timedelta(days=30))
    ilusion = correr(cursor, desde=AHORA - timedelta(days=30), incluir_backfill=True)
    assert honesto["honestidad"]["amenazas_admisibles"] <= ilusion["honestidad"]["amenazas_admisibles"]
    assert honesto["honestidad"]["backfill_incluido"] is False


def test_con_poca_historia_el_resultado_es_no_calculable(cursor):
    """Un backtest que da 'no calculable' bien fundamentado es un resultado."""
    r = correr(cursor, desde=AHORA - timedelta(days=1), dias_minimos=10_000)
    assert r["calculable"] is False
    assert "dias de historia" in r["motivo_no_calculable"]


def test_la_corrida_se_persiste_aunque_no_sea_calculable(cursor):
    """La serie de intentos fallidos es lo que despues muestra a partir de que
    semana los numeros empezaron a decir algo, y no se reconstruye despues."""
    r = correr(cursor, desde=AHORA - timedelta(days=1), dias_minimos=10_000)
    id_corrida = guardar(cursor, r)
    cursor.execute(
        "SELECT calculable, motivo_no_calculable FROM backtest_corridas WHERE id = %s",
        (id_corrida,),
    )
    fila = cursor.fetchone()
    assert fila["calculable"] is False and fila["motivo_no_calculable"]


# ---------------------------------------------------------------------------
# Metricas BLOQUEADAS, no aclaradas
# ---------------------------------------------------------------------------
# Lo que se protege: que "no se puede calcular" viva en el TIPO DE RETORNO y no
# en un mensaje. Un `precision: 0.85` con una nota al pie se copia a una
# planilla sin la nota; un `None` no.


def test_los_motivos_son_enums_del_vocabulario_cerrado(cursor):
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    assert r["motivos"], "hoy no hay forma de que esto sea calculable"
    for m in r["motivos"]:
        assert m in MOTIVOS
        assert m in r["glosa_motivos"]


def test_la_metrica_bloqueada_es_none_y_no_un_numero_con_asterisco(cursor):
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    assert r["acierto"]["precision"] is None
    assert r["prediccion"]["recall"] is None
    assert r["deteccion"]["tasa"] is None
    # ...y cada bloque dice POR QUE, sin obligar a leer el motivo global.
    for bloque in ("acierto", "prediccion", "deteccion"):
        assert r[bloque]["motivos"], bloque


def test_la_cuenta_cruda_sobrevive_pero_con_el_nombre_de_lo_que_es(cursor):
    """No se esconde el número: se lo llama COTA, y en el sentido correcto.

    Con el corpus incompleto una amenaza contada como fallada pudo haber pegado
    en un impacto no registrado (la precisión real sólo puede subir), y los
    impactos que no registramos son los que no anticipamos (el recall real sólo
    puede bajar). Las dos cotas van en direcciones opuestas y por eso no se
    pueden nombrar igual.
    """
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    assert "precision_cota_inferior" in r["acierto"]
    assert "recall_cota_superior" in r["prediccion"]
    assert "tasa_cota_superior" in r["deteccion"]


def test_el_desglose_tampoco_publica_tasas_cuando_esta_bloqueado(cursor):
    """La puerta más fácil de cruzar: la métrica en None y el desglose en 0,71."""
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    for eje in ("por_ventana", "por_region", "por_estado"):
        for clave, datos in (r["acierto"].get(eje) or {}).items():
            assert datos["tasa"] is None, f"{eje}/{clave}"
            # Las cuentas crudas sí: son ciertas.
            assert datos["total"] >= 0


def test_sin_afirmacion_humana_no_hay_recall(cursor):
    """No se puede distinguir "no pasó" de "no lo registramos".

    La tabla nace vacía a propósito: nadie salió a verificar nada todavía.
    """
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    assert r["completitud_corpus"]["afirmada"] is False
    assert "completitud_del_corpus_no_afirmada" in r["prediccion"]["motivos"]


def _catalogo_de_prueba(cur, filas: int = 5) -> int:
    """Un tramo propio con `filas` impactos propios, dentro de la transacción.

    Devuelve el `tramo_id`. Todo se va con el rollback del fixture: no toca el
    catálogo real, que es la única pieza del sistema que no se puede recuperar
    después.
    """
    cur.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen, km_oficial)
        VALUES ('RNTEST-BACKTEST', 0, 10,
                ST_GeogFromText('SRID=4326;LINESTRING(-60.0 -33.0, -60.1 -33.1)'),
                'test', false)
        RETURNING id
        """
    )
    tramo = cur.fetchone()["id"]
    for i in range(filas):
        # `desde` distinto en cada fila: con `hecho_id NULL` la clave única es
        # (tramo, fenomeno, desde), así que repetirlo insertaría una sola.
        cur.execute(
            """
            INSERT INTO impactos (tramo_id, fenomeno, desde, hasta, magnitud,
                                  magnitud_unidad, consecuencia, origen)
            VALUES (%s, 'rafaga', %s, %s, 95, 'km/h', 'corte_total', 'automatico')
            """,
            (tramo, AHORA - timedelta(days=10 + i), AHORA - timedelta(days=10 + i) + timedelta(hours=2)),
        )
    return tramo


def test_la_completitud_no_se_infiere_de_que_haya_muchas_filas(cursor):
    """Aunque el catálogo tenga miles de impactos, sigue sin estar afirmado.

    El escenario es propio y las dos mitades son deliberadas.

    Antes el test contaba `impactos` de la base real y pasaba **sólo porque hoy
    hay filas**: en una base recién migrada, o el día que alguien limpie el
    catálogo, `n > 0` se cae sin que nada del código haya cambiado, y lo que el
    test dice quedaría sin verificar justamente en el caso más importante.
    Ahora las filas las escribe el test.

    Y las afirmaciones reales se borran DENTRO de la transacción (que hace
    rollback): "nadie firmó" pasa a ser parte del escenario en vez de una
    suposición sobre el estado de la base. Sin eso, el día que alguien firme una
    ventana ancha de verdad el test se vuelve rojo por un dato correcto.

    La cantidad de filas no importa —`completitud_afirmada` no las mira, que es
    exactamente lo que se está probando—: importa que haya y que igual dé False.
    """
    cursor.execute("DELETE FROM afirmaciones_completitud")
    tramo = _catalogo_de_prueba(cursor, filas=5)
    cursor.execute("SELECT count(*) AS n FROM impactos WHERE tramo_id = %s", (tramo,))
    assert cursor.fetchone()["n"] == 5
    assert completitud_afirmada(
        cursor, AHORA - timedelta(days=30), AHORA
    )["afirmada"] is False


def test_una_afirmacion_humana_que_cubre_la_ventana_desbloquea_la_completitud(cursor):
    """El rollback del fixture la borra: no queda firmada ninguna ventana real."""
    desde, hasta = AHORA - timedelta(days=3), AHORA
    cursor.execute(
        "INSERT INTO afirmaciones_completitud "
        "(desde, hasta, completo, afirmado_por, metodo) "
        "VALUES (%s, %s, true, 'sebastián', 'revisión manual de partes')",
        (desde - timedelta(days=1), hasta + timedelta(days=1)),
    )
    c = completitud_afirmada(cursor, desde, hasta)
    assert c["afirmada"] is True and c["completo"] is True
    assert c["afirmado_por"] == "sebastián"


def test_una_afirmacion_parcial_no_cubre_la_ventana(cursor):
    """Una firma sobre una semana no es una licencia sobre el trimestre."""
    desde, hasta = AHORA - timedelta(days=30), AHORA
    cursor.execute(
        "INSERT INTO afirmaciones_completitud "
        "(desde, hasta, completo, afirmado_por) VALUES (%s, %s, true, 'sebastián')",
        (AHORA - timedelta(days=7), hasta),
    )
    assert completitud_afirmada(cursor, desde, hasta)["afirmada"] is False


def test_el_sistema_no_puede_firmar_por_si_mismo(cursor):
    """Sin este CHECK, el primer script que necesite un backtest verde firma."""
    psycopg = pytest.importorskip("psycopg")
    for firmante in ("automatico", "sistema", "  BACKTEST ", ""):
        with pytest.raises((psycopg.errors.CheckViolation,)):
            cursor.execute(
                "INSERT INTO afirmaciones_completitud "
                "(desde, hasta, completo, afirmado_por) "
                "VALUES (%s, %s, true, %s)",
                (AHORA - timedelta(days=1), AHORA, firmante),
            )
        cursor.connection.rollback()


def test_una_completitud_negada_tambien_bloquea_y_con_otro_motivo(cursor):
    """"Miré y NO está completo" es distinto de "nadie miró", y se dice."""
    desde, hasta = AHORA - timedelta(days=3), AHORA
    cursor.execute(
        "INSERT INTO afirmaciones_completitud "
        "(desde, hasta, completo, afirmado_por) VALUES (%s, %s, false, 'sebastián')",
        (desde - timedelta(days=1), hasta + timedelta(days=1)),
    )
    r = correr(cursor, desde=desde, hasta=hasta)
    assert "completitud_del_corpus_negada" in r["prediccion"]["motivos"]
    assert "completitud_del_corpus_no_afirmada" not in r["prediccion"]["motivos"]


# ---------------------------------------------------------------------------
# La verdad excluida sale CON su motivo
# ---------------------------------------------------------------------------


def test_las_filas_de_verdad_excluidas_salen_con_su_motivo():
    """Función pura: un episodio que no entra al denominador es una decisión."""
    base = {"tramo_id": 1, "hecho_id": 9, "desde": AHORA, "hasta": AHORA,
            "consecuencia": "corte_total"}
    admitidos, excluidos = clasificar_verdad([
        base,
        base | {"consecuencia": "precaucion"},
        base | {"consecuencia": "sin_impacto"},
        base | {"desde": None},
        base | {"tramo_id": None},
    ])
    assert len(admitidos) == 1
    motivos = [e["motivo"] for e in excluidos]
    assert motivos == [
        "consecuencia_bajo_umbral", "negativo_declarado",
        "sin_ventana_temporal", "sin_tramo",
    ]
    for m in motivos:
        assert m in MOTIVOS_EXCLUSION
    # Y cada exclusión conserva de qué fila habla, para poder auditarla.
    assert all(e["hecho_id"] == 9 or e["tramo_id"] is None for e in excluidos)


def test_las_exclusiones_llegan_al_resultado_agrupadas_con_ejemplos(cursor):
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    excluidas = r["verdad_de_campo"]["excluidas"]
    assert r["verdad_de_campo"]["excluidas_total"] == sum(
        v["total"] for v in excluidas.values()
    )
    for motivo, datos in excluidas.items():
        assert motivo in MOTIVOS_EXCLUSION
        assert datos["ejemplos"], motivo


def test_el_denominador_del_recall_es_exactamente_lo_admitido(cursor):
    """Lo excluido no se resta en silencio: la cuenta cierra a la vista."""
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    v = r["verdad_de_campo"]
    assert v["episodios"] == v["restriccion_o_peor"] + v["excluidas_total"]
    assert r["prediccion"]["total"] == v["restriccion_o_peor"]
