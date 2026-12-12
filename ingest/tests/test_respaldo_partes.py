"""Una fuente que alguna vez aportó al evento no certifica una edición posterior."""
from datetime import datetime, timedelta, timezone

import pytest

from core import probabilidad as motor
from core.partes import leer_partes_cierre, registrar_recepcion, rutas_compatibles
from core.dedup import _evento_por_clave_estable, eliminar_eventos_huerfanos


@pytest.mark.parametrize(("a", "b", "compatible"), [
    ("RP9", "RN9", False), ("RPS2", "RP2", False), ("RN1", "RN1A", False),
    ("RN9", "Ruta Nacional 9", True), ("AU158", "RN158", True), ("AU158", "RP158", False),
])
def test_identidad_de_via(a, b, compatible):
    assert rutas_compatibles(a, b) is compatible
    assert rutas_compatibles(b, a) is compatible


def crear(cur, ruta="RN77", provincia="Santa Fe"):
    cur.execute("""
        INSERT INTO red_vial (ruta,km_desde,km_hasta,provincia,origen,geom,km_oficial)
        VALUES (%s, 735,745,%s,'prueba de partes',
                'SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)',true) RETURNING id
    """, (ruta, provincia))
    tramo = cur.fetchone()["id"]
    cur.execute("""
        INSERT INTO events (tipo,ruta,km_desde,km_hasta,estado,geom)
        VALUES ('corte_total',%s,740,740,'activo','SRID=4326;POINT(-60.71 -32.92)') RETURNING id
    """, (ruta,))
    evento = cur.fetchone()["id"]
    return evento, tramo


def publicar(cur, evento, tipo="corte_total", fuente="rutas_ra", provincia="Santa Fe",
             hace=0, ruta="RN77", raw=None, fin=None):
    cur.execute("""
        INSERT INTO observations(source_id,event_id,tipo,ruta,km_desde,km_hasta,provincia,
                   descripcion_original,geom,id_externo,creado_en,raw_document_id,ocurrido_hasta)
        SELECT id,%s,%s,%s,740,740,%s,'Parte de prueba','SRID=4326;POINT(-60.71 -32.92)',
               'parte-control',now()-make_interval(hours=>%s),%s,%s
          FROM sources WHERE clave=%s RETURNING id
    """, (evento,tipo,ruta,provincia,hace,raw,fin,fuente))
    return cur.fetchone()["id"]


def partes(cur, evento, tramo):
    return leer_partes_cierre(cur, motor.reglas_por_defecto(), datetime.now(timezone.utc)).get(
        (evento, tramo), [])


def test_selecciona_el_parte_que_lo_afirma_y_no_la_ultima_observacion(cursor):
    e,t = crear(cursor)
    original = publicar(cursor, e)
    publicar(cursor, e, fuente="manual")
    assert [p["id"] for p in partes(cursor, e, t)] == [original]
    publicar(cursor, e, tipo="corte_parcial")
    assert partes(cursor, e, t) == []


def test_caducidad_y_provincia_del_respaldo(cursor):
    e,t = crear(cursor, ruta="RP77")
    publicar(cursor, e, ruta="RP77", hace=100)
    assert not partes(cursor, e, t)
    publicar(cursor, e, ruta="RP77", provincia="Córdoba")
    assert not partes(cursor, e, t)
    publicar(cursor, e, ruta="RP77")
    assert partes(cursor, e, t)


def test_el_fin_del_parte_prevalece_sobre_evento_abierto(cursor):
    e,t = crear(cursor)
    ahora = datetime.now(timezone.utc)
    publicar(cursor, e, fin=ahora - timedelta(minutes=10))
    assert motor.respaldo_en_ventana(partes(cursor, e, t), {}, ahora, ahora + timedelta(hours=1)) is None


def test_una_recepcion_antigua_abre_una_revision_sin_rejuvenecer_el_ultimo_parte(cursor):
    e,t = crear(cursor)
    cursor.execute("""INSERT INTO raw_documents (source_id,contenido_hash,contenido_texto)
                      SELECT id,'parte_version_a','parcial' FROM sources WHERE clave='rutas_ra'
                      RETURNING id""")
    raw = cursor.fetchone()["id"]
    publicar(cursor,e,tipo="corte_parcial",hace=12,raw=raw)
    assert registrar_recepcion(cursor,raw,None,True) == []
    publicar(cursor,e,hace=10)
    for _ in range(2):
        assert registrar_recepcion(cursor,raw,None,True) == [e]
    cursor.execute("SELECT motivo FROM revision_partes WHERE event_id=%s AND resuelta_en IS NULL", (e,))
    assert cursor.fetchall() == [{"motivo": "reaparicion"}]
    evento = motor._leer_eventos_activos(cursor)[e]
    assert motor.abstencion_cierre(evento, motor.reglas_por_defecto()) == "revision_pendiente"


def test_reingreso_de_un_caso_combinado_va_al_destino(cursor):
    cursor.execute("""INSERT INTO events(tipo,clave_estable,estado)
        VALUES ('corte_parcial','prueba:origen','desmentido'),
               ('corte_parcial','prueba:destino','activo') RETURNING id""")
    origen,destino = [f["id"] for f in cursor.fetchall()]
    cursor.execute("INSERT INTO eventos_unificados VALUES (%s,%s)", (origen,destino))
    assert eliminar_eventos_huerfanos(cursor,[origen]) == 0
    assert _evento_por_clave_estable(cursor, "prueba:origen")["id"] == destino


@pytest.mark.parametrize("tipo", ["corte_total", "agua_sobre_calzada", "corte_parcial"])
def test_respaldo_solo_por_progresiva_en_limite_exacto(cursor, tipo):
    e,t = crear(cursor)
    o = publicar(cursor, e, tipo=tipo)
    cursor.execute("""INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,origen,geom,km_oficial)
                  SELECT ruta,745,755,provincia,origen,geom,true FROM red_vial WHERE id=%s
                  RETURNING id""", (t,))
    siguiente = cursor.fetchone()["id"]
    cursor.execute("UPDATE events SET tipo=%s,km_desde=745,km_hasta=NULL WHERE id=%s", (tipo,e))
    cursor.execute("UPDATE observations SET km_desde=745,km_hasta=NULL WHERE id=%s", (o,))
    for sin_geom in [False, True]:
        if sin_geom:
            cursor.execute("UPDATE events SET geom=NULL WHERE id=%s", (e,))
            cursor.execute("UPDATE observations SET geom=NULL WHERE id=%s", (o,))
        assert not partes(cursor, e, t)
        assert [p["id"] for p in partes(cursor, e, siguiente)] == [o]
        indice, _ = motor.matchear_eventos_tramos(cursor, motor.reglas_por_defecto())
        assert not any(eid == e for eid, _ in indice.get(t, []))
        assert any(eid == e for eid, _ in indice[siguiente])
    cursor.execute("UPDATE observations SET km_desde=744 WHERE id=%s", (o,))
    assert not partes(cursor, e, siguiente)


def test_puente_con_km_solo_modula_su_tramo(cursor):
    e,t = crear(cursor)
    _,vecino = crear(cursor, ruta="RN78")
    cursor.execute("""INSERT INTO puentes_limitados(ruta,ruta_codigo,km,nombre,geom)
                SELECT ruta,'77',740,'Prueba',geom FROM events WHERE id=%s RETURNING id""", (e,))
    p = cursor.fetchone()["id"]
    def tramos():
        return motor._leer_tramos_con_puente(cursor, {}) & {t,vecino}
    assert tramos() == {t}
    cursor.execute("UPDATE puentes_limitados SET km=745 WHERE id=%s", (p,))
    assert tramos() == set()
    cursor.execute("UPDATE puentes_limitados SET km=NULL WHERE id=%s", (p,))
    assert tramos() == {t}


def test_el_pronostico_no_afirma_un_cierre_y_un_anuncio_programado_si(cursor):
    e,t = crear(cursor)
    o = publicar(cursor, e)
    ahora = datetime.now(timezone.utc)
    for naturaleza in ("pronosticada", "anunciada"):
        cursor.execute("UPDATE observations SET naturaleza_ventana=%s WHERE id=%s", (naturaleza,o))
        p = motor.respaldo_en_ventana(partes(cursor, e, t), {}, ahora, ahora + timedelta(hours=6))
        assert bool(p) == (naturaleza == "anunciada")


def test_autoridad_fronteriza_no_confirma_agua_en_la_ruta(cursor):
    e,t = crear(cursor)
    cursor.execute("UPDATE events SET tipo='agua_sobre_calzada' WHERE id=%s", (e,))
    publicar(cursor, e, tipo="agua_sobre_calzada", fuente="pasos_gna")
    assert not partes(cursor, e, t)
