"""Tests del motor de probabilidad por tramo (core/probabilidad.py).

Todos puros: el motor separa a proposito las funciones de calculo de las de
lectura de base, asi que las reglas se testean sin Postgres.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.modelos import TipoEvento
from core.probabilidad import (
    ABSTENCIONES_CIERRE,
    ABSTENCION_GEOMETRIA_DISPERSA,
    ABSTENCION_OBSERVACION_LEJOS,
    ESTADOS,
    FENOMENOS,
    ROLES,
    Amenaza,
    _codigos_usables,
    abstencion_cierre,
    abstenciones_de_cierre,
    localizacion_de_cierre,
    aporte_prior_crecida,
    aporte_rio_umbral,
    combinar_aportes,
    factor_corroboracion,
    fenomeno_de_senal,
    fenomeno_de_tipo_evento,
    rol_de_senal,
    aporte_visibilidad,
    mecanismo_visibilidad,
    nivel_por_plazo,
    probabilidad_por_plazo,
    modulador_puente,
    resolver_moduladores,
    Aporte,
    aporte_caudal,
    aporte_evento,
    aporte_rio,
    aporte_rio_pronostico,
    aporte_tasa_base,
    aportes_clima,
    cambio_significativo,
    horas_de_latido,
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

# Zonas de referencia. Se usan las dos puntas de la escala del SMN a proposito:
# el NEA tiene los umbrales de lluvia mas altos y por CLIMATOLOGIA; la Patagonia
# sur los mas bajos y por IMPACTO medido. Que el mismo milimetraje de un nivel
# distinto en cada una es justamente lo que hay que testear.
ZONA_NEA = {"zona": "CHACO", "region": "nea", "altitud": "llanura", "zonda": False}
ZONA_PATAGONIA = {
    "zona": "SANTA CRUZ NORTE", "region": "patagonia_sur",
    "altitud": "llanura", "zonda": False,
}
ZONA_SIN_REGION = {"zona": "ALGO", "region": None, "altitud": "llanura", "zonda": False}


def clima(**kwargs) -> dict:
    """Lectura de grilla con la forma que devuelve `_leer_clima_por_tramo`."""
    base = {
        "punto": "-27.4500,-58.9800",
        "distancia_km": 3.2,
        "muestras": 12,
        "mm_12h": 0.0, "mm_12h_pico": AHORA,
        "mm_24h": 0.0, "mm_24h_pico": AHORA,
        "rafaga_kmh": 0.0, "viento_kmh": 0.0, "rafaga_pico": AHORA,
        "nieve_cm_24h": 0.0, "nieve_pico": AHORA,
        "nieve_mm_eq_12h": 0.0, "nieve_mm_eq_24h": 0.0,
    }
    return base | kwargs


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
        "rio_umbral",
        "tasa_base",
        "puentes",
        "correlacion",
    ):
        assert clave in cfg, f"falta {clave} en reglas_probabilidad.yaml"


def test_umbrales_ordenados(cfg):
    u = cfg["umbrales"]
    assert 0 < u["watch"] < u["warning"] < u["critical"] <= 1


def test_tope_de_puente_por_debajo_de_watch(cfg):
    """Sin confirmacion, lo hidrico no puede pasar de INFO. Es la regla, no un numero suelto.

    v4: el tope vive en la capa `moduladores` (`puente.tope_conjunto`)."""
    assert cfg["moduladores"]["puente"]["tope_conjunto"] < cfg["umbrales"]["watch"]


def test_todos_los_tipos_de_evento_tienen_peso(cfg):
    tipos = set(TipoEvento)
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


def test_alerta_smn_pesa_por_el_nivel_oficial_no_por_una_tabla_paralela(cfg):
    """La severidad de una alerta del SMN ES su nivel: se decodifica, no se re-pondera.

    Antes habia un `alertas_smn.peso_por_severidad` en paralelo a los pesos de
    clima: el mismo criterio dos veces con numeros distintos. Ahora las dos
    entradas meteorologicas leen `peso_por_nivel`.
    """
    alerta = evento(
        tipo="viento_fuerte", severidad="media", fuentes=["smn_alertas"],
        naturaleza_ventana="observada",
    )
    ap = aporte_evento(alerta, AHORA, AHORA + timedelta(hours=6), cfg, AHORA)
    assert ap.senal == "alerta_smn"
    assert ap.detalle["nivel_smn"] == "amarillo"
    assert ap.detalle["fenomeno"] == "viento"
    esperado = cfg["peso_por_nivel"]["viento"]["amarillo"] * 0.70
    assert ap.valor == pytest.approx(esperado)


def test_no_quedo_ninguna_tabla_de_peso_paralela(cfg):
    assert "peso_por_severidad" not in cfg["alertas_smn"]
    for fenomeno in ("lluvia", "rafaga", "nieve"):
        assert fenomeno not in cfg["clima"], "los umbrales de clima los pone el SMN"


def test_pronostico_cercano_vale_mas_que_uno_lejano(cfg):
    """`factor_naturaleza.pronosticada` dejo de ser un 0,70 plano."""
    cerca = evento(
        naturaleza_ventana="pronosticada", ocurrido_desde=AHORA + timedelta(hours=3),
    )
    lejos = evento(
        naturaleza_ventana="pronosticada", ocurrido_desde=AHORA + timedelta(hours=60),
    )
    ventana = AHORA + timedelta(hours=168)
    a = aporte_evento(cerca, AHORA, ventana, cfg, AHORA)
    b = aporte_evento(lejos, AHORA, ventana, cfg, AHORA)
    assert a.detalle["probabilidad_plazo"] == "alta"
    assert b.detalle["probabilidad_plazo"] == "baja"
    assert b.valor < a.valor
    # El 0,70 viejo sobrevive como el escalon `media`: el cambio no es una
    # recalibracion encubierta.
    assert cfg["eventos"]["factor_naturaleza"]["pronosticada"]["media"] == 0.70


# ---------------------------------------------------------------------------
# Clima, rio, tasa base
# ---------------------------------------------------------------------------


def test_clima_por_debajo_del_umbral_no_aporta(cfg):
    flojo = clima(mm_12h=2.0, mm_24h=2.0, rafaga_kmh=10.0)
    assert aportes_clima(flojo, cfg, ZONA_NEA, AHORA) == []


def test_clima_aporta_lluvia_y_rafaga(cfg):
    fuerte = clima(mm_12h=100.0, mm_24h=100.0, rafaga_kmh=200.0)
    aportes = aportes_clima(fuerte, cfg, ZONA_NEA, AHORA)
    senales = {a.senal: a.valor for a in aportes}
    # 100 mm en 12 h en el NEA: naranja (umbral 80). 200 km/h de rafaga en
    # llanura: rojo (umbral 110).
    assert senales["clima_lluvia"] == cfg["peso_por_nivel"]["lluvia"]["naranja"]
    assert senales["clima_rafaga"] == cfg["peso_por_nivel"]["viento"]["rojo"]


def test_clima_sin_region_no_emite_senal(cfg):
    """Un tramo sin region no es un tramo sin riesgo: es un tramo sin umbral.

    `clasificar` levanta `SinUmbral` en vez de devolver verde justamente para
    que nadie lo lea como "no pasa nada". Aca eso se traduce en NO afirmar.
    """
    diluvio = clima(mm_12h=500.0, mm_24h=500.0)
    assert aportes_clima(diluvio, cfg, ZONA_SIN_REGION, AHORA) == []
    assert aportes_clima(diluvio, cfg, None, AHORA) == []


def test_el_mismo_milimetraje_da_niveles_distintos_segun_la_region(cfg):
    """40 mm en 12 h: amarillo en el NEA (umbral 40), naranja en Patagonia sur (40)."""
    lluvia = clima(mm_12h=40.0, mm_24h=40.0)
    nea = aportes_clima(lluvia, cfg, ZONA_NEA, AHORA)[0]
    pat = aportes_clima(lluvia, cfg, ZONA_PATAGONIA, AHORA)[0]
    assert nea.detalle["nivel"] == "amarillo"
    assert pat.detalle["nivel"] == "naranja"
    assert pat.valor > nea.valor


def test_la_evidencia_dice_si_el_umbral_es_climatologia_o_impacto(cfg):
    """Un naranja del NEA y uno de Chubut NO son la misma afirmacion.

    Fuera de la Patagonia los umbrales de lluvia son percentil climatologico
    ("llovio mas que casi nunca"); en la Patagonia salieron de un estudio de
    impacto ("hubo consecuencias"). Si el motor borra la diferencia al
    convertirlos en un numero, la honestidad del YAML no sirvio de nada.
    """
    lluvia = clima(mm_12h=90.0, mm_24h=90.0)
    nea = aportes_clima(lluvia, cfg, ZONA_NEA, AHORA)[0]
    pat = aportes_clima(lluvia, cfg, ZONA_PATAGONIA, AHORA)[0]
    assert nea.detalle["base_umbral"] == "climatologia"
    assert pat.detalle["base_umbral"] == "impacto"
    # Viento y nieve: el PDF no declara de donde salen sus umbrales y no se
    # supone.
    viento = aportes_clima(clima(rafaga_kmh=200.0), cfg, ZONA_NEA, AHORA)[0]
    assert viento.detalle["base_umbral"] == "no_declarada"


def test_lluvia_usa_la_ventana_de_umbral_que_da_el_nivel_mas_alto(cfg):
    """12 h y 24 h son dos umbrales distintos del SMN, no uno reescalado.

    En el NEA el rojo solo existe sobre 24 h (200 mm) y el naranja solo sobre
    12 h (80 mm): con 210 mm en 24 h pero 60 en 12 h tiene que salir rojo.
    """
    ap = aportes_clima(clima(mm_12h=60.0, mm_24h=210.0), cfg, ZONA_NEA, AHORA)[0]
    assert ap.detalle["nivel"] == "rojo"
    assert ap.detalle["ventana_umbral_h"] == 24
    assert ap.detalle["umbral_aplicado_mm"] == 200


def test_nieve_acumulada_en_llanura_dispara_con_muy_poco(cfg):
    """1 cm en la pampa paraliza una ruta que nunca vio una quitanieves."""
    ap = aportes_clima(clima(nieve_cm_24h=6.0), cfg, ZONA_NEA, AHORA)[0]
    assert ap.senal == "clima_nieve"
    assert ap.detalle["nivel"] == "naranja"   # llanura: 1 / 5 / 10 cm
    assert ap.detalle["variable"] == "cm_24h"


# ---------------------------------------------------------------------------
# Plazo: la matriz probabilidad x intensidad del SMN
# ---------------------------------------------------------------------------


def test_probabilidad_por_plazo_usa_los_escalones_del_smn():
    assert probabilidad_por_plazo(0) == "alta"
    assert probabilidad_por_plazo(24) == "alta"
    assert probabilidad_por_plazo(25) == "media"
    assert probabilidad_por_plazo(48) == "media"
    assert probabilidad_por_plazo(60) == "baja"
    # Mas alla del ultimo escalon el SMN ya no emite; nosotros devolvemos el
    # escalon mas bajo publicado, que es la lectura conservadora.
    assert probabilidad_por_plazo(500) == "baja"
    # Sin fecha no se penaliza la ausencia de dato.
    assert probabilidad_por_plazo(None) == "alta"


def test_nivel_se_degrada_con_la_antelacion():
    assert nivel_por_plazo("rojo", 3) == "rojo"
    assert nivel_por_plazo("rojo", 40) == "naranja"
    assert nivel_por_plazo("rojo", 70) == "amarillo"
    assert nivel_por_plazo("amarillo", 70) == "verde"
    # El violeta no tiene escala: ni sube ni baja.
    assert nivel_por_plazo("violeta", 70) == "violeta"


def test_clima_lejano_pesa_menos_que_el_mismo_clima_cercano(cfg):
    cerca = clima(mm_12h=90.0, mm_24h=90.0)
    lejos = clima(
        mm_12h=90.0, mm_24h=90.0,
        mm_12h_pico=AHORA + timedelta(hours=60),
        mm_24h_pico=AHORA + timedelta(hours=60),
    )
    a = aportes_clima(cerca, cfg, ZONA_NEA, AHORA)[0]
    b = aportes_clima(lejos, cfg, ZONA_NEA, AHORA)[0]
    assert a.detalle["nivel"] == "naranja"
    assert b.detalle["nivel"] == "amarillo"
    assert b.valor < a.valor


# ---------------------------------------------------------------------------
# Visibilidad observada (smn-tiepre)
# ---------------------------------------------------------------------------


def vis(**kwargs) -> dict:
    base = {
        "estacion": "Azul",
        "visibilidad_m": 300.0,
        "estado_tiempo": "Cielo invisible con niebla",
        "medido_en": AHORA.isoformat(),
        "horas_desde_medicion": 0.5,
        "distancia_km": 4.1,
    }
    return base | kwargs


def test_visibilidad_es_violeta_sin_escala(cfg):
    ap = aporte_visibilidad(vis(), 6, cfg)
    assert ap.senal == "clima_visibilidad"
    assert ap.detalle["nivel"] == "violeta"
    assert ap.detalle["mecanismo_smn"] == "niebla"
    assert ap.detalle["es_advertencia_smn"] is True
    # No hay naranja de visibilidad: 300 m y 900 m dan el MISMO peso, solo
    # cambia la frescura. El SMN advierte, no gradua.
    peor = aporte_visibilidad(vis(visibilidad_m=100.0), 6, cfg)
    apenas = aporte_visibilidad(vis(visibilidad_m=900.0), 6, cfg)
    assert peor.valor == apenas.valor


def test_visibilidad_por_encima_del_umbral_no_aporta(cfg):
    assert aporte_visibilidad(vis(visibilidad_m=1500.0), 6, cfg) is None
    assert aporte_visibilidad(None, 6, cfg) is None


def test_visibilidad_no_se_extrapola_a_ventanas_largas(cfg):
    """Es una observacion, no un pronostico: no dice nada de dentro de 4 dias."""
    assert aporte_visibilidad(vis(), 12, cfg) is not None
    assert aporte_visibilidad(vis(), 24, cfg) is None
    assert aporte_visibilidad(vis(), 168, cfg) is None


def test_visibilidad_vieja_decae_y_despues_caduca(cfg):
    fresca = aporte_visibilidad(vis(horas_desde_medicion=0.2), 6, cfg)
    vieja = aporte_visibilidad(vis(horas_desde_medicion=4.0), 6, cfg)
    assert vieja.valor < fresca.valor
    assert aporte_visibilidad(vis(horas_desde_medicion=9.0), 6, cfg) is None


def test_mecanismo_no_filtra_pero_se_informa(cfg):
    """300 m son 300 m los cause lo que los cause; la evidencia dice que fue."""
    ap = aporte_visibilidad(vis(estado_tiempo="Cubierto con lluvia"), 6, cfg)
    assert ap is not None
    assert ap.detalle["mecanismo_smn"] is None
    assert ap.detalle["es_advertencia_smn"] is False
    assert mecanismo_visibilidad("Nublado con humo", cfg) == "humo"
    assert mecanismo_visibilidad("Algo nublado con polvo en suspensión", cfg) == (
        "polvo_en_suspension"
    )
    assert mecanismo_visibilidad(None, cfg) is None


def test_rio_no_aplica_si_la_onda_no_llega_en_la_ventana(cfg):
    subida = {"subida_cm": 500, "propagacion_dias_min": 3}
    assert aporte_rio(subida, 24, cfg) is None
    assert aporte_rio(subida | {"propagacion_dias_min": 0}, 24, cfg) is not None


# ---------------------------------------------------------------------------
# NIVEL DE RIO CONTRA SU UMBRAL OFICIAL (INA) Y PRIOR HISTORICO POR PUNTO
# ---------------------------------------------------------------------------


def nivel_ina(**kwargs) -> dict:
    """Lectura con la forma que devuelve `_leer_niveles_sobre_umbral`.

    Colón (código 80, río Uruguay): alerta 710 cm y evacuación 790 cm, los dos
    del catálogo del INA. La rampa de esa estación mide 80 cm.
    """
    base = {
        "estacion": "Colón",
        "codigo_estacion": "80",
        "rio": "URUGUAY",
        "nivel_cm": 750.0,
        "nivel_alerta_cm": 710.0,
        "nivel_evacuacion_cm": 790.0,
        "sobre_alerta_cm": 40.0,
        "sobre_evacuacion_cm": -40.0,
        "rango_cm": 80.0,
        "medido_en": AHORA.isoformat(),
        "horas_desde_medicion": 3.0,
        "dist_ruta_km": 3.17,
    }
    return base | kwargs


def prior_ina(**kwargs) -> dict:
    """Prior con la forma que devuelve `_leer_prior_crecida`."""
    base = {
        "codigo_estacion": "80",
        "estacion": "Colón",
        "rio": "URUGUAY",
        "nivel_alerta_cm": 710.0,
        "rango_cm": 80.0,
        "dias": 11110,
        "dias_alerta": 436,
        "tasa_diaria": 436 / 11110,
        "mediana_cm": 238.0,
        "umbral_sospechoso": False,
        "motivo_sospecha": None,
        "dist_ruta_km": 3.17,
    }
    return base | kwargs


def test_el_umbral_oficial_pesa_mas_que_las_senales_relativas(cfg):
    """Es la justificacion del bloque: `rio` y `caudal` se comparan contra si
    mismos porque no hay umbral; esta se compara contra uno OFICIAL."""
    assert cfg["rio_umbral"]["peso_max"] > cfg["rio"]["peso_max"]
    assert cfg["rio_umbral"]["peso_max"] > cfg["caudal"]["peso_max"]
    # Sola alcanza WATCH pero no WARNING: el salto lo tiene que dar la
    # corroboracion, no la magnitud.
    assert cfg["umbrales"]["watch"] <= cfg["rio_umbral"]["peso_max"] < cfg["umbrales"]["warning"]


def test_la_rampa_va_de_alerta_a_evacuacion_y_no_tiene_numeros_nuestros(cfg):
    peso = cfg["rio_umbral"]["peso_max"]
    # Justo EN el nivel de alerta la rampa arranca: aporte cero, no None-por-error.
    assert aporte_rio_umbral(nivel_ina(sobre_alerta_cm=0.0), cfg) is None
    # A mitad de camino entre alerta y evacuacion, la mitad del peso.
    assert aporte_rio_umbral(nivel_ina(sobre_alerta_cm=40.0), cfg).valor == pytest.approx(
        peso / 2
    )
    # En evacuacion, el techo. Y por encima SATURA: un pico implausible de la
    # serie (hay 8 en 26.511 estacion-dia) no puede inflar la señal.
    assert aporte_rio_umbral(nivel_ina(sobre_alerta_cm=80.0), cfg).valor == pytest.approx(peso)
    assert aporte_rio_umbral(nivel_ina(sobre_alerta_cm=11120.0), cfg).valor == pytest.approx(peso)


def test_la_rampa_es_monotona_sin_huecos_ni_solapes(cfg):
    """No se copia la clasificacion de los visores oficiales.

    La capa de alturas de Prefectura usa `evacuacion <= registro` y
    `registro >= alerta AND registro <> evacuacion`: eso tiene un hueco exacto en
    `registro = evacuacion` y solapa dos categorias por encima (su propia
    documentacion lo admite). Sirve para elegir un color de renderer, no como
    funcion de riesgo.
    """
    anterior = -1.0
    for cm in range(0, 200, 5):
        ap = aporte_rio_umbral(nivel_ina(sobre_alerta_cm=float(cm)), cfg)
        valor = 0.0 if ap is None else ap.valor
        assert valor >= anterior, f"la rampa baja en {cm} cm sobre alerta"
        anterior = valor


def test_cada_estacion_tiene_su_propia_rampa(cfg):
    """El mismo exceso de centimetros NO vale lo mismo en dos estaciones.

    Colón tiene 80 cm entre alerta y evacuacion; Bompland tiene 290. Que 40 cm
    sobre el umbral pesen distinto en las dos es toda la novedad de la señal.
    """
    colon = aporte_rio_umbral(nivel_ina(sobre_alerta_cm=40.0, rango_cm=80.0), cfg)
    bompland = aporte_rio_umbral(nivel_ina(sobre_alerta_cm=40.0, rango_cm=290.0), cfg)
    assert colon.valor > bompland.valor


def test_sin_nivel_de_evacuacion_se_usa_la_mediana_y_queda_marcado(cfg):
    """8 de las 92 estaciones no publican evacuacion. Se usa la mediana de las
    otras 84 y la evidencia lo dice, para que no se lea como umbral oficial."""
    ap = aporte_rio_umbral(nivel_ina(rango_cm=None, nivel_evacuacion_cm=None), cfg)
    assert ap.detalle["rango_por_defecto"] is True
    assert ap.detalle["rango_cm_aplicado"] == cfg["rio_umbral"]["rango_cm_defecto"]
    ap_normal = aporte_rio_umbral(nivel_ina(), cfg)
    assert ap_normal.detalle["rango_por_defecto"] is False


def test_el_umbral_no_espera_a_que_llegue_ninguna_onda(cfg):
    """El desbloqueo: `rio` (ANA, Brasil) casi nunca dispara porque la onda tarda
    dias y las ventanas son de horas. El INA mide EN EL PUNTO."""
    for ventana in cfg["ventanas_horas"]:
        assert aporte_rio_umbral(nivel_ina(), cfg) is not None, ventana
    # La señal relativa, con la misma ventana corta, no aplica.
    assert aporte_rio(
        {"subida_cm": 500, "propagacion_dias_min": 2}, min(cfg["ventanas_horas"]), cfg
    ) is None


def test_el_umbral_es_una_observacion_del_fenomeno_crecida(cfg):
    ap = aporte_rio_umbral(nivel_ina(), cfg)
    assert ap.fenomeno == "crecida"
    assert ap.rol == "observacion"


# ---------------------------------------------------------------------------
# PRONOSTICO OFICIAL DE NIVEL (INA, señal `rio_pronostico`, migracion 088)
# ---------------------------------------------------------------------------


def pronostico_ina(**kwargs) -> dict:
    """Lectura con la forma que devuelve `_leer_pronostico_nivel_por_tramo`.

    San Nicolás (código 36): alerta 420 cm, evacuación 500 cm. El máximo
    pronosticado dentro de la ventana está 20 cm sobre el nivel de alerta.
    """
    base = {
        "estacion": "San Nicolás",
        "codigo_estacion": "36",
        "rio": "PARANÁ",
        "serie_id": 3414,
        "valor_cm": 440.0,
        "nivel_alerta_cm": 420.0,
        "nivel_evacuacion_cm": 500.0,
        "sobre_alerta_cm": 20.0,
        "cruza_alerta": True,
        "cruza_evacuacion": False,
        "valido_en": AHORA.isoformat(),
        "emitido_en": AHORA.isoformat(),
        "dist_ruta_km": 1.4,
    }
    return base | kwargs


def _cfg_con_rio_pronostico_habilitado(cfg: dict) -> dict:
    return cfg | {"rio_pronostico": dict(cfg["rio_pronostico"]) | {"habilitada": True}}


def test_rio_pronostico_esta_encendida(cfg):
    """Encendida el 2026-08-20 contra `docs/validacion_rio_pronostico.md`.

    Estuvo apagada hasta tener corridas reales que mostraran que le gana a la
    persistencia; el test guardaba ese estado y se actualiza con el cambio.
    Sigue siendo un interruptor de config: no hace falta tocar codigo para
    volver a apagarla."""
    assert cfg["rio_pronostico"]["habilitada"] is True
    assert aporte_rio_pronostico(pronostico_ina(), cfg) is not None


def test_rio_pronostico_apagada_no_aporta(cfg):
    """El interruptor sigue siendo un interruptor."""
    cfg_off = cfg | {"rio_pronostico": dict(cfg["rio_pronostico"]) | {"habilitada": False}}
    assert aporte_rio_pronostico(pronostico_ina(), cfg_off) is None


def test_rio_pronostico_no_reclama_evacuacion_con_banda_menor_al_sesgo(cfg):
    """Zarate: alerta 200, evacuacion 220. Veinte centimetros de banda.

    El pronostico del INA sobreestima entre 18 y 20 cm de forma sistematica
    (`docs/validacion_rio_pronostico.md`), asi que en esa estacion el sesgo
    ALCANZA SOLO para mover la lectura de "alerta" a "evacuacion". El peso se
    topa en el de alerta y el porque queda escrito en la evidencia: la señal
    no se descarta, se abstiene de reclamar el escalon de arriba."""
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    zarate = pronostico_ina(
        estacion="Paraná Las Palmas - Zárate",
        nivel_alerta_cm=200.0,
        nivel_evacuacion_cm=220.0,
        valor_cm=233.3,
        sobre_alerta_cm=33.3,
        cruza_evacuacion=True,
    )
    ap = aporte_rio_pronostico(zarate, cfg_on)
    assert ap.valor == pytest.approx(cfg_on["rio_pronostico"]["alerta"])
    assert ap.detalle["evacuacion_topada"] is True
    assert ap.detalle["banda_cm"] == 20.0
    assert "sesgo" in ap.detalle["motivo_tope"]


def test_rio_pronostico_con_banda_holgada_si_reclama_evacuacion(cfg):
    """San Nicolas: alerta 420, evacuacion 500. Ochenta centimetros de banda.

    Cuatro veces el sesgo medido: ahi el cruce se sostiene solo y el peso de
    evacuacion se aplica sin tope. El tope acota un caso nombrado, no apaga la
    mitad de la señal."""
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    ap = aporte_rio_pronostico(pronostico_ina(cruza_evacuacion=True), cfg_on)
    assert ap.valor == pytest.approx(cfg_on["rio_pronostico"]["evacuacion"])
    assert "evacuacion_topada" not in ap.detalle


def test_rio_pronostico_sin_lectura_no_aporta(cfg):
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    assert aporte_rio_pronostico(None, cfg_on) is None


def test_rio_pronostico_usa_el_peso_de_alerta_o_de_evacuacion(cfg):
    """Dos pesos DISCRETOS, no una rampa: el ensamble de la fuente ya se
    colapso al maximo en el ingestor (ver FUENTE.md, "El ensamble")."""
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    solo_alerta = aporte_rio_pronostico(pronostico_ina(cruza_evacuacion=False), cfg_on)
    hasta_evacuacion = aporte_rio_pronostico(pronostico_ina(cruza_evacuacion=True), cfg_on)
    assert solo_alerta.valor == pytest.approx(cfg_on["rio_pronostico"]["alerta"])
    assert hasta_evacuacion.valor == pytest.approx(cfg_on["rio_pronostico"]["evacuacion"])
    assert hasta_evacuacion.valor > solo_alerta.valor


def test_rio_pronostico_pesa_menos_que_rio_umbral(cfg):
    """Un PRONOSTICO, aunque sea del mismo organismo que pone el umbral,
    merece menos credito por si solo que una lectura YA MEDIDA en el punto:
    mismo principio que separa `rol: observacion` de `rol: pronostico` en
    todo el archivo."""
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    assert cfg_on["rio_pronostico"]["alerta"] < cfg_on["rio_umbral"]["peso_max"]
    assert cfg_on["rio_pronostico"]["evacuacion"] < cfg_on["rio_umbral"]["peso_max"]


def test_rio_pronostico_es_el_rol_pronostico_del_fenomeno_crecida(cfg):
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    ap = aporte_rio_pronostico(pronostico_ina(), cfg_on)
    assert ap.fenomeno == "crecida"
    assert ap.rol == "pronostico"
    assert ap.senal == "rio_pronostico"


def test_rio_pronostico_declara_procedencia_aunque_este_apagada(cfg):
    """`validar_procedencias` corre en cada `calcular_amenazas` sobre TODAS
    las señales declarables, esten prendidas o no: si `rio_pronostico` no
    declarara, activarla algun dia la dejaria sin procedencia en silencio."""
    from core.probabilidad import NO_DECLARADA, procedencia_de_senal

    proc = procedencia_de_senal("rio_pronostico", cfg, {"region": "nea"})
    assert proc["clase"] != NO_DECLARADA


def test_rio_pronostico_corrobora_con_rio_umbral_del_mismo_fenomeno(cfg):
    """Las dos son INA, fenomeno `crecida`, roles distintos
    (`observacion`/`pronostico`): es el caso que la v3 dice que quiere premiar."""
    cfg_on = _cfg_con_rio_pronostico_habilitado(cfg)
    solo_umbral = [aporte_rio_umbral(nivel_ina(sobre_alerta_cm=10.0), cfg_on)]
    con_pronostico = solo_umbral + [aporte_rio_pronostico(pronostico_ina(), cfg_on)]
    probabilidad_sola, _ = combinar_aportes(solo_umbral, cfg_on)
    probabilidad_corroborada, desglose = combinar_aportes(con_pronostico, cfg_on)
    assert probabilidad_corroborada > probabilidad_sola
    assert desglose["crecida"]["corroborada"] is True


def test_la_estacion_con_umbral_sospechoso_no_se_usa_para_nada(cfg):
    """Federacion: alerta 3,90 m contra una serie de mediana 34,20 m, porque la
    estacion quedo dentro del embalse de Salto Grande. Sin este filtro el prior
    diria que el rio Uruguay esta desbordado 9 de cada 10 dias (94,8 %)."""
    prior = {
        "80": prior_ina(),
        "76": prior_ina(codigo_estacion="76", estacion="Federación",
                        umbral_sospechoso=True, motivo_sospecha="mediana_sobre_umbral",
                        tasa_diaria=0.9479),
    }
    assert _codigos_usables(prior, cfg) == ["80"]
    # Y rompe las DOS señales, no solo el prior: si la mediana ya supera el
    # umbral, la lectura de hoy tambien lo va a superar casi siempre.
    apagado = cargar_reglas()
    apagado["rio_umbral"]["prior"]["excluir_umbral_sospechoso"] = False
    assert _codigos_usables(prior, apagado) == ["76", "80"]


def test_el_prior_sale_de_la_serie_historica_y_escala_con_la_ventana(cfg):
    """`dias_alerta / dias` sobre 30 años del INA. Es la unica tasa base del
    sistema que no esta cortocircuitada por falta de historia."""
    corto = aporte_prior_crecida(prior_ina(), 24, cfg)
    largo = aporte_prior_crecida(prior_ina(), 168, cfg)
    assert largo.valor > corto.valor
    assert corto.valor == pytest.approx(
        (436 / 11110) * cfg["rio_umbral"]["prior"]["peso_max"]
    )
    assert largo.detalle["probabilidad_ventana"] <= 1.0


def test_el_prior_no_se_calcula_con_una_serie_corta(cfg):
    minimos = cfg["rio_umbral"]["prior"]["dias_minimos"]
    assert aporte_prior_crecida(prior_ina(dias=minimos - 1), 24, cfg) is None
    assert aporte_prior_crecida(prior_ina(dias_alerta=0, tasa_diaria=0.0), 24, cfg) is None


def test_el_prior_no_declara_rol_y_por_eso_no_corrobora_a_nadie(cfg):
    """Una climatologia no es una mirada independiente sobre el hecho de HOY. Si
    declarara `observacion`, corroboraria falsamente al pronostico de GloFAS
    sobre el mismo tramo sin que nadie haya mirado el rio."""
    ap = aporte_prior_crecida(prior_ina(), 24, cfg)
    assert ap.fenomeno == "crecida"
    assert ap.rol is None
    caudal = aporte_caudal({"razon": 2.5, "dispersion": 0.2}, cfg)
    _, desglose = combinar_aportes([ap, caudal], cfg)
    assert desglose["crecida"]["corroborada"] is False


def test_el_prior_es_un_piso_de_la_crecida_y_nunca_un_sumando(cfg):
    """Dentro de un fenomeno la v3 combina por MAXIMO: si hoy el rio esta sobre
    el umbral, la lectura de hoy manda y el prior desaparece de la cuenta."""
    vivo = aporte_rio_umbral(nivel_ina(sobre_alerta_cm=80.0), cfg)
    prior = aporte_prior_crecida(prior_ina(), 168, cfg)
    solo_vivo, _ = combinar_aportes([vivo], cfg)
    con_prior, desglose = combinar_aportes([vivo, prior], cfg)
    assert con_prior == pytest.approx(solo_vivo)
    assert desglose["crecida"]["base"] == pytest.approx(vivo.valor)


def test_la_crecida_corroborada_sube_la_probabilidad(cfg):
    """EL caso que la v3 declara que quiere premiar y que nunca se habia podido
    ejecutar: el nivel medido en el punto (INA, observacion) y el caudal
    pronosticado (GloFAS, pronostico) son el MISMO fenomeno visto desde dos
    roles independientes. Medido sobre el tramo 450 (RN135, Colón).
    """
    vivo = aporte_rio_umbral(nivel_ina(sobre_alerta_cm=80.0), cfg)
    caudal = aporte_caudal({"razon": 2.249, "dispersion": 0.2124}, cfg)
    solo, _ = combinar_aportes([vivo], cfg)
    juntos, desglose = combinar_aportes([vivo, caudal], cfg)
    grupo = desglose["crecida"]
    assert grupo["roles"] == ["observacion", "pronostico"]
    assert grupo["corroborada"] is True
    assert grupo["motivo"] == "corroborada_por_rol_independiente"
    assert grupo["factor_corroboracion"] == cfg["correlacion"]["corroboracion"][
        "factor_por_rol_extra"
    ]
    # Lo que importa: la corroboracion SUBE, y cruza de WATCH a WARNING.
    assert juntos > solo
    assert estado_por_probabilidad(solo, cfg) == "WATCH"
    assert estado_por_probabilidad(juntos, cfg) == "WARNING"


def test_las_dos_senales_nuevas_son_hidricas_para_la_trampa_del_puente(cfg):
    """Un rio en nivel de evacuacion no dice nada de la cota de un puente que lo
    cruza varios metros mas arriba. `rio_umbral` es la señal hidrica mas fuerte
    del motor y por eso la que mas necesita el freno.

    v4: la trampa modula por FENOMENO (`crecida`), no por lista de señales, y
    las dos señales declaran ese fenomeno."""
    fenomenos = set(cfg["moduladores"]["puente"]["fenomenos"])
    assert fenomeno_de_senal("rio_umbral", cfg) in fenomenos
    assert fenomeno_de_senal("prior_crecida", cfg) in fenomenos
    aportes = [
        aporte_rio_umbral(nivel_ina(sobre_alerta_cm=80.0), cfg),
        aporte_prior_crecida(prior_ina(), 168, cfg),
    ]
    puente = modulador_puente(tiene_puente=True, confirmado=False, cfg=cfg)
    combinado, desglose = combinar_aportes(aportes, cfg, [puente])
    assert combinado <= cfg["moduladores"]["puente"]["tope_conjunto"]
    assert desglose["crecida"]["moduladores"][0]["modulador"] == "puente"


def test_evaluar_tramo_toma_las_dos_senales_del_umbral(cfg):
    amenaza = evaluar_tramo(
        tramo_id=450, eventos=[], clima=None, subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=24, desde=AHORA, cfg=cfg, ruta_tramo="RN135",
        nivel_umbral=nivel_ina(sobre_alerta_cm=80.0), prior_crecida=prior_ina(),
    )
    assert {a.senal for a in amenaza.aportes} == {"rio_umbral", "prior_crecida"}
    assert amenaza.estado == "WATCH"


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
        clima=clima(),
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
# Las dos guardas del bloqueo duro cuando `ruta` es NULL (A-8, 2026-08-19)
# ---------------------------------------------------------------------------
#
# `rutas_compatibles(None, x)` es True, asi que la guarda de ruta no protege a
# los pasos fronterizos, que vienen todos con `ruta` NULL. Medido: el evento
# 10223 "San Francisco" (Catamarca) es un `MultiPoint` de 2.934 km —la dedup
# fusiono pasos distintos (A-7)— con un punto en San Sebastian, y forzaba
# CRITICAL en el tramo 1871 de la RN3 en Tierra del Fuego. Idem 10268 "Rio Bella
# Vista" (Neuquen) sobre el tramo 68.


def paso(**kwargs) -> dict:
    """Un cierre de paso fronterizo: sin `ruta`, como los publica la fuente."""
    return evento(
        **{
            "tipo": "frontera_cerrada",
            "ruta": None,
            "fuentes": ["pasos_gna"],
            "localidad": "San Francisco",
            **kwargs,
        }
    )


def test_un_paso_de_geometria_compacta_si_es_bloqueo_duro(cfg):
    """El caso legitimo: los dos hitos del mismo paso (Pehuenche, 30,7 km)."""
    assert es_cierre_confirmado(
        paso(extension_km=30.7), AHORA, AHORA + timedelta(hours=6), cfg, "RN3"
    )
    assert abstencion_cierre(paso(extension_km=30.7), cfg) is None


def test_un_paso_con_geometria_dispersa_no_fuerza_critical(cfg):
    """El caso 10223: 2.934 km de `MultiPoint` no son un hecho localizado."""
    disperso = paso(extension_km=2934.4)
    assert abstencion_cierre(disperso, cfg) == ABSTENCION_GEOMETRIA_DISPERSA
    assert not es_cierre_confirmado(disperso, AHORA, AHORA + timedelta(hours=6), cfg, "RN3")


def test_la_guarda_de_extension_no_aplica_si_el_evento_declara_ruta(cfg):
    """Un corte vial 'del km 100 al 150' abarca 50 km y es perfectamente legitimo.

    Con `ruta` presente la localizacion la resuelve `rutas_compatibles`, que es
    una afirmacion mucho mas fuerte que la extension de la caja.
    """
    largo = evento(extension_km=140.0)
    assert abstencion_cierre(largo, cfg) is None
    assert es_cierre_confirmado(largo, AHORA, AHORA + timedelta(hours=6), cfg, "RN9")


def test_sin_geometria_la_guarda_de_extension_se_abstiene_de_abstenerse(cfg):
    """`extension_km` NULL es 'no hay geometria', que no es 'geometria dispersa'.

    Falla segura al reves de lo que parece: el evento sin geometria solo puede
    haber llegado al tramo por PROGRESIVA, que ya lo localiza.
    """
    assert abstencion_cierre(paso(extension_km=None), cfg) is None


def test_un_cierre_afirmado_lejos_de_este_tramo_no_lo_fuerza(cfg):
    """`observacion_lejos`: la afirmacion se hizo en un lugar, fuerza ahi."""
    lejos = paso(extension_km=12.0, cierre_localizado=False)
    assert abstencion_cierre(lejos, cfg) == ABSTENCION_OBSERVACION_LEJOS
    assert not es_cierre_confirmado(lejos, AHORA, AHORA + timedelta(hours=6), cfg, "RN3")
    # Y el mismo evento sobre el tramo donde SI esta la observacion, fuerza.
    cerca = paso(extension_km=12.0, cierre_localizado=True)
    assert abstencion_cierre(cerca, cfg) is None
    assert es_cierre_confirmado(cerca, AHORA, AHORA + timedelta(hours=6), cfg, "RN3")


def test_cierre_localizado_none_no_abstiene(cfg):
    """`None` es 'no hay nada que localizar', no 'no llego'.

    Es la diferencia entre no medir y medir lejos, y colapsarla apagaria el
    bloqueo duro de todos los cierres cuyas observaciones no tienen geometria
    propia — que son la mayoria de los cortes viales.
    """
    assert abstencion_cierre(paso(cierre_localizado=None), cfg) is None
    assert es_cierre_confirmado(
        paso(cierre_localizado=None), AHORA, AHORA + timedelta(hours=6), cfg, "RN3"
    )


def test_localizacion_de_cierre_solo_exige_cercania_al_par_geometrico():
    """Un par que entro por progresiva YA esta localizado por ruta y km.

    Exigirle ademas cercania al punto de la observacion rechazaria un corte
    reportado 'del km 100 al 150' en todos los tramos lejos de ese punto.
    """
    pares = {(7, 100)}
    con_afirmacion = {7}
    assert localizacion_de_cierre(7, 100, "geom", pares, con_afirmacion) is True
    assert localizacion_de_cierre(7, 101, "geom", pares, con_afirmacion) is False
    # Por progresiva: no se mide, y por lo tanto no abstiene.
    assert localizacion_de_cierre(7, 101, "km", pares, con_afirmacion) is None
    assert localizacion_de_cierre(7, 101, "geom+km", pares, con_afirmacion) is None
    # Evento sin ninguna observacion de autoridad con geometria: nada que medir.
    assert localizacion_de_cierre(8, 101, "geom", pares, con_afirmacion) is None


def test_la_abstencion_se_declara_en_la_amenaza(cfg):
    """Una amenaza que dejo de ser CRITICAL por una guarda tiene que decirlo.

    Si no, es indistinguible de una que nunca tuvo un cierre encima, y el dia
    que la guarda apague un cierre legitimo nadie va a poder verlo.
    """
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[paso(extension_km=2934.4, metodo_match="geom")],
        clima=None,
        subida_rio=None,
        tasa_base=(0, 0.0),
        tiene_puente=False,
        ventana_horas=6,
        desde=AHORA,
        cfg=cfg,
        ruta_tramo="RN3",
    )
    assert amenaza is not None
    assert amenaza.forzada_por_cierre is False
    # El evento NO desaparece: sigue aportando con el peso de su tipo.
    assert [a.senal for a in amenaza.aportes] == ["evento_frontera_cerrada"]
    declarados = amenaza.procedencia["cierres_no_forzados"]
    assert [d["motivo"] for d in declarados] == [ABSTENCION_GEOMETRIA_DISPERSA]
    assert declarados[0]["event_id"] == 1
    assert declarados[0]["extension_km"] == 2934.4


def test_un_evento_que_no_afirma_un_cierre_no_se_declara_como_abstencion(cfg):
    """No se abstuvo de nada: nunca podria haber forzado.

    Un `corte_parcial`, un medio, o un cierre anunciado para dentro de tres dias
    no entran a `cierres_no_forzados` aunque su geometria sea dispersa; el
    contador de la corrida cuenta decisiones, no eventos grandes.
    """
    ventana = (AHORA, AHORA + timedelta(hours=6))
    for e in (
        paso(extension_km=2934.4, tipo="frontera_demora"),
        paso(extension_km=2934.4, fuentes=["medios"]),
        paso(
            extension_km=2934.4,
            ocurrido_desde=AHORA + timedelta(days=3),
            ocurrido_hasta=AHORA + timedelta(days=4),
            naturaleza_ventana="anunciada",
        ),
    ):
        assert abstenciones_de_cierre([e], *ventana, cfg, "RN3") == []
    # Y el que si afirma, se cuenta una vez.
    declarados = abstenciones_de_cierre([paso(extension_km=2934.4)], *ventana, cfg, "RN3")
    assert [d["motivo"] for d in declarados] == [ABSTENCION_GEOMETRIA_DISPERSA]


def test_el_vocabulario_de_abstenciones_es_cerrado():
    """Mismo criterio que `COMPOSICIONES`: se cuenta por motivo, no por texto libre."""
    assert ABSTENCIONES_CIERRE == (
        ABSTENCION_GEOMETRIA_DISPERSA, ABSTENCION_OBSERVACION_LEJOS,
        "contradiccion", "revision_pendiente", "sin_parte_vigente",
    )


def test_la_extension_maxima_esta_declarada_en_el_yaml(cfg):
    """El default del codigo (50) es una red, no la fuente de verdad.

    Un umbral que solo vive en un `cfg.get(..., 50)` no se puede recalibrar sin
    tocar codigo ni se puede explicar en el archivo donde se explican los otros.
    """
    assert cfg["cierre_confirmado"]["extension_maxima_km"] == 50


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
        tramo_id=1, eventos=eventos, clima=clima(mm_12h=200.0, mm_24h=200.0),
        subida_rio=None, tasa_base=(0, 0.0), tiene_puente=False,
        ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9", zona=ZONA_NEA,
    )
    assert amenaza.forzada_por_cierre is False
    assert amenaza.probabilidad <= cfg["tope_probabilidad"]
    assert amenaza.estado in ESTADOS


def test_senales_desglosadas_en_el_jsonb(cfg):
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="nieve_hielo", fuentes=["medios"])],
        clima=clima(mm_12h=100.0, mm_24h=100.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    senales = amenaza.senales
    # Desde la v3 el jsonb se indexa por FENOMENO, no por señal: `clima_lluvia`
    # es `lluvia` y el evento `nieve_hielo` es `nieve`. Las señales que lo
    # componen quedan adentro, en `senales`.
    assert set(senales) == {"nieve", "lluvia"}
    assert senales["nieve"]["senales"] == ["evento_nieve_hielo"]
    assert senales["lluvia"]["senales"] == ["clima_lluvia"]
    assert all("aporte" in v for v in senales.values())


# ---------------------------------------------------------------------------
# Correlacion: fenomeno, rol y corroboracion (v3)
# ---------------------------------------------------------------------------


def ap(senal, valor, fenomeno=None, rol=None, **detalle):
    return Aporte(senal, valor, dict(detalle), fenomeno=fenomeno, rol=rol)


def test_el_mapeo_del_yaml_solo_usa_fenomenos_y_roles_conocidos(cfg):
    corr = cfg["correlacion"]
    for tabla in ("fenomeno_por_senal", "fenomeno_por_tipo_evento"):
        for senal, fen in corr[tabla].items():
            assert fen in FENOMENOS, f"{tabla}.{senal} declara un fenomeno inexistente: {fen}"
    for senal, rol in corr["rol_por_senal"].items():
        assert rol in ROLES, f"rol_por_senal.{senal} declara un rol inexistente: {rol}"
    assert set(corr["corroboracion"]["fenomenos_corroborables"]) <= set(FENOMENOS)


def test_todas_las_senales_meteorologicas_declaran_fenomeno_y_rol(cfg):
    """Si una señal de clima no declara los dos ejes, vuelve a contarse doble."""
    for senal in ("clima_lluvia", "clima_rafaga", "clima_nieve", "clima_visibilidad"):
        assert fenomeno_de_senal(senal, cfg) is not None, senal
        assert rol_de_senal(senal, cfg) is not None, senal
    assert rol_de_senal("alerta_smn", cfg) == "pronostico"


def test_visibilidad_es_observacion_y_no_pronostico(cfg):
    """Es el unico rol `observacion` meteorologico: el que puede corroborar."""
    assert rol_de_senal("clima_visibilidad", cfg) == "observacion"
    aporte = aporte_visibilidad(
        {"visibilidad_m": 300.0, "estacion": "AZUL", "estado_tiempo": "Niebla",
         "horas_desde_medicion": 0.5, "distancia_km": 4.0, "medido_en": None},
        ventana_horas=6, cfg=cfg,
    )
    assert aporte.fenomeno == "visibilidad"
    assert aporte.rol == "observacion"


def test_rio_y_caudal_son_el_mismo_fenomeno_con_roles_distintos(cfg):
    """El caso donde la corroboracion deberia brillar: medicion + pronostico."""
    assert fenomeno_de_senal("rio", cfg) == fenomeno_de_senal("caudal", cfg) == "crecida"
    assert rol_de_senal("rio", cfg) == "observacion"
    assert rol_de_senal("caudal", cfg) == "pronostico"


def test_el_evento_reportado_es_del_mismo_fenomeno_que_el_clima(cfg):
    """Sin esto, un parte de vialidad no podria corroborar un pronostico."""
    assert fenomeno_de_tipo_evento("nieve_hielo", cfg) == fenomeno_de_senal("clima_nieve", cfg)
    assert fenomeno_de_tipo_evento("agua_sobre_calzada", cfg) == fenomeno_de_senal(
        "clima_lluvia", cfg
    )
    assert fenomeno_de_tipo_evento("viento_fuerte", cfg) == fenomeno_de_senal("clima_rafaga", cfg)
    # `otro` no describe ningun fenomeno y no debe inventarse uno.
    assert fenomeno_de_tipo_evento("otro", cfg) is None


def test_calingasta_las_dos_lecturas_del_smn_no_se_suman(cfg):
    """El caso que motivo la v3, con los numeros medidos sobre el tramo 13165.

    `clima_nieve` naranja (nuestra clasificacion de Open-Meteo contra el umbral
    del SMN) y `alerta_smn` amarilla (la alerta del SMN por ese mismo evento de
    nieve) daban 0,607 con noisy-OR. Son la misma cosa mirada dos veces.
    """
    aportes = [
        ap("clima_nieve", 0.550, "nieve", "pronostico", horas_antelacion=5.0),
        ap("alerta_smn", 0.126, "nieve", "pronostico", horas_antelacion=0.0),
    ]
    assert round(combinar_noisy_or([a.valor for a in aportes]), 3) == 0.607
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert round(probabilidad, 3) == 0.550
    assert set(desglose) == {"nieve"}
    assert desglose["nieve"]["senales"] == ["alerta_smn", "clima_nieve"]
    assert desglose["nieve"]["corroborada"] is False


def test_varias_alertas_del_smn_del_mismo_fenomeno_no_se_acumulan(cfg):
    """Medido: el tramo 647 recibe CUATRO alertas de nieve del SMN.

    Dos zonas que lo solapan (SAN CARLOS y SAN RAFAEL) por dos dias del mismo
    episodio. Con noisy-OR eso daba 0,472 y lo dejaba en WATCH; es una sola
    nevada informada cuatro veces.
    """
    aportes = [
        ap("alerta_smn", 0.1207, "nieve", "pronostico", horas_antelacion=0.0),
        ap("alerta_smn", 0.1207, "nieve", "pronostico", horas_antelacion=0.0),
        ap("alerta_smn", 0.1733, "nieve", "pronostico", horas_antelacion=23.0),
        ap("alerta_smn", 0.1733, "nieve", "pronostico", horas_antelacion=23.0),
    ]
    assert combinar_noisy_or([a.valor for a in aportes]) > cfg["umbrales"]["watch"]
    probabilidad, _ = combinar_aportes(aportes, cfg)
    assert round(probabilidad, 4) == 0.1733
    assert probabilidad < cfg["umbrales"]["watch"]


def test_fenomenos_distintos_siguen_combinando_con_noisy_or(cfg):
    """Ahi la independencia se defiende y la acumulacion tiene sentido."""
    aportes = [
        ap("clima_nieve", 0.30, "nieve", "pronostico", horas_antelacion=10.0),
        ap("evento_corte_total", 0.40, "bloqueo", "reporte"),
    ]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert set(desglose) == {"nieve", "bloqueo"}
    assert round(probabilidad, 4) == round(combinar_noisy_or([0.30, 0.40]), 4)


def test_corroboracion_sube_cuando_otro_rol_confirma(cfg):
    """Un pronostico que una observacion confirma vale MAS que el pronostico solo."""
    solo = [ap("clima_lluvia", 0.30, "lluvia", "pronostico", horas_antelacion=10.0)]
    con_respaldo = solo + [ap("evento_agua_sobre_calzada", 0.20, "lluvia", "reporte")]

    p_solo, _ = combinar_aportes(solo, cfg)
    p_con, desglose = combinar_aportes(con_respaldo, cfg)

    assert p_con > p_solo
    assert desglose["lluvia"]["corroborada"] is True
    assert desglose["lluvia"]["roles"] == ["pronostico", "reporte"]
    assert desglose["lluvia"]["factor_corroboracion"] > 1
    # Y sigue siendo MENOS que sumarlas como independientes: corroborar no es
    # acumular.
    assert p_con < combinar_noisy_or([0.30, 0.20])


def test_pronostico_en_curso_sin_respaldo_baja(cfg):
    """El silencio de los demas canales es informacion cuando el fenomeno ya arranco."""
    aportes = [ap("clima_nieve", 0.55, "nieve", "pronostico", horas_antelacion=0.0)]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert probabilidad < 0.55
    assert desglose["nieve"]["motivo"] == "pronostico_en_curso_sin_respaldo"
    assert desglose["nieve"]["factor_corroboracion"] < 1


def test_pronostico_que_todavia_no_empezo_no_se_penaliza(cfg):
    """Nadie puede confirmar lo que todavia no paso: no hay silencio que leer."""
    aportes = [ap("clima_nieve", 0.55, "nieve", "pronostico", horas_antelacion=30.0)]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert round(probabilidad, 4) == 0.55
    assert desglose["nieve"]["motivo"] == "pronostico_todavia_no_empezado"


def test_la_penalidad_mira_el_aporte_dominante_no_el_mas_temprano(cfg):
    """Caso del tramo 647: la naranja de mañana no se castiga por la amarilla de hoy."""
    aportes = [
        ap("alerta_smn", 0.12, "nieve", "pronostico", horas_antelacion=0.0),
        ap("alerta_smn", 0.17, "nieve", "pronostico", horas_antelacion=23.0),
    ]
    _, desglose = combinar_aportes(aportes, cfg)
    assert desglose["nieve"]["motivo"] == "pronostico_todavia_no_empezado"
    assert desglose["nieve"]["factor_corroboracion"] == 1.0


def test_un_reporte_solo_nunca_se_penaliza(cfg):
    """La penalidad es para pronosticos sin respaldo, no para hechos reportados."""
    aportes = [ap("evento_corte_total", 0.60, "bloqueo", "reporte")]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert round(probabilidad, 4) == 0.60
    assert desglose["bloqueo"]["motivo"] == "rol_unico"


def test_el_factor_de_corroboracion_tiene_tope(cfg):
    """Tres roles no valen el cubo: la acumulacion tiene rendimientos decrecientes."""
    tope = cfg["correlacion"]["corroboracion"]["factor_max"]
    por_extra = cfg["correlacion"]["corroboracion"]["factor_por_rol_extra"]
    factor, _, _ = factor_corroboracion(
        "lluvia", ["observacion", "pronostico", "reporte"],
        [ap("lluvia_observada", 0.4, "lluvia", "observacion"),
         ap("clima_lluvia", 0.3, "lluvia", "pronostico"),
         ap("evento_agua_sobre_calzada", 0.5, "lluvia", "reporte")], cfg
    )
    assert factor == min(por_extra**2, tope) == tope
    assert tope < por_extra**2


def test_dos_roles_con_la_misma_fuente_no_se_premian(cfg):
    grupo = [ap("alerta_smn", 0.3, "lluvia", "pronostico", fuentes=["smn_alertas"]),
             ap("evento_otro", 0.4, "lluvia", "reporte", fuentes=["smn_cap"])]
    probabilidad, detalle = combinar_aportes(grupo, cfg)
    assert probabilidad == pytest.approx(.4)
    assert not detalle["lluvia"]["corroborada"]
    assert detalle["lluvia"]["motivo"] == "roles_con_mismo_linaje"


def test_los_aportes_sin_fenomeno_se_combinan_como_antes(cfg):
    """Tasa base y cierre confirmado no describen un fenomeno: no hay correlacion."""
    aportes = [ap("tasa_base", 0.10), ap("evento_otro", 0.05, rol="reporte")]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert set(desglose) == {"tasa_base", "evento_otro"}
    assert round(probabilidad, 6) == round(combinar_noisy_or([0.10, 0.05]), 6)
    assert desglose["tasa_base"]["motivo"] == "sin_fenomeno"
    assert desglose["tasa_base"]["corroborable"] is False


def test_dos_aportes_sin_fenomeno_de_la_misma_senal_siguen_acumulando(cfg):
    """Sin fenomeno declarado no se colapsan: seria suponer una correlacion."""
    aportes = [ap("evento_otro", 0.05, rol="reporte"), ap("evento_otro", 0.05, rol="reporte")]
    probabilidad, desglose = combinar_aportes(aportes, cfg)
    assert set(desglose) == {"evento_otro"}
    assert probabilidad > 0.05
    assert desglose["evento_otro"]["combinacion"] == "noisy_or"


def test_el_desglose_explica_la_cuenta(cfg):
    """La evidencia tiene que decir por que, no solo cuanto."""
    aportes = [
        ap("clima_lluvia", 0.30, "lluvia", "pronostico", horas_antelacion=0.0, nivel="naranja"),
        ap("evento_agua_sobre_calzada", 0.20, "lluvia", "reporte"),
    ]
    _, desglose = combinar_aportes(aportes, cfg)
    grupo = desglose["lluvia"]
    for clave in ("fenomeno", "roles", "senales", "base", "aporte", "corroborada",
                  "corroborable", "factor_corroboracion", "motivo", "combinacion",
                  "veces", "detalles"):
        assert clave in grupo, f"al desglose le falta {clave}"
    assert grupo["nivel"] == "naranja"
    assert grupo["veces"] == 2
    assert all("rol" in d and "senal" in d for d in grupo["detalles"])


def test_evaluar_tramo_marca_fenomeno_y_rol_en_cada_aporte(cfg):
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="nieve_hielo", fuentes=["medios"])],
        clima=clima(mm_12h=100.0, mm_24h=100.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    por_senal = {a.senal: a for a in amenaza.aportes}
    assert por_senal["evento_nieve_hielo"].fenomeno == "nieve"
    assert por_senal["evento_nieve_hielo"].rol == "reporte"
    assert por_senal["clima_lluvia"].fenomeno == "lluvia"
    assert por_senal["clima_lluvia"].rol == "pronostico"


def test_la_probabilidad_y_el_desglose_no_pueden_divergir(cfg):
    """El jsonb es el rastro de la cuenta, no un resumen calculado aparte."""
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="nieve_hielo", fuentes=["medios"])],
        clima=clima(mm_12h=100.0, mm_24h=100.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    esperada = combinar_noisy_or([g["aporte"] for g in amenaza.senales.values()])
    assert abs(esperada - amenaza.probabilidad) < 0.002


# ---------------------------------------------------------------------------
# La trampa del puente
# ---------------------------------------------------------------------------


def test_puente_sin_confirmacion_atenua_lo_hidrico_por_debajo_de_watch(cfg):
    """v4: la trampa es el modulador `puente`, actua por fenomeno y deja rastro."""
    aportes = [
        Aporte("clima_lluvia", 0.35, {}, fenomeno="lluvia", rol="pronostico"),
        Aporte("rio", 0.35, {}, fenomeno="crecida", rol="observacion"),
    ]
    puente = modulador_puente(tiene_puente=True, confirmado=False, cfg=cfg)
    probabilidad, desglose = combinar_aportes(aportes, cfg, [puente])
    assert probabilidad <= cfg["moduladores"]["puente"]["tope_conjunto"] + 1e-9
    for fen in ("lluvia", "crecida"):
        rastro = desglose[fen]["moduladores"]
        assert [m["modulador"] for m in rastro] == ["puente"]
        assert rastro[0]["aplicado"] is True
        assert rastro[0]["factor"] == cfg["moduladores"]["puente"]["factor"]
        assert desglose[fen]["aporte"] < desglose[fen]["aporte_sin_modular"]


def test_puente_no_toca_las_senales_no_hidricas(cfg):
    aportes = [Aporte("evento_corte_total", 0.9, {}, fenomeno="bloqueo", rol="reporte")]
    puente = modulador_puente(tiene_puente=True, confirmado=False, cfg=cfg)
    probabilidad, desglose = combinar_aportes(aportes, cfg, [puente])
    assert probabilidad == pytest.approx(0.9)
    assert "moduladores" not in desglose["bloqueo"]


def test_puente_topea_lo_hidrico_aunque_este_corroborado(cfg):
    """La corroboracion sube el aporte; el tope del puente sigue mandando.

    Lluvia pronosticada + agua sobre calzada reportada son el mismo fenomeno con
    dos roles, o sea CORROBORADO y con factor > 1. Sin medir el tope con la
    regla nueva, ese factor lo empujaba por encima del umbral de Atencion justo
    donde la ruta cruza el agua, que es lo que la regla del puente existe para
    impedir.
    """
    aportes = [
        Aporte("clima_lluvia", 0.55, {}, fenomeno="lluvia", rol="pronostico"),
        Aporte("evento_agua_sobre_calzada", 0.40, {}, fenomeno="lluvia", rol="reporte"),
    ]
    puente = modulador_puente(tiene_puente=True, confirmado=False, cfg=cfg)
    probabilidad, desglose = combinar_aportes(aportes, cfg, [puente])
    assert desglose["lluvia"]["corroborada"] is True
    assert probabilidad <= cfg["moduladores"]["puente"]["tope_conjunto"] + 1e-9
    assert probabilidad < cfg["umbrales"]["watch"]


def test_puente_con_confirmacion_no_atenua(cfg):
    """Con confirmacion el modulador existe pero se abstiene, y lo dice."""
    aportes = [
        Aporte("clima_lluvia", 0.35, {"horas_antelacion": 24}, fenomeno="lluvia", rol="pronostico")
    ]
    puente = modulador_puente(tiene_puente=True, confirmado=True, cfg=cfg)
    probabilidad, desglose = combinar_aportes(aportes, cfg, [puente])
    assert probabilidad == pytest.approx(0.35)
    rastro = desglose["lluvia"]["moduladores"][0]
    assert rastro["aplicado"] is False
    assert rastro["motivo"] == "confirmado_por_autoridad"


def test_tramo_con_puente_e_inundacion_sin_confirmar_no_llega_a_watch(cfg):
    """El agua cruzando la ruta no prueba que el puente este cortado."""
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[evento(tipo="agua_sobre_calzada", fuentes=["medios"], confianza=0.4)],
        clima=clima(mm_12h=200.0, mm_24h=200.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=True, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    assert amenaza.estado == "INFO"
    assert amenaza.probabilidad < cfg["umbrales"]["watch"]


def test_tramo_con_puente_pero_corte_confirmado_por_autoridad(cfg):
    """Con confirmacion de autoridad la atenuacion no aplica: ahi si hay corte."""
    agua = evento(tipo="agua_sobre_calzada", parte_cierre={
        "id": 10, "event_id": 1, "tipo": "agua_sobre_calzada", "clave": "vialidad_nacional",
        "ruta": "RN9", "naturaleza_ventana": "observada", "raw_document_id": 30,
    })
    amenaza = evaluar_tramo(
        tramo_id=1,
        eventos=[agua],
        clima=clima(mm_12h=200.0, mm_24h=200.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=True, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    sin_puente = evaluar_tramo(
        tramo_id=1,
        eventos=[agua],
        clima=clima(mm_12h=200.0, mm_24h=200.0), subida_rio=None, tasa_base=(0, 0.0),
        tiene_puente=False, ventana_horas=6, desde=AHORA, cfg=cfg, ruta_tramo="RN9",
        zona=ZONA_NEA,
    )
    assert amenaza.probabilidad == sin_puente.probabilidad
    assert amenaza.senales["lluvia"]["moduladores"][0]["confirmacion"] == {
        "event_id": 1, "observation_id": 10, "fuente": "vialidad_nacional",
        "tipo": "agua_sobre_calzada", "raw_document_id": 30,
    }


@pytest.mark.parametrize(("cambios", "observacion"), [
    ({}, None), ({"ruta": "RN15"}, {}), ({}, {"ruta": "RP9"}),
    ({"ocurrido_desde": AHORA + timedelta(days=5)}, {}),
    ({}, {"ocurrido_hasta": AHORA}), ({"naturaleza_ventana": "pronosticada"}, {}),
    ({"estado": "dudoso"}, {}), ({"revision_pendiente": True}, {}),
    ({"contradicciones": ["abierta"]}, {}), ({}, {"clave": "pasos_gna"}),
    ({}, {"tipo": "obras"}), ({}, {"event_id": 2}), ({}, {"tramo_id": 2}),
    ({}, {"naturaleza_ventana": "pronosticada"}), ({}, {"naturaleza_ventana": "anunciada"}),
])
def test_mencion_sin_respaldo_no_confirma_un_puente(cfg, cambios, observacion):
    from core.probabilidad import compactar_info

    parte = {"id": 10, "tipo": "agua_sobre_calzada", "clave": "vialidad_nacional", "ruta": "RN9"}
    e = evento(tipo="agua_sobre_calzada", **cambios)
    if observacion is not None:
        e["parte_cierre"] = parte | observacion
    amenaza = evaluar_tramo(
        tramo_id=1, eventos=[e], clima=clima(mm_12h=200, mm_24h=200),
        subida_rio=None, tasa_base=(0, 0), tiene_puente=True, ventana_horas=6,
        desde=AHORA, cfg=cfg, ruta_tramo="RN9", zona=ZONA_NEA,
    )
    assert amenaza.estado == "INFO"
    grupo = compactar_info(amenaza)[0]["lluvia"]
    assert grupo["moduladores"][0]["aplicado"] is True
    assert grupo["moduladores"][0]["confirmado"] is False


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
    assert fenomeno_de_senal("caudal", cfg) in set(cfg["moduladores"]["puente"]["fenomenos"])
    aportes = [Aporte("caudal", 0.30, {}, fenomeno="crecida", rol="pronostico")]
    puente = modulador_puente(tiene_puente=True, confirmado=False, cfg=cfg)
    probabilidad, _ = combinar_aportes(aportes, cfg, [puente])
    assert probabilidad < 0.30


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


# --- latido diferenciado INFO / WATCH+ ----------------------------------------

def test_info_usa_latido_largo_y_watch_el_corto(cfg):
    ret = cfg["retencion"]
    assert ret["heartbeat_horas_info"] > ret["heartbeat_horas"]
    corto, largo = ret["heartbeat_horas"], ret["heartbeat_horas_info"]
    info = {"estado": "INFO", "probabilidad": 0.10, "calculado_en": AHORA}
    watch = {"estado": "WATCH", "probabilidad": 0.50, "calculado_en": AHORA}
    # A las 12 h: el WATCH late, el INFO no.
    assert cambio_significativo(watch, amenaza("WATCH"), AHORA + timedelta(hours=corto), cfg)
    assert not cambio_significativo(
        info, amenaza("INFO", 0.10), AHORA + timedelta(hours=corto), cfg
    )
    # Pasadas las 48 h el INFO tambien late.
    assert cambio_significativo(info, amenaza("INFO", 0.10), AHORA + timedelta(hours=largo), cfg)


def test_info_cambia_de_estado_o_salta_se_escribe_sin_esperar_latido(cfg):
    info = {"estado": "INFO", "probabilidad": 0.10, "calculado_en": AHORA}
    assert cambio_significativo(info, amenaza("WATCH", 0.10), AHORA + timedelta(minutes=30), cfg)
    assert cambio_significativo(info, amenaza("INFO", 0.40), AHORA + timedelta(minutes=30), cfg)


def test_sin_latido_info_configurado_cae_al_general():
    assert horas_de_latido("INFO", {"heartbeat_horas": 12}) == 12
    assert horas_de_latido("INFO", {"heartbeat_horas": 12, "heartbeat_horas_info": 48}) == 48
    assert horas_de_latido("CRITICAL", {"heartbeat_horas": 12, "heartbeat_horas_info": 48}) == 12


# --- compactacion de las filas INFO -------------------------------------------

def _amenaza_con_senales(estado="INFO", **kw) -> Amenaza:
    a = amenaza(estado)
    a.senales = {
        "lluvia": {
            "fenomeno": "lluvia", "veces": 2, "roles": ["pronostico"],
            "senales": ["clima_lluvia", "alerta_smn"],
            "detalles": [
                {"senal": "clima_lluvia", "precipitacion_mm": 12.0,
                 "umbral_aplicado_mm": 40.0, "zona_smn": "CHACO", "otra": "x" * 500},
                {"senal": "alerta_smn", "texto": "y" * 500},
            ],
            "procedencia": {"clases": ["x"]},
        },
        "viento": {"fenomeno": "viento", "senales": ["viento"], "detalles": [{"senal": "viento"}]},
    }
    a.procedencia = {"cobertura": {"fuentes": [1, 2, 3]}}
    for k, v in kw.items():
        setattr(a, k, v)
    return a


def test_info_se_guarda_compacta_pero_conserva_nombres_y_lluvia():
    from core.probabilidad import compactar_info
    senales, procedencia = compactar_info(_amenaza_con_senales("INFO"))
    assert set(senales) == {"lluvia", "viento"}          # senales_nombres intacto
    assert senales["lluvia"]["senales"] == ["clima_lluvia", "alerta_smn"]  # solo_medicion
    assert senales["lluvia"]["detalles"] == [
        {"senal": "clima_lluvia", "precipitacion_mm": 12.0,
         "umbral_aplicado_mm": 40.0, "zona_smn": "CHACO"}
    ]
    assert "detalles" not in senales["viento"]
    assert procedencia == {}


def test_watch_o_peor_no_se_compacta():
    from core.probabilidad import compactar_info
    for estado in ("WATCH", "ALERT", "CRITICAL"):
        a = _amenaza_con_senales(estado)
        assert compactar_info(a) == (a.senales, a.procedencia)


def test_info_de_cierre_conserva_su_auditoria():
    from core.probabilidad import compactar_info
    a = _amenaza_con_senales("INFO", procedencia={"cierre": {"motivo": "sin_senal_en_la_corrida"}})
    assert compactar_info(a) == (a.senales, a.procedencia)
