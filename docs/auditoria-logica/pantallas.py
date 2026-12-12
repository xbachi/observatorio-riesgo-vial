"""Recorrido de sólo lectura en Chromium de todas las pantallas del piloto local."""
import argparse
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


RUTAS = [
    "/", "/amenazas", "/amenazas/1", "/eventos/1", "/eventos/2",
    "/revision", "/seguimiento", "/cobertura", "/fuentes", "/fuentes/66",
    "/documentos/1", "/raw/1", "/feed", "/metricas", "/carga", "/aparcaderos",
    "/resumen", "/laboratorio", "/mapa", "/explorador-3d", "/login",
]
# axe en los dos temas a ambos lados del corte móvil.
PANTALLAS = [
    (1366, 800, "claro", True), (390, 844, "oscuro", True),
    (1366, 800, "oscuro", True), (390, 844, "claro", True),
    (320, 600, "claro", False), (768, 1024, "claro", False),
    (1024, 680, "oscuro", False), (812, 375, "claro", False),
]
VACIA = [(390, 844, "claro", False)]
# Capas opcionales sin datos privados y fichas que no existen en una base vacía.
OPCIONAL = "/api/nucleo/explorer3d/servicios-emergencia"
SIN_FICHA = {
    "/amenazas/1", "/raw/1", "/api/nucleo/eventos/1", "/api/nucleo/eventos/2",
    "/api/nucleo/fuentes/66", "/api/nucleo/documentos/1",
}
REGLAS = """async () => {
    const {violations} = await axe.run(document, {
        runOnly: {type:"tag", values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa","best-practice"]},
        resultTypes:["violations"]
    });
    return violations.map(v=>[v.id,v.nodes.length,v.nodes.slice(0,3).map(n=>n.target)]);
}"""


def rutas_de_piloto(ctx):
    """Descubrir las fichas del piloto aun con secuencias ya avanzadas."""
    def leer(ruta):
        respuesta = ctx.request.get("/api/nucleo/" + ruta, max_redirects=0)
        if respuesta.status != 200:
            raise RuntimeError(f"No se pudo leer {ruta} (HTTP {respuesta.status})")
        return respuesta.json()

    estado = leer("instantanea")
    fuente = next((f for f in estado["fuentes"] if f["clave"] == "demo_piloto"), None)
    if not fuente or not estado["amenazas"]:
        raise RuntimeError("Hace falta un piloto vigente o la opción --vacia para una base vacía")
    eventos = {e["localidad"]: e["id"] for e in estado["eventos"]}
    if not {"Rosario", "Uspallata"} <= eventos.keys():
        raise RuntimeError("Faltan los casos de Rosario o Uspallata del piloto")
    ficha = leer(f"eventos/{eventos['Uspallata']}")
    documento = next(d["id"] for d in ficha["documentos"] if d["source_id"] == fuente["id"])
    rutas = {
        "/amenazas/1": f"/amenazas/{estado['amenazas'][0]['id']}",
        "/eventos/1": f"/eventos/{eventos['Uspallata']}",
        "/eventos/2": f"/eventos/{eventos['Rosario']}",
        "/fuentes/66": f"/fuentes/{fuente['id']}",
        "/documentos/1": f"/documentos/{documento}",
        "/raw/1": f"/raw/{documento}",
    }
    return [rutas.get(r, r) for r in RUTAS]


def visita(ctx, ruta, vacia, axe):
    p = ctx.new_page()
    errores = []
    p.on("pageerror", lambda e: errores.append(str(e)))
    p.on("console", lambda m: errores.append(m.text) if "[mapa-nucleo]" in m.text else None)

    def estado(r):
        lugar = urlparse(r.url).path
        if r.status == 404 and (lugar == OPCIONAL or (vacia and lugar in SIN_FICHA)):
            return
        if r.status >= 400:
            errores.append(f"HTTP {r.status} en {lugar}")

    p.on("response", estado)
    try:
        respuesta = p.goto(ruta, wait_until="networkidle", timeout=35000)
        if urlparse(p.url).path != urlparse(ruta).path or not respuesta:
            errores.append("Se desvió la navegación")
        if respuesta and respuesta.ok and not p.locator("h1").count():
            errores.append("Falta el título principal")
        if p.evaluate("document.documentElement.scrollWidth > innerWidth"):
            errores.append("Desborde horizontal")
        if axe and respuesta and respuesta.ok:
            p.add_script_tag(path=str(axe))
            errores.extend(p.evaluate(REGLAS))
    except Exception as error:
        errores.append(str(error))
    finally:
        p.close()
    return errores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36220)
    parser.add_argument("--vacia", action="store_true", help="Servidor local sin datos y con las migraciones aplicadas")
    parser.add_argument("--axe", type=Path, help="Ruta al archivo axe.min.js local de la web")
    args = parser.parse_args()
    if not 1024 <= args.puerto <= 65535:
        parser.error("Puerto inválido")
    axe = args.axe
    if not args.vacia and not axe:
        pnpm = Path(__file__).resolve().parents[2] / "web/node_modules/.pnpm"
        axe = next(pnpm.glob("axe-core@*/node_modules/axe-core/axe.min.js"), None)
    if not args.vacia and (not axe or not axe.is_file()):
        parser.error("Instalá las dependencias de web con pnpm o indicá --axe")
    fallos = visitas = 0
    rutas = RUTAS if args.vacia else None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        for w, h, tema, auditar in VACIA if args.vacia else PANTALLAS:
            ctx = browser.new_context(base_url=f"http://127.0.0.1:{args.puerto}",
                                      viewport={"width": w, "height": h}, locale="es-AR",
                                      timezone_id="America/Argentina/Buenos_Aires", has_touch=w < 900,
                                      is_mobile=w < 760, reduced_motion="reduce")
            ctx.add_init_script(f"localStorage.setItem('nucleo:tema','{tema}')")
            ctx.route("https://**", lambda r: r.abort())
            if rutas is None:
                rutas = rutas_de_piloto(ctx)
                print("Fichas del piloto", [r for r in rutas if r.count("/") == 2])
            for ruta in rutas:
                errores = visita(ctx, ruta, args.vacia, axe if auditar else None)
                visitas += 1
                if errores:
                    fallos += 1
                    print(f"{w}×{h} {tema} · {ruta}", errores)
            ctx.close()
        browser.close()
    print(f"{visitas} visitas, {fallos} con errores")
    return int(bool(fallos))


if __name__ == "__main__":
    raise SystemExit(main())
