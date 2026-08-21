"""El vigilante de disco y las purgas de retencion.

Existen porque el 2026-08-21 el disco de la maquina llego a **137 MB libres** y
nos enteramos porque `psql` no podia crear un archivo temporal — con el disco
lleno ni siquiera se podia correr el DELETE que lo habria limpiado. Habia DOS
funciones de purga escritas y aplicadas en la base, y ninguna la llamaba nadie:
`purgar_evidencia_amenazas` (034) y `purgar_pronosticos_weather` (025).
"""

import logging
from collections import namedtuple

import scheduler

_Uso = namedtuple("_Uso", "total used free")


def _con_disco(monkeypatch, libres_gb):
    import shutil

    monkeypatch.setattr(
        shutil, "disk_usage",
        lambda _p: _Uso(200 * 1024**3, 0, int(libres_gb * 1024**3)),
    )

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, *a):
            self._sql = sql

        def fetchone(self):
            if "data_directory" in self._sql:
                return {"data_directory": "/tmp/pg"}
            return {"n": 5 * 1024**3}

    class _Con:
        def cursor(self):
            return _Cur()

        def close(self):
            return None

    monkeypatch.setattr(scheduler, "obtener_conexion", lambda: _Con())


def test_disco_al_limite_es_ERROR(monkeypatch, caplog):
    _con_disco(monkeypatch, libres_gb=0.5)
    with caplog.at_level(logging.WARNING):
        scheduler.job_espacio_en_disco()
    assert "CRITICO" in caplog.text
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_disco_justo_es_WARNING(monkeypatch, caplog):
    _con_disco(monkeypatch, libres_gb=5)
    with caplog.at_level(logging.WARNING):
        scheduler.job_espacio_en_disco()
    assert "poco disco" in caplog.text
    assert all(r.levelno < logging.ERROR for r in caplog.records)


def test_disco_holgado_no_grita(monkeypatch, caplog):
    _con_disco(monkeypatch, libres_gb=50)
    with caplog.at_level(logging.WARNING):
        scheduler.job_espacio_en_disco()
    assert caplog.text == ""


def test_el_vigilante_nunca_voltea_al_scheduler(monkeypatch, caplog):
    def _explota():
        raise RuntimeError("sin base")

    monkeypatch.setattr(scheduler, "obtener_conexion", _explota)
    with caplog.at_level(logging.ERROR):
        scheduler.job_espacio_en_disco()  # no debe propagar
    assert "espacio en disco" in caplog.text


def test_las_dos_funciones_de_purga_existen_en_la_base(cursor):
    """Si alguien renombra una funcion, el job la llama y falla en silencio."""
    cursor.execute(
        "SELECT proname FROM pg_proc WHERE proname IN "
        "('purgar_evidencia_amenazas', 'purgar_pronosticos_weather')"
    )
    nombres = {f["proname"] for f in cursor.fetchall()}
    assert nombres == {"purgar_evidencia_amenazas", "purgar_pronosticos_weather"}


def test_la_purga_de_pronostico_no_toca_observaciones(cursor):
    """La garantia que declara `sources/clima/FUENTE.md`."""
    cursor.execute(
        "SELECT pg_get_functiondef(oid) AS d FROM pg_proc "
        " WHERE proname = 'purgar_pronosticos_weather'"
    )
    definicion = cursor.fetchone()["d"]
    assert "es_pronostico" in definicion
    assert "DELETE FROM weather_samples" in definicion
