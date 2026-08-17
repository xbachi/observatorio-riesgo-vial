"""Las 168 zonas del SMN como geografia de referencia (no como eventos).

Por que existe
-------------
Para aplicar un umbral REGIONALIZADO hay que saber en que region cae cada tramo
de `red_vial`, y hoy no se puede: `red_vial.provincia` es NULL en toda la red
nacional (los mojones de DNV traen `distrito`, que no es la provincia) y aunque
estuviera no alcanzaria, porque el umbral distingue cordillera de llanura
DENTRO de la misma provincia.

La capa `Alertas_SMN`, que ya bajamos cada 30 minutos para las alertas, trae los
168 poligonos de las zonas meteorologicas del SMN, que teselan el pais, y sus
nombres ya distinguen altitud ("CORDILLERA DE MENDOZA" contra "MENDOZA"). O sea
que la geografia que hace falta ya la estabamos descargando y tirando. Este
modulo la persiste.

Como se persiste
----------------
Igual que `weather_samples` en la fuente `clima`: por el hook
`persistir_extra(cur, doc)`, NO por `extraer`. Un poligono de zona no es un
hecho reportado sobre una ruta -- no tiene vigencia, no vence, no se contradice
con otra fuente, no se deduplica --, asi que no puede ser una `Observacion`. Es
geografia de referencia, del mismo orden que `corredores` o `celdas_clima`.
Ver el encabezado de `db/migrations/041_zonas_smn.sql`.

Es idempotente: upsert por `id_smn`, que la capa publica unico y estable.

El cruce tramo -> zona se recalcula SOLO cuando la geografia cambio de verdad
(zona nueva, zona borrada o poligono redibujado). Es cuasi-estatico: el SMN
rezonifica cada varios años, y cruzar 20.345 tramos contra 168 poligonos en
cada corrida de una fuente que corre cada 30 minutos seria pagar lo mismo 48
veces por dia para obtener siempre el mismo resultado.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .umbrales import cargar_zonas

log = logging.getLogger(__name__)

SQL_TEMPORAL = """
CREATE TEMP TABLE _zonas_smn_nuevas (
    id_smn  integer PRIMARY KEY,
    nombre  text NOT NULL,
    region  text,
    altitud text,
    zonda   boolean NOT NULL DEFAULT false,
    geom    geography(MULTIPOLYGON, 4326) NOT NULL
) ON COMMIT DROP
"""

SQL_INSERTAR_TEMPORAL = """
INSERT INTO _zonas_smn_nuevas (id_smn, nombre, region, altitud, zonda, geom)
VALUES (%s, %s, %s, %s, %s, ST_Multi(ST_GeomFromText(%s, 4326))::geography)
ON CONFLICT (id_smn) DO NOTHING
"""

# Cuantas zonas cambiaron de geometria de verdad. `ST_Equals` compara la forma,
# no la representacion: un cambio de orden de vertices no cuenta como cambio.
SQL_CAMBIOS = """
SELECT
  (SELECT count(*) FROM _zonas_smn_nuevas n
     LEFT JOIN zonas_smn z ON z.id_smn = n.id_smn
    WHERE z.id_smn IS NULL)                                  AS nuevas,
  (SELECT count(*) FROM _zonas_smn_nuevas n
     JOIN zonas_smn z ON z.id_smn = n.id_smn
    WHERE NOT ST_Equals(z.geom::geometry, n.geom::geometry))  AS redibujadas,
  (SELECT count(*) FROM zonas_smn z
     LEFT JOIN _zonas_smn_nuevas n ON n.id_smn = z.id_smn
    WHERE n.id_smn IS NULL)                                  AS desaparecidas
"""

SQL_UPSERT = """
INSERT INTO zonas_smn (id_smn, nombre, region, altitud, zonda, geom)
SELECT id_smn, nombre, region, altitud, zonda, geom FROM _zonas_smn_nuevas
ON CONFLICT (id_smn) DO UPDATE SET
    nombre  = EXCLUDED.nombre,
    region  = EXCLUDED.region,
    altitud = EXCLUDED.altitud,
    zonda   = EXCLUDED.zonda,
    geom    = EXCLUDED.geom,
    actualizada_en = now()
"""

# Una zona que el SMN saca de la capa se borra: es geografia de referencia, no
# evidencia. La evidencia (el GeoJSON completo de cada corrida) queda entera en
# `raw_documents`, que no se toca nunca.
SQL_BORRAR_DESAPARECIDAS = """
DELETE FROM zonas_smn z
 WHERE NOT EXISTS (SELECT 1 FROM _zonas_smn_nuevas n WHERE n.id_smn = z.id_smn)
"""


def _wkt(geometry: dict | None) -> str | None:
    """GeoJSON -> WKT. Devuelve None si la geometria no sirve."""
    if not geometry or not geometry.get("coordinates"):
        return None
    from shapely.geometry import shape

    try:
        forma = shape(geometry)
    except Exception:
        log.warning("zonas_smn: geometria ilegible %r", str(geometry)[:120])
        return None
    if forma.is_empty:
        return None
    return forma.wkt


def zonas_de_geojson(coleccion: dict) -> list[tuple]:
    """Features de la capa -> filas listas para el upsert.

    La region y la altitud NO salen del poligono: salen de
    `ingest/config/zonas_smn.yaml`, que es el mapeo editable. Una zona que la
    capa trae y el YAML no conoce se persiste igual, con `region = NULL`: es
    preferible tener el poligono y ver el agujero (la vista
    `v_cobertura_zonas_smn` lo cuenta) que descartarlo en silencio.
    """
    catalogo = cargar_zonas()
    filas: list[tuple] = []
    sin_mapeo: list[str] = []
    for feature in coleccion.get("features") or []:
        props = feature.get("properties") or {}
        id_smn = props.get("id")
        nombre = " ".join(str(props.get("name") or "").split()).strip()
        wkt = _wkt(feature.get("geometry"))
        if id_smn is None or not nombre or wkt is None:
            continue
        zona = catalogo.get(nombre.upper())
        if zona is None:
            sin_mapeo.append(nombre)
        filas.append((
            int(id_smn),
            nombre,
            zona.region if zona else None,
            zona.altitud if zona else None,
            bool(zona.zonda) if zona else False,
            wkt,
        ))
    if sin_mapeo:
        log.warning(
            "zonas_smn: %d zonas sin region en zonas_smn.yaml: %s",
            len(sin_mapeo), ", ".join(sorted(sin_mapeo)[:10]),
        )
    return filas


def persistir_zonas(cur, coleccion: dict, forzar_cruce: bool = False) -> dict:
    """Upsert de los poligonos y, si hace falta, recalculo de `tramo_zona_smn`.

    `cur=None` (dry-run) no escribe: devuelve el conteo de lo que escribiria.
    """
    filas = zonas_de_geojson(coleccion)
    resumen = {
        "zonas": len(filas),
        "nuevas": 0,
        "redibujadas": 0,
        "desaparecidas": 0,
        "sin_region": sum(1 for f in filas if f[2] is None),
        "cruce_recalculado": False,
    }
    if not filas or cur is None:
        return resumen

    cur.execute(SQL_TEMPORAL)
    cur.executemany(SQL_INSERTAR_TEMPORAL, filas)

    cur.execute(SQL_CAMBIOS)
    cambios = cur.fetchone()
    resumen.update(
        nuevas=cambios["nuevas"],
        redibujadas=cambios["redibujadas"],
        desaparecidas=cambios["desaparecidas"],
    )

    cur.execute(SQL_BORRAR_DESAPARECIDAS)
    cur.execute(SQL_UPSERT)

    # El cruce tramo -> zona solo se rehace si la geografia cambio, o si esta
    # vacio (primera corrida, o recarga de `red_vial`).
    cur.execute("SELECT count(*) AS n FROM tramo_zona_smn")
    vacio = cur.fetchone()["n"] == 0
    cambio = any(cambios[k] for k in ("nuevas", "redibujadas", "desaparecidas"))
    if forzar_cruce or vacio or cambio:
        cur.execute("SELECT * FROM refrescar_tramo_zona_smn()")
        cruce = cur.fetchone()
        resumen["cruce_recalculado"] = True
        resumen["tramos_mapeados"] = cruce["tramos_mapeados"]
        resumen["tramos_por_cercania"] = cruce["tramos_por_cercania"]
        resumen["tramos_sin_zona"] = cruce["tramos_sin_zona"]
        log.info(
            "zonas_smn: cruce tramo->zona recalculado: %d tramos "
            "(%d por cercania, %d sin zona)",
            cruce["tramos_mapeados"], cruce["tramos_por_cercania"],
            cruce["tramos_sin_zona"],
        )
    return resumen


# ------------------------------------------------- la copia congelada del repo

#: Los 168 poligonos, congelados en el repo.
#:
#: **Por que estan acá y no sólo en la base.** Son la unica pieza que hacia
#: `umbrales_smn.yaml` aplicable —sin ellos 20.282 tramos se quedan sin region y
#: el motor levanta `SinUmbral`, que no es "verde" sino "no puedo afirmar"— y
#: hasta hoy vivian en un solo lugar: la capa `Alertas_SMN` del portal del
#: MinSeg, detras de la credencial. Un corte de esa credencial no borraba la
#: tabla, pero la volvia **irreconstruible**, que es peor: no se nota hasta que
#: alguien necesita rehacer la base.
#:
#: Medido el 2026-08-17 al congelarlos: el `areas.js` publico del SMN
#: (`www.smn.gob.ar/sites/all/modules/custom/smn_alertas/js/areas.js`), que a la
#: mañana devolvia los 168 poligonos, a la tarde ya respondia 403 con desafio de
#: Cloudflare. Esa es exactamente la razon de tener la copia: la disponibilidad
#: de un endpoint publico no es una propiedad de la que uno pueda depender.
#:
#: **No simplificar la geometria.** Mover un borde mueve que tramo cae en que
#: zona, y con eso el umbral que se le aplica. Simplificar a 0,001 grados
#: ahorraba 19 kB de 228: no vale ni de lejos.
ARCHIVO_GEOMETRIA = Path(__file__).resolve().parents[2] / "config" / "zonas_smn_geom.geojson"


def coleccion_congelada() -> dict:
    """Los 168 poligonos del repo, en el mismo formato que devuelve la capa."""
    with ARCHIVO_GEOMETRIA.open(encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------- bootstrap CLI


def descargar_coleccion() -> dict:
    """Baja la capa del portal (requiere credencial SINAME).

    Sirve para CONTRASTAR contra la copia congelada cuando se sospecha que el
    SMN rezonifico, no para el arranque normal: `main()` carga del repo salvo
    que se pida `--del-portal` explicito.
    """
    from ..siname.cliente import ClienteSiname, consultar_geojson
    from .fuente import URL_CAPA

    cliente = ClienteSiname()
    try:
        return consultar_geojson(cliente, URL_CAPA, where="1=1")
    finally:
        cliente.cerrar()


def comparar_con_congelada(coleccion: dict) -> dict:
    """Diferencias entre una coleccion recien bajada y la copia del repo.

    Devuelve `{altas, bajas, redibujadas, iguales}` por `id_smn`. `redibujadas`
    compara el WKT, que es exacto: si el SMN mueve un borde un metro, aparece.
    """
    viva = {int(f["properties"]["id"]): f for f in (coleccion.get("features") or [])
            if (f.get("properties") or {}).get("id") is not None}
    congelada = {int(f["properties"]["id"]): f for f in coleccion_congelada()["features"]}
    comunes = viva.keys() & congelada.keys()
    redibujadas = sorted(
        i for i in comunes if _wkt(viva[i].get("geometry")) != _wkt(congelada[i].get("geometry"))
    )
    return {
        "altas": sorted(viva.keys() - congelada.keys()),
        "bajas": sorted(congelada.keys() - viva.keys()),
        "redibujadas": redibujadas,
        "iguales": len(comunes) - len(redibujadas),
    }


def main(argv: list[str] | None = None) -> int:
    """`uv run python -m sources.smn.zonas [--forzar] [--del-portal|--desde-crudo <id>]`.

    Por defecto carga desde la **copia congelada del repo**, no desde el portal:
    una base nueva tiene que poder levantarse sin credencial SINAME. El portal
    queda para contrastar (`--del-portal`, que ademas imprime el diff contra la
    copia antes de escribir) y `--desde-crudo` para releer un crudo guardado.
    """
    import argparse

    from core.db import conexion

    parser = argparse.ArgumentParser(description="Carga las zonas del SMN")
    parser.add_argument("--forzar", action="store_true",
                        help="recalcula tramo_zona_smn aunque la geografia no haya cambiado")
    parser.add_argument("--del-portal", action="store_true",
                        help="baja la capa del portal (necesita credencial) y muestra el "
                             "diff contra la copia congelada antes de escribir")
    parser.add_argument("--desde-crudo", type=int, default=None,
                        help="id de raw_documents del que leer el GeoJSON")
    args = parser.parse_args(argv)

    with conexion() as con:
        with con.cursor() as cur:
            if args.desde_crudo:
                cur.execute(
                    "SELECT contenido_texto FROM raw_documents WHERE id = %s",
                    (args.desde_crudo,),
                )
                fila = cur.fetchone()
                if not fila or not fila["contenido_texto"]:
                    print(f"raw_document {args.desde_crudo} no existe o esta vacio")
                    return 1
                coleccion = json.loads(fila["contenido_texto"])
            elif args.del_portal:
                coleccion = descargar_coleccion()
                diff = comparar_con_congelada(coleccion)
                print("diff contra la copia congelada del repo:")
                for clave in ("altas", "bajas", "redibujadas"):
                    print(f"  {clave}: {len(diff[clave])}"
                          + (f" -> {diff[clave]}" if diff[clave] else ""))
                print(f"  iguales: {diff['iguales']}")
                if diff["altas"] or diff["bajas"] or diff["redibujadas"]:
                    print("\n⚠️  El portal ya no coincide con el repo. Si el cambio es real "
                          "(rezonificacion del SMN), regenerar zonas_smn_geom.geojson.")
            else:
                coleccion = coleccion_congelada()
                print(f"cargando desde {ARCHIVO_GEOMETRIA.name} "
                      f"({len(coleccion.get('features') or [])} zonas, sin credencial)")
            resumen = persistir_zonas(cur, coleccion, forzar_cruce=args.forzar)
            for clave, valor in resumen.items():
                print(f"{clave}: {valor}")
            cur.execute("SELECT * FROM v_cobertura_zonas_smn ORDER BY tramos DESC")
            print("\ntramos de red_vial por region:")
            for fila in cur.fetchall():
                print(f"  {fila['region']:<22} {fila['tramos']:>6}"
                      f"  (por cercania: {fila['por_cercania']})")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
