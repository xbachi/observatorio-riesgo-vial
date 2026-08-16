"""Tests de la PROCEDENCIA: que cada número diga de qué está hecho.

Lo que se protege acá no es una feature: es que la distinción entre "umbral
oficial calibrado contra impacto" y "peso que puse yo a ojo" no se pueda
perder por omisión. Tres cosas se pueden romper y las tres tienen test:

  1. que el vocabulario deje de ser cerrado (YAML / Python / CHECK divergen),
  2. que una señal nueva entre sin declarar y se la asuma calibrada,
  3. que la clase deje de depender de la región y un naranja del NEA vuelva a
     salir igual que uno de Chubut.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.probabilidad import (
    CALIBRACIONES,
    COMPOSICIONES,
    NO_DECLARADA,
    Aporte,
    anotar_procedencias,
    combinar_aportes,
    composicion_de_aportes,
    evaluar_tramo,
    procedencia_de_senal,
    reglas_por_defecto,
    senales_declarables,
    validar_procedencias,
)

MIGRACION = (
    Path(__file__).resolve().parents[2] / "db" / "migrations"
    / "061_procedencia_y_completitud.sql"
)
AHORA = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)


def _cfg() -> dict:
    return reglas_por_defecto()


def _claves_del_check(constraint: str) -> set[str]:
    """Las claves literales de un CHECK ... IN (...) de la migración 061."""
    texto = MIGRACION.read_text(encoding="utf-8")
    i = texto.index(constraint)
    bloque = texto[i : texto.index("));", i)]
    return set(re.findall(r"'([a-z_]+)'", bloque))


# ---------------------------------------------------------------------------
# 1. El vocabulario es CERRADO y está en tres lugares que no pueden divergir
# ---------------------------------------------------------------------------


def test_el_vocabulario_es_el_mismo_en_yaml_python_y_base():
    """Si los tres no coinciden, el campo es texto libre disfrazado.

    El YAML lo escribe, Python lo resuelve y el CHECK de la 061 lo hace cumplir.
    Que dos coincidan y el tercero no es peor que no tener ninguno: la señal
    resolvería una clase que la base rechaza y la corrida se caería al escribir.
    """
    del_yaml = set(_cfg()["procedencia"]["vocabulario"])
    del_check = _claves_del_check("amenaza_evidencia_calibracion_vocabulario")
    assert del_yaml == set(CALIBRACIONES) == del_check


def test_las_composiciones_tambien_son_vocabulario_cerrado():
    del_yaml = set(_cfg()["procedencia"]["composiciones"])
    del_check = _claves_del_check("amenazas_composicion_vocabulario")
    assert del_yaml == set(COMPOSICIONES) == del_check


def test_toda_clase_declara_si_es_oficial():
    """`oficial` no puede faltar: es lo que separa las dos mitades del conteo."""
    for clase, ficha in _cfg()["procedencia"]["vocabulario"].items():
        assert "oficial" in ficha, clase
        assert isinstance(ficha["oficial"], bool), clase
        assert (ficha.get("glosa") or "").strip(), clase


# ---------------------------------------------------------------------------
# 2. LA DISTINCIÓN QUE SE PERDÍA: el mismo umbral no vale lo mismo en todos lados
# ---------------------------------------------------------------------------


def test_la_lluvia_patagonica_y_la_del_nea_no_son_la_misma_afirmacion():
    """Umbrales.pdf pág. 5: Patagonia salió de impacto, el resto de climatología.

    Es EL caso. Hasta que existió este campo, `clima_lluvia` en Chubut y en
    Formosa producían el mismo número sin ninguna marca de que uno dice "hubo
    consecuencias" y el otro "llovió más que casi nunca".
    """
    cfg = _cfg()
    chubut = procedencia_de_senal("clima_lluvia", cfg, {"region": "patagonia_norte"})
    formosa = procedencia_de_senal("clima_lluvia", cfg, {"region": "nea"})
    assert chubut["clase"] == "umbral_oficial_calibrado_impacto"
    assert formosa["clase"] == "umbral_oficial_climatologico"
    assert chubut["base_declarada"] == "impacto"
    assert formosa["base_declarada"] == "climatologia"
    # Los dos son oficiales: la diferencia no es "oficial vs no", es la BASE.
    assert chubut["oficial"] and formosa["oficial"]


def test_viento_y_nieve_declaran_que_el_smn_no_declara_la_base():
    """El PDF no dice de dónde salen. Se reporta, no se supone."""
    cfg = _cfg()
    for senal in ("clima_rafaga", "clima_nieve"):
        p = procedencia_de_senal(senal, cfg, {"region": "patagonia_sur"})
        assert p["clase"] == "umbral_oficial_sin_base_declarada", senal
        assert p["base_declarada"] == "no_declarada", senal


def test_sin_region_no_se_cae_en_el_escalon_mas_alto():
    """Un tramo sin zona es un tramo del que no sabemos con qué se lo midió.

    El error fácil sería resolver al default oficial: eso afirmaría que hay un
    umbral de organismo detrás de un número que no lo tiene.
    """
    p = procedencia_de_senal("clima_lluvia", _cfg(), {"region": None})
    assert p["clase"] == NO_DECLARADA
    assert p["declarada"] is False


# ---------------------------------------------------------------------------
# 3. EL SEGUNDO EJE: ninguna señal está calibrada de punta a punta
# ---------------------------------------------------------------------------


def test_hasta_la_senal_mas_oficial_lleva_el_peso_propio_encima():
    """`umbral_oficial_calibrado_impacto` NO significa "número calibrado".

    El umbral decide el nivel; después un peso nuestro sin calibrar lo convierte
    en probabilidad. Si este campo desapareciera, la clase más fuerte del
    vocabulario se leería como una garantía que el motor no puede dar.
    """
    cfg = _cfg()
    for senal, zona in (
        ("clima_lluvia", {"region": "patagonia_sur"}),
        ("rio_umbral", None),
        ("cierre_confirmado", None),
        ("evento_corte_total", None),
    ):
        assert procedencia_de_senal(senal, cfg, zona)["peso"] == (
            "juicio_propio_sin_calibrar"
        ), senal


# ---------------------------------------------------------------------------
# 4. QUE OLVIDARSE SEA VISIBLE
# ---------------------------------------------------------------------------


def test_hoy_todas_las_senales_declarables_declaran():
    assert validar_procedencias(_cfg()) == []


def test_las_senales_declarables_incluyen_la_familia_de_eventos():
    senales = senales_declarables(_cfg())
    assert "clima_lluvia" in senales
    assert "evento_corte_total" in senales
    assert "evento_obra" in senales


def test_una_senal_nueva_sin_declarar_sale_marcada_y_no_calibrada():
    """El default es `no_declarada`, que NO es "propia" ni "calibrada"."""
    p = procedencia_de_senal("clima_granizo", _cfg(), {"region": "nea"})
    assert p["clase"] == NO_DECLARADA
    assert p["declarada"] is False
    assert p["oficial"] is False


def test_una_senal_nueva_sin_declarar_contamina_la_composicion_entera():
    """No puede esconderse en el promedio: se lleva puesta a toda la amenaza.

    Es deliberado y es la tercera defensa (las otras dos son el validador
    estático y el default). Una amenaza con un hueco no se puede describir por
    lo que sí declaró.
    """
    cfg = _cfg()
    aportes = [
        Aporte("clima_lluvia", 0.3, fenomeno="lluvia", rol="pronostico"),
        Aporte("clima_granizo", 0.2, fenomeno="lluvia", rol="pronostico"),
    ]
    anotar_procedencias(aportes, cfg, {"region": "patagonia_norte"})
    comp = composicion_de_aportes(aportes, cfg)
    assert comp["composicion"] == "con_senal_sin_declarar"
    assert comp["senales_sin_declarar"] == ["clima_granizo"]


def test_el_validador_estatico_ve_la_senal_que_falta_en_el_yaml():
    """Si alguien agrega un `tipo_evento` y borra la familia, esto lo agarra."""
    cfg = dict(_cfg())
    cfg["procedencia"] = dict(cfg["procedencia"])
    cfg["procedencia"]["por_familia"] = {}
    avisos = validar_procedencias(cfg)
    assert any("evento_corte_total" in a for a in avisos)


def test_el_validador_avisa_si_el_vocabulario_diverge():
    cfg = dict(_cfg())
    cfg["procedencia"] = dict(cfg["procedencia"])
    cfg["procedencia"]["vocabulario"] = {"inventada": {"oficial": True}}
    avisos = validar_procedencias(cfg)
    assert any("vocabulario" in a for a in avisos)


# ---------------------------------------------------------------------------
# 5. COMPOSICIÓN
# ---------------------------------------------------------------------------


def _aportes(cfg, *senales):
    aportes = [Aporte(s, 0.2) for s in senales]
    return anotar_procedencias(aportes, cfg, {"region": "nea"})


@pytest.mark.parametrize(
    "senales, esperado",
    [
        (("clima_lluvia", "rio_umbral"), "solo_origen_oficial"),
        (("clima_lluvia", "caudal"), "mixta"),
        (("caudal", "tasa_base"), "solo_juicio_propio"),
        (("clima_lluvia", "senal_inventada"), "con_senal_sin_declarar"),
    ],
)
def test_composicion_por_las_clases_presentes(senales, esperado):
    cfg = _cfg()
    assert composicion_de_aportes(_aportes(cfg, *senales), cfg)["composicion"] == esperado


def test_alcanza_un_peso_propio_para_que_deje_de_ser_solo_oficial():
    """La lectura conservadora: no se promedia, se degrada."""
    cfg = _cfg()
    muchos = _aportes(cfg, "clima_lluvia", "rio_umbral", "indice_fuego", "caudal")
    assert composicion_de_aportes(muchos, cfg)["composicion"] == "mixta"


def test_la_composicion_dice_tambien_que_el_peso_es_propio():
    cfg = _cfg()
    comp = composicion_de_aportes(_aportes(cfg, "clima_lluvia"), cfg)
    assert comp["composicion"] == "solo_origen_oficial"
    # ...y aun así el número pasó por un peso sin calibrar.
    assert comp["peso"] == "juicio_propio_sin_calibrar"


# ---------------------------------------------------------------------------
# 6. LA PROCEDENCIA VIAJA HASTA EL DESGLOSE QUE SE PERSISTE
# ---------------------------------------------------------------------------


def test_el_desglose_lleva_la_procedencia_de_cada_lectura():
    """`amenazas.senales` es lo que lee la pantalla: sin esto no llega nunca."""
    cfg = _cfg()
    aportes = [
        Aporte("clima_lluvia", 0.3, fenomeno="lluvia", rol="pronostico"),
        Aporte("caudal", 0.2, fenomeno="crecida", rol="pronostico"),
    ]
    anotar_procedencias(aportes, cfg, {"region": "nea"})
    _, desglose = combinar_aportes(aportes, cfg)
    assert desglose["lluvia"]["procedencia"]["dominante"] == (
        "umbral_oficial_climatologico"
    )
    assert desglose["lluvia"]["procedencia"]["organismos"] == ["smn"]
    assert desglose["crecida"]["procedencia"]["dominante"] == (
        "juicio_propio_sin_calibrar"
    )
    # Y también pegada a cada detalle, porque dentro de un fenómeno pueden
    # convivir clases distintas y el resumen del grupo no las distingue.
    assert desglose["lluvia"]["detalles"][0]["procedencia"]["clase"]


def test_dentro_de_un_fenomeno_pueden_convivir_un_umbral_oficial_y_un_peso_propio():
    """El caso que hace que la distinción no sea trivial: `crecida`.

    `rio_umbral` compara contra el nivel de alerta OFICIAL del INA y `caudal` es
    una rampa nuestra sobre una razón. Los dos son el fenómeno `crecida` y el
    motor los combina por máximo: el número final puede venir de cualquiera de
    los dos, y por eso la clase del DOMINANTE no alcanza y va también el
    conjunto completo.
    """
    cfg = _cfg()
    aportes = [Aporte("rio_umbral", 0.5, fenomeno="crecida", rol="observacion"),
               Aporte("caudal", 0.2, fenomeno="crecida", rol="pronostico")]
    anotar_procedencias(aportes, cfg, None)
    _, desglose = combinar_aportes(aportes, cfg)
    assert desglose["crecida"]["procedencia"]["clases"] == [
        "juicio_propio_sin_calibrar",
        "umbral_oficial_operativo",
    ]
    assert desglose["crecida"]["procedencia"]["dominante"] == "umbral_oficial_operativo"


def test_una_amenaza_real_sale_con_su_composicion():
    cfg = _cfg()
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[],
        clima={"mm_12h": 300.0, "punto": "-40,-70", "muestras": 12},
        subida_rio=None,
        tasa_base=(0, 0.0),
        tiene_puente=False,
        ventana_horas=24,
        desde=AHORA,
        cfg=cfg,
        ahora=AHORA,
        zona={"region": "patagonia_norte", "altitud": "llanura"},
    )
    assert amenaza is not None
    assert amenaza.composicion == "solo_origen_oficial"
    assert amenaza.procedencia["clases"] == {"umbral_oficial_calibrado_impacto": 1}
    assert amenaza.procedencia["peso"] == "juicio_propio_sin_calibrar"


def test_el_cierre_confirmado_declara_que_su_1_00_no_es_una_calibracion():
    """El único estado que el sistema afirma con certeza también dice de qué es.

    Sin esto, el `1,00` del bloqueo duro sería el único número del motor sin
    procedencia, y es justo el que más se mira.
    """
    cfg = _cfg()
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[
            {
                "id": 7,
                "tipo": "corte_total",
                "ruta": "RN9",
                "fuentes": ["vialidad_nacional"],
                "confianza": 0.9,
                "ocurrido_desde": AHORA,
                "ocurrido_hasta": None,
                "naturaleza_ventana": "observada",
            }
        ],
        clima=None,
        subida_rio=None,
        tasa_base=(0, 0.0),
        tiene_puente=False,
        ventana_horas=24,
        desde=AHORA,
        cfg=cfg,
        ahora=AHORA,
        ruta_tramo="RN9",
    )
    assert amenaza is not None and amenaza.forzada_por_cierre
    assert amenaza.composicion == "solo_origen_oficial"
    assert amenaza.aportes[0].procedencia["clase"] == "afirmacion_de_autoridad"


# ---------------------------------------------------------------------------
# 7. LA BASE NO ACEPTA TEXTO LIBRE
# ---------------------------------------------------------------------------


def test_la_base_rechaza_una_calibracion_fuera_del_vocabulario(cursor):
    """El CHECK es lo que impide que esto se vuelva decorativo en dos meses."""
    psycopg = pytest.importorskip("psycopg")
    cursor.execute("SELECT id FROM amenazas ORDER BY id DESC LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:  # pragma: no cover
        pytest.skip("no hay amenazas en la base")
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            "INSERT INTO amenaza_evidencia (amenaza_id, senal, calibracion) "
            "VALUES (%s, 'inventada', 'bastante confiable la verdad')",
            (fila["id"],),
        )


def test_la_base_acepta_todo_el_vocabulario(cursor):
    cursor.execute("SELECT id FROM amenazas ORDER BY id DESC LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:  # pragma: no cover
        pytest.skip("no hay amenazas en la base")
    for clase in CALIBRACIONES:
        cursor.execute(
            "INSERT INTO amenaza_evidencia (amenaza_id, senal, calibracion) "
            "VALUES (%s, 'prueba', %s)",
            (fila["id"], clase),
        )


# ---------------------------------------------------------------------------
# 8. RETENCIÓN: cambiar de qué está hecho el número es un cambio
# ---------------------------------------------------------------------------


def _amenaza(composicion: str):
    from core.probabilidad import Amenaza

    return Amenaza(
        tramo_id=1, ventana_horas=24, desde=AHORA, hasta=AHORA + timedelta(hours=24),
        probabilidad=0.30, estado="INFO", forzada_por_cierre=False, aportes=[],
        composicion=composicion,
    )


def test_cambiar_de_composicion_se_registra_aunque_no_se_mueva_la_probabilidad():
    """Pasar de `solo_origen_oficial` a `mixta` es afirmar otra cosa."""
    from core.probabilidad import cambio_significativo

    anterior = {
        "estado": "INFO", "probabilidad": 0.30, "calculado_en": AHORA,
        "riesgo": None, "composicion": "solo_origen_oficial",
    }
    assert cambio_significativo(anterior, _amenaza("mixta"), AHORA, _cfg()) is True
    assert (
        cambio_significativo(anterior, _amenaza("solo_origen_oficial"), AHORA, _cfg())
        is False
    )


def test_una_fila_anterior_a_la_061_se_reescribe_una_vez():
    """`composicion` NULL es una diferencia real: así se puebla la columna sola."""
    from core.probabilidad import cambio_significativo

    anterior = {
        "estado": "INFO", "probabilidad": 0.30, "calculado_en": AHORA,
        "riesgo": None, "composicion": None,
    }
    assert cambio_significativo(anterior, _amenaza("mixta"), AHORA, _cfg()) is True


def test_sin_saber_la_composicion_anterior_no_se_concluye_nada():
    """Clave ausente = quien llamó no sabe, y de eso no se deduce un cambio."""
    from core.probabilidad import cambio_significativo

    anterior = {"estado": "INFO", "probabilidad": 0.30, "calculado_en": AHORA}
    assert cambio_significativo(anterior, _amenaza("mixta"), AHORA, _cfg()) is False
