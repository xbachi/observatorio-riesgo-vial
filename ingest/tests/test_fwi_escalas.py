"""Las DOS escalas que la capa `indices_kriging` publica en las mismas columnas.

`function` no es una variante de calibracion: dice QUE FUNCION lee los cuatro
`umbral_*`. `fun1` clasifica el FWI contra cortes propios de cada estacion;
`fun2` clasifica el FFMC contra 74 y 83 (y sube la banda media con viento >= 30
km/h), con un cuarteto constante para las 13 estaciones patagonicas.

Todo lo que se afirma aca esta medido contra el archivo del propio organismo
(capa `indices_estaciones`, 1.100.091 filas, consultada por agregados). Los
numeros y el metodo estan en `db/migrations/058_escala_indice_fuego.sql`.
"""

from __future__ import annotations

import pytest

from sources.fwi.fuente import (
    ESCALAS,
    HOMOLOGACION,
    FuenteFwi,
    escala_de,
    homologar_clase,
    indice_reproducible,
)


# Filas reales del 2026-08-16, tal como las devuelve el servicio.
NEUQUEN_P1 = {
    "function": "fun2", "estacion": "NEUQUEN AERO",
    "indice_de_peligro": 5, "fwi": 5.77213446, "ffmc": 83.65835946,
    "umbral_0": 0, "umbral_1": 30, "umbral_2": 74, "umbral_3": 83,
}
LABOULAYE_OFICIAL = {
    "function": "fun1", "estacion": "LABOULAYE AERO",
    "indice_de_peligro": 1, "fwi": 1.2238913, "ffmc": 79.64386085,
    "umbral_0": 4.6, "umbral_1": 11.8, "umbral_2": 25.6, "umbral_3": 45.7,
}


# ---------------------------------------------------------------------------
# Que escala es
# ---------------------------------------------------------------------------


def test_las_dos_escalas_de_la_capa():
    assert escala_de(LABOULAYE_OFICIAL) == "fwi_estacion"
    assert escala_de(NEUQUEN_P1) == "ffmc_patagonia"
    assert set(ESCALAS.values()) == {"fwi_estacion", "ffmc_patagonia"}


def test_una_funcion_nueva_no_se_adivina(caplog):
    """Si aparece una `fun3`, se avisa y NO se le inventa una traduccion.

    Es el agujero por el que entro `fun2`: una escala nueva que nadie miro.
    """
    fila = NEUQUEN_P1 | {"function": "fun3"}
    assert escala_de(fila) is None
    # Sin traduccion medida, la clase entra a valor nominal: no se inventa.
    assert homologar_clase(fila) == 5
    # Y se avisa fuerte: es lo unico que evita que vuelva a pasar en silencio.
    assert any("desconocida" in r.getMessage() for r in caplog.records)


def test_sin_function_la_escala_es_desconocida():
    assert escala_de({"indice_de_peligro": 3}) is None


# ---------------------------------------------------------------------------
# La auditoria contra los umbrales
# ---------------------------------------------------------------------------


def test_en_fun1_la_clase_se_audita_y_cierra():
    """312 de 312 filas de `fun1` el 2026-08-16, cero discrepancias."""
    assert indice_reproducible(LABOULAYE_OFICIAL) is True


def test_en_fun2_la_auditoria_no_corresponde():
    """No es que falle: es que esos cuatro numeros no son cortes de FWI.

    Las "32 discrepancias" de la migracion 052 eran esto. Auditarlas daba
    `False` ("se verifico y no cierra") cuando lo correcto es `None`.
    """
    assert indice_reproducible(NEUQUEN_P1) is None


# ---------------------------------------------------------------------------
# La homologacion a la escala comun
# ---------------------------------------------------------------------------


def test_fun1_no_se_toca():
    """312 de 360 filas no cambian ni un valor: la escala comun ES la de fun1."""
    for clase in (1, 2, 3, 4, 5):
        fila = LABOULAYE_OFICIAL | {"indice_de_peligro": clase}
        assert homologar_clase(fila) == clase


def test_la_clase_5_patagonica_equivale_a_la_clase_2_comun():
    """El nucleo del asunto.

    La clase 5 de `fun2` cubre el top 73,58 % de los dias; la clase >= 2 de
    `fun1`, el top 73,09 %. Son la misma banda con medio punto de diferencia, y
    adentro de esa banda `fun2` no distingue nada. Se toma el borde inferior:
    lo unico que se puede afirmar de TODAS sus filas.
    """
    assert homologar_clase(NEUQUEN_P1) == 2


def test_la_homologacion_no_sube_ninguna_clase():
    """Traducir nunca puede AGRANDAR una afirmacion."""
    for publicada, comun in HOMOLOGACION["ffmc_patagonia"].items():
        assert comun <= publicada


def test_la_homologacion_conserva_el_orden():
    """Un dia mas peligroso en `fun2` no puede quedar menos peligroso al traducir."""
    tabla = HOMOLOGACION["ffmc_patagonia"]
    clases = sorted(tabla)
    assert [tabla[c] for c in clases] == sorted(tabla[c] for c in clases)


def test_toda_la_escala_patagonica_cae_en_las_clases_que_pesan_cero():
    """La consecuencia buscada, dicha explicitamente.

    `reglas_probabilidad.yaml` le da peso 0,00 a las clases 1 y 2 porque "una
    señal que se enciende en todos lados no informa nada". Una clase con 73,58 %
    de tasa base es el caso de manual, asi que `fun2` deja de aportar — no por
    sospechosa, sino porque su clase mas alta equivale a una que ya valia cero.
    """
    assert set(HOMOLOGACION["ffmc_patagonia"].values()) <= {1, 2}


# ---------------------------------------------------------------------------
# La fila que se escribe
# ---------------------------------------------------------------------------


def _doc(atributos: dict):
    import json
    base = {
        "codigo": "87715", "estacion": "X", "lati": -38.95, "lon": -68.14,
        "fecha": 1786795200000, "fecha_": 1786806000000,
        "kriggin_date": "pronostico+1",
    }
    return type("Doc", (), {
        "contenido_texto": json.dumps([base | atributos]), "metadatos": {},
    })()


@pytest.mark.parametrize(
    "atributos, publicada, comun, escala",
    [
        (NEUQUEN_P1, 5, 2, "ffmc_patagonia"),
        (LABOULAYE_OFICIAL, 1, 1, "fwi_estacion"),
    ],
)
def test_la_fila_lleva_las_dos_clases_y_la_escala(atributos, publicada, comun, escala):
    """`indice_publicado` es del organismo e intocable; `indice_de_peligro` es
    la escala comun, que es la unica contra la que `peso_por_clase` puede
    hablar."""
    fila = FuenteFwi.filas(_doc(atributos))[0]
    assert fila[16] == publicada
    assert fila[17] == escala
    assert fila[18] == comun
