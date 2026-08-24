"""Pluviómetros del INA: precipitación MEDIDA en tierra, capa `weather_samples`.

    GET https://alerta.ina.gob.ar/geoserver/public2/ows
        ?service=WFS&version=2.0.0&request=GetFeature
        &typeNames=public2:precip_horario_view      (39 estaciones, 24 h horarias)
        &typeNames=public2:precip_3horario_view     (0 estaciones hoy)
        &typeNames=public2:precip_diarias_view      (399 estaciones, 7 días)
        &outputFormat=application/json

Mismo GeoServer y mismo cliente que `sources/ina/wfs.py` (`pedir_capa`); otras
tres vistas. Ver FUENTE.md, sección "Los pluviómetros", para los números.

QUÉ ES Y QUÉ NO ES
==================
Es MEDICIÓN: lluvia caída sobre el pluviómetro de una estación, acumulada en un
período (1 h, 3 h o 24 h). Va a `weather_samples` como `smn-tiepre`, y por las
mismas razones: no es un hecho reportado (no genera `observations` ni
`events`) ni una inferencia (no toca `amenazas`). Es el rol `observacion` del
fenómeno `lluvia` que el motor lee en
`core/probabilidad._leer_lluvia_observada_por_tramo`, con `fuente` en
`lluvia_observada.fuentes` del YAML — hoy `ina-pluviometro`, o sea la HORARIA.

NO afirma lluvia sobre la calzada: afirma lluvia sobre la estación. El motor la
lleva al tramo por cercanía (25 km) y ese salto es suyo, no de esta fuente.

TRES ACUMULADOS, TRES `fuente`, NUNCA UNA MISMA FILA
====================================================
`weather_samples.precipitacion_mm` no tiene columna de período: en toda la tabla
(open-meteo, era5, smn-tiepre) es el acumulado de UNA hora, cerrado en
`medido_en`. El motor SUMA `precipitacion_mm` por `(fuente, estacion)` en las
últimas 12 h y 24 h. Si la diaria entrara con la misma `fuente` que la horaria,
la suma contaría dos veces la misma lluvia (24 filas de 1 h + 1 fila de 24 h).
Por eso cada acumulado es una SERIE distinta:

  * `ina-pluviometro`         — horaria (1 h). La única en `lluvia_observada.fuentes`.
  * `ina-pluviometro-3h`      — 3-horaria. Vacía hoy; se guarda por si se puebla.
  * `ina-pluviometro-diario`  — diaria (24 h, 09:00 → 09:00 ART). No sirve para
                                el acumulado de 12 h y el motor no la lee; sí
                                sirve para calibrar contra ERA5/Open-Meteo y para
                                las 360 estaciones que NO tienen horaria.

Una misma estación puede estar en las tres capas (Pedro Luro está en horaria y
diaria): son tres filas por período distinto, con `fuente` distinta, y ninguna
consulta que agrupe por `fuente` las mezcla.

EJES TEMPORALES: LA TRAMPA DEL "Z" QUE NO ES UTC
================================================
La vista publica `timestart`/`timeend` como `2026-08-15T18:00:00.000Z` y el
diccionario `valor` con claves `"2026-08-15 18:00:00"`. Se verificó el
2026-08-16 contra la API `a5` de la misma serie (39586, Pedro Luro; y 43895,
Ugarteche): la secuencia horaria de `valor` coincide con la de `a5` corrida
TRES HORAS, y la diaria de `a5` arranca a las `12:00Z` cuando la vista dice
`09:00`. O sea: las claves son hora ART (America/Argentina/Buenos_Aires,
UTC−3, sin horario de verano) y el sufijo `Z` de `timestart` es un artefacto de
GeoServer sobre un `timestamp` sin zona. Se parsean como ART.

Cada clave es el INICIO del intervalo de acumulación (`a5`: `timestart` 21Z →
`timeend` 22Z, valor = lluvia entre las dos). En `weather_samples`,
`medido_en` es el CIERRE del intervalo (`inicio + acumulación`), igual que
Open-Meteo ("preceding hour sum") y ERA5: así el self-join pronosticado contra
observado sobre `(lat_r, lon_r, medido_en)` compara la misma hora.

`emitido_en = medido_en + 1 h`, la convención de `tiepre` (ver su docstring):
`es_pronostico` es una columna generada `medido_en >= emitido_en`, y con esto
queda `false` siempre y la clave depende del DATO y no de la hora de la
corrida, así que las 24 corridas que ven la misma hora escriben la misma fila.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

from .catalogo import ErrorIna
from .wfs import pedir_capa, url_capa

log = logging.getLogger(__name__)

# Zona de las claves de `valor` (ver el docstring del módulo).
TZ_INA = ZoneInfo("America/Argentina/Buenos_Aires")

# Ver el docstring: convención de `tiepre`.
DESFASE_EMISION = timedelta(hours=1)


@dataclass(frozen=True)
class Capa:
    nombre: str            # typeName de GeoServer
    fuente: str            # `weather_samples.fuente`
    acumulacion: timedelta  # período que cubre cada valor
    etiqueta: str          # para logs, notas y metadatos
    # Tope de plausibilidad por período. Récords mundiales: ~305 mm en 1 h,
    # ~1.800 mm en 24 h; en Argentina ~400 mm/24 h. Un valor por encima es un
    # sensor roto o una unidad equivocada, no lluvia, y no entra a la suma que
    # lee el motor.
    mm_max: float


CAPAS: tuple[Capa, ...] = (
    Capa("public2:precip_horario_view", "ina-pluviometro", timedelta(hours=1), "horaria", 300.0),
    Capa("public2:precip_3horario_view", "ina-pluviometro-3h", timedelta(hours=3), "3h", 500.0),
    Capa("public2:precip_diarias_view", "ina-pluviometro-diario", timedelta(hours=24), "diaria", 800.0),
)
CAPA_POR_NOMBRE: dict[str, Capa] = {c.nombre: c for c in CAPAS}

# La serie que lee el motor (`lluvia_observada.fuentes` en el YAML).
FUENTE_SERIE = CAPAS[0].fuente


@dataclass
class Lectura:
    estacion: str
    id_externo: str | None
    series_id: int | None
    lat: float
    lon: float
    medido_en: datetime    # cierre del intervalo
    emitido_en: datetime
    mm: float
    fuente: str


@dataclass
class Parseo:
    lecturas: list[Lectura] = field(default_factory=list)
    estaciones: int = 0
    # Por qué se descartó lo que se descartó, para la nota de la corrida.
    descartes: Counter = field(default_factory=Counter)


# --------------------------------------------------------------------- parseo


def _momento_local(texto) -> datetime | None:
    """`"2026-08-15 18:00:00"` (ART, sin zona) -> datetime con tz ART."""
    if not texto:
        return None
    try:
        naive = datetime.fromisoformat(str(texto).strip().replace("T", " ")[:19])
    except ValueError:
        return None
    if naive.tzinfo is not None:
        return naive
    return naive.replace(tzinfo=TZ_INA)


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


def _nombres_estacion(features: list[dict]) -> dict[int, str]:
    """`{índice del feature: estacion}`; desambigua nombres repetidos con el id.

    El motor agrupa por `(fuente, estacion)` y toma `min(lat)`, `min(lon)`: dos
    estaciones distintas con el mismo `nombre` se mezclarían en una sola con
    una coordenada inventada. Hoy no hay repetidos en ninguna capa, pero la
    diaria une tres redes y no cuesta nada blindarlo.
    """
    nombres = Counter(str((f.get("properties") or {}).get("nombre") or "").strip() for f in features)
    salida: dict[int, str] = {}
    for i, f in enumerate(features):
        p = f.get("properties") or {}
        nombre = str(p.get("nombre") or "").strip()
        if not nombre:
            nombre = f"estacion {p.get('id_externo') or p.get('id') or i}"
        elif nombres[nombre] > 1:
            nombre = f"{nombre} [{p.get('id_externo') or p.get('id') or i}]"
        salida[i] = nombre
    return salida


def parsear_capa(geojson: dict, capa: Capa) -> Parseo:
    """GeoJSON de una vista -> lecturas listas para `weather_samples`.

    Se descartan (y se cuentan en `descartes`) los features sin geometría o sin
    `valor`, y las lecturas negativas o fuera de banda. Un negativo no es
    "menos lluvia": es un centinela o un sensor roto, y sumarlo restaría de la
    lluvia real de la estación.
    """
    salida = Parseo()
    features = list(geojson.get("features") or [])
    salida.estaciones = len(features)
    nombres = _nombres_estacion(features)
    for i, f in enumerate(features):
        p = f.get("properties") or {}
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") if geom.get("type") == "Point" else None
        if not coords or len(coords) < 2:
            salida.descartes["sin_geometria"] += 1
            continue
        lon, lat = _numero(coords[0]), _numero(coords[1])
        if lon is None or lat is None:
            salida.descartes["sin_geometria"] += 1
            continue
        valores = _valores(p.get("valor"))
        if not valores:
            salida.descartes["sin_valor"] += 1
            continue
        id_externo = p.get("id_externo")
        try:
            series_id = int(p["series_id"]) if p.get("series_id") is not None else None
        except (TypeError, ValueError):
            series_id = None
        for clave, crudo in valores.items():
            inicio = _momento_local(clave)
            mm = _numero(crudo)
            if inicio is None or mm is None:
                salida.descartes["lectura_invalida"] += 1
                continue
            if mm < 0:
                salida.descartes["negativas"] += 1
                continue
            if mm > capa.mm_max:
                salida.descartes["fuera_de_banda"] += 1
                log.warning("ina_pluviometros %s: %s mm en %s (%s) supera %s mm, descartada",
                            capa.etiqueta, mm, nombres[i], clave, capa.mm_max)
                continue
            medido_en = (inicio + capa.acumulacion).astimezone(timezone.utc)
            salida.lecturas.append(Lectura(
                estacion=nombres[i],
                id_externo=str(id_externo) if id_externo is not None else None,
                series_id=series_id,
                lat=lat, lon=lon,
                medido_en=medido_en,
                emitido_en=medido_en + DESFASE_EMISION,
                mm=round(mm, 2),
                fuente=capa.fuente,
            ))
    salida.lecturas.sort(key=lambda l: (l.estacion, l.medido_en))
    return salida


# --------------------------------------------------------------- persistencia

# `capturado_en = SQL_CAPTURADO_EN` y no `now()`: en un reproceso el runner
# fija el GUC con `raw_documents.capturado_en`, y releer un crudo no cambia
# cuándo lo leímos (ver `FuenteBase.persistir_extra`).
SQL_UPSERT = f"""
INSERT INTO weather_samples (
    lat, lon, medido_en, emitido_en, precipitacion_mm, estacion, fuente, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN})
ON CONFLICT (fuente, lat_r, lon_r, medido_en, emitido_en) DO UPDATE SET
    precipitacion_mm = EXCLUDED.precipitacion_mm,
    estacion         = EXCLUDED.estacion,
    capturado_en     = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


def filas(lecturas: list[Lectura]) -> list[tuple]:
    """Tuplas para `SQL_UPSERT`, sin claves repetidas dentro del documento.

    Dos INSERT con la misma clave en la MISMA transacción rompen el ON CONFLICT
    ("cannot affect row a second time"): si dos estaciones cayeran en la misma
    posición redondeada a 4 decimales, se queda la primera.
    """
    salida: list[tuple] = []
    vistas: set[tuple] = set()
    for l in lecturas:
        clave = (l.fuente, round(l.lat, 4), round(l.lon, 4), l.medido_en, l.emitido_en)
        if clave in vistas:
            log.warning("ina_pluviometros: clave repetida %s (%s), se saltea", clave, l.estacion)
            continue
        vistas.add(clave)
        salida.append((l.lat, l.lon, l.medido_en, l.emitido_en, l.mm, l.estacion, l.fuente))
    return salida


def escribir(cur, lecturas: list[Lectura]) -> tuple[int, int]:
    """Upsert idempotente. Devuelve `(filas escritas, filas nuevas)`."""
    nuevas = 0
    tuplas = filas(lecturas)
    for fila in tuplas:
        cur.execute(SQL_UPSERT, fila)
        if cur.fetchone()["insertada"]:
            nuevas += 1
    return len(tuplas), nuevas


# ---------------------------------------------------------------- crudo estable


def contenido_snapshot(geojson: dict) -> str:
    """El documento crudo: sólo `type` + `features`, sin lo volátil de GeoServer.

    La cabecera (`timeStamp`, `numberMatched`, `totalFeatures`, `crs`) y el
    `id` de cada feature (`precip_horario_view.fid--7e5b4651_…`, un fid
    inventado por respuesta porque la vista no tiene clave primaria) cambian en
    CADA pedido aunque el dato sea el mismo. Si entraran al hash, la diaria —que
    cambia una vez al día— se guardaría 24 veces por día (322 kB cada una) y el
    runner nunca vería un `repetido`. Mismo criterio que `dnv_obras`.
    """
    def clave(f: dict) -> tuple:
        p = f.get("properties") or {}
        return (str(p.get("id_externo") or ""), str(p.get("nombre") or ""), str(p.get("series_id") or ""))

    features = sorted(
        (
            {"type": "Feature", "geometry": f.get("geometry"), "properties": f.get("properties") or {}}
            for f in (geojson.get("features") or [])
        ),
        key=clave,
    )
    return json.dumps(
        {"type": "FeatureCollection", "features": features},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )


# --------------------------------------------------------------------- fuente


class FuenteInaPluviometros(FuenteBase):
    """Un `DocumentoCrudo` por capa y por corrida; sólo `weather_samples`."""

    clave = "ina_pluviometros"
    itera_corredores = False  # capas nacionales

    def __init__(self, capas: Iterable[Capa] = CAPAS) -> None:
        self.capas = tuple(capas)
        self.resumen: dict[str, dict] = {}
        self.fallos: dict[str, str] = {}
        #: La última excepción real, para poder encadenarla. Ver `descargar`.
        self._ultimo_error: BaseException | None = None

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("ina_pluviometros: las capas son nacionales, se ignora --corredor %s", corredor)
        bajadas = 0
        for capa in self.capas:
            try:
                geojson = pedir_capa(capa.nombre)
            except ErrorIna as exc:
                # Una vista caída no tiene por qué perder las otras dos: la
                # horaria se borra a las 24 h y no admite backfill.
                self.fallos[capa.etiqueta] = str(exc)
                # El OBJETO, no sólo su texto: si al final no bajó ninguna vista,
                # el `raise` de resumen lo encadena y `clasificar_fallo` puede
                # seguir `__cause__`. Guardando sólo `str(exc)` la causa quedaba
                # dentro del mensaje y la corrida se registraba como UNKNOWN.
                self._ultimo_error = exc
                log.warning("ina_pluviometros: %s no disponible: %s", capa.nombre, exc)
                continue
            bajadas += 1
            texto = contenido_snapshot(geojson)
            yield DocumentoCrudo(
                url=url_capa(capa.nombre),
                contenido_texto=texto,
                content_type="application/json",
                id_externo=(
                    f"ina-pluviometro-{capa.etiqueta}-"
                    f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H')}"
                ),
                metadatos={
                    "capa": capa.nombre,
                    "acumulacion": capa.etiqueta,
                    "fuente_serie": capa.fuente,
                    "features": len(geojson.get("features") or []),
                },
            )
        if not bajadas:
            raise ErrorIna(
                "ninguna de las vistas de precipitación del INA respondió: "
                + "; ".join(f"{k}: {v}" for k, v in self.fallos.items())
            ) from getattr(self, "_ultimo_error", None)

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """No genera observaciones ni eventos: es medición, va a `weather_samples`."""
        return []

    # ----------------------------------------------------------- persistencia

    def _capa_de(self, doc: DocumentoCrudo) -> Capa:
        nombre = (doc.metadatos or {}).get("capa")
        capa = CAPA_POR_NOMBRE.get(nombre)
        if capa is None:
            raise ErrorIna(f"documento sin capa conocida: {nombre!r}")
        return capa

    def _leer(self, doc: DocumentoCrudo) -> Parseo:
        if not doc.contenido_texto:
            return Parseo()
        try:
            geojson = json.loads(doc.contenido_texto)
        except (ValueError, TypeError) as exc:
            raise ErrorIna(f"la vista de precipitación no vino como GeoJSON: {exc}") from exc
        return parsear_capa(geojson, self._capa_de(doc))

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        capa = self._capa_de(doc)
        parseo = self._leer(doc)
        resumen = self.resumen.setdefault(capa.etiqueta, {
            "estaciones": 0, "lecturas": 0, "nuevas": 0, "descartes": Counter(),
        })
        resumen["estaciones"] += parseo.estaciones
        resumen["lecturas"] += len(parseo.lecturas)
        resumen["descartes"].update(parseo.descartes)
        if not parseo.lecturas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(capa, parseo)
            return {"encontrados": len(parseo.lecturas), "nuevos": 0}

        escritas, nuevas = escribir(cur, parseo.lecturas)
        resumen["nuevas"] += nuevas
        log.info("ina_pluviometros %s -> %d lecturas de %d estaciones (%d nuevas)",
                 capa.etiqueta, escritas, parseo.estaciones, nuevas)
        return {"encontrados": escritas, "nuevos": nuevas}

    def nota(self) -> str | None:
        partes = []
        for etiqueta, r in self.resumen.items():
            texto = f"{etiqueta}: {r['estaciones']} estaciones, {r['lecturas']} lecturas, {r['nuevas']} nuevas"
            if r["descartes"]:
                texto += " (descartadas: " + ", ".join(
                    f"{k} {v}" for k, v in sorted(r["descartes"].items())) + ")"
            partes.append(texto)
        for etiqueta, error in self.fallos.items():
            partes.append(f"{etiqueta}: SIN RESPUESTA ({error[:120]})")
        return " — ".join(partes) or None

    def finalizar(self) -> None:
        for etiqueta, r in self.resumen.items():
            log.info("ina_pluviometros %s: %d estaciones, %d lecturas, %d nuevas, descartes=%s",
                     etiqueta, r["estaciones"], r["lecturas"], r["nuevas"], dict(r["descartes"]))

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(capa: Capa, parseo: Parseo) -> None:
        lecturas = parseo.lecturas
        momentos = sorted(l.medido_en for l in lecturas)
        por_estacion: dict[str, float] = Counter()
        for l in lecturas:
            por_estacion[l.estacion] += l.mm
        print(
            f"\n[dry-run] weather_samples fuente={capa.fuente} capa={capa.etiqueta} "
            f"estaciones={parseo.estaciones} lecturas={len(lecturas)} "
            f"descartes={dict(parseo.descartes) or '-'}"
        )
        if momentos:
            print(f"  rango medido_en: {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        # Primero las que más llovió: son las que importan.
        print("  " + "estacion".ljust(40) + "mm acumulados en la capa")
        for estacion, mm in sorted(por_estacion.items(), key=lambda kv: -kv[1])[:8]:
            print("  " + estacion[:40].ljust(40) + f"{mm:.1f}")
        if len(por_estacion) > 8:
            print(f"  ... {len(por_estacion) - 8} estaciones más (no se escriben en dry-run)")


__all__ = [
    "CAPAS", "CAPA_POR_NOMBRE", "Capa", "DESFASE_EMISION", "FUENTE_SERIE",
    "FuenteInaPluviometros", "Lectura", "Parseo", "TZ_INA",
    "contenido_snapshot", "escribir", "filas", "parsear_capa",
]
