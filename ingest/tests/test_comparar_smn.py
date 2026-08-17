"""`smn comparar`: el número que hay que tener antes de migrar la señal del SMN.

QUÉ PROTEGE
===========
`alerta_smn` es la señal más grande del motor (358.764 filas de
`amenaza_evidencia`) y entra por `smn_alertas`, que necesita la credencial del
portal SINAME. `smn_cap` lee los feeds CAP públicos del mismo SMN. Reemplazar
una por la otra es el paso más grande hacia la independencia — y la primera
medición dio un resultado contraintuitivo que este archivo fija:

**la cobertura del feed público es un subconjunto estricto de la del portal.**
Medido el 2026-08-17: 4.949 tramos el portal, 3.742 el público, 1.207 sólo el
portal, **0 sólo el público**.

Y lo que importa es que eso NO significa que el portal sea mejor. `smn_alertas`
pinta zonas enteras del SMN (168 polígonos que teselan el país) y por
construcción sobre-marca; `smn_cap` trae el polígono del aviso. Cuál acierta es
precisión, no cobertura, y contestarlo necesita verdad de campo — que hoy no hay.

Los tests de la clasificación son puros. El que mira la base lleva marker
`auditoria`: un test afirma sobre código, una auditoría afirma sobre datos.
"""

from __future__ import annotations

import pytest

from core.comparar_smn import CLAVE_PORTAL, CLAVE_PUBLICA, comparar, glosa


class _CursorFalso:
    """Devuelve respuestas fijas en el orden en que `comparar` consulta."""

    def __init__(self, corridas, por_tipo, conjuntos):
        self._respuestas = [corridas, por_tipo, [conjuntos]]
        self._actual: list = []

    def execute(self, _sql, _params=None):
        self._actual = self._respuestas.pop(0)

    def fetchall(self):
        return self._actual

    def fetchone(self):
        return self._actual[0] if self._actual else None


def _comparar(solo_portal, solo_publica, ambos):
    cur = _CursorFalso(
        corridas=[
            {"clave": CLAVE_PORTAL, "corridas_ok": 78, "ultima_ok": None},
            {"clave": CLAVE_PUBLICA, "corridas_ok": 35, "ultima_ok": None},
        ],
        por_tipo=[{
            "tipo": "nieve_hielo",
            "tramos_portal": solo_portal + ambos,
            "tramos_publica": solo_publica + ambos,
            "eventos_portal": 1, "eventos_publica": 1,
        }],
        conjuntos={
            "solo_o_ambos_portal": solo_portal + ambos,
            "solo_o_ambos_publica": solo_publica + ambos,
            "solo_portal": solo_portal,
            "solo_publica": solo_publica,
            "ambos": ambos,
        },
    )
    return comparar(cur)


def test_el_publico_como_subconjunto_se_nombra_asi():
    """El caso medido el 2026-08-17, y el que hay que reconocer sin ambigüedad."""
    r = _comparar(solo_portal=1207, solo_publica=0, ambos=3742)
    assert r["forma"] == "publica_es_subconjunto_del_portal"
    assert r["perdida_al_migrar_tramos"] == 1207
    assert r["ganancia_al_migrar_tramos"] == 0


def test_la_glosa_del_subconjunto_no_dice_que_el_portal_sea_mejor():
    """La trampa que este comando existe para no pisar: más cobertura no es más
    acierto cuando una de las dos pinta zonas enteras."""
    texto = glosa("publica_es_subconjunto_del_portal")
    assert "NO significa que el portal sea mejor" in texto
    assert "sobre-marca" in texto
    assert "verdad de campo" in texto


def test_el_caso_inverso_tambien_se_nombra():
    r = _comparar(solo_portal=0, solo_publica=800, ambos=3000)
    assert r["forma"] == "portal_es_subconjunto_de_la_publica"
    assert r["perdida_al_migrar_tramos"] == 0


def test_cruce_parcial():
    r = _comparar(solo_portal=100, solo_publica=200, ambos=3000)
    assert r["forma"] == "se_cruzan_parcialmente"
    assert (r["perdida_al_migrar_tramos"], r["ganancia_al_migrar_tramos"]) == (100, 200)


def test_identicas():
    assert _comparar(0, 0, 3000)["forma"] == "identicas"


def test_sin_cobertura_no_se_confunde_con_identicas():
    """Cero y cero no es "coinciden": es que no hay nada que comparar. Decirlo
    `identicas` sería afirmar un acuerdo que nadie midió."""
    r = _comparar(0, 0, 0)
    assert r["forma"] == "sin_cobertura_de_ninguno"
    assert "no dice nada" in glosa(r["forma"])


def test_toda_forma_tiene_glosa():
    for forma in (
        "publica_es_subconjunto_del_portal",
        "portal_es_subconjunto_de_la_publica",
        "identicas",
        "se_cruzan_parcialmente",
        "sin_cobertura_de_ninguno",
    ):
        assert glosa(forma) != forma, f"{forma} sin glosa"


@pytest.mark.auditoria
def test_la_comparacion_corre_contra_la_base_real(cursor):
    """Que el SQL sea válido contra el esquema de verdad. No afirma un resultado:
    depende de qué alertas haya vigentes en el momento."""
    r = comparar(cursor)
    assert set(r) == {
        "corridas", "por_tipo", "conjuntos", "forma",
        "perdida_al_migrar_tramos", "ganancia_al_migrar_tramos",
    }
    assert r["forma"] in {
        "publica_es_subconjunto_del_portal",
        "portal_es_subconjunto_de_la_publica",
        "identicas",
        "se_cruzan_parcialmente",
        "sin_cobertura_de_ninguno",
    }
