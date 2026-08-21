"""URLs exactas de estado: serie de snapshots + contenido de 1 snapshot (¿trae la tabla o es JS?)."""
import re, statistics, sys
from collections import Counter
from datetime import datetime
from comun import get, guardar

EXACTAS = {
    "dnv_estado": ("www.argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas", r"corte|transitabilidad|RN ?\d+|Ruta"),
    "dnv_sheet": ("docs.google.com/spreadsheets/d/17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk*", r"RN|Ruta"),
    "pasos_listado": ("www.argentina.gob.ar/seguridad/pasosinternacionales/listado", r"Habilitado|Cerrado|habilitado|cerrado"),
    "pasos_home": ("www.argentina.gob.ar/seguridad/pasosinternacionales", r"Habilitado|Cerrado|habilitado|cerrado"),
    "pasos_cristo": ("www.argentina.gob.ar/seguridad/pasosinternacionales/detalle/ruta/29/Cristo-Redentor", r"Habilitado|Cerrado|habilitado|cerrado|Estado"),
    "gna_pasos": ("www.gendarmeria.gob.ar/pasos-fronterizos/", r"habilitado|cerrado|HABILITADO|CERRADO"),
    "ruta0_estado": ("www.ruta0.com/estado-de-rutas*", r"corte|Corte"),
    "ruta0_cortes": ("www.ruta0.com/*corte*", r"corte|Corte"),
    "mendoza_estado": ("www.vialidad.mendoza.gov.ar/index.php?id_menu=51", r"corte|Corte|transitab|Transitab|nieve"),
    "mendoza_50": ("www.vialidad.mendoza.gov.ar/index.php?id_menu=50", r"corte|Corte|transitab|Transitab"),
    "dvba_home": ("www.vialidad.gba.gob.ar/", r"corte|Corte|estado"),
    "chile_home": ("www.pasosfronterizos.gob.cl/", r"Habilitado|Cerrado|HABILITADO|CERRADO|Abierto"),
    "chile_complejos": ("www.pasosfronterizos.gob.cl/complejos_pais.html", r"Habilitado|Cerrado|HABILITADO|CERRADO"),
    "chile_libertadores": ("www.pasosfronterizos.gob.cl/cf_loslibertadores.html", r"Habilitado|Cerrado|HABILITADO|CERRADO|Abierto"),
}


def serie(patron):
    r = get("http://web.archive.org/cdx/search/cdx?url=" + patron +
            "&output=json&fl=timestamp,original,statuscode,digest&filter=statuscode:200&collapse=digest&limit=20000")
    r.raise_for_status()
    filas = r.json()[1:] if r.text.strip() else []
    ts = sorted(datetime.strptime(f[0], "%Y%m%d%H%M%S") for f in filas)
    gaps = [(b - a).total_seconds() / 3600 for a, b in zip(ts, ts[1:])]
    g24 = [(b - a).total_seconds() / 3600 for a, b in zip(ts, ts[1:]) if a.year >= 2024]
    return filas, {
        "n": len(filas), "por_anio": dict(sorted(Counter(t.year for t in ts).items())),
        "mediana_h": round(statistics.median(gaps), 1) if gaps else None,
        "mediana_h_desde_2024": round(statistics.median(g24), 1) if g24 else None,
        "p90_h": round(sorted(gaps)[int(len(gaps) * .9)], 1) if gaps else None,
    }


def muestra(fila, regex):
    ts, orig = fila[0], fila[1]
    r = get(f"http://web.archive.org/web/{ts}id_/{orig}")
    html = r.text
    hits = re.findall(regex, html)
    return {"snapshot": f"https://web.archive.org/web/{ts}/{orig}", "bytes": len(html),
            "coincidencias_regex": len(hits), "muestra": Counter(hits).most_common(5),
            "parece_js": bool(re.search(r"<(app-root|div id=\"root\"|div id=\"app\")", html)) and len(hits) < 3}


if __name__ == "__main__":
    res = {}
    for k, (pat, rx) in EXACTAS.items():
        if sys.argv[1:] and k not in sys.argv[1:]:
            continue
        try:
            filas, s = serie(pat)
            res[k] = {"patron": pat, **s}
            if filas:
                ultimo = max(filas, key=lambda f: f[0])
                res[k]["muestra_ultimo"] = muestra(ultimo, rx)
                viejo = min(filas, key=lambda f: f[0])
                res[k]["muestra_primero"] = muestra(viejo, rx)
            print(k, s["n"], s["mediana_h"], s["por_anio"], res[k].get("muestra_ultimo", {}).get("coincidencias_regex"))
        except Exception as e:
            res[k] = {"patron": pat, "error": repr(e)}
            print(k, "ERROR", repr(e)[:150])
    guardar("cdx_exactas", res)
