"""Mide el vocabulario REAL de estados del parte de San Juan sobre N partes."""
import re, sys, json
from collections import Counter
import httpx

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
cli = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
IDX = "https://sisanjuan.gob.ar/23-servicios/parte-de-rutas?start={}"

def links(start):
    r = cli.get(IDX.format(start))
    return sorted(set(re.findall(r'href="(/23-parte-de-rutas/[^"]+)"', r.text)))

if __name__ == "__main__":
    urls = []
    for s in (0, 10, 20, 100, 200):
        urls += links(s)
    urls = sorted(set(urls))[:int(sys.argv[1]) if sys.argv[1:] else 20]
    negritas, deptos, rutas = Counter(), Counter(), Counter()
    ok = 0
    for u in urls:
        try:
            t = cli.get("https://sisanjuan.gob.ar" + u).text
        except Exception:
            continue
        m = re.search(r'<div class="itemFullText">(.*?)</div>', t, re.S)
        if not m:
            continue
        ok += 1
        cuerpo = m.group(1)
        for b in re.findall(r"<b>(.*?)</b>", cuerpo, re.S):
            b = re.sub(r"<[^>]+>", "", b).strip()
            if re.match(r"^(RP|RN|R\.?P|R\.?N)\s*\d", b):
                rutas[b.split(":")[0].strip()] += 1
            elif b:
                negritas[b] += 1
        for p in re.findall(r"<p>(.*?)</p>", cuerpo, re.S):
            p = re.sub(r"<[^>]+>", "", p).strip()
            if p and len(p) < 60 and not re.search(r"Vialidad|informa|precaución en zona", p):
                deptos[p] += 1
    print(f"partes leidos: {ok}/{len(urls)}")
    print("\nNEGRITAS que no son ruta (candidatas a estado):")
    for k, v in negritas.most_common(40):
        print(f"  {v:4}  {k[:90]}")
    print("\nDEPARTAMENTOS:", dict(deptos.most_common(20)))
    print("\nRUTAS distintas:", len(rutas))
