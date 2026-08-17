"""`core/salud_fuentes.py`: el cortacircuito por fuente (migración 082).

Los tests que tocan la base usan el fixture `cursor` (rollback siempre, se
saltea sin DB). `prueba_breaker` es una fuente sintética que se limpia sola
al terminar el test porque nada se commitea.
"""

from __future__ import annotations

from core.salud_fuentes import (
    PoliticaCortacircuito,
    cooldown_escalonado,
    esta_pausada,
    leer_politica,
    registrar_resultado,
)

CLAVE = "prueba_breaker"


def _crear_fuente_prueba(cur, clave: str = CLAVE) -> int:
    """Inserta (o resetea) la fuente sintética y devuelve su id."""
    cur.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza)
        VALUES (%s, 'Fuente de prueba (cortacircuito)', 'api', 'medio')
        ON CONFLICT (clave) DO UPDATE SET
            pausada_hasta = NULL, pausada_motivo = NULL
        RETURNING id
        """,
        (clave,),
    )
    return cur.fetchone()["id"]


def _insertar_corridas(cur, source_id: int, estados: list[str]) -> None:
    for estado in estados:
        cur.execute(
            """
            INSERT INTO ingestion_runs (source_id, estado, dry_run, iniciada_en)
            VALUES (%s, %s, false, now())
            """,
            (source_id, estado),
        )


def _pausada_hasta(cur, clave: str = CLAVE):
    cur.execute("SELECT pausada_hasta, pausada_motivo FROM sources WHERE clave = %s", (clave,))
    return cur.fetchone()


# --------------------------------------------------------------------------
# registrar_resultado
# --------------------------------------------------------------------------


def test_tres_errores_seguidos_de_clase_transitoria_pausa(cursor):
    source_id = _crear_fuente_prueba(cursor)
    _insertar_corridas(cursor, source_id, ["error", "error", "error"])

    motivo = registrar_resultado(cursor, CLAVE, "error", "PROVIDER")

    assert motivo is not None
    fila = _pausada_hasta(cursor)
    cursor.execute("SELECT now() AS ahora")
    ahora = cursor.fetchone()["ahora"]
    assert fila["pausada_hasta"] is not None
    assert fila["pausada_hasta"] > ahora


def test_menos_de_umbral_fallos_no_pausa(cursor):
    source_id = _crear_fuente_prueba(cursor)
    _insertar_corridas(cursor, source_id, ["error", "error"])  # umbral es 3

    motivo = registrar_resultado(cursor, CLAVE, "error", "PROVIDER")

    assert motivo is None
    assert _pausada_hasta(cursor)["pausada_hasta"] is None


def test_ok_limpia_la_pausa(cursor):
    source_id = _crear_fuente_prueba(cursor)
    cursor.execute(
        """UPDATE sources SET pausada_hasta = now() + interval '1 hour',
                               pausada_motivo = 'lo que sea'
            WHERE id = %s""",
        (source_id,),
    )

    motivo = registrar_resultado(cursor, CLAVE, "ok", None)

    assert motivo is None
    fila = _pausada_hasta(cursor)
    assert fila["pausada_hasta"] is None
    assert fila["pausada_motivo"] is None


def test_auth_pausa_al_menos_seis_horas_sin_esperar_racha(cursor):
    _crear_fuente_prueba(cursor)

    motivo = registrar_resultado(cursor, CLAVE, "error", "AUTH")

    assert motivo is not None and "AUTH" in motivo
    cursor.execute(
        "SELECT extract(epoch FROM (pausada_hasta - now())) / 60 AS minutos "
        "FROM sources WHERE clave = %s",
        (CLAVE,),
    )
    minutos = cursor.fetchone()["minutos"]
    assert minutos >= 355  # ~360 (auth_pausa_min del YAML), con margen


def test_parcial_no_pausa(cursor):
    source_id = _crear_fuente_prueba(cursor)
    _insertar_corridas(cursor, source_id, ["error", "error", "error"])

    motivo = registrar_resultado(cursor, CLAVE, "parcial", "PROVIDER")

    assert motivo is None
    assert _pausada_hasta(cursor)["pausada_hasta"] is None


def test_schema_no_pausa_ni_con_racha_de_errores(cursor):
    source_id = _crear_fuente_prueba(cursor)
    _insertar_corridas(cursor, source_id, ["error", "error", "error"])

    motivo = registrar_resultado(cursor, CLAVE, "error", "SCHEMA")

    assert motivo is None
    assert _pausada_hasta(cursor)["pausada_hasta"] is None


def test_racha_escala_el_cooldown_tras_medio_abierto(cursor):
    """Simula el ciclo half-open: una pausa anterior (leída del motivo) más una
    nueva racha de errores tiene que duplicar el cooldown, no repetir el mínimo."""
    source_id = _crear_fuente_prueba(cursor)
    # `esta_pausada` deja este motivo así al vencer (sólo limpia `pausada_hasta`).
    cursor.execute(
        "UPDATE sources SET pausada_motivo = '3 errores seguidos (PROVIDER); "
        "pausa #1 de 30 min' WHERE id = %s",
        (source_id,),
    )
    _insertar_corridas(cursor, source_id, ["error", "error", "error"])

    motivo = registrar_resultado(cursor, CLAVE, "error", "PROVIDER")

    assert motivo is not None and "#2" in motivo
    cursor.execute(
        "SELECT extract(epoch FROM (pausada_hasta - now())) / 60 AS minutos "
        "FROM sources WHERE clave = %s",
        (CLAVE,),
    )
    minutos = cursor.fetchone()["minutos"]
    assert 55 <= minutos <= 65  # cooldown_min(30) * 2**1 = 60, con margen


# --------------------------------------------------------------------------
# esta_pausada
# --------------------------------------------------------------------------


def test_esta_pausada_devuelve_el_motivo_mientras_dura(cursor):
    source_id = _crear_fuente_prueba(cursor)
    cursor.execute(
        """UPDATE sources SET pausada_hasta = now() + interval '1 hour',
                               pausada_motivo = 'motivo vigente'
            WHERE id = %s""",
        (source_id,),
    )

    assert esta_pausada(cursor, CLAVE) == "motivo vigente"


def test_esta_pausada_limpia_y_deja_correr_cuando_vencio(cursor):
    source_id = _crear_fuente_prueba(cursor)
    cursor.execute(
        """UPDATE sources SET pausada_hasta = now() - interval '1 minute',
                               pausada_motivo = 'motivo viejo'
            WHERE id = %s""",
        (source_id,),
    )

    assert esta_pausada(cursor, CLAVE) is None
    fila = _pausada_hasta(cursor)
    assert fila["pausada_hasta"] is None


def test_esta_pausada_sin_pausa_devuelve_none(cursor):
    _crear_fuente_prueba(cursor)
    assert esta_pausada(cursor, CLAVE) is None


# --------------------------------------------------------------------------
# cooldown_escalonado (pura, sin DB)
# --------------------------------------------------------------------------


def test_cooldown_escalonado_duplica_hasta_el_tope():
    pol = PoliticaCortacircuito(umbral_fallos=3, cooldown_min=30, cooldown_max_min=360, auth_pausa_min=360)

    assert cooldown_escalonado(pol, 0) == 30
    assert cooldown_escalonado(pol, 1) == 60
    assert cooldown_escalonado(pol, 2) == 120
    assert cooldown_escalonado(pol, 3) == 240
    assert cooldown_escalonado(pol, 4) == 360  # 480 sin tope, capado a 360
    assert cooldown_escalonado(pol, 10) == 360


def test_leer_politica_trae_los_defaults_del_yaml():
    pol = leer_politica()
    assert pol == PoliticaCortacircuito(
        umbral_fallos=3, cooldown_min=30, cooldown_max_min=360, auth_pausa_min=360
    )
