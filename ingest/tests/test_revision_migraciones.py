"""`db migrate --check`: la revisión de la secuencia de migraciones.

POR QUÉ EXISTE
==============
Hoy dos sesiones que trabajaban en paralelo mergearon limpio y produjeron un
`cli.py` que no arrancaba. Lo agarró una corrida a mano. Esta revisión es la
mitad de esa clase de falla que sí se puede detectar sola: dos ramas que numeran
una migración a la vez, un archivo que se subió sin aplicar, una migración
borrada del árbol después de aplicarla en algún lado.

`problemas_de_secuencia` es la parte pura —sin disco ni base— justamente para
que estos tests fijen la regla contra casos armados y no contra el estado que
casualmente tiene esta máquina. La revisión decide si un release sale o no: no
puede estar probada sólo contra un árbol sano.
"""

from __future__ import annotations

from core.db import (
    ARCHIVO_RESERVADOS,
    numeros_reservados,
    problemas_de_secuencia,
)

TRES = ["001_a.sql", "002_b.sql", "003_c.sql"]


def test_una_secuencia_sana_no_reporta_nada():
    assert problemas_de_secuencia(TRES, set(TRES), {}) == []


# ---------------------------------------------------------------------------
# número repetido: la falla de dos ramas que numeran a la vez
# ---------------------------------------------------------------------------


def test_dos_archivos_con_el_mismo_numero_es_un_problema():
    nombres = ["001_a.sql", "002_rama_izquierda.sql", "002_rama_derecha.sql"]
    problemas = problemas_de_secuencia(nombres, set(nombres), {})
    assert len(problemas) == 1
    assert "002 repetido" in problemas[0]
    # Los dos nombres tienen que estar: quién los escribió es la mitad útil.
    assert "002_rama_izquierda.sql" in problemas[0]
    assert "002_rama_derecha.sql" in problemas[0]


# ---------------------------------------------------------------------------
# huecos
# ---------------------------------------------------------------------------


def test_un_hueco_sin_declarar_es_un_problema():
    nombres = ["001_a.sql", "003_c.sql"]
    problemas = problemas_de_secuencia(nombres, set(nombres), {})
    assert len(problemas) == 1
    assert "hueco no declarado" in problemas[0]
    assert "002" in problemas[0]


def test_un_hueco_declarado_no_es_un_problema():
    nombres = ["001_a.sql", "003_c.sql"]
    assert problemas_de_secuencia(nombres, set(nombres), {"002": "se saltó"}) == []


def test_el_hueco_se_mide_entre_el_minimo_y_el_maximo_presentes():
    """No hay hueco "antes de la primera" ni "después de la última": una
    secuencia que arranca en 005 no debe 004 huecos."""
    nombres = ["005_a.sql", "006_b.sql"]
    assert problemas_de_secuencia(nombres, set(nombres), {}) == []


# ---------------------------------------------------------------------------
# los dos desacuerdos entre el árbol y la base
# ---------------------------------------------------------------------------


def test_un_archivo_sin_aplicar_es_un_problema():
    problemas = problemas_de_secuencia(TRES, {"001_a.sql", "002_b.sql"}, {})
    assert problemas == ["sin aplicar en esta base: 003_c.sql"]


def test_una_aplicada_sin_archivo_es_un_problema():
    """El caso peligroso: la base sabe algo que el árbol no puede reproducir,
    así que una base nueva no va a quedar igual que ésta."""
    problemas = problemas_de_secuencia(TRES, set(TRES) | {"004_borrada.sql"}, {})
    assert problemas == ["aplicada pero sin archivo en el arbol: 004_borrada.sql"]


def test_un_nombre_sin_numero_se_reporta_y_no_rompe():
    nombres = ["001_a.sql", "sin_numero.sql"]
    problemas = problemas_de_secuencia(nombres, set(nombres), {})
    assert any("sin numero al principio" in p for p in problemas)


# ---------------------------------------------------------------------------
# el archivo de declaraciones, contra el real
# ---------------------------------------------------------------------------


def test_el_archivo_de_reservados_existe_y_se_parsea():
    """Si alguien lo borra o le cambia el formato de tabla, `--check` empieza a
    reportar huecos reales como si fueran nuevos. Mejor enterarse acá."""
    assert ARCHIVO_RESERVADOS.is_file(), f"falta {ARCHIVO_RESERVADOS}"
    reservados = numeros_reservados()
    assert reservados, "el archivo existe pero no se parseó ninguna fila"
    assert all(len(n) == 3 and n.isdigit() for n in reservados)
    # Motivo obligatorio: un hueco declarado sin razón es un hueco escondido.
    assert all(motivo.strip() for motivo in reservados.values())


def test_el_arbol_real_no_tiene_problemas_de_secuencia():
    """La misma revisión que corre `ops/release-check.sh`, pero sólo sobre lo
    que se puede afirmar sin la base: numeración y huecos. Lo de "sin aplicar"
    depende de qué base tenga cada uno y no es una regresión de código."""
    from core.db import migraciones_disponibles

    nombres = [a.name for a in migraciones_disponibles()]
    assert nombres, "no se encontró ninguna migración"
    problemas = [
        p
        for p in problemas_de_secuencia(nombres, set(nombres), numeros_reservados())
        if "sin aplicar" not in p and "sin archivo" not in p
    ]
    assert problemas == []
