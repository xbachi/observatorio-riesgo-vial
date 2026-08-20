"""Catálogos congelados: la geografía que hoy sólo baja con la credencial SINAME.

POR QUÉ EXISTE
==============
De las 8 fuentes que todavía usan `SINAME_USUARIO`/`SINAME_PASSWORD`, varias
traen **dos cosas distintas en la misma capa**:

* un **catálogo** — dónde está cada presa, cada playa de camiones, cada puerto,
  con sus umbrales. Es geografía e identidad: cambia cada varios años.
* una **medición** — el nivel de hoy, cuántos camiones hay ahora, la altura del
  río. Cambia todo el tiempo y sólo tiene sentido en vivo.

Confundirlas es lo que hacía que un corte de credencial se llevara puestas las
dos. El catálogo **no hace falta bajarlo**: es estable, entra en unos pocos kB, y
congelado en el repo permite que una base nueva se levante sin credencial. La
medición sigue necesitándola, y eso es honesto decirlo así.

Es el mismo patrón que ya se aplicó a las 168 zonas del SMN
(`config/zonas_smn_geom.geojson`), y por la misma razón: un corte no borraba la
tabla, la volvía **irreconstruible**, que es peor porque no se nota hasta que
alguien necesita rehacer la base.

QUÉ NO SE CONGELA, Y ES DELIBERADO
==================================
`niveles_presa`, `alturas_pna.registro` y `aparcaderos.aparcados/libre` no están
acá. Congelar una medición sería guardar la foto de un martes y hacerla pasar
por un hecho vigente — el mismo error que este proyecto evita en todos lados.

CÓMO SE ACTUALIZA
=================
A mano y a propósito: `cli.py catalogos congelar --catalogo presas` vuelve a
extraerlo de la base (que hay que haber cargado con credencial) y reescribe el
JSON. No hay sincronización automática porque no hace falta: si ORSEP suma una
presa, alguien tiene que mirarlo igual.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

DIR_CATALOGOS = Path(__file__).resolve().parents[1] / "config" / "catalogos"

#: Qué se puede congelar, y cómo se escribe cada fila en su tabla.
#:
#: `sql` es un upsert por la clave natural del catálogo. Los tres son
#: idempotentes y **no tocan las columnas de medición**: cargar el catálogo
#: sobre una base con datos no pisa una lectura con un NULL.
CATALOGOS: dict[str, dict] = {
    "presas": {
        "archivo": "presas.json",
        "tabla": "presas",
        # La clave real de la tabla es `(nombre, geom)`, no `nombre` a secas:
        # dos presas pueden llamarse igual en regionales distintas.
        "clave": "(nombre, geom)",
        "sql": """
            INSERT INTO presas (capa, nombre, rio, regional, nro_orsep, geom,
                                nivel_maximo_normal_m, nivel_maximo_extraordinario_m,
                                nivel_cresta_vertedero_m, nivel_alerta_crecidas_m,
                                caudal_alerta_crecidas_m3s)
            VALUES (%(capa)s, %(nombre)s, %(rio)s, %(regional)s, %(nro_orsep)s,
                    ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography,
                    %(nivel_maximo_normal_m)s, %(nivel_maximo_extraordinario_m)s,
                    %(nivel_cresta_vertedero_m)s, %(nivel_alerta_crecidas_m)s,
                    %(caudal_alerta_crecidas_m3s)s)
            ON CONFLICT (nombre, geom) DO UPDATE SET
                rio = EXCLUDED.rio, regional = EXCLUDED.regional,
                nro_orsep = EXCLUDED.nro_orsep, geom = EXCLUDED.geom,
                nivel_maximo_normal_m = EXCLUDED.nivel_maximo_normal_m,
                nivel_maximo_extraordinario_m = EXCLUDED.nivel_maximo_extraordinario_m,
                nivel_cresta_vertedero_m = EXCLUDED.nivel_cresta_vertedero_m,
                nivel_alerta_crecidas_m = EXCLUDED.nivel_alerta_crecidas_m,
                caudal_alerta_crecidas_m3s = EXCLUDED.caudal_alerta_crecidas_m3s
        """,
    },
    "pna_puertos": {
        "archivo": "pna_puertos.json",
        "tabla": "puertos_pna",
        "clave": "id_externo",
        # Sólo el catálogo: `registro`, `variacion` y `medido_en` viven en
        # `alturas_pna` y no tienen nada que hacer acá.
        "sql": """
            INSERT INTO puertos_pna (id_externo, estacion, rio, pais, geom,
                                     alerta, evacuacion)
            VALUES (%(id_externo)s, %(estacion)s, %(rio)s, %(pais)s,
                    CASE WHEN %(lat)s::float8 IS NULL OR %(lon)s::float8 IS NULL
                         THEN NULL
                         ELSE ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography
                    END,
                    %(alerta)s, %(evacuacion)s)
            ON CONFLICT (id_externo) DO UPDATE SET
                estacion = EXCLUDED.estacion, rio = EXCLUDED.rio,
                pais = EXCLUDED.pais, geom = EXCLUDED.geom,
                alerta = EXCLUDED.alerta, evacuacion = EXCLUDED.evacuacion,
                cargado_en = now()
        """,
    },
    "estaciones_cuenca_plata": {
        "archivo": "estaciones_cuenca_plata.json",
        "tabla": "estaciones_hidro",
        "clave": "(operador, codigo)",
        # A DIFERENCIA de `cli.py ina catalogo`, este upsert SÍ escribe `activa`
        # y `notas`: para estos operadores la decisión humana no vive en la
        # tabla sino en el catálogo (`INACTIVAS` de
        # scripts/kml_cuenca_del_plata.py, con el motivo escrito al lado). La
        # regla sigue siendo la misma —una decisión curada no se pisa con un
        # default— sólo que acá el archivo ES la curaduría.
        #
        # No toca ningún umbral (`nivel_alerta_cm` y compañía): el KML no los
        # trae y escribir NULL sobre un umbral cargado sería perder el único
        # número que convierte "el río subió" en una decisión.
        "sql": """
            INSERT INTO estaciones_hidro (operador, codigo, nombre, rio, pais,
                                          red, geom, url_publicacion, activa, notas)
            VALUES (%(operador)s, %(codigo)s, %(nombre)s, %(rio)s, %(pais)s,
                    %(red)s,
                    CASE WHEN %(lat)s::float8 IS NULL OR %(lon)s::float8 IS NULL
                         THEN NULL
                         ELSE ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography
                    END,
                    %(url_publicacion)s, %(activa)s, %(notas)s)
            ON CONFLICT (operador, codigo) DO UPDATE SET
                nombre = EXCLUDED.nombre, rio = EXCLUDED.rio,
                pais = EXCLUDED.pais, red = EXCLUDED.red, geom = EXCLUDED.geom,
                url_publicacion = EXCLUDED.url_publicacion,
                activa = EXCLUDED.activa, notas = EXCLUDED.notas,
                actualizado_en = now()
        """,
    },
    # ⚠️ `aparcaderos` NO está acá, y el archivo congelado existe igual.
    #
    # Su tabla tiene clave única `(capa, id_externo, actualizado)`: **no es un
    # catálogo sino un historial de fotos**, una fila por cada vez que la capa
    # informó la ocupación de esa playa. Escribir el catálogo ahí obligaría a
    # inventarle un `actualizado`, o sea a fabricar una foto que nunca existió.
    #
    # `config/catalogos/aparcaderos.json` queda como dato de referencia —las 21
    # playas con su ubicación y capacidad, que es lo irreconstruible— y se puede
    # leer con `cargar_archivo("aparcaderos")`. Para poder cargarlo haría falta
    # separar catálogo de medición como se hizo con `puertos_pna` (migración
    # 098); mientras tanto, decirlo es mejor que forzarlo.
}


#: Congelados que NO se cargan en una tabla, y por qué. Se leen igual con
#: `cargar_archivo`: el archivo es lo que hace reconstruible el dato.
SOLO_REFERENCIA = {
    "aparcaderos": (
        "su tabla es un historial de fotos con clave `(capa, id_externo, "
        "actualizado)`, no un catálogo: escribirlo ahí obligaría a inventar un "
        "`actualizado` y fabricar una foto que nunca existió"
    ),
}


def cargar_archivo(nombre: str) -> dict:
    """Lee el JSON congelado de un catálogo (cargable o de sólo referencia)."""
    conocidos = set(CATALOGOS) | set(SOLO_REFERENCIA)
    if nombre not in conocidos:
        raise ValueError(
            f"catálogo desconocido: {nombre!r} (hay: {', '.join(sorted(conocidos))})"
        )
    archivo = (CATALOGOS.get(nombre) or {}).get("archivo") or f"{nombre}.json"
    ruta = DIR_CATALOGOS / archivo
    with ruta.open(encoding="utf-8") as fh:
        return json.load(fh)


def cargar(cur, nombre: str) -> dict:
    """Escribe el catálogo congelado en su tabla. Idempotente, sin credencial."""
    cfg = CATALOGOS[nombre]
    doc = cargar_archivo(nombre)
    filas = doc.get("filas") or []
    escritas = 0
    for fila in filas:
        cur.execute(cfg["sql"], fila)
        escritas += cur.rowcount or 0
    cur.execute(f"SELECT count(*) AS n FROM {cfg['tabla']}")
    total = cur.fetchone()["n"]
    log.info("catálogo %s: %d filas del repo, %d en la tabla", nombre, len(filas), total)
    return {
        "catalogo": nombre,
        "en_el_repo": len(filas),
        "escritas": escritas,
        "en_la_tabla": total,
        "congelado_en": doc.get("_congelado_en"),
    }
