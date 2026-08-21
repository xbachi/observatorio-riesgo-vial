"""Wayback CDX: snapshots por año e intervalo mediano, por URL candidata."""
import statistics, sys
from collections import Counter
from datetime import datetime
from comun import get, guardar

CANDIDATAS = {
    "dnv_argob": "argentina.gob.ar/transporte/vialidad-nacional/estado-de-rutas",
    "dnv_viejo": "vialidad.gob.ar/estado-de-rutas*",
    "dnv_transit": "transitabilidad.vialidad.gob.ar*",
    "dnv_viejo2": "vialidad.gov.ar/*rutas*",
    "pasos_argob": "argentina.gob.ar/seguridad/pasosinternacionales*",
    "pasos_gna_viejo": "gendarmeria.gob.ar/pasos*",
    "ruta0": "ruta0.com/*",
    "rutas_ar": "rutas.ar*",
    "dvba": "vialidad.gba.gob.ar/*",
    "cba": "vialidad.cba.gov.ar/*",
    "santafe": "santafe.gov.ar/*vialidad*",
    "mendoza": "vialidad.mendoza.gov.ar/*",
    "neuquen": "dpvneuquen.gob.ar/*",
    "rionegro": "dpv.rionegro.gov.ar/*",
    "chile_pasos": "pasosfronterizos.gob.cl/*",
    "chile_pasos_viejo": "pasosfronterizos.gob.cl/complejos-fronterizos*",
}


def sondear(patron, limite=30000):
    url = ("http://web.archive.org/cdx/search/cdx?url=" + patron +
           "&output=json&fl=timestamp,original,statuscode,digest&filter=statuscode:200"
           f"&collapse=digest&limit={limite}")
    r = get(url)
    r.raise_for_status()
    filas = r.json()[1:] if r.text.strip() else []
    ts = sorted(datetime.strptime(f[0], "%Y%m%d%H%M%S") for f in filas)
    anios = Counter(t.year for t in ts)
    gaps = [(b - a).total_seconds() / 3600 for a, b in zip(ts, ts[1:])]
    urls = Counter(f[1] for f in filas).most_common(8)
    return {
        "patron": patron, "snapshots_200_digest_distinto": len(filas),
        "por_anio": dict(sorted(anios.items())),
        "intervalo_mediano_h": round(statistics.median(gaps), 1) if gaps else None,
        "intervalo_mediano_h_ultimos_2_anios": round(statistics.median(
            [(b - a).total_seconds() / 3600 for a, b in zip(ts, ts[1:]) if a.year >= 2024]), 1)
        if any(t.year >= 2024 for t in ts[1:]) else None,
        "urls_mas_frecuentes": urls, "truncado": len(filas) >= limite,
    }


if __name__ == "__main__":
    claves = sys.argv[1:] or list(CANDIDATAS)
    res = {}
    for k in claves:
        try:
            res[k] = sondear(CANDIDATAS[k])
            print(k, res[k]["snapshots_200_digest_distinto"], res[k]["intervalo_mediano_h"], res[k]["por_anio"])
        except Exception as e:
            res[k] = {"patron": CANDIDATAS[k], "error": repr(e)}
            print(k, "ERROR", repr(e)[:120])
    guardar("cdx", res)
