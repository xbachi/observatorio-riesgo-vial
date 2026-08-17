"""Fuente FADEEAC: restricciones a la circulacion de cargas en la Provincia de
Buenos Aires.

FADEEAC (Federacion Argentina de Entidades Empresarias del Autotransporte de
Cargas) republica las restricciones que dicta la Agencia Provincial de
Transporte. Es una fuente **gremial**: no es el emisor oficial (ese es la DVBA,
ver `sources/dvba/`), pero publica temprano y en formato tabular.

Es el tipo de evento que mas mueve la metrica del proyecto: se anuncia con dias
de antelacion, asi que casi todas las observaciones nacen con
`vigencia_desde > now()`.

## Por que el hash incluye `modified`

La pagina es **una sola y se sobreescribe**: no hay historial, ni permalinks por
edicion. Si el `DocumentoCrudo` hasheara solo el HTML, dos publicaciones
distintas con el mismo cuerpo (mismo feriado, otro año; o una correccion que no
cambia las tablas) colapsarian en un unico `raw_documents` y perderiamos la
evolucion de la restriccion. Por eso `contenido_texto` es un JSON que incluye
`modified` / `modified_gmt`: cada version publicada queda como un crudo propio.

Se guarda un JSON **curado** (id, modified, modified_gmt, link, html) y no el
payload entero de WordPress a proposito: el payload trae `_links`, `yoast_head`
y otros campos que cambian solos y generarian crudos nuevos espurios.

## Sin LLM

Las dos tablas son estructuradas y de vocabulario cerrado (fecha, horario,
sentido / ruta, tramo). Las reglas alcanzan y no se gasta ni un token. El HTML
entero queda en el crudo: si alguna vez hace falta el LLM se puede correr
`cli.py reprocess` sin volver a pedirle nada al sitio.

Ver FUENTE.md para el contrato y las decisiones.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx
from selectolax.parser import HTMLParser

from core.geo import normalizar_ruta
from core.modelos import (
    ClaseVehiculo,
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Sentido,
    Severidad,
    TipoEvento,
)
from core.restricciones import restriccion_explicita
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_extremos_en_texto

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

SLUG = "restricciones-a-la-circulacion"
URL_API = f"https://www.fadeeac.org.ar/wp-json/wp/v2/pages?slug={SLUG}"
URL_PUBLICA = f"https://www.fadeeac.org.ar/{SLUG}/"

TIMEOUT_S = 30.0
REINTENTOS = 1
CABECERAS = {"User-Agent": "Mozilla/5.0 (observatorio-riesgo-vial)"}

PROVINCIA = "Buenos Aires"
JURISDICCION = "provincial"
CONFIANZA = 0.85

# Distancia de edicion maxima para aceptar un mes mal escrito ("agsoto").
UMBRAL_DISTANCIA_MES = 2

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11,
    "diciembre": 12,
}

# Variantes legitimas y abreviaturas: se resuelven por tabla, sin fuzzy, para no
# depender de la distancia de edicion en los casos frecuentes.
VARIANTES_MES = {
    "setiembre": 9, "sept": 9, "sep": 9, "set": 9,
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7,
    "ago": 8, "oct": 10, "nov": 11, "dic": 12,
}

_RE_FECHA = re.compile(r"(\d{1,2})\s*de\s+([^\W\d_]+)(?:\s+de\s+(\d{4}))?", re.IGNORECASE)
# Separador de los dos extremos de la celda de tramo ("Desde A hasta B").
_RE_HASTA = re.compile(r"\bhasta\b", re.IGNORECASE)
_RE_HORARIO = re.compile(r"(\d{1,2})[:.](\d{2})\s*(?:a|al|hasta|-|–|—|y)\s*(\d{1,2})[:.](\d{2})")
_RE_TONELADAS = re.compile(
    r"(?:mayor|superior|más|mas)\s+a\s+(\d{1,3}(?:[.,]\d+)?)\s*toneladas?", re.IGNORECASE
)
# La pagina dice a QUE alcanza la restriccion, en su propia oracion:
# "restricciones a la circulacion de vehiculos de **transporte de cargas** de
# peso bruto mayor a 7 toneladas". Se lee del texto y no se cablea: si algun dia
# la pagina deja de decirlo, el campo tiene que quedar en null, no en `pesado`
# por costumbre.
_RE_CARGAS = re.compile(r"transporte de cargas?", re.IGNORECASE)

KG_POR_TONELADA = 1000

CABECERA_TABLA_FECHAS = ("fecha", "horario")
CABECERA_TABLA_RUTAS = ("ruta", "tramo")

SENTIDOS = {
    "ASCENDENTE": Sentido.ASCENDENTE,
    "DESCENDENTE": Sentido.DESCENDENTE,
    "AMBOS": Sentido.AMBOS,
}


class ErrorFadeeac(RuntimeError):
    """La API no respondio o no trae la pagina esperada."""


# --------------------------------------------------------------------------
# Texto
# --------------------------------------------------------------------------


def sin_acentos(texto: str | None) -> str:
    """'Sábado 15 de agsoto' -> 'sabado 15 de agsoto'."""
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return " ".join(plano.split()).lower()


def distancia_edicion(a: str, b: str) -> int:
    """Levenshtein iterativo (sin dependencias nuevas)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previa = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        actual = [i]
        for j, cb in enumerate(b, start=1):
            actual.append(
                min(
                    previa[j] + 1,          # borrar
                    actual[j - 1] + 1,      # insertar
                    previa[j - 1] + (ca != cb),  # sustituir
                )
            )
        previa = actual
    return previa[-1]


def mes_por_nombre(nombre: str | None) -> int | None:
    """Numero de mes tolerando erratas del original. `None` si no se entiende.

    El sitio publica erratas reales ("15 de **agsoto**"), asi que despues del
    match exacto y de la tabla de variantes se prueba distancia de edicion.

    **Regla de minimo unico**: si dos meses empatan en la distancia minima se
    devuelve `None`. Es imprescindible porque `mayo` y `marzo` estan a distancia
    2 entre si: sin esta regla, un `mayo` mal escrito podia terminar en marzo.
    Preferimos una fecha nula (que se registra) antes que una fecha inventada.
    """
    plano = sin_acentos(nombre).strip(". ")
    if not plano:
        return None
    if plano in MESES:
        return MESES[plano]
    if plano in VARIANTES_MES:
        return VARIANTES_MES[plano]

    distancias = [(distancia_edicion(plano, mes), numero) for mes, numero in MESES.items()]
    minima = min(d for d, _ in distancias)
    if minima > UMBRAL_DISTANCIA_MES:
        log.warning("fadeeac: mes ilegible %r (distancia minima %d)", nombre, minima)
        return None
    candidatos = {numero for d, numero in distancias if d == minima}
    if len(candidatos) != 1:
        log.warning("fadeeac: mes ambiguo %r (candidatos %s)", nombre, sorted(candidatos))
        return None
    numero = candidatos.pop()
    log.info("fadeeac: mes con errata %r interpretado como %d", nombre, numero)
    return numero


def anio_probable(dia: int, mes: int, referencia: datetime) -> int:
    """Año de una fecha sin año, derivado de `modified`.

    Se prueban los tres años vecinos de la publicacion y gana el que deja la
    fecha **mas cerca** de ella; si dos empatan en distancia, gana el futuro
    (FADEEAC publica antes del fin de semana largo, no despues).

    Por que asi y no "el año de la referencia, o el siguiente si quedo muy
    atras": esa regla solo miraba hacia adelante y disparaba el salto de año
    apenas la fecha quedaba 30 dias en el pasado. Con la pagina republicada un
    mes y medio despues (que es lo que hace FADEEAC: es UNA sola pagina que se
    sobreescribe), `"Viernes 14 de agosto"` con `modified = 2026-09-20` daba
    **2027-08-14**: 11 meses en el futuro. Eso no es un error cosmetico, es una
    restriccion fantasma con ~8.700 h de anticipacion que sola arruina el
    promedio de la metrica de anticipacion (`primera_vez_visto <
    vigencia_desde`), que es la razon de ser del proyecto.

    Elegir el año mas cercano cubre los dos casos reales sin constantes magicas:
    la pagina que sigue publicada despues del finde largo (se queda en el año
    de la referencia) y el feriado de enero anunciado en diciembre (salta al
    siguiente, porque el 1 de enero del año que viene esta a 12 dias y el de
    este a 353).
    """
    referencia_dia = referencia.date()
    mejor_clave: tuple[int, int] | None = None
    mejor_anio = referencia.year
    for anio in (referencia.year - 1, referencia.year, referencia.year + 1):
        try:
            candidata = date(anio, mes, dia)
        except ValueError:  # 29/02 en año no bisiesto
            continue
        delta = (candidata - referencia_dia).days
        # Menor distancia primero; a igual distancia, el futuro (0 < 1).
        clave = (abs(delta), 0 if delta >= 0 else 1)
        if mejor_clave is None or clave < mejor_clave:
            mejor_clave, mejor_anio = clave, anio
    return mejor_anio


def fecha_de_celda(celda: str | None, referencia: datetime) -> date | None:
    """'Sábado 15 de agsoto' + modified 2026-08-10 -> date(2026, 8, 15).

    `None` si no se entiende: **nunca se inventa una fecha**.
    """
    texto = " ".join((celda or "").split())
    if not texto:
        return None
    m = _RE_FECHA.search(texto)
    if not m:
        log.warning("fadeeac: celda de fecha sin forma reconocible: %r", texto)
        return None
    dia = int(m.group(1))
    mes = mes_por_nombre(m.group(2))
    if mes is None:
        return None
    anio = int(m.group(3)) if m.group(3) else anio_probable(dia, mes, referencia)
    try:
        return date(anio, mes, dia)
    except ValueError:
        log.warning("fadeeac: fecha imposible %r (dia %d, mes %d)", texto, dia, mes)
        return None


def kms_de_tramo(celda: str | None) -> tuple[float | None, float | None]:
    """(km_desde, km_hasta) de una celda «Desde A hasta B», cada km de SU lado.

    La celda de tramo de FADEEAC casi nunca declara los dos extremos en
    kilometros: lo normal es que uno sea un lugar y el otro un mojon.

        RP N.º 11  — «Desde intersección con RP N.º 36 (Pipinas) hasta el
                      Km. 537 (Chapadmalal)»
        AU La Plata — «Desde la Ciudad Autónoma de Buenos Aires hasta el
                      km. 40,5 del Ramal Buenos Aires – Mar del Plata»
        RP N.º 2   — «Desde Km. 40,5 ... hasta el Km 400 (Camet)»

    Con `core.texto.kms_extremos_en_texto` sobre la celda entera, los dos
    primeros daban `min == max` y un tramo de cientos de km quedaba colapsado en
    un punto (verificado en la base: RP11 con `km_desde = km_hasta = 537`). Eso
    no es un dato aproximado, es un dato falso: afirma que la restriccion empieza
    y termina en Chapadmalal cuando arranca en Pipinas, ~400 km antes.

    La celda si dice de que lado esta cada kilometro, asi que se parte por el
    primer «hasta» y se lee cada mitad por separado. Si de un lado no hay ningun
    km, ese extremo queda en `null`: **no se inventa el otro punto** (regla dura
    de CLAUDE.md). El caso con los dos extremos declarados (RP2: 40,5 a 400)
    sigue saliendo igual que antes.
    """
    texto = " ".join((celda or "").split())
    if not texto:
        return None, None

    m = _RE_HASTA.search(texto)
    if m is None:
        # Sin «hasta» la celda no declara dos extremos: lo que haya es un punto
        # suelto y el final queda en null.
        unico, _ = kms_extremos_en_texto(texto)
        return unico, None

    desde, _ = kms_extremos_en_texto(texto[: m.start()])
    _, hasta = kms_extremos_en_texto(texto[m.end() :])
    if desde is not None and hasta is not None and hasta < desde:
        desde, hasta = hasta, desde
    return desde, hasta


def horario_de_celda(celda: str | None) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """'De 18:00 a 23:59' -> ((18, 0), (23, 59)). `None` si no se entiende."""
    texto = " ".join((celda or "").split())
    m = _RE_HORARIO.search(texto)
    if not m:
        return None
    h1, m1, h2, m2 = (int(g) for g in m.groups())
    if not (0 <= h1 <= 23 and 0 <= m1 <= 59 and 0 <= h2 <= 23 and 0 <= m2 <= 59):
        log.warning("fadeeac: horario fuera de rango %r", texto)
        return None
    return (h1, m1), (h2, m2)


def vigencias(
    fecha: date | None, horario: tuple[tuple[int, int], tuple[int, int]] | None
) -> tuple[datetime | None, datetime | None]:
    """Fecha + horario -> (vigencia_desde, vigencia_hasta) en ART.

    Si el fin es menor que el inicio, la ventana cruza la medianoche y el fin
    pasa al dia siguiente. Sin fecha no hay vigencia: (None, None).
    """
    if fecha is None:
        return None, None
    if horario is None:
        # Hay fecha pero no horario: el dia entero, sin inventar horas.
        desde = datetime(fecha.year, fecha.month, fecha.day, 0, 0, tzinfo=TZ_ART)
        return desde, desde + timedelta(days=1) - timedelta(minutes=1)
    (h1, m1), (h2, m2) = horario
    desde = datetime(fecha.year, fecha.month, fecha.day, h1, m1, tzinfo=TZ_ART)
    hasta = datetime(fecha.year, fecha.month, fecha.day, h2, m2, tzinfo=TZ_ART)
    if hasta < desde:
        hasta += timedelta(days=1)
    return desde, hasta


def sentido_de_celda(celda: str | None) -> Sentido:
    """'ASCENDENTE (SALIDA)' -> Sentido.ASCENDENTE. Mapea directo al enum."""
    plano = sin_acentos(celda).upper()
    for clave, sentido in SENTIDOS.items():
        if clave in plano:
            return sentido
    return Sentido.DESCONOCIDO


# --------------------------------------------------------------------------
# Descarga
# --------------------------------------------------------------------------


def bajar_pagina() -> dict:
    """GET a la API de WordPress. Reintenta una vez ante 5xx o timeout."""
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True, headers=CABECERAS) as c:
                respuesta = c.get(URL_API)
            if 400 <= respuesta.status_code < 500:
                raise ErrorFadeeac(
                    f"La API de FADEEAC respondio {respuesta.status_code}: la pagina pudo "
                    f"cambiar de slug o cerrarse. Detalle: {(respuesta.text or '')[:200]}"
                )
            if respuesta.status_code >= 500:
                ultimo = ErrorFadeeac(f"La API de FADEEAC respondio {respuesta.status_code}")
                log.warning("fadeeac %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            datos = respuesta.json()
            if not isinstance(datos, list) or not datos:
                raise ErrorFadeeac(f"La API no devolvio la pagina con slug '{SLUG}'")
            return datos[0]
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("fadeeac sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorFadeeac(f"No se pudo bajar la pagina tras {REINTENTOS + 1} intentos: {ultimo}")


def _fecha_modified(valor: str | None) -> datetime:
    """`modified` de WordPress ('2026-08-10T11:17:01', hora local) -> ART."""
    texto = (valor or "").strip()
    if texto:
        try:
            return datetime.fromisoformat(texto).replace(tzinfo=TZ_ART)
        except ValueError:
            log.warning("fadeeac: `modified` ilegible %r, uso la hora actual", valor)
    return datetime.now(TZ_ART)


# --------------------------------------------------------------------------
# Parseo del HTML
# --------------------------------------------------------------------------


def _filas(tabla) -> list[list[str]]:
    filas: list[list[str]] = []
    for tr in tabla.css("tr"):
        celdas = [" ".join(td.text().split()) for td in tr.css("td, th")]
        if any(celdas):
            filas.append(celdas)
    return filas


def _es_cabecera(fila: list[str], palabras: tuple[str, ...]) -> bool:
    plano = sin_acentos(" ".join(fila))
    return all(palabra in plano for palabra in palabras)


def tablas_de_html(html: str) -> tuple[list[list[str]], list[list[str]]]:
    """(filas de fecha/horario/sentido, filas de ruta/tramo).

    Las tablas se ubican por su **cabecera**, nunca por posicion: si FADEEAC
    agrega una tabla arriba, esto sigue funcionando.
    """
    arbol = HTMLParser(html)
    fechas: list[list[str]] = []
    rutas: list[list[str]] = []
    for tabla in arbol.css("table"):
        filas = _filas(tabla)
        if not filas:
            continue
        cabecera, cuerpo = filas[0], filas[1:]
        if _es_cabecera(cabecera, CABECERA_TABLA_FECHAS):
            fechas.extend(f for f in cuerpo if len(f) >= 2)
        elif _es_cabecera(cabecera, CABECERA_TABLA_RUTAS):
            rutas.extend(f for f in cuerpo if len(f) >= 2)
        else:
            log.warning("fadeeac: tabla con cabecera desconocida %r, la ignoro", cabecera[:3])
    return fechas, rutas


def texto_plano(html: str) -> str:
    return " ".join(HTMLParser(html).text().split())


def excepciones_de_html(html: str) -> list[str]:
    """Los `<li>` de la lista de excepciones por tipo de carga."""
    arbol = HTMLParser(html)
    items = [" ".join(li.text().split()).strip(" ;.") for li in arbol.css("li")]
    return [i for i in items if len(i) > 10]


def umbral_toneladas(html: str) -> float | None:
    """'peso bruto mayor a 7 toneladas' -> 7.0. `None` si no lo dice."""
    m = _RE_TONELADAS.search(texto_plano(html))
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def tonelaje_max_kg(html: str) -> int | None:
    """El mismo umbral que `umbral_toneladas`, en kilogramos enteros.

    El numero sale del texto ("mayor a 7 toneladas"); pasarlo a kilogramos es
    aritmetica sobre un dato declarado, no inferencia. Se guarda en kg porque
    las fuentes mezclan unidades (la DNV publica "40 Tn" y "Máx. 55,50 ton.") y
    un entero en kg las compara sin convertir en cada consulta (migracion 069).

    Sigue yendo tambien a `causa` con su oracion completa: este campo la
    complementa, no la reemplaza.
    """
    toneladas = umbral_toneladas(html)
    if toneladas is None:
        return None
    return round(toneladas * KG_POR_TONELADA)


def clase_vehiculo(html: str) -> ClaseVehiculo | None:
    """`PESADO` si la pagina dice que restringe el transporte de cargas.

    `None` si no lo dice: preferimos el campo vacio antes que una clase elegida
    por nosotros (regla dura del proyecto).
    """
    if _RE_CARGAS.search(texto_plano(html)):
        return ClaseVehiculo.PESADO
    return None


def _completar_restriccion(
    html: str, tonelaje_kg: int | None, clase: ClaseVehiculo | None
) -> tuple[int | None, bool | None, ClaseVehiculo | None]:
    """Cruza `tonelaje_max_kg`/`clase_vehiculo` (de arriba, calibradas sobre la
    oracion exacta de esta pagina) con el extractor generico de
    `core.restricciones`, que corre sobre el mismo texto plano con un
    vocabulario mas amplio.

    - **Tonelaje**: se queda con el MAS ESTRICTO (el menor de los dos), no con
      el que se calculo primero. Si la pagina alguna vez declarara dos cifras
      (un umbral general y una excepcion mas dura, por ejemplo) la lectura
      correcta es la mas restrictiva, no la que escaneo antes el codigo.
    - **Cadenas**: FADEEAC restringe cargas en la Costa Atlantica, no pasos
      cordilleranos, y no tiene calculo propio; se toma lo que diga el
      generico tal cual.
    - **Clase**: `clase_vehiculo()` ya cubre el caso real de esta fuente; el
      generico solo rellena si quedo en `None`, nunca lo pisa (mismo criterio
      de "no pisar lo ya extraido" que el resto de los consumidores).
    """
    extraida = restriccion_explicita(texto_plano(html))
    if extraida is None:
        return tonelaje_kg, None, clase
    if extraida.tonelaje_max_kg is not None:
        tonelaje_kg = (
            extraida.tonelaje_max_kg
            if tonelaje_kg is None
            else min(tonelaje_kg, extraida.tonelaje_max_kg)
        )
    if clase is None:
        clase = extraida.clase_vehiculo
    return tonelaje_kg, extraida.cadenas_obligatorias, clase


# --------------------------------------------------------------------------
# Fuente
# --------------------------------------------------------------------------


@dataclass
class _Ventana:
    """Una fila de la tabla de fechas: cuando y en que sentido."""

    celda_fecha: str
    celda_horario: str
    celda_sentido: str
    desde: datetime | None
    hasta: datetime | None
    sentido: Sentido


class FuenteFadeeac(FuenteBase):
    """Un `DocumentoCrudo` por version publicada; una `Observacion` por
    (ventana horaria x ruta)."""

    clave = "fadeeac"
    itera_corredores = False  # la pagina es unica, no depende del corredor

    def __init__(self):
        self._resumenes: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        pagina = bajar_pagina()
        html = ((pagina.get("content") or {}).get("rendered")) or ""
        # `modified` viaja DENTRO del contenido hasheado a proposito (ver el
        # docstring del modulo): la pagina se sobreescribe y sin esto cada
        # version nueva con el mismo cuerpo colapsaria en el mismo crudo.
        curado = {
            "id": pagina.get("id"),
            "modified": pagina.get("modified"),
            "modified_gmt": pagina.get("modified_gmt"),
            "link": pagina.get("link") or URL_PUBLICA,
            "html": html,
        }
        fechas, rutas = tablas_de_html(html)
        log.info(
            "fadeeac: pagina %s modificada %s, %d filas de fecha y %d de ruta",
            curado["id"], curado["modified"], len(fechas), len(rutas),
        )
        yield DocumentoCrudo(
            url=URL_API,
            contenido_texto=json.dumps(curado, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            id_externo=f"{curado['id']}@{curado['modified']}",
            metadatos={
                "modified": curado["modified"],
                "modified_gmt": curado["modified_gmt"],
                "filas_fecha": len(fechas),
                "filas_ruta": len(rutas),
                "link": curado["link"],
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        curado = json.loads(doc.contenido_texto)
        html = curado.get("html") or ""
        modified = _fecha_modified(curado.get("modified"))

        fechas, rutas = tablas_de_html(html)
        if not fechas or not rutas:
            log.warning(
                "fadeeac: faltan tablas (fechas=%d, rutas=%d): no se generan observaciones",
                len(fechas), len(rutas),
            )
            self._resumenes.append(
                f"Sin observaciones: {len(fechas)} filas de fecha y {len(rutas)} de ruta."
            )
            return []

        toneladas = umbral_toneladas(html)
        excepciones = excepciones_de_html(html)
        causa = self._causa(toneladas, excepciones)
        # El mismo umbral y la misma clase que ya iban dentro de `causa`, ahora
        # tambien en columnas consultables (migracion 069). `causa` no cambia.
        tonelaje_kg = tonelaje_max_kg(html)
        clase = clase_vehiculo(html)
        # Red de resguardo generica (`core/restricciones.py`): cruza lo de
        # arriba con un vocabulario mas amplio, se queda con el tonelaje MAS
        # ESTRICTO y aporta cadenas/clase solo si quedaron vacias.
        tonelaje_kg, cadenas, clase = _completar_restriccion(html, tonelaje_kg, clase)

        ventanas: list[_Ventana] = []
        sin_fecha = 0
        for fila in fechas:
            celda_fecha, celda_horario = fila[0], fila[1]
            celda_sentido = fila[2] if len(fila) > 2 else ""
            fecha = fecha_de_celda(celda_fecha, modified)
            if fecha is None:
                sin_fecha += 1
            desde, hasta = vigencias(fecha, horario_de_celda(celda_horario))
            ventanas.append(
                _Ventana(
                    celda_fecha=celda_fecha,
                    celda_horario=celda_horario,
                    celda_sentido=celda_sentido,
                    desde=desde,
                    hasta=hasta,
                    sentido=sentido_de_celda(celda_sentido),
                )
            )

        observaciones = [
            self._observacion(
                ventana, fila_ruta, curado, causa, modified, tonelaje_kg, clase, cadenas
            )
            for ventana in ventanas
            for fila_ruta in rutas
        ]

        futuras = sum(1 for o in observaciones if o.vigencia_desde and o.vigencia_desde > modified)
        resumen = (
            f"{len(ventanas)} ventanas x {len(rutas)} rutas = {len(observaciones)} "
            f"observaciones ({futuras} con vigencia posterior a la publicacion); "
            f"umbral {toneladas or '?'} t, {len(excepciones)} excepciones"
        )
        if sin_fecha:
            resumen += f"; {sin_fecha} filas con fecha ilegible (vigencia nula)"
        log.info("fadeeac: %s", resumen)
        self._resumenes.append(resumen)
        return observaciones

    def nota(self) -> str | None:
        return " | ".join(self._resumenes) if self._resumenes else None

    @staticmethod
    def _causa(toneladas: float | None, excepciones: list[str]) -> str:
        """El umbral y las excepciones NO se pierden: para una flota, saber que
        transporta una carga exceptuada cambia toda la decision."""
        partes = []
        if toneladas is not None:
            partes.append(
                f"Restriccion a vehiculos de transporte de cargas de peso bruto "
                f"mayor a {toneladas:g} toneladas"
            )
        else:
            partes.append("Restriccion a vehiculos de transporte de cargas")
        if excepciones:
            partes.append("Excepciones: " + "; ".join(excepciones))
        return ". ".join(partes)

    def _observacion(
        self,
        ventana: _Ventana,
        fila_ruta: list[str],
        curado: dict,
        causa: str,
        publicado_en: datetime,
        tonelaje_kg: int | None,
        clase: ClaseVehiculo | None,
        cadenas: bool | None,
    ) -> Observacion:
        celda_ruta, celda_tramo = fila_ruta[0], fila_ruta[1]
        ruta = normalizar_ruta(celda_ruta)
        # Los km salen de la celda `tramo` o no salen (regla dura del proyecto),
        # y cada uno del lado que la celda le asigna (ver `kms_de_tramo`).
        km_desde, km_hasta = kms_de_tramo(celda_tramo)

        descripcion = (
            f"{celda_ruta} — {celda_tramo} | {ventana.celda_fecha}, "
            f"{ventana.celda_horario}, {ventana.celda_sentido}".strip(" ,|")
        )
        clave_fecha = ventana.desde.date().isoformat() if ventana.desde else ventana.celda_fecha

        return Observacion(
            tipo=TipoEvento.RESTRICCION_VEHICULAR,
            descripcion_original=descripcion,
            ruta=ruta,
            jurisdiccion=JURISDICCION,
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=ventana.sentido,
            localidad=None,
            provincia=PROVINCIA,
            causa=causa,
            # `vigencia_*` queda por compatibilidad con el dashboard; los ejes
            # buenos son los de abajo (ver 022_ejes_temporales.sql).
            vigencia_desde=ventana.desde,
            vigencia_hasta=ventana.hasta,
            # La ventana de la restriccion: cuando VA A pasar el fenomeno.
            ocurrido_desde=ventana.desde,
            ocurrido_hasta=ventana.hasta,
            # Cuando lo publico FADEEAC (el `modified` de WordPress), que es lo
            # que permite medir la anticipacion real.
            publicado_en=publicado_en,
            # Es el caso `anunciada` por definicion: la ventana la fija la
            # Agencia Provincial de Transporte de antemano, no es un pronostico
            # ni un hecho ya observado.
            naturaleza_ventana=NaturalezaVentana.ANUNCIADA,
            severidad=Severidad.MEDIA,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=f"{curado.get('modified')}|{clave_fecha}|{ruta}|{ventana.sentido}",
            # La pagina no publica coordenadas; la geometria la deriva el dedup
            # de `mojones_km` cuando hay ruta + km.
            lat=None,
            lon=None,
            # Lo que la pagina declara explicitamente, estructurado (069). El
            # respaldo textual completo sigue en `causa`. `tonelaje_kg` y
            # `clase` ya vienen cruzados con `core.restricciones` en
            # `_completar_restriccion` (mas estricto para el tonelaje, solo
            # relleno para la clase). FADEEAC casi nunca habla de cadenas
            # (restringe cargas en rutas de la Costa Atlantica, no pasos
            # cordilleranos): `cadenas` queda en None salvo que el generico
            # encuentre una mencion explicita, que sigue significando "la
            # fuente no dice nada" y no "no se exigen".
            restriccion_tonelaje_max_kg=tonelaje_kg,
            restriccion_clase_vehiculo=clase,
            restriccion_cadenas=cadenas,
        )
