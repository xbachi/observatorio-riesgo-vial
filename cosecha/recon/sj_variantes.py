import re, httpx
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
cli = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
r = cli.get("https://sisanjuan.gob.ar/23-servicios/parte-de-rutas?start=100")
urls = sorted(set(re.findall(r'href="(/23-parte-de-rutas/[^"]+)"', r.text)))
for u in urls[:2]:
    t = cli.get("https://sisanjuan.gob.ar" + u).text
    m = re.search(r'<div class="itemFullText">(.*?)</div>', t, re.S)
    print("=" * 70); print(u)
    if m:
        b = re.sub(r"<[^>]+>", " | ", m.group(1))
        print(re.sub(r"(\s*\|\s*)+", " | ", b)[:1400])
