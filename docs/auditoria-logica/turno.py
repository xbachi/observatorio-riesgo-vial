"""Prueba de escritura de un cambio de guardia en dos bases locales sintéticas.

Requiere Playwright, Chromium y psql. Ver reproducir.md. Crea filas y deja el
historial para inspección, sin borrar datos. No permite un destino remoto.
"""
import argparse
from datetime import datetime, timedelta
import json
import os
import re
import subprocess
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright

ARGENTINA = ZoneInfo("America/Argentina/Buenos_Aires")


def sql(consulta):
    url = urlparse(os.environ["DATABASE_URL"])
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    entorno.update(PGHOST=url.hostname, PGPORT=str(url.port or 5432), PGDATABASE=url.path[1:])
    if url.username:
        entorno["PGUSER"] = unquote(url.username)
    if url.password:
        entorno["PGPASSWORD"] = unquote(url.password)
    return subprocess.run(
        ["psql", "-XAtq", "-v", "ON_ERROR_STOP=1"], input=consulta, text=True,
        env=entorno,
        stdout=subprocess.PIPE, check=True,
    ).stdout.strip()


def comprobar_destino(base):
    url = urlparse(os.environ["DATABASE_URL"])
    if (url.scheme not in ("postgresql", "postgres") or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.path != "/" + base or url.query or url.fragment):
        raise SystemExit(f"Solo se admite una URL PostgreSQL local de {base} sin opciones")
    if sql("SELECT current_database()") != base:
        raise SystemExit("La conexión no corresponde a la prueba")
    if not __debug__:
        raise SystemExit("Ejecutar Python con aserciones habilitadas")


def ir(p, ruta):
    r = p.goto(ruta, wait_until="domcontentloaded", timeout=60000)
    assert r and r.status == 200 and urlparse(p.url).path == urlparse(ruta).path, p.url


def api(p, ruta, codigo=200):
    r = p.request.get(ruta, max_redirects=0)
    assert r.status == codigo, (ruta, r.status)
    return r.json()


def boton(zona, nombre):
    return zona.get_by_role("button", name=nombre, exact=True)


def bitacora(ctx, p, caso, id_tramo):
    url = f"/?ventana=24&provincia=Santa+Fe&caso={caso}"
    ir(p, url)
    p.wait_for_load_state("networkidle")
    panel = p.locator(".vt-panel-cuerpo")
    tramo = panel.get_by_label("Tramo para revisar")
    tramo.select_option(str(id_tramo))
    p.wait_for_url(f"**&tramo={id_tramo}")
    origen = p.url
    expect(panel.get_by_role("link", name="Ver evidencia del cálculo")).to_have_attribute("href", re.compile(f"tramo%3D{id_tramo}"))
    panel.get_by_role("link", name="Ver evidencia del cálculo").click()
    expect(p.locator("main")).to_contain_text(f"Tramo #{id_tramo}")
    p.get_by_role("link", name="Volver al mapa").click()
    p.wait_for_url(origen)
    expect(tramo).to_have_value(str(id_tramo))

    # Dos pestañas consultan la misma versión. La segunda no puede sobrescribir
    # la primera ni perder su borrador al traer el historial nuevo.
    otro = ctx.new_page()
    ir(otro, origen)
    for pagina, nombre in [(p, "A"), (otro, "B")]:
        boton(pagina, "Seguimiento").click()
        pagina.get_by_label("Responsable").fill(f"Turno {nombre}")
        pagina.get_by_label("Nota para el equipo").fill(f"Verificar el nivel en el puesto {nombre}")
    hora = p.get_by_label("Próxima revisión")
    hora.fill("2019-01-01T10:30")
    boton(p, "Iniciar seguimiento").click()
    expect(panel.get_by_role("alert")).to_contain_text("próxima revisión debe estar en el futuro")
    plazo = (datetime.now(ARGENTINA) + timedelta(hours=2)).replace(second=0, microsecond=0)
    hora.fill(plazo.isoformat(timespec="minutes")[:16])
    boton(p, "Iniciar seguimiento").click()
    expect(panel.get_by_text("Seguimiento guardado.")).to_be_visible()
    boton(otro, "Iniciar seguimiento").click()
    expect(otro.locator(".op-bitacora").get_by_role("alert")).to_contain_text("Otro operador")
    boton(otro, "Actualizar historial").click()
    expect(otro.get_by_text("Verificar el nivel en el puesto A", exact=True)).to_be_visible()
    expect(otro.get_by_label("Nota para el equipo")).to_have_value("Verificar el nivel en el puesto B")
    boton(otro, "Agregar nota").click()
    expect(otro.get_by_text("Seguimiento guardado.")).to_be_visible()
    otro.close()
    clave = f"t-24-{id_tramo}"
    url_api = f"/api/nucleo/seguimiento/{clave}"
    historia = api(p, url_api)["cambios"]
    assert [h["responsable"] for h in historia] == ["Turno B", "Turno A"]
    assert all(datetime.fromisoformat(h["revisar_en"]) == plazo for h in historia)
    assert api(p, f"{url_api}?antes={historia[0]['id']}")["cambios"] == historia[1:]
    api(p, f"{url_api}?antes=-1", 400)
    assert api(p, "/api/nucleo/situacion?provincia=Santa+Fe")["seguimiento"]["visibles"] == [clave]
    ir(p, "/seguimiento?buscar=puesto")
    fila = p.locator(".op-seguimiento")
    expect(fila).to_have_count(1)
    expect(fila).to_contain_text(f"Tramo #{id_tramo} · 24 h")
    boton(fila, "En seguimiento").click()
    fila.get_by_label("Responsable").fill("Turno B")
    fila.get_by_label("Cerrar el seguimiento").check()
    fila.get_by_label("Motivo del cierre").fill("Puesto verificado")
    boton(fila, "Registrar cierre").click()
    expect(fila).to_have_count(0)
    ir(p, "/seguimiento?lista=cerrados")
    expect(fila).to_contain_text("Puesto verificado")
    boton(fila, "Seguimiento").click()
    fila.get_by_label("Responsable").fill("Turno C")
    fila.get_by_label("Nota para el equipo").fill("Reabrir por lluvia")
    boton(fila, "Reabrir seguimiento").click()
    expect(fila).to_have_count(0)
    assert [h["abierto"] for h in api(p, url_api)["cambios"]] == [True, False, True, True]
    print("RN 33, segundo tramo, plazo en ART, dos guardias, historial, cierre y reapertura correctos.")


def responder(p, alerta, id_tramo):
    ir(p, f"/amenazas?ventana=24&aviso={alerta}")
    avisos = p.locator(".op-bandeja article")
    expect(avisos).to_have_count(1)
    expect(avisos).to_contain_text("RN33")
    boton(avisos, "Responder").click()
    avisos.get_by_label("Responsable").fill("Piloto 1")
    avisos.get_by_label("Decisión ante el aviso").select_option("demora")
    boton(avisos, "Guardar decisión").click()
    expect(boton(avisos, "Completar respuesta")).to_be_visible()
    assert api(p, "/api/alertas/pendientes?ventana=24")["sin_responder"] == 2
    boton(avisos, "Completar respuesta").click()
    avisos.get_by_label("Responsable").fill("Piloto 2")
    avisos.get_by_label("¿Qué pasó").select_option("corte_parcial")
    avisos.get_by_label("Tramo observado").select_option(str(id_tramo))
    avisos.get_by_label("Fenómeno observado").select_option("lluvia")
    avisos.get_by_label("Fuente de la observación").fill("Puesto de control simulado")
    avisos.get_by_label("Conozco la hora").check()
    hora = avisos.get_by_label("Desde (Argentina)")
    hora.fill("2099-01-01T10:30")
    guardar = boton(avisos, "Guardar decisión y observación")
    guardar.click()
    expect(avisos.get_by_role("alert")).to_contain_text("debe haber ocurrido")
    inicio = (datetime.now(ARGENTINA) - timedelta(minutes=6)).replace(second=0, microsecond=0)
    hora.fill(inicio.isoformat(timespec="minutes")[:16])
    avisos.get_by_label("Verifiqué").check()
    guardar.click()
    expect(boton(avisos, "Corregir respuesta")).to_be_visible()
    expect(avisos).to_contain_text("Inicio verificado")
    impacto = sql("SELECT id FROM impactos WHERE alerta_id IS NOT NULL")
    assert impacto.isdigit()
    boton(avisos, "Corregir respuesta").click()
    avisos.get_by_label("Responsable").fill("Piloto 3")
    avisos.get_by_label("¿Qué pasó").select_option("corte_total")
    expect(avisos.get_by_label("Tramo observado")).to_have_value(str(id_tramo))
    guardar.click()
    expect(avisos.locator(".op-registro")).to_contain_text("Piloto 3")
    avisos.get_by_text("Historial de respuestas", exact=True).click()
    expect(avisos.locator(".op-historial li")).to_have_count(3)
    fila = json.loads(sql("""SELECT row_to_json(i) FROM impactos i WHERE alerta_id IS NOT NULL"""))
    assert str(fila["id"]) == impacto and fila["consecuencia"] == "corte_total"
    assert fila["tramo_id"] == id_tramo and fila["inicio_confirmado"] and fila["tramo_confirmado"]
    assert datetime.fromisoformat(fila["observado_desde"]) == inicio
    print("Enlace de alerta, decisión, validación de hora y corrección sin duplicar la observación correctos.")


def reintentos(p, evento, fuente):
    for ruta, endpoint in [
        ("/fuentes", "instantanea"),
        (f"/eventos/{evento}", f"eventos/{evento}"),
        (f"/fuentes/{fuente}", f"fuentes/{fuente}"),
    ]:
        patron = "**/api/nucleo/" + endpoint
        p.route(patron, lambda r: r.fulfill(status=503, body="Sin servicio"))
        ir(p, ruta)
        reintentar = boton(p, "Reintentar").first
        expect(reintentar).to_be_visible()
        p.unroute(patron)
        reintentar.click()
        expect(p.locator("h1").first).to_be_visible()
        expect(reintentar).not_to_be_visible()
    ir(p, f"/eventos/{evento}")
    f = p.locator("form.op-dictamen")
    f.get_by_label("Responsable").fill("Piloto 4")
    f.get_by_label("Veredicto").select_option("correcto")
    motivo = f.get_by_label("Motivo y fuente")
    motivo.fill("Conservar texto tras actualización")
    with p.expect_response(f"**/api/nucleo/eventos/{evento}"):
        p.evaluate("window.dispatchEvent(new Event('focus'))")
    p.wait_for_load_state("networkidle")
    expect(motivo).to_have_value("Conservar texto tras actualización")
    print("Las fuentes y fichas recuperan la conexión y una renovación conserva el borrador.")


def revisar(p, rosario):
    sql("""INSERT INTO impactos(hecho_id,tramo_id,desde,hasta,fenomeno,consecuencia)
        SELECT e.id,r.id,now()-interval '2 hours',now()-interval '10 minutes','lluvia','precaucion'
          FROM red_vial r JOIN events e ON r.ruta=e.ruta
         WHERE e.localidad='Rosario' AND current_database()='observatorio_piloto'""")
    ir(p, "/revision")
    firmas = p.locator("form.op-dictamen").filter(has_text="Consecuencia observada")
    # La misma ruta pasa por Tucumán. El antecedente espurio del km 1280
    # sigue en el archivo pero sólo el de Rosario puede llegar a la firma.
    expect(firmas).to_have_count(1)
    assert sql("""SELECT r.km_desde::int FROM tramos_a_verificar v
                  JOIN red_vial r ON r.id=v.tramo_id""") == "330"
    f = firmas.first
    f.get_by_label("Responsable").fill("Piloto 4")
    f.get_by_label("Consecuencia observada").select_option("corte_parcial")
    f.get_by_label("Cómo se comprobó").fill("Observación de prueba")
    sql("""UPDATE events SET resumen=resumen||' (actualizado)'
           WHERE localidad='Rosario' AND current_database()='observatorio_piloto'""")
    boton(f, "Verificar este tramo").click()
    expect(f.get_by_role("alert")).to_contain_text("Otro operador")
    assert sql("SELECT count(*) FROM tramos_a_verificar") == "1"
    boton(f, "Actualizar versión").click()
    expect(f.get_by_role("alert")).to_contain_text("El parte cambió")
    expect(f.get_by_label("Cómo se comprobó")).to_have_value("Observación de prueba")
    boton(f, "Revisé los cambios, conservar borrador").click()
    boton(f, "Verificar este tramo").click()
    expect(firmas).to_have_count(0)
    assert sql("SELECT count(*) FROM tramos_a_verificar") == "0"
    assert sql("""SELECT count(*) FROM impactos i JOIN red_vial r ON r.id=i.tramo_id
                 WHERE r.ruta='RN9' AND r.km_desde=1280 AND i.verificado_en IS NULL""") == "1"
    ir(p, f"/eventos/{rosario}")
    expect(p.get_by_text("Santa Fe · km 330–340 · tramo #")).to_be_visible()
    f = p.locator("form.op-dictamen").first
    f.get_by_label("Responsable").fill("Piloto 4")
    f.get_by_label("Veredicto").select_option("correcto")
    f.get_by_label("Motivo y fuente").fill("Verificación piloto de publicación con conflicto")
    boton(f, "Guardar veredicto").click()
    expect(p.get_by_text("Revisiones del equipo", exact=True)).to_be_visible()
    expect(p.locator(".op-historial").first).to_contain_text("Piloto 4")
    # Una firma no resuelve por sí sola el desacuerdo de las fuentes.
    assert api(p, "/api/nucleo/situacion?buscar=Rosario")["casos"][0]["conflicto"]
    print("Firma por tramo y veredicto guardados sin ocultar el conflicto.")


def paginas(p):
    # Repetir avisos para probar el transporte, sin simular nuevos episodios
    # del motor. El aumento se hace al final, fuera del piloto de 21 casos.
    sql("""
        BEGIN;
        DO $$ BEGIN
          IF current_database() <> 'observatorio_piloto'
             OR NOT EXISTS (SELECT FROM sources WHERE clave='demo_piloto' AND activa)
             OR (SELECT count(*) FROM alertas) <> 3 THEN
            RAISE EXCEPTION 'Usar un piloto nuevo';
          END IF;
        END $$;
        WITH avisos AS (
            INSERT INTO alertas(clave,calculado_en,ventana_horas,estado,motivo,ruta,km_desde,
                km_hasta,provincias,fenomenos,roles,tramos,tramo_id,amenaza_id,probabilidad_max,
                desde,hasta,expira_en,forzada_por_cierre,version_reglas,cuerpo)
            SELECT 'paginacion-'||n,calculado_en,ventana_horas,estado,motivo,ruta,km_desde,
                   km_hasta,provincias,fenomenos,roles,tramos,tramo_id,amenaza_id,probabilidad_max,
                   desde,hasta,expira_en,forzada_por_cierre,version_reglas,cuerpo
              FROM alertas CROSS JOIN generate_series(1,21) n WHERE ruta='RN7'
              RETURNING id,amenaza_id,tramo_id
        )
        INSERT INTO alerta_amenaza(alerta_id,amenaza_id,tramo_id)
        SELECT id,amenaza_id,tramo_id FROM avisos;

        INSERT INTO events(clave_estable,tipo,ruta,localidad,provincia,resumen,severidad,confianza,estado)
        SELECT 'paginacion-'||n,'obra','RN9','Rosario','Santa Fe','Prueba de página '||n,
               'media',0.4,'dudoso' FROM generate_series(1,101) n;
        COMMIT;
    """)
    url = "/api/alertas/pendientes?ventana=24&pagina="
    a, b = [api(p, url+str(i)) for i in [1, 2]]
    api(p, url+"0", 400)
    assert a["hay_mas"] and not b["hay_mas"]
    assert a["sin_responder"] == b["sin_responder"] == 23
    assert len(a["alertas"]) == 20 and len(b["alertas"]) == 3
    assert len({q["id"] for q in a["alertas"] + b["alertas"]}) == 23
    ir(p, "/amenazas?ventana=24&alertas=pendientes")
    avisos = p.locator(".op-bandeja article")
    expect(avisos).to_have_count(15)
    primera = set(avisos.evaluate_all("els => els.map(el => el.id)"))
    p.get_by_role("navigation", name="Páginas de alertas").get_by_text("Siguiente").click()
    expect(avisos).to_have_count(8)
    segunda = set(avisos.evaluate_all("els => els.map(el => el.id)"))
    assert not primera & segunda
    assert primera | segunda == {f"alerta-{q['id']}" for q in a["alertas"] + b["alertas"]}
    ir(p, "/revision")
    nav = p.get_by_role("navigation", name="Páginas de revisión")
    expect(nav).to_contain_text("Página 1 de 2")
    nav.get_by_text("Siguiente").click()
    expect(nav).to_contain_text("Página 2 de 2")
    print("23 avisos pendientes sin duplicados, con páginas de 15 en web y 20 en API. Revisión supera 100 partes.")


def piloto(ctx, p):
    ingreso = api(p, "/api/nucleo/situacion")
    if not ingreso["simulacion"] or ingreso["total"] != 21 or ingreso["seguimiento"]["abiertos"]:
        raise RuntimeError("Hace falta un piloto recién cargado")
    datos = json.loads(sql("""SELECT json_build_object(
        'hora',(SELECT calculado_en FROM amenazas WHERE ventana_horas=24 LIMIT 1),
        'tramo',(SELECT id FROM red_vial WHERE ruta='RN33' AND km_desde=760),
        'alerta',(SELECT id FROM alertas WHERE ruta='RN33'),
        'fuente',(SELECT id FROM sources WHERE clave='demo_piloto' AND activa),
        'iniciado',EXISTS(SELECT FROM seguimiento_cambios) OR EXISTS(SELECT FROM alerta_respuestas)
    )"""))
    casos = {c["localidad"]: c for c in ingreso["casos"] if c.get("evento_id")}
    estimacion, = [c for c in ingreso["casos"] if c["ruta"] == "RN33"]
    if (datos["iniciado"] or not datos["fuente"] or datos["tramo"] not in estimacion["tramos"]
            or datetime.fromisoformat(datos["hora"]) != datetime.fromisoformat(estimacion["evaluado_en"])):
        raise RuntimeError("El servidor debe usar el mismo piloto nuevo que DATABASE_URL")
    bitacora(ctx, p, estimacion["id"], datos["tramo"])
    responder(p, datos["alerta"], datos["tramo"])
    reintentos(p, casos["Clorinda"]["evento_id"], datos["fuente"])
    revisar(p, casos["Rosario"]["evento_id"])
    paginas(p)


def recorrido(p):
    e = json.loads(sql("""SELECT json_build_object('id',id,'texto',resumen)
        FROM events WHERE estado='desmentido' AND ruta='RN9' AND resumen LIKE '%km 335 prueba %'"""))
    marca = re.search(r"prueba ([0-9a-f]{32})", e["texto"])
    detalle = api(p, "/api/nucleo/eventos/" + str(e["id"]))
    if not marca or marca[1] not in json.dumps(detalle["observaciones"]):
        raise RuntimeError("La web debe apuntar a la misma base que recorrido.py")
    ir(p, "/amenazas?ventana=24&alertas=historico")
    a = p.get_by_role("article").filter(has_text="RN9")
    expect(a).to_have_count(1)
    expect(a).to_contain_text("Aviso histórico")
    boton(a, "Responder").click()
    a.get_by_label("Responsable").fill("Piloto turno A")
    a.get_by_label("Decisión ante el aviso").select_option("demora")
    a.get_by_label("¿Qué pasó").select_option("corte_total")
    a.get_by_label("Tramo observado").select_option(index=1)
    a.get_by_label("Fenómeno observado").select_option("reporte_vial")
    a.get_by_label("Fuente de la observación").fill("Control simulado sin hora")
    boton(a, "Guardar decisión y observación").click()
    expect(boton(a, "Corregir respuesta")).to_be_visible()
    expect(a).to_contain_text("Hora desconocida")
    ir(p, "/revision")
    f = p.locator("form.op-dictamen").filter(has_text="Llegó otro parte después del descarte")
    f.get_by_label("Responsable").fill("Piloto 4")
    f.get_by_label("Veredicto").select_option("reabrir")
    f.get_by_label("Motivo y fuente").fill("Nuevo documento del ensayo")
    boton(f, "Guardar veredicto").click()
    expect(f).to_have_count(0)
    assert sql("SELECT count(*) FROM revision_partes WHERE resuelta_en IS NULL") == "0"
    assert sql("SELECT estado FROM events WHERE ruta='RN9'") != "desmentido"
    print("RN 9, observación sin hora y reapertura por un documento renovado correctas.")


def entrega(p):
    fuente = sql("SELECT id FROM fuentes_nucleo WHERE clave='smn_cap' AND estado_datos='incompleta'")
    assert fuente.isdecimal(), fuente
    for ancho in [1366, 390]:
        p.set_viewport_size({"width": ancho, "height": 865})
        ir(p, f"/fuentes/{fuente}")
        p.wait_for_load_state("networkidle")
        zona = p.get_by_role("region", name="Calidad de la entrega")
        expect(zona).to_contain_text("Entrega parcial")
        expect(zona).to_contain_text("El proveedor limitó la descarga (429)")
        expect(zona.get_by_role("time")).to_contain_text("ART")
        for nombre, valor in [
            ("Documentos recibidos", "1 de 3"), ("Registros útiles", "1"),
            ("Enlaces repetidos", "1"), ("Descargas fallidas", "1"), ("Por descargar", "1"),
        ]:
            expect(zona.locator("dt", has_text=nombre).locator("+ dd")).to_have_text(valor)
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    print("Entrega parcial y hora de pausa verificadas en la ficha móvil y de escritorio.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("escenario", choices=["recorrido", "piloto", "entrega"])
    parser.add_argument("--puerto", type=int)
    args = parser.parse_args()
    es_piloto = args.escenario == "piloto"
    comprobar_destino("observatorio_piloto" if es_piloto else "observatorio_e2e")
    puerto = args.puerto or (36220 if es_piloto else 36219)
    errores = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        ctx = browser.new_context(base_url=f"http://127.0.0.1:{puerto}",
                                  locale="es-AR", timezone_id="America/Argentina/Buenos_Aires")
        ctx.set_default_timeout(12000)
        ctx.on("page", lambda pagina: pagina.on("pageerror", lambda exc: errores.append(str(exc))))
        ctx.route("https://tile.openstreetmap.org/**", lambda r: r.abort())
        p = ctx.new_page()
        if args.escenario == "entrega":
            entrega(p)
        elif es_piloto:
            piloto(ctx, p)
        else:
            recorrido(p)
        assert not errores, errores
        browser.close()


if __name__ == "__main__":
    main()
