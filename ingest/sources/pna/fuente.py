"""Fuente `pna`: alturas de río de la Prefectura Naval Argentina.

Capa `Hosted/DSIG_Altura_Rios/FeatureServer/0` del portal SINAME (MinSeg).
Ver FUENTE.md para el contrato verificado, el mapeo de campos y la unidad
(metros sobre el cero LOCAL de cada puerto, no comparable entre puertos).

Decisión de diseño (la misma que `sources/ana` y `sources/fwi`): un nivel de
río NO es un hecho vial reportado, es una serie temporal. `extraer()` siempre
devuelve `[]` y las filas van a `alturas_pna` vía `persistir_extra`. En
dry-run el runner pasa `cur=None` y acá sólo se imprime lo que se escribiría.

Un solo `DocumentoCrudo` por corrida (como `fwi`, no como `ana`): la capa
entera entra en una consulta, así que hashear los 90 puertos juntos evita 90
documentos por corrida.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Iterable

from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.siname.cliente import ClienteSiname
from sources.pna.umbrales import clasificar_nivel, tendencia

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "DSIG_Altura_Rios/FeatureServer/0"
)

# Lo que se pide. `objectid` se incluye porque es la clave que usa ArcGIS para
# paginar/identificar la fila en el propio servicio, aunque la identidad que
# usa esta fuente sea `cod_puerto` (ver FUENTE.md, "objectid vs cod_puerto").
CAMPOS = (
    "objectid,cod_puerto,puerto,rio,latitud,longitud,"
    "registro,anterior,variacion,alerta,evacuacion,estado,tiempo,"
    "fecha,fecha_utc,fh_actualizacion"
)


class ErrorPna(RuntimeError):
    """El servicio de PNA contestó algo que no se puede usar."""


def _epoch_ms_a_utc(valor) -> datetime | None:
    if not isinstance(valor, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(valor / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        log.warning("pna: fecha ilegible %r", valor)
        return None


def _num(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def es_pais_brasil(puerto: str | None) -> bool:
    """`True` si el nombre del puerto trae la marca `(BRASIL)`.

    Verificado 2026-08-17: 4 de los 90 puertos son estaciones/represas
    brasileñas aguas arriba del Iguazú/Alto Paraná (CAXIA, REPRESA ITAIPU,
    REPRESA CAPANEMA, GUAYRA); las otras 86 no llevan marca de país en el
    nombre y son argentinas. No hay un campo `pais` separado en la capa.
    """
    return "(BRASIL)" in (puerto or "").upper()


def descargar_alturas(cliente: ClienteSiname | None = None) -> list[dict]:
    """Baja la capa completa. Ordenada por `cod_puerto` para que el mismo
    conjunto produzca siempre el mismo JSON (mismo `contenido_hash`)."""
    propio = cliente is None
    cli = cliente or ClienteSiname()
    try:
        datos = cli.get(
            f"{URL_CAPA}/query",
            {
                "where": "1=1",
                "outFields": CAMPOS,
                "returnGeometry": "false",
                "f": "json",
                "resultRecordCount": 2000,
            },
        )
    finally:
        if propio:
            cli.cerrar()

    if datos.get("exceededTransferLimit"):
        raise ErrorPna(
            "DSIG_Altura_Rios devolvió exceededTransferLimit: la capa creció "
            "y esta fuente todavía no pagina"
        )
    filas = [a for f in (datos.get("features") or []) if (a := f.get("attributes"))]
    filas.sort(key=lambda a: str(a.get("cod_puerto") or ""))
    return filas


SQL_UPSERT = f"""
INSERT INTO alturas_pna (
    fuente,
    id_externo, estacion, rio, pais,
    lat, lon, geom,
    registro, registro_precedente, variacion, alerta, evacuacion,
    estado_pna, horas_entre_lecturas,
    medido_en, emitido_en, capturado_en
) VALUES (
    'siname',
    %s, %s, %s, %s,
    %s::float8, %s::float8,
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326)::geography END,
    %s, %s, %s, %s, %s,
    %s, %s,
    %s, %s, {SQL_CAPTURADO_EN}
)
-- `fuente` entra en la clave desde la migración 117: `pna_web` publica las
-- mismas lecturas por el sitio público y las dos series conviven sin pisarse.
ON CONFLICT (fuente, id_externo, medido_en) DO UPDATE SET
    registro             = EXCLUDED.registro,
    registro_precedente  = EXCLUDED.registro_precedente,
    variacion             = EXCLUDED.variacion,
    alerta                = EXCLUDED.alerta,
    evacuacion            = EXCLUDED.evacuacion,
    estado_pna            = EXCLUDED.estado_pna,
    horas_entre_lecturas  = EXCLUDED.horas_entre_lecturas,
    emitido_en            = EXCLUDED.emitido_en,
    capturado_en          = EXCLUDED.capturado_en
    -- Mismo motivo que en `sources/orsep/fuente.py` y mismo patrón que
    -- `sources/inpres/fuente.py`: sin este WHERE, cada corrida que vuelve a ver
    -- la misma lectura le reescribe `capturado_en` y se pierde "cuándo la vimos
    -- por primera vez". `emitido_en` entra en la comparación porque también se
    -- escribe: un mismo `medido_en` re-emitido SÍ es un dato nuevo.
    WHERE alturas_pna.registro             IS DISTINCT FROM EXCLUDED.registro
       OR alturas_pna.registro_precedente  IS DISTINCT FROM EXCLUDED.registro_precedente
       OR alturas_pna.variacion            IS DISTINCT FROM EXCLUDED.variacion
       OR alturas_pna.alerta               IS DISTINCT FROM EXCLUDED.alerta
       OR alturas_pna.evacuacion           IS DISTINCT FROM EXCLUDED.evacuacion
       OR alturas_pna.estado_pna           IS DISTINCT FROM EXCLUDED.estado_pna
       OR alturas_pna.horas_entre_lecturas IS DISTINCT FROM EXCLUDED.horas_entre_lecturas
       OR alturas_pna.emitido_en           IS DISTINCT FROM EXCLUDED.emitido_en
RETURNING (xmax = 0) AS insertada
"""


class FuentePna(FuenteBase):
    """Un `DocumentoCrudo` por corrida; sin observaciones, sólo `alturas_pna`."""

    requiere_mediciones = True
    clave = "pna"
    itera_corredores = False  # capa nacional, no depende de corredor

    def __init__(self) -> None:
        self._filas = 0

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("pna: la capa es nacional, se ignora --corredor %s", corredor)

        filas = descargar_alturas()
        self._filas = len(filas)
        log.info("pna: %d puertos", len(filas))

        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query",
            contenido_texto=json.dumps(filas, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={"filas": len(filas)},
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Una altura de río no es un hecho vial reportado: va a `alturas_pna`.

        Clasificar el registro contra su umbral (sources/pna/umbrales.py) es
        trabajo del motor, no de esta fuente.
        """
        return []

    # ----------------------------------------------------------- persistencia

    @staticmethod
    def filas(doc: DocumentoCrudo) -> list[tuple]:
        crudas = json.loads(doc.contenido_texto or "[]")
        salida: list[tuple] = []
        vistas: set[tuple] = set()
        for a in crudas:
            cod_puerto = a.get("cod_puerto")
            puerto = a.get("puerto")
            # `fecha`, NO `fecha_utc`. Los dos campos vienen en epoch ms UTC y
            # `fecha_utc` es `fecha + 3 h`: el productor ya convirtio una vez y
            # el nombre del campo hizo que convirtieramos de nuevo. Verificado
            # contra la pagina oficial de Prefectura el 2026-08-19: TIGRE
            # `fecha = 14:00Z` y la pagina publica 11:00 (= 14:00Z en ART),
            # mientras `fecha_utc = 17:00Z` (= 14:00 ART) sale una hora que
            # todavia no ocurrio; CORRIENTES `fecha = 03:00Z` y la pagina dice
            # 00:00. Con `fecha_utc` toda la serie quedaba 3 h adelantada y
            # habia filas con `medido_en > now()` y con `emitido_en <
            # medido_en` (una lectura emitida antes de medirse).
            medido_en = _epoch_ms_a_utc(a.get("fecha"))
            if cod_puerto is None or not puerto or medido_en is None:
                log.warning("pna: fila incompleta, se saltea: %r", a)
                continue

            # Dos filas con la misma clave en la MISMA transacción rompen el
            # ON CONFLICT ("cannot affect row a second time"); mismo cuidado
            # que `fwi`/`focos_viirs`/`tiepre`.
            clave = (str(cod_puerto), medido_en)
            if clave in vistas:
                continue
            vistas.add(clave)

            lat, lon = _num(a.get("latitud")), _num(a.get("longitud"))
            emitido_en = _epoch_ms_a_utc(a.get("fh_actualizacion")) or medido_en

            salida.append((
                str(cod_puerto), puerto, a.get("rio"),
                "BR" if es_pais_brasil(puerto) else "AR",
                lat, lon,
                lat, lon, lon, lat,
                _num(a.get("registro")), _num(a.get("anterior")), _num(a.get("variacion")),
                _num(a.get("alerta")), _num(a.get("evacuacion")),
                a.get("estado"), a.get("tiempo"),
                medido_en, emitido_en,
            ))
        return salida

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        if cur is None:  # dry-run: no se escribe nada
            self._imprimir_dry_run(filas)
            return {"encontrados": len(filas), "nuevos": 0}

        insertadas = 0
        actualizadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            # `None` = el WHERE del DO UPDATE suprimió la escritura porque la
            # lectura no cambió. No es un error ni una fila perdida.
            resultado = cur.fetchone()
            if resultado is None:
                continue
            if resultado["insertada"]:
                insertadas += 1
            else:
                actualizadas += 1
        sin_cambios = len(filas) - insertadas - actualizadas
        log.info(
            "pna: %d filas, %d nuevas, %d actualizadas, %d sin cambios",
            len(filas), insertadas, actualizadas, sin_cambios,
        )
        return {
            "encontrados": len(filas),
            "nuevos": insertadas,
            "actualizados": actualizadas,
            "sin_cambios": sin_cambios,
        }

    def nota(self) -> str | None:
        if not self._filas:
            return None
        return f"{self._filas} puertos"

    # ------------------------------------------------------------------ dry-run

    @staticmethod
    def _imprimir_dry_run(filas: list[tuple]) -> None:
        print(f"\n[dry-run] alturas_pna filas={len(filas)}")
        cabecera = ("puerto", "rio", "pais", "registro", "alerta", "evac",
                    "estado_pna", "clasificado", "tendencia")
        print("  " + " ".join(str(c).ljust(12) for c in cabecera))
        for f in filas[:10]:
            registro, alerta, evac = f[10], f[13], f[14]
            clasificado = clasificar_nivel(registro, alerta, evac)
            tend = tendencia(registro, f[11])
            columnas = (f[1], f[2], f[3], registro, alerta, evac,
                        f[15], clasificado, tend)
            print("  " + " ".join(str(c)[:12].ljust(12) for c in columnas))
        if len(filas) > 10:
            print(f"  ... {len(filas) - 10} filas más (no se escriben en dry-run)")


__all__ = [
    "CAMPOS",
    "URL_CAPA",
    "ErrorPna",
    "FuentePna",
    "descargar_alturas",
    "es_pais_brasil",
]
