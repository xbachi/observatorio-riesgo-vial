"""Carga de los KMZ del CIPET a `servicios_emergencia` (catálogo estático).

**No es una `source` del pipeline y no produce `events`.** Es un catálogo, igual
que `sources/segemar/carga.py` (volcanes, migración 087) y `presas` (090): el
archivo llega todos los días pero el dato tiene tres años, así que la cadencia
diaria es del envío y no del contenido. Ver FUENTE.md.

Se corre con `uv run cli.py servicios cargar`, y `job_cipet()` del scheduler
vigila una carpeta para que la carga no dependa de que alguien se acuerde.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import date
from pathlib import Path

from core.db import obtener_conexion
from sources.cipet.kmz import hash_canonico, leer_kmz

log = logging.getLogger(__name__)

# 25 km. Distinto del de volcanes (30 km, que es alcance de ceniza): acá lo que
# importa es tiempo de respuesta, y a más de 25 km por ruta el servicio ya no es
# el que llega primero. Es constante del módulo y no del YAML porque cambiarla
# sólo obliga a recalcular la tabla puente.
RADIO_TRAMO_SERVICIO_M = 25_000

ENTRADA_POR_DEFECTO = Path(__file__).resolve().parents[2] / "data" / "entradas" / "cipet"


def dir_entrada() -> Path:
    return Path(os.getenv("CIPET_ENTRADA_DIR") or ENTRADA_POR_DEFECTO)


SQL_ULTIMO_HASH = """
SELECT contenido_hash
  FROM servicios_cargas
 WHERE categoria = %(categoria)s AND NOT sin_novedad
 ORDER BY cargado_en DESC
 LIMIT 1
"""

SQL_UPSERT = """
INSERT INTO servicios_emergencia (
    categoria, fuente_id, nombre, geom, provincia_declarada, provincia,
    provincia_origen, localidad, partido, direccion, telefono, camas,
    autobombas, ambulancias, atencion_24h, relevado_en, actualizado_en,
    propiedades
) VALUES (
    %(categoria)s, %(fuente_id)s, %(nombre)s,
    ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography,
    %(provincia_declarada)s, %(provincia_declarada)s, 'declarada',
    %(localidad)s, %(partido)s, %(direccion)s, %(telefono)s, %(camas)s,
    %(autobombas)s, %(ambulancias)s, %(atencion_24h)s, %(relevado_en)s,
    %(actualizado_en)s, %(propiedades)s::jsonb
)
ON CONFLICT (categoria, fuente_id) DO UPDATE SET
    nombre              = EXCLUDED.nombre,
    geom                = EXCLUDED.geom,
    provincia_declarada = EXCLUDED.provincia_declarada,
    -- Se vuelve a 'declarada' y el pase por geometría de más abajo decide: si
    -- no se reseteara, un punto que se movió fuera de todo polígono se quedaría
    -- con la provincia calculada de la entrega anterior, y `provincia_origen`
    -- estaría mintiendo sobre de dónde salió.
    provincia           = EXCLUDED.provincia_declarada,
    provincia_origen    = 'declarada',
    localidad           = EXCLUDED.localidad,
    partido             = EXCLUDED.partido,
    direccion           = EXCLUDED.direccion,
    telefono            = EXCLUDED.telefono,
    camas               = EXCLUDED.camas,
    autobombas          = EXCLUDED.autobombas,
    ambulancias         = EXCLUDED.ambulancias,
    atencion_24h        = EXCLUDED.atencion_24h,
    relevado_en         = EXCLUDED.relevado_en,
    actualizado_en      = EXCLUDED.actualizado_en,
    propiedades         = EXCLUDED.propiedades,
    -- Un registro que vuelve después de faltar se REABRE, no se duplica.
    visto_hasta         = NULL
RETURNING (xmax = 0) AS insertado, id
"""

# Un registro que deja de venir NO SE BORRA: se le pone `visto_hasta`. Un
# servicio que desaparece del archivo no es un servicio que dejó de existir,
# puede ser un error de la entrega.
SQL_BAJAS = """
UPDATE servicios_emergencia
   SET visto_hasta = now()
 WHERE categoria = %(categoria)s
   AND visto_hasta IS NULL
   AND fuente_id <> ALL (%(vigentes)s)
"""

# La provincia se resuelve por GEOMETRÍA contra `provincias` (migración 095).
# Si el punto no cae en ningún polígono queda la declarada; si tampoco hay,
# `sin_resolver`. Una provincia deducida de un campo de texto y una calculada
# contra el polígono no son la misma afirmación, y por eso se guarda de dónde
# salió cada una — mismo criterio que `red_vial.provincia_origen`.
#
# Va contra `provincias_partes` (el `ST_Subdivide` de `sources/red_vial/
# provincias.py`) y no contra `provincias`: medido acá, `ST_Intersects` de un
# punto contra los polígonos provinciales enteros no había terminado a los 90 s
# para una sola categoría —el de Tierra del Fuego incluye el reclamo antártico,
# 3,2 M de vértices—, porque el índice descarta por bbox y el bbox de esas
# provincias es medio país. Con las partes subdivididas son 2 s para las tres.
# Es el mismo derivado, por el mismo motivo, que ya resolvió `red_vial`.
SQL_PROVINCIA_POR_GEOM = """
UPDATE servicios_emergencia s
   SET provincia = p.nombre, provincia_origen = 'geom'
  FROM provincias_partes pp
  JOIN provincias p ON p.in1 = pp.in1
 WHERE s.categoria = %(categoria)s
   AND ST_Intersects(s.geom::geometry, pp.geom)
"""

SQL_PROVINCIA_SIN_RESOLVER = """
UPDATE servicios_emergencia
   SET provincia_origen = 'sin_resolver'
 WHERE categoria = %(categoria)s
   AND provincia_origen <> 'geom'
   AND provincia IS NULL
"""

# ST_DWithin sobre `geography` SIN cast (el cast anula el índice GiST).
SQL_TRAMO_SERVICIO = """
INSERT INTO tramo_servicio (servicio_id, tramo_id, distancia_m)
SELECT s.id, r.id, ST_Distance(s.geom, r.geom)
  FROM servicios_emergencia s
  JOIN red_vial r ON r.geom IS NOT NULL AND ST_DWithin(r.geom, s.geom, %(radio_m)s)
 WHERE s.categoria = %(categoria)s AND s.visto_hasta IS NULL
ON CONFLICT (servicio_id, tramo_id) DO UPDATE SET distancia_m = EXCLUDED.distancia_m
"""

SQL_TRAMO_LIMPIAR_BAJAS = """
DELETE FROM tramo_servicio ts
 USING servicios_emergencia s
 WHERE ts.servicio_id = s.id
   AND s.categoria = %(categoria)s
   AND s.visto_hasta IS NOT NULL
"""

SQL_REGISTRAR_CARGA = """
INSERT INTO servicios_cargas (
    categoria, archivo, contenido_hash, filas, altas, cambios, bajas,
    descartadas, sin_novedad
) VALUES (
    %(categoria)s, %(archivo)s, %(contenido_hash)s, %(filas)s, %(altas)s,
    %(cambios)s, %(bajas)s, %(descartadas)s, %(sin_novedad)s
)
RETURNING id
"""


def _a_json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False, default=str)


def cargar_kmz(
    ruta: str | Path,
    dry_run: bool = False,
    radio_m: int = RADIO_TRAMO_SERVICIO_M,
) -> dict:
    """Carga UN KMZ, en una transacción. Devuelve el resumen de la entrega."""
    ruta = Path(ruta)
    categoria, filas, descartadas = leer_kmz(ruta)
    contenido = hash_canonico(filas)

    resumen = {
        "categoria": categoria,
        "archivo": ruta.name,
        "contenido_hash": contenido,
        "filas": len(filas),
        "descartadas": descartadas,
        "altas": 0,
        "cambios": 0,
        "bajas": 0,
        "sin_novedad": False,
        "tramos_asociados": 0,
        "dry_run": dry_run,
    }

    if dry_run:
        return resumen

    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            # `ALTER DATABASE observatorio SET statement_timeout = '30s'` es el
            # cinturón de las lecturas, y esto es una reconstrucción de catálogo:
            # 4.893 puntos contra 20.345 tramos a 25 km no entran en 30 s. Se
            # sube acá y sólo acá, con SET LOCAL (muere con la transacción),
            # igual que `core.probabilidad.reconstruir_match`.
            cur.execute("SET LOCAL statement_timeout = '10min'")
            cur.execute(SQL_ULTIMO_HASH, {"categoria": categoria})
            previa = cur.fetchone()

            # Rama esperada casi todos los días: el archivo llega igual. Se
            # registra la entrega (para poder contestar "¿alguna vez cambia?")
            # y NO se toca `servicios_emergencia`.
            if previa and previa["contenido_hash"] == contenido:
                resumen["sin_novedad"] = True
            else:
                for fila in filas:
                    cur.execute(
                        SQL_UPSERT,
                        {**fila, "propiedades": _a_json(fila["propiedades"])},
                    )
                    if cur.fetchone()["insertado"]:
                        resumen["altas"] += 1
                    else:
                        resumen["cambios"] += 1

                cur.execute(
                    SQL_BAJAS,
                    {"categoria": categoria, "vigentes": [f["fuente_id"] for f in filas]},
                )
                resumen["bajas"] = cur.rowcount

                cur.execute(SQL_PROVINCIA_POR_GEOM, {"categoria": categoria})
                cur.execute(SQL_PROVINCIA_SIN_RESOLVER, {"categoria": categoria})

                cur.execute(SQL_TRAMO_LIMPIAR_BAJAS, {"categoria": categoria})
                cur.execute(
                    SQL_TRAMO_SERVICIO, {"categoria": categoria, "radio_m": radio_m}
                )
                resumen["tramos_asociados"] = cur.rowcount

            cur.execute(
                SQL_REGISTRAR_CARGA,
                {
                    "categoria": categoria,
                    "archivo": ruta.name,
                    "contenido_hash": contenido,
                    "filas": len(filas),
                    "altas": resumen["altas"],
                    "cambios": resumen["cambios"],
                    "bajas": resumen["bajas"],
                    "descartadas": descartadas,
                    "sin_novedad": resumen["sin_novedad"],
                },
            )
            resumen["carga_id"] = cur.fetchone()["id"]
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    return resumen


def cargar_directorio(
    directorio: str | Path | None = None,
    dry_run: bool = False,
    mover: bool = False,
) -> list[dict]:
    """Carga todos los `*.kmz`/`*.kml` de un directorio.

    Con `mover=True` (el scheduler), cada archivo va a `procesados/AAAA-MM-DD/`
    si salió bien y a `fallidos/` si no: **un archivo que falla no frena a los
    demás**, y queda a mano para revisarlo.
    """
    directorio = Path(directorio) if directorio else dir_entrada()
    if not directorio.is_dir():
        log.info("cipet: %s no existe, nada que cargar", directorio)
        return []

    archivos = sorted(
        p for p in directorio.iterdir()
        if p.is_file() and p.suffix.lower() in (".kmz", ".kml")
    )
    resultados: list[dict] = []
    for archivo in archivos:
        try:
            resumen = cargar_kmz(archivo, dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001 - un archivo roto no frena al resto
            log.exception("cipet: falló %s", archivo.name)
            resultados.append({"archivo": archivo.name, "error": str(exc)})
            if mover and not dry_run:
                _mover(archivo, directorio / "fallidos")
            continue
        resultados.append(resumen)
        if mover and not dry_run:
            _mover(archivo, directorio / "procesados" / date.today().isoformat())
    return resultados


def _mover(archivo: Path, destino_dir: Path) -> None:
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / archivo.name
    if destino.exists():
        destino.unlink()
    shutil.move(str(archivo), str(destino))


SQL_ESTADO = """
SELECT c.categoria::text                       AS categoria,
       c.archivo,
       c.contenido_hash,
       c.filas,
       c.altas, c.cambios, c.bajas, c.descartadas,
       c.sin_novedad,
       c.cargado_en,
       (SELECT count(*) FROM servicios_emergencia s
         WHERE s.categoria = c.categoria AND s.visto_hasta IS NULL)  AS vigentes,
       (SELECT count(*) FROM servicios_emergencia s
         WHERE s.categoria = c.categoria AND s.visto_hasta IS NOT NULL) AS dados_de_baja,
       (SELECT count(*) FROM servicios_cargas x
         WHERE x.categoria = c.categoria)                            AS entregas,
       (SELECT count(*) FROM servicios_cargas x
         WHERE x.categoria = c.categoria AND NOT x.sin_novedad)      AS entregas_con_novedad,
       (SELECT max(s.actualizado_en) FROM servicios_emergencia s
         WHERE s.categoria = c.categoria)                            AS dato_mas_nuevo
  FROM servicios_cargas c
  JOIN (
        SELECT categoria, max(cargado_en) AS cargado_en
          FROM servicios_cargas GROUP BY categoria
       ) u ON u.categoria = c.categoria AND u.cargado_en = c.cargado_en
 ORDER BY c.categoria
"""


def estado() -> list[dict]:
    """Por categoría: última entrega, si hubo novedad y cuántas hubo en total.

    Contesta la pregunta que motivó todo esto: *el archivo que me mandan a
    diario, ¿alguna vez cambia?*
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_ESTADO)
            return [dict(f) for f in cur.fetchall()]
    finally:
        con.close()
