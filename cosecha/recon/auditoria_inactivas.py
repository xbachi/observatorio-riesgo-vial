"""Audita las afirmaciones "no hay fuente pública" de sources.motivo_desactivacion.

Mismo método que barrido_provincias: buscar el dato en los seis lugares, con UA
de navegador. Existe porque una afirmación de ausencia envejece mal y nadie la
vuelve a probar.
"""
import re, time
import httpx

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
cli = httpx.Client(headers={"User-Agent": UA}, timeout=25, follow_redirects=True)

CANDIDATAS = {
    # Buenos Aires: la afirmación dice "solo noticias de obras".
    "dvba_home": "https://www.vialidad.gba.gob.ar/",
    "dvba_rutas": "https://www.vialidad.gba.gob.ar/indexprincipal.php?p=rutas_iframe",
    "dvba_estado": "https://www.vialidad.gba.gob.ar/indexprincipal.php?p=estado_rutas",
    "ba_gob": "https://www.gba.gob.ar/vialidad",
    # Santa Fe: la afirmación dice "dejó de publicar después de 2019".
    "sf_apsv": "https://www.santafe.gob.ar/index.php/web/content/view/full/111375",
    "sf_seguridadvial": "https://www.santafe.gob.ar/index.php/seguridadvial",
    "sf_dpv": "https://www.santafe.gob.ar/index.php/web/content/view/full/109756",
    "sf_estado_rutas": "https://www.santafe.gob.ar/index.php/web/content/view/full/207158",
}

RX_ESTADO = re.compile(r"transitab|intransitab|\bcorte\b|cortad|estado de (las )?rutas", re.I)
RX_RUTA = re.compile(r"\b(RN|RP|R\.?N\.?|R\.?P\.?)\s?\d{1,3}\b", re.I)

for clave, url in CANDIDATAS.items():
    time.sleep(1.0)
    try:
        r = cli.get(url)
        h = r.text
        limpio = re.sub(r"<script.*?</script>|<style.*?</style>", " ", h, flags=re.S)
        txt = re.sub(r"<[^>]+>", " ", limpio)
        imgs = [u for u in re.findall(r'<img[^>]*src="([^"]+)"', h)
                if re.search(r"/20\d\d/|20\d\d[-_]?\d\d", u)]
        pdfs = re.findall(r'href="([^"]*\.pdf[^"]*)"', h, re.I)
        marca = []
        if imgs: marca.append(f"IMG-FECHADA×{len(imgs)}")
        if pdfs: marca.append(f"PDF×{len(pdfs)}")
        if re.findall(r"<table", h, re.I): marca.append("TABLA")
        if re.findall(r'<iframe[^>]*src="([^"]+)"', h): marca.append("IFRAME")
        print(f"{clave:20} {r.status_code} rutas={len(RX_RUTA.findall(txt)):<4} "
              f"estado={bool(RX_ESTADO.search(txt))!s:<5} {' '.join(marca) or '-'}")
        if imgs: print("      imgs:", imgs[:3])
        if pdfs: print("      pdfs:", pdfs[:3])
    except Exception as e:
        print(f"{clave:20} ERR {repr(e)[:70]}")
