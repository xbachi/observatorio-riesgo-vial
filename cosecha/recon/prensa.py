"""Prensa provincial: ¿RSS accesible? ¿hay notas de corte con hora? ¿alguna con reapertura?"""
import re
import feedparser
from comun import get, guardar

DIARIOS = {
    "ellitoral_ctes": "https://www.ellitoral.com.ar/rss",
    "diarionorte_chaco": "https://www.diarionorte.com/rss",
    "lamañana_formosa": "https://www.xn--lamaana-7za.com/rss",
    "unosantafe": "https://www.unosantafe.com.ar/rss/ultimas-noticias.xml",
    "unoentrerios": "https://www.unoentrerios.com.ar/rss/ultimas-noticias.xml",
    "losandes_mza": "https://www.losandes.com.ar/rss/",
    "lmneuquen": "https://www.lmneuquen.com/rss/ultimas-noticias.xml",
    "rionegro": "https://www.rionegro.com.ar/feed/",
    "eldiariochubut": "https://www.elchubut.com.ar/rss",
    "laopinionaustral_sc": "https://laopinionaustral.com.ar/feed/",
    "lavoz_cba": "https://www.lavoz.com.ar/arc/outboundfeeds/rss/?outputType=xml",
    "lacapital_sf": "https://www.lacapital.com.ar/rss/ultimas-noticias.xml",
}
RX = re.compile(r"corte|cortad|intransitable|habilitad|reabri|reapertura", re.I)

if __name__ == "__main__":
    res = {}
    for k, url in DIARIOS.items():
        try:
            r = get(url)
            f = feedparser.parse(r.text)
            items = f.entries
            rel = [e for e in items if RX.search(e.get("title", "") + e.get("summary", ""))]
            res[k] = {"url": url, "status": r.status_code, "items": len(items), "relevantes": len(rel),
                      "titulos": [e.get("title", "")[:100] for e in rel[:5]],
                      "con_fecha": sum(1 for e in items if e.get("published"))}
        except PermissionError:
            res[k] = {"url": url, "robots": "PROHIBIDO"}
        except Exception as e:
            res[k] = {"url": url, "error": repr(e)[:150]}
        print(k, {a: b for a, b in res[k].items() if a not in ("url", "titulos")})
    guardar("prensa", res)
