"""Fuente San Juan: parte de rutas de la DPV (HTML por fecha).

Ver FUENTE.md. Sin LLM: el vocabulario de estados se midio sobre 22 partes y es
un conjunto chico y cerrado.
"""

from __future__ import annotations

import html as _html
import logging
import os
import re
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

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
BASE = "https://sisanjuan.gob.ar"
INDICE = f"{BASE}/23-servicios/parte-de-rutas"
PROVINCIA = "San Juan"

RE_LINK = re.compile(r'href="(/23-parte-de-rutas/(\d{4})-(\d{2})-(\d{2})/[^"]+)"')
RE_CUERPO = re.compile(r'<div class="itemFullText">(.*?)</div>', re.S)
# "Jueves, 06 Agosto 2026 08:34"
RE_PUBLICADO = re.compile(
    r"(\d{1,2})\s+(Enero|Febrero|Marzo|Abril|Mayo|Junio|Julio|Agosto|Septiembre|Octubre|"
    r"Noviembre|Diciembre)\s+(\d{4})\s+(\d{1,2}):(\d{2})", re.IGNORECASE)
MESES = {m: i for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}

# Una linea de ruta empieza con el codigo. Se acepta RP/RN con o sin puntos.
RE_RUTA = re.compile(r"\b(R\.?\s?[PN]\.?)\s*N?[º°]?\s*(\d{1,4})\b", re.IGNORECASE)

# Vocabulario MEDIDO sobre 22 partes (cosecha/recon/sj_vocab.py). El orden
# importa: "corte parcial" se chequea antes que "transitable", porque el parte
# escribe "Corte parcial. Transitable con precaucion por tareas de..." y quedarse
# con el segundo perderia el corte.
RE_INTRANSITABLE = re.compile(r"\bintransitab", re.IGNORECASE)
# `media calzada` (se cierra la mitad del ancho) y `transitable HASTA <punto>`
# (mas alla no se pasa) son cortes parciales dichos con otras palabras. No es
# inferencia: es lo que la linea afirma. Las tres variantes salieron de
# `cosecha/recon/sj_faltantes.py` sobre 100 partes.
RE_CORTE_PARCIAL = re.compile(
    r"\bcorte\s+parcial|\bcortad[oa]\s+parcial|\bmedia\s+calzada|\btransitable\s+hasta\b",
    re.IGNORECASE)
RE_CORTE_TOTAL = re.compile(r"\bcorte\s+total|\bcerrad[oa]\s+al\s+tr[aá]nsito", re.IGNORECASE)
# `transitableS` (plural) y "con MUCHA precaucion" son variantes reales del
# parte, medidas con `cosecha/recon/sj_faltantes.py`: sin el plural y sin el
# adverbio intermedio se perdian lineas que SI declaran estado.
RE_PRECAUCION = re.compile(r"\btransitables?\s+con\s+(?:\w+\s+)?precauci", re.IGNORECASE)
# Muchas lineas nombran la ruta y el tramo y cierran con "Equipos trabajando."
# SIN palabra de estado. Eso no es un estado ausente que haya que adivinar: la
# fuente esta afirmando que hay OBRA, y el encabezado del propio parte pide
# "circular con precaucion ante la presencia de equipos trabajando". Se emite
# como obra de severidad baja, que es lo que dice, y NO se le inventa una
# transitabilidad.
RE_OBRA_SOLA = re.compile(
    r"\bequipos?\s+(trabajando|operando)|\ben\s+obra\b|\bpersonal\s+que\s+trabaja|"
    r"\bpersonal\s+trabajando", re.IGNORECASE)

# Lineas que NO son un hecho sobre una ruta identificada. Ver FUENTE.md.
RE_RESUMEN = re.compile(r"^\s*estado\s+general\s*:", re.IGNORECASE)
RE_RESTO = re.compile(r"\bel\s+resto\s+de\s+las\s+rutas", re.IGNORECASE)
RE_DESVIO = re.compile(r"^\s*desv[ií]o", re.IGNORECASE)
RE_CABECERA = re.compile(r"Direcci[oó]n Provincial de Vialidad.*informa", re.IGNORECASE)


def _texto(fragmento: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", fragmento))).strip()


def publicado_de(pagina: str) -> datetime | None:
    """'Jueves, 06 Agosto 2026 08:34' -> datetime ART. `None` si no esta: no se inventa."""
    m = RE_PUBLICADO.search(re.sub(r"<[^>]+>", " ", pagina))
    if not m:
        return None
    dia, mes, anio, hora, minuto = m.groups()
    numero = MESES.get(mes.lower())
    if not numero:
        return None
    try:
        return datetime(int(anio), numero, int(dia), int(hora), int(minuto), tzinfo=TZ_ART)
    except ValueError:
        return None


# En los partes de 2026-02 y anteriores, VARIAS rutas viajan dentro de un mismo
# `<li>`, separadas por `<br /> • `. Sin partir por ahi, el parser se queda con
# la primera y tira el resto en silencio: medido en el parte del 24/02/2026, el
# cuerpo nombra 22 rutas y se extraian 6. Un parser que pierde dos tercios y no
# avisa es peor que uno que falla.
RE_SEPARADOR = re.compile(r"<br\s*/?>|(?<![\w])[•·]\s")


def bloques(cuerpo: str) -> list[dict]:
    """Parte el cuerpo en bloques: departamento actual + una entrada por ruta.

    Los fragmentos que empiezan con "Desvio:" se pegan a la entrada anterior en
    vez de generar una propia: un desvio no es un hecho vial nuevo, es parte del
    mismo corte.
    """
    entradas: list[dict] = []
    departamento: str | None = None
    fragmentos: list[str] = []
    for etiqueta, contenido in re.findall(r"<(p|li)\b[^>]*>(.*?)</\1>", cuerpo, re.S):
        fragmentos.extend(RE_SEPARADOR.split(contenido))
    for contenido in fragmentos:
        if contenido is None:
            continue
        texto = _texto(contenido)
        if not texto or RE_CABECERA.search(texto):
            continue
        if RE_DESVIO.match(texto):
            if entradas:
                entradas[-1]["desvio"] = texto
            continue
        if RE_RESUMEN.match(texto) or RE_RESTO.search(texto):
            # Resumen por departamento o afirmacion sobre un conjunto sin
            # enumerar. Ninguno de los dos nombra una ruta concreta.
            continue
        if not RE_RUTA.search(texto):
            # Sin codigo de ruta y corto ⇒ es el nombre del departamento.
            if len(texto) <= 60:
                departamento = texto
            continue
        entradas.append({"departamento": departamento, "texto": texto, "desvio": None})
    return entradas


def ruta_de(texto: str) -> str | None:
    """Primera ruta nombrada en la entrada: es el sujeto de la linea."""
    m = RE_RUTA.search(texto)
    if not m:
        return None
    prefijo = re.sub(r"[.\s]", "", m.group(1)).upper()
    return f"{prefijo}{int(m.group(2))}"


def tipo_y_severidad(texto: str) -> tuple[TipoEvento, Severidad] | None:
    """`None` cuando el texto no dice NADA del estado: no se asume 'transitable'."""
    if RE_INTRANSITABLE.search(texto) or RE_CORTE_TOTAL.search(texto):
        # `Intransitable` es `corte_total` sin importar la causa, y se devuelve
        # ACA sin dejar que el texto lo re-tipe mas abajo. Misma regla que
        # `vialidad_cordoba`, Neuquen y Santa Cruz: el estado que declara la
        # autoridad manda; la causa solo afina los estados de precaucion.
        # El motor fuerza CRITICAL cuando una AUTORIDAD VIAL declara
        # `corte_total` (`cierre_confirmado.tipos_cierre_vial`), asi que tipar
        # un "Intransitable por hundimiento de losa" como otra cosa le sacaba al
        # cierre su efecto. La causa queda completa en `causa`.
        return TipoEvento.CORTE_TOTAL, Severidad.ALTA
    elif RE_CORTE_PARCIAL.search(texto):
        base, severidad = TipoEvento.CORTE_PARCIAL, Severidad.MEDIA
    elif RE_PRECAUCION.search(texto):
        base, severidad = TipoEvento.OTRO, Severidad.BAJA
    elif RE_OBRA_SOLA.search(texto):
        return (TipoEvento.OBRA, Severidad.BAJA)
    else:
        return None

    t = texto.upper()
    if re.search(r"NIEVE|HIELO|ESCARCHA", t):
        return (TipoEvento.NIEVE_HIELO, severidad)
    if re.search(r"AGUA|CRECIDA|ANEGA|BADEN|ARRASTRE|ALUVI", t):
        return (TipoEvento.AGUA_SOBRE_CALZADA, severidad)
    if base is TipoEvento.OTRO and re.search(r"EQUIPO|TRABAJANDO|REPAVIMENT|OBRA|BACHEO", t):
        return (TipoEvento.OBRA, severidad)
    return (base, severidad)


class FuenteVialidadSanJuan(FuenteBase):
    """Un `DocumentoCrudo` por parte y una `Observacion` por ruta con novedad."""

    clave = "vialidad_san_juan"
    es_snapshot = True
    version_parser = "1"

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cuantos = max(1, int(os.getenv("PARTE_SJ_BACKFILL", "1")))
        with cliente(self.clave, follow_redirects=True) as http:
            urls: list[tuple[str, str]] = []
            inicio = 0
            vistos: set[str] = set()
            while len(urls) < cuantos and inicio <= 400:
                r = http.get(INDICE, params={"start": inicio} if inicio else None)
                r.raise_for_status()
                nuevos = [
                    (ruta, f"{a}-{m}-{d}")
                    for ruta, a, m, d in RE_LINK.findall(r.text)
                    if ruta not in vistos and not vistos.add(ruta)
                ]
                if not nuevos:
                    break
                urls.extend(sorted(nuevos, key=lambda x: x[1], reverse=True))
                inicio += 10
            urls = sorted(set(urls), key=lambda x: x[1], reverse=True)[:cuantos]
            if not urls:
                log.warning("san_juan: el indice no devolvio ningun parte")
                return
            for ruta, fecha in urls:
                pagina = http.get(BASE + ruta)
                if pagina.status_code != 200:
                    log.warning("san_juan: %s devolvio %s", ruta, pagina.status_code)
                    continue
                cuerpo = RE_CUERPO.search(pagina.text)
                if not cuerpo:
                    log.warning("san_juan: %s sin itemFullText", ruta)
                sello = publicado_de(pagina.text)
                entradas = bloques(cuerpo.group(1)) if cuerpo else []
                log.info("vialidad_san_juan: parte %s, %d entradas de ruta", fecha, len(entradas))
                yield DocumentoCrudo(
                    url=BASE + ruta,
                    contenido_texto=pagina.text,
                    content_type="text/html",
                    id_externo=ruta,
                    metadatos={
                        "fecha_parte": fecha,
                        "entradas": len(entradas),
                        "publicado_en": sello.isoformat() if sello else None,
                        "capturado_en": datetime.now(TZ_ART).isoformat(),
                    },
                )

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        cuerpo = RE_CUERPO.search(doc.contenido_texto)
        if not cuerpo:
            return []
        sello = publicado_de(doc.contenido_texto)
        if sello is None:
            crudo = (doc.metadatos or {}).get("publicado_en")
            if crudo:
                try:
                    sello = datetime.fromisoformat(str(crudo))
                except ValueError:
                    sello = None
        observaciones = []
        for entrada in bloques(cuerpo.group(1)):
            obs = self._observacion(entrada, sello)
            if obs is not None:
                observaciones.append(obs)
        return observaciones

    @staticmethod
    def _observacion(entrada: dict, sello: datetime | None) -> Observacion | None:
        texto = entrada["texto"]
        ruta = ruta_de(texto)
        if not ruta:
            return None
        clasificado = tipo_y_severidad(texto)
        if clasificado is None:
            # La linea nombra una ruta pero no dice nada del estado (p. ej. una
            # ruta citada solo como referencia geografica). No se asume nada.
            log.info("vialidad_san_juan: sin estado reconocible en %r", texto[:70])
            return None
        tipo, severidad = clasificado
        completo = texto if not entrada["desvio"] else f"{texto} {entrada['desvio']}"
        # La causa es lo que sigue al estado; si no se puede aislar, va el texto
        # entero antes que un recorte inventado.
        causa = re.sub(r"^.*?(intransitable|corte parcial|corte total|con precauci[oó]n)\.?\s*",
                       "", texto, flags=re.IGNORECASE) or None
        return Observacion(
            tipo=tipo,
            descripcion_original=completo,
            ruta=ruta,
            jurisdiccion="provincial" if ruta.startswith("RP") else "nacional",
            # El parte ubica por interseccion y calle, nunca por progresiva.
            km_desde=None,
            km_hasta=None,
            sentido=Sentido.AMBOS,
            localidad=entrada["departamento"],
            provincia=PROVINCIA,
            causa=(causa or "").strip() or None,
            publicado_en=sello,
            vigencia_desde=sello,
            vigencia_hasta=None,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=0.85,
            id_externo=f"{ruta}|{(entrada['departamento'] or '')[:40]}|{texto[:60]}",
            lat=None,
            lon=None,
        )
