"""Fuente `focos_viirs`: focos de calor satelitales cerca de la red vial.

Un foco NO es un hecho reportado por nadie: es un pixel de 375 m que un
radiometro vio caliente. Igual que `tiepre`, `clima` o `ina`, esta fuente
devuelve siempre `[]` en `extraer()` y escribe sus filas desde
`persistir_extra()`, en su propia tabla (`focos_calor`).

**Un foco no emite evento hasta que la visibilidad observada lo confirme.** Esa
regla es de este proyecto y esta fuente existe para que sea evaluable: hasta la
migracion 042 no habia visibilidad observada con la que confirmar nada.

Ver `FUENTE.md` y `db/migrations/050_snmf_incendios_y_focos.sql`.

---------------------------------------------------------------------------
Tres cosas que parecen detalles y no lo son
---------------------------------------------------------------------------
1. **El filtro por cercania a `red_vial` se aplica ANTES de armar el crudo.**
   No es prolijidad: es el presupuesto de disco. De los 804 focos que caen en
   el bbox de Argentina en 24 h, 139 tienen una traza a <=20 km. Guardar los
   804 para filtrarlos despues seria pagar seis veces el disco por datos que
   ninguna consulta va a mirar.

2. **`hours_old` y `esritimeutc` NO se piden.** Son campos DERIVADOS que el
   servicio recalcula en cada request. Si entraran al crudo, el
   `contenido_hash` cambiaria en cada corrida aunque el dato fuera identico, y
   `raw_documents` se llenaria de copias. El eje temporal real es `acq_time`,
   que es absoluto.

3. **La ventana se pide con un timestamp absoluto, no con `hours_old <= N`.**
   Verificado contra el servicio: `acq_time > timestamp '...'` funciona. Con
   `hours_old` la consulta no seria reproducible y no se podria recuperar un
   hueco del scheduler.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.db import obtener_conexion
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.snmf.config import cargar_config

log = logging.getLogger(__name__)

# Capa publica de NASA FIRMS republicada por Esri. Sin credencial: es la via
# que evita depender de la MAP_KEY de FIRMS.
URL_CAPA = (
    "https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/"
    "Satellite_VIIRS_Thermal_Hotspots_and_Fire_Activity/FeatureServer/0"
)

# Valor de `focos_calor.fuente`: que SERIE es, no que fuente de `sources` la
# escribio (mismo criterio que `weather_samples.fuente = 'smn-tiepre'`).
FUENTE_SERIE = "viirs-firms"

# Lo que se pide y nada mas. Ver punto 2 del docstring.
CAMPOS = (
    "latitude,longitude,acq_time,satellite,confidence,frp,"
    "bright_ti4,bright_ti5,daynight,version"
)

PAGINA = 2000
TIMEOUT_S = 90.0


class ErrorFocos(RuntimeError):
    """El servicio de focos contesto algo que no se puede usar."""


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("focos_viirs: acq_time ilegible %r", valor)
        return None


def descargar_focos(
    desde: datetime,
    cfg: dict,
    *,
    cliente_http: httpx.Client | None = None,
) -> list[dict]:
    """Focos del bbox con `acq_time > desde`. Devuelve los atributos crudos.

    Ordenados por `(medido_en, lat, lon, satelite)` para que el mismo conjunto
    produzca siempre el mismo JSON y, por lo tanto, el mismo `contenido_hash`.
    """
    bbox = cfg["bbox"]
    geometria = f"{bbox['lon_min']},{bbox['lat_min']},{bbox['lon_max']},{bbox['lat_max']}"
    where = f"acq_time > timestamp '{desde.strftime('%Y-%m-%d %H:%M:%S')}'"

    propio = cliente_http is None
    http = cliente_http or httpx.Client(timeout=TIMEOUT_S)
    crudos: list[dict] = []
    try:
        for pagina in range(int(cfg["max_paginas"])):
            parametros = {
                "where": where,
                "geometry": geometria,
                "geometryType": "esriGeometryEnvelope",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": CAMPOS,
                "returnGeometry": "false",
                "f": "json",
                "resultOffset": pagina * PAGINA,
                "resultRecordCount": PAGINA,
            }
            try:
                respuesta = http.get(f"{URL_CAPA}/query", params=parametros)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise ErrorFocos(f"No se pudo contactar el servicio de focos: {exc}") from None
            if respuesta.status_code >= 400:
                raise ErrorFocos(f"HTTP {respuesta.status_code} en el servicio de focos")
            datos = respuesta.json()
            # ArcGIS contesta HTTP 200 con un objeto `error`: hay que mirar el
            # cuerpo (misma trampa documentada en sources/siname/cliente.py).
            if isinstance(datos.get("error"), dict):
                raise ErrorFocos(f"El servicio respondio error: {datos['error']}")
            crudos.extend(datos.get("features") or [])
            if not datos.get("exceededTransferLimit"):
                break
        else:
            log.warning(
                "focos_viirs: se corto en %s paginas (max_paginas); puede faltar dato",
                cfg["max_paginas"],
            )
    finally:
        if propio:
            http.close()

    focos = [a for f in crudos if (a := f.get("attributes"))]
    focos.sort(
        key=lambda a: (
            a.get("acq_time") or 0,
            a.get("latitude") or 0.0,
            a.get("longitude") or 0.0,
            a.get("satellite") or "",
        )
    )
    return focos


# --------------------------------------------------------------------------
# Cercania a la red vial
# --------------------------------------------------------------------------

# `WITH ORDINALITY` da el indice de cada punto para poder volver a emparejarlo
# con su foco. El `LATERAL` con `LIMIT 1` devuelve el tramo mas cercano DENTRO
# del radio: si no hay ninguno, el foco no aparece en el resultado y por lo
# tanto no se guarda.
SQL_CERCANIA = """
SELECT p.idx,
       t.id            AS tramo_id,
       ST_Distance(ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography,
                   t.geom) AS distancia_m
  FROM unnest(%s::float8[], %s::float8[]) WITH ORDINALITY AS p(lon, lat, idx)
  CROSS JOIN LATERAL (
       SELECT r.id, r.geom
         FROM red_vial r
        WHERE ST_DWithin(ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography,
                         r.geom, %s)
        ORDER BY ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography <-> r.geom
        LIMIT 1
  ) t
"""


def cercanos_a_red_vial(cur, focos: list[dict], radio_m: float) -> list[dict]:
    """Devuelve los focos con un tramo a `radio_m` o menos, ya anotados.

    Cada foco devuelto lleva `tramo_id` y `distancia_tramo_m` agregados. Los
    que no tienen ninguna traza cerca se descartan aca y no llegan al crudo.
    """
    if not focos:
        return []
    lons = [f.get("longitude") for f in focos]
    lats = [f.get("latitude") for f in focos]
    cur.execute(SQL_CERCANIA, (lons, lats, float(radio_m)))
    cerca: list[dict] = []
    for fila in cur.fetchall():
        foco = dict(focos[fila["idx"] - 1])
        foco["tramo_id"] = fila["tramo_id"]
        foco["distancia_tramo_m"] = round(float(fila["distancia_m"]), 1)
        cerca.append(foco)
    return cerca


# --------------------------------------------------------------------------

SQL_UPSERT = f"""
INSERT INTO focos_calor (
    fuente, satelite, medido_en, lat, lon, geom,
    confianza, frp_mw, brillo_ti4_k, brillo_ti5_k, dia_noche, version,
    tramo_id, distancia_tramo_m, capturado_en
) VALUES (
    %s, %s, %s, %s::float8, %s::float8,
    ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326)::geography,
    %s, %s::float8, %s::float8, %s::float8, %s, %s,
    %s, %s::float8, {SQL_CAPTURADO_EN}
)
ON CONFLICT (fuente, satelite, medido_en, lat_r, lon_r) DO UPDATE SET
    confianza         = EXCLUDED.confianza,
    frp_mw            = EXCLUDED.frp_mw,
    brillo_ti4_k      = EXCLUDED.brillo_ti4_k,
    brillo_ti5_k      = EXCLUDED.brillo_ti5_k,
    dia_noche         = EXCLUDED.dia_noche,
    version           = EXCLUDED.version,
    tramo_id          = EXCLUDED.tramo_id,
    distancia_tramo_m = EXCLUDED.distancia_tramo_m,
    capturado_en      = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""

SQL_ULTIMO = "SELECT max(medido_en) AS ultimo FROM focos_calor WHERE fuente = %s"


class FuenteFocosViirs(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, solo `focos_calor`."""

    clave = "focos_viirs"
    # El bbox es nacional y el filtro real es la distancia a `red_vial`, que ya
    # es la red entera: iterar corredores solo repetiria la misma descarga.
    itera_corredores = False

    def __init__(self, config: dict | None = None) -> None:
        self.config = (config or cargar_config())["focos"]
        self._bajados = 0
        self._retenidos = 0

    # ---------------------------------------------------------------- descarga

    def ventana(self, cur) -> datetime:
        """Desde cuando pedir focos.

        - Tabla vacia: `ventana_inicial_horas` hacia atras.
        - Con datos: desde el ultimo `medido_en` menos `solape_horas`, para no
          perder los focos que llegan tarde al mismo granulo (el `>` del
          servicio es estricto y muchos focos comparten instante).
        - Nunca mas atras que `ventana_maxima_horas`: el servicio publica una
          ventana movil de ~7 dias y pedir mas no devuelve nada.
        """
        ahora = datetime.now(timezone.utc)
        cur.execute(SQL_ULTIMO, (FUENTE_SERIE,))
        fila = cur.fetchone()
        ultimo = fila["ultimo"] if fila else None
        tope = ahora - timedelta(hours=float(self.config["ventana_maxima_horas"]))
        if ultimo is None:
            return ahora - timedelta(hours=float(self.config["ventana_inicial_horas"]))
        desde = ultimo - timedelta(hours=float(self.config["solape_horas"]))
        return max(desde, tope)

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("focos_viirs: el bbox es nacional, se ignora --corredor %s", corredor)

        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                desde = self.ventana(cur)
                crudos = descargar_focos(desde, self.config)
                cerca = cercanos_a_red_vial(cur, crudos, self.config["radio_red_vial_m"])
        finally:
            # Solo se leyo: nada que commitear.
            con.rollback()
            con.close()

        self._bajados = len(crudos)
        self._retenidos = len(cerca)
        log.info(
            "focos_viirs: %d focos en el bbox desde %s, %d a <=%s m de red_vial",
            len(crudos), desde.isoformat(), len(cerca), self.config["radio_red_vial_m"],
        )

        # OJO: ni `desde` ni la hora de la corrida entran al contenido. Si
        # entraran, el hash cambiaria en cada corrida aunque el conjunto de
        # focos fuera identico, y `raw_documents` se llenaria de copias. Van a
        # `metadatos`, que no se hashea.
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query",
            contenido_texto=json.dumps(cerca, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={
                "desde": desde.isoformat(),
                "radio_red_vial_m": self.config["radio_red_vial_m"],
                "focos_en_bbox": len(crudos),
                "focos_retenidos": len(cerca),
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Nunca devuelve observaciones. Ver el docstring del modulo.

        Un pixel caliente a 12 km de la RN9 no es "un corte en la RN9": es una
        medicion. Que se convierta en senal cuando la visibilidad observada lo
        acompañe es una decision del motor de probabilidad, y ahi es donde tiene
        que estar.
        """
        return []

    # ----------------------------------------------------------- persistencia

    @staticmethod
    def filas(doc: DocumentoCrudo) -> list[tuple]:
        focos = json.loads(doc.contenido_texto or "[]")
        filas: list[tuple] = []
        vistas: set[tuple] = set()
        for foco in focos:
            medido_en = _epoch_ms_a_utc(foco.get("acq_time"))
            lat, lon = foco.get("latitude"), foco.get("longitude")
            if medido_en is None or lat is None or lon is None:
                log.warning("focos_viirs: foco sin hora o sin posicion, se saltea: %r", foco)
                continue
            # Dos INSERT con la misma clave en la MISMA transaccion rompen el
            # ON CONFLICT ("cannot affect row a second time"). Se queda el
            # primero (mismo cuidado que en `tiepre`).
            clave = (foco.get("satellite"), medido_en, round(float(lat), 4), round(float(lon), 4))
            if clave in vistas:
                continue
            vistas.add(clave)
            filas.append((
                FUENTE_SERIE, foco.get("satellite"), medido_en,
                lat, lon, lon, lat,
                foco.get("confidence"), foco.get("frp"),
                foco.get("bright_ti4"), foco.get("bright_ti5"),
                foco.get("daynight"), foco.get("version"),
                foco.get("tramo_id"), foco.get("distancia_tramo_m"),
            ))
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
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info("focos_viirs: %d focos, %d filas nuevas", len(filas), insertadas)
        return {"encontrados": len(filas), "nuevos": insertadas}

    def nota(self) -> str | None:
        if not self._bajados:
            return None
        descartados = self._bajados - self._retenidos
        return (
            f"{self._bajados} focos en el bbox, {self._retenidos} retenidos a "
            f"<={self.config['radio_red_vial_m']} m de red_vial "
            f"({descartados} descartados por lejania)"
        )

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        print(
            f"\n[dry-run] focos_calor desde={meta.get('desde')} "
            f"en_bbox={meta.get('focos_en_bbox')} retenidos={len(filas)} "
            f"radio_m={meta.get('radio_red_vial_m')}"
        )
        cabecera = ("medido_en", "lat", "lon", "sat", "confianza", "frp_mw", "dist_m", "tramo")
        print("  " + " ".join(str(c).ljust(21) for c in cabecera))
        # Primero los mas cercanos a la ruta: son los que importan.
        for fila in sorted(filas, key=lambda f: f[14] if f[14] is not None else float("inf"))[:10]:
            columnas = (fila[2].isoformat(), fila[3], fila[4], fila[1],
                        fila[7], fila[8], fila[14], fila[13])
            print("  " + " ".join(str(c)[:21].ljust(21) for c in columnas))
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} focos mas (no se escriben en dry-run)")


__all__ = [
    "FUENTE_SERIE",
    "URL_CAPA",
    "ErrorFocos",
    "FuenteFocosViirs",
    "cercanos_a_red_vial",
    "descargar_focos",
]
