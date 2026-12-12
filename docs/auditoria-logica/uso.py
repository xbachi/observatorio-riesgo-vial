"""Prueba de uso tras la guardia del piloto local. Modifica sólo la muestra desechable."""
import argparse
from datetime import datetime, timedelta, timezone
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from turno import ARGENTINA, api, boton, comprobar_destino, ir, sql
from uso_capas import revisar_capas, sin_aceleracion


def abrir(p, ruta):
    ir(p, ruta)
    p.wait_for_load_state("networkidle")


def comprobar_mapa(p):
    mapa = p.locator("canvas.maplibregl-canvas")
    expect(mapa).to_be_visible()
    caja = mapa.bounding_box()
    assert caja["width"] > 260 and caja["height"] >= 250, caja
    p.wait_for_function("() => document.querySelector('canvas.maplibregl-canvas').clientWidth > 260")
    return mapa


def mapa_movil(p):
    abrir(p, "/mapa?modo=activos")
    comprobar_mapa(p)
    vistas = p.get_by_role("group", name="Vista de partes")
    boton(vistas, "Lista").click()
    campo = p.get_by_placeholder("Buscar ruta, localidad o número…")
    campo.fill("rn 7")
    fila = p.locator("[data-evento-id]").first
    expect(fila).to_contain_text("RN7")
    fila.click()
    detalle = p.get_by_role("dialog")
    expect(detalle).to_contain_text("RN7")
    boton(detalle, "Cerrar panel").click()
    expect(detalle).not_to_be_visible()
    boton(vistas, "Mapa").click()
    comprobar_mapa(p)
    boton(vistas, "Lista").click()
    expect(campo).to_have_value("rn 7")
    boton(p, "Riesgo a 24 h").click()
    expect(p.get_by_role("main")).to_contain_text("Cierres oficiales")
    assert "seleccionado" not in p.url
    comprobar_mapa(p)
    print("Mapa y lista a 390 px, selección, filtros y origen del riesgo.")


def carga_movil(p):
    p.set_viewport_size({"width": 320, "height": 700})
    abrir(p, "/carga")
    p.get_by_text("Evento confirmado", exact=True).first.click()
    p.locator("#carga-tipo").click()
    p.get_by_role("option", name="Corte parcial", exact=True).click()
    mapa = comprobar_mapa(p)
    mapa.scroll_into_view_if_needed()
    mapa.click(position={"x": 118, "y": 123})
    panel = p.get_by_role("tabpanel").first
    expect(panel).to_contain_text("Lat.")
    pin = panel.inner_text()
    texto = p.locator("#carga-descripcion")
    texto.fill(f"Ejercicio de revisión de uso {uuid4()}x")
    texto.press("Backspace")
    assert panel.inner_text() == pin
    tabs = p.get_by_role("tab")
    expect(tabs).to_have_count(6)
    assert tabs.evaluate_all("ts=>ts.every(t=>{const b=t.getBoundingClientRect();return b.x>=0&&b.right<=innerWidth})")
    p.get_by_role("tab", name="Línea", exact=True).click()
    mapa.click(position={"x": 95, "y": 158})
    mapa.dblclick(position={"x": 130, "y": 165})
    expect(panel.get_by_role("listitem")).to_have_count(2)
    p.get_by_role("tab", name="Coordenadas", exact=True).click()
    boton(p, "Ubicar").click()
    expect(panel.get_by_role("alert")).to_contain_text("latitud")
    lat = p.locator("#carga-ubicacion-lat")
    lat.fill("-32.94")
    p.locator("#carga-ubicacion-lng").fill("-60.73")
    boton(p, "Ubicar").click()
    lat.fill("-33.84")
    expect(panel).to_contain_text("Pulsá Ubicar")
    inicio = (datetime.now(ARGENTINA) - timedelta(minutes=45)).replace(second=0, microsecond=0)
    p.locator("#carga-ocurrido-desde").fill(inicio.strftime("%Y-%m-%dT%H:%M"))
    p.get_by_text("Operador interno", exact=True).first.click()
    p.locator("#carga-origen-nombre").fill("Ensayo de interfaz")
    p.locator("#carga-cargado-por").fill("Guardia de prueba")
    enviar = p.locator("form:has(#carga-descripcion) button[type=submit]").last
    enviar.click()
    expect(p.locator("#carga-ubicacion-error")).to_be_visible()
    boton(p, "Ubicar").click()
    p.locator("#carga-adjunto-archivo").set_input_files({
        "name": "referencia.pdf", "mimeType": "application/pdf", "buffer": b"piloto",
    })
    p.locator("#carga-adjunto-texto").fill("Constancia del operador")
    enviar.click()
    expect(p.get_by_role("alert").filter(has_text="evidencia sin agregar")).to_be_visible()
    p.locator("#carga-adjunto-texto").locator("..").get_by_role("button", name="Agregar").click()
    with p.expect_response("**/api/nucleo/cargas") as resultado:
        enviar.click()
    r = resultado.value
    assert r.ok, r.status
    datos = r.request.post_data_json
    assert datos["ubicacion"]["coordenadas"] == [-60.73, -33.84]
    assert datetime.fromisoformat(datos["ocurrido_desde"].replace("Z", "+00:00")) == inicio.astimezone(timezone.utc)
    creado = r.json()
    adjuntos = creado["documento"]["metadatos"]["evidencia"]
    assert adjuntos[0]["url"] is None and adjuntos[0]["tamano_bytes"] == 6
    assert adjuntos[1]["texto"] == "Constancia del operador"
    expect(enviar).to_have_count(0)
    expect(p.get_by_role("link", name="Ver en el mapa")).to_have_attribute(
        "href", f"/mapa?modo=activos&seleccionado={creado['evento']['id']}")
    boton(p, "Cargar otra").click()
    p.get_by_role("tab", name="Coordenadas", exact=True).click()
    expect(lat).to_have_value("")
    assert p.request.post("/api/nucleo/cargas", data=datos).status == 409
    misma = {**datos, "ubicacion": {**datos["ubicacion"], "otro": "ignorar"}}
    assert p.request.post("/api/nucleo/cargas", data=misma).status == 409
    for cambio, situacion, vigente in [
        ({"ocurrido_hasta": (inicio + timedelta(minutes=5)).isoformat()}, "VENCIDO", False),
        ({"ocurrido_desde": (inicio + timedelta(days=1)).isoformat()}, "PRONOSTICADO", True),
        ({"ubicacion": {"modo": "localidad", "localidad": "Rosario", "provincia": "Santa Fe"}}, "ACTIVO", True),
    ]:
        respuesta = p.request.post("/api/nucleo/cargas", data={**datos, **cambio})
        assert respuesta.ok, respuesta.status
        evento = respuesta.json()["evento"]
        assert evento["situacion"] == situacion and evento["vigente"] == vigente, evento
        if situacion == "PRONOSTICADO":
            assert evento["naturaleza_ventana"] == "anunciada"
        if "ubicacion" in cambio:
            assert not evento["geom_derivada"] and evento["geom"] is None
    for cambio in [
        {"ubicacion": {"modo": "pin", "coordenadas": [None, None]}},
        {"ubicacion": {"modo": "linea", "coordenadas": [[-60, -35], [-60, -35]]}},
        {"ubicacion": {"modo": "poligono", "anillo": [[-61, -32], [-60, -33], [-61, -33], [-60, -32]]}},
        {"ocurrido_desde": "2026-02-31T12:00:00Z"},
        {"ocurrido_hasta": "2000-01-01T10:00:00Z"},
        {"origen": {**datos["origen"], "url": "sin enlace"}},
        {"clase": "prediccion"},
    ]:
        res = p.request.post("/api/nucleo/cargas", data={**datos, **cambio})
        assert res.status == 400, (cambio, res.status)
    for ruta in ["documentos", "raw"]:
        abrir(p, f"/{ruta}/{creado['documento']['id']}")
        region = p.get_by_role("region", name="Evidencia manual")
        for literal in ["Constancia del operador", "referencia.pdf", "6 bytes", "Guardia de prueba", "Ensayo de interfaz"]:
            expect(region).to_contain_text(literal)
        assert p.locator("main").evaluate("e => e.scrollWidth <= e.clientWidth")
        if ruta == "documentos":
            p.evaluate("Object.defineProperty(navigator,'clipboard',{value:undefined})")
            boton(p, "Copiar hash").click()
            expect(p.get_by_text("El navegador bloqueó", exact=False)).to_be_visible()
            assert p.get_by_label("Hash del documento").evaluate("i=>i.selectionEnd-i.selectionStart") == 64
    print("Carga en Madrid con hora argentina y 320 px. Pin, doble clic, coordenadas, evidencia y repetición.")


def poblar(p):
    # La marca aleatoria demuestra que la web local usa la misma base que psql.
    marca = "ensayo-" + str(uuid4())
    muestra = sql(f"""
        BEGIN;
        DO $$ BEGIN
          IF current_database() <> 'observatorio_piloto'
             OR NOT EXISTS (SELECT FROM sources WHERE clave='demo_piloto' AND activa)
             OR EXISTS (SELECT FROM events WHERE clave_estable LIKE 'guardia-uso-%') THEN
            RAISE EXCEPTION 'Usar un piloto nuevo';
          END IF;
        END $$;
        INSERT INTO events(clave_estable,tipo,ruta,localidad,provincia,resumen,severidad,confianza,estado,
                           ocurrido_desde,ultima_actualizacion)
        SELECT 'guardia-uso-'||n,'obra','RN999','Córdoba','Córdoba','{marca} '||n,'media',0.4,'dudoso',
               '2026-05-01 10:17:44.543-03', '2026-05-01 23:59:59.999-03'
          FROM generate_series(1,205) n;
        SELECT id FROM events WHERE clave_estable LIKE 'guardia-uso-%' ORDER BY id DESC;
        COMMIT;
    """)
    ids = list(map(int, muestra.splitlines()))
    assert len(ids) == 205 and marca in api(p, f"/api/nucleo/eventos/{ids[0]}")["evento"]["resumen"]
    return ids


def partes(p, ids):
    consulta = "ruta=rn+9&provincia=cordoba&desde=2026-05-01&hasta=2026-05-01"
    abrir(p, f"/feed?{consulta}")
    p.locator("input[name=ruta]").fill("rn-0999")
    boton(p, "Filtrar").click()
    resultados = p.locator("#partes")
    expect(resultados).to_contain_text("1–50 de 205 partes")
    nav = p.get_by_role("navigation", name="Páginas de partes, arriba")
    controles = resultados.get_by_role("button", name=re.compile("Ver detalle del parte"))
    recibidos = []
    for pagina in range(1, 6):
        expect(nav).to_contain_text(f"Página {pagina} de 5")
        botones = controles.evaluate_all("a=>a.map(e=>e.getAttribute('aria-label'))")
        recibidos.extend(int(re.search(r"#(\d+)", b)[1]) for b in botones)
        if pagina < 5:
            nav.get_by_text("Siguiente").click()
    assert ids == recibidos
    p.route("**/api/eventos/*", lambda r: r.fulfill(status=503, json={}), times=1)
    controles.first.focus()
    controles.first.press("Enter")
    dialogo = p.get_by_role("dialog")
    boton(dialogo, "Reintentar").click()
    expect(dialogo.get_by_role("link", name="Abrir ficha completa")).to_have_attribute("href", f"/eventos/{ids[-5]}")
    p.keyboard.press("Escape")
    expect(dialogo).not_to_be_visible()
    expect(controles.first).to_be_focused()
    abrir(p, "/feed?ruta=RN+999&pagina=99999")
    expect(nav).to_contain_text("Página 5 de 5")
    abrir(p, "/feed?ruta=RN999&provincia=Neuquen")
    expect(resultados).to_contain_text("No hay coincidencias con estos filtros")
    abrir(p, "/feed?desde=2026-02-31&confianza=Infinity")
    expect(resultados.get_by_role("alert")).to_contain_text("fechas inválidas")
    abrir(p, "/feed?desde=2026-02-20&hasta=2026-01-30")
    expect(resultados.get_by_role("alert")).to_contain_text("posterior")
    print("205 partes sin omisiones ni repetidos en cinco páginas. Fechas, ruta y provincia, teclado y reintento.")


def editar(p, ids):
    origen, destino = ids[:2]
    base = f"/api/nucleo/eventos/{origen}"
    abrir(p, f"/eventos/{origen}")
    antes = api(p, base)["evento"]
    boton(p, "Editar parte").click()
    dialogo = p.get_by_role("dialog")
    expect(dialogo.locator("#edicion-ocurrido-desde")).to_have_value("2026-05-01T10:17")
    dialogo.locator("#edicion-actor").fill("Operador de ensayo")
    nota = "Prueba de edición durante una actualización"
    resumen = dialogo.locator("#edicion-resumen")
    resumen.fill(nota)
    p.route("**"+base+"/editar", lambda r: r.fulfill(status=503, json={"error": "Fallo de ensayo"}), times=1)
    boton(dialogo, "Guardar").click()
    expect(dialogo.get_by_role("alert")).to_contain_text("Fallo de ensayo")
    with p.expect_response("**"+base):
        p.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(resumen).to_have_value(nota)
    with p.expect_response("**"+base+"/editar") as guardado:
        boton(dialogo, "Guardar").click()
    r = guardado.value
    assert r.ok
    enviado = r.request.post_data_json
    assert enviado["cambios"] == {"resumen": nota}
    assert p.request.post(base+"/editar", data=enviado).status == 409
    despues = api(p, base)["evento"]
    assert antes["ocurrido_desde"] == despues["ocurrido_desde"]
    assert despues["intervenciones"][0]["actor"] == "Operador de ensayo"
    firma = dict(enviado["firma"], version=despues["version_revision"])
    for cambio in ({"tipo": "inexistente"}, {"km_desde": -1}, {"ocurrido_hasta": "2025-01-01T10:00:00Z"}):
        assert p.request.post(base+"/editar", data={"cambios": cambio, "firma": firma}).status == 400
    expect(dialogo).not_to_be_visible()
    boton(p, "Combinar partes").click()
    buscador = dialogo.get_by_label("Buscar evento destino")
    buscador.fill(str(destino))
    dialogo.get_by_role("button", pressed=False).first.click()
    buscador.fill("Otra búsqueda")
    expect(boton(dialogo, "Elegí un destino")).to_be_disabled()
    buscador.fill(str(destino))
    dialogo.get_by_role("button", pressed=False).first.click()
    dialogo.locator("#combinar-actor").fill("Guardia de ensayo")
    datos = {"idDestino": destino, "firma": dict(firma, versionDestino="0"*32)}
    assert p.request.post(base+"/combinar", data=datos).status == 409
    with p.expect_response("**"+base+"/combinar") as combinado:
        boton(dialogo, f"Combinar en #{destino}").click()
    assert combinado.value.ok
    assert api(p, base)["evento"]["estado"] == "desmentido"
    print("La edición respeta los segundos, los fallos no pierden el borrador y se comprueban las dos versiones al combinar.")


def formularios(p, ctx):
    abrir(p, "/revision")
    ficha = p.locator("form.op-dictamen").filter(has_text="Veredicto").first
    ficha.get_by_label("Responsable").fill("Revisión simulada")
    ficha.get_by_label("Veredicto").select_option("correcto")
    ficha.locator("textarea").fill("Prueba de sesión vencida")
    p.route("**/revision*", lambda r: r.fulfill(status=401, json={}) if r.request.method == "POST" else r.continue_())
    p.route("**/api/nucleo/sesion", lambda r: r.fulfill(status=401), times=1)
    boton(ficha, "Guardar veredicto").click()
    expect(ficha.get_by_role("alert")).to_contain_text("La sesión venció")
    expect(ficha.locator("textarea")).to_have_value("Prueba de sesión vencida")
    expect(ficha.get_by_role("link", name="Ingresar en otra pestaña")).to_have_attribute("target", "_blank")
    p.unroute("**/revision*")

    alerta = int(sql("SELECT id FROM alertas WHERE ruta='RN3'"))
    otra = ctx.new_page()
    primera, segunda = [pagina.locator(".op-bandeja article") for pagina in (p, otra)]
    for pagina, aviso, turno in [(p, primera, "A"), (otra, segunda, "B")]:
        abrir(pagina, f"/amenazas?ventana=24&aviso={alerta}")
        boton(aviso, "Responder").click()
        aviso.get_by_label("Responsable").fill(f"Revisión {turno}")
        aviso.get_by_label("Decisión ante el aviso").select_option("demora")
        aviso.get_by_label("Nota de la decisión").fill(f"Nota de control {turno}")
    boton(primera, "Guardar decisión").click()
    expect(primera.get_by_text("Decisión guardada.", exact=True)).to_be_visible()
    guardar = boton(segunda, "Guardar decisión")
    guardar.click()
    expect(segunda.get_by_role("alert")).to_contain_text("Otro operador")
    boton(segunda, "Actualizar ficha").click()
    expect(segunda.get_by_role("alert")).to_contain_text("Otra guardia")
    expect(segunda.get_by_label("Responsable")).to_have_value("Revisión B")
    expect(segunda.get_by_label("Nota de la decisión")).to_have_value("Nota de control B")
    expect(guardar).to_be_disabled()
    boton(segunda, "Revisé los cambios, conservar borrador").click()
    guardar.click()
    expect(segunda.get_by_text("Decisión guardada.", exact=True)).to_be_visible()
    otra.close()
    print("Borradores del dictamen con sesión vencida y del aviso al corregir en dos pestañas.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36220)
    puerto = parser.parse_args().puerto
    comprobar_destino("observatorio_piloto")
    assert 1024 <= puerto <= 65535
    errores = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        ctx = browser.new_context(base_url=f"http://127.0.0.1:{puerto}",
                                  locale="es-AR", timezone_id="Europe/Madrid",
                                  reduced_motion="reduce", viewport={"width": 390, "height": 844})
        ctx.route("https://**", lambda r: r.abort())
        ctx.set_default_timeout(12000)
        p = ctx.new_page()
        p.on("pageerror", lambda exc: errores.append(str(exc)))
        p.on("console", lambda m: errores.append(m.text) if "[mapa-nucleo]" in m.text else None)
        assert api(p, "/api/nucleo/situacion").get("simulacion") is True
        for ruta in ["eventos", "nucleo/fuentes", "nucleo/documentos", "nucleo/eventos", "nucleo/explorer3d/capas"]:
            for valor in ["1.5", "2e1", "0", "Infinity", "9007199254740992"]:
                api(p, f"/api/{ruta}/{valor}", 400)
        mapa_movil(p)
        ids = poblar(p)
        carga_movil(p)
        p.set_viewport_size({"width": 1366, "height": 820})
        partes(p, ids)
        editar(p, ids)
        formularios(p, ctx)
        abrir(p, "/resumen")
        expect(p.get_by_role("heading", name="Resumen", exact=True)).to_be_visible()
        revisar_capas(p)
        assert not errores, errores
        browser.close()
        sin_aceleracion(pw, puerto)


if __name__ == "__main__":
    main()
