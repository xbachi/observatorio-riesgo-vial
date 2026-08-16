"""TMDA (tránsito medio diario anual) de la DNV → exposición por tramo.

Es dato **estático y estructural**, como `mojones_km` y `puentes_limitados`: un
promedio anual publicado una vez por año. NO es una `source` del pipeline, no
genera `observations` ni `events` y no tiene corrida periódica. Se carga a mano:

    cd ingest && uv run python -m sources.red_vial.tmda cargar --anio 2025

(No hay subcomando en `cli.py` a propósito: ver `TMDA.md`.)

Para qué sirve, en una línea: es la **E** de `Riesgo = Amenaza × Exposición ×
Vulnerabilidad` (doctrina OMM, WMO-No. 1150). Hasta la migración 056 el motor
calculaba sólo la amenaza, así que 26 tramos CRITICAL con probabilidad 1,00 eran
26 problemas indistinguibles: no había forma de decir cuál importa más.

⛔ LO QUE ESTE MÓDULO NO PUEDE HACER, NUNCA: tocar `amenazas.probabilidad`. Esa
columna significa *P(tramo no transitable)* y es lo único verificable contra la
realidad. La exposición vive en columnas nuevas. Ver la migración 056.

---------------------------------------------------------------------------
LA FUENTE
---------------------------------------------------------------------------
`SelCE_WEB`, el visor de tránsito de Vialidad Nacional, enlazado desde
https://www.argentina.gob.ar/transporte/vialidad-nacional/institucional/
informacion-publica/tmda

    http://transito.vialidad.gob.ar:8080/SelCE_WEB/tmda/{año}/index.html
    http://transito.vialidad.gob.ar:8080/SelCE_WEB/tmda/{año}/html_rutas/{ruta}.html

Es HTML plano sobre **HTTP sin TLS y en el puerto 8080**, con encoding
**cp1252** y decimales con coma. Frágil, y por eso el crudo se persiste en
`tmda_secciones` antes de mapear nada: si mañana cambia el HTML, el dato ya
cargado sigue estando.

QUÉ SE DESCARTÓ Y POR QUÉ (verificado con llamadas reales el 2026-08-16):

* **datos.gob.ar** tiene un solo dataset `tmda` y sus tres recursos apuntan al
  mismo WFS con la capa de **2017-2018**, que **no trae kilómetros**
  (`cod_ruta, valor, sentido, color, id_distrit, tmda17`). Sin km no hay forma
  de mapearlo a `red_vial` por progresiva. El GeoJSON además da timeout a los
  180 s. Inservible para esto.
* El GeoServer de transporte tiene capas con km pero de **2013** y **2016**, y
  la de 2016 trae kilómetros corruptos (progresivas de 117.615 km).
* No existe ningún ArcGIS/FeatureServer propio de la DNV: `sig.vialidad.gob.ar`,
  `geoserver.vialidad.gob.ar`, `ide.vialidad.gob.ar` y cuatro variantes más dan
  **NXDOMAIN**.

O sea: SelCE es la única publicación con `(ruta, km_desde, km_hasta, TMDA)` del
año en curso. Se scrapea una vez y se persiste; no se consulta en vivo.

---------------------------------------------------------------------------
EL MAPEO A `red_vial`, Y LA TRAMPA QUE YA NOS MORDIÓ
---------------------------------------------------------------------------
Va por `(ruta, km)` y **exige `km_oficial`**. Sin ese filtro, "RP13 km 4"
matchea la RP13 de cinco provincias distintas: en la red provincial el km de
`red_vial` es un desplazamiento medido sobre la traza, no una progresiva
oficial (migración 024). Es el mismo error que ya está documentado en
`matching.tolerancia_km_refuerzo` del YAML de reglas.

CONSECUENCIA QUE HAY QUE DECIR EN VOZ ALTA: la cobertura máxima posible por
este camino son los **3.618 tramos nacionales** de los 20.345 de la red. Los
16.727 provinciales quedan con exposición NULL **por construcción**, no por un
bug. Y NULL no es cero: son tramos sobre los que no sabemos cuánto transita,
que es distinto de tramos por los que no pasa nadie.

Cuando una sección de la DNV cubre parcialmente un tramo de 10 km se toma el
**promedio ponderado por el solape**. El TMDA es un promedio sobre la sección,
así que promediar dos secciones ponderando por cuánto aporta cada una es la
lectura sin sesgo. La mediana de largo de sección es 14,6 km, o sea que la
mayoría de los tramos cae entero adentro de una y la ponderación no cambia
nada; importa en los accesos urbanos, donde las secciones son de 2-5 km y el
TMDA salta un orden de magnitud entre una y la siguiente.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys

import httpx

from core.db import obtener_conexion
from core.geo import normalizar_ruta

log = logging.getLogger(__name__)

FUENTE = "dnv-selce"
BASE = "http://transito.vialidad.gob.ar:8080/SelCE_WEB/tmda"
ANIO_POR_DEFECTO = 2025
TIEMPO_ESPERA = 60.0

_RE_RUTAS = re.compile(r"html_rutas/([^\"']+)\.html")
_RE_FILA = re.compile(r"<tr>(.*?)</tr>", re.S | re.I)
_RE_CELDA = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_RE_TAG = re.compile(r"<[^>]+>")
_RE_DETALLE = re.compile(r"html_tramos/(\d+)\.html")

# Entidades HTML que usa el visor. Se resuelven a mano y no con `html.unescape`
# porque el archivo mezcla entidades con texto ya en cp1252 y `unescape` sobre
# el string ya decodificado deja bien las dos cosas — pero `&nbsp;` tiene que
# terminar en espacio comun, no en \xa0, o el `.strip()` no lo saca.
_ENTIDADES = {
    "&nbsp;": " ", "&nbsp": " ", "&amp;": "&",
    "&aacute;": "á", "&eacute;": "é", "&iacute;": "í",
    "&oacute;": "ó", "&uacute;": "ú", "&ntilde;": "ñ",
    "&Aacute;": "Á", "&Eacute;": "É", "&Iacute;": "Í",
    "&Oacute;": "Ó", "&Uacute;": "Ú", "&Ntilde;": "Ñ",
    "&uuml;": "ü", "&deg;": "°",
}


# --------------------------------------------------------------------------
# Parseo (puro: no toca red ni base)
# --------------------------------------------------------------------------


def limpiar(celda: str) -> str:
    texto = _RE_TAG.sub("", celda or "")
    for entidad, valor in _ENTIDADES.items():
        texto = texto.replace(entidad, valor)
    return " ".join(texto.split())


def numero(texto: str | None) -> float | None:
    """`'20,93'` -> 20.93. `''`, `'s/d'` y `'-'` -> None.

    Los decimales vienen con coma (locale es-AR) y los miles SIN separador en
    esta tabla. No se hace ningun `replace('.', '')`: eso rompería un valor que
    algún año venga con punto decimal, y devolver None es preferible a devolver
    un número mal leído (mismo criterio que `nunca inferir km`).
    """
    limpio = (texto or "").strip().lower()
    if not limpio or limpio in {"s/d", "-", "n/d", "sd"}:
        return None
    try:
        return float(limpio.replace(",", "."))
    except ValueError:
        return None


def normalizar_ruta_dnv(codigo: str | None) -> str | None:
    """`'0009'` -> `'RN9'`. `'A001'`, `'1V03'`, `'24CA'` quedan tal cual.

    Misma convención que `mojones_km`, `puentes_limitados` y `red_vial`: los
    códigos no numéricos de la DNV (accesos, variantes, ramales) se guardan en
    mayúsculas con su padding, porque así están en `mojones_km` y por lo tanto
    en `red_vial`. Si se les sacara el cero de la izquierda dejarían de
    matchear con el resto del sistema.
    """
    limpio = (codigo or "").strip().upper()
    if not limpio:
        return None
    if limpio.isdigit():
        return normalizar_ruta(f"RN {int(limpio)}")
    return limpio


def rutas_del_indice(html: str) -> list[str]:
    return sorted(set(_RE_RUTAS.findall(html or "")))


def parsear_ruta(html: str, anio: int, codigo: str) -> list[dict]:
    """Filas de la tabla `Número | Distrito | Límites | Inicio | Fin | TMDA | …`.

    Se descartan las filas SIN TMDA (254 de 1.523 en 2025: 194 vacías, 60 `s/d`,
    más las 22 marcadas `Interrumpido`). No se les pone cero: una sección sin
    aforo publicado es una sección sobre la que la DNV no midió, y un cero ahí
    se propagaría hasta un riesgo cero sobre un tramo que puede ser troncal.
    """
    ruta = normalizar_ruta_dnv(codigo)
    if not ruta:
        return []
    filas: list[dict] = []
    for bloque in _RE_FILA.findall(html or ""):
        celdas = _RE_CELDA.findall(bloque)
        if len(celdas) < 8:
            continue
        km_desde = numero(limpiar(celdas[3]))
        km_hasta = numero(limpiar(celdas[4]))
        tmda = numero(limpiar(celdas[5]))
        if km_desde is None or km_hasta is None or tmda is None:
            continue
        if km_hasta < km_desde:
            log.warning("tmda: %s km %s-%s invertidos, se descarta", ruta, km_desde, km_hasta)
            continue
        detalle = _RE_DETALLE.search(celdas[6] or "")
        filas.append(
            {
                "anio": anio,
                "ruta": ruta,
                "codigo_dnv": codigo,
                "provincia": limpiar(celdas[1]) or None,
                "km_desde": round(km_desde, 3),
                "km_hasta": round(km_hasta, 3),
                "tmda": int(round(tmda)),
                "seccion": limpiar(celdas[2]) or None,
                "detalle": {
                    "nro_distrito": limpiar(celdas[0]) or None,
                    "distrito": limpiar(celdas[1]) or None,
                    "observaciones": limpiar(celdas[7]) or None,
                    "id_tramo_selce": detalle.group(1) if detalle else None,
                },
            }
        )
    return filas


# --------------------------------------------------------------------------
# Descarga
# --------------------------------------------------------------------------


def _bajar(cliente: httpx.Client, url: str) -> str:
    respuesta = cliente.get(url)
    respuesta.raise_for_status()
    # cp1252 declarado por el servidor sólo a veces; se fuerza porque el visor
    # es un export de una app vieja y los acentos vienen en Windows-1252.
    return respuesta.content.decode("cp1252", errors="replace")


def descargar_anio(anio: int, cliente: httpx.Client | None = None) -> list[dict]:
    """Todas las secciones de un año. Levanta si el año no existe (404)."""
    propio = cliente is None
    cli = cliente or httpx.Client(timeout=TIEMPO_ESPERA, follow_redirects=True)
    try:
        indice = _bajar(cli, f"{BASE}/{anio}/index.html")
        codigos = rutas_del_indice(indice)
        log.info("tmda %s: %d rutas en el índice", anio, len(codigos))
        filas: list[dict] = []
        for codigo in codigos:
            try:
                html = _bajar(cli, f"{BASE}/{anio}/html_rutas/{codigo}.html")
            except httpx.HTTPError as exc:
                # Una ruta que no responde no invalida el resto: se anota y
                # sigue. Lo que NO se hace es rellenar su TMDA con nada.
                log.warning("tmda %s: ruta %s no se pudo bajar (%s)", anio, codigo, exc)
                continue
            filas.extend(parsear_ruta(html, anio, codigo))
        return filas
    finally:
        if propio:
            cli.close()


# --------------------------------------------------------------------------
# Persistencia y mapeo
# --------------------------------------------------------------------------

SQL_UPSERT_SECCION = """
INSERT INTO tmda_secciones (fuente, anio, ruta, provincia, km_desde, km_hasta,
                            tmda, seccion, detalle)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
ON CONFLICT (fuente, anio, ruta, km_desde, km_hasta) DO UPDATE SET
    provincia = EXCLUDED.provincia,
    tmda      = EXCLUDED.tmda,
    seccion   = EXCLUDED.seccion,
    detalle   = EXCLUDED.detalle,
    cargado_en = now()
"""

# ---------------------------------------------------------------------------
# EL MAPEO. Tres cosas que la consulta impone y por que:
#
#   * `r.km_oficial` NO ES OPCIONAL. Sin ese filtro un "km 4" de la RP13 cae en
#     la RP13 de cada provincia que publica una: en la red provincial el km es
#     un desplazamiento sobre la traza, no una progresiva (migracion 024).
#   * el solape se mide con `least/greatest` y tiene que ser ESTRICTAMENTE
#     positivo: dos tramos que apenas se tocan en el borde (km_hasta = km_desde)
#     no comparten transito, comparten un punto.
#   * el promedio es PONDERADO POR EL SOLAPE. El TMDA es un promedio sobre la
#     seccion; ponderar por cuanto de cada seccion cae adentro del tramo es la
#     lectura sin sesgo. `tmda_estacion` guarda la seccion que MAS aporta, para
#     que la fila se pueda auditar contra la publicacion.
# ---------------------------------------------------------------------------
SQL_MAPEAR = """
WITH solapes AS (
    SELECT r.id AS tramo_id,
           t.tmda,
           t.seccion,
           t.anio,
           least(r.km_hasta, t.km_hasta) - greatest(r.km_desde, t.km_desde) AS km
      FROM red_vial r
      JOIN tmda_secciones t
        ON t.ruta = r.ruta
       AND t.fuente = %(fuente)s
       AND t.anio = %(anio)s
       AND t.km_desde < r.km_hasta
       AND t.km_hasta > r.km_desde
     WHERE r.km_oficial
),
por_tramo AS (
    SELECT tramo_id,
           round(sum(tmda * km) / nullif(sum(km), 0))::int AS tmda,
           (array_agg(seccion ORDER BY km DESC))[1]        AS seccion,
           max(anio)                                       AS anio
      FROM solapes
     WHERE km > 0
     GROUP BY tramo_id
)
UPDATE red_vial r
   SET tmda          = p.tmda,
       tmda_anio     = p.anio,
       tmda_fuente   = %(fuente)s,
       tmda_estacion = p.seccion
  FROM por_tramo p
 WHERE p.tramo_id = r.id
"""

# ---------------------------------------------------------------------------
# LA NORMALIZACION. Percentil (`cume_dist`) de la distribucion REAL, no division
# por un maximo. La distribucion del TMDA es de cola larguisima —el maximo de
# 2025 son 242.258 veh/dia en la RN9 contra una mediana de 3.685— y dividir por
# el maximo dejaria al 95 % de la red bajo 0,05, con el orden decidido por tres
# tramos del acceso a Buenos Aires.
#
# `cume_dist` y no `percent_rank`: `percent_rank` le da exactamente 0 al tramo
# de menor transito y eso reintroduce el cero multiplicativo por la ventana.
# `cume_dist` esta en (0, 1].
# ---------------------------------------------------------------------------
SQL_EXPOSICION = """
WITH percentiles AS (
    SELECT id, cume_dist() OVER (ORDER BY tmda) AS p
      FROM red_vial
     WHERE tmda IS NOT NULL
)
UPDATE red_vial r
   SET exposicion = round(pc.p::numeric, 4)
  FROM percentiles pc
 WHERE pc.id = r.id
"""


def cargar_tmda(
    anio: int = ANIO_POR_DEFECTO,
    filas: list[dict] | None = None,
    tramos_minimos: int = 100,
) -> dict:
    """Baja, persiste, mapea a `red_vial` y calcula la exposición. Idempotente.

    `filas` permite cargar sin red (tests, o un scrapeo hecho aparte).

    `tramos_minimos` es un cortocircuito explícito: con menos tramos que eso el
    percentil no significa nada y NO se escribe `exposicion` — se deja NULL y se
    dice. Mismo criterio que `tasa_base.dias_minimos` del YAML de reglas: antes
    que un número inventado, ninguno.
    """
    if filas is None:
        filas = descargar_anio(anio)
    if not filas:
        raise RuntimeError(f"tmda {anio}: no se obtuvo ninguna sección con TMDA")

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            for f in filas:
                cur.execute(
                    SQL_UPSERT_SECCION,
                    (
                        FUENTE, f["anio"], f["ruta"], f["provincia"],
                        f["km_desde"], f["km_hasta"], f["tmda"], f["seccion"],
                        json.dumps(f["detalle"], ensure_ascii=False),
                    ),
                )

            # Se limpia el mapeo anterior ANTES de rehacerlo: si una ruta deja de
            # publicar aforo, su tramo tiene que volver a "no sabemos", no
            # quedarse con el número del año pasado haciéndose pasar por actual.
            cur.execute(
                "UPDATE red_vial SET tmda = NULL, tmda_anio = NULL, "
                "       tmda_fuente = NULL, tmda_estacion = NULL, exposicion = NULL "
                " WHERE tmda_fuente = %s OR tmda IS NOT NULL",
                (FUENTE,),
            )
            cur.execute(SQL_MAPEAR, {"fuente": FUENTE, "anio": anio})
            mapeados = cur.rowcount

            calculada = 0
            if mapeados >= tramos_minimos:
                cur.execute(SQL_EXPOSICION)
                calculada = cur.rowcount
            else:
                log.warning(
                    "tmda: sólo %d tramos con dato (mínimo %d): no se calcula el "
                    "percentil, `exposicion` queda NULL",
                    mapeados, tramos_minimos,
                )

            cur.execute(
                """
                SELECT count(*) AS tramos,
                       count(tmda) AS con_tmda,
                       count(exposicion) AS con_exposicion,
                       count(*) FILTER (WHERE km_oficial) AS km_oficial
                  FROM red_vial
                """
            )
            resumen = dict(cur.fetchone())
            cur.execute(
                """
                SELECT min(tmda) AS min, max(tmda) AS max,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY tmda) AS mediana
                  FROM red_vial WHERE tmda IS NOT NULL
                """
            )
            distribucion = dict(cur.fetchone())
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    return {
        "fuente": FUENTE,
        "anio": anio,
        "secciones": len(filas),
        "rutas": len({f["ruta"] for f in filas}),
        "tramos_mapeados": mapeados,
        "tramos_con_exposicion": calculada,
        **resumen,
        "distribucion_tmda": distribucion,
    }


# --------------------------------------------------------------------------
# CLI propio: `uv run python -m sources.red_vial.tmda ...`
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sources.red_vial.tmda",
        description="TMDA de la DNV (SelCE) -> exposición por tramo de red_vial",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_car = sub.add_parser("cargar", help="bajar, persistir y mapear")
    p_car.add_argument("--anio", type=int, default=ANIO_POR_DEFECTO)
    p_car.add_argument(
        "--csv",
        help="cargar desde un CSV ya scrapeado en vez de bajar (columnas de "
             "`sources/red_vial/TMDA.md`)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    filas = leer_csv(args.csv, args.anio) if args.csv else None
    resultado = cargar_tmda(anio=args.anio, filas=filas)
    print(json.dumps(resultado, indent=2, ensure_ascii=False, default=str))
    return 0


def leer_csv(ruta_csv: str, anio: int) -> list[dict]:
    """Carga desde un CSV con las columnas del scrapeo (ver `TMDA.md`)."""
    import csv

    filas: list[dict] = []
    with open(ruta_csv, encoding="utf-8", newline="") as fh:
        for f in csv.DictReader(fh):
            ruta = normalizar_ruta_dnv(f.get("ruta"))
            km_desde = numero(f.get("inicio_km"))
            km_hasta = numero(f.get("fin_km"))
            tmda = numero(f.get("tmda"))
            if not ruta or km_desde is None or km_hasta is None or tmda is None:
                continue
            if km_hasta < km_desde:
                continue
            filas.append(
                {
                    "anio": int(f.get("anio") or anio),
                    "ruta": ruta,
                    "codigo_dnv": f.get("ruta"),
                    "provincia": (f.get("distrito") or "").strip() or None,
                    "km_desde": round(km_desde, 3),
                    "km_hasta": round(km_hasta, 3),
                    "tmda": int(round(tmda)),
                    "seccion": (f.get("limites_del_tramo") or "").strip() or None,
                    "detalle": {
                        "nro_distrito": (f.get("nro_distrito") or "").strip() or None,
                        "distrito": (f.get("distrito") or "").strip() or None,
                        "observaciones": (f.get("observaciones") or "").strip() or None,
                        "id_tramo_selce": (f.get("id_tramo_detalle") or "").strip() or None,
                    },
                }
            )
    return filas


if __name__ == "__main__":
    sys.exit(main())
