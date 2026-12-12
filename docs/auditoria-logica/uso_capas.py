"""Lecturas de playas, archivos del visor y equipos sin aceleración gráfica.

Se ejecuta desde uso.py sobre la muestra local de guardia.
"""
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from playwright.sync_api import expect

from turno import api, boton, comprobar_destino, ir, sql


def abrir(p, ruta):
    ir(p, ruta)
    p.wait_for_load_state("networkidle")


def preparar(p):
    comprobar_destino("observatorio_piloto")
    assert api(p, "/api/nucleo/situacion")["simulacion"]
    assert sql("SELECT count(*) FROM aparcaderos") == "0"
    assert sql("SELECT count(*) FROM capas_usuario") == "0"
    assert api(p, "/api/nucleo/explorer3d/capas")["capas"] == []
    sql("""
        INSERT INTO aparcaderos(capa,id_externo,nombre,provincia,ruta,km,capacidad,aparcados,libre,actualizado)
        VALUES ('mendoza','guardia-qa-1','Playa Centro','Mendoza','RN7',9.2,100,35,65,now()-interval '30 min'),
               ('neuquen','guardia-qa-2','Playa sin fecha','Neuquén','RN22',110,400,120,280,null),
               ('mendoza','guardia-qa-3','Playa histórica','Mendoza','RN7',50,100,90,10,now()-interval '14 days'),
               ('mendoza','guardia-qa-4','Sin capacidad declarada','Mendoza','RN7',43,null,null,null,now()-interval '16 days'),
               ('mendoza','guardia-qa-5','Fecha a verificar','Mendoza','RN7',90,80,40,40,now()+interval '1 month'),
               ('mendoza','guardia-qa-6','Conteos inconsistentes','Mendoza','RN40',100,110,110,90,now()-interval '30 min')
    """)


def cargar_archivo(p):
    url = "/api/nucleo/explorer3d/capas"
    marca = str(uuid4())
    nombre = "recorrido-" + marca + ".kml"
    kml = (f'<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2">'
           f'<Document><Placemark><name>{marca}</name><Point><coordinates>-62.45,-34.23,0</coordinates></Point></Placemark>'
           '<Placemark><Point><coordinates>,-34.2</coordinates></Point></Placemark>'
           '<Placemark><LineString><coordinates>-63,-35 -63,-35</coordinates></LineString></Placemark>'
           '</Document></kml>').encode()
    mime = "application/vnd.google-earth.kml+xml"
    archivo = {"name": nombre, "mimeType": mime, "buffer": kml}
    abrir(p, "/explorador-3d")
    campo = p.locator("aside input[type=file]")
    with p.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(url)) as creado:
        campo.set_input_files(archivo)
    assert creado.value.status == 201
    capa = creado.value.json()["capa"]
    assert capa["cantidad"] == 1 and capa["descartados"] == 2, capa
    assert str(capa["id"]) == sql(f"SELECT id FROM capas_usuario WHERE nombre='{nombre}'")
    with p.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(url)) as duplicado:
        campo.set_input_files(archivo)
    assert duplicado.value.json()["ya_existia"]
    assert len(api(p, url)["capas"]) == 1
    assert p.request.post(url, multipart={"archivo": dict(archivo, buffer=b"<kml>")}).status == 422
    kmz = BytesIO()
    with ZipFile(kmz, "w") as zip:
        zip.writestr("doc.kml", kml)
    otro = p.request.post(url, multipart={"archivo": {
        "name": "prueba.kmz", "mimeType": "application/vnd.google-earth.kmz", "buffer": kmz.getvalue(),
    }})
    assert otro.status == 201 and otro.json()["capa"]["formato"] == "kmz"
    return nombre, capa["id"]


def playas(p):
    abrir(p, "/aparcaderos")
    titulo = p.get_by_role("heading", level=2).filter(has_text="lectura reciente")
    expect(titulo).to_contain_text("6 playas · 1 con lectura reciente")
    lista = p.get_by_role("list", name="Lecturas por playa")
    expect(lista.get_by_role("listitem")).to_have_count(6)
    expect(lista).to_contain_text("Revisar · Fecha futura")
    expect(lista).to_contain_text("Aparcados y libres no suman la capacidad")
    expect(lista).to_contain_text("sin fecha de actualización")
    expect(lista).to_contain_text("sin actualizar hace 14 días")
    expect(lista).not_to_contain_text("actualizado hace 0 min")
    campo = p.get_by_label("Ruta, playa o provincia")
    estado = p.get_by_role("combobox", name="Lecturas", exact=True)
    for texto, lectura, cantidad in [("rn 07", "reciente", 1), ("", "revisar", 3), ("NEUQUEN", "", 1), ("rn-7", "", 4)]:
        campo.fill(texto)
        estado.select_option(lectura)
        boton(p, "Filtrar").click()
        expect(lista.get_by_role("listitem")).to_have_count(cantidad)
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    campo.fill("Ninguna")
    boton(p, "Filtrar").click()
    expect(p.get_by_text("Ninguna playa coincide con estos filtros")).to_be_visible()
    p.get_by_role("link", name="Limpiar filtros").click()
    expect(titulo).to_contain_text("6 playas")
    p.set_viewport_size({"width": 1280, "height": 780})
    tabla = p.get_by_role("table", name="Lecturas por playa")
    expect(tabla.get_by_role("row")).to_have_count(7)
    assert tabla.evaluate("e=>e.parentElement.tabIndex") == 0
    print("Búsqueda, consistencia y antigüedad de las playas verificadas en dos tamaños.")


def capas_3d(p, archivo, id_capa):
    p.set_viewport_size({"width": 390, "height": 800})
    abrir(p, "/explorador-3d")
    panel = p.get_by_role("dialog")
    boton(p, "Capas").click()
    espacio = p.get_by_role("checkbox", name="Mostrar " + archivo)
    expect(espacio).to_be_checked()
    assert panel.locator('[id]').evaluate_all('els=>els.every(e=>document.querySelectorAll("#"+CSS.escape(e.id)).length===1)')
    base = "/api/nucleo/explorer3d/capas"
    ruta = f"{base}/{id_capa}"

    def visible():
        return next(t["visible"] for t in api(p, base)["capas"] if t["id"] == id_capa)

    assert visible()
    p.route("**" + ruta, lambda r: r.fulfill(status=503, json={}) if r.request.method == "PATCH" else r.continue_(), times=1)
    espacio.click()
    expect(panel.get_by_role("alert").filter(has_text="visibilidad")).to_be_visible()
    assert visible()
    expect(espacio).to_be_checked()
    with p.expect_response(lambda r: r.request.method == "PATCH") as res:
        espacio.click()
    assert res.value.ok and not res.value.request.post_data_json["visible"]
    expect(espacio).not_to_be_checked()
    assert not visible()
    descargas = []
    p.on("request", lambda r: descargas.append(r.url) if r.url.endswith(ruta) and r.method == "GET" else None)
    abrir(p, "/explorador-3d")
    boton(p, "Capas").click()
    expect(espacio).not_to_be_checked()
    assert not descargas, descargas
    p.route("**" + ruta, lambda r: r.fulfill(status=503, json={}) if r.request.method == "GET" else r.continue_(), times=2)
    espacio.click()
    expect(espacio).to_be_checked()
    assert visible()
    boton(panel, "Reintentar dibujo").click()
    expect(panel.get_by_text("Dibujando capa…")).to_have_count(0, timeout=14000)
    expect(boton(panel, "Reintentar dibujo")).not_to_be_visible()
    assert len(descargas) == 2, descargas
    boton(panel, "Encuadrar " + archivo).click()
    boton(panel, "Eliminar " + archivo).click()
    expect(panel).to_contain_text("No se puede deshacer")
    boton(panel, "Cancelar").click()
    assert visible()
    print("La capa 3D conserva su visibilidad al volver a entrar, admite reintentos y pide confirmar el borrado.")
    boton(panel, "Eliminar " + archivo).click()
    with p.expect_response(lambda r: r.request.method == "DELETE" and r.url.endswith(ruta)) as eliminado:
        boton(panel, "Eliminar capa").click()
    assert eliminado.value.ok
    expect(espacio).to_have_count(0)
    assert p.request.get(ruta).status == 404
    assert len(api(p, base)["capas"]) == 1


def sin_aceleracion(pw, puerto):
    navegador = pw.chromium.launch(args=["--disable-webgl", "--disable-gpu"])
    p = navegador.new_page(base_url=f"http://127.0.0.1:{puerto}", viewport={"width": 390, "height": 810})
    p.route("https://**", lambda r: r.abort())
    for ruta in ["/explorador-3d", "/carga", "/mapa?modo=activos", "/eventos/1"]:
        abrir(p, ruta)
        expect(p.get_by_role("alert").filter(has_text="WebGL2")).to_be_visible()
        expect(p.get_by_role("heading", level=1)).to_be_attached()
        if ruta.startswith("/mapa"):
            boton(p.get_by_role("group", name="Vista de partes"), "Lista").click()
            expect(p.locator("[data-evento-id]").first).to_be_visible()
        if ruta == "/carga":
            p.get_by_role("tab", name="Coordenadas", exact=True).click()
            p.locator("#carga-ubicacion-lat").fill("-32.94")
            p.locator("#carga-ubicacion-lng").fill("-60.73")
            boton(p, "Ubicar").click()
            expect(p.locator("#carga-descripcion")).to_be_editable()
    abrir(p, "/")
    expect(p.get_by_role("heading", name="Situación vial")).to_be_attached()
    navegador.close()
    print("Portada, ficha, carga y lista disponibles sin WebGL. El visor 3D ofrece volver al mapa nacional.")


def revisar_capas(p):
    preparar(p)
    p.set_viewport_size({"width": 320, "height": 710})
    playas(p)
    nombre, id_capa = cargar_archivo(p)
    capas_3d(p, nombre, id_capa)
