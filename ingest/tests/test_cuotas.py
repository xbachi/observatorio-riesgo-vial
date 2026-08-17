"""`core/cuotas.py`: cuotas mensuales de llamadas a API, generalizadas desde
`sources/tomtom/contador.py` (que ahora es un wrapper fino sobre este módulo).

Los tests puros no tocan la base; los que sí (`reservar_llamada`, `al_agotar`)
usan el fixture `cursor` (rollback siempre, se saltea sin DB).
"""

from __future__ import annotations

from core import cuotas

# ---------------------------------------------------------------------------
# tope_mensual — puro, con monkeypatch de env
# ---------------------------------------------------------------------------


def test_tope_mensual_lee_la_env_generica(monkeypatch):
    monkeypatch.setenv("TOPE_MENSUAL_CLIMA", "500")
    assert cuotas.tope_mensual("clima") == 500


def test_tope_mensual_sin_env_devuelve_el_por_defecto(monkeypatch):
    monkeypatch.delenv("TOPE_MENSUAL_PRUEBA_INEXISTENTE", raising=False)
    assert cuotas.tope_mensual("prueba_inexistente", por_defecto=42) == 42
    assert cuotas.tope_mensual("prueba_inexistente") is None  # sin por_defecto: None de verdad


def test_tope_mensual_tomtom_tiene_compatibilidad_hacia_atras(monkeypatch):
    """El .env de produccion ya tiene `TOMTOM_TOPE_MENSUAL` (nombre previo a
    esta generalizacion): tiene que seguir aplicando sin editarlo."""
    monkeypatch.delenv("TOPE_MENSUAL_TOMTOM", raising=False)
    monkeypatch.setenv("TOMTOM_TOPE_MENSUAL", "999")
    assert cuotas.tope_mensual("tomtom") == 999


def test_tope_mensual_generica_no_pisa_a_tomtom(monkeypatch):
    """`TOPE_MENSUAL_TOMTOM` (el nombre nuevo) tiene prioridad sobre el viejo."""
    monkeypatch.setenv("TOPE_MENSUAL_TOMTOM", "111")
    monkeypatch.setenv("TOMTOM_TOPE_MENSUAL", "999")
    assert cuotas.tope_mensual("tomtom") == 111


def test_tope_mensual_invalido_cae_al_por_defecto(monkeypatch):
    monkeypatch.setenv("TOPE_MENSUAL_PRUEBA_INVALIDA", "no-es-un-entero")
    assert cuotas.tope_mensual("prueba_invalida", por_defecto=7) == 7


# ---------------------------------------------------------------------------
# reservar_llamada — atómico, contra Postgres de verdad
# ---------------------------------------------------------------------------

_CLAVE_RESERVAS = "prueba_cuota_reservas"
_PERIODO = "2026-01"


def _limpiar_contador(cur, clave: str, periodo: str = _PERIODO) -> None:
    cur.execute(
        "DELETE FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (clave, periodo),
    )


def test_reservar_llamada_hasta_el_tope_y_la_siguiente_falla(cursor):
    _limpiar_contador(cursor, _CLAVE_RESERVAS)

    for _ in range(3):
        assert cuotas.reservar_llamada(cursor, _CLAVE_RESERVAS, tope=3, periodo=_PERIODO) is True
    assert cuotas.llamadas_del_mes(cursor, _CLAVE_RESERVAS, _PERIODO) == 3

    assert cuotas.reservar_llamada(cursor, _CLAVE_RESERVAS, tope=3, periodo=_PERIODO) is False
    # La llamada bloqueada no incrementa el contador.
    assert cuotas.llamadas_del_mes(cursor, _CLAVE_RESERVAS, _PERIODO) == 3


def test_reservar_llamada_sin_tope_configurado_no_escribe_nada(cursor, monkeypatch):
    clave = "prueba_cuota_sin_tope"
    monkeypatch.delenv(f"TOPE_MENSUAL_{clave.upper()}", raising=False)
    _limpiar_contador(cursor, clave)

    assert cuotas.tope_mensual(clave) is None  # nadie configuro un tope para esta clave
    assert cuotas.reservar_llamada(cursor, clave, tope=None, periodo=_PERIODO) is True
    # "No cuotifica" es NO-OP: ni bloquea ni deja rastro en el contador.
    assert cuotas.llamadas_del_mes(cursor, clave, _PERIODO) == 0


# ---------------------------------------------------------------------------
# al_agotar — el fork tomtom (activa=false) vs el resto (pausada_hasta)
# ---------------------------------------------------------------------------


def test_al_agotar_tomtom_desactiva_la_fuente(cursor):
    # `pausada_hasta` se limpia en el arranque igual que en el test hermano: sin
    # eso el assert de abajo no mide lo que hizo `al_agotar`, mide lo que dejó
    # el cortacircuito en la fila REAL de tomtom. Pasaba sólo mientras tomtom no
    # estuviera pausada, y hoy lo está por los 401.
    cursor.execute(
        """
        UPDATE sources
           SET activa = true, motivo_desactivacion = NULL,
               pausada_hasta = NULL, pausada_motivo = NULL
         WHERE clave = 'tomtom'
        """
    )
    cuotas.al_agotar(cursor, "tomtom", llamadas=2300, tope=2300)
    cursor.execute(
        "SELECT activa, motivo_desactivacion, pausada_hasta FROM sources WHERE clave = 'tomtom'"
    )
    fila = cursor.fetchone()
    assert fila["activa"] is False
    assert "2300/2300" in (fila["motivo_desactivacion"] or "")
    # tomtom usa el apagado humano/permanente, no la pausa automatica.
    assert fila["pausada_hasta"] is None


def test_al_agotar_otra_fuente_pausa_en_vez_de_desactivar(cursor):
    clave = "prueba_cuota_pausa"
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza)
        VALUES (%s, 'Fuente de prueba (cuotas)', 'api', 'medio')
        ON CONFLICT (clave) DO UPDATE SET
            activa = true, pausada_hasta = NULL, pausada_motivo = NULL
        """,
        (clave,),
    )
    cuotas.al_agotar(cursor, clave, llamadas=100, tope=100)
    cursor.execute(
        "SELECT activa, pausada_hasta, pausada_motivo FROM sources WHERE clave = %s", (clave,)
    )
    fila = cursor.fetchone()
    assert fila["activa"] is True  # `activa` es el apagado humano: esto no lo toca
    assert fila["pausada_hasta"] is not None
    assert fila["pausada_motivo"] == "cuota mensual agotada"


def test_reservar_llamada_al_llegar_al_tope_dispara_al_agotar(cursor):
    """Efecto de punta a punta: `reservar_llamada` sobre una fuente NO tomtom
    que llega al tope deja la fuente pausada, sin que el llamador tenga que
    invocar `al_agotar` a mano."""
    clave = "prueba_cuota_e2e"
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza)
        VALUES (%s, 'Fuente de prueba (cuotas e2e)', 'api', 'medio')
        ON CONFLICT (clave) DO UPDATE SET
            activa = true, pausada_hasta = NULL, pausada_motivo = NULL
        """,
        (clave,),
    )
    _limpiar_contador(cursor, clave)

    assert cuotas.reservar_llamada(cursor, clave, tope=1, periodo=_PERIODO) is True
    cursor.execute("SELECT pausada_hasta, pausada_motivo FROM sources WHERE clave = %s", (clave,))
    fila = cursor.fetchone()
    assert fila["pausada_hasta"] is not None
    assert fila["pausada_motivo"] == "cuota mensual agotada"
