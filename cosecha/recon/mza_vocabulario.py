"""Medidor del vocabulario de la columna "Estado" del parte de la DPV Mendoza.

Mismo rol que `sj_faltantes.py`: antes de escribir el parser hay que saber sobre
cuantos partes se midio el mapeo y que porcentaje de celdas queda clasificado.
El vocabulario de Mendoza es TEXTO LIBRE (no un codigo cerrado como el T/TCP/TP/I
de Neuquen), asi que un mapeo declarado sin medir seria una suposicion.

El corpus se arma por FUERZA BRUTA sobre el patron de nombre `DDMMYY[ActN]`: el
`wp-json/wp/v2/media` del multisite responde 403 en las cuatro rutas probadas, y
CloudFront tambien devuelve 403 para un objeto inexistente -- o sea que un 403
NO distingue "no existe" de "prohibido". Lo que se publica es cuantos partes se
consiguieron, no cuantos hay.

    uv run python cosecha/recon/mza_vocabulario.py [--desde 2026-07 --hasta 2026-08]
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import time
from collections import Counter

sys.path.insert(0, "/Users/sebpelella/logisticaapp/ingest")

import httpx
import pdfplumber

from sources.provincias.mendoza.fuente import (
    PAGINA_REPORTE,
    clasificar_estado,
    filas_del_pdf,
)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0 Safari/537.36"
)
MEDIA = "https://media.mendoza.gob.ar/informacion-oficial/uploads/sites/20"
PAUSA_S = 0.2

cli = httpx.Client(
    headers={"User-Agent": UA, "Referer": PAGINA_REPORTE},
    timeout=30,
    follow_redirects=True,
)


def urls_candidatas(anio: int, mes: int) -> list[str]:
    return [
        f"{MEDIA}/{anio}/{mes:02d}/{dia:02d}{mes:02d}{anio % 100:02d}{act}"
        "-Estado-de-Rutas-Provinciales-.pdf"
        for dia in range(1, 32)
        for act in ("", "Act1", "Act2", "Act3")
    ]


def cosechar(meses: list[tuple[int, int]]) -> list[tuple[str, bytes]]:
    partes = []
    for anio, mes in meses:
        for url in urls_candidatas(anio, mes):
            time.sleep(PAUSA_S)
            try:
                r = cli.get(url)
            except httpx.HTTPError:
                continue
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                partes.append((url.rsplit("/", 1)[-1], r.content))
                print(f"  parte: {url.rsplit('/', 1)[-1]}", file=sys.stderr)
    return partes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="2026-07")
    ap.add_argument("--hasta", default="2026-08")
    args = ap.parse_args()

    a1, m1 = (int(x) for x in args.desde.split("-"))
    a2, m2 = (int(x) for x in args.hasta.split("-"))
    meses = []
    while (a1, m1) <= (a2, m2):
        meses.append((a1, m1))
        m1 += 1
        if m1 > 12:
            a1, m1 = a1 + 1, 1

    print(f"cosechando {len(meses)} mes(es)...", file=sys.stderr)
    partes = cosechar(meses)
    if not partes:
        print("0 partes cosechados: no hay nada que medir.")
        return 1

    total = 0
    por_bucket: Counter[str] = Counter()
    sin_clasificar: Counter[str] = Counter()
    for nombre, contenido in partes:
        try:
            filas, _, _ = filas_del_pdf(contenido)
        except Exception as exc:  # noqa: BLE001
            print(f"  {nombre}: no se pudo leer ({exc})", file=sys.stderr)
            continue
        for fila in filas:
            estado = fila["estado"]
            if not estado:
                continue
            total += 1
            bucket = clasificar_estado(estado)
            if bucket is None:
                sin_clasificar[re.sub(r"\s+", " ", estado)[:95]] += 1
            else:
                por_bucket[bucket[0]] += 1

    clasificadas = sum(por_bucket.values())
    pct = 100 * clasificadas / max(1, total)
    print(
        f"partes: {len(partes)} | celdas de Estado: {total} | "
        f"clasificadas: {clasificadas} ({pct:.1f}%) | "
        f"SIN CLASIFICAR: {total - clasificadas}"
    )
    for k, v in por_bucket.most_common():
        print(f"  {v:4}  {k}")
    if sin_clasificar:
        print("--- celdas que el mapeo no entiende:")
        for k, v in sin_clasificar.most_common(30):
            print(f"  {v:4}  {k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
