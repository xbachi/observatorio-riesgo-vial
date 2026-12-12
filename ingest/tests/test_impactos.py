"""Tests del catalogo de impactos (core/impactos.py).

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback: no dejan filas escritas ni pisan el catalogo real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.impactos import (
    CONSECUENCIA_POR_TIPO,
    CONSECUENCIAS,
    FENOMENOS,
    MAX_HORAS_MEDICION,
    SIN_MEDICION,
    consecuencia_de_tipo,
    firmar_impactos_de_hecho,
    magnitud_en_ventana,
    magnitudes_en_ventana,
    origen_de_ventana,
    registrar_impactos_de_hechos_cerrados,
    ventana_de_hecho,
    ventana_de_medicion,
)

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Ventanas
# ---------------------------------------------------------------------------


def test_ventana_prefiere_lo_que_informo_la_fuente():
    hecho = {
        "ocurrido_desde": AHORA,
        "ocurrido_hasta": AHORA + timedelta(hours=3),
        "primera_vez_visto": AHORA - timedelta(days=1),
        "ultima_actualizacion": AHORA + timedelta(days=1),
    }
    assert ventana_de_hecho(hecho) == (AHORA, AHORA + timedelta(hours=3))
    assert origen_de_ventana(hecho) == "fuente"


def test_ventana_cae_a_la_nuestra_cuando_la_fuente_no_dijo_nada():
    """Nunca se infiere un horario: si la fuente no lo dio, la ventana es la de
    nuestra observacion y eso queda marcado."""
    hecho = {
        "ocurrido_desde": None,
        "ocurrido_hasta": None,
        "primera_vez_visto": AHORA,
        "ultima_actualizacion": AHORA + timedelta(hours=1),
    }
    assert ventana_de_hecho(hecho) == (AHORA, AHORA + timedelta(hours=1))
    assert origen_de_ventana(hecho) == "observada"


def test_ventana_nunca_queda_invertida():
    hecho = {
        "ocurrido_desde": AHORA,
        "ocurrido_hasta": AHORA - timedelta(hours=5),
        "primera_vez_visto": AHORA,
        "ultima_actualizacion": AHORA,
    }
    desde, hasta = ventana_de_hecho(hecho)
    assert hasta >= desde  # es el CHECK `impactos_ventana_ordenada`


def test_ventana_de_medicion_redondea_a_horas_enteras():
    """Sin esto, un hecho de 17:55 a 18:55 no contiene ninguna marca horaria y
    devolveria un `sin_medicion` falso sobre datos que existen."""
    desde = datetime(2026, 8, 15, 17, 55, 39, tzinfo=timezone.utc)
    hasta = datetime(2026, 8, 15, 18, 55, 15, tzinfo=timezone.utc)
    assert ventana_de_medicion(desde, hasta) == (
        datetime(2026, 8, 15, 17, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 15, 19, 0, tzinfo=timezone.utc),
    )


def test_ventana_de_medicion_se_topea_en_un_hecho_largo():
    """El bug que aparecio con los datos reales: una obra de tres meses acumulaba
    la lluvia de tres meses y producia una "magnitud" que medía la DURACION del
    evento, no su intensidad. Calibrar contra eso daria la conclusion circular
    de que los eventos largos ocurren con mucha lluvia."""
    desde = datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc)
    hasta = datetime(2026, 8, 15, 0, 0, tzinfo=timezone.utc)
    piso, techo = ventana_de_medicion(desde, hasta)
    assert piso == desde
    assert (techo - piso) == timedelta(hours=MAX_HORAS_MEDICION)


def test_ventana_de_medicion_de_un_instante_dura_al_menos_una_hora():
    momento = datetime(2026, 8, 15, 9, 0, tzinfo=timezone.utc)
    desde, hasta = ventana_de_medicion(momento, momento)
    assert (hasta - desde) == timedelta(hours=1)


# ---------------------------------------------------------------------------
# Consecuencia derivada
# ---------------------------------------------------------------------------


def test_consecuencia_de_los_tipos_que_cortan():
    assert consecuencia_de_tipo("corte_total") == "corte_total"
    assert consecuencia_de_tipo("frontera_cerrada") == "corte_total"
    assert consecuencia_de_tipo("restriccion_vehicular") == "restriccion"
    assert consecuencia_de_tipo("accidente") == "precaucion"


def test_los_tipos_que_no_describen_un_hecho_consumado_no_entran():
    """`conflicto_anunciado` es un anuncio y `otro` es "no sabemos que fue".
    Asignarles una consecuencia seria inventar una fila del catalogo."""
    assert consecuencia_de_tipo("conflicto_anunciado") is None
    assert consecuencia_de_tipo("otro") is None
    assert consecuencia_de_tipo(None) is None


def test_todas_las_consecuencias_del_mapeo_son_validas():
    for valor in CONSECUENCIA_POR_TIPO.values():
        assert valor is None or valor in CONSECUENCIAS


def test_el_mapeo_cubre_todo_el_enum_tipo_evento(cursor):
    """El test que de verdad protege: un `tipo_evento` nuevo sin entrada en
    CONSECUENCIA_POR_TIPO hace que sus hechos queden AFUERA del catalogo en
    silencio. Si esto falla, agregar el tipo al mapeo (o dejarlo en None a
    proposito, pero explicitamente)."""
    cursor.execute(
        """
        SELECT e.enumlabel AS tipo
          FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
         WHERE t.typname = 'tipo_evento'
        """
    )
    del_enum = {f["tipo"] for f in cursor.fetchall()}
    faltantes = del_enum - set(CONSECUENCIA_POR_TIPO)
    assert faltantes == set(), f"tipos sin mapeo de consecuencia: {sorted(faltantes)}"


def test_las_consecuencias_del_modulo_son_las_del_enum(cursor):
    cursor.execute(
        """
        SELECT e.enumlabel AS valor
          FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
         WHERE t.typname = 'consecuencia_impacto'
         ORDER BY e.enumsortorder
        """
    )
    assert [f["valor"] for f in cursor.fetchall()] == list(CONSECUENCIAS)


# ---------------------------------------------------------------------------
# Magnitudes
# ---------------------------------------------------------------------------


def test_magnitud_de_un_fenomeno_desconocido_es_none(cursor):
    assert magnitud_en_ventana(cursor, 1, "terremoto", AHORA, AHORA) is None


def test_magnitudes_de_un_tramo_inexistente_dan_vacio(cursor):
    assert magnitudes_en_ventana(cursor, -1, AHORA, AHORA + timedelta(hours=1)) == {}


def test_cada_fenomeno_declara_columna_agregacion_y_unidad():
    for nombre, (columna, agg, unidad) in FENOMENOS.items():
        assert agg in ("sum", "max", "min"), nombre
        assert columna and unidad
    # La visibilidad y la temperatura se agregan por MINIMO: lo peor de la
    # ventana es lo que corta la ruta. Tomar el maximo diria "visibilidad 64 km"
    # justo en el hecho que tuvo 560 m.
    assert FENOMENOS["visibilidad"][1] == "min"
    assert FENOMENOS["temperatura_min"][1] == "min"
    # La lluvia se ACUMULA: 30 mm en seis horas satura el suelo y el maximo
    # horario esconde el total.
    assert FENOMENOS["lluvia"][1] == "sum"


def test_sin_medicion_no_es_un_fenomeno():
    assert SIN_MEDICION not in FENOMENOS


# ---------------------------------------------------------------------------
# El job
# ---------------------------------------------------------------------------


def test_registrar_es_idempotente(cursor):
    """Dos corridas seguidas no duplican ninguna fila.

    Es la propiedad que sostiene todo: el job corre detras de cada ingesta y si
    duplicara, el catalogo contaria varias veces el mismo hecho y cualquier
    umbral derivado de ahi estaria pesado por la cantidad de corridas.

    LA IDENTIDAD CONTABLE TIENE TRES TERMINOS, NO DOS. La version anterior
    afirmaba `segunda["filas_intactas"] == primera["filas_nuevas"] +
    primera["filas_intactas"]` y **se olvidaba de `filas_actualizadas`**. Pasaba
    igual mientras ese termino era 0, o sea mientras `solo_nuevos=False` no
    encontraba nada que actualizar. El 2026-08-17 se puso rojo con 32.668 contra
    30.683, y la diferencia era exactamente `filas_actualizadas = 1.985`:

        2.043 nuevas + 1.985 actualizadas + 28.640 intactas = 32.668

    Una fila ACTUALIZADA por la primera llamada existe y ya esta al dia, asi que
    la segunda la cuenta intacta — igual que una nueva. Dejarla afuera de la suma
    no era un bug del job ni una carrera con el scheduler (se descarto midiendo:
    `count(*)` no cambio entre las dos llamadas): era una identidad incompleta
    que se camuflo de test verde durante meses.
    """
    primera = registrar_impactos_de_hechos_cerrados(cursor, solo_nuevos=False)
    segunda = registrar_impactos_de_hechos_cerrados(cursor, solo_nuevos=False)

    assert segunda["filas_nuevas"] == 0
    assert segunda["filas_actualizadas"] == 0
    assert segunda["filas_intactas"] == (
        primera["filas_nuevas"]
        + primera["filas_actualizadas"]
        + primera["filas_intactas"]
    ), (
        "la identidad contable no cierra: la segunda corrida tiene que ver como "
        "intacta todo lo que la primera insertó, actualizó o dejó igual"
    )

    cursor.execute(
        """
        SELECT count(*) AS duplicadas FROM (
            SELECT hecho_id, tramo_id, fenomeno
              FROM impactos WHERE hecho_id IS NOT NULL
             GROUP BY 1, 2, 3 HAVING count(*) > 1
        ) d
        """
    )
    assert cursor.fetchone()["duplicadas"] == 0


def test_los_descartes_se_cuentan(cursor):
    """Un catalogo que no dice cuanto dejo afuera miente sobre su cobertura."""
    resumen = registrar_impactos_de_hechos_cerrados(cursor, solo_nuevos=False)
    assert resumen["hechos_considerados"] >= (
        resumen["hechos_catalogados"]
        + resumen["descartados_sin_tramo"]
        + resumen["descartados_sin_consecuencia"]
    )
    assert resumen["tipos_sin_mapear"] == []


def test_firmar_marca_corroborado_y_no_lo_pisa_el_job(cursor):
    """La firma humana es el recurso mas caro del sistema: media hora por dia.
    Un job que la sobrescribe en silencio la vuelve inutil."""
    # Semilla propia para poder verificar la segunda pasada aun en una base
    # recién migrada. No firmar un hecho arbitrario del ambiente de pruebas.
    cursor.execute("""
        INSERT INTO red_vial(ruta, km_desde, km_hasta, km_oficial, origen)
        VALUES ('RN9001', 1230, 1240, true, 'test-firma')
    """)
    cursor.execute("""
        INSERT INTO events(tipo, estado, ruta, km_desde, naturaleza_ventana)
        VALUES ('corte_total', 'vencido', 'RN9001', 1235, 'observada') RETURNING id
    """)
    hecho_id = cursor.fetchone()["id"]
    registrar_impactos_de_hechos_cerrados(cursor, solo_nuevos=False)

    tocadas = firmar_impactos_de_hecho(cursor, hecho_id, "sin_impacto", "tester", "nota")
    assert tocadas > 0

    cursor.execute(
        """
        SELECT consecuencia::text AS consecuencia, origen::text AS origen,
               verificado_por, verificado_en IS NOT NULL AS firmado
          FROM impactos WHERE hecho_id = %s
        """,
        (hecho_id,),
    )
    firmadas = cursor.fetchall()
    assert all(f["consecuencia"] == "sin_impacto" for f in firmadas)
    assert all(f["origen"] == "corroborado" for f in firmadas)
    assert all(f["firmado"] and f["verificado_por"] == "tester" for f in firmadas)

    # El job vuelve a correr y NO revierte la consecuencia firmada.
    registrar_impactos_de_hechos_cerrados(cursor, solo_nuevos=False)
    cursor.execute(
        "SELECT DISTINCT consecuencia::text AS c, origen::text AS o FROM impactos WHERE hecho_id = %s",
        (hecho_id,),
    )
    assert [dict(f) for f in cursor.fetchall()] == [{"c": "sin_impacto", "o": "corroborado"}]


def test_firmar_rechaza_una_consecuencia_inventada(cursor):
    with pytest.raises(ValueError):
        firmar_impactos_de_hecho(cursor, 1, "se_inundo_todo", "tester")
