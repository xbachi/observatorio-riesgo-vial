from datetime import datetime, timedelta, timezone

import pytest

from core.dedup import (
    buscar_evento_candidato,
    confianza_de_filas,
    detectar_contradicciones,
    eliminar_eventos_huerfanos,
    es_ruta_provincial,
    marcar_vencidos,
    probabilidad_consolidada,
    probabilidad_de_ocurrencia,
    recalcular_confianzas_desactualizadas,
    recalcular_evento,
    son_mismo_evento,
)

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


# --- contradicciones entre fuentes ----------------------------------------
# Caso real: en Pino Hachado, Gendarmería reporta el paso `frontera_cerrada` y
# Chile `frontera_demora`. Como toda la dedup exige mismo `tipo`, las dos
# observaciones caen en EVENTOS DISTINTOS: por eso la detección cruza también
# los eventos hermanos que describen el mismo hecho.

PASO_TEST = "Paso Test ZZZ"


def _insertar_evento_paso(cur, tipo: str, localidad: str = PASO_TEST) -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, localidad, estado, primera_vez_visto, ultima_actualizacion)
        VALUES (%s::tipo_evento, %s, 'activo', now(), now())
        RETURNING id
        """,
        (tipo, localidad),
    )
    return cur.fetchone()["id"]


def _insertar_obs(cur, event_id: int | None, tipo: str, clave: str, horas_atras: int = 0) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, localidad,
                                  descripcion_original, creado_en)
        VALUES (%s, %s, %s::tipo_evento, %s, 'test',
                now() - make_interval(hours => %s))
        RETURNING id
        """,
        (fila["id"], event_id, tipo, PASO_TEST, horas_atras),
    )
    return cur.fetchone()["id"]


def test_detecta_contradiccion_entre_fuentes_distintas(cursor):
    cerrado = _insertar_evento_paso(cursor, "frontera_cerrada")
    demora = _insertar_evento_paso(cursor, "frontera_demora")
    _insertar_obs(cursor, cerrado, "frontera_cerrada", "pasos_gna")
    _insertar_obs(cursor, demora, "frontera_demora", "pasos_cl")

    pares = detectar_contradicciones(cursor, cerrado)
    assert len(pares) == 1
    assert pares[0]["fuente"] == "pasos_gna"
    assert pares[0]["fuente_contraria"] == "pasos_cl"
    assert pares[0]["evento_contrario"] == demora
    # simétrica: el otro evento también la ve
    assert detectar_contradicciones(cursor, demora)[0]["fuente_contraria"] == "pasos_gna"


def test_misma_fuente_en_dos_momentos_no_es_contradiccion(cursor):
    """Una fuente que ayer decía cerrado y hoy dice demora ACTUALIZÓ su reporte;
    contradecirse a sí misma no es desacuerdo entre fuentes."""
    cerrado = _insertar_evento_paso(cursor, "frontera_cerrada")
    demora = _insertar_evento_paso(cursor, "frontera_demora")
    _insertar_obs(cursor, cerrado, "frontera_cerrada", "pasos_gna", horas_atras=5)
    _insertar_obs(cursor, demora, "frontera_demora", "pasos_gna", horas_atras=0)

    assert detectar_contradicciones(cursor, cerrado) == []
    assert detectar_contradicciones(cursor, demora) == []


def test_tipos_compatibles_no_son_contradiccion(cursor):
    """Las dos fuentes dan el paso cerrado: coinciden, no discrepan."""
    uno = _insertar_evento_paso(cursor, "frontera_cerrada")
    _insertar_obs(cursor, uno, "frontera_cerrada", "pasos_gna")
    _insertar_obs(cursor, uno, "frontera_cerrada", "pasos_cl")
    assert detectar_contradicciones(cursor, uno) == []


def test_otro_paso_no_contradice(cursor):
    """Mismo desacuerdo de tipos pero en lugares distintos: no es el mismo hecho."""
    cerrado = _insertar_evento_paso(cursor, "frontera_cerrada")
    demora = _insertar_evento_paso(cursor, "frontera_demora", localidad="Otro Paso Test")
    _insertar_obs(cursor, cerrado, "frontera_cerrada", "pasos_gna")
    _insertar_obs(cursor, demora, "frontera_demora", "pasos_cl")
    assert detectar_contradicciones(cursor, cerrado) == []


def test_contradiccion_penaliza_la_confianza(cursor):
    from core.dedup import recalcular_evento

    cerrado = _insertar_evento_paso(cursor, "frontera_cerrada")
    demora = _insertar_evento_paso(cursor, "frontera_demora")
    _insertar_obs(cursor, cerrado, "frontera_cerrada", "pasos_gna")
    _insertar_obs(cursor, demora, "frontera_demora", "pasos_cl")

    recalcular_evento(cursor, cerrado)  # propaga al otro lado
    cursor.execute(
        "SELECT id, confianza, contradicciones FROM events WHERE id IN (%s, %s)",
        (cerrado, demora),
    )
    filas = cursor.fetchall()
    # oficial 0.70 - 0.30 de penalidad; ambos lados quedan marcados
    assert all(float(f["confianza"]) == 0.40 for f in filas)
    assert all(len(f["contradicciones"]) == 1 for f in filas)


# --- jerarquía de autoridad: el estado `dudoso` ----------------------------
#
# El enum `estado_evento` trae `dudoso` desde la migración 002 y no lo escribía
# NADIE: la contradicción era simétrica y no miraba `categoria_confianza`, así
# que un medio contradicho por Vialidad quedaba exactamente igual que Vialidad
# contradicha por el medio. Ver `dedup.estado_por_contradiccion`.

RUTA_TEST = "RNTEST7770"


def _insertar_evento_ruta(cur, tipo: str, ruta: str = RUTA_TEST) -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado,
                            primera_vez_visto, ultima_actualizacion)
        VALUES (%s::tipo_evento, %s, 100, 110, 'activo', now(), now())
        RETURNING id
        """,
        (tipo, ruta),
    )
    return cur.fetchone()["id"]


def _insertar_obs_ruta(cur, event_id: int, tipo: str, clave: str) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, ruta, km_desde,
                                  km_hasta, descripcion_original, creado_en)
        VALUES (%s, %s, %s::tipo_evento, %s, 100, 110, 'test', now())
        RETURNING id
        """,
        (fila["id"], event_id, tipo, RUTA_TEST),
    )
    return cur.fetchone()["id"]


def _confianza(cur, event_id: int) -> float:
    cur.execute("SELECT confianza FROM events WHERE id = %s", (event_id,))
    return float(cur.fetchone()["confianza"])


def _par_de_eventos_en_disputa(cur, clave_no_oficial: str = "medios") -> tuple[int, int]:
    """Un medio dice `corte_total` y Vialidad Nacional `corte_parcial` del mismo
    tramo: mismo hecho, tipos operacionalmente incompatibles, dos eventos porque
    la dedup separa por `tipo`."""
    del_medio = _insertar_evento_ruta(cur, "corte_total")
    de_vialidad = _insertar_evento_ruta(cur, "corte_parcial")
    _insertar_obs_ruta(cur, del_medio, "corte_total", clave_no_oficial)
    _insertar_obs_ruta(cur, de_vialidad, "corte_parcial", "vialidad_nacional")
    return del_medio, de_vialidad


def test_el_lado_no_oficial_de_la_contradiccion_queda_dudoso(cursor):
    """GOLDEN. El sistema ya sabía cuál de los dos merece más crédito
    (`sources.categoria_confianza`) y no lo usaba. Ahora el evento del medio
    queda `dudoso` y el de Vialidad sigue `activo`.

    La PENALIDAD no cambia para nadie: los dos lados siguen con -0,30. Estar en
    disputa con una fuente oficial degrada el reporte oficial también; lo único
    que se agrega es el estado.
    """
    del_medio, de_vialidad = _par_de_eventos_en_disputa(cursor)

    recalcular_evento(cursor, del_medio)  # propaga al otro lado

    assert _estado(cursor, del_medio) == "dudoso"
    assert _estado(cursor, de_vialidad) == "activo"
    assert _confianza(cursor, del_medio) == 0.10  # medio 0.40 - 0.30
    assert _confianza(cursor, de_vialidad) == 0.40  # oficial 0.70 - 0.30


def test_el_dudoso_no_depende_de_cual_se_consolide_primero(cursor):
    """La propagación tiene que dar el mismo resultado desde los dos lados: si
    el estado dependiera de cuál fuente entró última, sería ruido y no señal."""
    del_medio, de_vialidad = _par_de_eventos_en_disputa(cursor)

    recalcular_evento(cursor, de_vialidad)  # ahora se consolida el lado oficial

    assert _estado(cursor, del_medio) == "dudoso"
    assert _estado(cursor, de_vialidad) == "activo"


def test_dos_oficiales_que_se_contradicen_siguen_activas(cursor):
    """GOLDEN de no-regresión, el más importante de los tres: dos AUTORIDADES
    que discrepan no se arbitran solas.

    Caso real de Pino Hachado (Gendarmería `frontera_cerrada` vs. Chile
    `frontera_demora`): ninguna de las dos queda `dudoso`, las dos bajan a 0,40.
    Elegir una sería inventar información que no tenemos.
    """
    cerrado = _insertar_evento_paso(cursor, "frontera_cerrada")
    demora = _insertar_evento_paso(cursor, "frontera_demora")
    _insertar_obs(cursor, cerrado, "frontera_cerrada", "pasos_gna")
    _insertar_obs(cursor, demora, "frontera_demora", "pasos_cl")

    recalcular_evento(cursor, cerrado)

    assert _estado(cursor, cerrado) == "activo"
    assert _estado(cursor, demora) == "activo"
    assert _confianza(cursor, cerrado) == 0.40
    assert _confianza(cursor, demora) == 0.40


def test_dos_no_oficiales_que_se_contradicen_siguen_activas(cursor):
    """Sin asimetría de autoridad no hay `dudoso`. `tomtom` (base 0,60) le gana
    en confianza a `medios` (0,40) y aun así no es una autoridad vial: mide
    tránsito, no cierra rutas. Sólo `oficial` arbitra."""
    del_medio = _insertar_evento_ruta(cursor, "corte_total")
    de_tomtom = _insertar_evento_ruta(cursor, "corte_parcial")
    _insertar_obs_ruta(cursor, del_medio, "corte_total", "medios")
    _insertar_obs_ruta(cursor, de_tomtom, "corte_parcial", "tomtom")

    recalcular_evento(cursor, del_medio)

    assert _estado(cursor, del_medio) == "activo"
    assert _estado(cursor, de_tomtom) == "activo"


def test_un_evento_que_tambien_sostiene_una_oficial_no_es_el_lado_no_oficial(cursor):
    """El lado se juzga por TODAS sus fuentes en disputa, no par por par: si
    Vialidad Santa Fe dice lo mismo que el medio, este evento no es "el lado no
    oficial" aunque el medio aparezca en un par contra Vialidad Nacional."""
    del_medio, de_vialidad = _par_de_eventos_en_disputa(cursor)
    _insertar_obs_ruta(cursor, del_medio, "corte_total", "vialidad_santa_fe")

    recalcular_evento(cursor, del_medio)

    assert _estado(cursor, del_medio) == "activo"
    assert _estado(cursor, de_vialidad) == "activo"


def test_el_dudoso_vuelve_a_activo_cuando_se_resuelve_la_contradiccion(cursor):
    """GOLDEN de la SALIDA. `dudoso` es derivado, no un veredicto: se recalcula
    en cada `recalcular_evento` junto con `contradicciones` y `confianza`. Si la
    contradicción asimétrica ya no está, el evento vuelve a `activo` y recupera
    su confianza sin penalidad. Un estado que sólo entra sería una trampa.
    """
    del_medio, de_vialidad = _par_de_eventos_en_disputa(cursor)
    recalcular_evento(cursor, del_medio)
    assert _estado(cursor, del_medio) == "dudoso"

    # la autoridad deja de sostener lo contrario (se venció su evento)
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (de_vialidad,))
    recalcular_evento(cursor, del_medio)

    assert _estado(cursor, del_medio) == "activo"
    assert _confianza(cursor, del_medio) == 0.40  # medio 0.40, sin penalidad
    cursor.execute("SELECT contradicciones FROM events WHERE id = %s", (del_medio,))
    assert cursor.fetchone()["contradicciones"] == []


def test_el_dudoso_no_reabre_un_vencido_ni_pisa_un_desmentido(cursor):
    """`recalcular_evento` sólo mueve el estado entre `activo` y `dudoso`. Un
    `desmentido` es veredicto humano y un `vencido` sólo se reabre por
    `_evento_por_clave_estable`, que además mira si la evidencia lo sostiene."""
    del_medio, de_vialidad = _par_de_eventos_en_disputa(cursor)
    cursor.execute("UPDATE events SET estado = 'desmentido' WHERE id = %s", (del_medio,))

    recalcular_evento(cursor, del_medio)
    assert _estado(cursor, del_medio) == "desmentido"

    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (del_medio,))
    recalcular_evento(cursor, del_medio)
    assert _estado(cursor, del_medio) == "vencido"
    assert _estado(cursor, de_vialidad) == "activo"


# --- probabilidad de ocurrencia --------------------------------------------


def _fila_obs(clave: str, prob, horas: int = 0, confianza_extraccion=None) -> dict:
    """Observación tal como la arma `recalcular_evento`.

    `probabilidad_ocurrencia` y `confianza_extraccion` son campos DISTINTOS
    (migración 029): el primero dice qué chance hay de que el hecho ocurra, el
    segundo qué tan segura está la extracción de haber leído bien.
    """
    return {
        "src_clave": clave,
        "probabilidad_ocurrencia": prob,
        "confianza_extraccion": confianza_extraccion,
        "creado_en": AHORA - timedelta(hours=horas),
    }


def test_probabilidad_solo_de_fuentes_que_la_informan():
    assert probabilidad_de_ocurrencia([_fila_obs("tomtom", 0.6)]) == 0.6


def test_probabilidad_toma_la_ultima_de_cada_fuente():
    filas = [_fila_obs("tomtom", 0.4, horas=5), _fila_obs("tomtom", 1.0, horas=0)]
    assert probabilidad_de_ocurrencia(filas) == 1.0


def test_una_fuente_afirmativa_anula_la_probabilidad():
    """Una fuente que no informa probabilidad (NULL) afirma el hecho: no
    corresponde descontarle confianza al evento por la probabilidad de otra."""
    filas = [_fila_obs("tomtom", 0.4), _fila_obs("vialidad_nacional", None)]
    assert probabilidad_de_ocurrencia(filas) is None


def test_no_se_lee_confianza_de_extraccion_como_probabilidad():
    """El bug que cerró la migración 029: `confianza_extraccion` NO es una
    probabilidad. Una fuente con LLM que dice "leí esto con 0.9 de seguridad"
    no está diciendo "esto pasa con probabilidad 0.9"."""
    filas = [_fila_obs("vialidad_nacional", None, confianza_extraccion=0.9)]
    assert probabilidad_de_ocurrencia(filas) is None

    filas = [
        _fila_obs("tomtom", 0.4, confianza_extraccion=1.0),
        _fila_obs("medios", None, confianza_extraccion=0.95),
    ]
    assert probabilidad_de_ocurrencia(filas) is None

    # El caso que el parche viejo no podía distinguir: TomTom estaba en la lista
    # del YAML, así que su `confianza_extraccion` se leía como probabilidad
    # aunque no hubiera ninguna probabilidad informada.
    filas = [_fila_obs("tomtom", None, confianza_extraccion=0.9)]
    assert probabilidad_de_ocurrencia(filas) is None


def test_no_hace_falta_estar_en_la_lista_del_yaml():
    """Antes sólo se miraba a las fuentes de `fuentes_probabilidad_ocurrencia`
    (hoy `[tomtom]`) y cualquier otra quedaba ignorada aunque informara una
    probabilidad real. Ahora manda el dato, no una lista de configuración: una
    fuente nueva que llene la columna cuenta sin tocar el YAML."""
    filas = [_fila_obs("fuente_nueva_que_no_esta_en_el_yaml", 0.3)]
    assert probabilidad_de_ocurrencia(filas) == 0.3


def test_probabilidad_cero_no_es_lo_mismo_que_null():
    """0.0 es un dato ("no va a pasar"); None es ausencia de dato."""
    assert probabilidad_de_ocurrencia([_fila_obs("tomtom", 0.0)]) == 0.0
    assert probabilidad_de_ocurrencia([_fila_obs("tomtom", None)]) is None


def test_sin_observaciones_no_hay_probabilidad():
    assert probabilidad_de_ocurrencia([]) is None


# --- consolidación del campo `events.probabilidad_ocurrencia` --------------


def test_probabilidad_consolidada_toma_el_maximo_de_las_que_informan():
    """El CAMPO del evento se consolida distinto del FACTOR de confianza: acá
    las observaciones que dejan NULL no votan, no anulan el resultado."""
    filas = [_fila_obs("tomtom", 0.4), _fila_obs("tomtom", 0.8), _fila_obs("medios", None)]
    assert probabilidad_consolidada(filas) == 0.8
    # el mismo conjunto NO aplica factor de confianza, porque `medios` no informa
    assert probabilidad_de_ocurrencia(filas) is None


def test_probabilidad_consolidada_sin_informantes_es_none():
    assert probabilidad_consolidada([_fila_obs("medios", None)]) is None
    assert probabilidad_consolidada([]) is None


# --- eventos huérfanos -----------------------------------------------------


def test_elimina_evento_sin_observaciones(cursor):
    huerfano = _insertar_evento_paso(cursor, "corte_total")
    sostenido = _insertar_evento_paso(cursor, "corte_parcial")
    _insertar_obs(cursor, sostenido, "corte_parcial", "pasos_gna")

    assert eliminar_eventos_huerfanos(cursor, [huerfano, sostenido]) == 1
    cursor.execute("SELECT id FROM events WHERE id IN (%s, %s)", (huerfano, sostenido))
    assert [f["id"] for f in cursor.fetchall()] == [sostenido]


def test_no_toca_eventos_fuera_de_la_lista(cursor):
    huerfano = _insertar_evento_paso(cursor, "corte_total")
    assert eliminar_eventos_huerfanos(cursor, []) == 0
    cursor.execute("SELECT count(*) AS n FROM events WHERE id = %s", (huerfano,))
    assert cursor.fetchone()["n"] == 1


# --- penalidad por evento desactualizado -----------------------------------
#
# El bug: `calcular_confianza` descuenta 0.20 cuando pasaron más de 24 h sin
# novedades, pero la confianza sólo se calculaba al consolidar una observación
# nueva. Un evento que dejaba de reportarse conservaba su confianza original
# para siempre: la penalidad existía en el código y no en los datos.


def _evento_activo_con_fin_futuro(cur, confianza: float, horas_atras: int) -> int:
    """Evento que `marcar_vencidos` NO cierra (fin de vigencia en el futuro)
    pero cuya última observación es vieja: el caso exacto de la penalidad."""
    cur.execute(
        """
        INSERT INTO events (tipo, localidad, estado, confianza, vigencia_hasta,
                            primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, 'activo', %s, now() + interval '10 days',
                now() - make_interval(hours => %s), now() - make_interval(hours => %s))
        RETURNING id
        """,
        (PASO_TEST, confianza, horas_atras, horas_atras),
    )
    event_id = cur.fetchone()["id"]
    _insertar_obs(cur, event_id, "corte_total", "pasos_gna", horas_atras=horas_atras)
    return event_id


def _confianza(cur, event_id: int) -> float:
    cur.execute("SELECT confianza FROM events WHERE id = %s", (event_id,))
    return float(cur.fetchone()["confianza"])


def test_evento_sin_reportes_pierde_confianza(cursor):
    """30 h sin novedades: fuente oficial 0.70 − 0.20 de penalidad = 0.50."""
    viejo = _evento_activo_con_fin_futuro(cursor, confianza=0.70, horas_atras=30)
    assert recalcular_confianzas_desactualizadas(cursor) >= 1
    assert _confianza(cursor, viejo) == 0.50


def test_evento_reportado_hace_poco_no_se_penaliza(cursor):
    """La otra mitad: no basta con que baje la confianza de algo, tiene que
    bajar sólo la de lo que está desactualizado."""
    fresco = _evento_activo_con_fin_futuro(cursor, confianza=0.70, horas_atras=2)
    recalcular_confianzas_desactualizadas(cursor)
    assert _confianza(cursor, fresco) == 0.70


def test_recalculo_es_idempotente(cursor):
    """El scheduler lo llama cada 30 min: correrlo de nuevo no vuelve a
    descontar. Sin esto, un evento abandonado llegaría a 0 en un día."""
    viejo = _evento_activo_con_fin_futuro(cursor, confianza=0.70, horas_atras=30)
    recalcular_confianzas_desactualizadas(cursor)
    assert _confianza(cursor, viejo) == 0.50
    for _ in range(3):
        recalcular_confianzas_desactualizadas(cursor)
    assert _confianza(cursor, viejo) == 0.50


def test_evento_vencido_conserva_su_confianza_historica(cursor):
    """Un `vencido` ya no se cree ni se deja de creer: su confianza es el
    registro de cuánto le creímos mientras estaba vivo."""
    viejo = _evento_activo_con_fin_futuro(cursor, confianza=0.70, horas_atras=30)
    cursor.execute("UPDATE events SET estado = 'vencido' WHERE id = %s", (viejo,))
    # Se afirma sobre ESTE evento, no sobre el conteo global. El test corre
    # contra la base real con rollback, asi que el contador incluye los eventos
    # que ya estaban ahi. Mientras la base tuvo menos de 24 h de historia el
    # conteo daba 0 y la version anterior de este test pasaba por casualidad;
    # empezo a fallar el dia que la penalidad por desactualizacion por fin tuvo
    # a quien morder, o sea el dia que el sistema empezo a funcionar.
    recalcular_confianzas_desactualizadas(cursor)
    assert _confianza(cursor, viejo) == 0.70


def test_marcar_vencidos_aplica_la_penalidad(cursor):
    """Regresión del bug reportado: el recálculo tiene que estar enganchado al
    pipeline. Con el código viejo `marcar_vencidos` dejaba la confianza intacta
    porque nada recalculaba nunca."""
    viejo = _evento_activo_con_fin_futuro(cursor, confianza=0.70, horas_atras=30)
    marcar_vencidos(cursor)
    cursor.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (viejo,))
    assert cursor.fetchone()["estado"] == "activo"  # sigue vigente: no lo cerró
    assert _confianza(cursor, viejo) == 0.50  # pero ya no le creemos lo mismo


# --- events.probabilidad_ocurrencia ----------------------------------------
#
# La migración 029 creó el campo y lo llenó de una vez con el backfill de
# TomTom, pero `recalcular_evento` no lo escribía: cualquier evento consolidado
# después de la migración lo dejaba en NULL para siempre.


def _obs_con_probabilidad(cur, event_id: int, clave: str, probabilidad) -> int:
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    source_id = cur.fetchone()["id"]
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, localidad,
                                  descripcion_original, probabilidad_ocurrencia,
                                  confianza_extraccion, creado_en)
        VALUES (%s, %s, 'corte_total'::tipo_evento, %s, 'test', %s, 1.0, now())
        RETURNING id
        """,
        (source_id, event_id, PASO_TEST, probabilidad),
    )
    return cur.fetchone()["id"]


def _prob_evento(cur, event_id: int):
    cur.execute("SELECT probabilidad_ocurrencia FROM events WHERE id = %s", (event_id,))
    valor = cur.fetchone()["probabilidad_ocurrencia"]
    return None if valor is None else float(valor)


def test_recalcular_evento_escribe_la_probabilidad(cursor):
    event_id = _insertar_evento_paso(cursor, "corte_total")
    _obs_con_probabilidad(cursor, event_id, "tomtom", 0.4)
    _obs_con_probabilidad(cursor, event_id, "tomtom", 0.8)
    assert _prob_evento(cursor, event_id) is None  # arranca vacío

    recalcular_evento(cursor, event_id)
    assert _prob_evento(cursor, event_id) == 0.8  # máximo, no promedio ni último


def test_la_observacion_que_no_informa_no_baja_la_probabilidad(cursor):
    """NULL es ausencia de dato: no vota, no arrastra el máximo hacia abajo."""
    event_id = _insertar_evento_paso(cursor, "corte_total")
    _obs_con_probabilidad(cursor, event_id, "tomtom", 0.8)
    _obs_con_probabilidad(cursor, event_id, "pasos_gna", None)

    recalcular_evento(cursor, event_id)
    assert _prob_evento(cursor, event_id) == 0.8


def test_sin_ninguna_probabilidad_el_campo_queda_null(cursor):
    event_id = _insertar_evento_paso(cursor, "corte_total")
    _obs_con_probabilidad(cursor, event_id, "pasos_gna", None)

    recalcular_evento(cursor, event_id)
    assert _prob_evento(cursor, event_id) is None


def test_la_probabilidad_no_sale_de_la_confianza_de_extraccion(cursor):
    """`confianza_extraccion = 1.0` en las observaciones de arriba no puede
    filtrarse al campo de probabilidad: son magnitudes distintas."""
    event_id = _insertar_evento_paso(cursor, "corte_total")
    _obs_con_probabilidad(cursor, event_id, "vialidad_nacional", None)

    recalcular_evento(cursor, event_id)
    assert _prob_evento(cursor, event_id) is None
    cursor.execute("SELECT confianza FROM events WHERE id = %s", (event_id,))
    # oficial 0.70 sin factor de probabilidad (nadie la informa) ni penalidades
    assert float(cursor.fetchone()["confianza"]) == 0.70


# --- eventos abandonados ---------------------------------------------------
#
# La regla de las 6 h sin reporte sólo miraba los eventos SIN `vigencia_hasta`.
# Cualquier fuente que declarara un fin lejano dejaba el evento activo hasta esa
# fecha aunque no lo reportara nunca más (caso medido: evento 981, TomTom, con
# `endTime` a mes y medio y una sola observación).


def _evento_con_fin_lejano(cur, horas_atras: int, ocurrido_desde_sql: str) -> int:
    cur.execute(
        f"""
        INSERT INTO events (tipo, localidad, estado, confianza, vigencia_hasta,
                            ocurrido_desde, ocurrido_hasta,
                            primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, 'activo', 0.6,
                now() + interval '45 days', {ocurrido_desde_sql},
                now() + interval '45 days',
                now() - make_interval(hours => %s), now() - make_interval(hours => %s))
        RETURNING id
        """,
        (PASO_TEST, horas_atras, horas_atras),
    )
    event_id = cur.fetchone()["id"]
    _insertar_obs(cur, event_id, "corte_total", "tomtom", horas_atras=horas_atras)
    return event_id


def _estado(cur, event_id: int) -> str | None:
    cur.execute("SELECT estado::text AS estado FROM events WHERE id = %s", (event_id,))
    fila = cur.fetchone()
    return fila["estado"] if fila else None


def test_evento_abandonado_con_fin_lejano_se_cierra(cursor):
    """50 h sin que ninguna fuente lo mencione y la ventana ya empezó."""
    abandonado = _evento_con_fin_lejano(cursor, 50, "now() - interval '3 days'")
    marcar_vencidos(cursor)
    assert _estado(cursor, abandonado) == "vencido"


def test_evento_con_reporte_reciente_no_se_cierra(cursor):
    """10 h: cadencia lenta, no abandono. El umbral son 48 h = cuatro ciclos de
    la fuente más lenta del sistema (720 min)."""
    vivo = _evento_con_fin_lejano(cursor, 10, "now() - interval '3 days'")
    marcar_vencidos(cursor)
    assert _estado(cursor, vivo) == "activo"


def test_no_se_cierra_lo_que_todavia_no_ocurrio(cursor):
    """La salvaguarda que hace que la regla sea usable: un feriado anunciado con
    dos semanas de anticipación se publica UNA vez (el documento repetido ni
    siquiera genera observación nueva). Cerrarlo por abandono sería matar el
    evento antes de que ocurra, que es justo lo que el observatorio mide."""
    anunciado = _evento_con_fin_lejano(cursor, 50, "now() + interval '10 days'")
    marcar_vencidos(cursor)
    assert _estado(cursor, anunciado) == "activo"


def test_la_regla_vieja_sigue_valiendo(cursor):
    """Sin fin declarado y 8 h sin reporte: se cierra por la regla de 6 h, sin
    esperar las 48 del abandono.

    ⚠️ La fuente es `smn_cap` y NO `tomtom`, y el cambio no es cosmético.

    El umbral no cuenta horas de reloj: cuenta los minutos en que a la fuente le
    TOCABA correr (`minutos_habiles`, migración 073). `tomtom` corre 05–21, así
    que este test medía la hora del día tanto como la regla: corriéndolo a las
    23:29, las 8 h hacia atrás contienen **330 minutos hábiles** contra un umbral
    de 360, y el evento --- correctamente --- no vencía. O sea que fallaba todas
    las noches y pasaba todas las mañanas, que es la peor clase de test: el que
    hace desconfiar de un cambio que no tuvo nada que ver.

    `smn_cap` no tiene ventana horaria, así que 8 h de reloj son 8 h hábiles a
    cualquier hora y lo que se prueba es la regla.
    """
    cursor.execute(
        """
        INSERT INTO events (tipo, localidad, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, 'activo',
                now() - interval '8 hours', now() - interval '8 hours')
        RETURNING id
        """,
        (PASO_TEST,),
    )
    sin_fin = cursor.fetchone()["id"]
    _insertar_obs(cursor, sin_fin, "corte_total", "smn_cap", horas_atras=8)
    marcar_vencidos(cursor)
    assert _estado(cursor, sin_fin) == "vencido"


def test_un_dudoso_abandonado_tambien_se_cierra(cursor):
    """La trampa que había que evitar: `marcar_vencidos` filtraba `estado =
    'activo'`, así que un evento en `dudoso` no lo alcanzaba NINGUNA de las tres
    reglas y se quedaba vivo para siempre. Un `dudoso` es un evento vivo (en
    disputa con una autoridad), no uno cerrado: envejece como cualquier otro.
    """
    abandonado = _evento_con_fin_lejano(cursor, 50, "now() - interval '3 days'")
    cursor.execute("UPDATE events SET estado = 'dudoso' WHERE id = %s", (abandonado,))
    marcar_vencidos(cursor)
    assert _estado(cursor, abandonado) == "vencido"


# --- un espejo no es un testigo nuevo (migración 067) -----------------------
#
# El bug: "fuente independiente" significaba `source_id` distinto, así que un
# medio que republica textualmente el parte de otra fuente sumaba +0,15 de
# confianza como si hubiera ido a mirar la ruta. `sources.linaje_raiz` dice de
# quién es la información y `confianza_de_filas` colapsa por linaje ANTES de
# contar. Caso real: `fadeeac` republica a `dvba` (ver la migración).


def _fila_fuente(src_id: int, clave: str, categoria: str, linaje: str | None = None) -> dict:
    return {
        "src_id": src_id,
        "src_clave": clave,
        "src_linaje": linaje if linaje is not None else clave,
        "categoria_confianza": categoria,
        "creado_en": AHORA,
        "probabilidad_ocurrencia": None,
    }


def test_dos_fuentes_del_mismo_linaje_no_suman_fuente_extra():
    """GOLDEN: `dvba` (oficial) y `fadeeac` (gremial, la republica) son DOS
    `source_id` y UN solo testigo. Antes daba 0.70 + 0.15 = 0.85."""
    filas = [
        _fila_fuente(1, "dvba", "oficial"),
        _fila_fuente(2, "fadeeac", "gremial", linaje="dvba"),
    ]
    assert confianza_de_filas(filas, AHORA, contradicha=False) == 0.70


def test_el_orden_de_las_filas_no_cambia_el_linaje_colapsado():
    """Al colapsar sobrevive la categoría MÁS FUERTE, no la primera: si mandara
    el orden, `recalcular_confianzas_desactualizadas` (que no ordena por
    categoría) daría 0.50 y `recalcular_evento` 0.70 para el mismo evento."""
    filas = [
        _fila_fuente(2, "fadeeac", "gremial", linaje="dvba"),
        _fila_fuente(1, "dvba", "oficial"),
    ]
    assert confianza_de_filas(filas, AHORA, contradicha=False) == 0.70


def test_dos_linajes_distintos_siguen_corroborando():
    """NO REGRESIÓN: la corroboración real se sigue pagando. Dos testigos
    independientes = 0.70 (oficial) + 0.15 (fuente extra)."""
    filas = [
        _fila_fuente(1, "vialidad_nacional", "oficial"),
        _fila_fuente(2, "medios", "medio"),
    ]
    assert confianza_de_filas(filas, AHORA, contradicha=False) == 0.85


def test_dos_observaciones_de_la_misma_fuente_siguen_contando_una():
    """La regla vieja no se perdió: repetir fuente nunca sumó y sigue sin sumar."""
    filas = [
        _fila_fuente(1, "vialidad_nacional", "oficial"),
        _fila_fuente(1, "vialidad_nacional", "oficial"),
    ]
    assert confianza_de_filas(filas, AHORA, contradicha=False) == 0.70


def test_sin_columna_de_linaje_vale_la_regla_vieja():
    """Un llamador que arme las filas sin `src_linaje` (una query futura que se
    olvide de la columna) cae en "una entrada por fuente": no colapsa de más."""
    filas = [
        {"src_id": 1, "src_clave": "vialidad_nacional", "categoria_confianza": "oficial",
         "creado_en": AHORA, "probabilidad_ocurrencia": None},
        {"src_id": 2, "src_clave": "medios", "categoria_confianza": "medio",
         "creado_en": AHORA, "probabilidad_ocurrencia": None},
    ]
    assert confianza_de_filas(filas, AHORA, contradicha=False) == 0.85


def test_la_base_declara_el_linaje_de_cada_fuente(cursor):
    """El linaje vive en la base, no en el código: ninguna fuente puede quedar
    en NULL (rompería el conteo) y `fadeeac` apunta a `dvba`."""
    cursor.execute("SELECT count(*) AS n FROM sources WHERE linaje_raiz IS NULL")
    assert cursor.fetchone()["n"] == 0
    cursor.execute("SELECT linaje_raiz FROM sources WHERE clave = 'fadeeac'")
    fila = cursor.fetchone()
    if fila is not None:  # la fuente puede no estar en una base recién creada
        assert fila["linaje_raiz"] == "dvba"


# ---------------------------------------------------------------------------
# La guarda de provincia en rutas provinciales
# ---------------------------------------------------------------------------
#
# `red_vial.ruta` no incluye la provincia y "RP2" nombra la RP2 de CADA
# provincia: 11.235 de 20.345 tramos comparten clave `(ruta, km_desde)` con
# otro. Sin guarda, dos cortes en provincias distintas se consolidaban en uno.
#
# Y la mitad que importa tanto como la guarda: NO puede aplicarse a rutas
# nacionales. La primera versión lo hacía y habría partido tres eventos reales
# —RN11 Chaco|Santa Fe, RN34 Jujuy|Salta, RN14 Corrientes|Misiones—, medidos
# contra la base antes de shipearla.

def _hecho(ruta, provincia, km=5.0, tipo="corte_total"):
    return {
        "tipo": tipo,
        "ruta": ruta,
        "provincia": provincia,
        "km_desde": km,
        "km_hasta": km,
        "vigencia_desde": datetime(2026, 8, 18, 6, tzinfo=timezone.utc),
        "vigencia_hasta": datetime(2026, 8, 18, 20, tzinfo=timezone.utc),
    }


def test_dos_provincias_en_una_ruta_provincial_no_son_el_mismo_hecho():
    a = _hecho("RP2", "Salta")
    b = _hecho("RP2", "Buenos Aires")
    assert son_mismo_evento(a, b) is False


def test_dos_provincias_en_una_ruta_NACIONAL_si_son_el_mismo_hecho():
    """La RN34 cruza Jujuy y Salta y su número es único en el país: dos fuentes
    que le ponen provincias distintas al mismo km describen el mismo hecho.
    Medido: la obra 53719 tiene 12 observaciones repartidas entre las dos."""
    a = _hecho("RN34", "Jujuy")
    b = _hecho("RN34", "Salta")
    assert son_mismo_evento(a, b) is True


def test_la_misma_provincia_en_ruta_provincial_sigue_uniendo():
    assert son_mismo_evento(_hecho("RP2", "Salta"), _hecho("RP2", "Salta")) is True


def test_una_provincia_desconocida_no_activa_la_guarda():
    """La guarda sólo SEPARA lo que hoy se une, nunca al revés: con una provincia
    en NULL el comportamiento queda exactamente como estaba. Es lo que la hace
    segura de agregar sin re-consolidar el histórico."""
    assert son_mismo_evento(_hecho("RP2", None), _hecho("RP2", "Salta")) is True
    assert son_mismo_evento(_hecho("RP2", "Salta"), _hecho("RP2", None)) is True
    assert son_mismo_evento(_hecho("RP2", None), _hecho("RP2", None)) is True


@pytest.mark.parametrize(
    "ruta,provincial",
    [("RP2", True), ("rp2", True), ("RPS1", True), ("RPE9", True), ("RPA5", True),
     ("RN9", False), ("AU1", False), ("", False), (None, False)],
)
def test_es_ruta_provincial(ruta, provincial):
    assert es_ruta_provincial(ruta) is provincial


# ===========================================================================
# La regla de "sin fin declarado y sin reportes" es RELATIVA a la fuente
# ===========================================================================
#
# El bug: `horas_vencimiento_sin_fin` (6 h) era un número de reloj. Una fuente
# de SNAPSHOT no publica "se levantó el corte", publica la foto de lo que sigue
# pasando, así que entre corrida y corrida su silencio no dice nada — y con 6 h
# fijas, UNA corrida salteada vencía todos sus eventos y la siguiente los
# reabría. Medido el 2026-08-18/19: 289 cambios de estado en 84 eventos de
# `ruta0`, 129 en 43 de `dnv_obras`, 58 en 29 de `tomtom` y 44 en 32 de
# `pasos_gna`, todos `vencido → activo → vencido`; 12 alertas CRITICAL falsas a
# las 23:36 por cortes que nunca dejaron de estar; y `tomtom` cerrando 29
# eventos TODAS las madrugadas porque sus 8 h fuera de ventana (05–21) pasaban
# las 6.

AHORA_CADENCIA = datetime(2026, 8, 19, 15, 0, tzinfo=timezone.utc)  # 12:00 ART


def _cadencia(cur, clave: str, minutos: int, ventana: tuple[str, str] | None = None) -> int:
    """Fija cadencia y ventana de una fuente DENTRO de la transacción del test.

    Se escribe en vez de elegir una fuente que hoy tenga el número que hace
    falta: un test que depende de la config de producción deja de probar la
    regla el día que alguien cambia la config."""
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    fila = cur.fetchone()
    assert fila is not None, f"falta la fuente {clave} en `sources`"
    cur.execute(
        """
        UPDATE sources SET frecuencia_minutos = %s, ventana_desde = %s, ventana_hasta = %s
         WHERE id = %s
        """,
        (minutos, ventana[0] if ventana else None, ventana[1] if ventana else None, fila["id"]),
    )
    return fila["id"]


def _evento_sin_fin(cur, clave: str, ultima) -> int:
    """Evento SIN `vigencia_hasta` (el que gobierna la regla 2), sostenido por
    una sola observación de `clave` leída en `ultima`."""
    cur.execute(
        """
        INSERT INTO events (tipo, localidad, estado, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, 'activo', %s, %s)
        RETURNING id
        """,
        (PASO_TEST, ultima, ultima),
    )
    event_id = cur.fetchone()["id"]
    cur.execute("SELECT id FROM sources WHERE clave = %s", (clave,))
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, localidad,
                                  descripcion_original, creado_en)
        VALUES ((SELECT id FROM sources WHERE clave = %s), %s,
                'corte_total'::tipo_evento, %s, 'test', %s)
        """,
        (clave, event_id, PASO_TEST, ultima),
    )
    return event_id


def test_una_fuente_rapida_vence_a_las_7_h(cursor):
    """Cadencia 30 min: 2 ciclos son 1 h, así que manda el PISO de 6 h. El
    umbral nuevo nunca cierra antes que el viejo, sólo después."""
    _cadencia(cursor, "medios", 30)
    ev = _evento_sin_fin(cursor, "medios", AHORA_CADENCIA - timedelta(hours=7))
    marcar_vencidos(cursor, AHORA_CADENCIA, event_ids=[ev])
    assert _estado(cursor, ev) == "vencido"


def test_una_fuente_de_360_min_no_vence_a_las_7_h(cursor):
    """`snmf` corre cada 6 h: a las 7 h todavía no perdió DOS ciclos. Cerrarlo
    acá es exactamente el flapping que se midió (382 cambios de estado en 42
    eventos en 48 h)."""
    _cadencia(cursor, "snmf", 360)
    ev = _evento_sin_fin(cursor, "snmf", AHORA_CADENCIA - timedelta(hours=7))
    marcar_vencidos(cursor, AHORA_CADENCIA, event_ids=[ev])
    assert _estado(cursor, ev) == "activo"


def test_una_fuente_de_360_min_si_vence_a_las_13_h(cursor):
    """Dos ciclos completos (12 h) sin que la fuente lo vuelva a nombrar: eso ya
    es silencio, no cadencia. La regla se relaja, no se apaga."""
    _cadencia(cursor, "snmf", 360)
    ev = _evento_sin_fin(cursor, "snmf", AHORA_CADENCIA - timedelta(hours=13))
    marcar_vencidos(cursor, AHORA_CADENCIA, event_ids=[ev])
    assert _estado(cursor, ev) == "vencido"


def test_no_se_cuentan_las_horas_en_que_la_fuente_no_corre(cursor):
    """`tomtom` corre 05–21 ART. A las 03:00, con última corrida a las 20:30 del
    día anterior, pasaron 6 h 30 de RELOJ y sólo 30 min de los suyos. Con el
    umbral absoluto cerraba 29 eventos cada madrugada y los reabría a la mañana;
    con minutos hábiles espera a que la fuente haya tenido cuándo correr."""
    _cadencia(cursor, "tomtom", 180, ("05:00", "21:00"))
    ev = _evento_sin_fin(
        cursor, "tomtom", datetime(2026, 8, 18, 23, 30, tzinfo=timezone.utc)  # 20:30 ART
    )
    de_madrugada = datetime(2026, 8, 19, 6, 0, tzinfo=timezone.utc)  # 03:00 ART
    marcar_vencidos(cursor, de_madrugada, event_ids=[ev])
    assert _estado(cursor, ev) == "activo"

    # 11:30 ART: 30 min de ayer + 6 h 30 de hoy = 7 h hábiles > 6. Ahora sí.
    marcar_vencidos(
        cursor, datetime(2026, 8, 19, 14, 30, tzinfo=timezone.utc), event_ids=[ev]
    )
    assert _estado(cursor, ev) == "vencido"


def test_cerrar_y_reabrir_usan_la_misma_vara(cursor):
    """`evidencia_sostiene_el_evento` es la regla de `marcar_vencidos` leída al
    revés: si las dos no miden con la misma vara, la guarda que impide reabrir
    un vencido bloquea eventos que la regla de cierre ya no habría cerrado."""
    from core.dedup import evidencia_sostiene_el_evento

    source_id = _cadencia(cursor, "snmf", 360)
    obs = {
        "source_id": source_id,
        "creado_en": AHORA_CADENCIA - timedelta(hours=7),
        "vigencia_hasta": None,
        "ocurrido_desde": None,
    }
    # Con el cursor ve la cadencia (12 h de umbral): la evidencia sostiene.
    assert evidencia_sostiene_el_evento(obs, AHORA_CADENCIA, cur=cursor) is True
    # A las 13 h ya no, igual que `marcar_vencidos`.
    vieja = dict(obs, creado_en=AHORA_CADENCIA - timedelta(hours=13))
    assert evidencia_sostiene_el_evento(vieja, AHORA_CADENCIA, cur=cursor) is False
    # Sin cursor se cae al piso absoluto: es el comportamiento viejo, no un error.
    assert evidencia_sostiene_el_evento(obs, AHORA_CADENCIA) is False


# ===========================================================================
# Sin km, la DISTANCIA decide (no la provincia)
# ===========================================================================
#
# `ruta0` publica muchos segmentos de la misma ruta sin progresiva pero CON
# geometría, y "misma ruta + misma provincia" los metía a todos en un evento:
# el 63949 (RN40, Neuquén) juntaba 10 `id_externo`, su `geom` medía 618 km y
# tenía 103 filas en `evento_tramo` mientras su última observación medía 26 km.
# 27 eventos activos con esa forma.

PUNTO_A = "POINT(-70.0 -38.0)"
PUNTO_CERCA = "POINT(-70.05 -38.0)"      # ~4,4 km
PUNTO_LEJOS = "POINT(-64.0 -38.0)"       # ~525 km


def _evento_sin_km_con_geom(cur, wkt: str, provincia: str = "Neuquen") -> int:
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, provincia, estado, geom,
                            primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total'::tipo_evento, %s, %s, 'activo',
                ST_GeogFromText(%s), now(), now())
        RETURNING id
        """,
        (RUTA_TEST, provincia, "SRID=4326;" + wkt),
    )
    return cur.fetchone()["id"]


def _obs_sin_km_con_geom(cur, wkt: str | None, provincia: str = "Neuquen") -> dict:
    cur.execute(
        """
        INSERT INTO observations (source_id, tipo, ruta, provincia,
                                  descripcion_original, geom, creado_en)
        VALUES ((SELECT id FROM sources WHERE clave = 'ruta0'),
                'corte_total'::tipo_evento, %s, %s, 'test',
                CASE WHEN %s::text IS NULL THEN NULL
                     ELSE ST_GeogFromText('SRID=4326;' || %s::text) END, now())
        RETURNING id
        """,
        (RUTA_TEST, provincia, wkt, wkt),
    )
    obs_id = cur.fetchone()["id"]
    cur.execute(
        """
        SELECT o.*, s.categoria_confianza, s.clave AS src_clave
          FROM observations o JOIN sources s ON s.id = o.source_id
         WHERE o.id = %s
        """,
        (obs_id,),
    )
    return cur.fetchone()


def test_sin_km_dos_geometrias_lejanas_no_son_el_mismo_hecho(cursor):
    """Misma ruta, misma provincia, ninguno con progresiva y 525 km de por
    medio. Antes se fusionaban."""
    _evento_sin_km_con_geom(cursor, PUNTO_A)
    obs = _obs_sin_km_con_geom(cursor, PUNTO_LEJOS)
    assert buscar_evento_candidato(cursor, obs) is None


def test_sin_km_dos_geometrias_cercanas_siguen_siendo_el_mismo_hecho(cursor):
    """La guarda separa, no impide consolidar: a 4 km es el mismo corte."""
    evento = _evento_sin_km_con_geom(cursor, PUNTO_A)
    obs = _obs_sin_km_con_geom(cursor, PUNTO_CERCA)
    candidato = buscar_evento_candidato(cursor, obs)
    assert candidato is not None and candidato["id"] == evento


def test_sin_geometria_sigue_valiendo_la_regla_vieja(cursor):
    """Si la distancia no se puede medir, no se inventa: vuelve a mandar la
    provincia. Es lo que hace seguro el cambio — no une nada que antes no
    uniera, y no separa nada que antes no pudiera separar."""
    evento = _evento_sin_km_con_geom(cursor, PUNTO_A)
    obs = _obs_sin_km_con_geom(cursor, None)
    candidato = buscar_evento_candidato(cursor, obs)
    assert candidato is not None and candidato["id"] == evento


def test_la_geometria_manda_sobre_la_provincia_cuando_las_dos_estan(cursor):
    """Provincias distintas y a 4 km: la geometría dice que es el mismo hecho y
    gana ella. (La guarda de provincia de rutas PROVINCIALES sigue cortando
    antes; `RNTEST7770` es nacional.)"""
    evento = _evento_sin_km_con_geom(cursor, PUNTO_A, provincia="Neuquen")
    obs = _obs_sin_km_con_geom(cursor, PUNTO_CERCA, provincia="Rio Negro")
    candidato = buscar_evento_candidato(cursor, obs)
    assert candidato is not None and candidato["id"] == evento


# --- la extensión del evento es lo de HOY, no la suma de la historia --------


def _obs_con_km(cur, event_id: int, id_externo: str | None, km, horas_atras: int) -> int:
    cur.execute(
        """
        INSERT INTO observations (source_id, event_id, tipo, ruta, km_desde, km_hasta,
                                  id_externo, descripcion_original, creado_en)
        VALUES ((SELECT id FROM sources WHERE clave = 'ruta0'), %s,
                'corte_total'::tipo_evento, %s, %s, %s, %s, 'test',
                now() - make_interval(hours => %s))
        RETURNING id
        """,
        (event_id, RUTA_TEST, km[0], km[1], id_externo, horas_atras),
    )
    return cur.fetchone()["id"]


def _km_evento(cur, event_id: int) -> tuple:
    cur.execute("SELECT km_desde, km_hasta FROM events WHERE id = %s", (event_id,))
    fila = cur.fetchone()
    return (float(fila["km_desde"]), float(fila["km_hasta"]))


def test_la_extension_sale_de_la_ultima_foto_de_cada_hecho(cursor):
    """Una fuente de snapshot reinserta el mismo hecho en cada corrida. Si el
    evento se queda con el max histórico, su extensión sólo puede crecer: el
    63949 medía 618 km cuando su última observación medía 26."""
    evento = _insertar_evento_ruta(cursor, "corte_total")
    _obs_con_km(cursor, evento, "seg-1", (100, 200), horas_atras=5)
    _obs_con_km(cursor, evento, "seg-1", (100, 110), horas_atras=0)
    recalcular_evento(cursor, evento, propagar=False)
    assert _km_evento(cursor, evento) == (100.0, 110.0)


def test_dos_hechos_distintos_de_la_misma_fuente_siguen_sumando(cursor):
    """Sólo colapsa el RE-REPORTE del mismo `id_externo`. Dos segmentos
    distintos que la fuente publica hoy son dos hechos y los dos cuentan."""
    evento = _insertar_evento_ruta(cursor, "corte_total")
    _obs_con_km(cursor, evento, "seg-1", (100, 110), horas_atras=0)
    _obs_con_km(cursor, evento, "seg-2", (300, 310), horas_atras=0)
    recalcular_evento(cursor, evento, propagar=False)
    assert _km_evento(cursor, evento) == (100.0, 310.0)


def test_una_observacion_sin_id_externo_nunca_se_descarta(cursor):
    """No hay con qué agruparla, así que es su propio grupo. La función nunca
    tira evidencia que no sepa reemplazar."""
    evento = _insertar_evento_ruta(cursor, "corte_total")
    _obs_con_km(cursor, evento, None, (100, 110), horas_atras=5)
    _obs_con_km(cursor, evento, None, (300, 310), horas_atras=0)
    recalcular_evento(cursor, evento, propagar=False)
    assert _km_evento(cursor, evento) == (100.0, 310.0)


# ---------------------------------------------------------------------------
# severidad_consolidada (2026-08-21)
# ---------------------------------------------------------------------------
#
# Un evento nunca debe afirmar MENOS gravedad que la que alguna fuente sostiene
# hoy. Antes se tomaba `_primero_no_nulo(filas, "severidad")` sobre un orden
# `(oficial) DESC, creado_en DESC`, y entre dos observaciones simultaneas de la
# misma fuente oficial sobre hechos distintos eso salia una moneda al aire:
# 30 eventos activos reportaban menos que su evidencia.


def test_severidad_consolidada_toma_la_mas_grave():
    from core.dedup import severidad_consolidada

    filas = [{"severidad": "media"}, {"severidad": "alta"}, {"severidad": "baja"}]
    assert severidad_consolidada(filas) == "alta"


def test_severidad_consolidada_no_usa_orden_alfabetico():
    # Alfabeticamente "alta" < "media", que daria el resultado opuesto.
    from core.dedup import severidad_consolidada

    assert severidad_consolidada([{"severidad": "media"}, {"severidad": "alta"}]) == "alta"
    assert severidad_consolidada([{"severidad": "critica"}, {"severidad": "media"}]) == "critica"


def test_severidad_consolidada_sin_datos_no_inventa():
    from core.dedup import severidad_consolidada

    assert severidad_consolidada([]) is None
    assert severidad_consolidada([{"severidad": None}]) is None


def test_severidad_consolidada_ignora_un_valor_fuera_del_enum():
    from core.dedup import severidad_consolidada

    assert severidad_consolidada([{"severidad": "baja"}, {"severidad": "rarisima"}]) == "baja"


def test_una_desescalada_del_smn_baja_el_evento():
    """El caso que un `max` sobre TODA la historia romperia.

    El SMN baja un aviso de naranja (`alta`) a amarillo (`media`). Las dos
    observaciones comparten `(fuente, id_externo)`, asi que `_ultima_por_id_externo`
    deja solo la nueva y el evento tiene que BAJAR.
    """
    from datetime import datetime, timezone

    from core.dedup import _ultima_por_id_externo, severidad_consolidada

    filas = [
        {"id": 2, "src_id": 7, "id_externo": "aviso-1", "severidad": "media",
         "creado_en": datetime(2026, 8, 21, 12, tzinfo=timezone.utc)},
        {"id": 1, "src_id": 7, "id_externo": "aviso-1", "severidad": "alta",
         "creado_en": datetime(2026, 8, 21, 6, tzinfo=timezone.utc)},
    ]
    assert severidad_consolidada(_ultima_por_id_externo(filas)) == "media"


def test_dos_tramos_distintos_del_mismo_evento_conservan_el_mas_grave():
    """El caso Neuquen: sin progresivas, los tramos de una ruta caen en un
    evento. Cada tramo es un `id_externo` propio, asi que los dos sobreviven y
    gana el intransitable."""
    from datetime import datetime, timezone

    from core.dedup import _ultima_por_id_externo, severidad_consolidada

    ahora = datetime(2026, 8, 21, 12, tzinfo=timezone.utc)
    filas = [
        {"id": 1, "src_id": 9, "id_externo": "P013|Zapala - Primeros Pinos",
         "severidad": "media", "creado_en": ahora},
        {"id": 2, "src_id": 9, "id_externo": "P013|Primeros Pinos - Litran",
         "severidad": "alta", "creado_en": ahora},
    ]
    assert severidad_consolidada(_ultima_por_id_externo(filas)) == "alta"


# ---------------------------------------------------------------------------
# Contención de lock en la reafirmación (2026-08-21)
# ---------------------------------------------------------------------------
#
# `tr_events_revision` abre con `SELECT ... FOR UPDATE` sobre la revisión
# abierta del evento (053:317) ANTES de saber si hay algo que escribir, así que
# hasta un update que sólo adelanta `ultima_actualizacion` pide el lock. Con dos
# fuentes tocando eventos compartidos, una esperaba a la otra hasta el
# `statement_timeout` de 30 s y la corrida moría en `parcial` — y un `parcial`
# no cierra por ausencia. Medido: 17 corridas degradadas en 24 h.


def test_la_reafirmacion_se_saltea_en_vez_de_colgarse(caplog):
    """Con el lock tomado por otra transacción, corta en ~2 s y sigue."""
    import logging
    import time

    import pytest

    psycopg = pytest.importorskip("psycopg")
    from core.db import obtener_conexion
    from core.dedup import LOCK_TIMEOUT_REAFIRMACION, reafirmar_eventos_del_crudo

    try:
        con_a = obtener_conexion()
    except psycopg.OperationalError as exc:
        pytest.skip(f"sin base de datos: {exc}")

    try:
        with con_a.cursor() as cur:
            # ⚠️ El crudo tiene que sostener UN SOLO evento, y no es un detalle.
            #
            # El test bloquea la revisión de UN evento y espera `tocados == 0`.
            # Sin este `HAVING`, `LIMIT 1` devolvía cualquier documento: uno de
            # `smn_cap` sostiene 40 eventos, se bloqueaba uno y los otros 39 se
            # reafirmaban --- `tocados` daba 40 y el test fallaba por la forma de
            # los datos, no por la regla. Antes era intermitente (el `LIMIT 1`
            # sin orden a veces caía en un documento chico); hoy falla siempre.
            cur.execute(
                """
                SELECT o.raw_document_id, min(o.event_id) AS event_id
                  FROM observations o JOIN events e ON e.id = o.event_id
                 WHERE e.estado = 'activo'
                   AND o.raw_document_id IS NOT NULL
                   AND EXISTS (SELECT 1 FROM event_revisiones r
                                WHERE r.event_id = e.id AND r.conocido_hasta IS NULL)
                 GROUP BY o.raw_document_id
                HAVING count(DISTINCT o.event_id) = 1
                 LIMIT 1
                """
            )
            fila = cur.fetchone()
            if not fila:
                pytest.skip(
                    "sin ningún crudo que sostenga exactamente un evento activo "
                    "con revisión abierta"
                )
            # A se queda con el lock de la revisión y NO commitea.
            cur.execute(
                "SELECT id FROM event_revisiones "
                " WHERE event_id = %s AND conocido_hasta IS NULL FOR UPDATE",
                (fila["event_id"],),
            )

        con_b = obtener_conexion()
        try:
            with con_b.cursor() as cur_b, caplog.at_level(logging.WARNING):
                cur_b.execute(
                    "SELECT ultima_actualizacion AS t FROM events WHERE id = %s",
                    (fila["event_id"],),
                )
                antes = cur_b.fetchone()["t"]
                inicio = time.monotonic()
                reafirmar_eventos_del_crudo(cur_b, fila["raw_document_id"])
                transcurrido = time.monotonic() - inicio
                cur_b.execute(
                    "SELECT ultima_actualizacion AS t FROM events WHERE id = %s",
                    (fila["event_id"],),
                )
                despues = cur_b.fetchone()["t"]

            # Se saltea, no se cuelga: la cota es de segundos, no los 30 del
            # statement_timeout.
            assert transcurrido < 10, f"esperó {transcurrido:.1f}s"
            assert "se saltea la reafirmacion" in caplog.text
            # Y lo que el salto significa: el evento bloqueado NO se reafirmó.
            #
            # Se mira `ultima_actualizacion` y no el valor de retorno. El retorno
            # suma DOS cosas --- reafirmaciones y `vencido` revividos --- y el
            # salto sólo pone en cero la primera, así que `== 0` fallaba cuando el
            # mismo crudo revivía algo (daba 2). Estaba probando un detalle de
            # implementación en vez de la conducta que el docstring afirma.
            assert despues == antes
        finally:
            con_b.rollback()
            con_b.close()
    finally:
        con_a.rollback()
        con_a.close()


def test_sin_contencion_la_reafirmacion_hace_su_trabajo():
    """La contracara: sin nadie compitiendo tiene que reafirmar de verdad."""
    import pytest

    psycopg = pytest.importorskip("psycopg")
    from core.db import obtener_conexion
    from core.dedup import reafirmar_eventos_del_crudo

    try:
        con = obtener_conexion()
    except psycopg.OperationalError as exc:
        pytest.skip(f"sin base de datos: {exc}")
    try:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT o.raw_document_id FROM observations o
                  JOIN events e ON e.id = o.event_id
                 WHERE e.estado = 'activo' LIMIT 1
                """
            )
            fila = cur.fetchone()
            if not fila:
                pytest.skip("sin eventos activos")
            assert reafirmar_eventos_del_crudo(cur, fila["raw_document_id"]) > 0
    finally:
        con.rollback()
        con.close()
