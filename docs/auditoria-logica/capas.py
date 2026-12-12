"""Prueba de lectura sobre ops/piloto.sql recién instalado, con provincias y zonas.

Desde ingest con la web local en 36219 apuntando a observatorio_piloto,
ejecutar .venv/bin/python ../docs/auditoria-logica/capas.py.
"""
import argparse
import gzip
import json
from datetime import datetime

import httpx



def probar(c):
    def get(path="", codigo=200, **param):
        r = c.get(path, params=param)
        assert r.status_code == codigo, (path, param, r.status_code, r.text[:200])
        if codigo == 200 and path != "catalogo":
            assert "no-store" in r.headers["cache-control"]
        return r.json()

    pais = get()
    assert pais["simulacion"], "Se requiere un piloto local"
    assert (pais["total"], len(pais["puntos"]), pais["sin_ubicacion"]) == (21, 20, 1)
    assert (pais["oficiales"], pais["estimaciones"], pais["pendientes"]) == (2, 7, 2)
    assert {q["id"] for q in pais["puntos"]} == {q["id"] for q in pais["casos"] if q["lat"] is not None}
    assert [q["posicion"] for q in pais["casos"]] == list(range(1, 22))
    assert all(q["probabilidad"] is None for q in pais["casos"] if q["clase"] == "oficial")
    assert get(buscar="RN 3")["total"] == 3
    assert {q["ruta"] for q in get(buscar="RN 3")["casos"]} == {"RN3"}
    assert get(buscar="Saenz Pena")["total"] == 1
    assert get(clase="pendientes")["total"] == 2
    assert get(ventana=168)["total"] > pais["total"]
    ahora = get(ventana=0)
    assert ahora["oficiales"] == 1 and ahora["estimaciones"] == 0
    assert not get(ventana=0, buscar="Comodoro")["casos"]
    assert get(buscar="Pergamino")["sin_ubicacion"] == 1
    assert get(area="-76,-56,-51,-20", buscar="Pergamino")["total"] == 0
    recorte = get(area="-90,-57,-36,-19")
    assert len(recorte["puntos"]) == recorte["total"] == 20
    assert {q["id"] for q in recorte["puntos"]} == {q["id"] for q in recorte["casos"]}
    assert not get(buscar="Jáchal")["casos"]
    cerca = get(provincia="Santa Fe")
    assert [q["id"] for q in cerca["casos"]] == [q["id"] for q in get(area="-62,-34,-60,-32")["casos"]]
    parte, pronostico = cerca["casos"]
    assert parte["conflicto"] and parte["pendiente"] and parte["nivel"] == "revisar"
    assert pronostico["clase"] == "estimacion" and len(pronostico["tramos"]) == 2
    assert get(caso=pronostico["id"])["encontrado"]
    assert not get(provincia="Mendoza", caso=pronostico["id"])["encontrado"]
    catalogo = get("catalogo")
    assert len(catalogo["provincias"]) == 24 and len(catalogo["zonas"]) >= 100
    assert get(zona=816)["total"] >= 1
    print("Portada, zonas, vigencia, agrupación y selección correctas.")

    corte = pais["corte"]
    capas = {}
    nombres = "pna rios embalses estaciones pronostico sismos focos volcanes fwi pasos smn rutas".split()
    for nombre in nombres:
        for filtros in ({}, {"provincia": "Santa Fe"}):
            resultado = get("capas/" + nombre, corte=corte, **filtros)
            assert resultado["corte"] == corte
            assert not resultado["filtro_sin_cartografia"]
            assert len(resultado["datos"]) == resultado["total"]
            for punto in resultado["datos"]:
                assert punto["fuente"] and "contenido_texto" not in punto
                if punto["captura"]:
                    assert datetime.fromisoformat(punto["captura"]) <= datetime.fromisoformat(corte)
                if punto["tipo"] == "medicion":
                    assert datetime.fromisoformat(punto["fecha"]) <= datetime.fromisoformat(corte)
            if not filtros:
                capas[nombre] = resultado["datos"]
                assert capas[nombre], nombre
            elif nombre == "pna":
                assert [q["valor"] for q in resultado["datos"]] == [5.15]
    respuesta = c.get("capas/rutas", params={"corte": corte})
    token = respuesta.headers["x-version-capa"]
    mismos = c.get("capas/rutas", headers={"X-Version-Capa": token}).json()
    assert mismos["sin_cambios"] and mismos["corte"] >= corte and "datos" not in mismos
    otros = c.get("capas/rutas", params={"provincia": "Mendoza"}, headers={"X-Version-Capa": token}).json()
    assert 0 < len(otros["datos"]) < len(capas["rutas"])
    comprimida = c.get("capas/smn", headers={"Accept": "application/gzip, application/json"})
    assert comprimida.headers["content-type"] == "application/gzip"
    contenido = json.loads(gzip.decompress(comprimida.content))
    assert contenido["total"] >= 100
    normal = c.get("capas/smn", headers={"Accept-Encoding": "gzip"})
    assert normal.json()["datos"] == contenido["datos"]
    rosario, posadas = capas["pna"]
    assert rosario["valor"] == 5.15 and rosario["estado"] == "Umbral de alerta"
    assert posadas["estado"] == "Umbrales en conflicto"
    assert capas["rios"][0]["unidad"] == "cm"
    assert capas["estaciones"][0]["detalle"]["Lluvia (mm)"] == 0
    assert capas["pronostico"][0]["valor"] == 46
    assert get("capas/pronostico", ventana=72, corte=corte)["datos"][0]["estado"] == "Lluvia parcial"
    assert [p["estado"] for p in capas["pasos"]] == ["Abierto", "Parte antiguo"]
    zona, = get("capas/smn", zona=816, corte=corte)["datos"]
    assert zona["estado"] == "alta" and zona["avisos"][0]["evento"] == get(zona=816, buscar="sierras")["casos"][0]["evento_id"]
    assert capas["volcanes"][0]["tipo"] == "catalogo"
    for filtros in ({"ventana": 8}, {"area": "1,4,0,3"}, {"caso": "xx"}, {"zona": -1},
                    {"nivel": "cerrado"}, {"pagina": 0}):
        assert "error" in get(codigo=400, **filtros)
    assert "error" in get("capas/pna", codigo=400, corte="2000-01-01T10:00:00Z")
    assert "error" in get("capas/desconocida", codigo=404)
    print("12 capas nacionales y provinciales, corte temporal y rechazo de filtros inválidos correctos.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=36219)
    opciones = parser.parse_args()
    base = f"http://127.0.0.1:{opciones.puerto}/api/nucleo/situacion"
    with httpx.Client(base_url=base, timeout=60, trust_env=False, follow_redirects=True) as cliente:
        probar(cliente)
