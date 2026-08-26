#!/usr/bin/env python3
"""Emite en JSON TODOS los numeros que cita `observatorio-estado-<fecha>.html`.

Existe por la regla de `docs/salidas/LEEME.md`: **los numeros del documento no se
editan a mano**. Cada cifra del HTML tiene que aparecer tambien en esta salida, y
si una se desactualiza se vuelve a medir en vez de ajustar el texto.

    cd ingest && uv run python ../docs/salidas/medir_estado.py            # JSON
    cd ingest && uv run python ../docs/salidas/medir_estado.py --tabla    # legible

Lo que NO hace: no corre el backtest ni `cli.py cobertura` (son caros y tienen su
propio comando). Esos dos se corren aparte y su salida se cita con la fecha en que
se corrio; el script trae los conteos crudos que los sostienen.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ingest"))

from core.db import conexion  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]

# Familia de cada fuente. Es una agrupacion CURADA para el documento: `sources`
# no tiene columna de familia (`tipo` es api/scraper/rss y `categoria_confianza`
# es oficial/medio/tomtom/gremial, que responden otra pregunta). Se declara aca
# para que el reparto del grafico sea auditable y no un criterio implicito.
FAMILIAS: dict[str, tuple[str, ...]] = {
    "vial": (
        "vialidad_nacional", "vialidad_cordoba", "vialidad_mendoza",
        "vialidad_neuquen", "vialidad_san_juan", "vialidad_santa_cruz_agvp",
        "vialidad_buenos_aires", "vialidad_santa_fe", "dvba", "rutas_ra",
        "ruta0", "tomtom", "dnv_obras", "sigvial",
    ),
    "meteorologica": (
        "smn_alertas", "smn_acp", "smn_cap", "clima", "ensemble_clima",
        "clima_ensemble", "calidad_aire", "tiepre", "ohmc", "reanalisis",
        "pronostico_pasado",
    ),
    "hidrologica": (
        "ana", "dmh_py", "ina", "ina_wfs", "ina_pluviometros", "ina_pma",
        "ina_pronostico", "inundacion", "pna", "pna_web", "orsep", "shn",
        "conae",
    ),
    "frontera": ("pasos_ar", "pasos_cl", "pasos_gna"),
    "fuego": ("snmf", "focos_viirs", "fwi"),
    "geologica": ("inpres", "sernageomin_alertas", "segemar"),
    "medios": ("medios", "fadeeac"),
    "catalogo": ("aparcaderos", "siname_eventos", "manual"),
}


def familia_de(clave: str) -> str:
    for fam, claves in FAMILIAS.items():
        if clave in claves:
            return fam
    return "sin_clasificar"


def _uno(cur, sql: str):
    cur.execute(sql)
    fila = cur.fetchone()
    if fila is None:
        return None
    return fila if len(fila) > 1 else next(iter(fila.values()))


def _filas(cur, sql: str) -> list[dict]:
    cur.execute(sql)
    return [dict(f) for f in cur.fetchall()]


def medir_repo() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=RAIZ, capture_output=True, text=True, check=True
        ).stdout.strip()

    primer = git("log", "--reverse", "--format=%ad", "--date=short").splitlines()[0]
    ultimo = git("log", "-1", "--format=%ad", "--date=short")
    return {
        "primer_commit": primer,
        "ultimo_commit": ultimo,
        "commits": int(git("rev-list", "--count", "HEAD")),
        "archivos_de_test": len(list((RAIZ / "ingest" / "tests").glob("*.py"))),
        "migraciones": len(list((RAIZ / "db" / "migrations").glob("*.sql"))),
        "pantallas_web": len(list((RAIZ / "web" / "app").rglob("page.tsx"))),
        "loc_tsx": sum(
            len(p.read_text(errors="replace").splitlines())
            for p in (RAIZ / "web" / "app").rglob("*.tsx")
        ),
        # Deuda visible de R1 en FALTANTES.md: fuentes que arman su propio cliente
        # en vez de usar `core/http.cliente(clave)`.
        "clientes_http_propios": int(
            subprocess.run(
                ["grep", "-rn", "httpx.Client(", "ingest/sources", "--include=*.py"],
                cwd=RAIZ, capture_output=True, text=True,
            ).stdout.count("\n")
        ),
    }


def medir_base() -> dict:
    m: dict = {}
    with conexion() as c, c.cursor() as cur:
        m["fuentes"] = _uno(cur, """
            SELECT count(*) total, count(*) FILTER (WHERE activa) activas,
                   count(*) FILTER (WHERE pausada_hasta > now()) pausadas
              FROM sources""")
        m["pipeline"] = {
            "raw_documents": _uno(cur, "SELECT count(*) FROM raw_documents"),
            "observations": _uno(cur, "SELECT count(*) FROM observations"),
            "events": _uno(cur, "SELECT count(*) FROM events"),
            "amenazas": _uno(cur, "SELECT count(*) FROM amenazas"),
        }
        m["observaciones_por_extractor"] = {
            f["extraido_por"]: f["count"]
            for f in _filas(cur, "SELECT extraido_por, count(*) FROM observations GROUP BY 1")
        }
        m["eventos"] = _uno(cur, """
            SELECT count(*) FILTER (WHERE estado='activo') activos,
                   count(*) FILTER (WHERE estado='activo' AND geom IS NULL) activos_sin_geom
              FROM events""")
        m["corridas"] = _uno(cur, """
            SELECT count(*) total, count(*) FILTER (WHERE estado='ok') ok,
                   min(iniciada_en)::date desde, max(iniciada_en)::date hasta
              FROM ingestion_runs""")
        m["alertas"] = _uno(cur, """
            SELECT count(*) emitidas,
                   count(*) FILTER (WHERE entrega = 'sin_canal') sin_canal,
                   count(*) FILTER (WHERE entregada_en IS NOT NULL) entregadas
              FROM alertas""")
        m["red_vial"] = _uno(cur, """
            SELECT count(*) tramos, count(elevacion_m) con_elevacion FROM red_vial""")
        m["mediciones"] = {
            "weather_samples": _uno(cur, "SELECT count(*) FROM weather_samples"),
            "impactos": _uno(cur, "SELECT count(*) FROM impactos"),
            "eventos_historicos": _uno(cur, "SELECT count(*) FROM eventos_historicos"),
        }
        # Match de las vialidades PROVINCIALES: es el hueco 4 del documento, y la
        # unica evidencia de que se puede cerrar (Santa Cruz publica la traza).
        m["viales_provinciales"] = _uno(cur, r"""
            SELECT count(*) observaciones,
                   count(*) FILTER (WHERE om.tramos > 0) en_tramo
              FROM observations o
              JOIN sources s ON s.id = o.source_id
              LEFT JOIN observacion_match om ON om.observation_id = o.id
             WHERE s.clave LIKE 'vialidad\_%' AND s.clave <> 'vialidad_nacional'""")
        # Cuanto crece la tabla de inferencias por dia: es la pregunta de escala.
        m["amenazas_por_dia"] = _filas(cur, """
            SELECT calculado_en::date dia, count(*) filas
              FROM amenazas GROUP BY 1 ORDER BY 1""")
        m["dlq_pendientes"] = _uno(cur, "SELECT count(*) FROM parse_failures")
        m["amenaza_vigente"] = {
            f["estado"]: f["count"]
            for f in _filas(cur, "SELECT estado, count(*) FROM amenaza_vigente GROUP BY 1")
        }
        # Serie diaria: es el grafico "10 dias de vida".
        m["por_dia"] = _filas(cur, """
            SELECT dia::date AS dia,
                   (SELECT count(*) FROM raw_documents r
                     WHERE r.capturado_en >= dia AND r.capturado_en < dia + interval '1 day') crudos,
                   (SELECT count(*) FROM events e
                     WHERE e.primera_vez_visto >= dia AND e.primera_vez_visto < dia + interval '1 day') eventos
              FROM generate_series(
                     (SELECT min(iniciada_en)::date FROM ingestion_runs),
                     (SELECT max(iniciada_en)::date FROM ingestion_runs),
                     interval '1 day') dia
             ORDER BY 1""")
        # Fuentes por familia, separando las que producen HECHOS de las que sólo
        # dejan series de medicion. La distincion es la del CLAUDE.md y es la que
        # explica por que 48 fuentes no son 48 productores de eventos.
        filas = _filas(cur, """
            SELECT s.clave, s.activa,
                   (SELECT count(*) FROM observations o WHERE o.source_id = s.id) observaciones
              FROM sources s ORDER BY s.clave""")
        por_familia: dict[str, dict] = {}
        for f in filas:
            fam = por_familia.setdefault(
                familia_de(f["clave"]),
                {"fuentes": 0, "activas": 0, "con_observaciones": 0, "claves": []},
            )
            fam["fuentes"] += 1
            fam["activas"] += int(bool(f["activa"]))
            fam["con_observaciones"] += int(f["observaciones"] > 0)
            fam["claves"].append(f["clave"])
        m["fuentes_por_familia"] = por_familia
        m["sin_clasificar"] = por_familia.get("sin_clasificar", {}).get("claves", [])
    return m


def main() -> int:
    datos = {"repo": medir_repo(), **medir_base()}
    if "--tabla" in sys.argv:
        def imprimir(d, sangria=0):
            for k, v in d.items():
                if isinstance(v, dict) and not any(isinstance(x, list) for x in v.values()):
                    print("  " * sangria + f"{k}:")
                    imprimir(v, sangria + 1)
                elif isinstance(v, (list, dict)):
                    print("  " * sangria + f"{k}: ({len(v)} entradas)")
                else:
                    print("  " * sangria + f"{k}: {v}")
        imprimir(datos)
    else:
        print(json.dumps(datos, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
