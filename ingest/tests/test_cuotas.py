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


# ---------------------------------------------------------------------------
# gasto en DÓLARES (migración 100) — hermanas de las de arriba, otra unidad.
# `core/llm.py` es el único consumidor hoy (clave compartida "llm").
# ---------------------------------------------------------------------------

_CLAVE_GASTO = "prueba_cuota_gasto"


def _limpiar_gasto(cur, clave: str = _CLAVE_GASTO, periodo: str = _PERIODO) -> None:
    cur.execute(
        "DELETE FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (clave, periodo),
    )


def test_tope_usd_mensual_lee_la_env_generica(monkeypatch):
    monkeypatch.setenv("TOPE_USD_MENSUAL_LLM", "15")
    assert cuotas.tope_usd_mensual("llm") == 15.0


def test_tope_usd_mensual_sin_env_devuelve_el_por_defecto(monkeypatch):
    monkeypatch.delenv("TOPE_USD_MENSUAL_PRUEBA_INEXISTENTE", raising=False)
    assert cuotas.tope_usd_mensual("prueba_inexistente", por_defecto=15.0) == 15.0
    # Sin `por_defecto`: "sin tope configurado" es `None` de verdad, mismo
    # criterio que `tope_mensual` (no cuotifica, no un tope infinito).
    assert cuotas.tope_usd_mensual("prueba_inexistente") is None


def test_tope_usd_mensual_invalido_cae_al_por_defecto(monkeypatch):
    monkeypatch.setenv("TOPE_USD_MENSUAL_PRUEBA_INVALIDA", "no-es-un-numero")
    assert cuotas.tope_usd_mensual("prueba_invalida", por_defecto=7.5) == 7.5


def test_gasto_del_periodo_sin_fila_es_cero(cursor):
    _limpiar_gasto(cursor)
    assert cuotas.gasto_del_periodo(cursor, _CLAVE_GASTO, _PERIODO) == 0.0


def test_registrar_gasto_acumula(cursor):
    _limpiar_gasto(cursor)
    total = cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 0.5, periodo=_PERIODO)
    assert total == 0.5
    total = cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 0.25, periodo=_PERIODO)
    assert total == 0.75
    assert cuotas.gasto_del_periodo(cursor, _CLAVE_GASTO, _PERIODO) == 0.75


def test_registrar_gasto_no_aplica_ningun_tope_por_si_solo(cursor):
    """A diferencia de `reservar_llamada`, que bloquea al llegar al tope,
    `registrar_gasto` sólo acumula: el costo de una llamada al LLM se sabe
    DESPUÉS de hacerla, no hay nada que "reservar" de antemano. Quien decide
    "dejo de llamar" es `core/llm.py`, comparando el acumulado contra el
    tope por su cuenta."""
    _limpiar_gasto(cursor)
    total = cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 999.0, tope=15.0, periodo=_PERIODO)
    assert total == 999.0  # se registra igual, no lo bloquea


def test_registrar_gasto_deja_el_tope_por_auditoria(cursor):
    _limpiar_gasto(cursor)
    cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 1.0, tope=15.0, periodo=_PERIODO)
    cursor.execute(
        "SELECT tope_usd FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (_CLAVE_GASTO, _PERIODO),
    )
    assert float(cursor.fetchone()["tope_usd"]) == 15.0


def test_registrar_gasto_sin_tope_no_borra_el_tope_ya_guardado(cursor):
    """Un `registrar_gasto` posterior que no pasa `tope` (por ejemplo porque
    quien llama todavía no lo resolvió) no debe pisar el tope que ya quedó
    escrito de una llamada anterior."""
    _limpiar_gasto(cursor)
    cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 1.0, tope=15.0, periodo=_PERIODO)
    cuotas.registrar_gasto(cursor, _CLAVE_GASTO, 1.0, periodo=_PERIODO)  # sin tope
    cursor.execute(
        "SELECT tope_usd, gasto_usd FROM api_call_counters WHERE source_clave = %s AND periodo = %s",
        (_CLAVE_GASTO, _PERIODO),
    )
    fila = cursor.fetchone()
    assert float(fila["tope_usd"]) == 15.0
    assert float(fila["gasto_usd"]) == 2.0


# ---------------------------------------------------------------------------
# TOPE DIARIO (2026-08-21)
# ---------------------------------------------------------------------------
# El plan gratuito de Open-Meteo tiene tres topes: 600/min, 10.000/día y
# 300.000/mes. Hasta hoy acá sólo existía el mensual, así que el diario no lo
# vigilaba nadie: dos backfills de `pronostico_pasado` más `clima` y
# `clima_ensemble` lo agotaron y la carga de elevación murió al 26 % con un 429
# del proveedor. Nos frenó la API, no nosotros.


def test_el_periodo_diario_es_la_fecha_art(monkeypatch):
    from datetime import datetime

    from core.cuotas import TZ_ART, periodo_hoy

    assert periodo_hoy(datetime(2026, 8, 21, 23, 59, tzinfo=TZ_ART)) == "2026-08-21"


def test_el_periodo_diario_y_el_mensual_no_se_pisan():
    """Van a la MISMA columna `periodo`, que es text: '2026-08' y '2026-08-21'
    conviven en la clave `(source_clave, periodo)` y se distinguen a simple
    vista."""
    from datetime import datetime

    from core.cuotas import TZ_ART, periodo_actual, periodo_hoy

    momento = datetime(2026, 8, 21, 12, tzinfo=TZ_ART)
    assert periodo_actual(momento) != periodo_hoy(momento)
    assert periodo_hoy(momento).startswith(periodo_actual(momento))


def test_sin_env_no_hay_tope_diario(monkeypatch):
    from core.cuotas import tope_diario

    monkeypatch.delenv("TOPE_DIARIO_OPEN_METEO", raising=False)
    assert tope_diario("open_meteo") is None


def test_el_tope_diario_sale_del_entorno(monkeypatch):
    from core.cuotas import tope_diario

    monkeypatch.setenv("TOPE_DIARIO_OPEN_METEO", "9000")
    assert tope_diario("open_meteo") == 9000


def test_un_tope_diario_ilegible_se_ignora_en_vez_de_romper(monkeypatch):
    from core.cuotas import tope_diario

    monkeypatch.setenv("TOPE_DIARIO_OPEN_METEO", "nueve mil")
    assert tope_diario("open_meteo") is None


def test_el_diario_bloquea_al_llegar_al_tope(cursor):
    """Es el caso que no existía: el mensual no lo habría evitado, porque 10.000
    al día caben treinta veces en 300.000."""
    from core.cuotas import periodo_hoy, reservar_llamada

    hoy = periodo_hoy()
    assert reservar_llamada(cursor, "prueba_diaria", 2, periodo=hoy, diario=True)
    assert reservar_llamada(cursor, "prueba_diaria", 2, periodo=hoy, diario=True)
    assert not reservar_llamada(cursor, "prueba_diaria", 2, periodo=hoy, diario=True)


def test_la_pausa_por_cuota_diaria_es_hasta_manana_y_no_hasta_fin_de_mes(cursor):
    """Pausar 20 días por un tope que se resetea a medianoche apagaría la fuente
    por nada."""
    from datetime import datetime, timedelta

    from core.cuotas import TZ_ART, _fin_del_dia, _fin_de_mes

    ahora = datetime(2026, 8, 10, 15, tzinfo=TZ_ART)
    assert _fin_del_dia(ahora) == datetime(2026, 8, 11, 0, 0, tzinfo=TZ_ART)
    assert _fin_del_dia(ahora) < _fin_de_mes(ahora)
    assert _fin_del_dia(ahora) - ahora < timedelta(days=1)
