"""Tests de `core/completitud.py`.

Todos usan el fixture `cursor`, que SIEMPRE hace rollback: nada de lo que
insertan estos tests queda en la base compartida. La corrida `DELETE FROM
afirmaciones_completitud` al principio de cada test que la necesita es el
mismo truco que ya usa `test_backtest.py`: "nadie firmó todavía" pasa a ser
parte del escenario en vez de una suposición sobre el estado real de la base.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.backtest import correr
from core.backtest import completitud_afirmada as _completitud_afirmada_backtest
from core.completitud import (
    CompletitudError,
    afirmar,
    corregir,
    esta_vigente,
    listar,
    obtener,
    validar_alcance,
)

AHORA = datetime.now(timezone.utc)


def _limpiar(cur) -> None:
    cur.execute("DELETE FROM afirmaciones_completitud")


# ---------------------------------------------------------------------------
# afirmar(): validaciones
# ---------------------------------------------------------------------------


def test_afirmar_persiste_y_marca_consumida_hoy_para_alcance_global(cursor):
    _limpiar(cursor)
    fila = afirmar(
        cursor,
        desde=AHORA - timedelta(days=3),
        hasta=AHORA,
        completo=True,
        afirmado_por="ana",
        metodo="revisión manual de partes de prensa",
        alcance="global",
    )
    assert fila["id"] is not None
    assert fila["consumida_hoy"] is True
    assert obtener(cursor, fila["id"])["afirmado_por"] == "ana"


def test_afirmar_con_alcance_no_global_avisa_que_hoy_no_desbloquea_nada(cursor):
    """`completitud_afirmada` sólo lee `alcance='global'`: la fila es legítima
    pero hoy no mueve una sola métrica, y `afirmar()` tiene que decirlo."""
    _limpiar(cursor)
    fila = afirmar(
        cursor,
        desde=AHORA - timedelta(days=3),
        hasta=AHORA,
        completo=True,
        afirmado_por="ana",
        metodo="recorrido propio del corredor",
        alcance="corredor:c1",
    )
    assert fila["consumida_hoy"] is False


def test_afirmar_rechaza_firmante_vacio(cursor):
    with pytest.raises(CompletitudError, match="afirmado_por"):
        afirmar(
            cursor, desde=AHORA - timedelta(days=1), hasta=AHORA, completo=True,
            afirmado_por="   ", metodo="x",
        )


@pytest.mark.parametrize("firmante", ["sistema", "AUTOMATICO", "  Backtest  ", "cron"])
def test_afirmar_rechaza_firmante_generico_antes_de_tocar_la_base(cursor, firmante):
    """Falla en Python, sin llegar a hacer ningún INSERT (defensa en profundidad:
    el CHECK de la migración 061 es la fuente de verdad y sigue vigente aparte,
    ver `test_backtest.py::test_el_sistema_no_puede_firmar_por_si_mismo`)."""
    with pytest.raises(CompletitudError, match="generico prohibido|genérico prohibido"):
        afirmar(
            cursor, desde=AHORA - timedelta(days=1), hasta=AHORA, completo=True,
            afirmado_por=firmante, metodo="x",
        )


def test_afirmar_rechaza_metodo_vacio(cursor):
    with pytest.raises(CompletitudError, match="metodo"):
        afirmar(
            cursor, desde=AHORA - timedelta(days=1), hasta=AHORA, completo=True,
            afirmado_por="ana", metodo="  ",
        )


def test_afirmar_rechaza_ventana_invertida(cursor):
    with pytest.raises(CompletitudError, match="invertida"):
        afirmar(
            cursor, desde=AHORA, hasta=AHORA - timedelta(days=1), completo=True,
            afirmado_por="ana", metodo="x",
        )


# ---------------------------------------------------------------------------
# validar_alcance(): geográfico, no por tipo de fenómeno
# ---------------------------------------------------------------------------


def test_validar_alcance_acepta_global(cursor):
    validar_alcance(cursor, "global")  # no debe tirar


def test_validar_alcance_acepta_un_corredor_existente(cursor):
    validar_alcance(cursor, "corredor:c1")  # corredores.yaml ya sincronizado


def test_validar_alcance_rechaza_corredor_inexistente(cursor):
    with pytest.raises(CompletitudError, match="no existe el corredor"):
        validar_alcance(cursor, "corredor:c9")


def test_validar_alcance_rechaza_tramo_inexistente(cursor):
    with pytest.raises(CompletitudError, match="no existe el tramo"):
        validar_alcance(cursor, "tramo:99999999")


def test_validar_alcance_rechaza_formato_no_geografico(cursor):
    """El vocabulario es geográfico: no hay forma de acotar por tipo de hecho
    (p. ej. "cortes de ruta" vs. "pasos fronterizos") en esta tabla."""
    with pytest.raises(CompletitudError, match="no hay alcance por tipo de fenómeno|fenomeno"):
        validar_alcance(cursor, "cortes_de_ruta")


# ---------------------------------------------------------------------------
# listar() / esta_vigente()
# ---------------------------------------------------------------------------


def test_listar_devuelve_de_la_mas_nueva_a_la_mas_vieja(cursor):
    _limpiar(cursor)
    a = afirmar(cursor, desde=AHORA - timedelta(days=10), hasta=AHORA - timedelta(days=5),
                completo=True, afirmado_por="ana", metodo="x")
    b = afirmar(cursor, desde=AHORA - timedelta(days=5), hasta=AHORA,
                completo=True, afirmado_por="beto", metodo="y")
    filas = listar(cursor)
    assert [f["id"] for f in filas][:2] == [b["id"], a["id"]]


def test_esta_vigente_es_none_para_alcance_no_global(cursor):
    _limpiar(cursor)
    fila = afirmar(cursor, desde=AHORA - timedelta(days=1), hasta=AHORA, completo=True,
                    afirmado_por="ana", metodo="x", alcance="corredor:c1")
    assert esta_vigente(cursor, fila) is None


def test_esta_vigente_usa_backtest_completitud_afirmada_sin_reimplementarla(cursor):
    """No se reimplementa la lógica de cobertura+recencia: se llama a la misma
    función que consume el backtest."""
    _limpiar(cursor)
    desde, hasta = AHORA - timedelta(days=3), AHORA
    fila = afirmar(cursor, desde=desde, hasta=hasta, completo=True,
                    afirmado_por="ana", metodo="x")
    assert esta_vigente(cursor, fila) is True
    assert _completitud_afirmada_backtest(cursor, desde, hasta)["afirmado_por"] == "ana"


# ---------------------------------------------------------------------------
# corregir(): se agrega una fila, nunca se pisa ni se borra la vieja
# ---------------------------------------------------------------------------


def test_corregir_no_borra_ni_pisa_la_original(cursor):
    _limpiar(cursor)
    desde, hasta = AHORA - timedelta(days=5), AHORA
    original = afirmar(cursor, desde=desde, hasta=hasta, completo=True,
                        afirmado_por="ana", metodo="revisión inicial")
    correccion = corregir(
        cursor, corrige_id=original["id"], completo=False, afirmado_por="beto",
        metodo="auditoría posterior", nota="apareció un corte no catalogado el día 3",
    )
    # La original sigue estando, intacta, con su valor original.
    sigue = obtener(cursor, original["id"])
    assert sigue["completo"] is True
    assert sigue["afirmado_por"] == "ana"
    # Hay DOS filas ahora, no una modificada.
    assert len(listar(cursor)) == 2
    assert correccion["id"] != original["id"]
    assert correccion["completo"] is False
    assert f"Corrige afirmacion #{original['id']}" in correccion["nota"]


def test_corregir_desplaza_a_la_original_como_ganadora_de_su_propia_ventana(cursor):
    _limpiar(cursor)
    desde, hasta = AHORA - timedelta(days=5), AHORA
    original = afirmar(cursor, desde=desde, hasta=hasta, completo=True,
                        afirmado_por="ana", metodo="revisión inicial")
    assert esta_vigente(cursor, original) is True

    correccion = corregir(
        cursor, corrige_id=original["id"], completo=False, afirmado_por="beto",
        metodo="auditoría posterior", nota="no estaba completo",
    )
    assert esta_vigente(cursor, original) is False
    assert esta_vigente(cursor, correccion) is True
    # Y el backtest, si pregunta por esa ventana, ve la corrección: `completo`
    # pasó a False sin que nadie haya tocado la fila vieja.
    r = _completitud_afirmada_backtest(cursor, desde, hasta)
    assert r["completo"] is False
    assert r["afirmado_por"] == "beto"


def test_corregir_exige_nota(cursor):
    _limpiar(cursor)
    original = afirmar(cursor, desde=AHORA - timedelta(days=1), hasta=AHORA, completo=True,
                        afirmado_por="ana", metodo="x")
    with pytest.raises(CompletitudError, match="nota"):
        corregir(cursor, corrige_id=original["id"], completo=False,
                 afirmado_por="beto", metodo="y", nota="   ")


def test_corregir_rechaza_ventana_mas_chica_que_la_original(cursor):
    """Achicar la ventana dejaría a la afirmación vieja ganando en la parte no
    cubierta por la corrección: la revocación quedaría a medias."""
    _limpiar(cursor)
    original = afirmar(cursor, desde=AHORA - timedelta(days=10), hasta=AHORA, completo=True,
                        afirmado_por="ana", metodo="x")
    with pytest.raises(CompletitudError, match="AL MENOS"):
        corregir(
            cursor, corrige_id=original["id"], completo=False, afirmado_por="beto",
            metodo="y", nota="motivo", desde=AHORA - timedelta(days=3),
        )


def test_corregir_id_inexistente(cursor):
    with pytest.raises(CompletitudError, match="no existe"):
        corregir(cursor, corrige_id=-1, completo=False, afirmado_por="beto",
                 metodo="y", nota="motivo")


# ---------------------------------------------------------------------------
# LA PRUEBA QUE DEFINE LA TAREA: antes/después contra el backtest real
# ---------------------------------------------------------------------------


def test_afirmar_desbloquea_completitud_del_corpus_y_no_toca_historia_insuficiente(cursor):
    """Corre `backtest.correr` antes y después de firmar. Sólo se toca
    `completitud_del_corpus_no_afirmada`; `historia_insuficiente` no depende de
    ninguna firma, sólo del reloj, y tiene que seguir estando (o algo está mal:
    esta suite no controla cuántos días de historia real tiene la base)."""
    _limpiar(cursor)
    desde, hasta = AHORA - timedelta(days=3), AHORA

    antes = correr(cursor, desde=desde, hasta=hasta)
    assert "completitud_del_corpus_no_afirmada" in antes["motivos"]

    afirmar(
        cursor, desde=desde, hasta=hasta, completo=True, afirmado_por="ana",
        metodo="revisión manual de partes de prensa para la ventana del test",
        alcance="global",
    )

    despues = correr(cursor, desde=desde, hasta=hasta)
    assert "completitud_del_corpus_no_afirmada" not in despues["motivos"]
    # Lo que sí puede seguir bloqueando (y no es asunto de esta firma):
    # `historia_insuficiente` si la base todavía no acumuló los 42 días.
    if "historia_insuficiente" in antes["motivos"]:
        assert "historia_insuficiente" in despues["motivos"]


def test_afirmar_completo_false_se_distingue_de_no_afirmar_nada(cursor):
    """Tres estados, no dos: sin fila (None), completo=False, completo=True."""
    _limpiar(cursor)
    desde, hasta = AHORA - timedelta(days=2), AHORA

    sin_fila = _completitud_afirmada_backtest(cursor, desde, hasta)
    assert sin_fila["afirmada"] is False
    assert sin_fila["completo"] is None

    afirmar(cursor, desde=desde, hasta=hasta, completo=False, afirmado_por="ana",
            metodo="x")
    negada = _completitud_afirmada_backtest(cursor, desde, hasta)
    assert negada["afirmada"] is True
    assert negada["completo"] is False


def test_una_afirmacion_parcial_no_desbloquea(cursor):
    """Cubrir una semana no es licencia sobre el mes (ver docstring de
    `completitud_afirmada`); se comprueba llamando a esa función, no
    reimplementándola."""
    _limpiar(cursor)
    afirmar(
        cursor, desde=AHORA - timedelta(days=7), hasta=AHORA, completo=True,
        afirmado_por="ana", metodo="x",
    )
    parcial = _completitud_afirmada_backtest(cursor, AHORA - timedelta(days=30), AHORA)
    assert parcial["afirmada"] is False
