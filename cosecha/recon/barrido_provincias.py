"""Barrido de sitios viales provinciales buscando el parte EN CUALQUIER FORMATO.

Escrito después de equivocarme con Chubut: busqué el dato en el HTML, no estaba,
y dije "no hay datos". Estaba en un <img>. Este script busca en los seis lugares
donde un organismo puede esconder un parte:

  1. texto del HTML                4. iframe / embed / object
  2. <img> en el contenido         5. API de medios de WordPress (wp-json)
  3. link a PDF / XLS / CSV        6. contenedor vacío que llena JavaScript
"""
import json, re, sys
from comun import get

# UA de navegador: varios portales devuelven otra cosa a un UA no reconocido
# (San Juan responde 200 con este y 403 a ritmo de scraper).
NAVEGADOR = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

SITIOS = {
    "buenos_aires": "https://www.vialidad.gba.gob.ar/",
    "catamarca": "https://www.catamarca.gob.ar/",
    "chaco": "https://vialidadchaco.net/",
    "chubut": "https://www.avp.chubut.gov.ar/estado-de-rutas/",
    "cordoba": "https://www.policiacordoba.gov.ar/caminera/estado-de-las-rutas",
    "corrientes": "https://www.dpvcorrientes.gob.ar/",
    "entre_rios": "https://www.dpver.gob.ar/",
    "formosa": "https://www.formosa.gob.ar/",
    "jujuy": "https://vialidad.jujuy.gob.ar/",
    "la_pampa": "https://dpv.lapampa.gob.ar/servicios/estados.avfp",
    "la_rioja": "https://vialidad.larioja.gob.ar/",
    "mendoza": "https://www.vialidad.mendoza.gov.ar/index.php?id_menu=51",
    "misiones": "https://www.vialidad.misiones.gob.ar/",
    "neuquen": "https://w2.dpvneuquen.gov.ar/",
    "rio_negro": "https://vialidad.rionegro.gov.ar/",
    "salta": "https://www.vialidadsalta.gob.ar/",
    "san_juan": "https://sisanjuan.gob.ar/23-servicios/parte-de-rutas",
    "san_luis": "https://vialidad.sanluis.gov.ar/",
    "santa_cruz": "https://www.agvp.gob.ar/",
    "santa_fe": "https://www.santafe.gov.ar/index.php/web/content/view/full/111375",
    "sgo_estero": "https://dpvsantiago.gob.ar/",
    "tierra_del_fuego": "https://www.tierradelfuego.gob.ar/vialidad/",
    "tucuman": "https://vialidad.tucuman.gob.ar/",
}

RX_ESTADO = re.compile(
    r"transitab|intransitab|corte|cortad|estado de (las )?rutas|precauci[oó]n|habilitad", re.I)
RX_RUTA = re.compile(r"\b(RN|RP|R\.?N\.?|R\.?P\.?)\s?\d{1,3}\b|ruta\s+(nacional|provincial)\s*n", re.I)
IGNORAR_IMG = re.compile(r"logo|icon|banner|avatar|favicon|escudo|header|footer|placeholder", re.I)


def analizar(clave: str, url: str) -> dict:
    r = get(url)
    html = r.text
    limpio = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    texto = re.sub(r"<[^>]+>", " ", limpio)

    imgs = [u for u in re.findall(r'<img[^>]*src="([^"]+)"', html) if not IGNORAR_IMG.search(u)]
    # Una imagen de parte suele tener el año en la ruta de subida o un nombre con fecha.
    imgs_fechadas = [u for u in imgs if re.search(r"/20\d\d/\d\d/|20\d\d[-_]?\d\d", u)]
    pdfs = re.findall(r'href="([^"]*\.(?:pdf|xlsx?|csv)[^"]*)"', html, re.I)
    iframes = re.findall(r'<iframe[^>]*src="([^"]+)"', html)
    iframes = [u for u in iframes if "googletagmanager" not in u and "facebook" not in u]
    # Contenedor vacío que llena JS: <div id="x"></div> con un id sugerente.
    vacios = re.findall(r'<div[^>]*id="([^"]*(?:estado|ruta|parte|mapa|tabla|dato)[^"]*)"[^>]*>\s*</div>',
                        html, re.I)

    return {
        "clave": clave, "url": url, "status": r.status_code, "bytes": len(html),
        "texto_menciona_estado": bool(RX_ESTADO.search(texto)),
        "texto_menciona_ruta": len(RX_RUTA.findall(texto)),
        "tablas_html": len(re.findall(r"<table", html, re.I)),
        "imgs_candidatas": imgs_fechadas[:5] or imgs[:5],
        "n_imgs": len(imgs), "n_imgs_fechadas": len(imgs_fechadas),
        "pdfs": pdfs[:5], "iframes": iframes[:3],
        "contenedores_js_vacios": vacios[:5],
        "wordpress": "wp-content" in html or "wp-json" in html,
    }


def wp_media(url: str) -> dict | None:
    """Si es WordPress, la biblioteca de medios lista los partes con fecha."""
    base = re.match(r"(https?://[^/]+)", url).group(1)
    try:
        r = get(f"{base}/wp-json/wp/v2/media?per_page=10&orderby=date&order=desc")
        if r.status_code != 200:
            return None
        items = r.json()
    except Exception:
        return None
    if not isinstance(items, list) or not items:
        return None
    return {
        "total": r.headers.get("x-wp-total"),
        "ultimos": [(x.get("date", "")[:10], (x.get("source_url") or "").split("/uploads/")[-1])
                    for x in items[:6]],
    }


if __name__ == "__main__":
    claves = sys.argv[1:] or list(SITIOS)
    salida = {}
    for k in claves:
        try:
            info = analizar(k, SITIOS[k])
            if info["wordpress"]:
                info["wp_media"] = wp_media(SITIOS[k])
        except Exception as e:
            info = {"clave": k, "url": SITIOS[k], "error": repr(e)[:160]}
        salida[k] = info
        marca = []
        if info.get("n_imgs_fechadas"):
            marca.append(f"IMG×{info['n_imgs_fechadas']}")
        if info.get("pdfs"):
            marca.append(f"PDF×{len(info['pdfs'])}")
        if info.get("iframes"):
            marca.append("IFRAME")
        if info.get("contenedores_js_vacios"):
            marca.append("JS-VACIO")
        if info.get("tablas_html"):
            marca.append(f"TABLA×{info['tablas_html']}")
        if info.get("wp_media"):
            marca.append(f"WP-MEDIA:{info['wp_media']['total']}")
        print(f"{k:18} {str(info.get('status','ERR')):5} rutas={info.get('texto_menciona_ruta',0):<4} "
              f"{' '.join(marca) or '-'}", flush=True)
    (__import__("pathlib").Path(__file__).parent / "salidas" / "barrido_provincias.json").write_text(
        json.dumps(salida, indent=1, ensure_ascii=False))
