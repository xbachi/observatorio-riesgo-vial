"""Detector de vocabulario faltante: lineas que NOMBRAN una ruta pero que el
parser no logra clasificar. Cada una es una variante que estamos perdiendo."""
import re, sys, time
from collections import Counter
sys.path.insert(0, "/Users/sebpelella/logisticaapp/ingest")
import httpx
from sources.provincias.san_juan.fuente import RE_CUERPO, bloques, ruta_de, tipo_y_severidad

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
cli = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
PAUSA_S = 1.5  # sisanjuan.gob.ar responde 403 si se lo baja a ritmo de scraper


def get(url: str):
    time.sleep(PAUSA_S)
    return cli.get(url)

if __name__ == "__main__":
    urls = []
    for s in (0, 10, 20, 50, 100, 150, 200):
        r = get(f"https://sisanjuan.gob.ar/23-servicios/parte-de-rutas?start={s}")
        urls += re.findall(r'href="(/23-parte-de-rutas/[^"]+)"', r.text)
    urls = sorted(set(urls))
    perdidas, total, clasificadas, partes = Counter(), 0, 0, 0
    for u in urls:
        try:
            t = get("https://sisanjuan.gob.ar" + u).text
        except Exception:
            continue
        m = RE_CUERPO.search(t)
        if not m:
            continue
        partes += 1
        for e in bloques(m.group(1)):
            if not ruta_de(e["texto"]):
                continue
            total += 1
            if tipo_y_severidad(e["texto"]):
                clasificadas += 1
            else:
                perdidas[re.sub(r"^R\.?\s?[PN]\.?\s*N?[º°]?\s*\d+\s*[–-]?\s*", "", e["texto"])[:95]] += 1
    print(f"partes: {partes} | lineas con ruta: {total} | clasificadas: {clasificadas} "
          f"({100*clasificadas/max(1,total):.1f}%) | PERDIDAS: {total-clasificadas}")
    for k, v in perdidas.most_common(25):
        print(f"  {v:3}  {k}")
