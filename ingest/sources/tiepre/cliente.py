"""Descarga del archivo horario `tiepre` del SMN.

Está separado de `fuente.py` porque lo usa también
`construir_estaciones.py`, que corre a mano.

LA TRAMPA (verificada el 2026-08-16, y la razón por la que esta fuente hay que
tratarla con cuidado): **el servidor contesta HTTP 200 con el cuerpo
`El archivo no existe.` cuando el archivo no está.** No 404, no 500: 200, con
`Content-Type: text/plain`, 45 bytes. Un cliente que sólo mire
`raise_for_status()` guarda ese texto como si fuera un día de observaciones y
lo hashea distinto cada vez que cambia el nombre pedido, así que ni siquiera se
repite. `_validar` lo corta acá.

Y pasa seguido, no es teórico: el archivo del día ANTERIOR ya devuelve eso.
Verificado el 2026-08-16 a las 00:22 ART: `tiepre20260815.txt` (el de ayer, de
hace media hora) ya respondía `El archivo no existe.`. No hay backfill de
ningún tipo.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

URL_DIRECTA = "https://ssl.smn.gob.ar/dpd/descarga_opendata.php"
URL_ZIP = "https://ssl.smn.gob.ar/dpd/zipopendata.php?dato=tiepre"

TIMEOUT_S = 60.0
REINTENTOS = 1

# Encoding del archivo. Confirmado por el propio servidor
# (`Content-Type: text/plain;charset=iso-8859-1`) y por el contenido: "Bahía
# Blanca", "Benito Juárez", "polvo en suspensión". Leerlo como UTF-8 revienta.
ENCODING = "latin-1"

# El cuerpo del "error con HTTP 200". Se compara sin acentos ni mayúsculas
# porque es un mensaje del servidor y no un contrato: alcanza con que arranque
# con el nombre del archivo pedido y traiga esta frase.
MARCA_NO_EXISTE = "el archivo no existe"

# Piso de tamaño razonable. El archivo completo pesa ~11,5 kB con 121
# estaciones; ~90 bytes por línea. Con menos de 1 kB (≈11 estaciones) algo está
# mal aunque el contenido parezca CSV, y conviene fallar la corrida antes de
# escribir una foto mutilada del país.
BYTES_MINIMOS = 1024


class ErrorTiepre(RuntimeError):
    """El SMN no devolvió un archivo `tiepre` usable."""


def nombre_archivo(momento: datetime | None = None) -> str:
    """`observaciones/tiepreYYYYMMDD.txt` para la fecha ART del momento dado.

    La fecha es la ART, no la UTC: entre las 21:00 y las 00:00 ART ya es otro
    día en UTC y pedir el archivo de mañana devuelve `El archivo no existe.`.
    """
    ahora = (momento or datetime.now(TZ_ART)).astimezone(TZ_ART)
    return f"observaciones/tiepre{ahora:%Y%m%d}.txt"


def _validar(texto: str) -> str:
    plano = texto.strip()
    if MARCA_NO_EXISTE in plano.lower():
        raise ErrorTiepre(
            f"el SMN devolvió HTTP 200 con el cuerpo de error: {plano[:120]!r}"
        )
    if len(plano.encode(ENCODING, "replace")) < BYTES_MINIMOS:
        raise ErrorTiepre(
            f"respuesta demasiado corta ({len(plano)} caracteres): no parece el archivo"
        )
    if ";" not in plano.splitlines()[0]:
        raise ErrorTiepre(f"la primera línea no tiene separadores: {plano[:120]!r}")
    return plano


def _pedir(cliente: httpx.Client, url: str, params: dict | None = None) -> httpx.Response:
    respuesta = cliente.get(url, params=params)
    respuesta.raise_for_status()
    return respuesta


def _por_zip(cliente: httpx.Client) -> tuple[str, str]:
    """Camino alternativo: el ZIP con `estado_tiempo<YYYYMMDD>.txt` adentro.

    Es el MISMO contenido que la descarga directa (verificado), pero se sirve
    por otra ruta del servidor. Sirve de respaldo cuando la directa falla, no
    de fuente distinta: si el SMN todavía no publicó el archivo del día, los
    dos caminos fallan igual.
    """
    respuesta = _pedir(cliente, URL_ZIP)
    with zipfile.ZipFile(io.BytesIO(respuesta.content)) as z:
        nombres = [n for n in z.namelist() if n.lower().endswith(".txt")]
        if not nombres:
            raise ErrorTiepre(f"el ZIP no trae ningún .txt: {z.namelist()}")
        crudo = z.read(nombres[0]).decode(ENCODING)
    return _validar(crudo), f"{URL_ZIP} ({nombres[0]})"


def descargar_tiepre(momento: datetime | None = None) -> tuple[str, str]:
    """Devuelve `(texto, url)` del archivo horario. Levanta `ErrorTiepre`.

    Primero la descarga directa (más barata y con la fecha explícita); si
    falla, el ZIP. Los dos pasan por `_validar`.
    """
    archivo = nombre_archivo(momento)
    ultimo: Exception | None = None
    with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as cliente:
        for intento in range(REINTENTOS + 1):
            try:
                respuesta = _pedir(cliente, URL_DIRECTA, {"file": archivo})
                texto = respuesta.content.decode(ENCODING)
                url = f"{URL_DIRECTA}?file={archivo}"
                return _validar(texto), url
            except (ErrorTiepre, httpx.HTTPError) as exc:
                ultimo = exc
                log.warning("tiepre directo falló (intento %d): %s", intento + 1, exc)
        try:
            log.info("tiepre: se intenta el ZIP como respaldo")
            return _por_zip(cliente)
        except (ErrorTiepre, httpx.HTTPError, zipfile.BadZipFile) as exc:
            raise ErrorTiepre(
                f"no se pudo bajar tiepre ni directo ni por ZIP. Directo: {ultimo}. ZIP: {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Fechas del archivo
# ---------------------------------------------------------------------------
# El archivo trae la fecha en castellano y en minúsculas: `16-agosto-2026`.
MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

PATRON_FECHA = re.compile(r"^(\d{1,2})-([a-záéíóúñ]+)-(\d{4})$", re.IGNORECASE)


def parsear_momento(fecha: str, hora: str) -> datetime:
    """`('16-agosto-2026', '21:00')` -> datetime con tz ART.

    El archivo no declara zona horaria en ningún lado. Es hora oficial
    argentina (UTC−3): las horas que publica coinciden con las horas en punto
    locales del boletín del SMN, y Argentina no tiene horario de verano desde
    2009, así que el offset es fijo. Se devuelve con `ZoneInfo` igual, no con
    un offset pelado, para que si eso alguna vez cambia no haya que tocar nada.
    """
    m = PATRON_FECHA.match(fecha.strip())
    if m is None:
        raise ValueError(f"fecha que no se entiende: {fecha!r}")
    dia, mes_texto, anio = m.groups()
    mes = MESES.get(mes_texto.lower())
    if mes is None:
        raise ValueError(f"mes desconocido: {mes_texto!r}")
    partes = hora.strip().split(":")
    if len(partes) < 2:
        raise ValueError(f"hora que no se entiende: {hora!r}")
    return datetime(
        int(anio), mes, int(dia), int(partes[0]), int(partes[1]), tzinfo=TZ_ART
    )
