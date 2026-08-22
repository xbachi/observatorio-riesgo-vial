"""El contrato de honestidad del estudio caso-control.

No se prueba el SQL (necesita la base real y entra en carrera con el scheduler):
se prueba lo que decide si un número sale publicado o bloqueado, que es donde un
estudio retrospectivo miente sin que se note.
"""

from __future__ import annotations

from core.patrones import CASOS_MINIMOS, MOTIVOS, Resultado


def _res(**kw) -> Resultado:
    base = dict(fenomeno="crecida", casos=416, con_estacion=310, con_lectura=120,
                estaciones=26, sobre={"p50": 98, "p90": 79, "p95": 72, "p99": 35})
    base.update(kw)
    return Resultado(**base)


def test_el_enriquecimiento_es_contra_la_tasa_base_del_percentil():
    """Un percentil tiene tasa base conocida POR DEFINICIÓN: el 5 % de los días
    de cualquier estación está sobre su propio p95. Ese es todo el control."""
    r = _res()
    assert round(r.enriquecimiento("p95"), 1) == 12.0   # 60,0 % observado / 5 %
    assert round(r.enriquecimiento("p99"), 1) == 29.2   # 29,2 % / 1 %
    assert round(r.enriquecimiento("p50"), 1) == 1.6    # 81,7 % / 50 %


def test_sin_casos_no_hay_nada_que_decir():
    assert _res(casos=0).motivos == ["sin_casos"]


def test_sin_instrumento_no_es_que_no_haya_pasado():
    """La distinción que el vocabulario tiene que preservar: no medimos ≠ no pasó."""
    r = _res(casos=416, con_estacion=0, con_lectura=0)
    assert r.motivos == ["sin_instrumento"]
    assert "NO significa que no haya pasado" in MOTIVOS["sin_instrumento"]


def test_estacion_cerca_pero_sin_dato_ese_dia_es_otro_motivo():
    """Es un hueco distinto —de cobertura temporal, no espacial— y se arregla en
    otro lado, así que no puede caer en la misma bolsa."""
    assert _res(con_estacion=310, con_lectura=0).motivos == ["sin_lectura_en_la_fecha"]


def test_pocos_casos_bloquea():
    assert "muestra_insuficiente" in _res(con_lectura=CASOS_MINIMOS - 1).motivos


def test_muchos_casos_sobre_pocas_estaciones_tambien_bloquea():
    """El bloqueo que casi nadie pone y es el que más importa acá.

    500 casos sobre 3 estaciones no son 500 observaciones independientes: son
    tres ríos repetidos, y leer esa tasa como si fueran 500 exagera la confianza
    por dos órdenes de magnitud.
    """
    assert "concentrado_en_pocas_estaciones" in _res(con_lectura=500, estaciones=3).motivos
    # El caso real medido el 2026-08-22 (120 casos / 26 estaciones) SÍ pasa.
    assert _res().motivos == []


def test_todo_motivo_emitido_tiene_glosa():
    """Un motivo sin explicación se copia a una planilla y se vuelve un guion."""
    for caso in (_res(casos=0), _res(con_estacion=0, con_lectura=0),
                 _res(con_lectura=0), _res(con_lectura=5),
                 _res(con_lectura=500, estaciones=3)):
        for m in caso.motivos:
            assert m in MOTIVOS and MOTIVOS[m]
