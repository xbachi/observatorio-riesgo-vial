"""Correr al final de informativos.py en observatorio_e2e local."""
import argparse
from pathlib import Path
import subprocess
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright
from turno import comprobar_destino, ir, sql


def preparar(python):
    comprobar_destino("observatorio_e2e")
    assert sql("SELECT count(*) FROM events WHERE clave_estable='ensayo:puente'") == "0"
    evento = sql("""
        BEGIN;
        INSERT INTO red_vial(ruta,km_desde,km_hasta,provincia,origen,geom,km_oficial)
        VALUES ('RN997',200,210,'Santa Fe','ensayo-puente',
            'SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)',true);
        INSERT INTO puentes_limitados(ruta,ruta_codigo,km,nombre) VALUES ('RN997','997',205,'Ensayo');
        INSERT INTO events(tipo,ruta,km_desde,estado,ocurrido_desde,naturaleza_ventana,
                           clave_estable,confianza,resumen,provincia)
        VALUES ('agua_sobre_calzada','RN997',205,'activo',now()-interval '30 min','observada',
                'ensayo:puente',.96,'Agua en el acceso al puente de ensayo','Santa Fe');
        INSERT INTO observations(source_id,event_id,tipo,ruta,km_desde,descripcion_original,
                                 naturaleza_ventana,ocurrido_desde)
        SELECT s.id,e.id,e.tipo,e.ruta,e.km_desde,e.resumen,e.naturaleza_ventana,e.ocurrido_desde
          FROM events e CROSS JOIN sources s WHERE e.clave_estable='ensayo:puente' AND s.clave='rutas_ra'
        RETURNING event_id;
        COMMIT;
    """)
    assert evento.isdecimal()
    ingest = Path(__file__).resolve().parents[2] / "ingest"
    subprocess.run([python, "cli.py", "amenazas", "calcular", "--ventana", "24"], cwd=ingest, check=True)
    calculo = sql("""SELECT a.id FROM amenazas a JOIN red_vial r ON a.tramo_id=r.id
                WHERE r.origen='ensayo-puente' AND NOT a.forzada_por_cierre AND a.ventana_horas=24""")
    assert calculo.isdecimal()
    return evento, calculo


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, required=True)
    parser.add_argument("--python", type=Path, required=True)
    args = parser.parse_args()
    evento, calculo = preparar(args.python.absolute())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        p = browser.new_page(base_url=f"http://127.0.0.1:{args.puerto}", locale="es-AR")
        p.route("https://**", lambda r: r.abort())
        ir(p, f"/amenazas/{calculo}")
        expect(p.locator("main")).to_contain_text("rutas ra informó agua sobre calzada")
        expect(p.locator("main")).to_contain_text("Observación sin documento de origen vinculado")
        expect(p.locator("main")).not_to_contain_text("ya no existe")
        p.get_by_role("link", name=f"Ver parte #{evento} · observación").click()
        p.wait_for_url(f"**/eventos/{evento}#observacion-*")
        observacion = p.locator("#" + urlparse(p.url).fragment)
        expect(observacion).to_contain_text("Agua en el acceso al puente de ensayo")
        expect(observacion).to_be_focused()
        expect(observacion).to_be_in_viewport()
        expect(p.locator("main")).to_contain_text("Ubicación aproximada por ruta y kilómetro oficial")
        expect(p.locator("main")).to_contain_text("RN997 · km 205 · 1 tramo")
        vista = p.request.get("/api/nucleo/situacion?ventana=24&buscar=RN997").json()
        caso = next(c for c in vista["casos"] if str(c["evento_id"]) == evento)
        assert caso["por_tramo"] and caso["lon"] is not None
        ficha = p.request.get(f"/api/nucleo/eventos/{evento}").json()["evento"]
        assert ficha["geom"] is None and ficha["referencia_en_red"]["tramos"] == 1
        assert urlparse(p.url).path == f"/eventos/{evento}"
        expect(p.locator("main")).to_contain_text("Agua en el acceso al puente de ensayo")
        browser.close()
    print("Parte de puente localizado por kilómetro, cálculo y navegación al respaldo verificados.")
