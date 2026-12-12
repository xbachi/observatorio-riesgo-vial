"""Un antecedente requiere el tramo del hecho. La proximidad sirve de contexto."""
from datetime import datetime, timedelta, timezone

import pytest

from core import backtest, impactos, probabilidad


def tramo(cur, ruta="RN9901", km=330, provincia="Santa Fe", oficial=True):
    cur.execute("""INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,km_oficial,origen,geom)
                VALUES (%s,%s,%s,%s,%s,'prueba de vías','SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)')
                RETURNING id""", (ruta,km,km+10,provincia,oficial))
    return cur.fetchone()["id"]


def hecho(cur, ruta="RN9901", inicio=340, fin=None, provincia="Santa Fe"):
    cur.execute("""INSERT INTO events(tipo,ruta,km_desde,km_hasta,provincia,estado,naturaleza_ventana,
                  primera_vez_visto,ultima_actualizacion,geom)
        VALUES ('corte_total',%s,%s,%s,%s,'vencido','observada',now()-interval '10 days',
                now()-interval '9 days','SRID=4326;POINT(-60.71 -32.92)') RETURNING id""",
                (ruta,inicio,fin,provincia))
    return cur.fetchone()["id"]


def agregar(cur, evento, t, hora=-20):
    cur.execute("""INSERT INTO impactos(hecho_id,tramo_id,desde,hasta,origen,fenomeno,consecuencia)
                VALUES (%s,%s,now()+make_interval(hours=>%s),now()+interval '1 day',
                        'automatico','lluvia','corte_total')""", (evento,t,hora))


def pendientes(cur, e):
    cur.execute("SELECT tramo_id FROM tramos_a_verificar WHERE hecho_id=%s", (e,))
    return {f["tramo_id"] for f in cur.fetchall()}


def test_limite_de_tramo_con_y_sin_coordenadas(cursor):
    t = tramo(cursor, km=340)
    ajenos = {tramo(cursor),tramo(cursor, "RP9901",340),tramo(cursor,"RN9901A",340)}
    e = hecho(cursor)
    for _ in range(2):
        assert impactos._tramos_de_hechos(cursor,[e]) == {e:[t]}
        por_tramo, _ = probabilidad._leer_tasa_base(cursor,{})
        assert por_tramo[t] == 1 and not ajenos.intersection(por_tramo)
        cursor.execute("UPDATE events SET geom=NULL WHERE id=%s", (e,))


def test_una_ruta_provincial_homonima_no_suma_una_consecuencia(cursor):
    t = tramo(cursor,"RP9903",330,"Córdoba",False)
    tramo(cursor,"RP9903",340,"Santa Fe",False)
    e = hecho(cursor,"RP9903",335,provincia="Cordoba")
    assert impactos._tramos_de_hechos(cursor,[e]) == {e:[t]}
    cursor.execute("UPDATE events SET geom=NULL WHERE id=%s", (e,))
    assert impactos._tramos_de_hechos(cursor,[e]) == {}


def test_el_incremental_repara_una_atribucion_sin_borrar_su_historia(cursor):
    t = tramo(cursor,km=340)
    otro = tramo(cursor)
    e = hecho(cursor)
    agregar(cursor,e,otro)
    assert pendientes(cursor,e) == set()
    assert not impactos.firmar_impactos_de_hecho(cursor,e,"precaucion","A")
    impactos.registrar_impactos_de_hechos_cerrados(cursor)
    assert pendientes(cursor,e) == {t}
    assert e not in {h["id"] for h in impactos._leer_hechos_cerrados(cursor)}
    ahora = datetime.now(timezone.utc)
    retro = backtest._leer_impactos(cursor,ahora-timedelta(days=12),ahora)
    assert {r["tramo_id"] for r in retro if r["hecho_id"] == e} == {t}
    cursor.execute("SELECT tramo_id FROM impactos WHERE hecho_id=%s", (e,))
    assert {r["tramo_id"] for r in cursor.fetchall()} == {t,otro}
    assert impactos.firmar_impactos_de_hecho(cursor,e,"precaucion","A")
    cursor.execute("UPDATE events SET km_desde=332 WHERE id=%s", (e,))
    assert pendientes(cursor,e) == {otro}
    cursor.execute("SELECT tramo_id FROM impactos_evaluables WHERE hecho_id=%s", (e,))
    assert {r["tramo_id"] for r in cursor.fetchall()} == {t,otro}


def test_firma_acotada_con_dos_tramos_y_dos_sentidos_de_progresiva(cursor):
    t,otro,futuro = (tramo(cursor,km=km) for km in (330,340,350))
    e = hecho(cursor,"AU9901",352,335)
    assert set(impactos._tramos_de_hechos(cursor,[e])[e]) == {t,otro,futuro}
    agregar(cursor,e,t)
    agregar(cursor,e,otro)
    agregar(cursor,e,futuro,hora=2)
    assert pendientes(cursor,e) == {t,otro}
    with pytest.raises(ValueError,match="tramo"):
        impactos.firmar_impactos_de_hecho(cursor,e,"precaucion","A")
    for intento, cantidad in [(t,1),(t,0),(futuro,0)]:
        assert impactos.firmar_impactos_de_hecho(
            cursor,e,"precaucion","A",tramo_id=intento) == cantidad
    assert pendientes(cursor,e) == {otro}
