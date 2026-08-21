"""Fuente Neuquén: parte diario de transitabilidad de la DPV (PDF en URL fija).

Ver FUENTE.md para el contrato. Sin LLM: la tabla es estructurada y el
vocabulario de transitabilidad es cerrado (T/TCP/TP/I/S-I).
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import pdfplumber

from core.http import cliente
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    Sentido,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
URL = "https://w2.dpvneuquen.gov.ar/ParteDiario.pdf"
PROVINCIA = "Neuquén"

# "Información Actualizada a las 09:30hs. del 21/08/2026"
RE_ENCABEZADO = re.compile(
    r"Actualizada a las\s*(\d{1,2}):(\d{2})\s*hs\.?\s*del\s*(\d{1,2})/(\d{1,2})/(\d{4})",
    re.IGNORECASE,
)
# Código de ruta: P### (provincial) o N### (nacional). Ver FUENTE.md.
RE_CODIGO = re.compile(r"^([PN])\s*0*(\d{1,4})$")

# Leyenda del propio PDF. `S/I` NO entra: es abstención, no estado del camino.
TRANSITABILIDAD = {
    "T": "transitable",
    "TCP": "transitable_con_precaucion",
    "TP": "transitable_pesado",
    "I": "intransitable",
}
SIN_INFORMACION = {"S/I", "SI", "S / I"}


def _norm(celda: str | None) -> str:
    return re.sub(r"\s+", " ", (celda or "").replace("\n", " ")).strip()


def timestamp_del_parte(texto: str) -> datetime | None:
    """El encabezado del PDF, en hora local ART. `None` si no está: no se inventa."""
    m = RE_ENCABEZADO.search(texto or "")
    if not m:
        return None
    hh, mm, dd, mo, yyyy = (int(g) for g in m.groups())
    try:
        return datetime(yyyy, mo, dd, hh, mm, tzinfo=TZ_ART)
    except ValueError:
        log.warning("neuquen: fecha del encabezado fuera de rango: %s", m.group(0))
        return None


def ruta_del_codigo(codigo: str) -> tuple[str, str] | tuple[None, None]:
    """'P002' -> ('RP2', 'provincial'); 'N242' -> ('RN242', 'nacional')."""
    m = RE_CODIGO.match(_norm(codigo).upper())
    if not m:
        return None, None
    letra, numero = m.groups()
    if letra == "P":
        return f"RP{int(numero)}", "provincial"
    return f"RN{int(numero)}", "nacional"


def tipo_y_severidad(codigo: str, observaciones: str) -> tuple[TipoEvento, Severidad]:
    """El TIPO sale del código de transitabilidad; el texto sólo lo afina.

    Nunca al revés: si el parte dice `I`, es intransitable aunque el texto no
    explique por qué. Y si dice `TCP`, no lo convertimos en corte porque el
    texto mencione nieve.
    """
    obs = (observaciones or "").upper()
    if codigo == "I":
        # INTRANSITABLE ES `corte_total`, DIGA LO QUE DIGA LA CAUSA.
        #
        # Es la misma regla que `vialidad_cordoba` (el ESTADO manda; la causa
        # sólo afina cuando el estado es "precaución"), y no es cosmética: el
        # motor fuerza CRITICAL sin pasar por el modelo cuando una AUTORIDAD
        # VIAL declara un tipo de `cierre_confirmado.tipos_cierre_vial`, que es
        # `[corte_total]`. Tipar por la causa hacía que un "I - Acumulacion de
        # nieve y hielo" de la DPV saliera `nieve_hielo` y **no forzara el
        # cierre**: la autoridad decía "no transitar" y el sistema lo trataba
        # como una amenaza más a discutir con una probabilidad.
        #
        # La causa no se pierde: viaja completa en `causa` y en
        # `descripcion_original`.
        return TipoEvento.CORTE_TOTAL, Severidad.ALTA
    if codigo == "TP":
        # "Transitable pesado": la restricción es por tipo de vehículo.
        return TipoEvento.RESTRICCION_VEHICULAR, Severidad.MEDIA
    # TCP y T con novedad.
    if re.search(r"NIEVE|HIELO|ESCARCHA|CADENA", obs):
        return TipoEvento.NIEVE_HIELO, Severidad.MEDIA
    if re.search(r"AGUA|CRECIDA|INUNDA|ANEGA|BADEN", obs):
        return TipoEvento.AGUA_SOBRE_CALZADA, Severidad.MEDIA
    if re.search(r"OBRA|EQUIPO|TRABAJANDO|DESVÍO|DESVIO", obs):
        return TipoEvento.OBRA, Severidad.BAJA
    if re.search(r"VISIBILIDAD|NIEBLA|BANCO DE NIEBLA", obs):
        return TipoEvento.VISIBILIDAD_REDUCIDA, Severidad.MEDIA
    if re.search(r"VIENTO", obs):
        return TipoEvento.VIENTO_FUERTE, Severidad.MEDIA
    return TipoEvento.OTRO, Severidad.BAJA


def filas_del_pdf(contenido: bytes) -> tuple[list[dict], datetime | None, dict]:
    """Devuelve (filas, timestamp del parte, métricas). Una fila por tramo."""
    filas: list[dict] = []
    encabezado: datetime | None = None
    paginas = 0
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        for pagina in pdf.pages:
            paginas += 1
            if encabezado is None:
                encabezado = timestamp_del_parte(pagina.extract_text() or "")
            es_pasos = "Pasos Internacionales" in (pagina.extract_text() or "")
            for tabla in pagina.extract_tables() or []:
                for cruda in tabla:
                    fila = _fila(cruda, es_pasos)
                    if fila:
                        filas.append(fila)
    return filas, encabezado, {"paginas": paginas, "filas": len(filas)}


def _fila(cruda: list, es_pasos: bool) -> dict | None:
    celdas = [_norm(c) for c in cruda]
    if not celdas or not celdas[0]:
        return None
    ruta, jurisdiccion = ruta_del_codigo(celdas[0])
    if ruta is None:
        return None  # encabezado de tabla o fila de continuación
    # La tabla de rutas tiene columna Long.(Km); la de pasos no. Se detecta por
    # posición del código de transitabilidad, no por el número de página, porque
    # el layout del PDF cambió al menos una vez.
    idx = next(
        (i for i, c in enumerate(celdas[1:], 1)
         if c.upper() in TRANSITABILIDAD or c.upper().replace(" ", "") in SIN_INFORMACION),
        None,
    )
    if idx is None:
        return None
    codigo = celdas[idx].upper().replace(" ", "")
    resto = [c for c in celdas[idx + 1:] if c]
    return {
        "codigo_ruta": celdas[0],
        "ruta": ruta,
        "jurisdiccion": jurisdiccion,
        "tramo": celdas[1] if len(celdas) > 1 else "",
        "transitabilidad": codigo,
        "seccion_afectada": resto[0] if len(resto) > 1 else "",
        "observaciones": resto[-1] if resto else "",
        "es_paso": es_pasos,
    }


class FuenteVialidadNeuquen(FuenteBase):
    """Un `DocumentoCrudo` (el PDF entero) y una `Observacion` por tramo con novedad."""

    clave = "vialidad_neuquen"
    # El parte publica el estado COMPLETO de la red que cubre: lo que ya no
    # figura con novedad, se normalizó. Ver FUENTE.md.
    es_snapshot = True
    version_parser = "1"

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        with cliente(self.clave, follow_redirects=True) as http:
            r = http.get(URL)
            r.raise_for_status()
            contenido = r.content
        try:
            filas, sello, metricas = filas_del_pdf(contenido)
        except Exception:
            # El crudo se guarda igual: un parser roto no puede costarnos el
            # documento (se reprocesa cuando se arregla).
            log.exception("neuquen: no se pudo leer el PDF")
            filas, sello, metricas = [], None, {}
        con_novedad = sum(
            1 for f in filas if f["transitabilidad"] in TRANSITABILIDAD
            and f["transitabilidad"] != "T"
        )
        log.info(
            "vialidad_neuquen: %d filas, %d con novedad, parte del %s",
            len(filas), con_novedad, sello.isoformat() if sello else "(sin sello)",
        )
        yield DocumentoCrudo(
            url=URL,
            contenido_bytes=contenido,
            content_type="application/pdf",
            id_externo="ParteDiario.pdf",
            metadatos={
                **metricas,
                "filas_con_novedad": con_novedad,
                # El sello del PROPIO parte, que es lo que importa para el eje
                # `publicado_en`. Si el PDF no lo trae, queda None y las
                # observaciones salen sin `publicado_en`: no se sustituye por
                # `now()`, que sería afirmar una hora de publicación inventada.
                "parte_actualizado_en": sello.isoformat() if sello else None,
                "capturado_en": datetime.now(TZ_ART).isoformat(),
            },
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_bytes:
            return []
        filas, sello_pdf, _ = filas_del_pdf(doc.contenido_bytes)
        meta = doc.metadatos or {}
        sello = sello_pdf
        if sello is None and meta.get("parte_actualizado_en"):
            try:
                sello = datetime.fromisoformat(str(meta["parte_actualizado_en"]))
            except ValueError:
                sello = None
        observaciones = []
        for fila in filas:
            obs = self._observacion(fila, sello)
            if obs is not None:
                observaciones.append(obs)
        return observaciones

    @staticmethod
    def _observacion(fila: dict, sello: datetime | None) -> Observacion | None:  # noqa: C901
        codigo = fila["transitabilidad"]
        if codigo in SIN_INFORMACION:
            # Abstención declarada de la fuente. No es "transitable" ni "cortado".
            return None
        if codigo == "T":
            # Transitable sin novedad: no es un hecho vial que reportar. Que el
            # tramo desaparezca del conjunto con novedad es lo que dispara el
            # cierre por ausencia del snapshot.
            return None
        if codigo not in TRANSITABILIDAD:
            log.info("vialidad_neuquen: transitabilidad no reconocida %r", codigo)
            return None

        observaciones = fila["observaciones"]
        seccion = fila["seccion_afectada"]
        tipo, severidad = tipo_y_severidad(codigo, f"{observaciones} {seccion}")
        partes = [p for p in (fila["tramo"], seccion, observaciones) if p]

        # En la tabla de PASOS la primera columna se titula "Descripción", no
        # "Ruta", y sus códigos NO son todos números de ruta nacional: `N013`
        # (Paso Icalma) daría `RN13`, que no existe en `red_vial` — Icalma se
        # llega por la RP13 de Neuquén. Cuatro de los cinco códigos sí coinciden
        # con la nacional correcta, pero acertar cuatro de cinco no es un mapeo:
        # una ruta equivocada manda el bloqueo a otro camino (es exactamente el
        # 35 % de bloqueos mal ubicados que motivó la guarda de compatibilidad
        # de ruta). Por eso los pasos salen SIN ruta y se identifican por el
        # nombre del paso, que es lo que la fuente sí afirma y lo que la dedup
        # comparte con `pasos_gna`/`pasos_ar`.
        ruta = None if fila["es_paso"] else fila["ruta"]
        jurisdiccion = None if fila["es_paso"] else fila["jurisdiccion"]
        if fila["es_paso"]:
            tipo = (
                TipoEvento.FRONTERA_CERRADA
                if codigo == "I"
                else TipoEvento.FRONTERA_DEMORA
            )
        return Observacion(
            tipo=tipo,
            descripcion_original=" — ".join(partes) or fila["codigo_ruta"],
            ruta=ruta,
            jurisdiccion=jurisdiccion,
            # El PDF trae la LONGITUD del tramo, no su progresiva. Deducir un km
            # del largo sería inventarlo. Ver FUENTE.md.
            km_desde=None,
            km_hasta=None,
            sentido=Sentido.AMBOS,
            localidad=fila["tramo"] or None,
            provincia=PROVINCIA,
            causa=observaciones or None,
            # `publicado_en` = el sello del propio parte. `ocurrido_desde` queda
            # en None: el parte dice el estado de HOY, no cuándo empezó.
            publicado_en=sello,
            vigencia_desde=sello,
            vigencia_hasta=None,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=0.9,
            id_externo=f"{fila['codigo_ruta']}|{fila['tramo']}",
            lat=None,
            lon=None,
        )
