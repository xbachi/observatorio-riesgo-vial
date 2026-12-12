"""Pruebas de interacción locales. Requieren Playwright y Chromium en el entorno de QA.

python3 docs/auditoria-logica/portada.py [--puerto 36219]
El piloto debe estar recién cargado con provincias y zonas. No modifica la base.
"""
import argparse
import re
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright


def verificar(browser, url, ancho, alto):
    errores = []
    movil = ancho < 760
    p = browser.new_page(viewport={"width": ancho, "height": alto}, has_touch=movil,
                         locale="es-AR", timezone_id="America/Argentina/Buenos_Aires")
    p.set_default_timeout(12000)
    p.on("pageerror", lambda exc: errores.append(str(exc)))
    p.route("https://tile.openstreetmap.org/**", lambda ruta: ruta.abort())
    p.goto(url, wait_until="domcontentloaded", timeout=60000)
    expect(p.get_by_text("Datos simulados", exact=True)).to_be_visible()
    expect(p.locator(".vt-geografia")).to_be_visible()
    filas = p.locator(".vt-fila")
    marcas = p.locator(".vt-marca")

    def filas_y_mapa(f, m):
        expect(filas).to_have_count(f)
        expect(p.locator('.vt-trabajo[aria-busy="false"]')).to_be_visible()
        total = sum(int(t) if t else 1 for t in marcas.evaluate_all(
            "els => els.map(el => el.querySelector('b')?.textContent || '')"))
        assert total == m, (total, m, p.url)

    def boton(nombre, exacto=True):
        return p.get_by_role("button", name=nombre, exact=exacto).first

    def pulsar(nombre, exacto=True):
        b = boton(nombre, exacto)
        b.tap() if movil else b.click()

    def zona(nombre):
        pulsar("Provincia o zona", False)
        p.get_by_label("Buscar provincia o zona").fill(nombre)
        p.locator(".vt-lugares button").nth(1).click()

    def sin_desborde():
        assert p.locator(".vt").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert p.locator(".vt-columna").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    filas_y_mapa(21, 20)
    sin_desborde()
    pulsar("Ahora")
    filas_y_mapa(11, 10)
    expect(filas.filter(has_text="Comodoro")).to_have_count(0)
    pulsar("24 h")
    filas_y_mapa(21, 20)
    expect(filas.filter(has_text="Cierre programado")).to_have_count(1)
    pulsar("2 cierres")
    filas_y_mapa(2, 2)
    pulsar("Quitar filtros")
    filas_y_mapa(21, 20)
    pulsar("Acercar")
    pulsar("Encuadrar todos los resultados")
    filas_y_mapa(21, 20)
    pulsar("Restablecer encuadre")
    pulsar("Ampliar mapa")
    expect(p.locator(".vt-columna")).not_to_be_visible()
    pulsar("Mostrar bandeja")
    expect(p.locator(".vt-columna")).to_be_visible()
    pulsar("Filtrar por vista")
    filas_y_mapa(20, 20)
    pulsar("Quitar área")
    filas_y_mapa(21, 20)
    grupos = p.locator('.vt-marca[data-multiple="true"]')
    expect(grupos.first.locator(".vt-simbolo")).to_be_visible()
    if movil:
        expect(grupos.filter(has=p.locator('[data-nivel="critico"]'))).to_have_count(2)
        expect(p.get_by_role("button", name=re.compile("Abrir grupo .*Cierre oficial"))).to_have_count(2)
    else:
        finales = p.locator(".vt-fila > svg:last-child").evaluate_all(
            "els => els.map(el => el.getBoundingClientRect().right)")
        assert len(finales) == 21 and max(finales) - min(finales) < 1
    grupos.first.click()
    p.locator(".vt-opcion-mapa").first.click()
    expect(p.get_by_role("region", name="Detalle del caso")).to_be_visible()
    pulsar("Casos")
    filas_y_mapa(21, 20)
    zona("Santa Fe")
    filas_y_mapa(2, 2)
    expect(filas.first).to_contain_text("Partes en conflicto")
    marca = marcas.first.get_attribute("data-marca")
    agrupada = marcas.first.get_attribute("data-multiple") == "true"
    marcas.first.click()
    if agrupada:
        p.locator(".vt-opcion-mapa").first.click()
    expect(p.locator(".vt-encabezado-caso")).to_be_visible()
    assert parse_qs(urlparse(p.url).query)["caso"] == [marca]
    sin_desborde()
    if not movil:
        # Entregar los símbolos del mapa de la ficha cuando ya se desmontó.
        # Una demora real de red era difícil de reproducir en el entorno local.
        p.evaluate("""() => {
          window.pendientes = [];
          const d = Object.getOwnPropertyDescriptor(HTMLElement.prototype,"onload");
          Object.defineProperty(HTMLImageElement.prototype,"onload", {
            configurable: true, get: d.get, set(fn) {
              d.set.call(this, function(...args) {
                if (this.src.startsWith("data:image/svg+xml;charset=utf-8,")) {
                  window.pendientes.push(() => fn.apply(this,args));
                } else fn?.apply(this,args);
              });
            }
          });
        }""")
        anterior = p.url
        p.get_by_role("link", name="Ver parte y fuentes").click()
        p.wait_for_url("**/eventos/*", timeout=30000)
        expect(p.get_by_text("Guardia vial simulada").first).to_be_visible(timeout=30000)
        p.wait_for_function("window.pendientes?.length > 0")
        p.go_back()
        p.wait_for_url(anterior)
        p.evaluate("""() => {
          delete HTMLImageElement.prototype.onload;
          window.pendientes.splice(0).forEach(entregar => entregar());
        }""")
        expect(p.locator(".vt-encabezado-caso")).to_be_visible()
    pulsar("Caso siguiente")
    expect(p.locator(".vt-encabezado-caso")).to_contain_text("RN 33")
    pulsar("Casos")
    pulsar("Capas del mapa")
    p.get_by_role("checkbox", name="Alturas en puertos").check()
    expect(p.locator(".vt-marca-dato").first).to_contain_text("5,15 m")
    p.locator(".vt-marca-dato").first.click()
    expect(p.locator(".vt-dato")).to_contain_text("Umbral de alerta")
    sin_desborde()
    pulsar("Volver a los casos")
    pulsar("Ocultar Alturas en puertos")
    pulsar("Quitar filtros")
    filas_y_mapa(21, 20)
    pulsar("Capas del mapa")
    p.locator(".vt-fila-capa button").filter(has_text="Alertas del SMN").click()
    expect(p.locator(".vt-matriz").first).to_be_visible()
    p.locator(".vt-dias button").nth(1).click()
    expect(p.locator('.vt-poligono[data-alerta="2"]').first).to_be_attached()
    p.locator(".vt-linea-dato").first.click()
    pulsar("Ver los casos de la zona")
    filas_y_mapa(1, 1)
    assert "zona=816" in p.url
    pulsar("Ocultar Alertas del SMN")
    pulsar("Quitar filtros")
    filas_y_mapa(21, 20)
    pulsar("Más filtros")
    p.get_by_role("combobox", name="Fenómeno").select_option("lluvia")
    p.keyboard.press("Escape")
    filas_y_mapa(3, 3)
    pulsar("Quitar filtros")
    filas_y_mapa(21, 20)
    buscar = p.get_by_label("Buscar ruta, km o localidad")
    buscar.fill("RN 3")
    filas_y_mapa(3, 3)
    expect(buscar).to_be_focused()
    buscar.fill("pergamino")
    filas_y_mapa(1, 0)
    expect(filas.first).to_contain_text("Sin punto")
    buscar.fill("zzz sin casos")
    expect(p.get_by_text("Sin casos para esta consulta")).to_be_visible()
    pulsar("Restablecer vista nacional")
    filas_y_mapa(21, 20)
    if movil:
        pulsar("Más secciones")
    pulsar("Cambiar a tema oscuro")
    expect(p.locator("html")).to_have_class(re.compile("dark"))
    p.keyboard.press("Escape")
    sin_desborde()
    # La falla de una renovación conserva el corte anterior. La falla con un
    # filtro distinto nunca debe presentar los datos nacionales como locales.
    api = "**/api/nucleo/situacion?*"
    p.route(api, lambda r: r.fulfill(status=503, json={"error": "ensayo"}))
    pulsar("Actualizar datos")
    expect(p.get_by_text("No se pudo renovar", exact=False)).to_be_visible()
    filas_y_mapa(21, 20)
    pulsar("6 h")
    expect(p.get_by_text("No se pudo consultar la situación vial")).to_be_visible()
    expect(filas).to_have_count(0)
    p.unroute(api)
    pulsar("Reintentar")
    expect(filas.first).to_be_visible()
    p.goto(url + "?ventana=8")
    expect(p.get_by_text("El horizonte debe ser", exact=False)).to_be_visible()
    expect(filas).to_have_count(0)
    if not movil:
        p.goto(url + "?estado=todos", timeout=30000)
        p.wait_for_url("**/feed?estado=todos")
        expect(p.get_by_role("heading", name="Partes de ruta", exact=True)).to_be_visible()
    p.close()
    assert not errores, errores
    print(f"Correcto en {ancho}×{alto}, incluidos fallos de red, capas y navegación.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36219)
    opts = parser.parse_args()
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        for dimensiones in [(1440, 920), (390, 844)]:
            verificar(navegador, f"http://127.0.0.1:{opts.puerto}/", *dimensiones)
        navegador.close()
