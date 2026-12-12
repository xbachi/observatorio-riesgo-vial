"""El vencimiento de un aviso no demuestra que ocurrió un impacto en una ruta."""

from datetime import timedelta

from core.backtest import _leer_impactos
from core.impactos import (
    _leer_hechos_cerrados,
    firmar_impactos_de_hecho,
    registrar_impactos_de_hechos_cerrados,
)
from core.probabilidad import _leer_tasa_base


def test_pronosticos_y_avisos_observados_no_cuentan_como_hechos_viales(cursor):
    cursor.execute("""
        INSERT INTO red_vial(ruta,km_desde,km_hasta,origen,km_oficial,geom)
        VALUES ('RN9002',300,310,'prueba-eventos',true,'SRID=4326;LINESTRING(-62 -33,-62 -33.01)')
        RETURNING id,now() AS ahora
    """)
    fila = cursor.fetchone()
    tramo, ahora = fila["id"], fila["ahora"]

    def evento(tipo, naturaleza, fuente):
        cursor.execute("""
            INSERT INTO events(tipo,estado,naturaleza_ventana,primera_vez_visto,
                               ultima_actualizacion,ruta,km_desde,geom)
            VALUES (%s,'vencido',%s,now()-interval '10 days',now()-interval '9 days',
                    'RN9002',305,'SRID=4326;POINT(-62 -33.005)')
            RETURNING id
        """, (tipo, naturaleza))
        id_evento = cursor.fetchone()["id"]
        cursor.execute("""
            INSERT INTO observations(source_id, event_id, tipo, naturaleza_ventana, descripcion_original)
            SELECT id, %s, %s, %s, 'prueba de aviso' FROM sources WHERE clave=%s
        """, (id_evento, tipo, naturaleza, fuente))
        assert cursor.rowcount == 1
        return id_evento

    agua = evento("agua_sobre_calzada", "observada", "vialidad_nacional")
    avisos = {
        evento("tormenta", "pronosticada", "smn_cap"),
        evento("agua_sobre_calzada", "observada", "smn_cap"),  # clasificador histórico
        evento("nieve_hielo", "observada", "smn_cap"),  # el organismo observa el tiempo
        evento("viento_fuerte", "pronosticada", "smn_alertas"),
        evento("crecida", "pronosticada", "shn"),
        evento("lluvia", "observada", "vialidad_nacional"),
        evento("corte_total", "anunciada", "vialidad_nacional"),
        evento("corte_parcial", "pronosticada", "vialidad_nacional"),
    }
    todos = list(avisos | {agua})
    cerrados = {r["id"] for r in _leer_hechos_cerrados(cursor)}
    assert cerrados.intersection(todos) == {agua}
    por_tramo, _ = _leer_tasa_base(cursor, {}, ahora)
    assert por_tramo[tramo] == 1
    registrar_impactos_de_hechos_cerrados(cursor)
    cursor.execute("SELECT DISTINCT hecho_id FROM impactos WHERE hecho_id=ANY(%s)", (todos,))
    assert cursor.fetchall() == [{"hecho_id": agua}]

    # Reproducir filas automáticas históricas. Ninguna debe alimentar la cola,
    # la calibración ni el backtest. Nunca se borra una verificación de campo.
    uno, otro = sorted(avisos)[:2]
    cursor.execute("""
        INSERT INTO impactos(hecho_id,tramo_id,desde,hasta,consecuencia,origen,fenomeno)
        SELECT id,%s,now()-interval '4 days',now()-interval '3 days','restriccion','automatico','lluvia'
          FROM events WHERE id=ANY(%s)
    """, (tramo, list(avisos)))
    assert not firmar_impactos_de_hecho(cursor, uno, "sin_impacto", "prueba")
    cursor.execute("SELECT hecho_id FROM tramos_a_verificar WHERE hecho_id=ANY(%s)", (todos,))
    assert {r["hecho_id"] for r in cursor.fetchall()} == {agua}
    cursor.execute("""
        UPDATE impactos SET origen='corroborado',verificado_por='test',verificado_en=now()
         WHERE hecho_id=%s AND tramo_id=%s
    """, (otro, tramo))
    retro = _leer_impactos(cursor, ahora - timedelta(days=11), ahora)
    assert {r["hecho_id"] for r in retro if r["hecho_id"] in todos} == {agua, otro}
    cursor.execute("SELECT count(*) AS n FROM impactos WHERE hecho_id=ANY(%s)", (list(avisos),))
    assert cursor.fetchone()["n"] == len(avisos)


def test_hora_posterior_a_la_lectura_no_aumenta_la_anticipacion(cursor):
    cursor.execute("""
        INSERT INTO events(tipo,naturaleza_ventana)
        VALUES ('tormenta','pronosticada') RETURNING id
    """)
    evento = cursor.fetchone()["id"]

    def aviso(hora_declarada, recibido):
        cursor.execute("""
            INSERT INTO observations(source_id,event_id,tipo,naturaleza_ventana,descripcion_original,
                                     publicado_en, creado_en, ocurrido_desde)
            SELECT id,%s,'tormenta','pronosticada','prueba de horas',
                   now()+make_interval(hours=>%s), now()+make_interval(hours=>%s), now()+interval '6h'
              FROM sources WHERE clave='smn_cap' RETURNING id
        """, (evento, hora_declarada, recibido))
        return cursor.fetchone()["id"]

    aviso(1, -3)
    consulta = "SELECT observacion_id, horas FROM primera_ventana_informada WHERE id=%s"
    cursor.execute(consulta, (evento,))
    assert cursor.fetchone() is None
    valida = aviso(-2, -1)
    cursor.execute(consulta, (evento,))
    assert cursor.fetchone() == {"observacion_id": valida, "horas": 7}
