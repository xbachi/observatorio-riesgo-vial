"""Fuente `pna_web`: altura de los ríos por el sitio público de Prefectura.

MEDICIÓN, no hecho reportado: `extraer()` devuelve siempre `[]` y las filas van
a `alturas_pna` (con `fuente = 'pna_web'`) desde `persistir_extra`. En dry-run
el runner pasa `cur=None` y acá sólo se imprime.

Un `DocumentoCrudo` por puerto, como `ana`: así la página de cada puerto se
hashea por separado y un puerto que no cambió se saltea sin arrastrar al resto.

Las cinco trampas del formato (el parámetro `tiempo` decorativo, la zona
horaria medida contra SINAME, `emitido_en = medido_en`, lo que no se deriva y
los umbrales que se contrastan sin pisarse) están en FUENTE.md.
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
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

URL_BASE = "https://contenidosweb.prefecturanaval.gob.ar/alturas/"

# `tiempo` lo IGNORA el servidor (medido 2026-08-20: 7 y 365 devuelven las
# mismas 728 filas). Se manda 365 igual, para que la intención quede escrita en
# la URL del crudo: si algún día el servidor empieza a respetarlo, ya pedimos
# el año entero.
PARAMS = {"page": "historico", "tiempo": "365"}

# Las fechas de la tabla vienen sin zona y son hora local argentina. No es una
# suposición: la lectura `2026-08-19 12:00 → 2.97 Mts` de Rosario coincide
# exactamente con la fila que la capa SINAME ya había escrito como
# `medido_en = 2026-08-19 12:00 ART`. Ver FUENTE.md, trampa 2.
TZ_PNA = ZoneInfo("America/Argentina/Buenos_Aires")

RE_FECHA = re.compile(r"(\d{4})-(\d{2})-(\d{2}).*?(\d{1,2}):(\d{2})", re.S)
RE_METROS = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*Mts", re.I)

SQL_PUERTOS = """
SELECT id_externo, estacion, rio, pais,
       ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lon,
       alerta, evacuacion
  FROM puertos_pna
 ORDER BY id_externo
"""

SQL_UPSERT = f"""
INSERT INTO alturas_pna (
    fuente,
    id_externo, estacion, rio, pais,
    lat, lon, geom,
    registro, registro_precedente, variacion, alerta, evacuacion,
    estado_pna, horas_entre_lecturas,
    medido_en, emitido_en, capturado_en
) VALUES (
    'pna_web',
    %s, %s, %s, %s,
    %s::float8, %s::float8,
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326)::geography END,
    %s, NULL, NULL, %s, %s,
    NULL, NULL,
    %s, %s, {SQL_CAPTURADO_EN}
)
ON CONFLICT (fuente, id_externo, medido_en) DO UPDATE SET
    registro   = EXCLUDED.registro,
    alerta     = EXCLUDED.alerta,
    evacuacion = EXCLUDED.evacuacion,
    emitido_en = EXCLUDED.emitido_en,
    capturado_en = EXCLUDED.capturado_en
    -- Sin este WHERE, cada corrida que vuelve a ver las mismas 728 lecturas les
    -- reescribe `capturado_en` y se pierde cuándo las vimos por primera vez.
    -- Mismo patrón que `sources/pna`, `sources/orsep` y `sources/inpres`.
    WHERE alturas_pna.registro   IS DISTINCT FROM EXCLUDED.registro
       OR alturas_pna.alerta     IS DISTINCT FROM EXCLUDED.alerta
       OR alturas_pna.evacuacion IS DISTINCT FROM EXCLUDED.evacuacion
RETURNING (xmax = 0) AS insertada
"""


class ErrorPnaWeb(RuntimeError):
    """Error no recuperable del sitio de Prefectura."""


# --------------------------------------------------------------------- parseo


def _metros(texto: str | None) -> Decimal | None:
    """'2.97 Mts' -> Decimal('2.97'). Sin número -> None (ausente = null)."""
    if not texto:
        return None
    m = RE_METROS.search(texto)
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", "."))
    except InvalidOperation:
        return None


def _float(valor) -> float | None:
    return None if valor is None else float(valor)


def _momento(texto: str) -> datetime | None:
    """'2026-08-19  12:00' (hora argentina) -> datetime con tz."""
    m = RE_FECHA.search(texto or "")
    if not m:
        return None
    a, mes, dia, hora, minuto = (int(g) for g in m.groups())
    try:
        return datetime(a, mes, dia, hora, minuto, tzinfo=TZ_PNA)
    except ValueError:
        return None


def parsear_pagina(html: str) -> dict:
    """HTML del puerto -> `{estacion, rio, alerta, evacuacion, lecturas}`.

    `lecturas` viene ordenada de vieja a nueva. El bloque "Datos del Puerto"
    se lee de los `<b>` y no de una posición fija: el sitio ya renderiza los
    condicionales PHP como comentarios HTML y no conviene atarse a la forma.
    """
    arbol = HTMLParser(html)

    etiquetas: dict[str, str] = {}
    for nodo in arbol.css("b"):
        clave = (nodo.text() or "").strip().rstrip(":").strip().lower()
        cola = (nodo.next.text() if nodo.next else "") or ""
        if clave:
            etiquetas[clave] = cola.strip()

    puerto = etiquetas.get("puerto") or ""
    estacion, _, rio = puerto.partition(" en río ")

    lecturas: list[dict] = []
    for fila in arbol.css("table.fpTable tbody tr"):
        celdas = fila.css("td")
        if len(celdas) < 2:
            continue
        medido_en = _momento(celdas[0].text())
        registro = _metros(celdas[1].text())
        if medido_en is None:
            continue
        lecturas.append({"medido_en": medido_en, "registro": registro})
    lecturas.sort(key=lambda l: l["medido_en"])

    return {
        "estacion": estacion.strip() or None,
        "rio": rio.strip() or None,
        "alerta": _metros(etiquetas.get("alerta")),
        "evacuacion": _metros(etiquetas.get("evacuación") or etiquetas.get("evacuacion")),
        "lecturas": lecturas,
    }


# --------------------------------------------------------------------- catálogo


def puertos_del_catalogo() -> list[dict]:
    """Los puertos de `puertos_pna`: qué `id` pedir y con qué contrastar.

    Abre su propia conexión, como `ina_pronostico`: `descargar` corre antes de
    que el runner abra la transacción del documento.
    """
    con = obtener_conexion()
    try:
        with con.cursor() as cur:
            cur.execute(SQL_PUERTOS)
            filas = cur.fetchall()
        con.commit()
    finally:
        con.close()
    return [dict(f) for f in filas]


# ---------------------------------------------------------------------- fuente


class FuentePnaWeb(FuenteBase):
    """Una página por puerto; sin observaciones, sólo `alturas_pna`."""

    clave = "pna_web"
    itera_corredores = False

    def __init__(self) -> None:
        self._ok: list[str] = []
        self._con_error: list[str] = []
        self._discrepancias: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        puertos = puertos_del_catalogo()
        if not puertos:
            raise ErrorPnaWeb(
                "`puertos_pna` está vacía: cargá el catálogo con "
                "`cli.py catalogos cargar --catalogo pna_puertos` (migración 098)"
            )

        with cliente(self.clave, follow_redirects=True) as http:
            for puerto in puertos:
                id_externo = str(puerto["id_externo"])
                params = {**PARAMS, "id": id_externo}
                url = f"{URL_BASE}?page=historico&tiempo=365&id={id_externo}"
                try:
                    respuesta = http.get(URL_BASE, params=params)
                    respuesta.raise_for_status()
                except Exception:
                    # Un puerto caído no tira la corrida: el resto se baja igual.
                    self._con_error.append(id_externo)
                    log.exception("pna_web: falló el puerto %s", id_externo)
                    continue

                self._ok.append(id_externo)
                yield DocumentoCrudo(
                    url=url,
                    contenido_texto=respuesta.text,
                    content_type="text/html",
                    id_externo=id_externo,
                    metadatos={
                        "id_externo": id_externo,
                        "estacion_catalogo": puerto.get("estacion"),
                        "rio_catalogo": puerto.get("rio"),
                        "pais": puerto.get("pais") or "AR",
                        "lat": puerto.get("lat"),
                        "lon": puerto.get("lon"),
                        # `float`, no `Decimal`: los metadatos del documento
                        # se serializan a JSON y `Decimal` no es serializable.
                        # Es sólo el valor con el que se contrasta el umbral de
                        # la página; lo que se persiste sale de la página.
                        "alerta_catalogo": _float(puerto.get("alerta")),
                        "evacuacion_catalogo": _float(puerto.get("evacuacion")),
                    },
                )

        # Si NINGÚN puerto respondió, se cayó el sitio: eso sí es un error de
        # corrida y tiene que quedar como tal en `ingestion_runs`.
        if not self._ok and self._con_error:
            raise ErrorPnaWeb(
                f"ninguno de los {len(self._con_error)} puertos respondió: "
                "el sitio de Prefectura puede estar caído"
            )

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Una altura de río no es un hecho vial reportado: va a `alturas_pna`."""
        return []

    # ------------------------------------------------------------ persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        if not doc.contenido_texto:
            return []
        meta = doc.metadatos or {}
        pagina = parsear_pagina(doc.contenido_texto)

        id_externo = str(meta.get("id_externo"))
        # El nombre y el río de la página mandan sobre el catálogo: es la
        # publicación de hoy del mismo organismo. Si la página no los trae, cae
        # al catálogo, que es lo único que garantiza el NOT NULL de `estacion`.
        estacion = pagina["estacion"] or meta.get("estacion_catalogo")
        rio = pagina["rio"] or meta.get("rio_catalogo")
        pais = meta.get("pais") or "AR"
        lat, lon = meta.get("lat"), meta.get("lon")
        alerta, evacuacion = pagina["alerta"], pagina["evacuacion"]

        self._anotar_discrepancia(id_externo, alerta, meta.get("alerta_catalogo"), "alerta")
        self._anotar_discrepancia(
            id_externo, evacuacion, meta.get("evacuacion_catalogo"), "evacuación"
        )

        filas: list[tuple] = []
        for lectura in pagina["lecturas"]:
            momento = lectura["medido_en"]
            filas.append(
                (
                    id_externo, estacion, rio, pais,
                    lat, lon, lon, lat, lon, lat,
                    lectura["registro"], alerta, evacuacion,
                    # `emitido_en = medido_en` a propósito: la página no publica
                    # marca de lote y usar la lectura más nueva reescribiría
                    # `capturado_en` de las 728 filas cada 12 h. FUENTE.md, 3.
                    momento, momento,
                )
            )
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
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
            "pna_web %s (%s) -> %d lecturas (%d nuevas)",
            doc.id_externo, filas[0][1], len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    # ------------------------------------------------------------------ cierre

    def _anotar_discrepancia(
        self, id_externo: str, pagina, catalogo, cual: str
    ) -> None:
        """La página y `puertos_pna` publican el mismo umbral. Si difieren, se
        anota: son dos publicaciones del MISMO organismo y cuál está vieja no lo
        decide el scraper. Nunca se pisa el catálogo."""
        if pagina is None or catalogo is None:
            return
        if float(pagina) != float(catalogo):
            self._discrepancias.append(f"{id_externo} {cual}: web {pagina} vs catálogo {catalogo}")

    def nota(self) -> str | None:
        partes = [f"puertos ok: {len(self._ok)}"]
        if self._con_error:
            partes.append(f"con error: {','.join(self._con_error)}")
        if self._discrepancias:
            partes.append(
                f"umbrales discrepantes ({len(self._discrepancias)}): "
                + "; ".join(self._discrepancias[:5])
            )
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "pna_web: %d puerto(s) ok, %d con error, %d discrepancia(s) de umbral",
            len(self._ok), len(self._con_error), len(self._discrepancias),
        )
        for detalle in self._discrepancias:
            log.warning("pna_web umbral discrepante: %s", detalle)

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        momentos = [f[-1] for f in filas]
        print(
            f"\n[dry-run] alturas_pna fuente=pna_web puerto={doc.id_externo} "
            f"({filas[0][1]}) río={filas[0][2]} filas={len(filas)}"
        )
        print(
            f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}"
        )
        print(f"  umbrales de la página: alerta={filas[0][11]} evacuación={filas[0][12]}")
        print(f"  {'medido_en':<30} {'registro':>10}")
        for fila in filas[-3:]:
            print(f"  {fila[-1].isoformat():<30} {str(fila[10]):>10}")
        if len(filas) > 3:
            print(f"  ... {len(filas) - 3} filas más (no se escriben en dry-run)")
