from datetime import datetime, timedelta, timezone

from core.dedup import buscar_evento_candidato, son_mismo_evento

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
        "tipo": "corte_total",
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


# --- busqueda del candidato en la base ------------------------------------
# Estos tests si tocan Postgres (fixture `cursor` de conftest.py, con rollback):
# el bug que arreglan es de la consulta, no de `son_mismo_evento`.

CANTIDAD_RUIDO = 600  # mas que el LIMIT 500 que tenia la consulta vieja


def _insertar_evento(cur, ruta: str, antiguedad_dias: int) -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado,
                            primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total', %s, 100, 110, 'activo',
                now() - make_interval(days => %s), now() - make_interval(days => %s))
        RETURNING id
        """,
        (ruta, antiguedad_dias, antiguedad_dias),
    )
    return cur.fetchone()["id"]


def test_busca_candidato_en_ruta_poco_activa(cursor):
    """Reproduce el bug de escala: con cobertura nacional, un evento de una ruta
    poco activa quedaba fuera de la ventana de los 500 mas recientes y se
    duplicaba en cada corrida. Con el filtro por ruta en SQL da igual cuantos
    eventos frescos haya de otras rutas.
    """
    viejo_id = _insertar_evento(cursor, "RNTEST0000", antiguedad_dias=30)
    for i in range(1, CANTIDAD_RUIDO + 1):
        _insertar_evento(cursor, f"RNTEST{i:04d}", antiguedad_dias=0)

    cursor.execute(
        "SELECT count(*) AS n FROM events WHERE estado IN ('activo','dudoso') "
        "AND ultima_actualizacion > (SELECT ultima_actualizacion FROM events WHERE id = %s)",
        (viejo_id,),
    )
    assert cursor.fetchone()["n"] > 500  # el evento viejo queda fuera del top 500

    candidato = buscar_evento_candidato(
        cursor,
        obs(ruta="RNTEST0000", km_desde=105, km_hasta=105, creado_en=None),
    )
    assert candidato is not None and candidato["id"] == viejo_id


def test_no_devuelve_candidato_de_otro_tipo(cursor):
    _insertar_evento(cursor, "RNTEST9999", antiguedad_dias=0)
    otro_tipo = obs(ruta="RNTEST9999", km_desde=105, km_hasta=105, tipo="accidente")
    assert buscar_evento_candidato(cursor, otro_tipo) is None


def test_no_devuelve_candidato_vencido(cursor):
    evento_id = _insertar_evento(cursor, "RNTEST9998", antiguedad_dias=0)
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (evento_id,))
    assert buscar_evento_candidato(cursor, obs(ruta="RNTEST9998", km_desde=105)) is None


# --- reuso por `id_externo` -----------------------------------------------
# Sin esto, una fuente sin `ruta` (smn_alertas: la alerta es por zona
# meteorologica) creaba un evento nuevo en cada corrida, porque
# `son_mismo_evento` corta apenas falta la ruta.


def _observacion_con_id_externo(cur, event_id: int | None, tipo: str, id_externo: str) -> int:
    cur.execute("SELECT id FROM sources ORDER BY id LIMIT 1")
    source_id = cur.fetchone()["id"]
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, descripcion_original, id_externo)
        VALUES (%s, %s, %s::tipo_evento, 'test', %s)
        RETURNING id
        """,
        (source_id, event_id, tipo, id_externo),
    )
    cur.fetchone()
    return source_id


def test_reusa_el_evento_por_id_externo_aunque_no_haya_ruta(cursor):
    cursor.execute(
        """
        INSERT INTO events (tipo, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('nieve_hielo', 'activo', now(), now()) RETURNING id
        """
    )
    event_id = cursor.fetchone()["id"]
    source_id = _observacion_con_id_externo(cursor, event_id, "nieve_hielo", "827:42:1")

    candidato = buscar_evento_candidato(
        cursor,
        obs(ruta=None, tipo="nieve_hielo", source_id=source_id, id_externo="827:42:1"),
    )
    assert candidato is not None and candidato["id"] == event_id


def test_id_externo_igual_pero_otro_tipo_no_matchea(cursor):
    """Si el tramo pasa de corte_total a corte_parcial son dos hechos distintos."""
    cursor.execute(
        """
        INSERT INTO events (tipo, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total', 'activo', now(), now()) RETURNING id
        """
    )
    event_id = cursor.fetchone()["id"]
    source_id = _observacion_con_id_externo(cursor, event_id, "corte_total", "TESTFID1")

    candidato = buscar_evento_candidato(
        cursor,
        obs(ruta=None, tipo="corte_parcial", source_id=source_id, id_externo="TESTFID1"),
    )
    assert candidato is None
