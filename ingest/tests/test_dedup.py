from datetime import datetime, timedelta, timezone

from core.dedup import son_mismo_evento

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


def obs(**kwargs) -> dict:
    base = {
        "ruta": "RN9",
        "km_desde": None,
        "km_hasta": None,
        "provincia": None,
        "localidad": None,
        "vigencia_desde": None,
        "vigencia_hasta": None,
        "creado_en": AHORA,
    }
    base.update(kwargs)
    return base


# --- ruta ------------------------------------------------------------------


def test_distinta_ruta_no_matchea():
    a = obs(ruta="RN9", km_desde=100, km_hasta=110)
    b = obs(ruta="RN33", km_desde=100, km_hasta=110)
    assert not son_mismo_evento(a, b, 15)


def test_ruta_se_normaliza_antes_de_comparar():
    a = obs(ruta="Ruta Nacional 9", km_desde=100, km_hasta=110)
    b = obs(ruta="RN 9", km_desde=105, km_hasta=115)
    assert son_mismo_evento(a, b, 15)


def test_ruta_faltante_no_matchea():
    a = obs(ruta=None, km_desde=100, km_hasta=110)
    b = obs(ruta="RN9", km_desde=100, km_hasta=110)
    assert not son_mismo_evento(a, b, 15)


# --- kilometros ------------------------------------------------------------


def test_km_solapados():
    a = obs(km_desde=100, km_hasta=120)
    b = obs(km_desde=110, km_hasta=130)
    assert son_mismo_evento(a, b, 15)


def test_km_dentro_de_tolerancia():
    a = obs(km_desde=100, km_hasta=110)
    b = obs(km_desde=120, km_hasta=130)  # 10 km de separación, tolerancia 15
    assert son_mismo_evento(a, b, 15)


def test_km_fuera_de_tolerancia():
    a = obs(km_desde=100, km_hasta=110)
    b = obs(km_desde=200, km_hasta=210)
    assert not son_mismo_evento(a, b, 15)


def test_km_puntual_se_trata_como_rango():
    a = obs(km_desde=100, km_hasta=None)
    b = obs(km_desde=None, km_hasta=105)
    assert son_mismo_evento(a, b, 15)


def test_tolerancia_cero():
    a = obs(km_desde=100, km_hasta=110)
    b = obs(km_desde=111, km_hasta=120)
    assert not son_mismo_evento(a, b, 0)


# --- sin kilometros: decision documentada ----------------------------------


def test_sin_km_matchea_por_provincia():
    a = obs(km_desde=None, km_hasta=None, provincia="Santa Fe")
    b = obs(km_desde=100, km_hasta=110, provincia="Santa Fe")
    assert son_mismo_evento(a, b, 15)


def test_sin_km_matchea_por_localidad():
    a = obs(km_desde=None, km_hasta=None, localidad="Cañada de Gómez")
    b = obs(km_desde=100, km_hasta=110, localidad="cañada de gómez")
    assert son_mismo_evento(a, b, 15)


def test_sin_km_ni_lugar_no_matchea():
    a = obs(km_desde=None, km_hasta=None)
    b = obs(km_desde=100, km_hasta=110)
    assert not son_mismo_evento(a, b, 15)


def test_sin_km_y_lugar_distinto_no_matchea():
    a = obs(km_desde=None, km_hasta=None, provincia="Santa Fe")
    b = obs(km_desde=100, km_hasta=110, provincia="Córdoba")
    assert not son_mismo_evento(a, b, 15)


# --- vigencias -------------------------------------------------------------


def test_vigencias_solapadas():
    a = obs(km_desde=100, km_hasta=110, vigencia_desde=AHORA, vigencia_hasta=AHORA + timedelta(hours=6))
    b = obs(km_desde=100, km_hasta=110, vigencia_desde=AHORA + timedelta(hours=2), vigencia_hasta=None)
    assert son_mismo_evento(a, b, 15)


def test_vigencias_disjuntas_no_matchean():
    a = obs(km_desde=100, km_hasta=110, vigencia_desde=AHORA, vigencia_hasta=AHORA + timedelta(hours=1))
    b = obs(
        km_desde=100,
        km_hasta=110,
        vigencia_desde=AHORA + timedelta(hours=5),
        vigencia_hasta=AHORA + timedelta(hours=6),
    )
    assert not son_mismo_evento(a, b, 15)


def test_sin_vigencia_hasta_se_asume_infinito():
    a = obs(km_desde=100, km_hasta=110, vigencia_desde=AHORA, vigencia_hasta=None)
    b = obs(
        km_desde=100,
        km_hasta=110,
        vigencia_desde=AHORA + timedelta(days=30),
        vigencia_hasta=None,
    )
    assert son_mismo_evento(a, b, 15)


def test_sin_vigencia_desde_se_usa_creado_en():
    a = obs(km_desde=100, km_hasta=110, creado_en=AHORA + timedelta(hours=10))
    b = obs(
        km_desde=100,
        km_hasta=110,
        vigencia_desde=AHORA,
        vigencia_hasta=AHORA + timedelta(hours=1),
    )
    assert not son_mismo_evento(a, b, 15)


def test_es_simetrica():
    a = obs(km_desde=100, km_hasta=120, vigencia_desde=AHORA)
    b = obs(km_desde=110, km_hasta=130, vigencia_desde=AHORA + timedelta(hours=1))
    assert son_mismo_evento(a, b, 15) == son_mismo_evento(b, a, 15)
