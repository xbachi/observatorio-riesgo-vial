"""Tests del motor de probabilidad por tramo (core/probabilidad.py).

Todos puros: el motor separa a proposito las funciones de calculo de las de
lectura de base, asi que las reglas se testean sin Postgres.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    ESTADOS,
    Amenaza,
    aplicar_trampa_del_puente,
    Aporte,
    aporte_caudal,
    aporte_evento,
    aporte_rio,
    aporte_tasa_base,
    aportes_clima,
    cambio_significativo,
    cargar_reglas,
    combinar_noisy_or,
    es_cierre_confirmado,
    estado_por_probabilidad,
    evaluar_tramo,
    factor_frescura,
    factor_solape,
    rampa,
    rutas_compatibles,
    solape_horas,
)

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def cfg():
    return cargar_reglas()


def evento(**kwargs) -> dict:
    base = {
        "id": 1,
        "tipo": "corte_total",
        "severidad": "alta",
        "ruta": "RN9",
        "resumen": "corte",
        "confianza": 0.70,
        "probabilidad_ocurrencia": None,
        "ocurrido_desde": AHORA - timedelta(hours=1),
        "ocurrido_hasta": None,
        "ultima_actualizacion": AHORA,
        "naturaleza_ventana": "observada",
        "contradicciones": None,
        "fuentes": ["vialidad_nacional"],
        "observaciones": [10],
        "ultima_observacion": 10,
    }
    return base | kwargs


# ---------------------------------------------------------------------------
# Configuracion
# ---------------------------------------------------------------------------


def test_config_tiene_las_claves(cfg):
    for clave in (
        "version",
        "ventanas_horas",
        "matching",
        "umbrales",
        "tope_probabilidad",
        "cierre_confirmado",
        "eventos",
        "alertas_smn",
        "clima",
        "rio",
        "tasa_base",
        "puentes",
    ):
        assert clave in cfg, f"falta {clave} en reglas_probabilidad.yaml"


def test_umbrales_ordenados(cfg):
    u = cfg["umbrales"]
    assert 0 < u["watch"] < u["warning"] < u["critical"] <= 1


def test_tope_de_puente_por_debajo_de_watch(cfg):
    """Sin confirmacion, lo hidrico no puede pasar de INFO. Es la regla, no un numero suelto."""
    assert cfg["puentes"]["tope_sin_confirmacion"] < cfg["umbrales"]["watch"]


def test_todos_los_tipos_de_evento_tienen_peso(cfg):
    tipos = {
        "corte_total", "corte_parcial", "restriccion_vehicular", "obra",
        "agua_sobre_calzada", "nieve_hielo", "viento_fuerte", "visibilidad_reducida",
        "accidente", "frontera_cerrada", "frontera_demora", "conflicto_anunciado",
        "manifestacion_en_curso", "otro",
    }
    assert tipos <= set(cfg["eventos"]["peso_por_tipo"]), "falta un tipo del enum tipo_evento"


# ---------------------------------------------------------------------------
# Combinacion
# ---------------------------------------------------------------------------


def test_noisy_or_vacio_es_cero():
    assert combinar_noisy_or([]) == 0.0


def test_noisy_or_acumula_sin_pasarse_de_uno():
    assert combinar_noisy_or([0.5, 0.5]) == pytest.approx(0.75)
    assert combinar_noisy_or([0.9, 0.9, 0.9]) < 1.0


def test_noisy_or_es_monotono():
    assert combinar_noisy_or([0.3]) < combinar_noisy_or([0.3, 0.1])


def test_noisy_or_acota_valores_fuera_de_rango():
    assert combinar_noisy_or([2.0]) == 1.0
    assert combinar_noisy_or([-1.0]) == 0.0


def test_rampa():
    assert rampa(None, 10, 20, 0.5) == 0.0
    assert rampa(5, 10, 20, 0.5) == 0.0
    assert rampa(15, 10, 20, 0.5) == pytest.approx(0.25)
    assert rampa(99, 10, 20, 0.5) == 0.5


# ---------------------------------------------------------------------------
# Factores
# ---------------------------------------------------------------------------


def test_frescura_decae_pero_tiene_piso(cfg):
    assert factor_frescura(0, cfg) == 1.0
    assert factor_frescura(12, cfg) == pytest.approx(0.5)
    assert factor_frescura(1000, cfg) == cfg["eventos"]["piso_frescura"]


def test_frescura_sin_dato_no_penaliza(cfg):
    assert factor_frescura(None, cfg) == 1.0


def test_solape_horas():
    fin = AHORA + timedelta(hours=6)
    assert solape_horas(None, None, AHORA, fin) == 6.0
    assert solape_horas(AHORA + timedelta(hours=7), None, AHORA, fin) == 0.0
    assert solape_horas(None, AHORA - timedelta(hours=1), AHORA, fin) == 0.0
    assert solape_horas(None, AHORA + timedelta(hours=3), AHORA, fin) == 3.0


def test_factor_solape_ventana_abierta_es_total(cfg):
    assert factor_solape(None, None, AHORA, AHORA + timedelta(hours=24), cfg) == 1.0


def test_factor_solape_tiene_piso(cfg):
    """Un evento que termina en 1 h no desaparece de la ventana de 24 h."""
    f = factor_solape(None, AHORA + timedelta(hours=1), AHORA, AHORA + timedelta(hours=24), cfg)
    assert f == cfg["eventos"]["piso_solape"]


# ---------------------------------------------------------------------------
# Aporte de un evento
# ---------------------------------------------------------------------------


def test_aporte_evento_usa_peso_confianza_y_naturaleza(cfg):
    ap = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA)
    esperado = cfg["eventos"]["peso_por_tipo"]["corte_total"] * 0.70  # frescura/solape/nat = 1
    assert ap is not None
    assert ap.valor == pytest.approx(esperado)
    assert ap.senal == "evento_corte_total"
    assert ap.event_id == 1 and ap.observation_id == 10


def test_aporte_evento_fuera_de_ventana_es_none(cfg):
    fuera = evento(ocurrido_desde=AHORA + timedelta(days=3), ocurrido_hasta=AHORA + timedelta(days=4))
    assert aporte_evento(fuera, AHORA, AHORA + timedelta(hours=6), cfg, AHORA) is None


def test_aporte_evento_pronosticado_pesa_menos_que_observado(cfg):
    obs = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA)
    pron = aporte_evento(
        evento(naturaleza_ventana="pronosticada"), AHORA, AHORA + timedelta(hours=6), cfg, AHORA
    )
    assert pron.valor < obs.valor


def test_probabilidad_ocurrencia_multiplica_y_null_no_aplica(cfg):
    """Etapa E: `probabilidad_ocurrencia` NULL es ausencia de dato, no 0 ni 1."""
    sin = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA)
    con = aporte_evento(
        evento(probabilidad_ocurrencia=0.4), AHORA, AHORA + timedelta(hours=6), cfg, AHORA
    )
    assert con.valor == pytest.approx(sin.valor * 0.4)
    assert "probabilidad_ocurrencia" not in sin.detalle


def test_alerta_smn_no_usa_el_peso_del_tipo(cfg):
    """Una alerta pronosticada sobre un area grande no pesa como un hecho en la calzada."""
    alerta = evento(tipo="viento_fuerte", severidad="media", fuentes=["smn_alertas"])
    ap = aporte_evento(alerta, AHORA, AHORA + timedelta(hours=6), cfg, AHORA)
    assert ap.senal == "alerta_smn"
    esperado = cfg["alertas_smn"]["peso_por_severidad"]["media"] * 0.70
    assert ap.valor == pytest.approx(esperado)


# ---------------------------------------------------------------------------
# Clima, rio, tasa base
# ---------------------------------------------------------------------------


def test_clima_por_debajo_del_umbral_no_aporta(cfg):
    assert aportes_clima({"precipitacion_mm": 2.0, "rafaga_kmh": 10.0}, cfg) == []


def test_clima_aporta_lluvia_y_rafaga(cfg):
    aportes = aportes_clima({"precipitacion_mm": 100.0, "rafaga_kmh": 200.0}, cfg)
    senales = {a.senal: a.valor for a in aportes}
    assert senales["clima_lluvia"] == cfg["clima"]["lluvia"]["peso_max"]
    assert senales["clima_rafaga"] == cfg["clima"]["rafaga"]["peso_max"]


def test_rio_no_aplica_si_la_onda_no_llega_en_la_ventana(cfg):
    subida = {"subida_cm": 500, "propagacion_dias_min": 3}
    assert aporte_rio(subida, 24, cfg) is None
    assert aporte_rio(subida | {"propagacion_dias_min": 0}, 24, cfg) is not None


def test_tasa_base_sin_historia_suficiente_es_none(cfg):
    """Con dias de datos no se inventa un prior: devuelve None, no divide por cero."""
    assert aporte_tasa_base(5, 0.3, 24, cfg) is None
    assert aporte_tasa_base(0, 365.0, 24, cfg) is None
    assert aporte_tasa_base(0, 0.0, 24, cfg) is None


def test_tasa_base_se_topea(cfg):
    ap = aporte_tasa_base(1000, 30.0, 24, cfg)
    assert ap.valor == cfg["tasa_base"]["tope"]


# ---------------------------------------------------------------------------
# Estados
# ---------------------------------------------------------------------------


def test_estado_por_probabilidad(cfg):
    assert estado_por_probabilidad(0.0, cfg) == "INFO"
    assert estado_por_probabilidad(0.39, cfg) == "INFO"
    assert estado_por_probabilidad(0.40, cfg) == "WATCH"
    assert estado_por_probabilidad(0.65, cfg) == "WARNING"
    assert estado_por_probabilidad(0.85, cfg) == "CRITICAL"
    assert estado_por_probabilidad(1.0, cfg) == "CRITICAL"


def test_estados_conocidos():
    assert ESTADOS == ("INFO", "WATCH", "WARNING", "CRITICAL")


# ---------------------------------------------------------------------------
# Bloqueo duro: cierre confirmado por autoridad vial
# ---------------------------------------------------------------------------


def test_cierre_de_autoridad_vial_es_bloqueo_duro(cfg):
    assert es_cierre_confirmado(evento(), AHORA, AHORA + timedelta(hours=6), cfg, "RN9")


def test_cierre_de_un_medio_no_es_bloqueo_duro(cfg):
    """Un medio puede reportar un corte, pero no tiene la potestad de cerrar."""
    assert not es_cierre_confirmado(
        evento(fuentes=["medios"]), AHORA, AHORA + timedelta(hours=6), cfg, "RN9"
    )


def test_corte_parcial_de_autoridad_no_es_bloqueo_duro(cfg):
    assert not es_cierre_confirmado(
        evento(tipo="corte_parcial"), AHORA, AHORA + timedelta(hours=6), cfg, "RN9"
    )


def test_cierre_en_otra_ruta_no_bloquea(cfg):
    """El match geometrico a 2 km agarra la ruta que cruza: no debe forzar CRITICAL."""
    assert not es_cierre_confirmado(evento(), AHORA, AHORA + timedelta(hours=6), cfg, "RN143")


def test_rutas_compatibles():
    assert rutas_compatibles("AU158", "RN158")
    assert rutas_compatibles(None, "RN9")
    assert rutas_compatibles("RN9", None)
    assert not rutas_compatibles("RN144", "RN143")


def test_cierre_anunciado_fuera_de_la_ventana_no_bloquea(cfg):
    lejano = evento(
        ocurrido_desde=AHORA + timedelta(days=3),
        ocurrido_hasta=AHORA + timedelta(days=4),
        naturaleza_ventana="anunciada",
    )
    assert not es_cierre_confirmado(lejano, AHORA, AHORA + timedelta(hours=6), cfg, "RN9")


def test_evaluar_tramo_cierre_confirmado_saltea_el_modelo(cfg):
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento()],
        clima={"precipitacion_mm": 0.0},
        subida_rio=None,
        tasa_base=(0, 0.0),
        tiene_puente=False,
        ventana_horas=6,
        desde=AHORA,
        cfg=cfg,
        ruta_tramo="RN9",
    )
    assert amenaza.estado == "CRITICAL"
    assert amenaza.forzada_por_cierre is True
    assert amenaza.probabilidad == cfg["cierre_confirmado"]["probabilidad"]
    assert [a.senal for a in amenaza.aportes] == ["cierre_confirmado"]


# ---------------------------------------------------------------------------
# Evaluacion de un tramo
# ---------------------------------------------------------------------------


def test_tramo_sin_ninguna_senal_no_genera_amenaza(cfg):
    assert (
        evaluar_tramo(
            tramo_id=1, eventos=[], clima=None, subida_rio=None, tasa_base=(0, 0.0),
            tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg,
        )
        is None
    )


def test_tramo_acumula_senales_y_no_pasa_del_tope(cfg):
    eventos = [evento(id=i, tipo="corte_total", fuentes=["medios"]) for i in range(1, 8)]
    amenaza = evaluar_tramo(
        tramo_id=1, eventos=eventos, clima={"precipitacion_mm": 200.0},
        subida_rio=None, tasa_base=(0, 0.0), tiene_puente=False,
        ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
    )
    assert amenaza.forzada_por_cierre is False
    assert amenaza.probabilidad <= cfg["tope_probabilidad"]
    assert amenaza.estado in ESTADOS


def test_senales_desglosadas_en_el_jsonb(cfg):
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="nieve_hielo", fuentes=["medios"])],
        clima={"precipitacion_mm": 100.0}, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
    )
    senales = amenaza.senales
    assert set(senales) == {"evento_nieve_hielo", "clima_lluvia"}
    assert all("aporte" in v for v in senales.values())


# ---------------------------------------------------------------------------
# La trampa del puente
# ---------------------------------------------------------------------------


def test_puente_sin_confirmacion_atenua_lo_hidrico_por_debajo_de_watch(cfg):
    aportes = [Aporte("clima_lluvia", 0.35, {}), Aporte("rio", 0.35, {})]
    resultado = aplicar_trampa_del_puente(aportes, tiene_puente=True, confirmado=False, cfg=cfg)
    assert combinar_noisy_or([a.valor for a in resultado]) <= cfg["puentes"]["tope_sin_confirmacion"]
    assert all(a.detalle.get("puente_sin_confirmacion") for a in resultado)


def test_puente_no_toca_las_senales_no_hidricas(cfg):
    aportes = [Aporte("evento_corte_total", 0.9, {})]
    resultado = aplicar_trampa_del_puente(aportes, tiene_puente=True, confirmado=False, cfg=cfg)
    assert resultado[0].valor == 0.9


def test_puente_con_confirmacion_no_atenua(cfg):
    aportes = [Aporte("clima_lluvia", 0.35, {})]
    resultado = aplicar_trampa_del_puente(aportes, tiene_puente=True, confirmado=True, cfg=cfg)
    assert resultado[0].valor == 0.35


def test_tramo_con_puente_e_inundacion_sin_confirmar_no_llega_a_watch(cfg):
    """El agua cruzando la ruta no prueba que el puente este cortado."""
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="agua_sobre_calzada", fuentes=["medios"], confianza=0.4)],
        clima={"precipitacion_mm": 200.0}, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=True, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
    )
    assert amenaza.estado == "INFO"
    assert amenaza.probabilidad < cfg["umbrales"]["watch"]


def test_tramo_con_puente_pero_corte_confirmado_por_autoridad(cfg):
    """Con confirmacion de autoridad la atenuacion no aplica: ahi si hay corte."""
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="agua_sobre_calzada", fuentes=["vialidad_nacional"])],
        clima={"precipitacion_mm": 200.0}, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=True, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
    )
    sin_puente = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="agua_sobre_calzada", fuentes=["vialidad_nacional"])],
        clima={"precipitacion_mm": 200.0}, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
    )
    assert amenaza.probabilidad == sin_puente.probabilidad


# ---------------------------------------------------------------------------
# Ventanas largas (la anticipacion hidrologica vive en dias, no en horas)
# ---------------------------------------------------------------------------


def test_ventanas_incluyen_horizontes_largos(cfg):
    """Sin 72/168 h las dos fuentes hidrologicas no califican nunca."""
    assert {6, 12, 24, 72, 168} <= set(cfg["ventanas_horas"])


def test_rio_califica_recien_en_ventana_larga(cfg):
    """Irai esta 2-3 dias aguas arriba de la RN14: a 24 h no puede aportar."""
    subida = {"subida_cm": 400, "propagacion_dias_min": 2}
    assert aporte_rio(subida, 24, cfg) is None
    assert aporte_rio(subida, 72, cfg) is not None
    assert aporte_rio(subida, 168, cfg) is not None


# ---------------------------------------------------------------------------
# Pronostico de caudal (GloFAS): senal RELATIVA, nunca umbral absoluto
# ---------------------------------------------------------------------------


def crecida(**kwargs) -> dict:
    base = {
        "punto": "uruguay_concordia",
        "caudal_hoy_m3s": 7193.5,
        "caudal_max_m3s": 12704.7,
        "razon": 1.766,
        "dispersion": 0.1674,
        "fecha_pico": "2026-08-21",
    }
    return base | kwargs


def test_caudal_estable_no_aporta(cfg):
    assert aporte_caudal(crecida(razon=1.0, dispersion=0.0), cfg) is None
    assert aporte_caudal(None, cfg) is None


def test_caudal_aporta_por_crecimiento_relativo(cfg):
    ap = aporte_caudal(crecida(), cfg)
    assert ap is not None and ap.senal == "caudal"
    assert 0 < ap.valor <= cfg["caudal"]["peso_max"]


def test_caudal_solo_no_alcanza_watch(cfg):
    """Sin curva nivel-caudal ni cota de calzada, esta senal no afirma un corte."""
    ap = aporte_caudal(crecida(razon=99.0, dispersion=0.0), cfg)
    assert ap.valor == cfg["caudal"]["peso_max"]
    assert ap.valor < cfg["umbrales"]["watch"]


def test_caudal_penaliza_ensamble_disperso(cfg):
    """(p75-p25)/caudal es la unica medida de incertidumbre que da la API."""
    cerrado = aporte_caudal(crecida(dispersion=0.0), cfg)
    abierto = aporte_caudal(crecida(dispersion=0.9), cfg)
    assert abierto.valor < cerrado.valor
    assert abierto.valor >= cerrado.valor * cfg["caudal"]["piso_factor_dispersion"]


def test_caudal_es_senal_hidrica_y_la_frena_el_puente(cfg):
    assert "caudal" in cfg["puentes"]["senales_hidricas"]
    aportes = [Aporte("caudal", 0.30, {})]
    resultado = aplicar_trampa_del_puente(aportes, tiene_puente=True, confirmado=False, cfg=cfg)
    assert resultado[0].valor < 0.30


# ---------------------------------------------------------------------------
# Atenuacion por ruta incompatible (tambien en el modelo, no solo en el bloqueo)
# ---------------------------------------------------------------------------


def test_evento_en_otra_ruta_se_atenua_fuerte(cfg):
    propio = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA, "RN9")
    ajeno = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA, "RP89")
    assert ajeno.valor == pytest.approx(propio.valor * cfg["eventos"]["factor_ruta_incompatible"])
    assert ajeno.detalle["ruta_incompatible"] is True


def test_evento_en_ruta_compatible_no_se_atenua(cfg):
    propio = aporte_evento(evento(), AHORA, AHORA + timedelta(hours=6), cfg, AHORA, "RN9")
    autopista = aporte_evento(evento(ruta="AU9"), AHORA, AHORA + timedelta(hours=6), cfg, AHORA, "RN9")
    assert autopista.valor == pytest.approx(propio.valor)
    assert "ruta_incompatible" not in autopista.detalle


def test_corte_de_ruta_vecina_no_deja_el_tramo_en_warning(cfg):
    """Una RP a 1,5 km de un corte en la RN40 puede estar perfectamente transitable."""
    corte = evento(tipo="corte_total", ruta="RN40", fuentes=["medios"])
    amenaza = evaluar_tramo(
        tramo_id=1, eventos=[corte], clima=None, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RP89",
    )
    assert amenaza.estado == "INFO"


# ---------------------------------------------------------------------------
# Retencion: registro de cambios, no muestreo
# ---------------------------------------------------------------------------


def amenaza(estado="WATCH", probabilidad=0.50) -> Amenaza:
    return Amenaza(
        tramo_id=1, ventana_horas=6, desde=AHORA, hasta=AHORA + timedelta(hours=6),
        probabilidad=probabilidad, estado=estado, forzada_por_cierre=False, aportes=[],
    )


def test_primera_amenaza_siempre_se_escribe(cfg):
    assert cambio_significativo(None, amenaza(), AHORA, cfg)


def test_amenaza_identica_no_se_reescribe(cfg):
    previa = {"estado": "WATCH", "probabilidad": 0.50, "calculado_en": AHORA}
    assert not cambio_significativo(previa, amenaza(), AHORA + timedelta(minutes=30), cfg)


def test_cambio_de_estado_se_escribe(cfg):
    previa = {"estado": "INFO", "probabilidad": 0.50, "calculado_en": AHORA}
    assert cambio_significativo(previa, amenaza("WATCH"), AHORA + timedelta(minutes=30), cfg)


def test_salto_de_probabilidad_se_escribe(cfg):
    previa = {"estado": "WATCH", "probabilidad": 0.42, "calculado_en": AHORA}
    assert cambio_significativo(previa, amenaza(probabilidad=0.62), AHORA + timedelta(minutes=30), cfg)


def test_heartbeat_fuerza_fila_aunque_nada_cambie(cfg):
    """El silencio no puede ser ambiguo entre 'no cambio' y 'no corrio'."""
    previa = {"estado": "WATCH", "probabilidad": 0.50, "calculado_en": AHORA}
    horas = cfg["retencion"]["heartbeat_horas"]
    assert cambio_significativo(previa, amenaza(), AHORA + timedelta(hours=horas), cfg)
