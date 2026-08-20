"""Spike — ¿se puede armar un catálogo `tramos_inundables` con dato gratuito?

    uv sync --extra spike
    uv run python scripts/spike_sentinel1.py --dry-run     # sin tocar la base
    uv run python scripts/spike_sentinel1.py               # mide el cruce

LA PREGUNTA QUE DECIDE: ¿se puede saber qué tramos de `red_vial` se inundan,
cuántas veces y cuándo fue la última, con dato gratuito y el cómputo de una
laptop? Todo lo demás del spike es decoración.

POR QUÉ NO PROCESA SAR CRUDO. El título dice "Sentinel-1" porque así entró la
idea, pero bajar GRD, calibrar, filtrar el speckle y umbralizar retrodispersión
es un proyecto, no un spike — y no hace falta: hay productos DERIVADOS de agua
ya listos y gratis. Este script mide el camino corto (JRC Global Surface Water,
la ocurrencia 1984–2021 de Landsat, un GeoTIFF público sin credencial). El SAR
crudo por el Copernicus Data Space queda como plan B, medido en el doc.

QUÉ MIDE, y por qué se mide en vez de estimarse:
  * bytes REALMENTE bajados (se cuentan los rangos HTTP que pide GDAL, no el
    tamaño del archivo entero: el punto de `/vsicurl` es no bajarlo);
  * tiempo de cada etapa;
  * cuántos polígonos de agua salen y cuántos tramos tocan.

Ver `docs/spike-sentinel1-tramos-inundables.md` para el veredicto.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

# El AOI por defecto: el bajo del Paraná al lado de la RN9 entre Rosario y San
# Nicolás. Se elige por dos razones y no por comodidad: es donde la crecida del
# Paraná efectivamente toca la calzada, y es un corredor con eventos en la base
# contra los que comparar.
AOI_POR_DEFECTO = (-60.70, -33.70, -60.00, -33.00)  # oeste, sur, este, norte

# JRC Global Surface Water v1.4 (2021). Teselas de 10°×10° a 30 m, GeoTIFF
# tileado (bloques de 256 px), servido por HTTP con `Range`: se leen las
# ventanas que hacen falta y nada más.
URL_GSW = (
    "https://storage.googleapis.com/global-surface-water/downloads2021/"
    "occurrence/occurrence_{lon}_{lat}v1_4_2021.tif"
)


def _tesela(lon_oeste: float, lat_norte: float) -> str:
    """La tesela de 10° que contiene ese punto, con el nombre del JRC."""
    lon = int((lon_oeste // 10) * 10)
    lat = int(-(-lat_norte // 10) * 10) if lat_norte % 10 else int(lat_norte)
    eo = f"{abs(lon)}W" if lon < 0 else f"{lon}E"
    ns = f"{abs(lat)}S" if lat < 0 else f"{lat}N"
    return URL_GSW.format(lon=eo, lat=ns)


def teselas_del_bbox(bbox) -> list[str]:
    """Las teselas que cubren el bbox. Un AOI puede caer sobre el borde."""
    oeste, sur, este, norte = bbox
    urls = []
    lon = (oeste // 10) * 10
    while lon < este:
        lat = -((-norte) // 10) * 10
        while lat > sur:
            u = _tesela(lon, lat)
            if u not in urls:
                urls.append(u)
            lat -= 10
        lon += 10
    return urls


def agua(bbox, umbral: int) -> tuple[list[dict], dict]:
    """Poligoniza el agua del AOI y devuelve (polígonos GeoJSON, métricas).

    `umbral` es el porcentaje de OCURRENCIA de agua en el período 1984–2021, y
    es la perilla que decide qué significa "inundable": 90 % es el cauce
    permanente (no dice nada nuevo), 10 % agarra hasta un charco de una sola
    temporada. El default de 50 % es una elección explícita y arbitraria, y el
    spike existe justamente para ver si esa perilla se puede calibrar.
    """
    import numpy as np
    import rasterio
    from rasterio.features import shapes
    from rasterio.windows import from_bounds

    # GDAL reporta los rangos que baja por su log de debug. Es la única forma
    # de saber cuánto costó DE VERDAD la lectura: el archivo entero pesa
    # cientos de MB y el punto de `/vsicurl` es no tocarlo.
    buf = io.StringIO()
    manejador = logging.StreamHandler(buf)
    manejador.setLevel(logging.DEBUG)
    raiz_log = logging.getLogger()
    nivel_previo = raiz_log.level
    raiz_log.setLevel(logging.DEBUG)
    raiz_log.addHandler(manejador)

    poligonos: list[dict] = []
    metricas = {"teselas": 0, "pixeles": 0, "segundos_lectura": 0.0, "segundos_poligonos": 0.0}

    try:
        with rasterio.Env(CPL_DEBUG=True):
            for url in teselas_del_bbox(bbox):
                with rasterio.open(f"/vsicurl/{url}") as ds:
                    b = ds.bounds
                    recorte = (
                        max(bbox[0], b.left), max(bbox[1], b.bottom),
                        min(bbox[2], b.right), min(bbox[3], b.top),
                    )
                    if recorte[0] >= recorte[2] or recorte[1] >= recorte[3]:
                        continue
                    ventana = from_bounds(*recorte, ds.transform)
                    t0 = time.monotonic()
                    banda = ds.read(1, window=ventana)
                    metricas["segundos_lectura"] += time.monotonic() - t0
                    metricas["teselas"] += 1
                    metricas["pixeles"] += int(banda.size)

                    # 255 es "sin dato" en GSW, y NO es 0: un pixel sin
                    # observaciones no es tierra firme. Se excluye de la
                    # mascara en vez de contarlo como seco.
                    mascara = ((banda >= umbral) & (banda <= 100)).astype(np.uint8)
                    t0 = time.monotonic()
                    transformacion = ds.window_transform(ventana)
                    for geom, valor in shapes(mascara, mask=mascara.astype(bool),
                                              transform=transformacion):
                        if valor == 1:
                            poligonos.append(geom)
                    metricas["segundos_poligonos"] += time.monotonic() - t0
    finally:
        raiz_log.removeHandler(manejador)
        raiz_log.setLevel(nivel_previo)

    rangos = re.findall(r"Downloading (\d+)-(\d+)", buf.getvalue())
    metricas["peticiones_http"] = len(rangos)
    metricas["bytes"] = sum(int(b) - int(a) + 1 for a, b in rangos)
    return poligonos, metricas


def tramos_tocados(
    poligonos: list[dict], radio_m: float, disolver: bool = False, lote: int = 2000
) -> tuple[int, list[dict]]:
    """Cuántos tramos de `red_vial` toca el agua, y los 10 primeros.

    Regla del proyecto y no una preferencia de estilo: `ST_DWithin` sobre
    `geography` **sin cast** (el cast anula el índice GiST y convierte esto en
    un cartesiano de decenas de millones de comparaciones) y las geometrías de
    entrada en TABLA TEMPORAL, nunca inline en un `VALUES`.
    """
    from core.db import obtener_conexion

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            # Dos pasos y no uno: `COPY` no sabe leer GeoJSON, así que entra
            # como texto y PostGIS lo convierte. Sigue siendo COPY —el punto es
            # no armar 1.658 `INSERT` ni meter las geometrías inline.
            cur.execute("CREATE TEMP TABLE spike_gj (gj text) ON COMMIT DROP")
            with cur.copy("COPY spike_gj (gj) FROM STDIN") as copia:
                for g in poligonos:
                    copia.write_row([json.dumps(g)])
            cur.execute(
                """
                CREATE TEMP TABLE spike_agua ON COMMIT DROP AS
                SELECT ST_GeomFromGeoJSON(gj)::geography AS geom FROM spike_gj
                """
            )
            cur.execute("CREATE INDEX ON spike_agua USING GIST (geom)")
            cur.execute("ANALYZE spike_agua")
            if disolver:
                # A escala nacional el problema no es bajar el raster: son los
                # POLÍGONOS. La poligonización de un raster de 30 m produce
                # decenas de miles de rectangulitos contiguos, y el join los
                # visita uno por uno. Disolverlos primero baja el conteo un
                # orden de magnitud sin cambiar el área: medido en el doc.
                cur.execute(
                    """
                    CREATE TEMP TABLE spike_agua_d ON COMMIT DROP AS
                    SELECT (ST_Dump(ST_Union(geom::geometry))).geom::geography AS geom
                      FROM spike_agua
                    """
                )
                cur.execute("CREATE INDEX ON spike_agua_d USING GIST (geom)")
                cur.execute("ANALYZE spike_agua_d")
                cur.execute("DROP TABLE spike_agua")
                cur.execute("ALTER TABLE spike_agua_d RENAME TO spike_agua")
                cur.execute("SELECT COUNT(*)::int AS n FROM spike_agua")
                print(f"  disueltos a {cur.fetchone()['n']:,} polígonos")
            # Por LOTES de polígonos, y no de una: el `statement_timeout = 30s`
            # de la base es el cinturón del proyecto y el spike no lo levanta
            # (`core.probabilidad.reconstruir_match` es la única excepción
            # legítima). Trocear no reduce el trabajo total, sólo lo parte en
            # consultas que entran — y ese total es justamente lo que hay que
            # medir para saber cuánto cuesta el catálogo nacional.
            cur.execute("SELECT COUNT(*)::int AS n FROM spike_agua")
            total = cur.fetchone()["n"]
            cur.execute("ALTER TABLE spike_agua ADD COLUMN sid serial")
            acumulado: dict[int, dict] = {}
            for inicio in range(0, total, lote):
                cur.execute(
                    """
                    SELECT r.id, r.ruta, r.km_desde, r.km_hasta, r.provincia,
                           COUNT(*) AS poligonos
                      FROM red_vial r
                      JOIN spike_agua a ON ST_DWithin(r.geom, a.geom, %(radio)s)
                     WHERE a.sid > %(desde)s AND a.sid <= %(hasta)s
                     GROUP BY r.id, r.ruta, r.km_desde, r.km_hasta, r.provincia
                    """,
                    {"radio": radio_m, "desde": inicio, "hasta": inicio + lote},
                )
                for f in cur.fetchall():
                    previo = acumulado.setdefault(f["id"], dict(f, poligonos=0))
                    previo["poligonos"] += f["poligonos"]
            filas = sorted(
                acumulado.values(),
                key=lambda f: (-f["poligonos"], f["ruta"] or "", f["km_desde"]),
            )
    finally:
        # Nunca se commitea: el spike NO escribe. La temporal muere con la
        # conexión y `red_vial` queda intacta.
        con.rollback()
        con.close()
    return len(filas), filas[:10]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--bbox", nargs=4, type=float, metavar=("O", "S", "E", "N"),
        default=list(AOI_POR_DEFECTO),
        help="oeste sur este norte (default: bajo del Paraná junto a la RN9)",
    )
    ap.add_argument(
        "--umbral-ocurrencia", type=int, default=50,
        help="%% de ocurrencia de agua 1984-2021 a partir del cual cuenta (default 50)",
    )
    ap.add_argument(
        "--radio-m", type=float, default=2000.0,
        help="radio del match contra red_vial (default 2000, el `radio_geom_m` del proyecto)",
    )
    ap.add_argument(
        "--lote", type=int, default=2000,
        help="polígonos por consulta de cruce (para no chocar el statement_timeout de 30s)",
    )
    ap.add_argument(
        "--disolver", action="store_true",
        help="une los polígonos contiguos antes del cruce (baja el conteo un orden de magnitud)",
    )
    ap.add_argument(
        "--dry-run", action="store_true",
        help="baja y poligoniza, pero no abre la base (mide sólo el costo del dato)",
    )
    args = ap.parse_args(argv)

    bbox = tuple(args.bbox)
    print(f"AOI {bbox} · umbral de ocurrencia {args.umbral_ocurrencia}%")
    t0 = time.monotonic()
    poligonos, m = agua(bbox, args.umbral_ocurrencia)
    total = time.monotonic() - t0

    print(
        f"teselas {m['teselas']} · {m['pixeles']:,} px · "
        f"{m['peticiones_http']} peticiones HTTP · "
        f"{m['bytes'] / 1_048_576:.2f} MiB bajados"
    )
    print(
        f"lectura {m['segundos_lectura']:.2f}s · poligonización "
        f"{m['segundos_poligonos']:.2f}s · total {total:.2f}s"
    )
    print(f"polígonos de agua: {len(poligonos):,}")

    if args.dry_run:
        print("DRY-RUN: no se consultó la base (el cruce contra red_vial no se midió)")
        return 0

    if not poligonos:
        # Cero polígonos NO es "no hay agua": es que con este umbral y este AOI
        # no salió nada, y hay que decirlo así en vez de reportar 0 tramos.
        print("sin polígonos: no hay nada que cruzar (no es lo mismo que 0 tramos inundables)")
        return 0

    t0 = time.monotonic()
    try:
        cuantos, muestra = tramos_tocados(
            poligonos, args.radio_m, args.disolver, args.lote
        )
    except Exception as exc:  # noqa: BLE001 — el spike REPORTA, no propaga
        # El `statement_timeout = '30s'` de la base es el cinturón del proyecto
        # y el spike no lo levanta: `core.probabilidad.reconstruir_match` es la
        # única excepción legítima. Que el cruce no entre en 30 s a esta escala
        # es un RESULTADO del spike, no un fallo del script.
        print(f"el cruce no terminó: {type(exc).__name__}: {exc}")
        print("(probar con --disolver, o achicar el AOI; ver el doc del spike)")
        return 1
    print(f"tramos de red_vial tocados: {cuantos} en {time.monotonic() - t0:.2f}s")
    for f in muestra:
        print(
            f"  #{f['id']} {f['ruta']} km {f['km_desde']:.0f}–{f['km_hasta']:.0f} "
            f"({f['provincia'] or 'sin provincia'}) · {f['poligonos']} polígonos"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
