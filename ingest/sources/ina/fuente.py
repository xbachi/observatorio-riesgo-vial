"""Fuente ina: nivel de río observado en Argentina, con umbral oficial.

Ver FUENTE.md para el contrato de la API, el filtro del catálogo y por qué esta
fuente es distinta de `ana`.

Decisión de diseño (la misma que `sources/ana` y `sources/clima`): un nivel de
río NO es un evento ni una observación, es una serie temporal. `extraer`
devuelve siempre `[]` y las filas se escriben en `niveles_rio` desde el hook
`persistir_extra(cur, doc)`. En dry-run el runner pasa `cur=None` y acá sólo se
imprime lo que se escribiría.

UN SOLO `DocumentoCrudo` POR CORRIDA, no uno por estación
=========================================================
Al revés que `ana`, donde cada estación es un GET. El endpoint
`/a5/obs/puntual/observaciones` acepta `series_id` repetido y devuelve las 92
series en UNA respuesta (verificado el 2026-08-16: 1.020 observaciones de 79
series en 136 kB). Partirlo en 92 documentos sería inventar 91 pedidos que la
API no pide, y el crudo de una corrida ES esa única respuesta.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable

import httpx

from core.db import obtener_conexion
from core.modelos import Observacion
from core.runner import DocumentoCrudo, FuenteBase

from .catalogo import URL_BASE, ErrorIna

log = logging.getLogger(__name__)

TIMEOUT_S = 180.0
REINTENTOS = 2

# Días hacia atrás que pide cada corrida. Igual criterio que `ana`: pedir una
# ventana amplia y hacer upsert cubre los huecos que deja una corrida fallida
# sin necesidad de lógica de recuperación. Estas estaciones publican entre una
# lectura diaria y una cada 15 min, así que 3 días son a lo sumo ~290 filas por
# estación y la respuesta entera sigue siendo de cientos de kB.
DIAS_VENTANA = 3

# `format=csv` en vez del JSON por defecto. Es el MISMO recurso y el mismo
# contenido, pero el JSON repite once nombres de campo por observación: medido
# sobre la serie 52 completa, 16,8 MB en CSV contra ~62 MB en JSON. Para una
# fuente que corre cada 3 h da igual; para la carga histórica es la diferencia
# entre bajar 350 MB y bajar 1,3 GB.
FORMATO = "csv"

# El endpoint no tiene tope propio documentado y responde bien con 1.000.000
# (verificado: 127.579 filas en una sola respuesta). Se manda explícito porque
# el default del servidor no está documentado y un default chico truncaría la
# ventana en silencio.
LIMITE_FILAS = 1_000_000

# --------------------------------------------------------------------------
# BANDA DE PLAUSIBILIDAD. El INA no marca los valores centinela.
# --------------------------------------------------------------------------
# La serie 70 (La Cruz, río Uruguay) trae el 2017-12-17 un valor de
# **1.000.000.000.000 m**. El siguiente máximo de esa misma serie es 13,62 m.
# No viene marcado de ninguna forma: es un `valor` más del CSV, con su
# `timestart` normal. Sin filtro, esa fila hace explotar el INSERT
# (`numeric(10,2)` desborda a partir de 10^8) y, peor, si la columna fuera más
# ancha entraría como una crecida de mil millones de kilómetros y arruinaría
# cualquier máximo, percentil o tasa base calculada sobre la estación.
#
# La banda es -50 m .. +150 m sobre el cero de la regla. El umbral de alerta
# más alto de las 92 estaciones es 35,5 m y el mínimo observado es -0,74 m: la
# banda deja un factor 4 de aire sobre lo que la propia fuente declara posible,
# así que no puede recortar un dato real, y a la vez atrapa los centinelas
# típicos (1e12, 9999, -9999). Los descartes se cuentan y se loguean: si algún
# día aparece una estación legítima fuera de banda, se va a ver.
NIVEL_MIN_M = -50.0
NIVEL_MAX_M = 150.0


def nivel_plausible(valor_m: float) -> bool:
    return NIVEL_MIN_M <= valor_m <= NIVEL_MAX_M

SQL_ESTACIONES = """
SELECT codigo, serie_id, nombre, rio, pais,
       ST_Y(geom::geometry) AS lat, ST_X(geom::geometry) AS lon,
       nivel_alerta_cm
FROM estaciones_hidro
WHERE operador = 'ina' AND activa AND serie_id IS NOT NULL
ORDER BY codigo
"""

# `carga = 'vivo'` y `emitido_en = now()`: para una fuente en vivo, capturar y
# estar disponible son lo mismo. Ver la migración 047.
#
# El `CASE` de `emitido_en` es lo único sutil del upsert y tiene dos casos:
#
#   * la fila que ya estaba es EN VIVO -> se conserva su `emitido_en`. Cada
#     corrida pide una ventana de 3 días con upsert, así que la mayoría de las
#     filas se reescriben varias veces; lo que importa es cuándo la vimos la
#     PRIMERA vez, no la última. Refrescarlo correría la disponibilidad hacia
#     adelante y arruinaría cualquier medición de latencia.
#   * la fila que ya estaba es HISTÓRICA -> pasa a `emitido_en = now()` junto
#     con `carga = 'vivo'`. Es el único sentido en que una fila puede cambiar de
#     tipo: lo que llegó en vivo es mejor evidencia que lo que reconstruimos
#     hacia atrás, y la fila deja de estar sujeta al CHECK de la 047. Al revés
#     no pasa nunca: el upsert histórico lleva `WHERE niveles_rio.es_historico`.
SQL_UPSERT = """
INSERT INTO niveles_rio (
    codigo_estacion, nombre_estacion, rio, pais,
    nivel_cm, caudal_m3s, lluvia_mm, medido_en, capturado_en, emitido_en,
    carga, geom
) VALUES (
    %s, %s, %s, %s, %s, NULL, NULL, %s, now(), now(), 'vivo',
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END
)
ON CONFLICT (codigo_estacion, medido_en) DO UPDATE SET
    nivel_cm     = EXCLUDED.nivel_cm,
    capturado_en = now(),
    emitido_en   = CASE WHEN niveles_rio.es_historico THEN EXCLUDED.emitido_en
                        ELSE niveles_rio.emitido_en END,
    carga        = 'vivo'
RETURNING (xmax = 0) AS insertada
"""


def prefijo_codigo(codigo: str) -> str:
    """`codigo_estacion` de `niveles_rio` para una estación del INA.

    Prefijado porque `niveles_rio` es de todos los operadores y `codigo_estacion`
    es la identidad de la serie: ANA usa códigos de 8 dígitos y el INA ids
    cortos, así que hoy no chocarían, pero depender de eso es una bomba de
    tiempo y el prefijo hace legible de dónde salió la fila sin un join.
    """
    return f"ina:{codigo}"


# ------------------------------------------------------------------ descarga


def pedir_observaciones(
    series: list[int], desde: datetime, hasta: datetime
) -> tuple[str, str]:
    """Baja las observaciones de VARIAS series en un pedido. Devuelve (csv, url).

    `series_id` repetido: `?series_id=52&series_id=29&...`. Verificado el
    2026-08-16 con las 92 series (URL de 1,2 kB, HTTP 200).
    """
    if not series:
        raise ErrorIna("no hay series que pedir")
    parametros: list[tuple[str, str]] = [("series_id", str(s)) for s in series]
    parametros += [
        ("timestart", desde.date().isoformat()),
        ("timeend", hasta.date().isoformat()),
        ("format", FORMATO),
        ("limit", str(LIMITE_FILAS)),
    ]
    ruta = f"{URL_BASE}/obs/puntual/observaciones"
    url = f"{ruta}?{httpx.QueryParams(parametros)}"

    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(ruta, params=parametros)
            if respuesta.status_code >= 500:
                # 5xx del proveedor: transitorio y reintentable, pero hay que
                # DECIRLO --- sin `clase_fallo` esto llega como UNKNOWN.
                ultimo = ErrorIna(
                    f"INA respondió {respuesta.status_code}", clase_fallo="PROVIDER"
                )
                log.warning("INA %s en observaciones (intento %d)",
                            respuesta.status_code, intento + 1)
                continue
            if respuesta.status_code >= 400:
                raise ErrorIna(
                    f"INA respondió {respuesta.status_code} en observaciones: "
                    f"{(respuesta.text or '')[:300]}"
                )
            return respuesta.text, url
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("INA sin respuesta en observaciones (intento %d): %s",
                        intento + 1, exc)
    # Ver la nota de `wfs.py`: la causa viaja como `__cause__`, no como texto.
    raise ErrorIna(
        f"INA falló en observaciones tras {REINTENTOS + 1} intentos: {ultimo}"
    ) from (ultimo if isinstance(ultimo, BaseException) else None)


# -------------------------------------------------------------------- parseo


def _momento(texto: str) -> datetime | None:
    """'2026-08-14T03:45:00.000Z' -> datetime con tz.

    A diferencia de ANA, el INA manda el offset explícito (`Z`): no hay que
    adivinar la zona ni hay constante que ajustar.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def parsear_csv(crudo: str) -> list[dict]:
    """CSV de `/observaciones` -> [{serie_id, medido_en, valor_m}], ordenado.

    Se descartan las filas sin valor o sin instante en vez de guardarlas como
    `null`: una fila de `niveles_rio` sin nivel no informa nada y ocuparía lo
    mismo que una con dato.
    """
    filas: list[dict] = []
    lector = csv.DictReader(io.StringIO(crudo))
    for fila in lector:
        momento = _momento(fila.get("timestart", ""))
        crudo_valor = (fila.get("valor") or "").strip()
        if momento is None or not crudo_valor:
            continue
        try:
            valor = float(crudo_valor)
        except ValueError:
            continue
        if not nivel_plausible(valor):
            log.warning("ina: valor fuera de banda descartado (%s en %s)",
                        valor, fila.get("timestart"))
            continue
        try:
            serie = int(fila.get("series_id") or 0)
        except ValueError:
            continue
        if not serie:
            continue
        filas.append({"serie_id": serie, "medido_en": momento, "valor_m": valor})
    filas.sort(key=lambda f: (f["serie_id"], f["medido_en"]))
    return filas


# -------------------------------------------------------------------- fuente


class FuenteIna(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, sólo `niveles_rio`."""

    requiere_mediciones = True
    clave = "ina"
    itera_corredores = False  # las rutas que cubre no son c1/c2/c3

    def __init__(self, dias_ventana: int = DIAS_VENTANA):
        self.dias_ventana = dias_ventana
        self._estaciones: dict[int, dict] = {}
        self._filas = 0
        self._series_con_dato = 0

    # ---------------------------------------------------------------- catálogo

    def estaciones(self) -> dict[int, dict]:
        """Estaciones activas del INA, indexadas por `serie_id`."""
        if self._estaciones:
            return self._estaciones
        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                cur.execute(SQL_ESTACIONES)
                filas = cur.fetchall()
        finally:
            con.close()
        if not filas:
            raise ErrorIna(
                "estaciones_hidro no tiene estaciones del INA: correr primero "
                "`uv run cli.py ina catalogo`"
            )
        self._estaciones = {int(f["serie_id"]): dict(f) for f in filas}
        return self._estaciones

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        estaciones = self.estaciones()
        hasta = datetime.now(timezone.utc)
        desde = hasta - timedelta(days=self.dias_ventana)

        crudo, url = pedir_observaciones(sorted(estaciones), desde, hasta)
        yield DocumentoCrudo(
            url=url,
            contenido_texto=crudo,
            content_type="text/csv",
            id_externo=f"ina-{desde.date().isoformat()}-{hasta.date().isoformat()}",
            metadatos={
                "series": len(estaciones),
                "desde": desde.date().isoformat(),
                "hasta": hasta.date().isoformat(),
            },
        )

    # -------------------------------------------------------------- extracción

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un nivel de río no es un hecho vial reportado: va a `niveles_rio`.

        Que el Paraná esté 40 cm por encima de su nivel de alerta oficial
        implique algo para la RN12 lo decide el motor de probabilidad leyendo la
        serie y el umbral, no esta fuente.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """CSV crudo -> filas listas para el upsert de `niveles_rio`."""
        if not doc.contenido_texto:
            return []
        estaciones = self.estaciones()
        salida: list[tuple] = []
        for m in parsear_csv(doc.contenido_texto):
            est = estaciones.get(m["serie_id"])
            if est is None:  # serie que ya no está en el catálogo activo
                continue
            lat, lon = est.get("lat"), est.get("lon")
            salida.append(
                (
                    prefijo_codigo(est["codigo"]),
                    est.get("nombre"),
                    est.get("rio"),
                    est.get("pais") or "AR",
                    # El INA publica en METROS; `niveles_rio.nivel_cm` es cm, y
                    # los umbrales de `estaciones_hidro` también, así que la
                    # comparación queda directa.
                    round(m["valor_m"] * 100.0, 2),
                    m["medido_en"],
                    lat, lon, lon, lat,
                )
            )
        return salida

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        self._filas = len(filas)
        self._series_con_dato = len({f[0] for f in filas})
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
        log.info(
            "ina -> %d mediciones de %d estaciones (%d nuevas)",
            len(filas), self._series_con_dato, insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    # ------------------------------------------------------------------ cierre

    def nota(self) -> str | None:
        total = len(self._estaciones)
        mudas = total - self._series_con_dato
        partes = [f"estaciones con dato: {self._series_con_dato}/{total}"]
        if mudas > 0:
            partes.append(f"sin lectura en la ventana: {mudas}")
        partes.append(f"mediciones: {self._filas}")
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "ina: %d mediciones de %d/%d estaciones",
            self._filas, self._series_con_dato, len(self._estaciones),
        )

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        print(
            f"\n[dry-run] niveles_rio (INA) series={meta.get('series')} "
            f"ventana={meta.get('desde')}..{meta.get('hasta')} filas={len(filas)}"
        )
        print(f"  {'estacion':<14} {'nombre':<22} {'medido_en (UTC)':<26} {'nivel_cm':>10}")
        for fila in filas[:10]:
            print(f"  {fila[0]:<14} {str(fila[1])[:22]:<22} "
                  f"{fila[5].isoformat():<26} {str(fila[4]):>10}")
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} filas más (no se escriben en dry-run)")
