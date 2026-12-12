"""Continuación de proveedor.py en la misma base efímera. Solo datos del ensayo."""
import argparse

from playwright.sync_api import expect, sync_playwright
from turno import api, boton, comprobar_destino, ir, sql


def preparar():
    comprobar_destino("observatorio_e2e")
    assert sql("""SELECT count(*) FROM observations o JOIN events e ON e.id=o.event_id
                  WHERE e.clave_estable='smn_cap:https://prueba.invalid/feeds/CAP/0.xml'
                    AND e.tipo='tormenta' AND o.tipo=e.tipo""") == "1"
    if sql("SELECT count(*) FROM events WHERE clave_estable='ensayo:hora'") != "0":
        raise RuntimeError("Hace falta una base nueva para el ensayo de avisos")
    ident = sql("""
        BEGIN;
        INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,origen,km_oficial,geom)
        SELECT CASE WHEN k<=9 THEN 'RN998' ELSE 'RN999' END,k*10,k*10+10,'La Pampa','ensayo-capas',true,
               ST_SetSRID(ST_MakeLine(ST_Point(-66,-36.5-k/100.),ST_Point(-66,-36.5-(k+1)/100.)),4326)
          FROM generate_series(1,10) k WHERE current_database()='observatorio_e2e';
        INSERT INTO events(tipo,clave_estable,resumen,estado,severidad,confianza,naturaleza_ventana,
                           publicado_en,ocurrido_desde,ocurrido_hasta,geom)
        VALUES ('tormenta','ensayo:hora','Aviso simulado con emisión posterior','activo','alta',0.70,
                'pronosticada',now()+interval '1 h',now()+interval '3 h',now()+interval '7 h',
                'SRID=4326;POLYGON((-67 -36,-67 -37,-65 -37,-65 -36,-67 -36))');
        INSERT INTO observations(source_id,event_id,tipo,descripcion_original,creado_en,
                      publicado_en,naturaleza_ventana,ocurrido_desde,ocurrido_hasta)
        SELECT s.id,e.id,e.tipo,e.resumen,now(),e.publicado_en,e.naturaleza_ventana,
               e.ocurrido_desde,e.ocurrido_hasta
          FROM events e CROSS JOIN sources s WHERE s.clave='smn_cap' AND e.clave_estable='ensayo:hora';
        INSERT INTO amenazas(tramo_id,ventana_horas,desde,hasta,probabilidad,estado,version_reglas)
        SELECT id,24,now(),now()+interval '24h',0.05,'INFO','ensayo-hora'
          FROM red_vial WHERE origen='ensayo-capas';
        INSERT INTO amenaza_evidencia(amenaza_id,event_id,observation_id,senal,fenomeno,rol,aporte)
        SELECT a.id,e.id,o.id,'alerta_smn','lluvia','pronostico',0.05
          FROM amenazas a CROSS JOIN events e JOIN observations o ON o.event_id=e.id
         WHERE a.version_reglas='ensayo-hora' AND e.clave_estable='ensayo:hora';
        SELECT id FROM events WHERE clave_estable='ensayo:hora';
        COMMIT;
    """)
    assert ident.isdecimal()
    assert sql(f"SELECT count(*) FROM primera_ventana_informada WHERE id={ident}") == "0"
    return ident


def comprobar(p, evento):
    ruta = f"/api/nucleo/eventos/{evento}"
    principal = api(p, ruta)
    assert principal["evento"]["tipo"] == "tormenta"
    assert principal["calculos"]["total"] == 10
    assert len(principal["amenazas"]) == 8
    for sufijo in ["?ventana=13", "?pagina=-1", "?vigentes=true"]:
        api(p, ruta + "/calculos" + sufijo, 400)
    datos = api(p, ruta + "/calculos?pagina=2")
    ids = {x["id"] for x in principal["amenazas"] + datos["amenazas"] if x["estado"] == "INFO"}
    assert len(ids) == 10
    assert api(p, ruta + "/calculos?ruta=RN+999")["calculos"]["total"] == 1

    ir(p, f"/?ventana=24&caso=e-{evento}")
    caso = p.get_by_role("region", name="Detalle del caso")
    expect(caso).to_contain_text("Tormenta")
    expect(caso).to_contain_text("hace falta evidencia vial")
    expect(caso).to_contain_text("posterior a la recepción")
    caso.get_by_role("link", name="Ver parte y fuentes").click()
    expect(p.get_by_text("Válido desde", exact=True)).to_be_visible()
    expect(p.get_by_text("Emisión a verificar", exact=True)).to_be_visible()

    p.set_viewport_size({"width": 390, "height": 840})
    panel = p.get_by_role("region", name="Cálculos vinculados al parte")
    expect(panel).to_contain_text("1–8 de 10")
    expect(panel.get_by_role("link")).to_have_count(8)
    p.route("**/eventos/*/calculos?*", lambda r: r.fulfill(status=503, body="{}"), times=1)
    boton(panel, "Cálculos siguientes").click()
    boton(panel, "Reintentar").click()
    expect(panel).to_contain_text("9–10 de 10")
    primero = panel.get_by_role("link").first
    enlace = primero.get_attribute("href")
    primero.click()
    p.get_by_role("link", name="Volver al parte").click()
    expect(panel).to_contain_text("9–10 de 10")
    expect(primero).to_have_attribute("href", enlace)
    panel.get_by_label("Ruta de los cálculos").select_option("RN998")
    expect(panel).to_contain_text("1–8 de 9")
    panel.get_by_label("Horizonte de los cálculos").select_option("6")
    expect(panel).to_contain_text("Ningún cálculo coincide")
    boton(panel, "Quitar filtros").click()
    expect(panel).to_contain_text("1–8 de 10")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    ir(p, f"/eventos/{evento}?pagCalculos=2&corteCalculos=anterior")
    expect(panel).to_contain_text("Cambió la lista")
    boton(panel, "Volver al inicio").click()
    expect(panel).to_contain_text("1–8 de 10")
    ir(p, "/metricas?dias=7")
    p.get_by_role("link", name="Revisar los partes", exact=True).click()
    expect(p.get_by_label("Emisión posterior a la recepción")).to_have_value("7")
    expect(p.get_by_text("Aviso simulado con emisión posterior", exact=True).first).to_be_visible()
    print("Aviso, hora excluida de métricas, filtro del período y diez cálculos informativos navegables.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36219)
    args = parser.parse_args()
    ident = preparar()
    errores = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        p = browser.new_page(base_url=f"http://127.0.0.1:{args.puerto}", locale="es-AR", timezone_id="Europe/Madrid")
        p.set_default_timeout(12000)
        p.route("https://**", lambda r: r.abort())
        p.on("pageerror", lambda e: errores.append(str(e)))
        comprobar(p, ident)
        assert not errores, errores
        browser.close()
