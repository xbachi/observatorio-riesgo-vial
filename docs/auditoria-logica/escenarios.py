"""Pruebas de aceptación de la revisión. Ejecución explícita en una base desechable.

Ver README.md. Las aserciones describen el comportamiento deseado. No se envían
avisos ni se descargan datos. Cada escenario revierte sus propias filas.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core import alertas, backtest, dedup, probabilidad as motor
from core.consulta_ruta import consultar_ruta
from core.db import obtener_conexion
from core.decision import decidir

HORA = timedelta(hours=1)
REGLAS = motor.reglas_por_defecto()


@pytest.fixture
def cur():
    con = obtener_conexion()
    try:
        if con.info.dbname != "observatorio_auditoria" or con.info.host not in ("127.0.0.1", "localhost", "::1"):
            pytest.fail("Estos casos requieren la base desechable observatorio_auditoria")
        with con.cursor() as c:
            c.execute("SELECT EXISTS (SELECT FROM red_vial) OR EXISTS (SELECT FROM events) AS datos")
            if c.fetchone()["datos"]:
                pytest.fail("Se necesita una base recién migrada sin eventos ni red vial")
            yield c
    finally:
        con.rollback()
        con.close()


def tramo(cur, km=330, ruta="RN9", provincia="Santa Fe",
          geom="LINESTRING(-60.66 -32.93,-60.76 -32.91)"):
    cur.execute(
        """INSERT INTO red_vial (ruta, km_desde, km_hasta, provincia, origen, geom)
           VALUES (%s, %s, %s, %s, %s, ST_GeogFromText(%s))
           RETURNING id""",
        (ruta, km, km + 10, provincia, "prueba_" + provincia, geom),
    )
    return cur.fetchone()["id"]


def calcular(cur, ahora, ventanas=None):
    # La única sustitución es el commit final. PostgreSQL ejecuta consultas y triggers.
    con = SimpleNamespace(cursor=cur.connection.cursor, commit=lambda: None)
    return motor.calcular_amenazas(con, ventanas=ventanas, ahora=ahora)


def viaje(cur, horas_al_cierre):
    t = tramo(cur)
    inicio = datetime.now(timezone.utc) + horas_al_cierre * HORA
    cur.execute(
        """INSERT INTO events (tipo, ruta, km_desde, km_hasta, estado, naturaleza_ventana,
                               ocurrido_desde, ocurrido_hasta, vigencia_desde, vigencia_hasta,
                               confianza, geom)
           VALUES ('corte_total', 'RN9', 335, 335, 'activo', 'anunciada', %s, %s, %s, %s,
                   .95, 'SRID=4326;POINT(-60.71 -32.92)') RETURNING id""",
        (inicio, inicio + HORA, inicio, inicio + HORA),
    )
    evento = cur.fetchone()["id"]
    cur.execute(
        """INSERT INTO observations (source_id, event_id, tipo, ruta, descripcion_original,
                                     geom, ocurrido_desde, ocurrido_hasta, naturaleza_ventana)
           SELECT s.id, e.id, e.tipo, e.ruta, 'Cierre simulado RN9', e.geom,
                  e.ocurrido_desde, e.ocurrido_hasta, e.naturaleza_ventana
             FROM events e CROSS JOIN sources s WHERE e.id=%s AND s.clave='vialidad_nacional'""",
        (evento,),
    )
    ahora = datetime.now(timezone.utc)
    calcular(cur, ahora)
    consulta = consultar_ruta(cur, [t], ahora + HORA / 6, ahora + HORA)
    return consulta, decidir(consulta, ahora=ahora), evento


@pytest.mark.parametrize("horas", [2, 48])
def test_cierre_posterior_a_llegada(cur, horas):
    consulta, decision, _ = viaje(cur, horas)
    assert consulta["eventos"][0]["tal_como_se_veia"]["ocurrido_desde"] > consulta["hasta"]
    assert decision.estado != "bloqueado", [(a["ventana_horas"], a["estado"]) for a in consulta["amenazas"]]


def test_control_cierre_durante_el_viaje(cur):
    _, decision, _ = viaje(cur, 0.5)
    assert decision.estado == "bloqueado"


def test_cierre_no_salta_de_nacional_a_provincial(cur):
    rp = tramo(cur, ruta="RP9", geom="LINESTRING(-60.71 -32.95,-60.71 -32.89)")
    viaje(cur, 0.5)
    cur.execute(
        """SELECT a.id FROM amenaza_vigente v JOIN amenazas a ON a.id=v.amenaza_id
           WHERE v.tramo_id=%s AND a.forzada_por_cierre""", (rp,)
    )
    assert not cur.fetchall()


def test_una_razon_por_cierre(cur):
    _, decision, _ = viaje(cur, 0.5)
    assert len(decision.razones) == 1


def test_trazabilidad_y_vigencia(cur):
    consulta, decision, evento = viaje(cur, 0.5)
    r = decision.razones[0]
    assert (r.event_id, r.ruta, r.km_desde, r.km_hasta, r.desde is not None,
            r.hasta is not None, decision.vigente_hasta <= consulta["hasta"]) == (
                evento, "RN9", 330, 340, True, True, True
            )


def aviso(cur, t, ahora, cierre=False, evidencias=()):
    cur.execute(
        """INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                                 estado, probabilidad, forzada_por_cierre, version_reglas)
           VALUES (%s,24,%s,%s,%s,%s,%s,%s,'prueba') RETURNING id""",
        (t, ahora, ahora, ahora + 24 * HORA, "CRITICAL" if cierre else "WATCH",
         1 if cierre else 0.5, cierre),
    )
    a = cur.fetchone()["id"]
    if cierre:
        evidencias = [("cierre_confirmado", None, None, 1)]
    for senal, fenomeno, rol, aporte in evidencias:
        cur.execute(
            """INSERT INTO amenaza_evidencia (amenaza_id, senal, fenomeno, rol, aporte)
               VALUES (%s, %s, %s, %s, %s)""", (a, senal, fenomeno, rol, aporte)
        )
    return a


def emitir(cur, ahora):
    return alertas.evaluar(cur, ahora=ahora, enviar=False)


@pytest.mark.parametrize("horas", [1, 7])
def test_dos_cortes_alejados_de_la_misma_ruta(cur, horas):
    ahora = datetime.now(timezone.utc)
    aviso(cur, tramo(cur, 100), ahora, cierre=True)
    assert emitir(cur, ahora)["emitidas"] == 1
    otro = tramo(cur, 600, provincia="Córdoba", geom="LINESTRING(-64.1 -31.4,-64.2 -31.4)")
    aviso(cur, otro, ahora + horas * HORA, cierre=True)
    segunda = emitir(cur, ahora + horas * HORA)
    assert segunda["emitidas"] == 1, segunda["suprimidas"]


def test_dos_rutas_provinciales_homonimas(cur):
    ahora = datetime.now(timezone.utc)
    aviso(cur, tramo(cur, 0, "RP2", "Santa Fe"), ahora, cierre=True)
    otro = tramo(cur, 0, "RP2", "Córdoba", "LINESTRING(-64.1 -31.4,-64.2 -31.4)")
    aviso(cur, otro, ahora, cierre=True)
    assert emitir(cur, ahora)["emitidas"] == 2


PRONOSTICO = ("clima_lluvia", "lluvia", "pronostico", 0.45)
CONFIRMACION = ("evento_agua_sobre_calzada", "lluvia", "reporte", 0.25)


@pytest.mark.parametrize("extra,esperadas", [
    (None, 0),
    (CONFIRMACION, 1),
    (("pna_umbral", "crecida", "observacion", 0.1), 0),
    (("rio_relativo", "crecida", "observacion", 0.1), 0),
])
def test_corroboracion_del_mismo_fenomeno(cur, extra, esperadas):
    ahora = datetime.now(timezone.utc)
    evidencias = [PRONOSTICO] + ([extra] if extra else [])
    aviso(cur, tramo(cur), ahora, evidencias=evidencias)
    assert emitir(cur, ahora)["emitidas"] == esperadas


def test_watch_que_recibe_confirmacion_mas_tarde(cur):
    ahora = datetime.now(timezone.utc)
    t = tramo(cur)
    aviso(cur, t, ahora, evidencias=[PRONOSTICO])
    assert emitir(cur, ahora)["suprimidas"]["sin_corroborar"] == 1
    aviso(cur, t, ahora + HORA, evidencias=[PRONOSTICO, CONFIRMACION])
    assert emitir(cur, ahora + HORA)["emitidas"] == 1


def test_respuesta_sin_hora_del_hecho_no_demuestra_anticipo(cur):
    ahora = datetime.now(timezone.utc)
    aviso(cur, tramo(cur), ahora, cierre=True)
    assert emitir(cur, ahora)["emitidas"] == 1
    cur.execute("SELECT id FROM alertas")
    alertas.responder(cur, cur.fetchone()["id"], "demora", "prueba",
                      que_paso="corte_total", ahora=ahora + HORA)
    resultado = backtest.correr(cur, desde=ahora - HORA, hasta=ahora + 48 * HORA)
    assert resultado["prediccion"]["anticipados"] == 0


def test_ultima_lectura_de_visibilidad(cur):
    ahora = datetime.now(timezone.utc)
    t = tramo(cur)
    for horas, metros in [(2, 300), (1, 10000)]:
        cur.execute(
            """INSERT INTO weather_samples (fuente, estacion, lat, lon, medido_en, emitido_en,
                                            visibilidad_m)
               VALUES ('smn-tiepre','PRUEBA',-32.92,-60.71,%s,%s,%s)""",
            (ahora - horas * HORA, ahora, metros),
        )
    lecturas = motor._leer_visibilidad_por_tramo(cur, REGLAS, ahora)
    assert t not in lecturas, lecturas[t]


def test_prefectura_como_unica_senal(cur):
    t = tramo(cur)
    cur.execute(
        """INSERT INTO puertos_pna (id_externo, estacion, geom, alerta, evacuacion)
           VALUES ('PRUEBA','PRUEBA','SRID=4326;POINT(-60.71 -32.92)',4,4.5)"""
    )
    cur.execute(
        """INSERT INTO alturas_pna (id_externo, estacion, registro, medido_en, emitido_en)
           VALUES ('PRUEBA','PRUEBA',4.6,now() - interval '1 hour',now())"""
    )
    ahora = datetime.now(timezone.utc)
    lectura = motor._leer_niveles_pna_sobre_umbral(cur, REGLAS)[t]
    directa = motor.evaluar_tramo(t, [], None, None, (0, 0), False, 24, ahora,
                                  REGLAS, nivel_pna=lectura)
    assert directa.estado == "WATCH"
    res = calcular(cur, ahora, [24])
    assert res["ventanas"][24]["distribucion"]["WATCH"] == 1, (
        directa.probabilidad, res["tramos_sobre_alerta_pna"], res["ventanas"][24]["tramos_evaluados"]
    )


def test_desmentido_no_aumenta_frecuencia_historica(cur):
    t = tramo(cur)
    cur.execute(
        """INSERT INTO events (tipo, estado, veredicto_humano, primera_vez_visto, geom)
           VALUES ('corte_total','desmentido','incorrecto',now()-interval '10 days',
                   'SRID=4326;POINT(-60.71 -32.92)')"""
    )
    frecuencias, dias = motor._leer_tasa_base(cur, REGLAS)
    aporte = motor.aporte_tasa_base(frecuencias.get(t, 0), dias, 24, REGLAS)
    assert aporte is None, aporte


def test_cobertura_retrospectiva_sin_conocimiento_posterior(cur):
    ahora = datetime.now(timezone.utc)
    t = tramo(cur)
    instante = ahora - HORA
    antes = consultar_ruta(cur, [t], ahora, ahora + HORA, instante_conocimiento=instante)
    cur.execute(
        """INSERT INTO amenazas (tramo_id, ventana_horas, desde, hasta, estado, probabilidad,
                                 senales, version_reglas)
           VALUES (%s,24,now(),now()+interval '24 hours','WATCH',.5,
                   '{"lluvia":{"senales":["clima_lluvia"]}}','prueba')""", (t,)
    )
    despues = consultar_ruta(cur, [t], ahora, ahora + HORA, instante_conocimiento=instante)
    assert antes["procedencia"]["cobertura_red"] == despues["procedencia"]["cobertura_red"]


@pytest.mark.parametrize("inicio,fin,esperado", [(-4, -3, None), (0, 1, None), (0, 24, 0)])
def test_negativo_de_calibracion(inicio, fin, esperado):
    ahora = datetime.now(timezone.utc)
    amenaza = {"desde": ahora, "hasta": ahora + 24 * HORA}
    negativo = {"desde": ahora + inicio * HORA, "hasta": ahora + fin * HORA}
    assert backtest.desenlace_de_amenaza(
        amenaza, [], [negativo], backtest.GRACIA_HORAS * HORA
    ) == esperado


def test_dos_autoridades_en_conflicto_requieren_revision(cur):
    t = tramo(cur)
    for fuente, tipo in (("rutas_ra", "corte_total"), ("vialidad_nacional", "corte_parcial")):
        cur.execute(
            """INSERT INTO events (tipo,ruta,km_desde,km_hasta,estado,geom)
               VALUES (%s,'RN9',335,335,'activo','SRID=4326;POINT(-60.71 -32.92)') RETURNING id""",
            (tipo,),
        )
        evento = cur.fetchone()["id"]
        cur.execute(
            """INSERT INTO observations(source_id,event_id,tipo,ruta,km_desde,km_hasta,
                                        descripcion_original,geom)
               SELECT id,%s,%s,'RN9',335,335,'Parte de prueba','SRID=4326;POINT(-60.71 -32.92)'
                 FROM sources WHERE clave=%s""",
            (evento, tipo, fuente),
        )
    dedup.recalcular_evento(cur, evento)
    cur.execute("SELECT id,contradicciones FROM events")
    assert all(f["contradicciones"] for f in cur.fetchall())
    calcular(cur, datetime.now(timezone.utc), [24])
    cur.execute(
        """SELECT a.forzada_por_cierre,a.estado FROM amenaza_vigente v
           JOIN amenazas a ON a.id=v.amenaza_id WHERE v.tramo_id=%s""", (t,)
    )
    fila = cur.fetchone()
    # La discrepancia justifica priorizar el caso, pero no certificarlo como hecho.
    assert not fila["forzada_por_cierre"], fila


def test_pna_no_usa_medicion_del_futuro(cur):
    t = tramo(cur)
    cur.execute(
        """INSERT INTO puertos_pna (id_externo,estacion,geom,alerta,evacuacion)
           VALUES ('PRUEBA','PRUEBA','SRID=4326;POINT(-60.71 -32.92)',4,4.5)"""
    )
    cur.execute(
        """INSERT INTO alturas_pna (id_externo,estacion,registro,medido_en,emitido_en)
           VALUES ('PRUEBA','PRUEBA',2,now()-interval '1 hour',now()),
                  ('PRUEBA','PRUEBA',5,now()+interval '1 hour',now())"""
    )
    niveles = motor._leer_niveles_pna_sobre_umbral(cur, REGLAS)
    assert t not in niveles, niveles[t]


@pytest.mark.parametrize("valor,esperado", [(0, 0), (None, None), (120, 120)])
def test_lluvia_ausente_distinta_de_cero(cur, valor, esperado):
    t = tramo(cur)
    ahora = datetime.now(timezone.utc)
    cur.execute(
        """INSERT INTO celdas_clima(i,j,paso,lat,lon,geom)
           VALUES(1,1,.35,-32.92,-60.71,'SRID=4326;POINT(-60.71 -32.92)') RETURNING id"""
    )
    celda = cur.fetchone()["id"]
    cur.execute("INSERT INTO tramo_celda_clima(tramo_id,celda_id,metros) VALUES (%s,%s,0)", (t, celda))
    cur.execute(
        """INSERT INTO weather_samples (celda_id,lat,lon,medido_en,emitido_en,precipitacion_mm,
                                        temperatura_c)
           VALUES (%s,-32.92,-60.71,%s,%s,%s,15)""", (celda, ahora + HORA, ahora, valor)
    )
    lectura = motor._leer_clima_por_tramo(cur, REGLAS, ahora, ahora + 24 * HORA)[t]
    assert lectura["mm_12h"] == esperado


def test_una_emision_posterior_no_cambia_el_pronostico_pasado(cur):
    t = tramo(cur)
    ahora = datetime.now(timezone.utc)
    cur.execute(
        """INSERT INTO celdas_clima(i,j,paso,lat,lon,geom)
           VALUES(1,1,.35,-32.92,-60.71,'SRID=4326;POINT(-60.71 -32.92)') RETURNING id"""
    )
    celda = cur.fetchone()["id"]
    cur.execute("INSERT INTO tramo_celda_clima(tramo_id,celda_id,metros) VALUES (%s,%s,0)", (t, celda))
    for emitida, lluvia in [(ahora - HORA, 0), (ahora + HORA, 120)]:
        cur.execute(
            """INSERT INTO weather_samples (celda_id,lat,lon,medido_en,emitido_en,precipitacion_mm,
                                            capturado_en)
               VALUES (%s,-32.92,-60.71,%s,%s,%s,%s)""",
            (celda, ahora + 2 * HORA, emitida, lluvia, emitida),
        )
    lectura = motor._leer_clima_por_tramo(cur, REGLAS, ahora, ahora + 24 * HORA)[t]
    assert lectura["mm_12h"] == 0


def test_prefectura_declara_fuente_para_la_cobertura():
    aporte = motor.aporte_pna_umbral({"sobre_alerta_m": .6, "rango_m": .5}, REGLAS)
    assert aporte is not None
    assert motor.fuentes_de_aporte(aporte) & {"pna", "pna_web"}


def test_control_clima_declara_fuente_para_la_cobertura():
    aporte = motor.Aporte("clima_lluvia", .3, {})
    assert motor.fuentes_de_aporte(aporte) == {"clima"}


@pytest.mark.parametrize("minutos", [-1, 0, 5, 1440])
def test_anticipacion_requiere_inicio_estrictamente_dentro_del_pronostico(cur, minutos):
    instante = datetime.now(timezone.utc)
    t = tramo(cur)
    aviso(cur, t, instante, evidencias=[PRONOSTICO, CONFIRMACION])
    assert emitir(cur, instante)["emitidas"] == 1
    cur.execute("SELECT id FROM alertas")
    alerta = cur.fetchone()["id"]
    inicio = instante + timedelta(minutes=minutos)
    alertas.responder(cur, alerta, "demora", "turno de prueba", que_paso="corte_total",
                      observado_desde=inicio, inicio_confirmado=True, evidencia="Verificación sintética",
                      ahora=instante + 25 * HORA)
    resultado = backtest.correr(cur, desde=instante - HORA, hasta=instante + 26 * HORA)
    assert resultado["version_metricas"] == 2
    assert resultado["prediccion"]["total"] == 1
    assert resultado["prediccion"]["anticipados"] == int(minutos == 5)
    assert resultado["acierto"]["aciertos"] == int(minutos == 5)
    assert resultado["brier"]["positivos"] == int(minutos == 5)
    assert resultado["avisos_y_decisiones"] == {
        "emitidos": 1, "entregados": 0, "con_decision": 1, "con_observacion_situada": 1,
    }
    assert resultado["prediccion"]["recall"] is None
    if minutos == 5:
        # Ventana que cruza ambas fronteras del período. Pudo anticipar
        # el incidente, pero no corresponde evaluar su ventana incompleta.
        corto = backtest.correr(cur, desde=instante + timedelta(minutes=1), hasta=instante + HORA)
        assert corto["acierto"]["total"] == 0
        assert corto["prediccion"]["anticipados"] == 1


def test_cierre_confirmado_con_hora_conocida_es_deteccion(cur):
    instante = datetime.now(timezone.utc)
    aviso(cur, tramo(cur), instante, cierre=True)
    assert emitir(cur, instante)["emitidas"] == 1
    cur.execute("SELECT id FROM alertas")
    alertas.responder(cur, cur.fetchone()["id"], "demora", "turno de prueba",
                      que_paso="corte_total", observado_desde=instante + HORA, inicio_confirmado=True,
                      ahora=instante + 25 * HORA)
    resultado = backtest.correr(cur, desde=instante - HORA, hasta=instante + 26 * HORA)
    assert resultado["prediccion"]["total"] == 1
    assert resultado["prediccion"]["anticipados"] == 0
    assert resultado["honestidad"]["forzadas_por_cierre"] == 1


def test_cierre_justo_al_llegar_no_bloquea(cur):
    consulta, _, _ = viaje(cur, 2)
    cierre = consulta["eventos"][0]["tal_como_se_veia"]
    for desde, hasta in ((cierre["ocurrido_hasta"], cierre["ocurrido_hasta"] + HORA),
                          (cierre["ocurrido_desde"] - HORA, cierre["ocurrido_desde"])):
        tramo_consultado = consultar_ruta(cur, consulta["tramos"], desde, hasta)
        assert tramo_consultado["eventos"] and decidir(tramo_consultado).estado != "bloqueado"


def test_bandeja_paginada_y_mapa_comparten_el_mismo_conjunto(cur):
    cur.execute("""
        INSERT INTO events (tipo,ruta,provincia,estado,resumen,ocurrido_desde,ocurrido_hasta,geom)
        SELECT 'accidente','RN'||g,'Córdoba','activo','prueba '||g,now()-interval '5 minutes',
               now()+interval '30 minutes',CASE WHEN g<>1 THEN ST_SetSRID(ST_Point(-64.1,-31.2),4326) END
        FROM generate_series(1,45) g
    """)
    cur.execute("SELECT situacion_territorial(24,'cordoba') AS d")
    vista = cur.fetchone()["d"]
    assert vista["total"] == 45 and vista["sin_ubicacion"] == 1
    assert vista["paginas"] == 2 and len(vista["casos"]) == 40
    assert len(vista["puntos"]) == 44
    ultimo = vista["puntos"][-1]
    cur.execute("SELECT situacion_territorial(24,'Córdoba',p_seleccion=>%s) AS d", (ultimo["id"],))
    siguiente = cur.fetchone()["d"]
    assert siguiente["pagina"] == 2 and siguiente["encontrado"]
    assert vista["antes_de_pagina"] is siguiente["despues_de_pagina"] is None
    assert vista["despues_de_pagina"] == siguiente["casos"][0]["id"]
    assert siguiente["antes_de_pagina"] == vista["casos"][-1]["id"]
    assert siguiente["puntos"] == vista["puntos"]
    assert ultimo["id"] in [c["id"] for c in siguiente["casos"]]
    cur.execute("SELECT situacion_territorial(p_area=>ST_MakeEnvelope(-65,-32,-64,-31,4326)) AS d")
    recortado = cur.fetchone()["d"]
    assert recortado["sin_ubicacion"] == 0 and recortado["total"] == 44
    cur.execute("SELECT situacion_territorial(24,'Santa Fe') AS d")
    assert cur.fetchone()["d"]["total"] == 0
    # Ambas caras de un salto de página pueden carecer de coordenadas.
    cur.execute("UPDATE events SET geom=NULL WHERE provincia='Córdoba'")
    cur.execute("SELECT situacion_territorial(24,'Córdoba') AS d")
    sin = cur.fetchone()["d"]
    assert sin["puntos"] == [] and sin["despues_de_pagina"]
    cur.execute("SELECT situacion_territorial(24,'Córdoba',p_seleccion=>%s) AS d", (sin["despues_de_pagina"],))
    pagina = cur.fetchone()["d"]
    assert pagina["pagina"] == 2 and pagina["antes_de_pagina"] == sin["casos"][-1]["id"]


def test_ahora_no_adelanta_cierres_y_un_parte_no_se_duplica_por_tramo(cur):
    consulta, _, evento = viaje(cur, 2)
    cur.execute("SELECT situacion_territorial(0) AS actual, situacion_territorial(6) AS sigue")
    r = cur.fetchone()
    assert r["actual"]["total"] == 0
    assert r["sigue"]["total"] == r["sigue"]["oficiales"] == 1
    caso = r["sigue"]["casos"][0]
    assert caso["evento_id"] == evento and caso["tramos"] == consulta["tramos"]
    assert caso["probabilidad"] is None
    assert r["sigue"]["puntos"][0]["id"] == caso["id"]
    cur.execute("UPDATE events SET estado='desmentido' WHERE id=%s", (evento,))
    cur.execute("SELECT situacion_territorial(6) AS d")
    assert cur.fetchone()["d"]["total"] == 0


def test_no_agrupa_huecos_geograficos_ni_dos_provincias(cur):
    ahora = datetime.now(timezone.utc)
    for km, provincia, geom in [
        (10, "Córdoba", "LINESTRING(-64.4 -31.4,-64.3 -31.4)"),
        (20, "Córdoba", "LINESTRING(-64.3 -31.4,-64.2 -31.4)"),
        (30, "Córdoba", "LINESTRING(-63.8 -31.4,-63.7 -31.4)"),
        (40, "Santa Fe", "LINESTRING(-63.7 -31.4,-63.6 -31.4)"),
    ]:
        aviso(cur, tramo(cur, km, "RP2", provincia, geom), ahora, evidencias=[PRONOSTICO])
    cur.execute("SELECT situacion_territorial(24,p_buscar=>'RP 2',p_fenomeno=>'lluvia') AS d")
    vista = cur.fetchone()["d"]
    assert vista["total"] == vista["estimaciones"] == 3
    assert sorted(len(c["tramos"]) for c in vista["casos"]) == [1, 1, 2]
    assert vista["cobertura"]["tramos"] == vista["cobertura"]["con_senal"] == 4


@pytest.mark.parametrize("oeste,este", [(-90, -36), (-64.39, -64.36), (-64.3, -64)])
def test_marca_del_tramo_dentro_del_rectangulo_incluso_en_el_borde(cur, oeste, este):
    ahora = datetime.now(timezone.utc)
    aviso(cur, tramo(cur, 10, "RP2", "Córdoba", "LINESTRING(-64.4 -31.4,-64.3 -31.4)"),
          ahora, evidencias=[PRONOSTICO])
    cur.execute("SELECT situacion_territorial(p_area=>ST_MakeEnvelope(%s,-57,%s,-19,4326)) AS d",
                (oeste, este))
    vista = cur.fetchone()["d"]
    assert vista["total"] == 1 and vista["sin_ubicacion"] == 0
    assert [p["id"] for p in vista["puntos"]] == [c["id"] for c in vista["casos"]]
    assert oeste <= vista["puntos"][0]["lon"] <= este
    assert vista["puntos"][0]["lat"] == -31.4


def seguir(cur, clave, amenaza=None, anterior=None, abierto=True, revisar=None):
    cur.execute("SELECT registrar_seguimiento(%s,%s,%s,%s,'turno A','llamar a la base',%s) AS version",
                (clave, amenaza, anterior, abierto, revisar))
    return cur.fetchone()["version"]


def test_se_guarda_el_seguimiento_cuando_se_retira_el_parte(cur):
    _, _, e = viaje(cur, .5)
    clave = f"e-{e}"
    version = seguir(cur, clave, revisar=datetime.now(timezone.utc) + HORA)
    cur.execute("SELECT accesos_territoriales(situacion_territorial()) -> 'seguimiento' AS s")
    assert cur.fetchone()["s"] == {"abiertos": 1, "vencidos": 0, "visibles": [clave]}
    cur.execute("UPDATE events SET estado='desmentido' WHERE id=%s", (e,))
    cur.execute("SELECT cambio, vigencia, abierto FROM seguimiento_actual")
    assert cur.fetchone() == {"cambio": True, "vigencia": "retirado", "abierto": True}
    cerrada = seguir(cur, clave, anterior=version, abierto=False)
    seguir(cur, clave, anterior=cerrada)
    cur.execute("SELECT abierto, anterior FROM seguimiento_cambios ORDER BY id")
    assert [(r["abierto"], r["anterior"]) for r in cur.fetchall()] == [
        (True, None), (False, version), (True, cerrada)]
    cur.execute("SELECT estado FROM events WHERE id=%s", (e,))
    assert cur.fetchone()["estado"] == "desmentido"


def test_se_puede_seguir_el_segundo_tramo_aunque_se_reagrupe(cur):
    ahora = datetime.now(timezone.utc)
    a = aviso(cur, tramo(cur, 10, geom="LINESTRING(-64.4 -31.4,-64.3 -31.4)"),
              ahora, evidencias=[PRONOSTICO])
    t = tramo(cur, 20, geom="LINESTRING(-64.3 -31.4,-64.2 -31.4)")
    b = aviso(cur, t, ahora, evidencias=[PRONOSTICO])
    cur.execute("SELECT accesos_territoriales(situacion_territorial()) AS s")
    d = cur.fetchone()["s"]
    assert d["total"] == 1
    assert {v["amenaza"] for v in d["vinculos"].values()} == {a, b}
    clave = d["vinculos"][str(t)]["clave"]
    seguir(cur, clave, b)
    nuevo = aviso(cur, t, ahora + timedelta(milliseconds=1), cierre=True)
    cur.execute("SELECT clave,cambio,calculo_actual,amenaza_id FROM seguimiento_actual")
    assert cur.fetchone() == {"clave": clave, "cambio": True, "calculo_actual": nuevo, "amenaza_id": b}


@pytest.mark.parametrize("causa", ["ajeno", "otro_turno", "sin_abrir", "pasado"])
def test_seguimiento_rechaza_inconsistencias(cur, causa):
    from psycopg import DatabaseError
    t = tramo(cur)
    a = aviso(cur, t, datetime.now(timezone.utc), cierre=True)
    clave = f"t-24-{t}"
    if causa == "otro_turno":
        seguir(cur, clave, a)
    if causa == "ajeno":
        clave = f"t-6-{t}"
    plazo = datetime.now(timezone.utc) - HORA if causa == "pasado" else None
    with pytest.raises(DatabaseError) as falla:
        seguir(cur, clave, a, abierto=causa != "sin_abrir", revisar=plazo)
    assert falla.value.sqlstate == ("P0152" if causa == "otro_turno" else "22023")


def test_una_pestana_vieja_no_pisa_la_decision_de_otro_operador(cur):
    from psycopg import DatabaseError
    ahora = datetime.now(timezone.utc)
    aviso(cur, tramo(cur), ahora, cierre=True)
    assert emitir(cur, ahora)["emitidas"] == 1
    cur.execute("SELECT id FROM alertas")
    aid = cur.fetchone()["id"]
    alertas.responder(cur, aid, "demora", "turno B")
    with pytest.raises(DatabaseError) as falla:
        cur.execute("""SELECT * FROM responder_alerta_revisada(
                       %s,NULL,'sin_accion','turno A',NULL,NULL,'{}')""", (aid,))
    assert falla.value.sqlstate == "P0152"


def test_verificar_un_tramo_no_firma_el_resto_ni_los_futuros(cur):
    _, _, e = viaje(cur, -.5)
    otro = tramo(cur, 340)
    # Extender el parte para que corresponda de verdad a los dos tramos.
    cur.execute("UPDATE red_vial SET km_oficial=true")
    cur.execute("UPDATE events SET km_hasta=342 WHERE id=%s", (e,))
    cur.execute("SELECT id FROM red_vial WHERE id<>%s", (otro,))
    t = cur.fetchone()["id"]
    for tramo_id, tiempo, fenomeno in [(t, -1, "nieve"), (t, -1, "lluvia"),
                                        (t, 3, "rafaga"), (otro, -1, "lluvia")]:
        cur.execute("""INSERT INTO impactos(hecho_id,tramo_id,desde,hasta,fenomeno,consecuencia)
                       VALUES (%s,%s,now()+%s*interval '1 h',now()+interval '5 h',%s,'precaucion')""",
                    (e, tramo_id, tiempo, fenomeno))
    # El anuncio por sí solo no alcanza aunque ya pasó la hora prevista.
    cur.execute("SELECT 1 FROM tramos_a_verificar WHERE hecho_id=%s", (e,))
    assert not cur.fetchone()
    cur.execute("UPDATE observations SET naturaleza_ventana='observada' WHERE event_id=%s", (e,))
    cur.execute("UPDATE events SET naturaleza_ventana='observada' WHERE id=%s", (e,))
    cur.execute("SELECT version FROM tramos_a_verificar WHERE hecho_id=%s AND tramo_id=%s", (e, t))
    version = cur.fetchone()["version"]
    cur.execute("SELECT verificar_tramo(%s,%s,%s,'corte_parcial','turno A','informe') AS n", (e, t, version))
    assert cur.fetchone()["n"] == 2
    cur.execute("SELECT count(DISTINCT verificado_en) AS n FROM impactos WHERE hecho_id=%s", (e,))
    assert cur.fetchone()["n"] == 1
    cur.execute("SELECT tramo_id,filas FROM tramos_a_verificar")
    assert cur.fetchall() == [{"tramo_id": otro, "filas": 1}]
    cur.execute("SELECT verificado_por,consecuencia FROM impactos WHERE fenomeno='rafaga'")
    assert cur.fetchone() == {"verificado_por": None, "consecuencia": "precaucion"}
    cur.execute("UPDATE events SET estado='desmentido' WHERE id=%s", (e,))
    cur.execute("SELECT count(*) AS n FROM tramos_a_verificar")
    assert cur.fetchone()["n"] == 0


def test_reaparicion_requiere_revision_incluso_despues_del_veredicto(cur):
    _, _, e = viaje(cur, .5)
    cur.execute("""UPDATE events SET revisado_por_humano=true,veredicto_humano='incorrecto',
                   estado='desmentido' WHERE id=%s""", (e,))
    cur.execute("SELECT motivo,version FROM control_partes WHERE id=%s", (e,))
    anterior = cur.fetchone()
    assert anterior["motivo"] is None
    cur.execute("INSERT INTO revision_partes(event_id,motivo) VALUES (%s,'nuevo_tras_desmentido')", (e,))
    cur.execute("SELECT motivo,version FROM control_partes WHERE id=%s", (e,))
    actual = cur.fetchone()
    assert actual["motivo"] == "nuevo_tras_desmentido" and actual["version"] != anterior["version"]


def test_otro_parte_anterior_no_adelanta_la_hora_del_anuncio(cur):
    _, _, evento = viaje(cur, .5)
    cur.execute("UPDATE events SET primera_vez_visto=now()-interval '3 days' WHERE id=%s", (evento,))
    cur.execute("""UPDATE observations SET creado_en=now()-interval '10 minutes',
                   ocurrido_desde=now()+interval '20 minutes' WHERE event_id=%s""", (evento,))
    cur.execute("SELECT horas FROM primera_ventana_informada WHERE id=%s", (evento,))
    assert float(cur.fetchone()["horas"]) == 0.5
    cur.execute("UPDATE events SET estado='desmentido' WHERE id=%s", (evento,))
    cur.execute("SELECT count(*) AS n FROM primera_ventana_informada WHERE id=%s", (evento,))
    assert cur.fetchone()["n"] == 0


def test_techo_lee_evidencia_info_compactada_y_excluye_verdes_y_futuro(cur):
    ahora = datetime.now(timezone.utc)
    t = tramo(cur)
    info = aviso(cur, t, ahora-HORA, evidencias=[
        ("clima_nieve", "nieve", "pronostico", .12),
        ("clima_lluvia", "lluvia", "pronostico", 0),
    ])
    cur.execute("""UPDATE amenazas SET estado='INFO', probabilidad=.12,
                   senales='{"nieve":{"senales":["clima_nieve"]}}' WHERE id=%s""", (info,))
    aviso(cur, t, ahora, evidencias=[("clima_nieve", "nieve", "pronostico", .54)])
    aviso(cur, t, ahora+HORA, evidencias=[("clima_nieve", "nieve", "pronostico", .91)])
    aviso(cur, t, ahora-48*HORA, evidencias=[("clima_nieve", "nieve", "pronostico", .76)])
    fila, = motor.techo_por_senal(cur, dias=1)
    assert (fila["senal"], fila["veces"], fila["en_aviso"], float(fila["techo"])) == ("clima_nieve", 2, 1, .54)


def _aviso_regional(cur, segundo, texto="acumulados previstos", nivel="alta", revision=False):
    """La emisión cambia algunos segundos entre índices regionales del SMN."""
    cur.execute("""
        INSERT INTO raw_documents(source_id,url,contenido_hash,contenido_texto)
        SELECT id,'https://prueba.invalid/'||%s::int,md5(%s::text),'Aviso de prueba'
        FROM sources WHERE clave='smn_cap' RETURNING id,source_id
    """, (segundo, segundo))
    doc = cur.fetchone()
    cur.execute("""
        INSERT INTO events(clave_estable,tipo,estado,naturaleza_ventana,publicado_en,
                           ocurrido_desde,ocurrido_hasta,geom,resumen,severidad,confianza,revisado_por_humano)
        VALUES ('smn_cap:prueba-'||%s::int,'tormenta','activo','pronosticada',
                date_trunc('minute',now())-interval '2 hours'+make_interval(secs=>%s),
                now()+interval '1 h',now()+interval '4 h',ST_MakeEnvelope(-66,-37,-64,-36,4326),
                'Tormentas (emitido 2026-07-01T10:00:'||lpad(%s::text,2,'0')||'+00:00): '||%s,
                %s,0.70,%s) RETURNING id
    """, (segundo, segundo, segundo, texto, nivel, revision))
    evento = cur.fetchone()["id"]
    cur.execute("""
        INSERT INTO observations(raw_document_id,source_id,event_id,descripcion_original,tipo,
                                 causa,extraido_por,naturaleza_ventana,publicado_en,ocurrido_desde,
                                 ocurrido_hasta,severidad,geom)
        SELECT %s,%s,id,resumen,tipo,'Tormentas','regla',naturaleza_ventana,publicado_en,
               ocurrido_desde,ocurrido_hasta,severidad,geom FROM events WHERE id=%s
    """, (doc["id"], doc["source_id"], evento))
    return evento


def test_cap_en_dos_provincias_muestra_solo_las_rutas_que_cruzan_el_area(cur):
    cur.execute("""
        INSERT INTO provincias(in1,nombre,geom) VALUES
          ('01','Oeste',ST_Multi(ST_MakeEnvelope(-67,-38,-65,-35,4326))),
          ('02','Este',ST_Multi(ST_MakeEnvelope(-65,-38,-63,-35,4326)));
        INSERT INTO provincias_partes(in1,geom) SELECT in1,ST_GeometryN(geom::geometry,1) FROM provincias;
        INSERT INTO zonas_smn(id_smn,nombre,geom) VALUES
          (51,'ZONA CENTRAL',ST_Multi(ST_MakeEnvelope(-66.0000001,-37,-64,-36,4326))),
          (52,'VECINA',ST_Multi(ST_MakeEnvelope(-64,-37,-63,-36,4326)))
    """)
    tramo(cur, 10, "RN3", "Oeste", "LINESTRING(-65.5 -36.3,-65.4 -36.3)")
    tramo(cur, 20, "RN33", "Este", "LINESTRING(-64.8 -36.8,-64.7 -36.8)")
    # El radio de proximidad del motor sí alcanza esta tercera ruta.
    fuera = tramo(cur, 30, "RP2", "Este", "LINESTRING(-64.8 -35.999,-64.7 -35.999)")
    evento = _aviso_regional(cur, 1)
    cur.execute("SELECT FROM evento_tramo WHERE event_id=%s AND tramo_id=%s", (evento, fuera))
    assert cur.fetchone() is not None

    def situacion(provincia=None, zona=None, ruta=None, caja=None):
        cur.execute("""SELECT situacion_territorial(p_provincia=>%s,p_zona=>%s,p_buscar=>%s,
                           p_area=>ST_GeomFromText(%s,4326)) AS d""", (provincia, zona, ruta, caja))
        return cur.fetchone()["d"]

    caso, = situacion()["casos"]
    assert caso["rutas_zona"] == ["RN3", "RN33"]
    assert caso["area_aviso"]["type"] == "Polygon"
    assert (caso["zona_id"], caso["zona_nombre"]) == (51, "ZONA CENTRAL")
    oeste, = situacion("Oeste", 51, "RN 3")["casos"]
    este, = situacion("Este", 51, "rn33")["casos"]
    assert oeste["lon"] < -65 < este["lon"]
    assert oeste["rutas_zona"] == ["RN3"] and este["rutas_zona"] == ["RN33"]
    assert not situacion("Oeste", ruta="RN33")["casos"]
    assert not situacion(zona=52)["casos"]
    assert not situacion(ruta="RP2")["casos"]
    assert not situacion("Este", caja="POLYGON((-66 -37,-66 -36,-65.5 -36,-65.5 -37,-66 -37))")["casos"]
    cur.execute("INSERT INTO zonas_smn(id_smn,nombre,geom) SELECT 53,'Copia',geom FROM zonas_smn WHERE id_smn=51")
    assert situacion()["casos"][0]["zona_id"] is None


def test_coincidencias_cap_conservan_identidad_firmas_y_orden(cur):
    primero = _aviso_regional(cur, 2)
    copia = _aviso_regional(cur, 9)
    _aviso_regional(cur, 12, texto="otra instrucción")
    _aviso_regional(cur, 13, nivel="media")
    _aviso_regional(cur, 14, revision=True)
    _aviso_regional(cur, 70)  # emisión de otro minuto
    for evento in [primero, copia]:
        cur.execute("""SELECT accesos_territoriales(situacion_territorial(
                         p_seleccion=>%s,p_tamano=>1)) AS d""", (f"e-{evento}",))
        d = cur.fetchone()["d"]
        assert (d["total"], len(d["puntos"]), d["coincidencias"], d["pendientes"]) == (5, 5, 1, 4)
        elegido, = d["casos"]
        assert elegido["evento_id"] == evento and d["encontrado"]
        assert {a["evento"] for a in elegido["coincidentes"]} == {primero, copia}
        assert len({a["documento"] for a in elegido["coincidentes"]}) == 2
        if evento == primero:
            orden = elegido["posicion"]
        else:
            assert elegido["posicion"] == orden
    cur.execute("""
        INSERT INTO seguimiento_cambios(clave,evento_id,responsable,nota,abierto,referencia)
        VALUES (%s,%s,'prueba','revisar',true,'{}')
    """, (f"e-{copia}", copia))
    cur.execute("SELECT accesos_territoriales(situacion_territorial()) AS d")
    d = cur.fetchone()["d"]
    assert d["total"] == 6 and d["coincidencias"] == 0
    assert d["seguimiento"]["visibles"] == [f"e-{copia}"]


def test_cap_con_hueco_conserva_el_original_y_excluye_las_rutas_interiores(cur):
    fuera = tramo(cur, 20, "RP60")
    dentro = tramo(cur, 30, "RP61", "Santa Fe", "LINESTRING(-61.7 -33,-61.8 -33)")
    cur.execute("""
        INSERT INTO zonas_smn(id_smn,nombre,geom) VALUES
          (90,'Con hueco',ST_Multi(ST_GeomFromText('POLYGON((-62 -34,-59 -34,-59 -32,-62 -32,-62 -34),
                   (-61 -33.2,-61 -32.5,-60.4 -32.5,-60.4 -33.2,-61 -33.2))',4326)))
    """)
    anillos = ("POLYGON((-62 -34,-59 -34,-59 -32,-62 -32,-62 -34,"
               "-61 -33.2,-61 -32.5,-60.4 -32.5,-60.4 -33.2,-61 -33.2,-62 -34))")
    evento = _aviso_regional(cur, 1)
    cur.execute("""UPDATE observations SET geom=ST_GeogFromText(%s) WHERE event_id=%s
                     RETURNING zona_recuperada_smn, ST_IsValid(geom::geometry,0) AS valida,
                      ST_AsBinary(contorno_cap_original)=ST_AsBinary(ST_GeogFromText(%s)) AS intacta""",
                (anillos, evento, anillos))
    assert cur.fetchone() == {"zona_recuperada_smn": 90, "valida": True, "intacta": True}
    cur.execute("UPDATE observations SET geom=geom WHERE event_id=%s", (evento,))
    cur.execute("UPDATE events SET geom=(SELECT geom FROM observations WHERE event_id=%s) WHERE id=%s", (evento, evento))
    cur.execute("SELECT tramo_id FROM evento_tramo WHERE event_id=%s", (evento,))
    enlaces = [r["tramo_id"] for r in cur.fetchall()]
    assert enlaces == [dentro] and fuera not in enlaces
    cur.execute("SELECT situacion_territorial(p_zona=>90) AS d")
    caso, = cur.fetchone()["d"]["casos"]
    assert caso["control_area"] == "catalogo" and caso["rutas_zona"] == ["RP61"]
    poligono = caso["area_aviso"]["coordinates"]
    if caso["area_aviso"]["type"] == "MultiPolygon":
        poligono, = poligono
    assert len(poligono) == 2

    cur.execute("INSERT INTO zonas_smn(id_smn,nombre,geom) SELECT 91,'Ambigua',geom FROM zonas_smn WHERE id_smn=90")
    cur.execute("SELECT zona_con_hueco_cap(ST_GeomFromText(%s,4326)) AS zona", (anillos,))
    assert cur.fetchone()["zona"] is None
    cur.execute("DELETE FROM zonas_smn WHERE id_smn=91")
    cur.execute("SELECT zona_con_hueco_cap(ST_GeomFromText(%s,4326)) AS zona", (anillos.replace("-60.4", "-60.3"),))
    assert cur.fetchone()["zona"] is None


def test_cap_invalido_se_ve_sin_punto_y_no_produce_enlaces(cur):
    tramo(cur)
    cur.execute("""
        INSERT INTO observations(source_id, descripcion_original, tipo, causa, extraido_por, geom)
        SELECT id,'Ensayo','tormenta','Tormentas','regla',
               'SRID=4326;POLYGON((-62 -34,-59 -32,-59 -34,-62 -32,-62 -34))'::geography
          FROM sources WHERE clave='smn_cap'
        RETURNING id, geom IS NULL AS sin_punto, contorno_cap_original IS NOT NULL AS guardada
    """)
    o = cur.fetchone()
    assert o["sin_punto"] and o["guardada"]
    cur.execute("SELECT count(*) AS n FROM observacion_match WHERE observation_id=%s", (o["id"],))
    assert cur.fetchone()["n"] == 0
    cur.execute("""INSERT INTO events(clave_estable,tipo,estado,naturaleza_ventana,ocurrido_hasta)
                     VALUES ('smn_cap:ensayo','tormenta','activo','pronosticada',now()+interval '1 h')
                   RETURNING id""")
    evento = cur.fetchone()["id"]
    cur.execute("UPDATE observations SET event_id=%s WHERE id=%s", (evento, o["id"]))
    cur.execute("SELECT situacion_territorial() AS d")
    d = cur.fetchone()["d"]
    assert d["total"] == d["sin_ubicacion"] == 1 and not d["puntos"]
    caso, = d["casos"]
    assert caso["control_area"] == "sin_area" and caso["area_aviso"] is None
    assert caso["rutas_zona"] is None and caso["coincidentes"][0]["evento"] == evento


def test_parte_en_km_limite_sin_coordenadas_llega_al_tablero(cur):
    tramo(cur, 330)
    siguiente = tramo(cur, 340)
    cur.execute("UPDATE red_vial SET km_oficial=true")
    cur.execute("""INSERT INTO events(tipo,ruta,km_desde,estado,naturaleza_ventana,
                                      confianza,ocurrido_desde,resumen)
                   VALUES ('corte_total','RN9',340,'activo','observada',0.9,
                           now() - interval '1h','Corte en km 340') RETURNING id""")
    eid = cur.fetchone()["id"]
    cur.execute("""INSERT INTO observations(source_id,event_id,tipo,ruta,km_desde,
                        descripcion_original,naturaleza_ventana,ocurrido_desde)
                 SELECT s.id,e.id,e.tipo,e.ruta,e.km_desde,e.resumen,e.naturaleza_ventana,e.ocurrido_desde
                   FROM events e CROSS JOIN sources s WHERE e.id=%s AND s.clave='rutas_ra'""", (eid,))
    ahora = datetime.now(timezone.utc)
    calcular(cur, ahora, [24])
    cur.execute("""SELECT tramo_id FROM amenaza_vigente WHERE forzada_por_cierre""")
    assert [r["tramo_id"] for r in cur.fetchall()] == [siguiente]
    cur.execute("SELECT situacion_territorial(24) AS datos")
    datos = cur.fetchone()["datos"]
    assert datos["total"] == datos["oficiales"] == 1, datos
    assert datos["casos"][0]["evento_id"] == eid and datos["casos"][0]["tramos"] == [siguiente]
    assert datos["puntos"][0]["id"] == datos["casos"][0]["id"]


def test_parte_sin_punto_admite_referencia_de_red_antes_del_calculo(cur):
    t = tramo(cur, 340)
    cur.execute("UPDATE red_vial SET km_oficial=true")
    cur.execute("""INSERT INTO events(tipo,ruta,km_desde,estado,naturaleza_ventana,resumen)
                   VALUES ('corte_parcial','RN9',341,'activo','observada','Obras en el acceso') RETURNING id""")
    e = cur.fetchone()["id"]
    cur.execute("SELECT situacion_territorial(24) AS datos,referencia_en_red(%s) AS ref", (e,))
    d = cur.fetchone()
    caso, = d["datos"]["casos"]
    assert caso["por_tramo"] and caso["evento_id"] == e and not caso["amenaza_id"]
    assert caso["provincia"] == "Santa Fe" and d["datos"]["sin_ubicacion"] == 0
    assert d["ref"]["tramos"] == 1 and d["ref"]["geom"]["type"] == "MultiLineString"
    cur.execute("SELECT geom FROM events WHERE id=%s", (e,))
    assert cur.fetchone()["geom"] is None
    cur.execute("""SELECT situacion_territorial(24,p_area=>ST_MakeEnvelope(-65,-32,-64,-31,4326))
                    AS datos""")
    assert cur.fetchone()["datos"]["total"] == 0
    cur.execute("UPDATE red_vial SET km_oficial=false WHERE id=%s", (t,))
    cur.execute("SELECT situacion_territorial(24) AS datos,referencia_en_red(%s) AS ref", (e,))
    d = cur.fetchone()
    assert d["ref"] is None and d["datos"]["sin_ubicacion"] == 1


@pytest.mark.parametrize("continuidad", [None, "fluvial", "desconocida", "terrestre"])
def test_cruce_sin_ruta_no_cierra_el_camino_vecino(cur, continuidad):
    t = tramo(cur)
    if continuidad:
        cur.execute("""INSERT INTO paso_continuidad_vial(localidad,paso,nombre,continuidad,motivo)
             VALUES ('paso ensayo','paso_ensayo','Paso Ensayo',%s,'prueba de cruce')""", (continuidad,))
    cur.execute("""INSERT INTO events(tipo,estado,naturaleza_ventana,confianza,ocurrido_desde,
                                      resumen,localidad,geom)
                VALUES ('frontera_cerrada','activo','observada',0.9,now()-interval '5 min',
                        'Cruce cerrado','Paso Ensayo',ST_GeogFromText('POINT(-60.66 -32.93)'))
             RETURNING id""")
    eid = cur.fetchone()["id"]
    cur.execute("""INSERT INTO observations(source_id,event_id,tipo,geom,descripcion_original,
                                             naturaleza_ventana,ocurrido_desde)
                 SELECT s.id,e.id,e.tipo,e.geom,e.resumen,e.naturaleza_ventana,e.ocurrido_desde
                   FROM events e CROSS JOIN sources s WHERE e.id=%s AND s.clave='pasos_ar'""", (eid,))
    cur.execute("SELECT tramo_id FROM evento_tramo WHERE event_id=%s", (eid,))
    assert cur.fetchone()["tramo_id"] == t
    cur.execute("SELECT tramo_id FROM tramos_del_hecho WHERE event_id=%s", (eid,))
    assert bool(cur.fetchone()) == (continuidad == "terrestre")
    calcular(cur, datetime.now(timezone.utc), [24])
    cur.execute("SELECT tramo_id FROM amenaza_vigente WHERE forzada_por_cierre")
    assert [r["tramo_id"] for r in cur.fetchall()] == ([t] if continuidad == "terrestre" else [])
    cur.execute("SELECT situacion_territorial(24) AS datos")
    d = cur.fetchone()["datos"]
    assert d["total"] == 1 and d["casos"][0]["evento_id"] == eid and d["puntos"]
    assert d["oficiales"] == int(continuidad == "terrestre")
