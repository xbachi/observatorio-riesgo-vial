"""Firmar completitud tenía que servir de algo, y no servía.

`afirmaciones_completitud` nació vacía a propósito —nadie puede firmar por el
sistema— y ocho meses después seguía con CERO filas. No era desidia: las dos
opciones eran igual de inútiles.

  · Firmar `global` no es honesto: nadie puede afirmar que el catálogo NACIONAL
    de impactos esté completo.
  · Firmar acotado no desbloqueaba nada: `completitud_afirmada` leía
    `WHERE alcance = 'global'` y listo. Y el vocabulario era global/corredor/
    tramo, con el 80 % de lo que se ingiere cayendo fuera de los tres corredores.

Y eso bloquea TRES de las seis métricas (lead time, error espacial, Brier) con
`completitud_del_corpus_no_afirmada` —el único motivo que el paso del tiempo no
resuelve solo—.
"""

from __future__ import annotations

import pytest

from core.completitud import ALCANCE_GLOBAL, CompletitudError, tramos_del_alcance


@pytest.mark.auditoria
def test_global_es_sin_filtro_y_no_es_ningun_tramo(cursor):
    """`None` y `[]` son opuestos y confundirlos rompe el backtest en silencio:
    uno mide sobre todo, el otro sobre nada."""
    assert tramos_del_alcance(cursor, ALCANCE_GLOBAL) is None


@pytest.mark.auditoria
def test_una_provincia_acota_a_sus_tramos(cursor):
    tramos = tramos_del_alcance(cursor, "provincia:San Juan")
    assert tramos is not None and len(tramos) > 0
    cursor.execute(
        "SELECT count(*) AS n FROM red_vial WHERE id = ANY(%s) AND provincia <> %s",
        (tramos, "San Juan"),
    )
    assert cursor.fetchone()["n"] == 0


@pytest.mark.auditoria
def test_un_corredor_sale_de_su_traza_y_no_de_su_bbox(cursor):
    """Una caja rectangular sobre la RN9 se lleva puesta media Santa Fe.

    Medir el backtest sobre tramos que nadie revisó es inventar el denominador,
    así que el corredor se resuelve contra `corredores.traza`.
    """
    por_traza = tramos_del_alcance(cursor, "corredor:c1")
    cursor.execute("SELECT count(*) AS n FROM red_vial")
    assert 0 < len(por_traza) < cursor.fetchone()["n"] / 10


@pytest.mark.auditoria
def test_una_provincia_que_no_existe_no_pasa_silenciosamente(cursor):
    with pytest.raises(CompletitudError) as exc:
        tramos_del_alcance(cursor, "provincia:Tierra Media")
    assert "provincias" in str(exc.value)


@pytest.mark.auditoria
def test_el_alcance_no_se_hereda_en_ninguna_direccion(cursor):
    """Una firma `global` no habilita `provincia:X`, y TAMPOCO al revés.

    Lo segundo es lo que uno estaría tentado de hacer: tres provincias firmadas
    no son el país. La comparación es exacta.
    """
    from datetime import datetime, timedelta, timezone

    from core.backtest import completitud_afirmada
    from core.completitud import afirmar

    hasta = datetime.now(timezone.utc) + timedelta(days=1)
    desde = hasta - timedelta(days=3)
    afirmar(
        cursor, desde=desde, hasta=hasta, alcance="provincia:San Juan",
        completo=True, afirmado_por="test-humano",
        metodo="prueba automatizada, no es una afirmacion real",
    )
    assert completitud_afirmada(cursor, desde, hasta, "provincia:San Juan")["afirmada"]
    assert not completitud_afirmada(cursor, desde, hasta, ALCANCE_GLOBAL)["afirmada"]
    assert not completitud_afirmada(cursor, desde, hasta, "provincia:Neuquén")["afirmada"]


@pytest.mark.auditoria
def test_el_backtest_acota_LAS_DOS_mitades(cursor):
    """Acotar sólo los impactos daría avisos de todo el país contra una verdad de
    campo de una provincia, o sea una precisión inventada."""
    from datetime import datetime, timedelta, timezone

    from core.backtest import correr

    hasta = datetime.now(timezone.utc)
    desde = hasta - timedelta(days=8)
    nacional = correr(cursor, desde, hasta)
    provincial = correr(cursor, desde, hasta, alcance="provincia:Santa Cruz")

    assert provincial["prediccion"]["total"] <= nacional["prediccion"]["total"]
    assert provincial["acierto"]["total"] <= nacional["acierto"]["total"]
    assert provincial["parametros"]["alcance"] == "provincia:Santa Cruz"
    assert provincial["parametros"]["tramos_del_alcance"] > 0
