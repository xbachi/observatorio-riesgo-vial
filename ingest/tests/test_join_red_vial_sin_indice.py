"""El JOIN cartesiano que tildó la máquina 44 minutos (2026-08-19), como propiedad
verificada sobre el CÓDIGO (no necesita Postgres).

QUÉ PASÓ
========
Un script exploratorio (ya no está en el repo) unía una CTE de 8.748 parámetros
(2.916 geometrías GeoJSON inline en un `VALUES`) contra `red_vial` así:

    JOIN red_vial r ON ST_Intersects(r.geom::geometry, ST_SetSRID(ST_GeomFromGeoJSON(c.gj), 4326))

`red_vial.geom` es `geography` y tiene índice GiST sobre ese tipo (`ix_red_vial_geom`).
El cast `::geometry` lo anula: el planner no tiene índice que evaluar la condición
y sale por producto cartesiano — 20.345 × 2.916 ≈ 59,3 M comparaciones, paralelizado
en 1 líder + 2 workers que materializaban la CTE completa cada uno (~15 GB por
proceso), swap masivo, Postgres caído y el scheduler arrastrado 44 minutos.

Guardas medidas y aplicadas el mismo día (ver CLAUDE.md, `docs/PROXIMOS-PASOS.md`):
`ALTER DATABASE observatorio SET statement_timeout = '30s'` corta cualquier
query que se escape así de rápido; la única operación legítima que no entra en
30 s (`core.probabilidad.reconstruir_match`, ~2 min 43 s medidos) sube su propio
límite con `SET LOCAL` antes de llamar a `match_geo_reconstruir`. Ese es el
cinturón. Este archivo es el otro: que el patrón sea detectable en el código
ANTES de llegar a ejecutarse, no sólo cortado en caliente.

QUÉ SE PROHÍBE Y QUÉ NO
========================
No se prohíbe `::geometry` en general — el repo lo usa legítimamente en varios
lugares (`ST_LineInterpolatePoint` sobre una lista acotada de ids en
`core/backtest.py`, un `ST_Equals` post-join-por-`id` en `sources/red_vial/ign.py`).
Y hay UN caso, deliberado y medido, donde `red_vial` SÍ participa de un `JOIN`
con `::geometry` de por medio (`sources/red_vial/provincias.py`, migración 096):
ahí `red_vial` entra por `rv.id = c.tramo_id` —igualdad por PK, no espacial— y el
cast vive en la condición de OTRO `JOIN`, contra `provincias_partes`, que tiene su
propio índice GiST nativo (`geometry`, no `geography`) y además está subdividido
(`ST_Subdivide`) para que ese índice sirva de algo. Documentado ahí mismo: sin
subdividir tardaba >10 min, con índice + subdivisión, 2,4 s.

Lo que este test prohíbe es la forma EXACTA que anuló el índice el 2026-08-19:
`red_vial` como target directo de un `JOIN ... ON` cuya condición castea SU
PROPIO `geom` a `geometry`. `test_el_detector_no_marca_el_join_por_id_de_provincias_py`
fija que esa distinción es real y no un accidente de regex.

Regla (CLAUDE.md): todo cruce geométrico contra `red_vial` va con `ST_DWithin`
sobre `geography`, sin cast, y las geometrías de entrada en tabla temporal —
nunca inline en un `VALUES`.
"""

from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# `JOIN red_vial <alias> ON <condición>`, hasta el próximo JOIN/WHERE/GROUP/
# ORDER o el fin del string SQL. Cubre `AS alias` y alias pegado. La condición
# capturada es SOLO la de ESE join —no la del resto de la sentencia—, que es
# justamente lo que separa este caso del de `provincias.py` (ver docstring).
RE_JOIN_RED_VIAL = re.compile(
    r"\bJOIN\s+red_vial\s+(?:AS\s+)?(\w+)\s+ON\s+(.*?)"
    r"(?=\bJOIN\b|\bWHERE\b|\bGROUP\b|\bORDER\b|\"\"\"|$)",
    re.IGNORECASE | re.DOTALL,
)


def _archivos_con_sql() -> list[Path]:
    """`core/`, `sources/` y `cli.py`: donde vive el SQL de la aplicación.

    `tests/` queda afuera a propósito — los fixtures de ESTE archivo reproducen
    el antipatrón adentro de un string de Python para probar el detector, y no
    pueden autodescalificarse.
    """
    archivos = list((RAIZ / "core").rglob("*.py"))
    archivos.extend((RAIZ / "sources").rglob("*.py"))
    archivos.append(RAIZ / "cli.py")
    return archivos


def _joins_red_vial_con_cast_propio(texto: str) -> list[tuple[int, str]]:
    """`[(línea, alias)]` de cada `JOIN red_vial <alias> ON ...` cuya PROPIA
    condición castea `<alias>.geom` a `geometry`."""
    hallazgos = []
    for m in RE_JOIN_RED_VIAL.finditer(texto):
        alias, condicion = m.group(1), m.group(2)
        if re.search(rf"\b{re.escape(alias)}\.geom\s*::\s*geometry\b", condicion):
            linea = texto.count("\n", 0, m.start()) + 1
            hallazgos.append((linea, alias))
    return hallazgos


def test_ningun_join_a_red_vial_castea_su_propio_geom_a_geometry():
    """El cast en el JOIN de `red_vial` anula su índice GiST (`geography`) y
    abre la puerta al producto cartesiano que tildó la máquina el 2026-08-19.
    `ST_DWithin` sobre `geography`, sin cast, no lo necesita — y es lo que usan
    hoy los ~20 JOIN contra `red_vial` del repo (`core/probabilidad.py`,
    `core/impactos.py`, `sources/orsep`, `sources/reanalisis`, `sources/segemar`...).
    """
    hallazgos = []
    for archivo in _archivos_con_sql():
        for linea, alias in _joins_red_vial_con_cast_propio(archivo.read_text(encoding="utf-8")):
            hallazgos.append(f"{archivo.relative_to(RAIZ)}:{linea} (alias {alias})")
    assert not hallazgos, (
        f"JOIN contra red_vial que castea su propio geom a geometry: {hallazgos}. "
        "Usá ST_DWithin sobre geography sin cast (ver CLAUDE.md 'Convenciones'), "
        "y si la geometría de entrada viene de afuera, cargala en una tabla "
        "temporal — nunca inline en un VALUES."
    )


def test_el_detector_atrapa_el_patron_que_tildo_la_maquina():
    """Reproducción chica del incidente 2026-08-19: si esto no se detecta, el
    test de arriba pasa por vacuidad y no está probando nada."""
    culpable = """
        WITH cursos AS (SELECT * FROM (VALUES (%s,%s,%s)) AS t(fna,gna,gj))
        SELECT count(*) FROM cursos c
          JOIN red_vial r ON ST_Intersects(r.geom::geometry, ST_SetSRID(ST_GeomFromGeoJSON(c.gj),4326))
    """
    hallazgos = _joins_red_vial_con_cast_propio(culpable)
    assert hallazgos == [(4, "r")]


def test_el_detector_no_marca_el_join_por_id_de_provincias_py():
    """El caso real y legítimo del repo (`sources/red_vial/provincias.py`,
    migración 096): `red_vial` entra por `id`, el cast vive en el JOIN de al
    lado. No es el mismo patrón y no tiene que romper este test."""
    seguro = """
        FROM candidatos c
          JOIN red_vial rv        ON rv.id = c.tramo_id
          JOIN provincias p       ON p.in1 = c.in1
          JOIN provincias_partes pp ON pp.in1 = c.in1
                                   AND ST_Intersects(rv.geom::geometry, pp.geom)
    """
    assert _joins_red_vial_con_cast_propio(seguro) == []


def test_el_detector_no_marca_st_dwithin_sin_cast():
    """El patrón que sí usa el resto del repo: mismo `JOIN red_vial`, sin cast."""
    correcto = """
        FROM events e
          JOIN red_vial r ON ST_DWithin(e.geom, r.geom, %(radio)s)
         WHERE e.geom IS NOT NULL
    """
    assert _joins_red_vial_con_cast_propio(correcto) == []
