"""v4: el segundo ojo (viento y lluvia observados) y la capa de moduladores.

Lo que se prueba, en orden de importancia:
  1. observacion y pronostico del mismo fenomeno NO se suman: van por maximo x
     corroboracion, y la lectura verde no corrobora pero queda escrita;
  2. un modulador no crea amenaza, no aporta por si solo, deja rastro, y NUNCA
     lleva un fenomeno por encima de `base x factor_max` (la prueba del tope);
  3. las dos señales nuevas declaran procedencia (nada sale `no_declarada`).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    Amenaza,
    Aporte,
    _tabla_fenomeno_rol,
    aporte_lluvia_observada,
    aporte_viento_observado,
    cargar_reglas,
    combinar_aportes,
    evaluar_tramo,
    factor_por_puntos,
    modulador_antecedente,
    modulador_humo,
    modulador_puente,
    procedencia_de_senal,
    resolver_moduladores,
    validar_procedencias,
)

AHORA = datetime(2026, 8, 16, 15, 0, tzinfo=timezone.utc)
ZONA_NEA = {"zona": "CHACO", "region": "nea", "altitud": "llanura", "zonda": False}
ZONA_SIN_REGION = {"zona": "X", "region": None, "altitud": "llanura", "zonda": False}


@pytest.fixture()
def cfg():
    return cargar_reglas()


def viento(kmh, horas=0.5, dist=12.0):
    return {
        "estacion": "Resistencia Aero", "viento_kmh": kmh, "estado_tiempo": "Despejado",
        "medido_en": (AHORA - timedelta(hours=horas)).isoformat(),
        "horas_desde_medicion": horas, "distancia_km": dist,
    }


def lluvia(mm12, mm24=None, horas=0.5):
    return {
        "fuente": "ina-pluviometro", "estacion": "Pedro Luro", "mm_12h": mm12,
        "mm_24h": mm12 if mm24 is None else mm24, "muestras": 24,
        "medido_en": (AHORA - timedelta(hours=horas)).isoformat(),
        "horas_desde_medicion": horas, "distancia_km": 8.0,
    }


def clima_viento(rafaga, pico=AHORA):
    return {
        "punto": "-27.45,-58.98", "distancia_km": 3.0, "muestras": 12,
        "mm_12h": 0.0, "mm_12h_pico": pico, "mm_24h": 0.0, "mm_24h_pico": pico,
        "rafaga_kmh": rafaga, "viento_kmh": 0.0, "rafaga_pico": pico,
        "nieve_cm_24h": 0.0, "nieve_pico": pico, "nieve_mm_eq_12h": 0.0, "nieve_mm_eq_24h": 0.0,
    }


# ---------------------------------------------------------------------------
# Viento observado
# ---------------------------------------------------------------------------


def test_viento_observado_clasifica_con_el_umbral_de_sostenido_de_la_region(cfg):
    ap, verde = aporte_viento_observado(viento(60.0), 6, cfg, ZONA_NEA)
    assert verde is None and ap is not None
    assert ap.fenomeno == "viento" and ap.rol == "observacion"
    assert ap.detalle["nivel"] == "amarillo"          # llanura: sostenido 55/75/90
    assert ap.detalle["variable"] == "sostenido_kmh"
    assert ap.detalle["umbral_aplicado_kmh"] == 55
    peso = cfg["peso_por_nivel"]["viento"]["amarillo"]
    assert ap.valor == pytest.approx(peso * ap.detalle["frescura"], abs=1e-3)


def test_viento_observado_no_usa_la_escala_de_rafaga(cfg):
    # 60 km/h SOSTENIDOS son amarillo en llanura; contra la escala de rafaga
    # (65) serian verde. Si alguien cambia la variable, esto se cae.
    ap, _ = aporte_viento_observado(viento(60.0), 6, cfg, ZONA_NEA)
    assert ap is not None and ap.detalle["nivel"] == "amarillo"


def test_viento_observado_verde_es_lectura_no_aporte(cfg):
    ap, verde = aporte_viento_observado(viento(20.0), 6, cfg, ZONA_NEA)
    assert ap is None and verde is not None
    assert verde.valor == 0.0
    assert verde.detalle["aporta"] is False and verde.detalle["nivel"] == "verde"
    assert verde.rol == "observacion"   # desde ahi mira, aunque no corrobore


def test_viento_observado_no_se_extrapola_a_ventanas_largas(cfg):
    assert aporte_viento_observado(viento(90.0), 24, cfg, ZONA_NEA) == (None, None)
    assert aporte_viento_observado(viento(90.0), 168, cfg, ZONA_NEA) == (None, None)


def test_viento_observado_sin_region_o_vencido_no_emite(cfg):
    assert aporte_viento_observado(viento(90.0), 6, cfg, ZONA_SIN_REGION) == (None, None)
    vieja = viento(90.0, horas=cfg["viento_observado"]["vigencia_horas"] + 1)
    assert aporte_viento_observado(vieja, 6, cfg, ZONA_NEA) == (None, None)


def test_observacion_y_pronostico_de_viento_no_se_suman_se_corroboran(cfg):
    """El caso que define la v4: pronostico en curso + estacion que lo ve."""
    pron = evaluar_tramo(
        tramo_id=1, eventos=[], clima=clima_viento(95.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
    )
    juntos = evaluar_tramo(
        tramo_id=1, eventos=[], clima=clima_viento(95.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
        viento_obs=viento(80.0),
    )
    g_solo = pron.senales["viento"]
    g_juntos = juntos.senales["viento"]
    # Solo: en curso y sin respaldo -> penalizado.
    assert g_solo["motivo"] == "pronostico_en_curso_sin_respaldo"
    assert g_solo["factor_corroboracion"] == cfg["correlacion"]["corroboracion"]["factor_pronostico_sin_respaldo"]
    # Juntos: dos roles, factor > 1, y el aporte es MAXIMO x factor, no suma.
    assert g_juntos["corroborada"] is True
    assert sorted(g_juntos["roles"]) == ["observacion", "pronostico"]
    assert g_juntos["factor_corroboracion"] == cfg["correlacion"]["corroboracion"]["factor_por_rol_extra"]
    assert g_juntos["base"] == pytest.approx(max(a["aporte"] for a in g_juntos["detalles"]), abs=1e-4)
    assert g_juntos["aporte"] < sum(a["aporte"] for a in g_juntos["detalles"])
    assert juntos.probabilidad > pron.probabilidad


def test_lectura_verde_no_corrobora_pero_queda_escrita(cfg):
    """El pronostico que la estacion NO ve sigue penalizado, y la amenaza lo dice."""
    am = evaluar_tramo(
        tramo_id=1, eventos=[], clima=clima_viento(95.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
        viento_obs=viento(18.0, dist=11.5),
    )
    g = am.senales["viento"]
    assert g["corroborada"] is False
    assert g["motivo"] == "pronostico_en_curso_sin_respaldo"
    assert g["roles"] == ["pronostico"]
    neg = g["observacion_negativa"]
    assert neg["confirma"] is False and neg["nivel"] == "verde"
    assert neg["magnitud"] == 18.0 and neg["distancia_km"] == 11.5
    # La lectura viaja aparte de los aportes: no puede contar como rol.
    assert all(a.senal != "viento_observado" for a in am.aportes)
    assert [l.senal for l in am.lecturas] == ["viento_observado"]
    assert am.lecturas[0].valor == 0.0


def test_la_lectura_verde_no_crea_amenaza_sola(cfg):
    assert evaluar_tramo(
        tramo_id=1, eventos=[], clima=None, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
        viento_obs=viento(18.0),
    ) is None


def test_viento_observado_fuerte_crea_amenaza_sin_pronostico(cfg):
    am = evaluar_tramo(
        tramo_id=1, eventos=[], clima=None, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
        viento_obs=viento(80.0),
    )
    assert am is not None
    assert am.senales["viento"]["roles"] == ["observacion"]
    assert am.senales["viento"]["motivo"] == "rol_unico"


# ---------------------------------------------------------------------------
# Lluvia observada (cableada; se activa cuando haya pluviometros cargados)
# ---------------------------------------------------------------------------


def test_lluvia_observada_usa_el_umbral_de_12h_y_24h_del_smn(cfg):
    ap, verde = aporte_lluvia_observada(lluvia(45.0), 6, cfg, ZONA_NEA)
    assert ap is not None and verde is None
    assert ap.fenomeno == "lluvia" and ap.rol == "observacion"
    assert ap.detalle["nivel"] == "amarillo" and ap.detalle["ventana_umbral_h"] == 12
    ap2, verde2 = aporte_lluvia_observada(lluvia(3.0), 6, cfg, ZONA_NEA)
    assert ap2 is None and verde2 is not None and verde2.detalle["nivel"] == "verde"


def test_lluvia_observada_no_se_extrapola(cfg):
    assert aporte_lluvia_observada(lluvia(200.0), 72, cfg, ZONA_NEA) == (None, None)


def test_las_dos_senales_nuevas_declaran_procedencia(cfg):
    assert validar_procedencias(cfg) == []
    for senal in ("viento_observado", "lluvia_observada"):
        p = procedencia_de_senal(senal, cfg, ZONA_NEA)
        assert p["declarada"] and p["oficial"] and p["organismo"] == "smn"


def test_tabla_fenomeno_rol_cuenta_la_lectura_verde_como_observacion_que_no_aporta(cfg):
    ap = Aporte("clima_rafaga", 0.25, {}, fenomeno="viento", rol="pronostico")
    verde = aporte_viento_observado(viento(10.0), 6, cfg, ZONA_NEA)[1]
    am = Amenaza(1, 6, AHORA, AHORA, 0.2, "INFO", False, [ap], lecturas=[verde])
    t = _tabla_fenomeno_rol([am])
    assert t["viento"]["pronostico"] == {"filas": 1, "aportan": 1, "senales": ["clima_rafaga"]}
    assert t["viento"]["observacion"] == {"filas": 1, "aportan": 0, "senales": ["viento_observado"]}


# ---------------------------------------------------------------------------
# Moduladores
# ---------------------------------------------------------------------------


def test_factor_por_puntos_interpola_y_satura():
    puntos = [[20, 0.85], [50, 1.0], [80, 1.15], [95, 1.30]]
    assert factor_por_puntos(50, puntos, 0.85, 1.30) == 1.0
    assert factor_por_puntos(65, puntos, 0.85, 1.30) == pytest.approx(1.075)
    assert factor_por_puntos(0, puntos, 0.85, 1.30) == 0.85     # no extrapola
    assert factor_por_puntos(100, puntos, 0.85, 1.30) == 1.30
    assert factor_por_puntos(None, puntos, 0.85, 1.30, sin_dato=1.0) == 1.0


def test_antecedente_sin_dato_o_viejo_es_neutro_y_lo_dice(cfg):
    m = modulador_antecedente({"api_percentil": None, "dias_atraso": 1}, cfg)
    assert m.factor == 1.0 and m.aplicado is False and m.motivo == "sin_dato"
    m = modulador_antecedente({"api_percentil": 99.0, "dias_atraso": 10}, cfg)
    assert m.factor == 1.0 and m.aplicado is False and m.motivo == "dato_viejo"
    assert modulador_antecedente(None, cfg) is None
    m = modulador_antecedente({"api_percentil": 95.0, "dias_atraso": 1}, cfg)
    assert m.factor == cfg["moduladores"]["precipitacion_antecedente"]["techo"] and m.aplicado


def test_un_modulador_no_crea_amenaza(cfg):
    assert evaluar_tramo(
        tramo_id=1, eventos=[], clima=None, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=True, ventana_horas=6, desde=AHORA, cfg=cfg, zona=ZONA_NEA,
        antecedente={"api_percentil": 99.0, "dias_atraso": 0},
        humo={"estacion": "X", "estado_tiempo": "Humo", "mecanismo": "humo", "distancia_km": 5.0},
    ) is None


def test_modulador_sube_lluvia_y_deja_rastro_de_punta_a_punta(cfg):
    ap = Aporte("clima_lluvia", 0.30, {"horas_antelacion": 24}, fenomeno="lluvia", rol="pronostico")
    m = modulador_antecedente({"api_percentil": 95.0, "dias_atraso": 1, "api_mm": 80.0}, cfg)
    p_sin, d_sin = combinar_aportes([ap], cfg)
    p_con, d_con = combinar_aportes([ap], cfg, [m])
    g = d_con["lluvia"]
    assert p_con == pytest.approx(0.30 * 1.30) and p_con > p_sin
    assert g["aporte_sin_modular"] == pytest.approx(0.30) and g["aporte"] == pytest.approx(0.39)
    assert g["factor_modulacion"] == 1.30 and g["topeado_por_modulacion"] is False
    r = g["moduladores"][0]
    assert (r["modulador"], r["fenomeno"], r["factor"], r["aplicado"]) == (
        "precipitacion_antecedente", "lluvia", 1.30, True)
    assert r["valor"] == 95.0 and r["organismo"] == "conae"


def test_la_prueba_del_tope_el_modulador_no_pasa_de_base_por_factor_max(cfg):
    """Corroborado (x1,20) y saturado (x1,30) daria x1,56: se queda en x1,40."""
    factor_max = cfg["correlacion"]["corroboracion"]["factor_max"]
    aportes = [
        Aporte("clima_lluvia", 0.30, {"horas_antelacion": 0}, fenomeno="lluvia", rol="pronostico"),
        Aporte("evento_agua_sobre_calzada", 0.20, {}, fenomeno="lluvia", rol="reporte"),
    ]
    m = modulador_antecedente({"api_percentil": 99.0, "dias_atraso": 0}, cfg)
    p, d = combinar_aportes(aportes, cfg, [m])
    g = d["lluvia"]
    assert g["corroborada"] and g["factor_corroboracion"] == 1.20
    assert g["aporte_sin_modular"] == pytest.approx(0.36)
    assert g["topeado_por_modulacion"] is True
    assert g["tope_modulacion"] == pytest.approx(0.30 * factor_max)
    assert p == pytest.approx(0.30 * factor_max)
    assert p < 0.36 * 1.30


def test_ni_el_suelo_mas_saturado_convierte_una_llovizna_en_watch(cfg):
    ap = Aporte("clima_lluvia", cfg["peso_por_nivel"]["lluvia"]["amarillo"], {"horas_antelacion": 24},
                fenomeno="lluvia", rol="pronostico")
    m = modulador_antecedente({"api_percentil": 100.0, "dias_atraso": 0}, cfg)
    p, _ = combinar_aportes([ap], cfg, [m])
    assert p < cfg["umbrales"]["watch"]
    assert p <= cfg["peso_por_nivel"]["lluvia"]["amarillo"] * cfg["correlacion"]["corroboracion"]["factor_max"] + 1e-9


def test_el_tope_no_frena_a_los_que_bajan(cfg):
    ap = Aporte("rio_umbral", 0.55, {}, fenomeno="crecida", rol="observacion")
    puente = modulador_puente(True, False, cfg)
    p, d = combinar_aportes([ap], cfg, [puente])
    assert p == pytest.approx(0.55 * 0.30)
    assert d["crecida"]["topeado_por_modulacion"] is False


def test_puente_y_antecedente_conviven_y_el_puente_topea_el_conjunto(cfg):
    aportes = [
        Aporte("clima_lluvia", 0.55, {"horas_antelacion": 24}, fenomeno="lluvia", rol="pronostico"),
        Aporte("rio_umbral", 0.55, {}, fenomeno="crecida", rol="observacion"),
    ]
    mods = resolver_moduladores(cfg, tiene_puente=True, confirmado=False,
                                antecedente={"api_percentil": 95.0, "dias_atraso": 0})
    assert [m.nombre for m in mods] == ["puente", "precipitacion_antecedente"]
    p, d = combinar_aportes(aportes, cfg, mods)
    assert p <= cfg["moduladores"]["puente"]["tope_conjunto"] + 1e-9
    for fen in ("lluvia", "crecida"):
        assert [m["modulador"] for m in d[fen]["moduladores"]] == ["puente", "precipitacion_antecedente"]
        assert d[fen]["factor_modulacion"] == pytest.approx(0.30 * 1.30)


def test_humo_modula_el_indice_de_fuego_pero_no_un_foco_ya_confirmado(cfg):
    humo = {"estacion": "Neuquen Aero", "estado_tiempo": "Humo", "mecanismo": "humo",
            "distancia_km": 20.0, "medido_en": AHORA.isoformat(), "horas_desde_medicion": 1.0}
    m = modulador_humo(humo, cfg)
    indice = Aporte("indice_fuego", 0.12, {"horas_antelacion": 0}, fenomeno="fuego", rol="pronostico")
    p, d = combinar_aportes([indice], cfg, [m])
    g = d["fuego"]
    assert g["moduladores"][0]["aplicado"] is True
    assert g["aporte"] == pytest.approx(g["aporte_sin_modular"] * cfg["moduladores"]["humo_observado"]["factor"])
    # Foco confirmado por mecanismo dominante: el humo ya esta adentro del 0,40.
    foco = Aporte("foco_calor", 0.40, {"confirmado_por_mecanismo": True}, fenomeno="fuego", rol="observacion")
    p2, d2 = combinar_aportes([indice, foco], cfg, [m])
    r = d2["fuego"]["moduladores"][0]
    assert r["aplicado"] is False and r["motivo"] == "confirmacion_ya_en_la_senal_dominante"
    assert d2["fuego"]["aporte"] == pytest.approx(d2["fuego"]["aporte_sin_modular"])


def test_moduladores_no_tocan_los_grupos_sin_fenomeno(cfg):
    ap = Aporte("tasa_base", 0.10, {})
    mods = resolver_moduladores(cfg, tiene_puente=True, antecedente={"api_percentil": 99.0, "dias_atraso": 0})
    p, d = combinar_aportes([ap], cfg, mods)
    assert p == pytest.approx(0.10) and "moduladores" not in d["tasa_base"]


def test_los_moduladores_declaran_factor_y_justificacion(cfg):
    for nombre, bloque in cfg["moduladores"].items():
        assert bloque.get("fenomenos"), nombre
        assert bloque.get("justificacion"), f"{nombre} sin justificacion: va sin calibrar y hay que decirlo"
        assert "factor" in bloque or "puntos" in bloque, nombre
