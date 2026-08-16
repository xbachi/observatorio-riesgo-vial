"""Tests del fenomeno `fuego`: la fuente `fwi` y las reglas del motor.

`fuego` es el primer fenomeno con los TRES roles de la v3, y lo que se testea
aca es justamente lo que hace que eso signifique algo:

* que los tres roles vayan al MISMO fenomeno (si no, el mismo fuego se cuenta
  tres veces con noisy-OR);
* que la confirmacion de un foco mire el MECANISMO y no la visibilidad;
* que las antorchas se atenuen Y no corroboren;
* que la clase del indice sea la del organismo y no una recalculada.

Todos puros salvo donde se dice.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    FENOMENOS,
    Aporte,
    aporte_evento,
    aporte_foco_calor,
    aporte_indice_fuego,
    cargar_reglas,
    combinar_aportes,
    es_antorcha,
    fenomeno_de_fuente_evento,
    fenomeno_de_senal,
    rol_de_senal,
)
from sources.fwi.fuente import HORIZONTES, FuenteFwi, indice_reproducible

AHORA = datetime(2026, 8, 16, 14, 0, tzinfo=timezone.utc)


@pytest.fixture()
def cfg():
    return cargar_reglas()


# ---------------------------------------------------------------------------
# La fuente: la clase es del organismo
# ---------------------------------------------------------------------------


def test_fuego_es_un_fenomeno():
    assert "fuego" in FENOMENOS


def test_indice_reproducible_con_los_umbrales_de_la_estacion():
    """`clase = 1 + #{umbral_i : fwi >= umbral_i}`, con los cortes de ESA estacion.

    Caso real de LABOULAYE AERO el 2026-08-16.
    """
    fila = {
        "fwi": 1.2238913,
        "indice_de_peligro": 1,
        "umbral_0": 4.6, "umbral_1": 11.8, "umbral_2": 25.6, "umbral_3": 45.7,
    }
    assert indice_reproducible(fila) is True
    # El mismo FWI contra los cortes de otra estacion daria otra clase: por eso
    # un umbral nacional inventado habria sido un error.
    assert indice_reproducible(fila | {"fwi": 12.0}) is False


def test_el_caso_patagonico_no_es_una_discrepancia_sino_otra_escala():
    """NEUQUEN AERO: clase 5 con FWI 2,56 y el cuarteto [0, 30, 74, 83].

    La migracion 052 lo contaba como discrepancia. No lo es: en `fun2` esos
    cuatro numeros no son cortes de FWI (74 y 83 son cortes de FFMC, 30 es un
    corte de viento), asi que la pregunta no corresponde y la respuesta es
    `None`, no `False`. Ver `db/migrations/058_escala_indice_fuego.sql`.
    """
    fila = {
        "function": "fun2",
        "fwi": 2.55767027,
        "indice_de_peligro": 5,
        "umbral_0": 0, "umbral_1": 30, "umbral_2": 74, "umbral_3": 83,
    }
    assert indice_reproducible(fila) is None
    # Sin saber que funcion es, SI se audita contra el FWI: una escala que no
    # estudiamos tiene que quedar marcada y verse, no pasar en silencio.
    assert indice_reproducible({k: v for k, v in fila.items()
                                if k != "function"}) is False


def test_indice_reproducible_sin_dato_es_none():
    """`None` es "no se pudo verificar" y NO es lo mismo que `False`."""
    assert indice_reproducible({"indice_de_peligro": 3, "fwi": None}) is None
    assert indice_reproducible({"indice_de_peligro": 3, "fwi": 5.0}) is None


def test_horizonte_desconocido_no_se_adivina():
    """Un `kriggin_date` que no conocemos se saltea, no entra como dia 0."""
    doc = type("Doc", (), {"contenido_texto": None, "metadatos": {}})()
    doc.contenido_texto = (
        '[{"codigo": "1", "estacion": "X", "indice_de_peligro": 3, '
        '"fecha": 1786795200000, "fecha_": 1786806000000, '
        '"lati": -34.0, "lon": -64.0, "kriggin_date": "pronostico+9"}]'
    )
    assert FuenteFwi.filas(doc) == []
    # El mismo dato con un horizonte conocido si entra.
    doc.contenido_texto = doc.contenido_texto.replace("pronostico+9", "pronostico+1")
    filas = FuenteFwi.filas(doc)
    assert len(filas) == 1 and filas[0][12] == HORIZONTES["pronostico+1"]


# ---------------------------------------------------------------------------
# Señal `indice_fuego` (rol pronostico)
# ---------------------------------------------------------------------------


def indice(**kwargs) -> dict:
    base = {
        "estacion": "SAN MARTIN",
        "clase": 3,
        "fwi": 19.4,
        "funcion": "fun1",
        "indice_reproducible": True,
        "valido_en": AHORA + timedelta(hours=1),
        "dias_antelacion_publicados": 1,
        "distancia_km": 37.0,
    }
    return base | kwargs


def test_clases_bajas_no_emiten_senal(cfg):
    """Clases 1 y 2 valen cero: son la mitad del pais en un dia normal."""
    assert aporte_indice_fuego(indice(clase=1), cfg, AHORA) is None
    assert aporte_indice_fuego(indice(clase=2), cfg, AHORA) is None


def test_la_clase_del_organismo_es_la_que_pesa(cfg):
    """No se reclasifica por FWI: manda `indice_de_peligro`.

    Dos filas con el MISMO FWI y distinta clase publicada tienen que dar
    aportes distintos, porque los cortes son por estacion.
    """
    bajo = aporte_indice_fuego(indice(clase=3, fwi=19.4), cfg, AHORA)
    alto = aporte_indice_fuego(indice(clase=5, fwi=19.4), cfg, AHORA)
    assert bajo is not None and alto is not None
    assert alto.valor > bajo.valor


def test_indice_es_pronostico_y_declara_fuego(cfg):
    ap = aporte_indice_fuego(indice(clase=5), cfg, AHORA)
    assert ap.fenomeno == "fuego"
    assert ap.rol == "pronostico"
    assert fenomeno_de_senal("indice_fuego", cfg) == "fuego"
    assert rol_de_senal("indice_fuego", cfg) == "pronostico"


def test_indice_nunca_alcanza_watch_solo(cfg):
    """Techo deliberado: peligro extremo NO es una ruta cortada."""
    ap = aporte_indice_fuego(indice(clase=5), cfg, AHORA)
    tope_corroborado = ap.valor * float(
        cfg["correlacion"]["corroboracion"]["factor_max"]
    )
    assert tope_corroborado < float(cfg["umbrales"]["watch"])


def test_el_pronostico_lejano_vale_menos(cfg):
    cerca = aporte_indice_fuego(indice(clase=5, valido_en=AHORA + timedelta(hours=2)), cfg, AHORA)
    lejos = aporte_indice_fuego(indice(clase=5, valido_en=AHORA + timedelta(hours=70)), cfg, AHORA)
    assert lejos.valor < cerca.valor


# ---------------------------------------------------------------------------
# Señal `foco_calor` (rol observacion) y la regla de confirmacion
# ---------------------------------------------------------------------------


def foco(**kwargs) -> dict:
    base = {
        "foco_id": 1,
        "medido_en": AHORA - timedelta(hours=2),
        "horas_desde_medicion": 2.0,
        "frp_mw": 55.0,
        "dia_noche": "D",
        "confirmado": False,
        "estacion": None,
        "estado_tiempo": None,
        "visibilidad_m": None,
        "noches_pixel": 0,
        "dias_historia": 0.5,
        "distancia_km": 8.0,
    }
    return base | kwargs


def test_foco_confirmado_pesa_mucho_mas(cfg):
    sin = aporte_foco_calor(foco(), cfg, AHORA)
    con = aporte_foco_calor(
        foco(confirmado=True, estado_tiempo="Nublado con humo", visibilidad_m=7000.0),
        cfg,
        AHORA,
    )
    assert con.valor > sin.valor * 3


def test_la_visibilidad_baja_sola_no_confirma(cfg):
    """El caso medido: Neuquen, 300 m con NIEBLA, a 40 km de 4 focos.

    El motor no decide la confirmacion (la decide la consulta, por mecanismo),
    pero el aporte tiene que tratar `confirmado=False` como no confirmado
    aunque la visibilidad venga por el piso. Si algun dia alguien "arregla" la
    confirmacion mirando metros, este test lo agarra.
    """
    niebla = aporte_foco_calor(
        foco(
            confirmado=False,
            estado_tiempo="Parcialmente nublado con niebla",
            visibilidad_m=300.0,
        ),
        cfg,
        AHORA,
    )
    normal = aporte_foco_calor(foco(), cfg, AHORA)
    assert niebla.valor == pytest.approx(normal.valor)
    assert niebla.detalle["confirmado_por_mecanismo"] is False


def test_foco_viejo_no_aplica(cfg):
    assert aporte_foco_calor(foco(horas_desde_medicion=48.0), cfg, AHORA) is None


# ---------------------------------------------------------------------------
# Las antorchas de Vaca Muerta
# ---------------------------------------------------------------------------


def test_antorcha_por_potencia_baja_y_nocturna(cfg):
    """Firma medida: 1-3 MW, 100 % nocturnos, siempre el mismo pixel."""
    antorcha, motivo = es_antorcha(foco(frp_mw=2.0, dia_noche="N"), cfg)
    assert antorcha is True
    assert motivo == "potencia_baja_nocturna"


def test_incendio_real_no_se_atenua(cfg):
    """El contraste medido del mismo dia: 55 MW y ninguna deteccion nocturna."""
    antorcha, _ = es_antorcha(foco(frp_mw=55.0, dia_noche="D"), cfg)
    assert antorcha is False


def test_la_atenuacion_es_atenuacion_y_no_descarte(cfg):
    ap = aporte_foco_calor(foco(frp_mw=2.0, dia_noche="N"), cfg, AHORA)
    assert ap is not None and ap.valor > 0
    assert ap.detalle["antorcha_probable"] is True
    assert ap.detalle["discriminador_antorcha"] == "aproximacion_frp"


def test_la_antorcha_no_corrobora(cfg):
    """Un pixel que nosotros mismos atenuamos NO es una mirada independiente.

    Sin esto, las antorchas de Vaca Muerta multiplicaban por 1,20 el pronostico
    de peligro sobre el mismo tramo: 31 de las 289 amenazas de fuego
    "corroboradas" de la corrida del 2026-08-16 eran eso. Mismo criterio que
    `prior_crecida`.
    """
    ap = aporte_foco_calor(foco(frp_mw=2.0, dia_noche="N"), cfg, AHORA)
    assert ap.fenomeno == "fuego"
    assert ap.rol is None
    # Un foco normal si declara rol.
    assert aporte_foco_calor(foco(), cfg, AHORA).rol == "observacion"


def test_el_humo_observado_le_gana_a_la_heuristica(cfg):
    """Confirmado por mecanismo => no se atenua y si corrobora, aunque el FRP sea bajo."""
    ap = aporte_foco_calor(
        foco(frp_mw=1.5, dia_noche="N", confirmado=True, estado_tiempo="Nublado con humo"),
        cfg,
        AHORA,
    )
    assert ap.detalle["antorcha_probable"] is False
    assert ap.rol == "observacion"


def test_con_historia_manda_la_reincidencia(cfg):
    """El discriminador robusto reemplaza a la aproximacion cuando hay semana.

    Y cambia el veredicto en los dos sentidos: el pixel que reincide sigue
    siendo antorcha, y el que NO reincide deja de serlo — que es exactamente el
    incendio chico nocturno que la aproximacion se comia.
    """
    reincidente = foco(frp_mw=2.0, dia_noche="N", dias_historia=10.0, noches_pixel=5)
    esporadico = foco(frp_mw=2.0, dia_noche="N", dias_historia=10.0, noches_pixel=1)
    assert es_antorcha(reincidente, cfg) == (True, "reincidencia_nocturna")
    assert es_antorcha(esporadico, cfg) == (False, None)


def test_hoy_no_hay_historia_suficiente(cfg):
    """Con 0,5 dias de serie manda la aproximacion, no la reincidencia."""
    assert (
        es_antorcha(foco(frp_mw=2.0, dia_noche="N", dias_historia=0.5, noches_pixel=5), cfg)[1]
        == "potencia_baja_nocturna"
    )


# ---------------------------------------------------------------------------
# El doble conteo: los tres roles van al MISMO fenomeno
# ---------------------------------------------------------------------------


def incendio_snmf(**kwargs) -> dict:
    base = {
        "id": 77,
        "tipo": "otro",          # el SNMF no publica efecto vial: ver migracion 050
        "severidad": "baja",
        "ruta": None,
        "resumen": "Incendio Forestal",
        "confianza": 0.70,
        "probabilidad_ocurrencia": None,
        "ocurrido_desde": AHORA - timedelta(hours=6),
        "ocurrido_hasta": None,
        "ultima_actualizacion": AHORA,
        "naturaleza_ventana": "observada",
        "contradicciones": None,
        "fuentes": ["snmf"],
        "observaciones": [1],
        "ultima_observacion": 1,
    }
    return base | kwargs


def test_el_incendio_del_snmf_declara_fuego_por_su_fuente(cfg):
    """`tipo = otro` no dice el fenomeno; la FUENTE si."""
    assert fenomeno_de_fuente_evento(["snmf"], cfg) == "fuego"
    ap = aporte_evento(incendio_snmf(), AHORA, AHORA + timedelta(hours=24), cfg, AHORA)
    assert ap.fenomeno == "fuego"
    assert ap.rol == "reporte"


def test_el_tipo_le_gana_a_la_fuente(cfg):
    """Si el SNMF publicara un corte, ese corte es `bloqueo` y manda el tipo."""
    ap = aporte_evento(
        incendio_snmf(tipo="corte_total"), AHORA, AHORA + timedelta(hours=24), cfg, AHORA
    )
    assert ap.fenomeno == "bloqueo"


def test_dos_fuentes_que_discrepan_no_declaran_fenomeno(cfg):
    cfg2 = cfg | {
        "correlacion": cfg["correlacion"]
        | {"fenomeno_por_fuente_evento": {"snmf": "fuego", "otra": "crecida"}}
    }
    assert fenomeno_de_fuente_evento(["snmf", "otra"], cfg2) is None


def test_los_tres_roles_se_combinan_por_maximo_y_no_por_noisy_or(cfg):
    """EL PUNTO DE TODO ESTO.

    Un pixel de VIIRS y un incendio del SNMF sobre el mismo lugar son el mismo
    fuego visto dos veces. Con noisy-OR el resultado seria mayor que cualquiera
    de los tres; con la v3 es el MAXIMO por el factor de corroboracion.
    """
    aportes = [
        aporte_indice_fuego(indice(clase=5), cfg, AHORA),
        aporte_foco_calor(foco(), cfg, AHORA),
        aporte_evento(incendio_snmf(), AHORA, AHORA + timedelta(hours=24), cfg, AHORA),
    ]
    assert all(a is not None for a in aportes)
    assert {a.fenomeno for a in aportes} == {"fuego"}
    assert {a.rol for a in aportes} == {"pronostico", "observacion", "reporte"}

    prob, desglose = combinar_aportes(aportes, cfg)
    grupo = desglose["fuego"]
    assert grupo["combinacion"] == "maximo_x_corroboracion"
    assert sorted(grupo["roles"]) == ["observacion", "pronostico", "reporte"]
    assert grupo["corroborada"] is True
    # Tope de corroboracion: con tres roles el factor seria 1,44 y se topea.
    assert grupo["factor_corroboracion"] == pytest.approx(
        float(cfg["correlacion"]["corroboracion"]["factor_max"])
    )
    maximo = max(a.valor for a in aportes)
    assert grupo["base"] == pytest.approx(round(maximo, 4))
    # Y lo que importa: el resultado sigue debajo de lo que daria noisy-OR.
    from core.probabilidad import combinar_noisy_or

    assert prob < combinar_noisy_or([a.valor for a in aportes])


def test_fuego_es_corroborable(cfg):
    assert "fuego" in cfg["correlacion"]["corroboracion"]["fenomenos_corroborables"]


def test_el_fuego_no_se_mezcla_con_otros_fenomenos(cfg):
    """Entre fenomenos distintos SI hay noisy-OR: eso no cambia."""
    aportes = [
        aporte_indice_fuego(indice(clase=5), cfg, AHORA),
        Aporte("clima_nieve", 0.20, {"nivel": "amarillo"}, fenomeno="nieve", rol="pronostico"),
    ]
    _, desglose = combinar_aportes(aportes, cfg)
    assert set(desglose) == {"fuego", "nieve"}
