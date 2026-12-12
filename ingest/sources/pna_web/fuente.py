"""Fuente `pna_web`: altura de los ríos por el sitio público de Prefectura.

MEDICIÓN, no hecho reportado: `extraer()` devuelve siempre `[]` y las filas van
a `alturas_pna` (con `fuente = 'pna_web'`) desde `persistir_extra`. En dry-run
el runner pasa `cur=None` y acá sólo se imprime.

DOS MODOS, y el default cambió el 2026-08-20:

- **índice** (default): UN GET a `index.php`, que publica el estado actual de
  los 90 puertos en ~110 kB — las dos últimas lecturas de cada uno más la
  variación, el estado y el período entre lecturas. Un `DocumentoCrudo`.
- **histórico** (`PNA_WEB_HISTORICO=1`): una página por puerto con el año
  entero, un `DocumentoCrudo` cada una, como `ana`. Es el backfill, y ya corrió
  una vez (63.464 filas). Repetirlo cada 6 h son ~27 MB para capturar 2
  lecturas nuevas por puerto, y bajar `tiempo` no lo abarata: la tabla trae el
  año completo igual.

Las cinco trampas del formato (qué ignora `tiempo` y qué no, la zona horaria
medida contra SINAME, `emitido_en = medido_en`, lo que no se deriva y los
umbrales que se contrastan sin pisarse) están en FUENTE.md.
"""

from __future__ import annotations

import logging
import os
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

URL_BASE = "https://contenidosweb.prefecturanaval.gob.ar/alturas/"
URL_INDICE = URL_BASE + "index.php"

# `tiempo` lo ignora la TABLA, que es lo que este scraper lee: medido el
# 2026-08-20, `tiempo=7` y `tiempo=365` devuelven las mismas 729 filas y pesan
# casi igual (291 kB vs 306 kB). Lo que sí respeta `tiempo` es la serie del
# GRÁFICO (14 puntos con 7, 729 con 365), que no se usa. O sea que bajar
# `tiempo` NO ahorra tráfico. Se manda 365 igual, para que la intención quede
# escrita en la URL del crudo.
PARAMS = {"page": "historico", "tiempo": "365"}

# Modo backfill: una página por puerto con el año entero. Es lo que corrió una
# vez para traer el histórico (63.464 filas). Para el día a día alcanza el
# índice, así que esto queda detrás de una variable de entorno y NO es el
# default: son 90 GETs de ~300 kB (~27 MB por corrida) para capturar 2 lecturas
# nuevas por puerto.
#
#     PNA_WEB_HISTORICO=1 uv run cli.py run --source pna_web
ENV_HISTORICO = "PNA_WEB_HISTORICO"

# Las fechas de la tabla vienen sin zona y son hora local argentina. No es una
# suposición: la lectura `2026-08-19 12:00 → 2.97 Mts` de Rosario coincide
# exactamente con la fila que la capa SINAME ya había escrito como
# `medido_en = 2026-08-19 12:00 ART`. Ver FUENTE.md, trampa 2.
TZ_PNA = ZoneInfo("America/Argentina/Buenos_Aires")

RE_FECHA = re.compile(r"(\d{4})-(\d{2})-(\d{2}).*?(\d{1,2}):(\d{2})", re.S)
RE_METROS = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*Mts", re.I)

# El índice fecha distinto que la página de un puerto: `20/AUG/26 - 1200`, con
# el mes en inglés abreviado y el año en dos dígitos. Misma zona horaria (ART).
RE_FECHA_INDICE = re.compile(r"(\d{1,2})/([A-Z]{3})/(\d{2})\s*-\s*(\d{2})(\d{2})", re.I)
MESES_INDICE = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# El `id` del puerto sólo aparece en el link a la vista histórica de la fila.
RE_ID_HISTORICO = re.compile(r"[?&]id=(\d+)")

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


# El índice trae cuatro columnas que la página de un puerto no publica
# (`registro_precedente`, `variacion`, `estado_pna`, `horas_entre_lecturas`) y
# que hasta hoy sólo llenaba la capa de SINAME. Por eso un UPSERT propio en vez
# de reusar el de arriba con NULLs.
#
# El `DO UPDATE` NO pisa esas cuatro con NULL cuando la fila ya existe por el
# otro camino: usa `COALESCE(EXCLUDED.x, alturas_pna.x)`. Sin eso, una corrida
# de backfill (que no las trae) borraría la variación y el estado que el índice
# había escrito para la misma lectura.
SQL_UPSERT_INDICE = f"""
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
    %s, %s, %s, %s, %s,
    %s, %s,
    %s, %s, {SQL_CAPTURADO_EN}
)
ON CONFLICT (fuente, id_externo, medido_en) DO UPDATE SET
    registro            = EXCLUDED.registro,
    registro_precedente = COALESCE(EXCLUDED.registro_precedente, alturas_pna.registro_precedente),
    variacion           = COALESCE(EXCLUDED.variacion, alturas_pna.variacion),
    alerta              = EXCLUDED.alerta,
    evacuacion          = EXCLUDED.evacuacion,
    estado_pna          = COALESCE(EXCLUDED.estado_pna, alturas_pna.estado_pna),
    horas_entre_lecturas = COALESCE(EXCLUDED.horas_entre_lecturas, alturas_pna.horas_entre_lecturas),
    emitido_en          = EXCLUDED.emitido_en,
    capturado_en        = EXCLUDED.capturado_en
    -- Mismo motivo que el UPSERT de arriba: sin este WHERE, cada corrida le
    -- reescribe `capturado_en` a lecturas que no cambiaron y se pierde cuándo
    -- las vimos por primera vez.
    WHERE alturas_pna.registro   IS DISTINCT FROM EXCLUDED.registro
       OR alturas_pna.alerta     IS DISTINCT FROM EXCLUDED.alerta
       OR alturas_pna.evacuacion IS DISTINCT FROM EXCLUDED.evacuacion
       OR alturas_pna.variacion  IS DISTINCT FROM COALESCE(EXCLUDED.variacion, alturas_pna.variacion)
       OR alturas_pna.estado_pna IS DISTINCT FROM COALESCE(EXCLUDED.estado_pna, alturas_pna.estado_pna)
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


def _momento_indice(texto: str | None) -> datetime | None:
    """'20/AUG/26 - 1200' (hora argentina) -> datetime con tz."""
    m = RE_FECHA_INDICE.search(texto or "")
    if not m:
        return None
    dia, mes_txt, anio, hora, minuto = m.groups()
    mes = MESES_INDICE.get(mes_txt.lower())
    if mes is None:
        return None
    try:
        return datetime(2000 + int(anio), mes, int(dia), int(hora), int(minuto), tzinfo=TZ_PNA)
    except ValueError:
        return None


def _decimal(texto: str | None) -> Decimal | None:
    """Celda numérica del índice ('-0.44', '10.50', '-') -> Decimal o None.

    El índice usa `-` para "no informado". Eso NO es cero: un puerto sin umbral
    de evacuación publicado y uno con evacuación en 0 m son cosas distintas.
    """
    if texto is None:
        return None
    limpio = texto.strip().replace(",", ".")
    if limpio in {"", "-", "--", "s/d", "S/D"}:
        return None
    try:
        return Decimal(limpio)
    except InvalidOperation:
        return None


def parsear_indice(html: str) -> list[dict]:
    """`index.php` -> una entrada por puerto con sus DOS últimas lecturas.

    El índice publica el estado actual de los 90 puertos en un solo GET de
    ~110 kB. Trae más columnas que la página de un puerto: además del registro
    y los umbrales, la variación, el estado (BAJA/CRECE/ESTABLE) y el período
    en horas entre las dos lecturas — que en `alturas_pna` son columnas reales
    (`variacion`, `estado_pna`, `horas_entre_lecturas`) y que hasta hoy sólo
    llenaba la capa de SINAME.

    Las celdas se leen por `data-label`, no por posición: el orden de columnas
    de una tabla HTML no es un contrato. El `id_externo` sale del link a la
    vista histórica, que es el único lugar de la fila donde aparece.
    """
    arbol = HTMLParser(html)
    entradas: list[dict] = []

    for fila in arbol.css("tbody tr"):
        celdas: dict[str, str] = {}
        for celda in fila.css("th, td"):
            etiqueta = (celda.attributes.get("data-label") or "").strip().rstrip(":").lower()
            if etiqueta:
                celdas[etiqueta] = (celda.text() or "").strip()

        enlace = fila.css_first("a[href*='id=']")
        m = RE_ID_HISTORICO.search(enlace.attributes.get("href", "")) if enlace else None
        if not m:
            # Sin `id` no hay con qué unir la fila al catálogo ni a la serie ya
            # cargada. Se saltea en vez de inventarle una identidad.
            continue

        estacion = celdas.get("puerto")
        if not estacion:
            continue

        entradas.append(
            {
                "id_externo": m.group(1),
                "estacion": estacion,
                "rio": celdas.get("río") or celdas.get("rio"),
                "registro": _decimal(celdas.get("ultimo registro")),
                "variacion": _decimal(celdas.get("variacion")),
                "horas": _decimal(celdas.get("periodo")),
                "medido_en": _momento_indice(celdas.get("fecha hora")),
                "estado": (celdas.get("estado") or "").strip() or None,
                "registro_anterior": _decimal(celdas.get("registro anterior")),
                "medido_en_anterior": _momento_indice(celdas.get("fecha anterior")),
                "alerta": _decimal(celdas.get("alerta")),
                "evacuacion": _decimal(celdas.get("evacuación") or celdas.get("evacuacion")),
            }
        )

    return entradas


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

    requiere_mediciones = True
    clave = "pna_web"
    itera_corredores = False

    def __init__(self, historico: bool | None = None) -> None:
        self._ok: list[str] = []
        self._con_error: list[str] = []
        self._discrepancias: list[str] = []
        # El runner instancia las fuentes sin argumentos (`clase()`), así que el
        # modo entra por entorno. El default es el índice: el backfill ya corrió
        # y repetirlo cada 6 h son 27 MB para 2 lecturas por puerto.
        self._historico = (
            historico if historico is not None else os.environ.get(ENV_HISTORICO) == "1"
        )
        # Catálogo cacheado: en modo índice se pide una vez para resolver
        # geometría y umbrales de contraste de los 90 puertos.
        self._catalogo: dict[str, dict] | None = None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if self._historico:
            yield from self._descargar_historico()
        else:
            yield from self._descargar_indice()

    def _descargar_indice(self) -> Iterable[DocumentoCrudo]:
        """Un GET: el estado actual de los 90 puertos.

        Es el camino normal. Trae las DOS últimas lecturas de cada puerto (la
        actual y la anterior), y el sitio publica a las 00 y a las 12 — con la
        cadencia de la fuente eso no deja huecos. Si el scheduler se cae más de
        un día sí los deja, y ahí el backfill (`PNA_WEB_HISTORICO=1`) los
        recupera: el año entero sigue estando en la página de cada puerto.
        """
        with cliente(self.clave, follow_redirects=True) as http:
            respuesta = http.get(URL_INDICE)
            respuesta.raise_for_status()

        entradas = parsear_indice(respuesta.text)
        if not entradas:
            # Un índice que parsea a cero es drift de formato, no "no hay
            # novedades": son 90 puertos que siempre están.
            raise ErrorPnaWeb(
                "el índice de Prefectura no devolvió ningún puerto: "
                "cambió el formato de la tabla"
            )

        self._ok = [e["id_externo"] for e in entradas]
        yield DocumentoCrudo(
            url=URL_INDICE,
            contenido_texto=respuesta.text,
            content_type="text/html",
            id_externo="indice",
            metadatos={"modo": "indice", "puertos": len(entradas)},
        )

    def _descargar_historico(self) -> Iterable[DocumentoCrudo]:
        puertos = puertos_del_catalogo()
        if not puertos:
            raise ErrorPnaWeb(
                "`puertos_pna` está vacía: cargá el catálogo con "
                "`cli.py catalogos cargar --catalogo pna_puertos` (migración 098)"
            )

        self.balance_descarga = BalanceDescarga(previstos=len(puertos))
        with cliente(self.clave, follow_redirects=True) as http:
            for puerto in puertos:
                id_externo = str(puerto["id_externo"])
                params = {**PARAMS, "id": id_externo}
                url = f"{URL_BASE}?page=historico&tiempo=365&id={id_externo}"
                try:
                    respuesta = http.get(URL_BASE, params=params)
                    respuesta.raise_for_status()
                except Exception as exc:
                    self.balance_descarga.fallo(exc)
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

    def _puerto_del_catalogo(self, id_externo: str) -> dict:
        if self._catalogo is None:
            self._catalogo = {str(p["id_externo"]): p for p in puertos_del_catalogo()}
        return self._catalogo.get(id_externo, {})

    def filas_indice(self, doc: DocumentoCrudo) -> list[tuple]:
        """El índice -> hasta DOS filas de `alturas_pna` por puerto.

        La lectura anterior se escribe con `registro` solo: el índice publica la
        variación y el estado de la ACTUAL, no de la anterior, y colgarle los de
        su sucesora sería atribuirle un dato que nadie informó. Si el backfill
        ya la había escrito, el `COALESCE` del UPSERT no la toca.
        """
        filas: list[tuple] = []
        for e in parsear_indice(doc.contenido_texto or ""):
            id_externo = e["id_externo"]
            puerto = self._puerto_del_catalogo(id_externo)
            # Igual que en el modo histórico: lo que publica la página manda
            # sobre el catálogo, y el catálogo cubre lo que la página no trae.
            estacion = e["estacion"] or puerto.get("estacion")
            rio = e["rio"] or puerto.get("rio")
            pais = puerto.get("pais") or "AR"
            lat, lon = puerto.get("lat"), puerto.get("lon")
            alerta, evacuacion = e["alerta"], e["evacuacion"]

            self._anotar_discrepancia(id_externo, alerta, _float(puerto.get("alerta")), "alerta")
            self._anotar_discrepancia(
                id_externo, evacuacion, _float(puerto.get("evacuacion")), "evacuación"
            )

            if e["registro"] is not None and e["medido_en"] is not None:
                momento = e["medido_en"]
                filas.append(
                    (
                        id_externo, estacion, rio, pais,
                        lat, lon, lon, lat, lon, lat,
                        e["registro"], e["registro_anterior"], e["variacion"],
                        alerta, evacuacion,
                        e["estado"], e["horas"],
                        momento, momento,
                    )
                )

            if e["registro_anterior"] is not None and e["medido_en_anterior"] is not None:
                previo = e["medido_en_anterior"]
                filas.append(
                    (
                        id_externo, estacion, rio, pais,
                        lat, lon, lon, lat, lon, lat,
                        e["registro_anterior"], None, None,
                        alerta, evacuacion,
                        None, None,
                        previo, previo,
                    )
                )

        return filas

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
        es_indice = (doc.metadatos or {}).get("modo") == "indice"
        filas = self.filas_indice(doc) if es_indice else self.filas(doc)
        sql = SQL_UPSERT_INDICE if es_indice else SQL_UPSERT
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(doc, filas, es_indice)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        for fila in filas:
            cur.execute(sql, fila)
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
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple], es_indice: bool = False) -> None:
        if es_indice:
            puertos = {f[0] for f in filas}
            momentos = sorted(f[-1] for f in filas)
            print(
                f"\n[dry-run] alturas_pna fuente=pna_web modo=indice "
                f"puertos={len(puertos)} filas={len(filas)}"
            )
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
            print(f"  {'puerto':<24} {'registro':>9} {'var':>7} {'estado':>9} {'alerta':>8} {'evac':>8}")
            for fila in filas[:5]:
                print(
                    f"  {str(fila[1])[:24]:<24} {str(fila[10]):>9} {str(fila[12]):>7} "
                    f"{str(fila[15]):>9} {str(fila[13]):>8} {str(fila[14]):>8}"
                )
            if len(filas) > 5:
                print(f"  ... {len(filas) - 5} filas más (no se escriben en dry-run)")
            return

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
