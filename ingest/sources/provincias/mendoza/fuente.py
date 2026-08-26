"""Fuente Mendoza: parte "ESTADO DE RUTAS DE MENDOZA" de la DPV (PDF fechado).

Ver FUENTE.md para el contrato. Sin LLM: la tabla es estructurada y el
vocabulario de la columna "Estado", aunque es TEXTO LIBRE, es acotado y se
clasifica con regex. El mapeo se midio con `cosecha/recon/mza_vocabulario.py`
sobre 3 partes y se declara PROVISIONAL.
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
from core.restricciones import restriccion_explicita
from core.runner import DocumentoCrudo, FuenteBase

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
PAGINA_REPORTE = "https://www.mendoza.gob.ar/vialidad/reporte/"
PROVINCIA = "Mendoza"

# El portal responde 403 con el UA por defecto del proyecto y 200 con UA de
# navegador (medido el 25/08/2026). El `Referer` va porque es lo que mandaria un
# navegador; NO esta verificado que sea obligatorio -- ver FUENTE.md.
CABECERAS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0 Safari/537.36"
    ),
}

# .../2026/08/100826Act2-Estado-de-Rutas-Provinciales-.pdf
RE_PDF = re.compile(
    r'https?://[^"\'\s]*?/(\d{2})(\d{2})(\d{2})(Act\d+)?-Estado-de-Rutas-Provinciales-\.pdf',
    re.IGNORECASE,
)
# "RP 220 El Sosneado - ...", "RN 143 - De Pareditas...", "Ruta Nacional 40 ..."
RE_RUTA = re.compile(
    r"^\s*(?:R\.?\s?(P|N)\.?|Ruta\s+(Provincial|Nacional))\s*N?[º°]?\s*0*(\d{1,4})\b",
    re.IGNORECASE,
)
# Rutas nombradas DENTRO de la prosa del pie IMPORTANTE.
RE_RUTA_SUELTA = re.compile(r"\bR\.?\s?(P|N)\.?\s*N?[º°]?\s*0*(\d{1,4})\b", re.IGNORECASE)
RE_IMPORTANTE = re.compile(r"IMPORTANTE\.?(.*)$", re.IGNORECASE | re.DOTALL)
RE_CERRADO = re.compile(r"CERRADO[^:]*:(.*)$", re.IGNORECASE | re.DOTALL)

# Leyenda de colores del propio PDF: es la referencia del color, no un hecho.
LEYENDA = {"intransitable", "transitable con precaucion", "transitable con precaución"}


def _norm(celda: str | None) -> str:
    return re.sub(r"\s+", " ", (celda or "").replace("\n", " ")).strip()


def _sin_tildes(texto: str) -> str:
    tabla = str.maketrans("áéíóúÁÉÍÓÚüÜñÑ", "aeiouAEIOUuUnN")
    return texto.translate(tabla).lower()


def ruta_de(texto: str) -> tuple[str, str] | tuple[None, None]:
    """'RP 220 El Sosneado - ...' -> ('RP220', 'provincial'). `None` si no arranca con ruta.

    Exige la ruta AL PRINCIPIO a proposito: `Dique El Carrizal: RP 16 (Luján),
    RP 61 ...` nombra tres rutas y el hecho es del dique, no de ninguna de
    ellas. Ver FUENTE.md.
    """
    m = RE_RUTA.match(_norm(texto))
    if not m:
        return None, None
    letra = (m.group(1) or (m.group(2) or "")[:1]).upper()
    numero = int(m.group(3))
    if letra == "P":
        return f"RP{numero}", "provincial"
    return f"RN{numero}", "nacional"


def fecha_del_nombre(nombre: str) -> tuple[datetime | None, str | None]:
    """'100826Act2-...pdf' -> (2026-08-10 00:00 ART, 'Act2').

    El PDF NO trae sello horario propio (a diferencia de Neuquen). La hora no se
    inventa: queda a medianoche ART y `ActN` viaja aparte. Ver FUENTE.md.
    """
    m = RE_PDF.search(nombre) or re.search(
        r"(\d{2})(\d{2})(\d{2})(Act\d+)?-Estado-de-Rutas-Provinciales-\.pdf",
        nombre,
        re.IGNORECASE,
    )
    if not m:
        return None, None
    dd, mm, yy, act = m.group(1), m.group(2), m.group(3), m.group(4)
    try:
        return datetime(2000 + int(yy), int(mm), int(dd), tzinfo=TZ_ART), act
    except ValueError:
        log.warning("mendoza: fecha fuera de rango en el nombre %r", nombre)
        return None, act


def resolver_pdf(html: str) -> str | None:
    """El href del PDF fechado en la pagina del reporte. `None` si no esta.

    Si hay mas de uno se queda con el mas nuevo por fecha+Act, no con el primero
    del HTML: el orden del markup no es una garantia de nada.
    """
    candidatos = {m.group(0) for m in RE_PDF.finditer(html or "")}
    if not candidatos:
        return None

    def clave(url: str) -> tuple:
        fecha, act = fecha_del_nombre(url)
        return (
            fecha or datetime(1970, 1, 1, tzinfo=TZ_ART),
            int(re.sub(r"\D", "", act or "0") or 0),
        )

    return max(candidatos, key=clave)


def clasificar_estado(texto: str) -> tuple[str, TipoEvento | None, Severidad | None] | None:
    """Familia del texto de la columna "Estado", o `None` si no lo entiende.

    Devuelve `(familia, tipo, severidad)`. `tipo is None` significa "clasificado
    pero sin hecho que reportar" (transitable sin novedad): el tramo desaparece
    del conjunto con novedad y eso es lo que dispara el cierre por snapshot.
    `None` a secas es abstencion: no se inventa un estado que la fuente no dijo.

    EL ESTADO MANDA SOBRE LA CAUSA: `Intransitable por nevadas` es `corte_total`,
    no `nieve_hielo`. Misma regla que `vialidad_neuquen` y `vialidad_cordoba`, y
    no es cosmetica -- el motor fuerza CRITICAL sin pasar por el modelo cuando
    una AUTORIDAD VIAL declara `corte_total`. Ver FUENTE.md.
    """
    t = _sin_tildes(_norm(texto))
    if not t or t.rstrip(".") in {_sin_tildes(x) for x in LEYENDA}:
        return None

    if "intransitable" in t:
        return "intransitable", TipoEvento.CORTE_TOTAL, Severidad.ALTA
    if re.search(r"\bcorte\b|\bcortad|\bcerrad|\bclausurad|no transitar", t):
        return "corte", TipoEvento.CORTE_TOTAL, Severidad.ALTA
    if re.search(r"media calzada|desvio|doble mano|doble sentido", t):
        return "calzada_reducida", TipoEvento.CORTE_PARCIAL, Severidad.MEDIA
    if re.search(r"cadena|4\s?x\s?4", t):
        return "restriccion_vehicular", TipoEvento.RESTRICCION_VEHICULAR, Severidad.MEDIA
    if "precaucion" in t:
        return ("precaucion", *_causa(t))
    if re.search(r"transitable|habilitad|abierta", t):
        return "transitable", None, None
    return None


def _causa(t: str) -> tuple[TipoEvento, Severidad]:
    """Afina el tipo de una PRECAUCION segun lo que el texto dice que la causa."""
    if re.search(r"niev|nevad|hielo|escarcha", t):
        return TipoEvento.NIEVE_HIELO, Severidad.MEDIA
    if re.search(r"agua|crecid|inunda|anega|baden|barro|lluvia", t):
        return TipoEvento.AGUA_SOBRE_CALZADA, Severidad.MEDIA
    if re.search(r"niebla|visibilidad", t):
        return TipoEvento.VISIBILIDAD_REDUCIDA, Severidad.MEDIA
    if re.search(r"viento|zonda", t):
        return TipoEvento.VIENTO_FUERTE, Severidad.MEDIA
    if re.search(r"obra|trabajo|renovacion|repavimenta|construye|equipos", t):
        return TipoEvento.OBRA, Severidad.BAJA
    return TipoEvento.OTRO, Severidad.BAJA


def filas_del_pdf(contenido: bytes) -> tuple[list[dict], datetime | None, dict]:
    """Devuelve (filas, sello del PDF, metricas). El sello es siempre `None`.

    La firma iguala a la de `vialidad_neuquen` a proposito, pero Mendoza NO trae
    sello horario en el documento: la fecha sale del nombre del archivo y se
    resuelve en `descargar`. Si algun dia el PDF trae encabezado con hora, este
    es el lugar donde leerlo, y ese sello manda sobre el nombre.
    """
    filas: list[dict] = []
    paginas = 0
    texto_completo: list[str] = []
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        for pagina in pdf.pages:
            paginas += 1
            texto_completo.append(pagina.extract_text() or "")
            for tabla in pagina.extract_tables() or []:
                for cruda in tabla:
                    fila = _fila(cruda)
                    if fila:
                        filas.append(fila)
    filas += _filas_del_pie("\n".join(texto_completo))
    metricas = {
        "paginas": paginas,
        "filas": len(filas),
        "filas_tabla": sum(1 for f in filas if f["origen"] == "tabla"),
        "filas_atencion": sum(1 for f in filas if f["origen"] == "atencion"),
        "filas_importante": sum(1 for f in filas if f["origen"] == "importante"),
    }
    return filas, None, metricas


def _fila(cruda: list) -> dict | None:
    celdas = [_norm(c) for c in cruda]
    if not celdas or not celdas[0]:
        return None
    con_texto = [c for c in celdas if c]

    # Fila de ATENCION: una sola columna con texto, de la forma "<ruta ...>: <estado>".
    # Las filas de titulo ("ESTADO DE RUTAS DE MENDOZA") caen solas: no arrancan
    # con una ruta y no tienen ":".
    if len(con_texto) == 1:
        cabeza, sep, estado = celdas[0].partition(":")
        if not sep or not estado.strip():
            return None
        ruta, jurisdiccion = ruta_de(cabeza)
        if ruta is None:
            return None
        return {
            "origen": "atencion",
            "ruta": ruta,
            "jurisdiccion": jurisdiccion,
            "tramo": cabeza.strip(),
            "carpeta": "",
            "estado": estado.strip(),
            "observaciones": "",
        }

    if len(celdas) < 4:
        return None
    ruta, jurisdiccion = ruta_de(celdas[0])
    return {
        "origen": "tabla",
        # `ruta` puede venir en None (circuito turistico sin ruta numerada): la
        # fila se conserva para poder CONTARLA, pero no produce observacion.
        "ruta": ruta,
        "jurisdiccion": jurisdiccion,
        "tramo": celdas[0],
        "carpeta": celdas[1],
        "estado": celdas[2],
        "observaciones": celdas[3],
    }


def _filas_del_pie(texto: str) -> list[dict]:
    """Los CERRADO estacionales del pie IMPORTANTE, y NADA MAS de esa prosa.

    El resto del pie ("Malargue: Transitables RP 180, RP 190...") es un conjunto
    sin corte que reportar. Ver FUENTE.md.
    """
    m = RE_IMPORTANTE.search(texto or "")
    if not m:
        return []
    cerrado = RE_CERRADO.search(_norm(m.group(1)))
    if not cerrado:
        return []
    filas = []
    for trozo in cerrado.group(1).split(";"):
        trozo = trozo.strip(" .y")
        if not trozo:
            continue
        r = RE_RUTA_SUELTA.search(trozo)
        if not r:
            # "Circuito al Monumento del Cristo Redentor", "Paso del Carqueque":
            # sin ruta numerada no hay a que tramo colgar el corte.
            continue
        letra, numero = r.group(1).upper(), int(r.group(2))
        filas.append({
            "origen": "importante",
            "ruta": f"RP{numero}" if letra == "P" else f"RN{numero}",
            "jurisdiccion": "provincial" if letra == "P" else "nacional",
            "tramo": trozo,
            "carpeta": "",
            "estado": "Cerrado",
            "observaciones": _norm(m.group(1))[:400],
        })
    return filas


class FuenteVialidadMendoza(FuenteBase):
    """Un `DocumentoCrudo` (el PDF entero) y una `Observacion` por fila con novedad."""

    clave = "vialidad_mendoza"
    # El parte publica el estado COMPLETO de la red que cubre: lo que ya no
    # figura con novedad, se normalizo. Ver FUENTE.md.
    es_snapshot = True
    version_parser = "1"

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        with cliente(self.clave, follow_redirects=True, headers=CABECERAS) as http:
            r = http.get(PAGINA_REPORTE)
            r.raise_for_status()
            url_pdf = resolver_pdf(r.text)
            if not url_pdf:
                # No se inventa una URL: sin href no hay parte que bajar. El
                # runner lo ve como corrida sin documentos, no como parte vacio.
                log.warning("mendoza: la pagina del reporte no trae ningun PDF fechado")
                return
            rp = http.get(url_pdf, headers={"Referer": PAGINA_REPORTE})
            rp.raise_for_status()
            contenido = rp.content

        nombre = url_pdf.rsplit("/", 1)[-1]
        sello, act = fecha_del_nombre(nombre)
        try:
            filas, _, metricas = filas_del_pdf(contenido)
        except Exception:
            # El crudo se guarda igual: un parser roto no puede costarnos el
            # documento (se reprocesa cuando se arregla).
            log.exception("mendoza: no se pudo leer el PDF")
            filas, metricas = [], {}

        sin_ruta = sum(1 for f in filas if f["origen"] == "tabla" and not f["ruta"])
        sin_clasificar = [
            f["estado"] for f in filas
            if f["estado"] and clasificar_estado(f["estado"]) is None
        ]
        con_novedad = sum(
            1 for f in filas
            if f["ruta"] and (clasificar_estado(f["estado"]) or (None, None))[1] is not None
        )
        for estado in sin_clasificar:
            log.info("vialidad_mendoza: estado no reconocido %r", estado)
        log.info(
            "vialidad_mendoza: %d filas, %d con novedad, %d sin ruta numerada, "
            "%d sin clasificar, parte del %s%s",
            len(filas), con_novedad, sin_ruta, len(sin_clasificar),
            sello.date().isoformat() if sello else "(sin fecha)", f" {act}" if act else "",
        )
        yield DocumentoCrudo(
            url=url_pdf,
            contenido_bytes=contenido,
            content_type="application/pdf",
            # `ActN` entra en la identidad: dos actualizaciones del mismo dia son
            # dos documentos distintos.
            id_externo=nombre,
            metadatos={
                **metricas,
                "filas_con_novedad": con_novedad,
                "filas_sin_ruta": sin_ruta,
                "estados_sin_clasificar": sin_clasificar,
                "actualizacion": act,
                # Fecha del NOMBRE del archivo, a medianoche ART: el PDF no trae
                # sello horario y no se inventa uno. Si no se pudo leer, queda
                # None y las observaciones salen sin `publicado_en`.
                "parte_fecha": sello.isoformat() if sello else None,
                "capturado_en": datetime.now(TZ_ART).isoformat(),
            },
        )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_bytes:
            return []
        filas, _, _ = filas_del_pdf(doc.contenido_bytes)
        meta = doc.metadatos or {}
        sello, _act = fecha_del_nombre(doc.id_externo or doc.url or "")
        if sello is None and meta.get("parte_fecha"):
            try:
                sello = datetime.fromisoformat(str(meta["parte_fecha"]))
            except ValueError:
                sello = None
        observaciones = []
        for fila in filas:
            obs = self._observacion(fila, sello)
            if obs is not None:
                observaciones.append(obs)
        return observaciones

    @staticmethod
    def _observacion(fila: dict, sello: datetime | None) -> Observacion | None:
        if not fila["ruta"]:
            # Circuito turistico o destino sin ruta numerada. Adivinar por que
            # camino se llega es el error que ya se pago en Neuquen con
            # `N013 = Paso Icalma`. Ver FUENTE.md.
            return None
        clasificado = clasificar_estado(fila["estado"])
        if clasificado is None:
            return None  # abstencion: la fuente dijo algo que no entendemos
        _familia, tipo, severidad = clasificado
        if tipo is None:
            return None  # transitable sin novedad: no es un hecho que reportar

        texto = " ".join(p for p in (fila["estado"], fila["observaciones"]) if p)
        partes = [p for p in (fila["tramo"], fila["estado"], fila["observaciones"]) if p]
        datos = {
            "tipo": tipo,
            "descripcion_original": " — ".join(partes),
            "ruta": fila["ruta"],
            "jurisdiccion": fila["jurisdiccion"],
            # El parte ubica "de X a Y" POR LUGARES, nunca por progresiva.
            # Deducir un km del nombre de un paraje seria inventarlo.
            "km_desde": None,
            "km_hasta": None,
            "sentido": Sentido.AMBOS,
            "localidad": fila["tramo"] or None,
            "provincia": PROVINCIA,
            "causa": texto or None,
            "publicado_en": sello,
            "vigencia_desde": sello,
            # "CERRADO hasta el verano proximo" NO es una fecha y no se convierte
            # en una. Que sean cierres largos lo maneja la regla de vencimiento:
            # el parte los republica a diario y eso los reafirma.
            "vigencia_hasta": None,
            "naturaleza_ventana": NaturalezaVentana.OBSERVADA,
            "severidad": severidad,
            "extraido_por": ExtraidoPor.REGLA,
            "confianza_extraccion": 0.9,
            "id_externo": f"{fila['origen']}|{fila['ruta']}|{fila['tramo']}",
            "lat": None,
            "lon": None,
        }
        # Tonelaje / cadenas / clase salen del unico extractor determinista del
        # repo; el parser no reimplementa esa logica.
        extraida = restriccion_explicita(texto)
        if extraida is not None:
            if extraida.tonelaje_max_kg is not None:
                datos["restriccion_tonelaje_max_kg"] = extraida.tonelaje_max_kg
            if extraida.cadenas_obligatorias is not None:
                datos["restriccion_cadenas"] = extraida.cadenas_obligatorias
            if extraida.clase_vehiculo is not None:
                datos["restriccion_clase_vehiculo"] = extraida.clase_vehiculo
        return Observacion(**datos)
