"""Una fuente activa que el proceso no puede correr tiene que AVISAR.

`core.registro.FUENTES` se arma con los imports al arrancar el proceso.
`Programador.sincronizar` corre cada 10 min y relee la DB, pero no el codigo:
una fuente agregada al registro despues del arranque queda `activa` en `sources`,
no esta en `FUENTES`, y el filtro la descartaba **en silencio**.

Medido el 2026-08-21: `pna_web` entro al registro el 20/08 12:17, el scheduler
venia de las 08:02, y estuvo 20 h sin correr con cadencia de 6 h y CERO lineas
en el log.
"""

import logging

import scheduler


def _filas(claves):
    return [
        {"clave": c, "frecuencia_minutos": 60, "corredores": [], "ultima_corrida": None}
        for c in claves
    ]


def _parchear(monkeypatch, en_db, en_memoria, en_disco):
    monkeypatch.setattr(scheduler, "fuentes_implementadas", lambda: list(en_memoria))
    monkeypatch.setattr(scheduler, "_claves_del_registro_en_disco", lambda: set(en_disco))

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            return None

        def fetchall(self):
            return _filas(en_db)

    class _Con:
        def cursor(self):
            return _Cur()

        def close(self):
            return None

    monkeypatch.setattr(scheduler, "obtener_conexion", lambda: _Con())


def test_avisa_de_la_fuente_que_entro_despues_del_arranque(monkeypatch, caplog):
    # `pna_web` está en la DB y en el registro EN DISCO, pero no en memoria.
    _parchear(monkeypatch, en_db=["pna", "pna_web"], en_memoria={"pna"},
              en_disco={"pna", "pna_web"})
    with caplog.at_level(logging.WARNING):
        devueltas = scheduler.leer_fuentes_activas()
    assert [f["clave"] for f in devueltas] == ["pna"]
    assert "pna_web" in caplog.text
    assert "reiniciar" in caplog.text.lower()


def test_no_avisa_de_una_fuente_que_nadie_implemento(monkeypatch, caplog):
    # `manual` se carga desde /carga y el scheduler no la ingiere: no está en el
    # registro en disco. Avisar de ella sería ruido cada 10 minutos.
    _parchear(monkeypatch, en_db=["pna", "manual"], en_memoria={"pna"}, en_disco={"pna"})
    with caplog.at_level(logging.WARNING):
        devueltas = scheduler.leer_fuentes_activas()
    assert [f["clave"] for f in devueltas] == ["pna"]
    assert "manual" not in caplog.text


def test_sin_faltantes_no_avisa_nada(monkeypatch, caplog):
    _parchear(monkeypatch, en_db=["pna"], en_memoria={"pna"}, en_disco={"pna"})
    with caplog.at_level(logging.WARNING):
        scheduler.leer_fuentes_activas()
    assert caplog.text == ""


def test_el_registro_en_disco_incluye_las_fuentes_reales():
    # Sin monkeypatch: el parser de `ast` tiene que leer el archivo de verdad.
    claves = scheduler._claves_del_registro_en_disco()
    assert {"pna_web", "vialidad_neuquen", "tomtom"} <= claves
    assert "manual" not in claves


def test_el_helper_nunca_voltea_al_scheduler(monkeypatch):
    # Si el archivo del registro no se puede leer, devuelve vacío y sigue.
    import core.registro as registro_modulo

    monkeypatch.setattr(registro_modulo, "__file__", "/no/existe/registro.py")
    assert scheduler._claves_del_registro_en_disco() == set()
