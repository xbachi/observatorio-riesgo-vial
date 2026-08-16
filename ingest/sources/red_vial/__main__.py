"""Entrada por `python -m` para las tareas de `red_vial` que no van en el CLI.

    cd ingest && uv run python -m sources.red_vial rellenar

Rellena la geometria de los tramos NACIONALES que quedaron sin traza usando las
anclas del GeoServer de DNV (`anclas_ruta_km`, migracion 062). Antes hay que
cargar las anclas:

    cd ingest && uv run python -m sources.red_vial.sigvial cargar
"""

from __future__ import annotations

import argparse
import logging

from .carga import RELACION_ANCLAS_DNV, rellenar_geometrias


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="sources.red_vial")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("rellenar", help="dibuja los tramos nacionales sin traza")
    p.add_argument("--relacion", default=RELACION_ANCLAS_DNV, help="capa de anclas a usar")
    p.add_argument(
        "--todos",
        action="store_true",
        help="redibuja TAMBIEN los tramos que ya tienen traza (cambia geometria existente)",
    )
    args = parser.parse_args(argv)

    resultado = rellenar_geometrias(relacion=args.relacion, solo_faltantes=not args.todos)
    print(
        f"evaluados={resultado['evaluados']} dibujados={resultado['dibujados']} "
        f"sin_anclas={resultado['sin_anclas']} solo_punto={resultado['solo_punto']} "
        f"descartados_por_largo={resultado['descartados_por_largo']}"
    )
    print(
        f"red_vial nacional: {resultado['nacionales_con_geom']} de {resultado['nacionales']} con traza"
    )
    if resultado.get("zonas_smn_remapeadas"):
        print(f"cruce tramo->zona SMN recalculado: {resultado['zonas_smn_remapeadas']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
