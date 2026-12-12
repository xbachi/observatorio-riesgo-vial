"""El recall global mezcla dos preguntas distintas, y una de ellas no es la nuestra.

`amenazas.probabilidad` significa **P(TRAMO NO TRANSITABLE)** --- está en
mayúsculas en `config/reglas_probabilidad.yaml` y es lo único del sistema que
algún día se puede verificar contra la realidad. Pero el corpus de verdad de
campo corta en `restriccion`, que por definición es una ruta que SÍ se transita.

Medido el 2026-08-23: de 2.979 episodios, 1.169 (39 %) son `obra`, y las obras
son 100 % `restriccion`. El motor les da `obra: 0.10` A PROPÓSITO ("casi toda
obra deja un carril"), así que nunca llegan a WATCH. El recall global metía esos
1.169 en el denominador y castigaba al motor por tener razón: 35/1169 (3 %) en
obras contra 171/895 (19,1 %) en cortes totales.
"""

from __future__ import annotations

import pytest

from core.backtest import (
    CONSECUENCIA_MINIMA,
    CONSECUENCIA_NO_TRANSITABLE,
    ORDEN_CONSECUENCIA,
)


def test_solo_corte_total_es_no_transitable():
    """La migración 043 define la escala palabra por palabra.

        precaucion     transitable, hay que bajar la velocidad o mirar
        restriccion    transitable solo para parte del transito
        corte_parcial  una parte de la calzada esta cortada
        corte_total    no se pasa

    Sólo la última dice «no se pasa». La primera versión de esta constante
    incluía `corte_parcial` --- suena razonable y repite exactamente el error de
    categoría que la constante existe para arreglar.
    """
    assert CONSECUENCIA_NO_TRANSITABLE == ("corte_total",)


def test_no_transitable_es_un_subconjunto_del_corpus_y_no_otra_cosa():
    """No puede colarse una consecuencia que el corpus ni siquiera admite.

    Si alguien agregara acá algo por debajo de `CONSECUENCIA_MINIMA`, el
    sub-recall tendría un denominador que el recall global no tiene, y los dos
    números dejarían de ser comparables.
    """
    piso = ORDEN_CONSECUENCIA[CONSECUENCIA_MINIMA]
    for c in CONSECUENCIA_NO_TRANSITABLE:
        assert c in ORDEN_CONSECUENCIA, c
        assert ORDEN_CONSECUENCIA[c] >= piso, c


def test_el_umbral_del_corpus_no_se_movio():
    """Este cambio publica un recall más; NO toca qué entra al corpus.

    Subir `CONSECUENCIA_MINIMA` a `corte_total` habría sido la otra forma de
    «arreglarlo», y habría estado mal: para la PRECISIÓN una restricción sí le
    cambia la decisión al operador, y contarla como acierto es correcto. Lo que
    estaba mal era publicar un solo número sobre la mezcla.
    """
    assert CONSECUENCIA_MINIMA == "restriccion"


@pytest.mark.auditoria
def test_los_dos_recalls_salen_y_el_acotado_no_es_mayor_que_su_corpus(cursor):
    """Contra la base: el sub-recall existe, y su denominador es más chico."""
    from datetime import datetime, timedelta, timezone

    from core.backtest import correr

    hasta = datetime.now(timezone.utc)
    r = correr(cursor, hasta - timedelta(days=22), hasta)
    pred = r["prediccion"]
    nt = pred["no_transitable"]

    assert nt["total"] <= pred["total"]
    assert nt["anticipados"] <= pred["anticipados"]
    # Y el desglose por consecuencia tiene que sumar el total del recall global:
    # si no suma, algún episodio se está contando dos veces o ninguna.
    por_c = pred["por_consecuencia"]
    assert sum(d["total"] for d in por_c.values()) == pred["total"]
    assert por_c.get("corte_total", {}).get("total", 0) == nt["total"]


# ---------------------------------------------------------------------------
# El Brier que mide calibración
# ---------------------------------------------------------------------------
# Medido el 2026-08-23: el Brier global da 0,1172 y parece bueno. Sacando los
# unos circulares da **0,3243** --- casi 3× peor, y peor que 0,25, que es lo que
# saca un modelo que dice siempre 0,5. La calibración que se veía era el pipeline
# coincidiendo consigo mismo: 7.244 de 7.459 unos (97 %) son una amenaza forzada
# por un cierre confirmado o un impacto derivado del MISMO hecho de su evidencia.


@pytest.mark.auditoria
def test_el_brier_no_circular_es_un_subconjunto_y_conserva_todos_los_ceros(cursor):
    """Los ceros NO se filtran: un negativo observado nunca es circular.

    Lo escribió una fuente vial que estaba mirando y no vio nada (migración 057),
    no una amenaza confirmándose sola. Filtrarlos dejaría el sub-Brier sobre
    puros positivos, que es exactamente el sesgo que el bloque ya declara.
    """
    from datetime import datetime, timedelta, timezone

    from core.backtest import correr

    hasta = datetime.now(timezone.utc)
    br = correr(cursor, hasta - timedelta(days=22), hasta)["brier"]
    nc = br["no_circular"]

    assert nc["pares"] <= br["pares_resueltos"]
    assert nc["ceros"] == br["negativos_observados"]
    assert nc["unos"] == br["positivos"] - br["circulares"]["total"]
    assert nc["pares"] == nc["unos"] + nc["ceros"]


@pytest.mark.auditoria
def test_el_brier_no_circular_no_se_publica_sobre_una_muestra_chica(cursor):
    """Mismo piso que el global (`PARES_MINIMOS_BRIER`, `NEGATIVOS_MINIMOS_BRIER`).

    Sin esto, sacar los circulares podría dejar 3 pares y el número saldría igual
    --- un Brier sobre 3 pares es un dato de opinión.
    """
    from datetime import datetime, timedelta, timezone

    from core.backtest import (
        NEGATIVOS_MINIMOS_BRIER,
        PARES_MINIMOS_BRIER,
        correr,
    )

    hasta = datetime.now(timezone.utc)
    br = correr(cursor, hasta - timedelta(days=22), hasta)["brier"]
    nc = br["no_circular"]

    hay_muestra = (
        nc["pares"] >= PARES_MINIMOS_BRIER and nc["ceros"] >= NEGATIVOS_MINIMOS_BRIER
    )
    assert (nc["brier"] is not None) == (hay_muestra and not br["motivos"])
    # En v2 se excluyen partes circulares y ventanas aún abiertas. La media
    # de cero pares es indefinida. Incluso con un solo par se exige el crudo.
    crudo = nc["brier_sobre_pares_resueltos"]
    if nc["pares"] == 0:
        assert crudo is None
    else:
        assert crudo is not None and 0 <= crudo <= 1
        if nc["brier"] is not None:
            assert nc["brier"] == crudo
