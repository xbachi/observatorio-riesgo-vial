"""Que pasa cuando el LLM devuelve basura, en `dvba` y `vialidad_nacional`.

Regla de CLAUDE.md: "JSON estricto validado con Pydantic; 1 reintento y luego
`extraction_failures`". Las dos fuentes atrapaban `ExtraccionFallida`, dejaban
un `log.warning` y seguian: la llamada a Sonnet se pagaba, el parte se perdia y
la corrida cerraba en `ok` sin dejar una fila en ningun lado.

Los tests de `extraction_failures` escriben de verdad (la funcion abre su propia
conexion y commitea, asi que el rollback del fixture `cursor` no la alcanza) y
borran lo que escribieron. Si no hay base, se saltean.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from core.llm import ExtraccionFallida
from core.modelos import Observacion, TipoEvento
from core.runner import DocumentoCrudo
from sources.dvba.fuente import FuenteDvba
from sources.vialidad_nacional.fuente import (
    CLAVE_PROVINCIA,
    CLAVE_RUTA,
    CLAVE_TRAMO,
    FuenteVialidadNacional,
    HORIZONTE_VIGENCIA_DIAS,
    _Pendiente,
    vigencia_hasta_confiable,
)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

JSON_ROTO = '{"observaciones": [{"tipo": "corte_total", '
ERROR_LLM = "Expecting property name enclosed in double quotes: line 1 column 40"
MARCA = "PRUEBA-QA-EXTRACTION-FAILURES"


class _LlmQueDevuelveBasura:
    """Stub del cliente LLM: siempre falla como falla el real tras el reintento."""

    dry_run = False
    costo_acumulado_usd = 0.0

    def llamar_json(self, *args, **kwargs):
        raise ExtraccionFallida(JSON_ROTO, ERROR_LLM)


def _fallos_de(cursor, clave: str) -> list[dict]:
    cursor.execute(
        """
        SELECT f.modelo, f.paso, f.texto_crudo, f.error
          FROM extraction_failures f
          JOIN sources s ON s.id = f.source_id
         WHERE s.clave = %s AND f.error LIKE %s
        """,
        (clave, f"%{MARCA}%"),
    )
    return cursor.fetchall()


def _limpiar():
    from core.db import conexion

    with conexion() as con, con.cursor() as cur:
        cur.execute("DELETE FROM extraction_failures WHERE error LIKE %s", (f"%{MARCA}%",))


# --------------------------------------------------------------------------
# dvba
# --------------------------------------------------------------------------


def test_dvba_deja_el_json_invalido_en_extraction_failures(cursor):
    fuente = FuenteDvba()
    fuente.llm = _LlmQueDevuelveBasura()
    doc = DocumentoCrudo(
        url="https://www.vialidad.gba.gob.ar/noticiadvba.php?id_noticia=9999",
        contenido_texto="Restricción de tránsito pesado.",
        metadatos={"id_noticia": MARCA},
    )
    try:
        assert fuente._extraer_con_llm("Restricción de tránsito pesado.", doc) == []

        filas = _fallos_de(cursor, "dvba")
        assert len(filas) == 1
        assert filas[0]["paso"] == "extraer"
        assert filas[0]["modelo"] == "claude-sonnet-4-6"
        # El crudo que devolvio el modelo queda entero para poder reprocesarlo.
        assert filas[0]["texto_crudo"] == JSON_ROTO
        assert ERROR_LLM in filas[0]["error"]
        assert MARCA in filas[0]["error"]  # se puede volver a la noticia
    finally:
        _limpiar()


def test_dvba_en_dry_run_no_escribe_nada(cursor):
    """`--dry-run` no toca la base (unica excepcion: el contador de TomTom)."""
    fuente = FuenteDvba()
    fuente.llm = _LlmQueDevuelveBasura()
    fuente.llm.dry_run = True
    doc = DocumentoCrudo(url="x", contenido_texto="y", metadatos={"id_noticia": MARCA})
    try:
        assert fuente._extraer_con_llm("y", doc) == []
        assert _fallos_de(cursor, "dvba") == []
    finally:
        _limpiar()


# --------------------------------------------------------------------------
# vialidad_nacional
# --------------------------------------------------------------------------


def test_vialidad_nacional_deja_el_json_invalido_en_extraction_failures(cursor):
    fuente = FuenteVialidadNacional()
    fuente.llm = _LlmQueDevuelveBasura()
    pendiente = _Pendiente(
        texto=f"Corte total por obra. {MARCA}",
        tramo={
            CLAVE_PROVINCIA: "Santa Fe",
            CLAVE_RUTA: "9",
            CLAVE_TRAMO: f"Rosario - Cañada de Gómez {MARCA}",
        },
        estado="CORTE TOTAL",
    )
    try:
        assert fuente._extraer_con_llm("prompt", pendiente) is None

        filas = _fallos_de(cursor, "vialidad_nacional")
        assert len(filas) == 1
        assert filas[0]["paso"] == "extraer"
        assert filas[0]["texto_crudo"] == JSON_ROTO
        assert "Santa Fe" in filas[0]["error"]  # se puede volver al tramo
    finally:
        _limpiar()


# --------------------------------------------------------------------------
# vigencia_hasta que el LLM devuelve sin ancla
# --------------------------------------------------------------------------

PARTE = datetime(2026, 8, 15, 9, 0, tzinfo=TZ_ART)


def test_vigencia_hasta_lejana_del_llm_no_se_copia():
    """Un fin de vigencia lejano deja el evento activo hasta esa fecha.

    `core/dedup.marcar_vencidos` aplica la regla de las 6 h sin reporte SOLO si
    `vigencia_hasta` es NULL, asi que un 2028 del LLM (que ni siquiera ve la
    fecha del parte) es un evento activo por años.
    """
    lejano = datetime(2028, 3, 1, tzinfo=TZ_ART)
    assert vigencia_hasta_confiable(lejano, PARTE) is None
    # Justo pasado el horizonte tampoco entra...
    assert vigencia_hasta_confiable(
        PARTE + timedelta(days=HORIZONTE_VIGENCIA_DIAS + 1), PARTE
    ) is None
    # ...y una ventana de obra normal si.
    plausible = PARTE + timedelta(days=20)
    assert vigencia_hasta_confiable(plausible, PARTE) == plausible


def test_vigencia_hasta_anterior_al_parte_tampoco_se_copia():
    assert vigencia_hasta_confiable(PARTE - timedelta(days=30), PARTE) is None
    # Margen de un dia: el parte publicado unas horas despues del inicio pasa.
    casi = PARTE - timedelta(hours=5)
    assert vigencia_hasta_confiable(casi, PARTE) == casi


def test_completar_no_deja_pasar_la_vigencia_lejana_a_la_observacion():
    """Prueba de punta a punta sobre `_completar`, que es donde se copiaba."""
    obs = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="Rosario - Cañada de Gómez — CORTE TOTAL",
        publicado_en=PARTE,
        vigencia_desde=PARTE,
        vigencia_hasta=None,
    )
    extraida = Observacion(
        tipo=TipoEvento.CORTE_TOTAL,
        descripcion_original="lo que devolvio el LLM",
        vigencia_hasta=datetime(2028, 3, 1, tzinfo=TZ_ART),
        causa="obra",
    )
    FuenteVialidadNacional._completar(obs, extraida)

    assert obs.vigencia_hasta is None  # vence por falta de reporte, como debe
    assert obs.causa == "obra"  # lo demas que aporto el LLM sigue entrando


def test_completar_acepta_una_ventana_plausible():
    fin = PARTE + timedelta(days=10)
    obs = Observacion(
        tipo=TipoEvento.OBRA,
        descripcion_original="tramo",
        publicado_en=PARTE,
        vigencia_hasta=None,
    )
    extraida = Observacion(
        tipo=TipoEvento.OBRA, descripcion_original="llm", vigencia_hasta=fin
    )
    FuenteVialidadNacional._completar(obs, extraida)
    assert obs.vigencia_hasta == fin
