"""Recorrido local con documentos sintéticos. Crea y modifica datos desechables.

Ejecutar desde ingest con PYTHONPATH=. y una web local en el puerto 36219.
Requiere una base migrada vacía llamada observatorio_e2e. Ver README.md.
"""
import json
import logging
import argparse
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
from bs4 import BeautifulSoup

from core import alertas, backtest, probabilidad as motor
from core.db import obtener_conexion
from core.runner import DocumentoCrudo, ejecutar_fuente
from sources.clima.fuente import FuenteClima, HORAS_FUTURAS, HORAS_PASADAS
from sources.rutas_ra.fuente import FuenteRutasRA


def exigir_aislamiento(con):
    if con.info.dbname != "observatorio_e2e" or con.info.host not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("Solo se admite observatorio_e2e en localhost")


def preparar(con):
    with con.cursor() as c:
        c.execute("""SELECT EXISTS (SELECT FROM red_vial) OR EXISTS (SELECT FROM events)
                     OR EXISTS (SELECT FROM ingestion_runs) AS ocupada""")
        if c.fetchone()["ocupada"]:
            raise RuntimeError("Se necesita una base local recién migrada sin datos")
        c.execute("""INSERT INTO red_vial (ruta,km_desde,km_hasta,provincia,origen,geom,km_oficial)
                     VALUES ('RN9',330,340,'Santa Fe','prueba',
                             'SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)',true),
                            ('RN33',680,690,'Santa Fe','prueba',
                             'SRID=4326;LINESTRING(-61.35 -33.28,-61.44 -33.34)',true)
                     RETURNING ruta,id""")
        tramos = {r["ruta"]: r["id"] for r in c.fetchall()}
        c.execute("""INSERT INTO celdas_clima(i,j,paso,lat,lon,geom)
                     VALUES(1,1,.35,-33.31,-61.39,'SRID=4326;POINT(-61.39 -33.31)') RETURNING id""")
        celda = c.fetchone()["id"]
        c.execute("INSERT INTO tramo_celda_clima(tramo_id,celda_id,metros) VALUES (%s,%s,0)",
                  (tramos["RN33"], celda))
        c.execute("""INSERT INTO zonas_smn (id_smn,nombre,region,altitud,geom)
                     VALUES (1,'PRUEBA','centro_buenos_aires','llanura',
                     'SRID=4326;MULTIPOLYGON(((-62 -34,-61 -34,-61 -33,-62 -33,-62 -34)))')""")
        c.execute("INSERT INTO tramo_zona_smn(tramo_id,zona_id,principal) VALUES (%s,1,true)",
                  (tramos["RN33"],))
    con.commit()
    return tramos, celda


def parte(estado, marca):
    datos = {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"fid": 123456, "tipo": "Ruta Nacional", "nrotext": "9",
                       "estado": estado, "observaciones": f"km 335 prueba {marca}"},
        "geometry": {"type": "LineString", "coordinates": [[-60.66, -32.93], [-60.76, -32.91]]},
    }]}
    return DocumentoCrudo(url="https://prueba.invalid/rutas", contenido_texto=json.dumps(datos),
                          content_type="application/json", metadatos={"cantidad_tramos": 1})


def pronostico(celda):
    hora = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    horas = range(-HORAS_PASADAS, HORAS_FUTURAS)
    series = {
        "time": [(hora + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in horas],
        "precipitation": [15 if 0 < i <= 12 else 0 for i in horas],
        "wind_gusts_10m": [25] * len(horas), "wind_speed_10m": [10] * len(horas),
        "visibility": [10000] * len(horas), "snowfall": [0] * len(horas),
        "temperature_2m": [15] * len(horas), "wind_direction_10m": [90] * len(horas),
    }
    datos = {"latitude": -33.31, "longitude": -61.39, "utc_offset_seconds": 0, "hourly": series}
    return DocumentoCrudo(url="https://prueba.invalid/clima", contenido_texto=json.dumps(datos),
                          content_type="application/json", metadatos={"emitido_en": hora.isoformat(),
                          "celdas": [celda], "puntos": [[-33.31, -61.39]]})


def ingresar(fuente, *documentos, esperado="ok"):
    with patch.object(fuente, "descargar", return_value=documentos):
        resultado = ejecutar_fuente(fuente)
    print(fuente.clave, {k: resultado[k] for k in ("estado", "encontrados", "nuevos", "repetidos")})
    if resultado["estado"] != esperado:
        raise RuntimeError(resultado["error"])


def consultar(con, web, etapa, recalcular=True):
    print("\n", etapa)
    if recalcular:
        motor.calcular_amenazas(con)
        with con.cursor() as cur:
            alertas.evaluar(cur, enviar=False)
        con.commit()
    print("Eventos", con.execute("""SELECT id,tipo,estado,veredicto_humano,
          (SELECT array_agg(tipo ORDER BY id) FROM observations WHERE event_id=e.id) AS partes
          FROM events e ORDER BY id""").fetchall())
    print("Avisos", con.execute("SELECT ruta,estado,vigencia FROM alertas_con_respuesta ORDER BY id").fetchall())
    filas = web.get("/api/nucleo/amenazas?ventana=24").raise_for_status().json()
    print("API 24 h", [{k: f.get(k) for k in ("id", "ruta", "estado", "forzada_por_cierre")} for f in filas])
    return filas


def texto(web, path):
    pagina = web.get(path).raise_for_status()
    doc = BeautifulSoup(pagina.text, "html.parser")
    return " ".join((doc.find("main") or doc).stripped_strings)


def main(con, web):
    tramos, celda = preparar(con)
    marca = uuid4().hex
    a = parte("Corte Parcial", marca)
    b = parte("Corte Total", marca)
    ingresar(FuenteClima(), pronostico(celda))
    ingresar(FuenteRutasRA(), a)
    ingresar(FuenteRutasRA(), a)
    consultar(con, web, "Parcial repetido y pronóstico de lluvia")
    evento = con.execute("SELECT id FROM events WHERE ruta='RN9'").fetchone()["id"]
    url = f"/api/nucleo/eventos/{evento}"
    detalle = web.get(url).raise_for_status().json()
    if marca not in json.dumps(detalle["observaciones"]) or int(detalle["evento"]["id"]) != evento:
        raise RuntimeError("La web debe apuntar a la misma base desechable")
    print("Parte original", detalle["observaciones"][0]["tipo"])
    ahora = datetime.now(timezone.utc)
    for h in (24, 72, 168):
        with con.cursor() as cur:
            meteo = motor._leer_clima_por_tramo(cur, motor.reglas_por_defecto(), ahora,
                                                ahora + timedelta(hours=h))[tramos["RN33"]]
            alcance = meteo["cobertura_clima"]
            assert alcance["horas_solicitadas"] == h
            assert alcance["incompleta"] == (h > HORAS_FUTURAS)
            evaluacion = con.execute(
                """SELECT estado,probabilidad,cobertura_degradada FROM amenaza_vigente
                   WHERE tramo_id=%s AND ventana_horas=%s""", (tramos["RN33"], h)).fetchone()
            print(h, "h, cobertura", alcance, evaluacion)
            assert evaluacion["cobertura_degradada"] == alcance["incompleta"]
    salud = con.execute("""SELECT estado_salud,estado_datos,ultimo_dato_nuevo_en,registros_utiles
               FROM fuentes_nucleo WHERE clave='clima'""").fetchone()
    print("Salud tras la descarga", salud)
    assert salud["ultimo_dato_nuevo_en"] and salud["estado_datos"] == "al_dia"
    assert salud["registros_utiles"] == HORAS_PASADAS + HORAS_FUTURAS
    web.post(url + "/editar", json={"cambios": {"tipo": "corte_total"}}).raise_for_status()
    filas = consultar(con, web, "El experto edita parcial a total")
    assert not any(f["forzada_por_cierre"] for f in filas)
    assert con.execute("SELECT count(*) n FROM intervenciones_evento WHERE accion='editar'").fetchone()["n"] == 1
    ingresar(FuenteRutasRA(), b)
    web.post(url + "/confirmar", json={"nota": "Verificado el nuevo parte oficial"}).raise_for_status()
    filas = consultar(con, web, "La fuente publica total")
    cierre, = [f for f in filas if f["forzada_por_cierre"]]
    assert cierre["origen"] == "parte_oficial" and cierre["vigencia"] == "vigente"
    assert cierre["evaluado_en"] and cierre["vigente_hasta"]
    alerta = con.execute("SELECT id,vigencia FROM alertas_con_respuesta").fetchone()
    assert alerta["vigencia"] == "vigente"
    for ventana, n in [(24, 1), (168, 0)]:
        pendientes = web.get(f"/api/alertas/pendientes?ventana={ventana}").raise_for_status().json()
        assert pendientes["sin_responder"] == len(pendientes["alertas"]) == n
    print("Ficha del cierre", texto(web, f"/amenazas/{cierre['id']}")[:750])
    prueba = con.execute("""SELECT o.tipo, o.raw_document_id FROM amenaza_evidencia ae
                           JOIN observations o ON o.id=ae.observation_id
                           WHERE ae.amenaza_id=%s""", (cierre["id"],)).fetchone()
    assert prueba["tipo"] == "corte_total" and prueba["raw_document_id"] is not None
    ingresar(FuenteRutasRA(), a, esperado="parcial")
    filas = consultar(con, web, "La fuente vuelve a parcial con el documento original")
    assert not any(f["forzada_por_cierre"] for f in filas)
    assert con.execute("SELECT vigencia FROM alertas_con_respuesta WHERE id=%s",
                       (alerta["id"],)).fetchone()["vigencia"] == "sustituida"
    assert con.execute("""SELECT id FROM revision_partes WHERE event_id=%s
                        AND motivo='reaparicion' AND resuelta_en IS NULL""", (evento,)).fetchone()
    web.post(url + "/descartar", json={"veredicto": "incorrecto", "nota": "prueba"}).raise_for_status()
    assert not consultar(con, web, "Desmentido antes de recalcular", recalcular=False)
    assert web.get("/api/alertas/pendientes").raise_for_status().json()["sin_responder"] == 0
    assert con.execute("SELECT vigencia FROM alertas_con_respuesta WHERE id=%s",
                       (alerta["id"],)).fetchone()["vigencia"] == "retirada"
    assert not consultar(con, web, "Desmentido después de recalcular")
    assert con.execute("""SELECT vigencia FROM estado_actual_tramo
                 WHERE tramo_id=%s AND ventana_horas=24""", (tramos["RN9"],)).fetchone()["vigencia"] == "retirada"
    ingresar(FuenteRutasRA(), parte("Corte Total", marca + " nuevo"))
    consultar(con, web, "Nuevo parte de cierre para el mismo identificador")
    assert con.execute("""SELECT id FROM revision_partes WHERE event_id=%s
                        AND motivo='nuevo_tras_desmentido' AND resuelta_en IS NULL""", (evento,)).fetchone()
    assert con.execute("SELECT estado FROM events WHERE id=%s", (evento,)).fetchone()["estado"] == "desmentido"
    # Un error de red explícito y un fallo de parseo deben dejar rastro.
    offline = FuenteClima()
    with patch.object(offline, "descargar", side_effect=TimeoutError("prueba local")):
        print("Tiempo agotado", ejecutar_fuente(offline)["estado"])
    malformado = DocumentoCrudo(url="https://prueba.invalid/mal", contenido_texto="{")
    with patch.object(offline, "descargar", return_value=[malformado]):
        print("JSON inválido", ejecutar_fuente(offline)["estado"])
    ingresar(FuenteClima(), esperado="parcial")
    estado = con.execute("""SELECT ultima_corrida_ok,ultima_corrida,estado_datos,
              ultimo_dato_nuevo_en,registros_utiles
              FROM fuentes_nucleo WHERE clave='clima'""").fetchone()
    print("Clima sin documentos", estado)
    assert estado["ultima_corrida_ok"] < estado["ultima_corrida"]
    assert estado["estado_datos"] == "incompleta" and estado["registros_utiles"] == 0
    assert estado["ultimo_dato_nuevo_en"] == salud["ultimo_dato_nuevo_en"]
    print("Tablero", texto(web, "/amenazas?ventana=24")[:1400])


def control_respuesta(con):
    """Después de contestar en la web, repetir en Python y revertir la segunda escritura."""
    ahora = datetime.now(timezone.utc)
    with con.cursor() as cur:
        cur.execute("""SELECT a.id, i.observado_desde, i.inicio_confirmado, jsonb_typeof(i.detalle) AS tipo_json
                       FROM alertas_con_respuesta a JOIN impactos i ON i.id=a.impacto_id
                       WHERE a.decision='demora' AND a.que_paso='corte_total' AND a.ruta='RN9'""")
        respuestas = cur.fetchall()
        if len(respuestas) != 1:
            raise RuntimeError("Hace falta la respuesta del recorrido en la web. Ver README.md")
        assert respuestas[0]["tipo_json"] == "object"
        assert respuestas[0]["observado_desde"] is None and not respuestas[0]["inicio_confirmado"]
        print("Respuesta web", respuestas[0])
        try:
            for canal in ("web", "web y Python"):
                if canal != "web":
                    alertas.responder(cur, respuestas[0]["id"], "demora", "prueba", que_paso="corte_total")
                resultado = backtest.correr(cur, desde=ahora-timedelta(hours=1),
                                            hasta=ahora+timedelta(days=2))["prediccion"]
                print(canal, {k: resultado[k] for k in ("anticipados", "total", "recall")})
                assert resultado["anticipados"] == 0
                cur.execute("SELECT id, observado_desde, jsonb_typeof(detalle) AS tipo FROM impactos "
                            "WHERE origen='manual' AND hecho_id IS NULL ORDER BY id")
                testimonios = cur.fetchall()
                assert len(testimonios) == 1 and testimonios[0]["tipo"] == "object"
                assert testimonios[0]["observado_desde"] is None
                print(testimonios)
        finally:
            con.rollback()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--respuesta", action="store_true")
    parser.add_argument("--puerto", type=int, default=36219)
    opts = parser.parse_args()
    logging.basicConfig(level=logging.CRITICAL)
    with obtener_conexion() as conexion, httpx.Client(
        base_url=f"http://127.0.0.1:{opts.puerto}", trust_env=False, timeout=60
    ) as cliente:
        exigir_aislamiento(conexion)
        if opts.respuesta:
            control_respuesta(conexion)
        else:
            main(conexion, cliente)
