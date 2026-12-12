"""Fuente `dmh_py`: nivel del Paraguay y del Paraná publicado por DMH Paraguay.

MEDICIÓN aguas arriba, mismo rol que `ana`: `extraer()` devuelve siempre `[]` y
las filas van a `niveles_rio` desde `persistir_extra`. No genera `observations`
ni `events`. En dry-run el runner pasa `cur=None` y acá sólo se imprime.

Un `DocumentoCrudo` por estación, como `ana`: la página de cada localidad se
hashea por separado y una que no cambió se saltea sin arrastrar al resto.

Las cuatro trampas del formato (los 60 días que son 30, la fecha sin hora, los
metros que van en cm y Ladário) están en FUENTE.md.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable
from zoneinfo import ZoneInfo

from selectolax.parser import HTMLParser

from core.db import obtener_conexion
from core.http import cliente
from core.modelos import Observacion
from core.calidad import BalanceDescarga
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

URL_ESTACION = "https://www.meteorologia.gov.py/nivel-rio/vermas.php"

# Paraguay dejó el horario de verano en 2024 y quedó fijo en UTC-3, pero se usa
# la zona nombrada igual: si vuelve a cambiar, lo resuelve la tzdata y no un
# número mágico acá.
TZ_PY = ZoneInfo("America/Asuncion")

RE_FECHA = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")
RE_METROS = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*m", re.I)

SQL_ESTACIONES = """
SELECT codigo, nombre, rio, pais,
       ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lon
  FROM estaciones_hidro
 WHERE operador = 'dmh_py' AND activa
 ORDER BY codigo
"""

SQL_UPSERT = f"""
INSERT INTO niveles_rio (
    codigo_estacion, nombre_estacion, rio, pais,
    nivel_cm, caudal_m3s, lluvia_mm, medido_en, capturado_en, geom
) VALUES (
    %s, %s, %s, %s,
    %s, NULL, NULL, %s, {SQL_CAPTURADO_EN},
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END
)
ON CONFLICT (codigo_estacion, medido_en) DO UPDATE SET
    nivel_cm     = EXCLUDED.nivel_cm,
    capturado_en = EXCLUDED.capturado_en
    -- Sin este WHERE, cada corrida reescribe `capturado_en` de los 30 días que
    -- vuelven iguales y se pierde cuándo vimos cada lectura por primera vez.
    WHERE niveles_rio.nivel_cm IS DISTINCT FROM EXCLUDED.nivel_cm
RETURNING (xmax = 0) AS insertada
"""


class ErrorDmhPy(RuntimeError):
    """Error no recuperable del sitio de DMH Paraguay."""


# --------------------------------------------------------------------- parseo


def _fecha(texto: str) -> datetime | None:
    """'20-08-2026' -> 2026-08-20 00:00 hora de Asunción.

    La página publica FECHA, no instante: 00:00 es el piso del día y una
    CONVENCIÓN declarada, no una hora medida. Ver FUENTE.md, trampa 2.
    """
    m = RE_FECHA.match((texto or "").strip())
    if not m:
        return None
    dia, mes, anio = (int(g) for g in m.groups())
    try:
        return datetime(anio, mes, dia, tzinfo=TZ_PY)
    except ValueError:
        return None


def _centimetros(texto: str | None) -> Decimal | None:
    """'10.18m' -> Decimal('1018'). Sin número -> None (ausente = null)."""
    if not texto:
        return None
    m = RE_METROS.search(texto)
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", ".")) * 100
    except InvalidOperation:
        return None


def parsear_pagina(html: str) -> dict:
    """HTML de la estación -> `{localidad, lecturas}`, de vieja a nueva."""
    arbol = HTMLParser(html)

    localidad = None
    for nodo in arbol.css("h3"):
        texto = (nodo.text() or "").strip()
        if texto.lower().startswith("localidad:"):
            localidad = texto.split(":", 1)[1].strip() or None
            break

    lecturas: list[dict] = []
    for fila in arbol.css("table tbody tr"):
        celdas = fila.css("td")
        if len(celdas) < 2:
            continue
        medido_en = _fecha(celdas[0].text())
        if medido_en is None:
            continue
        lecturas.append({"medido_en": medido_en, "nivel_cm": _centimetros(celdas[1].text())})
    lecturas.sort(key=lambda l: l["medido_en"])

    return {"localidad": localidad, "lecturas": lecturas}


# --------------------------------------------------------------------- catálogo


def estaciones_del_catalogo() -> list[dict]:
    """Las estaciones activas de `dmh_py` en `estaciones_hidro`.

    Abre su propia conexión, como `ina_pronostico` y `pna_web`: `descargar`
    corre antes de que el runner abra la transacción del documento.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_ESTACIONES)
            filas = cur.fetchall()
        con.commit()
    finally:
        con.close()
    return [dict(f) for f in filas]


# ---------------------------------------------------------------------- fuente


class FuenteDmhPy(FuenteBase):
    """Una página por estación; sin observaciones, sólo `niveles_rio`."""

    clave = "dmh_py"
    itera_corredores = False
    requiere_mediciones = True

    def __init__(self) -> None:
        self._ok: list[str] = []
        self._sin_datos: list[str] = []
        self._con_error: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        estaciones = estaciones_del_catalogo()
        if not estaciones:
            raise ErrorDmhPy(
                "no hay estaciones activas de dmh_py en `estaciones_hidro`: "
                "cargá el catálogo con `cli.py catalogos cargar --catalogo "
                "estaciones_cuenca_plata`"
            )

        self.balance_descarga = BalanceDescarga(previstos=len(estaciones))
        with cliente(self.clave) as http:
            for estacion in estaciones:
                codigo = str(estacion["codigo"])
                url = f"{URL_ESTACION}?id={codigo}"
                try:
                    respuesta = http.get(URL_ESTACION, params={"id": codigo})
                    respuesta.raise_for_status()
                except Exception as exc:
                    self.balance_descarga.fallo(exc)
                    # Una estación caída no tira la corrida: el resto se baja.
                    self._con_error.append(codigo)
                    log.exception("dmh_py: falló la estación %s", codigo)
                    continue

                self._ok.append(codigo)
                yield DocumentoCrudo(
                    url=url,
                    contenido_texto=respuesta.text,
                    content_type="text/html",
                    id_externo=codigo,
                    metadatos={
                        "codigo_estacion": codigo,
                        "nombre_estacion": estacion.get("nombre"),
                        "rio": estacion.get("rio"),
                        # País del OPERADOR, no de la regla. Ver FUENTE.md.
                        "pais": estacion.get("pais") or "PY",
                        "lat": estacion.get("lat"),
                        "lon": estacion.get("lon"),
                    },
                )

        if not self._ok and self._con_error:
            raise ErrorDmhPy(
                f"ninguna de las {len(self._con_error)} estaciones respondió: "
                "el sitio de DMH Paraguay puede estar caído"
            )

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un nivel de río no es un hecho vial reportado: va a `niveles_rio`."""
        return []

    # ------------------------------------------------------------ persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        if not doc.contenido_texto:
            return []
        meta = doc.metadatos or {}
        pagina = parsear_pagina(doc.contenido_texto)

        # El código del catálogo manda: es la identidad con la que se consulta
        # la serie y la que forma la clave. El nombre de la página se prefiere
        # sobre el del KML, que lo escribió una persona a mano.
        codigo = str(meta.get("codigo_estacion"))
        nombre = pagina["localidad"] or meta.get("nombre_estacion")
        rio = meta.get("rio")
        pais = meta.get("pais") or "PY"
        lat, lon = meta.get("lat"), meta.get("lon")

        return [
            (
                codigo, nombre, rio, pais,
                lectura["nivel_cm"], lectura["medido_en"],
                lon, lat, lon, lat,
            )
            for lectura in pagina["lecturas"]
        ]

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            # La estación existe pero la tabla vino vacía: no es un fallo
            # nuestro, se anota y la corrida sigue.
            self._sin_datos.append(str(doc.id_externo))
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            resultado = cur.fetchone()
            if resultado and resultado["insertada"]:
                insertadas += 1
        log.info(
            "dmh_py %s (%s) -> %d lecturas (%d nuevas)",
            doc.id_externo, filas[0][1], len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    # ------------------------------------------------------------------ cierre

    def nota(self) -> str | None:
        partes = [f"estaciones ok: {len(self._ok)}"]
        if self._sin_datos:
            partes.append(f"sin lecturas: {','.join(self._sin_datos)}")
        if self._con_error:
            partes.append(f"con error: {','.join(self._con_error)}")
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "dmh_py: %d estación(es) ok, %d sin lecturas, %d con error",
            len(self._ok), len(self._sin_datos), len(self._con_error),
        )

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        momentos = [f[5] for f in filas]
        print(
            f"\n[dry-run] niveles_rio estacion={doc.id_externo} "
            f"({filas[0][1]}) río={filas[0][2]} filas={len(filas)}"
        )
        print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        print(f"  {'medido_en':<30} {'nivel_cm':>10}")
        for fila in filas[-3:]:
            print(f"  {fila[5].isoformat():<30} {str(fila[4]):>10}")
        if len(filas) > 3:
            print(f"  ... {len(filas) - 3} filas más (no se escriben en dry-run)")
