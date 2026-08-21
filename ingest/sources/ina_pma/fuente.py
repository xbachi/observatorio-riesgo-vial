"""PMA del INA: lluvia promediada sobre una SUBCUENCA, no medida en un punto.

    GET https://alerta.ina.gob.ar/geoserver/public2/ows
        ?service=WFS&version=1.0.0&request=GetFeature
        &typeName=public2:timeseries_areal
        &propertyName=<todo menos geom>
        &outputFormat=application/json

QUÉ ES Y QUÉ NO ES
==================
Es MEDICIÓN, como `weather_samples` y `niveles_rio`: `extraer()` devuelve `[]`,
no produce `observations` ni `events`, y **no enciende ninguna señal del motor**.

No es una versión peor de la lluvia puntual: es otra cantidad. Un pluviómetro
dice cuánto llovió SOBRE el pluviómetro; la lámina areal dice cuánta agua entró
a la cuenca, que es lo que después baja por el río y llega a la ruta. Es el
forzante de la crecida, no el del agua sobre la calzada.

LA LLUVIA NO ES ARGENTINA; EL POLÍGONO SÍ
=========================================
La vista publica hoy UNA sola variable (`precip_diaria_met`, rotulada
"precipitación diaria 12Z") y su `fuentes_nombre` es **`cpc`**: el análisis
global de precipitación de la NOAA, que el INA reagrega sobre SUS polígonos de
subcuenca. Lo que no se puede replicar desde afuera es la división en cuencas
operativas de la autoridad nacional, no la lluvia. Decir que esto es "dato local
que los satélites globales no tienen" sería falso: la lluvia sale de un producto
global.

Y llega con ~2 días de atraso (medido 2026-08-21: el último día disponible era
el 2026-08-19). Un dato de anteayer no anticipa nada a 6-72 h. El rol es
CONDICIÓN ANTECEDENTE — cuánta agua venía entrando a la cuenca antes del hecho.

POR QUÉ NO ENCIENDE UNA SEÑAL
=============================
Haría falta un umbral de lámina areal por cuenca y no lo publica nadie: habría
que inventarlo. Es la misma razón por la que el caudal observado del INA entra
como serie y no como señal (ver `sources/ina/FUENTE.md`). Se guarda para
calibrar contra `impactos` el día que haya corpus.

LA GEOMETRÍA NO VIENE POR ACÁ
=============================
La vista trae los 274 polígonos embebidos, pero pedida con geometría **no
termina** (>300 s, medido 2026-08-21) y **no acepta `startIndex`** (HTTP 400),
así que tampoco se puede paginar. Por eso se piden los campos SIN `geom` y el
catálogo se carga aparte con `cli.py subcuencas cargar`, desde
`public2:areas_pluvio` (mismos 274 polígonos, 3,2 s). El pegamento es
`areas_pluvio.sitecode` = `timeseries_areal.area_id`, 274 de 274.

LA HORA QUE NO CIERRA, DICHA EN VOZ ALTA
========================================
La capa rotula la variable "precipitación diaria **12Z**" pero estampa las
claves de `valor` a las **21:00**, y las dos cosas no cierran: 12Z serían las
09:00 ART. Se interpretan como hora ART, que es la convención VERIFICADA de este
mismo GeoServer para los dicts `valor` (ver `sources/ina/pluviometros.py`, donde
se comprobó contra la API `a5`), pero la ventana exacta de acumulación quedó
**sin resolver**. Para condición antecedente alcanza; para cualquier cosa que
dependa de la hora, no. No se inventó una corrección: se dejó escrito el
desacuerdo.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from core.geoservicios import serializar_estable, wfs_getfeature
from core.http import cliente
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

URL_WFS = "https://alerta.ina.gob.ar/geoserver/public2/ows"
CAPA_SERIE = "public2:timeseries_areal"

# Todo menos `geom`. Ver el docstring: con geometría la vista no termina.
CAMPOS = (
    "series_id,area_id,nombre,area_km2,var_id,var_nombre,var_abrev,"
    "unit_nombre,proc_nombre,fuentes_id,fuentes_nombre,timestart,timeend,"
    "n_obs,suma,minimo,maximo,media,valor"
)

# Zona de las claves de `valor`. Ver el docstring.
TZ_INA = ZoneInfo("America/Argentina/Buenos_Aires")

ACUMULACION = timedelta(hours=24)

# Tope de plausibilidad de una lámina areal DIARIA. El récord puntual argentino
# ronda los 400 mm/24 h, pero acá el número está promediado sobre miles de km²:
# que TODA una subcuenca reciba 400 mm en un día es un orden de magnitud más
# raro que un pluviómetro que los recibe. Se deja igual en 400 porque el objetivo
# es atajar el centinela y el error de unidad, no discutir el extremo.
MM_MAX = 400.0


@dataclass
class Lamina:
    sitecode: int
    nombre: str | None
    area_km2: float | None
    fuente: str
    variable: str
    medido_en: datetime   # cierre del día de acumulación
    emitido_en: datetime | None
    mm: float


@dataclass
class Parseo:
    laminas: list[Lamina] = field(default_factory=list)
    subcuencas: int = 0
    descartes: Counter = field(default_factory=Counter)


def _momento_local(texto) -> datetime | None:
    """`"2026-08-14 21:00:00"` (ART, sin zona) -> datetime con tz ART."""
    if not texto:
        return None
    try:
        naive = datetime.fromisoformat(str(texto).strip().replace("T", " ")[:19])
    except ValueError:
        return None
    if naive.tzinfo is not None:
        return naive
    return naive.replace(tzinfo=TZ_INA)


def _momento_utc(texto) -> datetime | None:
    """`timeend` viene ISO con `Z`. Sólo se usa para `emitido_en`."""
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None


def _numero(valor) -> float | None:
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _valores(crudo) -> dict:
    """`properties.valor` viene como TEXTO con un JSON adentro (o ya como dict)."""
    if crudo is None:
        return {}
    if isinstance(crudo, dict):
        return crudo
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def parsear(geojson: dict) -> Parseo:
    """GeoJSON de `timeseries_areal` -> láminas listas para `pma_subcuenca`.

    Se descartan (y se cuentan) las features sin `area_id`, sin `valor`, y las
    láminas negativas o fuera de banda. Un negativo no es "menos lluvia": es un
    centinela o un producto roto.
    """
    salida = Parseo()
    features = list((geojson or {}).get("features") or [])
    salida.subcuencas = len(features)
    for f in features:
        p = f.get("properties") or {}
        if p.get("area_id") is None:
            salida.descartes["sin_area_id"] += 1
            continue
        valores = _valores(p.get("valor"))
        if not valores:
            salida.descartes["sin_valor"] += 1
            continue
        fuente = (p.get("fuentes_nombre") or "").strip() or "desconocida"
        variable = (p.get("var_abrev") or "").strip() or "desconocida"
        emitido_en = _momento_utc(p.get("timeend"))
        for clave, crudo in valores.items():
            inicio = _momento_local(clave)
            mm = _numero(crudo)
            if inicio is None or mm is None:
                salida.descartes["lectura_invalida"] += 1
                continue
            if mm < 0:
                salida.descartes["negativas"] += 1
                continue
            if mm > MM_MAX:
                salida.descartes["fuera_de_banda"] += 1
                log.warning("ina_pma: %s mm en %s (%s) supera %s mm, descartada",
                            mm, p.get("nombre"), clave, MM_MAX)
                continue
            salida.laminas.append(Lamina(
                sitecode=int(p["area_id"]),
                nombre=(p.get("nombre") or "").strip() or None,
                area_km2=_numero(p.get("area_km2")),
                fuente=fuente,
                variable=variable,
                medido_en=(inicio + ACUMULACION).astimezone(timezone.utc),
                emitido_en=emitido_en,
                mm=round(mm, 2),
            ))
    salida.laminas.sort(key=lambda l: (l.sitecode, l.medido_en))
    return salida


# --------------------------------------------------------------- persistencia

# `capturado_en = SQL_CAPTURADO_EN` y no `now()`: en un reproceso el runner fija
# el GUC con `raw_documents.capturado_en`, y releer un crudo no cambia cuándo lo
# leímos (ver `FuenteBase.persistir_extra`).
#
# El FK a `subcuencas_pma` es a propósito: una lámina sobre una subcuenca cuyo
# polígono no tenemos no se puede llevar a ningún tramo, así que sería un número
# sin lugar. `_sitecodes_conocidos` filtra antes de intentar y lo cuenta.
SQL_UPSERT = f"""
INSERT INTO pma_subcuenca (
    sitecode, fuente, variable, lamina_mm, medido_en, emitido_en, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, sitecode, variable, medido_en) DO UPDATE SET
    lamina_mm    = EXCLUDED.lamina_mm,
    emitido_en   = EXCLUDED.emitido_en,
    capturado_en = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


def _sitecodes_conocidos(cur) -> set[int]:
    cur.execute("SELECT sitecode FROM subcuencas_pma")
    return {int(f["sitecode"]) for f in cur.fetchall()}


def escribir(cur, laminas: list[Lamina]) -> tuple[int, int, int]:
    """Upsert idempotente. Devuelve `(escritas, nuevas, sin_poligono)`."""
    conocidos = _sitecodes_conocidos(cur)
    escritas = nuevas = sin_poligono = 0
    vistas: set[tuple] = set()
    for l in laminas:
        if l.sitecode not in conocidos:
            sin_poligono += 1
            continue
        clave = (l.fuente, l.sitecode, l.variable, l.medido_en)
        if clave in vistas:
            # Dos INSERT con la misma clave en la MISMA transacción rompen el
            # ON CONFLICT ("cannot affect row a second time").
            log.warning("ina_pma: clave repetida %s, se saltea", clave)
            continue
        vistas.add(clave)
        cur.execute(SQL_UPSERT, (l.sitecode, l.fuente, l.variable, l.mm,
                                 l.medido_en, l.emitido_en))
        escritas += 1
        if cur.fetchone()["insertada"]:
            nuevas += 1
    return escritas, nuevas, sin_poligono


# ---------------------------------------------------------------- crudo estable


def contenido_snapshot(geojson: dict) -> str:
    """El documento crudo, sin lo volátil de GeoServer y con orden estable.

    `serializar_estable` porque GeoServer no garantiza el orden de las filas y
    sin orden estable dos descargas iguales dan hashes distintos (el caso
    `rutas_ra` de CLAUDE.md). Se tira la cabecera (`timeStamp`, `numberMatched`,
    `totalFeatures`, `crs`) y el `id` de cada feature, que cambian en cada
    pedido aunque el dato sea el mismo.
    """
    # Se tira `geometry` (no la pedimos) y el `id` de cada feature, que es un
    # fid inventado por respuesta porque la vista no tiene clave primaria.
    limpias = [
        {"type": "Feature", "properties": f.get("properties") or {}}
        for f in (geojson.get("features") or [])
    ]
    return serializar_estable(
        {"type": "FeatureCollection", "features": limpias},
        # La clave REAL de la capa es `(area_id, series_id)`: `area_id` sola no
        # alcanzaria el dia que una subcuenca publique dos variables.
        clave=lambda f: (str((f.get("properties") or {}).get("area_id") or ""),
                         str((f.get("properties") or {}).get("series_id") or "")),
    )


# --------------------------------------------------------------------- fuente


class FuenteInaPma(FuenteBase):
    """Un documento por corrida; sólo `pma_subcuenca`."""

    clave = "ina_pma"
    itera_corredores = False  # las cuencas no son c1/c2/c3

    def __init__(self) -> None:
        self.subcuencas = 0
        self.laminas = 0
        self.nuevas = 0
        self.sin_poligono = 0
        self.descartes: Counter = Counter()

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("ina_pma: la capa es nacional, se ignora --corredor %s", corredor)
        with cliente("ina_pma") as cli:
            # 1.0.0 y no 2.0.0: este GeoServer rechaza `startIndex` con HTTP 400
            # y el dialecto 2.0.0 lo manda siempre. Ver sources/ina_pma/carga.py.
            geojson = wfs_getfeature(cli, URL_WFS, CAPA_SERIE, version="1.0.0",
                                     pagina=5000, propertyName=CAMPOS)
        yield DocumentoCrudo(
            url=f"{URL_WFS}?typeName={CAPA_SERIE}",
            contenido_texto=contenido_snapshot(geojson),
            content_type="application/json",
            id_externo=f"ina-pma-{datetime.now(timezone.utc).date().isoformat()}",
            metadatos={
                "capa": CAPA_SERIE,
                "features": len(geojson.get("features") or []),
            },
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Una lámina areal no es un hecho vial reportado: va a `pma_subcuenca`."""
        return []

    def _leer(self, doc: DocumentoCrudo) -> Parseo:
        if not doc.contenido_texto:
            return Parseo()
        try:
            return parsear(json.loads(doc.contenido_texto))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"la capa de PMA no vino como GeoJSON: {exc}") from exc

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        parseo = self._leer(doc)
        self.subcuencas = parseo.subcuencas
        self.descartes.update(parseo.descartes)
        if not parseo.laminas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run
            self._imprimir_dry_run(parseo)
            return {"encontrados": len(parseo.laminas), "nuevos": 0}

        escritas, nuevas, sin_poligono = escribir(cur, parseo.laminas)
        self.laminas, self.nuevas, self.sin_poligono = escritas, nuevas, sin_poligono
        log.info("ina_pma -> %d láminas de %d subcuencas (%d nuevas, %d sin polígono)",
                 escritas, parseo.subcuencas, nuevas, sin_poligono)
        return {"encontrados": escritas, "nuevos": nuevas}

    def nota(self) -> str | None:
        partes = [f"subcuencas: {self.subcuencas}",
                  f"láminas: {self.laminas}, {self.nuevas} nuevas"]
        if self.sin_poligono:
            # Se publica porque significa que el catálogo quedó viejo: hay que
            # correr `cli.py subcuencas cargar`. En silencio se leería como
            # "esa cuenca no llovió".
            partes.append(f"{self.sin_poligono} sin polígono en subcuencas_pma "
                          "(correr `cli.py subcuencas cargar`)")
        if self.descartes:
            partes.append("descartadas: " + ", ".join(
                f"{k} {v}" for k, v in sorted(self.descartes.items())))
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info("ina_pma: %d subcuencas, %d láminas, %d nuevas, %d sin polígono, descartes=%s",
                 self.subcuencas, self.laminas, self.nuevas, self.sin_poligono,
                 dict(self.descartes))

    @staticmethod
    def _imprimir_dry_run(parseo: Parseo) -> None:
        laminas = parseo.laminas
        momentos = sorted(l.medido_en for l in laminas)
        acum: dict[tuple, float] = {}
        for l in laminas:
            clave = (l.nombre or str(l.sitecode), l.area_km2)
            acum[clave] = acum.get(clave, 0.0) + l.mm
        print(f"\n[dry-run] pma_subcuenca subcuencas={parseo.subcuencas} "
              f"láminas={len(laminas)} descartes={dict(parseo.descartes) or '-'}")
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        print("  " + "subcuenca".ljust(42) + "km2".rjust(10) + "  mm acumulados en la ventana")
        for (nombre, km2), mm in sorted(acum.items(), key=lambda kv: -kv[1])[:10]:
            print("  " + nombre[:42].ljust(42) + f"{km2 or 0:>10,.0f}" + f"  {mm:.1f}")
        if len(acum) > 10:
            print(f"  ... {len(acum) - 10} subcuencas más (no se escriben en dry-run)")


__all__ = [
    "ACUMULACION", "CAMPOS", "CAPA_SERIE", "FuenteInaPma", "Lamina", "MM_MAX",
    "Parseo", "TZ_INA", "URL_WFS", "contenido_snapshot", "escribir", "parsear",
]
