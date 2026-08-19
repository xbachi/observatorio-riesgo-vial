"""Qué estados de `events` alimentan el motor de amenazas.

El commit que introdujo `dudoso` (`dedup.estado_por_contradiccion`) dejó un
efecto secundario: el motor filtraba `estado = 'activo'` en cinco lugares, así
que un evento que pasaba a `dudoso` **desaparecía** de la inferencia. La
decisión es la contraria: que siga alimentando el motor.

EL TEST QUE JUSTIFICA EL ARCHIVO es el par
`test_un_evento_dudoso_sigue_alimentando_el_motor` +
`test_vencido_y_desmentido_siguen_sin_entrar`. El primero exige que el `dudoso`
entre —con la confianza ya penalizada, o sea pesando poco pero existiendo—; el
segundo exige que entrar no sea abrir el filtro a cualquier estado. Lo que se
sumó es `dudoso` y nada más: `vencido` es un hecho que terminó y `desmentido`
es el veredicto humano de que era falso.

Por qué `dudoso` entra: ya paga el precio de estar en disputa dentro de su
propia `confianza` (−0,30), y el aporte de un evento es proporcional a esa
confianza. Esconderlo falla del lado inseguro — si la página oficial es la que
está desactualizada, nos quedaríamos sin la única advertencia que teníamos.
Mismo criterio de "declarar en vez de esconder" que `eventos_sin_ubicacion` y
`cobertura_degradada`.

Los que tocan Postgres usan el fixture `cursor`, que siempre hace rollback.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    ESTADOS_QUE_ALIMENTAN,
    SQL_ESTADOS_QUE_ALIMENTAN,
    _leer_eventos_activos,
    _leer_tasa_base,
    aporte_evento,
    cargar_reglas,
    matchear_eventos_tramos,
)

AHORA = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)

# La penalidad por contradicción de `config/confianza.yaml`. Se escribe acá el
# número esperado y no se importa el YAML a propósito: si alguien lo cambia,
# este test tiene que hacer ruido.
BASE_OFICIAL = 0.70
PENALIDAD_CONTRADICCION = 0.30


@pytest.fixture()
def cfg():
    return cargar_reglas()


def evento(**kwargs) -> dict:
    """Un evento con la forma que devuelve `_leer_eventos_activos`."""
    base = {
        "id": 1,
        "tipo": "corte_total",
        "severidad": "alta",
        "estado": "activo",
        "ruta": "RN9",
        "resumen": "corte",
        "confianza": BASE_OFICIAL,
        "probabilidad_ocurrencia": None,
        "ocurrido_desde": AHORA - timedelta(hours=1),
        "ocurrido_hasta": None,
        "ultima_actualizacion": AHORA,
        "naturaleza_ventana": "observada",
        "contradicciones": None,
        "fuentes": ["medios"],
        "observaciones": [10],
        "ultima_observacion": 10,
    }
    return base | kwargs


# ---------------------------------------------------------------------------
# El criterio, escrito una sola vez
# ---------------------------------------------------------------------------


def test_los_dos_estados_vivos_y_ninguno_mas():
    """La constante y su fragmento SQL no pueden decir cosas distintas."""
    assert ESTADOS_QUE_ALIMENTAN == ("activo", "dudoso")
    assert SQL_ESTADOS_QUE_ALIMENTAN == "('activo', 'dudoso')"


# ---------------------------------------------------------------------------
# El aporte: pesa poco, pero se declara
# ---------------------------------------------------------------------------


def test_el_dudoso_aporta_menos_pero_no_cero(cfg):
    """La penalidad ya viene DENTRO de `confianza`: el aporte baja proporcional.

    No hay ningún factor extra por ser `dudoso`. Si lo hubiera, la penalidad se
    estaría aplicando dos veces sobre el mismo hecho.
    """
    ventana = (AHORA, AHORA + timedelta(hours=6))
    sano = aporte_evento(evento(), *ventana, cfg, AHORA)
    dudoso = aporte_evento(
        evento(
            estado="dudoso",
            confianza=BASE_OFICIAL - PENALIDAD_CONTRADICCION,
            contradicciones=[{"fuente": "medios", "fuente_contraria": "vialidad_nacional"}],
        ),
        *ventana,
        cfg,
        AHORA,
    )
    assert dudoso is not None
    assert dudoso.valor > 0
    assert dudoso.valor < sano.valor
    assert dudoso.valor == pytest.approx(
        sano.valor * (BASE_OFICIAL - PENALIDAD_CONTRADICCION) / BASE_OFICIAL
    )


def test_el_desglose_declara_que_el_evento_es_dudoso(cfg):
    """Entrar no es entrar de incógnito: la procedencia lo dice.

    `contradicha` dice que hubo desacuerdo; `estado_evento` dice de qué lado
    quedó el evento, y queda congelado en el desglose (no se lee del evento vivo
    al mirar la pantalla: la pregunta es con qué se calculó).
    """
    ventana = (AHORA, AHORA + timedelta(hours=6))
    dudoso = aporte_evento(
        evento(estado="dudoso", contradicciones=[{"fuente": "medios"}]), *ventana, cfg, AHORA
    )
    assert dudoso.detalle["estado_evento"] == "dudoso"
    assert dudoso.detalle["contradicha"] is True

    # Un evento normal no ensucia el desglose con una marca que no dice nada.
    sano = aporte_evento(evento(), *ventana, cfg, AHORA)
    assert "estado_evento" not in sano.detalle


# ---------------------------------------------------------------------------
# La lectura desde la base
# ---------------------------------------------------------------------------


def _tramo_con_geom(cur) -> dict:
    cur.execute(
        """
        SELECT id, ruta, km_desde, km_hasta
          FROM red_vial
         WHERE km_oficial AND geom IS NOT NULL AND ruta IS NOT NULL
         ORDER BY id
         LIMIT 1
        """
    )
    tramo = cur.fetchone()
    if tramo is None:
        pytest.skip("`red_vial` sin tramos con geometría y km oficial")
    return tramo


def _evento_sobre_el_tramo(cur, tramo: dict, estado: str, confianza: float = 0.40) -> int:
    """Un evento ubicado sobre la traza del tramo, con el estado que se pida."""
    cur.execute(
        """
        INSERT INTO events (tipo, ruta, estado, resumen, confianza,
                            ocurrido_desde, naturaleza_ventana,
                            primera_vez_visto, ultima_actualizacion, geom)
        VALUES ('corte_total', %s, %s::estado_evento, %s, %s,
                now() - interval '1 hour', 'observada', now(), now(),
                (SELECT ST_ClosestPoint(geom::geometry,
                                        ST_Centroid(geom::geometry))::geography
                   FROM red_vial WHERE id = %s))
        RETURNING id
        """,
        (tramo["ruta"], estado, f"evento {estado}", confianza, tramo["id"]),
    )
    return cur.fetchone()["id"]


def _matcheados(indice) -> set[int]:
    return {ev for pares in indice.values() for ev, _ in pares}


def test_un_evento_dudoso_sigue_alimentando_el_motor(cursor, cfg):
    """Golden test: el `dudoso` se lee, se ubica y llega al tramo."""
    tramo = _tramo_con_geom(cursor)
    dudoso = _evento_sobre_el_tramo(cursor, tramo, "dudoso", confianza=0.40)

    eventos = _leer_eventos_activos(cursor)
    assert dudoso in eventos
    assert eventos[dudoso]["estado"] == "dudoso"
    # Con la confianza ya penalizada: pesa poco, pero no desaparece.
    assert eventos[dudoso]["confianza"] == pytest.approx(0.40)

    indice, metricas = matchear_eventos_tramos(cursor, cfg)
    assert dudoso in _matcheados(indice)
    assert tramo["id"] in indice and dudoso in {e for e, _ in indice[tramo["id"]]}


def test_vencido_y_desmentido_siguen_sin_entrar(cursor, cfg):
    """No-regresión: se sumó `dudoso`, no se abrió el filtro a cualquier estado."""
    tramo = _tramo_con_geom(cursor)
    vencido = _evento_sobre_el_tramo(cursor, tramo, "vencido")
    desmentido = _evento_sobre_el_tramo(cursor, tramo, "desmentido")

    eventos = _leer_eventos_activos(cursor)
    assert vencido not in eventos
    assert desmentido not in eventos

    indice, _ = matchear_eventos_tramos(cursor, cfg)
    assert not ({vencido, desmentido} & _matcheados(indice))


def test_el_dudoso_entra_al_denominador_de_cobertura(cursor, cfg):
    """`eventos_matcheados` y `eventos_activos` tienen que medir el mismo universo.

    Si el denominador siguiera contando sólo `activo` mientras las consultas de
    match traen también `dudoso`, la resta dejaría de cerrar (y podría dar
    negativa).
    """
    tramo = _tramo_con_geom(cursor)
    _, antes = matchear_eventos_tramos(cursor, cfg)
    _evento_sobre_el_tramo(cursor, tramo, "dudoso")
    _, despues = matchear_eventos_tramos(cursor, cfg)

    assert despues["eventos_activos"] == antes["eventos_activos"] + 1
    assert despues["eventos_matcheados"] == antes["eventos_matcheados"] + 1
    assert despues["eventos_matcheados"] <= despues["eventos_activos"]


def test_el_dudoso_no_se_cuenta_ademas_como_frecuencia_historica(cursor, cfg):
    """La tasa base es el COMPLEMENTO exacto de lo que alimenta el motor.

    Un evento no puede aportar por su señal viva y a la vez engrosar la
    frecuencia histórica del tramo: sería la misma evidencia contada dos veces.
    Por eso el filtro de `_leer_tasa_base` no es `<> 'activo'`.

    `dias_minimos` se baja a 0 A PROPÓSITO: este test afirma sobre el FILTRO
    de estados, no sobre el cortocircuito por falta de historia (que tiene su
    propio test abajo). Con el YAML real (7 días) y una base de pocos días la
    lectura devuelve `{}` antes de consultar y no habría nada que comparar.
    """
    cfg = dict(cfg) | {"tasa_base": dict(cfg.get("tasa_base") or {}) | {"dias_minimos": 0}}
    tramo = _tramo_con_geom(cursor)
    antes, _ = _leer_tasa_base(cursor, cfg)

    _evento_sobre_el_tramo(cursor, tramo, "dudoso")
    con_dudoso, _ = _leer_tasa_base(cursor, cfg)
    assert con_dudoso.get(tramo["id"], 0) == antes.get(tramo["id"], 0)

    # Un `vencido` sí es historia: ahí el conteo tiene que moverse.
    _evento_sobre_el_tramo(cursor, tramo, "vencido")
    con_vencido, _ = _leer_tasa_base(cursor, cfg)
    assert con_vencido.get(tramo["id"], 0) == antes.get(tramo["id"], 0) + 1


def test_la_tasa_base_no_consulta_si_la_historia_no_alcanza(cursor, cfg):
    """Cortocircuito por `dias_minimos` ANTES de contar (A-5, 2026-08-19).

    Si la historia no llega a `dias_minimos`, `aporte_tasa_base` devuelve
    `None` para todos los tramos, así que el conteo por tramo es trabajo
    inútil. Y no era gratis: la versión anterior hacía un `ST_DWithin` de
    todos los eventos cerrados contra `red_vial` (24-28 s cada 30 min) y un
    `QueryCanceled` ahí tiró una corrida entera de amenazas. Con un
    `dias_minimos` imposible de alcanzar la lectura tiene que devolver `{}` y
    los días reales, sin tocar `evento_tramo`.
    """
    cfg = dict(cfg) | {"tasa_base": dict(cfg.get("tasa_base") or {}) | {"dias_minimos": 10**6}}
    tramo = _tramo_con_geom(cursor)
    _evento_sobre_el_tramo(cursor, tramo, "vencido")
    por_tramo, dias = _leer_tasa_base(cursor, cfg)
    assert por_tramo == {}
    assert dias >= 0


def test_la_tasa_base_lee_el_match_persistido(cursor, cfg):
    """La historia por tramo sale de `evento_tramo` (074), no de un join espacial.

    Es la misma relación evento<->tramo que usa el motor para los eventos
    vivos: el trigger `tr_events_match_*` la escribe en la MISMA transacción
    que inserta el evento, así que un `vencido` recién insertado sobre la traza
    ya tiene que contar para ese tramo, y un `vencido` SIN geometría no puede
    contar para ninguno (no hay par que leer).
    """
    cfg = dict(cfg) | {"tasa_base": dict(cfg.get("tasa_base") or {}) | {"dias_minimos": 0}}
    tramo = _tramo_con_geom(cursor)
    antes, _ = _leer_tasa_base(cursor, cfg)
    vencido = _evento_sobre_el_tramo(cursor, tramo, "vencido")
    cursor.execute(
        "SELECT count(*) AS n FROM evento_tramo WHERE event_id = %s AND tramo_id = %s",
        (vencido, tramo["id"]),
    )
    assert cursor.fetchone()["n"] == 1, "el trigger de match no escribió el par"
    despues, _ = _leer_tasa_base(cursor, cfg)
    assert despues.get(tramo["id"], 0) == antes.get(tramo["id"], 0) + 1

    # Sin geometría no hay par en `evento_tramo` y por lo tanto no hay historia
    # que atribuir a ningún tramo: el total no se mueve.
    cursor.execute(
        """
        INSERT INTO events (tipo, ruta, estado, resumen, confianza, ocurrido_desde,
                            naturaleza_ventana, primera_vez_visto, ultima_actualizacion)
        VALUES ('corte_total', %s, 'vencido', 'sin geom', 0.4, now() - interval '1 day',
                'observada', now(), now())
        """,
        (tramo["ruta"],),
    )
    sin_geom, _ = _leer_tasa_base(cursor, cfg)
    assert sum(sin_geom.values()) == sum(despues.values())
