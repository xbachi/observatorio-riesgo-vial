"""Paso 1: inventario de capturas Wayback de las páginas de detalle de pasos internacionales."""
import json
from collections import Counter
from comun import cdx, DATA

PATRON = "argentina.gob.ar/seguridad/pasosinternacionales/detalle/*"

if __name__ == "__main__":
    capturas = cdx(PATRON, filter="statuscode:200", limit=100000)
    DATA.mkdir(exist_ok=True)
    (DATA / "capturas_pasos.json").write_text(json.dumps(capturas, indent=0))
    print("capturas:", len(capturas))
    print("por año:", sorted(Counter(c["timestamp"][:4] for c in capturas).items()))
    print("páginas distintas:", len({c["original"] for c in capturas}))
    print("con mismo digest que otra:", len(capturas) - len({c["digest"] for c in capturas}))
