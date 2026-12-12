"""Continuación de avisos.py en la misma base efímera. Solo datos del ensayo."""
import argparse
import re
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright
from turno import boton, comprobar_destino, ir, sql


def preparar():
    comprobar_destino("observatorio_e2e")
    if sql("SELECT count(*) FROM red_vial WHERE origen='ensayo-informativo'") != "0":
        raise RuntimeError("Hace falta una base nueva para probar los informativos")
    # Hay un hueco de 5 km, máximos distintos y dos provincias con RP 98.
    sql("""
        BEGIN;
        INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,jurisdiccion,origen,km_oficial)
        SELECT 'RP98',i*10,i*10+CASE WHEN i=1 THEN 5 ELSE 10 END,'Córdoba','provincial','ensayo-informativo',true
          FROM generate_series(0,22) i;
        INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,jurisdiccion,origen,km_oficial)
        VALUES ('RP98',230,240,'La Pampa','provincial','ensayo-informativo',false),
               ('RP987',230,240,'Córdoba','provincial','ensayo-informativo',true);
        INSERT INTO amenazas(tramo_id,ventana_horas,desde,hasta,probabilidad,estado,version_reglas,
                             exposicion,vulnerabilidad,riesgo,cobertura_degradada)
        SELECT id,24,now(),now()+interval '24h', CASE WHEN km_desde=10 THEN .18 ELSE .10 END,
               'INFO','ensayo-informativo',CASE km_desde WHEN 10 THEN .20 WHEN 20 THEN .90 END,
               1,CASE km_desde WHEN 10 THEN .036 WHEN 20 THEN .09 END,km_desde<20
          FROM red_vial WHERE origen='ensayo-informativo';
        COMMIT;
    """)


def comprobar(p):
    p.set_viewport_size({"width": 390, "height": 810})
    ir(p, "/amenazas?ventana=24&informativas=1&rutaInfo=RP+098#informativas")
    q = p.get_by_role("region", name="Cálculos informativos")
    estado = q.get_by_role("status")
    expect(estado).to_contain_text("24 tramos")
    expect(q.get_by_role("listitem")).to_have_count(2)
    expect(q).to_contain_text("2 sectores separados")
    filas = q.get_by_role("listitem").filter(has_text="Córdoba")
    expect(filas).to_contain_text("Cobertura parcial en 2 de 23")
    maximos = [filas.get_by_role("link", name=re.compile(txt)).get_attribute("href")
               for txt in ["Estimación máxima", "Riesgo máximo"]]
    calculos = [int(urlparse(v).path.split("/")[-1]) for v in maximos]
    assert calculos[0] != calculos[1]
    assert sql(f"""SELECT km_desde::int FROM amenazas a JOIN red_vial r ON a.tramo_id=r.id
                   WHERE a.id IN ({calculos[0]},{calculos[1]}) ORDER BY a.id={calculos[1]}""") == "10\n20"

    formulario = q.get_by_role("form")
    formulario.get_by_label("Provincia").select_option("Córdoba")
    boton(formulario, "Aplicar").click()
    expect(estado).to_contain_text("23 tramos")
    q.get_by_role("link", name="Ver 23 tramos de RP 98 en Córdoba").click()
    expect(estado).to_contain_text("Tramos 1–20 de 23")
    q.get_by_role("link", name="Siguiente").first.click()
    expect(estado).to_contain_text("Tramos 21–23 de 23")
    primero = q.get_by_role("link", name=re.compile("Ver cálculo del tramo")).first
    enlace = primero.get_attribute("href")
    primero.click()
    expect(p.get_by_role("heading", level=1)).to_contain_text("km 200")
    p.get_by_role("link", name="Volver a informativos").click()
    expect(estado).to_contain_text("Tramos 21–23 de 23")
    expect(primero).to_have_attribute("href", enlace)
    assert parse_qs(urlparse(p.url).query)["provinciaInfo"] == ["Córdoba"]
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.set_viewport_size({"width": 320, "height": 640})
    q.get_by_role("link", name="Volver a las rutas").click()
    expect(estado).to_contain_text("23 tramos")
    campo = formulario.get_by_label("Kilómetro")
    campo.fill("10")
    boton(formulario, "Aplicar").click()
    expect(estado).to_contain_text("1 tramo")
    expect(q).to_contain_text("km 10–15")
    expect(q).not_to_contain_text("km 0–10")
    campo.fill("17,5")
    boton(formulario, "Aplicar").click()
    expect(estado).to_contain_text("Sin cálculos informativos")
    campo.fill("14,5")
    boton(formulario, "Aplicar").click()
    expect(estado).to_contain_text("1 tramo")
    expect(q).to_contain_text("km 10–15")
    formulario.get_by_label("Provincia").select_option("La Pampa")
    campo.fill("235")
    boton(formulario, "Aplicar").click()
    expect(estado).to_contain_text("Sin coincidencias con progresiva oficial")
    q.get_by_role("link", name="Incluir 1 tramo aproximado").click()
    expect(estado).to_contain_text("1 tramo")
    expect(q).to_contain_text("≈ km 230–240")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    ir(p, "/amenazas?ventana=24&informativas=1&kmInfo=NaN")
    expect(q.get_by_role("alert")).to_contain_text("kilómetro válido")
    ir(p, "/amenazas?ventana=24&informativas=1&pagInfo=2&corteInfo=caducado")
    q.get_by_role("link", name="Volver al inicio").click()
    expect(estado).to_contain_text("Grupos 1")
    print("RP 98, 23 tramos más un homónimo. Huecos, máximos distintos, cobertura, paginación y retorno verificados.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36219)
    args = parser.parse_args()
    preparar()
    errores = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        p = browser.new_page(base_url=f"http://127.0.0.1:{args.puerto}", locale="es-AR", timezone_id="Europe/Madrid")
        p.set_default_timeout(12000)
        p.route("https://**", lambda r: r.abort())
        p.on("pageerror", lambda e: errores.append(str(e)))
        comprobar(p)
        assert not errores, errores
        browser.close()
