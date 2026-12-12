"""Fuente ana: telemetria de nivel de rio de ANA Brasil (aguas arriba).

Ver FUENTE.md para el contrato del servicio, la baja anunciada del endpoint
legacy, el agujero del Alto Parana y el porque de la zona horaria.

Decision de diseño (la misma que `sources/clima`): un nivel de rio NO es un
evento ni una observacion, es una serie temporal. Por eso `extraer` devuelve
siempre `[]` y las filas se escriben en `niveles_rio` desde el hook
`persistir_extra(cur, doc)`. En dry-run el runner pasa `cur=None` y aca solo se
imprime lo que se escribiria.

Un `DocumentoCrudo` por estacion (no uno por corrida): asi el XML de cada
estacion se hashea por separado y una que no tuvo lecturas nuevas se saltea sin
arrastrar a las demas.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

import httpx
import yaml

from core.db import DIR_INGEST
from core.modelos import Observacion
from core.calidad import BalanceDescarga
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

ARCHIVO_ESTACIONES = DIR_INGEST / "config" / "estaciones_hidro.yaml"

URL_DATOS = "https://telemetriaws1.ana.gov.br/ServiceANA.asmx/DadosHidrometeorologicos"

TIMEOUT_S = 60.0
REINTENTOS = 1

# El servicio devuelve `DataHora` SIN zona. Se interpreta como hora de Brasilia.
# Brasil no tiene horario de verano desde 2019, asi que el offset es fijo y no
# hace falta zoneinfo. La evidencia de que es UTC-3 y no UTC esta en FUENTE.md
# (seccion "Zona horaria"): si alguna vez se comprueba lo contrario, se cambia
# SOLO esta constante y se reprocesa.
TZ_ANA = timezone(timedelta(hours=-3))

# El servicio nunca devuelve un status HTTP de error: los errores llegan como
# <ErrorTable><Error>...</Error></ErrorTable> dentro de un HTTP 200.
MARCA_SIN_DATOS = "sem dados para esta esta"

SQL_UPSERT = f"""
INSERT INTO niveles_rio (
    codigo_estacion, nombre_estacion, rio, pais,
    nivel_cm, caudal_m3s, lluvia_mm, medido_en, capturado_en, geom
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN},
    CASE WHEN %s::float8 IS NULL OR %s::float8 IS NULL THEN NULL
         ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END
)
ON CONFLICT (codigo_estacion, medido_en) DO UPDATE SET
    nivel_cm     = EXCLUDED.nivel_cm,
    caudal_m3s   = EXCLUDED.caudal_m3s,
    lluvia_mm    = EXCLUDED.lluvia_mm,
    capturado_en = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


class ErrorAna(RuntimeError):
    """Error no recuperable del servicio de ANA."""


class SinDatosAna(RuntimeError):
    """La estacion existe pero no publica telemetria en el periodo pedido.

    No es un fallo nuestro: se loguea, se saltea y la corrida sigue. Ver
    FUENTE.md, "El agujero del Alto Parana".
    """


# --------------------------------------------------------------------- config


def cargar_config(archivo: Path | None = None) -> dict:
    ruta = archivo or ARCHIVO_ESTACIONES
    with ruta.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def estaciones_activas(config: dict) -> list[dict]:
    return [e for e in (config.get("estaciones") or []) if e.get("activa")]


# -------------------------------------------------------------------- descarga


def _texto_error(xml: str) -> str | None:
    """Devuelve el mensaje de <Error> si el XML es un ErrorTable, si no None."""
    try:
        raiz = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ErrorAna(f"ANA devolvio XML invalido: {exc}") from exc
    for nodo in raiz.iter():
        if nodo.tag.split("}")[-1] == "Error":
            return (nodo.text or "").strip()
    return None


def pedir_estacion(codigo: str, desde: date, hasta: date) -> tuple[str, str]:
    """Baja la serie de una estacion. Devuelve (xml_crudo, url).

    `dataInicio` es obligatorio y el formato es dd/mm/yyyy: con el parametro
    vacio el servicio contesta HTTP 200 con un ErrorTable.
    """
    parametros = {
        "codEstacao": codigo,
        "dataInicio": desde.strftime("%d/%m/%Y"),
        "dataFim": hasta.strftime("%d/%m/%Y"),
    }
    url = f"{URL_DATOS}?{httpx.QueryParams(parametros)}"

    ultimo_error: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S) as cliente:
                respuesta = cliente.get(URL_DATOS, params=parametros)
            if respuesta.status_code == 429 or (
                    respuesta.status_code == 503 and respuesta.headers.get("Retry-After")):
                respuesta.raise_for_status()
            if respuesta.status_code >= 500:
                ultimo_error = ErrorAna(f"ANA respondio {respuesta.status_code}")
                log.warning("ANA %s en %s (intento %d)", respuesta.status_code, codigo, intento + 1)
                continue
            if respuesta.status_code >= 400:
                raise ErrorAna(
                    f"ANA respondio {respuesta.status_code} en {codigo}: "
                    f"{(respuesta.text or '')[:300]}"
                )

            error = _texto_error(respuesta.text)
            if error is not None:
                if MARCA_SIN_DATOS in error.lower():
                    raise SinDatosAna(f"{codigo}: {error}")
                raise ErrorAna(f"{codigo}: {error}")
            return respuesta.text, url
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo_error = exc
            log.warning("ANA sin respuesta en %s (intento %d): %s", codigo, intento + 1, exc)

    raise ErrorAna(f"ANA fallo en {codigo} tras {REINTENTOS + 1} intentos: {ultimo_error}")


# ------------------------------------------------------------------- parseo


def _decimal(texto: str | None) -> float | None:
    """'700.00' -> 700.0; vacio o no numerico -> None (campo ausente = null)."""
    if texto is None:
        return None
    texto = texto.strip()
    if not texto:
        return None
    try:
        return float(texto)
    except ValueError:
        return None


def _momento(texto: str) -> datetime:
    """'2026-08-15 18:30:00 ' (hora de Brasilia) -> datetime en UTC."""
    return datetime.strptime(texto.strip(), "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=TZ_ANA
    ).astimezone(timezone.utc)


def parsear_serie(xml: str) -> list[dict]:
    """DataSet de ADO.NET -> lista de mediciones ordenadas de vieja a nueva."""
    raiz = ET.fromstring(xml)
    filas: list[dict] = []
    for nodo in raiz.iter():
        if nodo.tag.split("}")[-1] != "DadosHidrometereologicos":  # sic, typo de ANA
            continue
        campos = {hijo.tag.split("}")[-1]: (hijo.text or "") for hijo in nodo}
        crudo_hora = campos.get("DataHora", "").strip()
        if not crudo_hora:
            continue
        filas.append(
            {
                "codigo": campos.get("CodEstacao", "").strip(),
                "medido_en": _momento(crudo_hora),
                "nivel_cm": _decimal(campos.get("Nivel")),
                "caudal_m3s": _decimal(campos.get("Vazao")),
                "lluvia_mm": _decimal(campos.get("Chuva")),
            }
        )
    filas.sort(key=lambda f: f["medido_en"])
    return filas


# -------------------------------------------------------------------- fuente


class FuenteAna(FuenteBase):
    """Un `DocumentoCrudo` por estacion; sin observaciones, solo `niveles_rio`."""

    requiere_mediciones = True
    clave = "ana"
    itera_corredores = False  # las rutas que anticipa (RN11/12/14) no son c1/c2/c3

    def __init__(self, archivo_config: Path | None = None):
        self.config = cargar_config(archivo_config)
        self.dias_ventana = int(self.config.get("dias_ventana") or 3)
        # Resumen para `nota()`: la caida del servicio legacy tiene que verse en
        # la salud de fuentes sin tener que leer los logs.
        self._ok: list[str] = []
        self._sin_datos: list[str] = []
        self._con_error: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        estaciones = estaciones_activas(self.config)
        if not estaciones:
            raise ErrorAna("no hay estaciones activas en config/estaciones_hidro.yaml")

        hasta = datetime.now(TZ_ANA).date()
        desde = hasta - timedelta(days=self.dias_ventana)

        self.balance_descarga = BalanceDescarga(previstos=len(estaciones))
        for estacion in estaciones:
            codigo = str(estacion["codigo"])
            try:
                crudo, url = pedir_estacion(codigo, desde, hasta)
            except SinDatosAna as exc:
                # La estacion existe pero no publica: no es un fallo de la
                # corrida. Se loguea y se sigue con las demas.
                self.balance_descarga.sin_datos += 1
                self._sin_datos.append(codigo)
                log.warning("ana %s sin datos: %s", codigo, exc)
                continue
            except (ErrorAna, httpx.HTTPStatusError) as exc:
                self.balance_descarga.fallo(exc)
                self._con_error.append(codigo)
                log.exception("ana %s fallo", codigo)
                continue

            self._ok.append(codigo)
            yield DocumentoCrudo(
                url=url,
                contenido_texto=crudo,
                content_type="text/xml",
                id_externo=codigo,
                metadatos={
                    "codigo_estacion": codigo,
                    "nombre_estacion": estacion.get("nombre"),
                    "rio": estacion.get("rio"),
                    "pais": estacion.get("pais") or "BR",
                    "lat": estacion.get("lat"),
                    "lon": estacion.get("lon"),
                    "rutas_afectadas": estacion.get("rutas_afectadas") or [],
                    "propagacion_dias_min": estacion.get("propagacion_dias_min"),
                    "propagacion_dias_max": estacion.get("propagacion_dias_max"),
                    "desde": desde.isoformat(),
                    "hasta": hasta.isoformat(),
                },
            )

        # Si NINGUNA estacion respondio, el servicio se cayo: eso si es un error
        # de corrida y tiene que quedar como tal en `ingestion_runs`. Ver
        # FUENTE.md, "el servicio legacy tiene baja anunciada".
        if not self._ok and self._con_error:
            raise ErrorAna(
                f"ninguna de las {len(self._con_error)} estaciones respondio: "
                "el servicio legacy de ANA puede haber sido dado de baja "
                "(ver ingest/sources/ana/FUENTE.md)"
            )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Un nivel de rio no es un hecho vial reportado: va a `niveles_rio`.

        No hay observacion que crear ni evento que consolidar. Que 700 cm en
        Uruguaiana impliquen algo para la RN14 lo decide el motor de
        probabilidad leyendo la serie, no esta fuente.
        """
        return []

    # ----------------------------------------------------------- persistencia

    def filas(self, doc: DocumentoCrudo) -> list[tuple]:
        """XML crudo -> filas listas para el upsert de `niveles_rio`."""
        if not doc.contenido_texto:
            return []
        meta = doc.metadatos or {}
        codigo = meta.get("codigo_estacion")
        nombre = meta.get("nombre_estacion")
        rio = meta.get("rio")
        pais = meta.get("pais") or "BR"
        lat, lon = meta.get("lat"), meta.get("lon")

        filas: list[tuple] = []
        for m in parsear_serie(doc.contenido_texto):
            # El codigo del YAML manda sobre el del XML: es la identidad con la
            # que se consulta la serie y la que forma la clave.
            filas.append(
                (
                    codigo or m["codigo"], nombre, rio, pais,
                    m["nivel_cm"], m["caudal_m3s"], m["lluvia_mm"], m["medido_en"],
                    lat, lon, lon, lat,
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
            if cur.fetchone()["insertada"]:
                insertadas += 1
        meta = doc.metadatos or {}
        log.info(
            "ana %s (%s) -> %d mediciones (%d nuevas)",
            meta.get("codigo_estacion"), meta.get("nombre_estacion"),
            len(filas), insertadas,
        )
        return {"encontrados": len(filas), "nuevos": insertadas}

    # ------------------------------------------------------------------ cierre

    def nota(self) -> str | None:
        partes = [f"estaciones ok: {len(self._ok)}"]
        if self._sin_datos:
            partes.append(f"sin telemetria: {','.join(self._sin_datos)}")
        if self._con_error:
            partes.append(f"con error: {','.join(self._con_error)}")
        return " — ".join(partes)

    def finalizar(self) -> None:
        log.info(
            "ana: %d estacion(es) ok, %d sin datos, %d con error",
            len(self._ok), len(self._sin_datos), len(self._con_error),
        )

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        momentos = [f[7] for f in filas]
        print(
            f"\n[dry-run] niveles_rio estacion={meta.get('codigo_estacion')} "
            f"({meta.get('nombre_estacion')}) rio={meta.get('rio')} "
            f"filas={len(filas)}"
        )
        if momentos:
            print(f"  rango medido_en (UTC): {momentos[0].isoformat()} .. {momentos[-1].isoformat()}")
        print(f"  {'medido_en (UTC)':<26} {'nivel_cm':>10} {'caudal_m3s':>12} {'lluvia_mm':>10}")
        for fila in filas[-5:]:
            print(f"  {fila[7].isoformat():<26} {str(fila[4]):>10} {str(fila[5]):>12} {str(fila[6]):>10}")
        if len(filas) > 5:
            print(f"  ... {len(filas) - 5} filas mas (no se escriben en dry-run)")
