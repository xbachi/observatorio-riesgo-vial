"""Diagnostico de la fuente `conae`, invocable con `python -m sources.conae`.

NO se agrega un subcomando a `cli.py` a proposito: `cli.py` lo esta tocando
otro agente en esta misma rama y un comando de diagnostico de una sola fuente
no se gana un lugar en la CLI general. Los snippets estan en FUENTE.md.

    uv run python -m sources.conae capas
    uv run python -m sources.conae punto -32.95 -60.65
    uv run python -m sources.conae distribucion
    uv run python -m sources.conae reprocesar <raw_document_id>
"""

from __future__ import annotations

import argparse
import logging

from core import http as http_pol
from core.db import conexion
from sources.conae import valores
from sources.conae.capas import elegir
from core.runner import DocumentoCrudo
from sources.conae.fuente import (
    CAPACIDADES,
    FuenteConae,
    ENCABEZADOS,
    FAMILIA_AGUA,
    FAMILIAS_HIDRICO,
    FAMILIAS_SUELO,
    WMS_GLOBAL_2,
    WMS_HUMEDAD,
    aparear_por_propiedad,
    capacidades,
    consultar_punto,
)


def _capas(_args) -> None:
    """Que publica hoy cada geoservicio y a que dia corresponde cada capa."""
    with http_pol.cliente("conae", headers=ENCABEZADOS, follow_redirects=True) as cliente:
        for etiqueta, url in CAPACIDADES.items():
            print(f"\n=== {etiqueta}  ({url})")
            capas = capacidades(cliente, url)
            print(f"  {len(capas)} capas con fecha en el titulo")
            for capa in sorted(capas, key=lambda c: (c.nombre)):
                rango = (
                    f"{capa.desde} .. {capa.hasta}"
                    if capa.desde != capa.hasta
                    else str(capa.hasta)
                )
                print(f"    {capa.nombre:<45} {rango}")


def _punto(args) -> None:
    """Todos los valores crudos y decodificados en un punto."""
    lat, lon = args.lat, args.lon
    with http_pol.cliente("conae", headers=ENCABEZADOS, follow_redirects=True) as cliente:
        hidrico = capacidades(cliente, CAPACIDADES["estatus_hidrico"])
        agua = capacidades(cliente, CAPACIDADES["inundaciones"])
        suelo = capacidades(cliente, CAPACIDADES["humedad"])

        capas_h = [
            ("api", elegir(hidrico, FAMILIAS_HIDRICO["api"])),
            ("percentil", elegir(hidrico, FAMILIAS_HIDRICO["percentil"])),
            ("cn", elegir(hidrico, FAMILIAS_HIDRICO["cn"])),
            ("agua", elegir(agua, FAMILIA_AGUA)),
        ]
        capas_h = [(f, c) for f, c in capas_h if c is not None]
        nombres_h = [c.nombre for _, c in capas_h]
        respuesta = consultar_punto(cliente, WMS_GLOBAL_2, nombres_h, lat, lon)
        crudos = aparear_por_propiedad(respuesta, [f for f, _ in capas_h])
        print(f"\n({lat}, {lon})  estatus hidrico + agua  "
              f"({len(respuesta)} features para {len(nombres_h)} capas)")
        for (_, capa), crudo in zip(capas_h, crudos):
            print(f"  {capa.nombre:<45} crudo={crudo}")
        por_fam = dict(zip([f for f, _ in capas_h], crudos))
        clase_agua, pct = valores.agua(por_fam.get("agua"))
        print(f"  -> api_mm={valores.api_mm(por_fam.get('api'))} "
              f"percentil={valores.api_percentil(por_fam.get('percentil'))} "
              f"cn={valores.cn_dinamico(por_fam.get('cn'))} "
              f"agua={clase_agua} pct={pct}")

        fam_s = ("msm", "msm_kr", "psm", "psm_kr")
        capas_s = [(f, elegir(suelo, FAMILIAS_SUELO[f])) for f in fam_s]
        capas_s = [(f, c) for f, c in capas_s if c is not None]
        nombres_s = [c.nombre for _, c in capas_s]
        respuesta_s = consultar_punto(cliente, WMS_HUMEDAD, nombres_s, lat, lon)
        crudos_s = aparear_por_propiedad(respuesta_s, [f for f, _ in capas_s])
        print(f"\n({lat}, {lon})  humedad de suelo  "
              f"({len(respuesta_s)} features para {len(nombres_s)} capas)")
        if not respuesta_s:
            print("  sin cobertura (fuera del bbox del producto)")
        for (_, capa), crudo in zip(capas_s, crudos_s):
            print(f"  {capa.nombre:<45} crudo={crudo}")
        por_fam_s = dict(zip([f for f, _ in capas_s], crudos_s))
        print(f"  -> humedad_pct={valores.humedad_suelo_pct(por_fam_s.get('msm'))} "
              f"percentil/clase={valores.humedad_percentil(por_fam_s.get('psm'))}")


def _distribucion(_args) -> None:
    """Como se reparte lo cargado. Es la prueba de que la variable discrimina."""
    with conexion() as con:
        with con.cursor() as cur:
            cur.execute("SELECT max(fecha) AS f FROM condicion_antecedente")
            fila = cur.fetchone()
            if not fila or fila["f"] is None:
                print("condicion_antecedente esta vacia")
                return
            fecha = fila["f"]
            cur.execute(
                """
                SELECT count(*) AS celdas,
                       count(api_mm) AS con_api,
                       round(min(api_mm)::numeric, 2) AS api_min,
                       round(avg(api_mm)::numeric, 2) AS api_prom,
                       round(max(api_mm)::numeric, 2) AS api_max,
                       count(api_percentil) AS con_pct,
                       round(min(api_percentil)::numeric, 1) AS pct_min,
                       round(max(api_percentil)::numeric, 1) AS pct_max,
                       count(cn_dinamico) AS con_cn,
                       count(humedad_suelo_pct) AS con_humedad,
                       count(*) FILTER (WHERE agua_clase = 'nubes') AS nubes,
                       count(*) FILTER (WHERE agua_clase = 'agua_permanente') AS agua_perm,
                       count(*) FILTER (WHERE agua_clase = 'fraccion') AS agua_frac
                  FROM condicion_antecedente WHERE fecha = %s
                """,
                (fecha,),
            )
            print(f"\n=== condicion_antecedente {fecha}")
            for clave, valor in cur.fetchone().items():
                print(f"  {clave:<14} {valor}")

            print("\n--- percentil del API (percentil 0-100 vs 20 años) ---")
            cur.execute(
                """
                SELECT least(width_bucket(api_percentil, 0, 100, 10), 10) AS tramo,
                       count(*) AS celdas
                  FROM condicion_antecedente
                 WHERE fecha = %s AND api_percentil IS NOT NULL
                 GROUP BY 1 ORDER BY 1
                """,
                (fecha,),
            )
            for f in cur.fetchall():
                tramo = min(int(f["tramo"]), 10)
                barra = "#" * max(1, round(f["celdas"] / 20))
                print(f"  {(tramo - 1) * 10:>3}-{tramo * 10:<3} {f['celdas']:>5}  {barra}")

            print("\n--- clase oficial de humedad de suelo (CONAE) ---")
            cur.execute(
                """
                SELECT coalesce(humedad_clase, '(sin cobertura)') AS clase,
                       count(*) AS celdas
                  FROM condicion_antecedente WHERE fecha = %s
                 GROUP BY 1 ORDER BY 2 DESC
                """,
                (fecha,),
            )
            for f in cur.fetchall():
                print(f"  {f['clase']:<22} {f['celdas']:>5}")


def _reprocesar(args) -> None:
    """Reescribe `condicion_antecedente` desde un crudo ya guardado.

    Existe porque `cli.py reprocess` (core/runner.reprocesar_raw_document)
    solo vuelve a llamar a `extraer`, nunca a `persistir_extra`: para las
    fuentes que escriben series (clima, conae) no reescribe nada. Es una
    limitacion del runner y no de esta fuente; mientras exista, este es el
    camino. Es idempotente: el upsert por (celda_id, fecha) actualiza y no
    duplica.
    """
    with conexion() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT r.id, r.url, r.contenido_texto, r.metadatos
                  FROM raw_documents r
                  JOIN sources s ON s.id = r.source_id
                 WHERE r.id = %s AND s.clave = 'conae'
                """,
                (args.raw_document_id,),
            )
            fila = cur.fetchone()
            if fila is None:
                print(f"raw_document {args.raw_document_id} no existe o no es de conae")
                return
            doc = DocumentoCrudo(
                url=fila["url"],
                contenido_texto=fila["contenido_texto"],
                content_type="application/json",
                metadatos=fila["metadatos"] or {},
            )
            resultado = FuenteConae().persistir_extra(cur, doc)
            print(f"raw_document {fila['id']}: {resultado}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m sources.conae")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("capas", help="capas publicadas hoy y su fecha").set_defaults(fn=_capas)

    p = sub.add_parser("punto", help="valores crudos y decodificados en un punto")
    p.add_argument("lat", type=float)
    p.add_argument("lon", type=float)
    p.set_defaults(fn=_punto)

    sub.add_parser("distribucion", help="distribucion de lo cargado").set_defaults(
        fn=_distribucion
    )

    r = sub.add_parser("reprocesar", help="reescribe la tabla desde un raw_document")
    r.add_argument("raw_document_id", type=int)
    r.set_defaults(fn=_reprocesar)

    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
