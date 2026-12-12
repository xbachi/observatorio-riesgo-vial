"""Verificación externa de sólo lectura. Requiere Chromium de Playwright."""
import os
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright


PAGINAS = (
    "/", "/amenazas", "/seguimiento", "/revision", "/fuentes", "/cobertura",
    "/metricas", "/mapa", "/carga", "/feed", "/resumen", "/aparcaderos",
    "/explorador-3d", "/laboratorio",
)
CONSULTAS = (
    "/api/nucleo/instantanea", "/api/nucleo/salud",
    "/api/nucleo/situacion?ventana=24", "/api/nucleo/situacion/catalogo",
    "/api/alertas/pendientes?ventana=24",
)


def probar(browser, origen, clave):
    contexto = browser.new_context(base_url=origen, viewport={"width": 1366, "height": 865},
                                   locale="es-AR", timezone_id="America/Argentina/Buenos_Aires")
    web = contexto.new_page()
    errores = []
    web.on("pageerror", lambda exc: errores.append(type(exc).__name__))
    web.set_default_timeout(45000)
    expect.set_options(timeout=30000)
    api = contexto.request
    assert api.get("/api/nucleo/salud", max_redirects=0).status == 401
    destino = "/?ventana=24"
    web.goto(destino, wait_until="domcontentloaded")
    assert web.url.startswith(origen + "/login?")
    assert parse_qs(urlparse(web.url).query)["volver"] == [destino]
    web.get_by_label("Contraseña").fill(clave)
    web.get_by_role("button", name="Ingresar", exact=True).click()
    web.wait_for_url(origen + destino)
    assert any(c["name"] == "obs_auth" and c["secure"] and c["httpOnly"]
               for c in contexto.cookies())
    expect(web.get_by_text("Guardia supervisada", exact=True)).to_be_visible()
    expect(web.locator(".vt-geografia")).to_be_visible()
    expect(web.locator('.vt-trabajo[aria-busy="false"]')).to_be_visible()
    print("Ingreso con sesión. Mapa y bandeja disponibles.", flush=True)
    for ruta in PAGINAS + CONSULTAS:
        r = api.get(ruta, max_redirects=0, timeout=60000)
        assert r.status == 200, (ruta, r.status)
        if ruta in CONSULTAS:
            assert r.headers["content-type"].startswith("application/json") and r.json() is not None, ruta
        else:
            assert r.headers["content-type"].startswith("text/html") and "Guardia supervisada" in r.text(), ruta
        r.dispose()
    print(f"{len(PAGINAS)} páginas y {len(CONSULTAS)} API autenticadas.", flush=True)
    filas = web.locator(".vt-fila")
    if filas.count():
        filas.first.click()
        expect(web.get_by_role("region", name="Detalle del caso")).to_be_visible()
        print("Ficha de caso abierta.", flush=True)
    else:
        print("Sin casos disponibles para probar la apertura de ficha.", flush=True)
    web.set_viewport_size({"width": 390, "height": 844})
    web.goto("/", wait_until="domcontentloaded")
    expect(web.locator(".vt-geografia")).to_be_visible()
    web.get_by_role("button", name="Ahora", exact=True).first.click()
    expect(web.locator('.vt-trabajo[aria-busy="false"]')).to_be_visible()
    web.get_by_role("button", name="Provincia o zona").first.click()
    web.get_by_label("Buscar provincia o zona").fill("Santa Fe")
    web.locator(".vt-lugares button").nth(1).click()
    web.wait_for_function("() => new URL(location.href).searchParams.get('provincia') === 'Santa Fe'")
    expect(web.locator('.vt-trabajo[aria-busy="false"]')).to_be_visible()
    assert web.evaluate("document.documentElement.scrollWidth <= innerWidth")
    web.get_by_role("button", name="Cerrar sesión", exact=True).first.click()
    web.wait_for_url(origen + "/login")
    assert api.get("/api/nucleo/salud", max_redirects=0).status == 401
    assert not errores, errores
    print("Filtros en móvil y cierre de sesión verificados.")
    contexto.close()


if __name__ == "__main__":
    origen = os.environ["DASHBOARD_ORIGIN"].rstrip("/")
    url = urlparse(origen)
    if (not __debug__ or url.scheme != "https" or not url.hostname or url.path
            or url.username or url.password or url.query or url.fragment):
        raise SystemExit("Se necesita un origen HTTPS y Python con aserciones habilitadas")
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        probar(navegador, origen, os.environ["DASHBOARD_PASSWORD"])
        navegador.close()
