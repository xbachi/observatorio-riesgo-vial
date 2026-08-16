"""Decodificacion de los valores crudos de pixel que devuelve GetFeatureInfo.

Funciones puras, sin red y sin base: es lo que se puede testear de verdad.

LA REGLA DE LA CASA QUE APLICA ACA
----------------------------------
La escala es la del organismo. Ninguna clase de este modulo es nuestra: todas
salen del manual de usuario del producto o del SLD que publica el propio
GeoServer (`request=GetStyles`), y estan citadas donde se usan.

Lo unico que hacemos nosotros es separar los CENTINELAS de los DATOS, que es
exactamente donde un raster servido como imagen te miente sin fallar.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Centinela de "sin dato" de los rasters float de la CONAE: el nodata clasico
# de GeoTIFF float32, -3.4e38. Aparece tal cual en la respuesta JSON
# (`{"CNDinamico": -3.3999999521443642E38}`). Cualquier cosa por debajo de este
# piso es un centinela, no una medicion.
PISO_NODATA = -1e30


def _finito(valor) -> float | None:
    if valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    if numero != numero or numero <= PISO_NODATA:  # NaN o centinela
        return None
    return numero


def api_mm(valor) -> float | None:
    """API diario, en mm. Negativo es imposible: la precipitacion no se resta."""
    numero = _finito(valor)
    if numero is None or numero < 0:
        return None
    return numero


def api_percentil(valor) -> float | None:
    """Percentil 0-100 del API semanal contra 20 años de climatologia."""
    numero = _finito(valor)
    if numero is None or not (0.0 <= numero <= 100.0):
        return None
    return numero


def cn_dinamico(valor) -> float | None:
    """Numero de Curva (SCS) dinamico.

    Escala [0, 100] ADIMENSIONAL -- el manual aclara que no es un porcentaje.
    El SLD declara `-1 = Sin Datos`, asi que todo lo negativo es centinela.
    """
    numero = _finito(valor)
    if numero is None or numero < 0 or numero > 100:
        return None
    return numero


# --------------------------------------------------------------------------
# Agua en superficie (producto conjunto ABI/VIIRS de la NOAA, redistribuido)
# --------------------------------------------------------------------------
# Codificacion LITERAL del manual de usuario:
#     0        -> no dato
#     1        -> nubes
#     2        -> cuerpos de agua permanente
#     100..200 -> fraccion de agua, donde (valor - 100) = % de inundacion
#
# Es la trampa mas facil de esta fuente: 0/1/2 conviven en la misma banda con
# una rampa que empieza en 100. Leer la banda como si fuera continua daria
# "1 % de agua" donde el producto dice "no vi nada, habia nubes".
DESPLAZAMIENTO_FRACCION = 100


def agua(valor) -> tuple[str | None, float | None]:
    """Devuelve `(clase, porcentaje)`. El porcentaje solo existe si hay fraccion."""
    numero = _finito(valor)
    if numero is None:
        return None, None
    entero = int(round(numero))
    if entero == 0:
        return "sin_dato", None
    if entero == 1:
        return "nubes", None
    if entero == 2:
        return "agua_permanente", None
    if DESPLAZAMIENTO_FRACCION <= entero <= DESPLAZAMIENTO_FRACCION + 100:
        return "fraccion", float(entero - DESPLAZAMIENTO_FRACCION)
    # Ni codigo conocido ni fraccion: no se inventa una lectura.
    log.warning("valor de agua en superficie fuera de la codificacion: %r", valor)
    return None, None


# --------------------------------------------------------------------------
# Humedad de suelo (SAOCOM, region pampeana)
# --------------------------------------------------------------------------
# Del manual del producto MSM, sobre el raster Byte:
#     0        -> dato NO VALIDO
#     1..100   -> % volumetrico de agua en los primeros 50 cm
#     255      -> "miscelanea" (cuerpos de agua, ciudades): no se calcula humedad
#
# El 0 es la trampa de esta capa. Es el valor que devuelve la mayor parte de la
# region pampeana en un dia cualquiera (31 de 80 celdas muestreadas) y leerlo
# como "0 % de humedad" convertiria un agujero del producto en el suelo mas seco
# del pais -- justo al reves de lo que hay que concluir.
NODATA_SUELO = (0, 255)


def humedad_suelo_pct(valor) -> float | None:
    numero = _finito(valor)
    if numero is None:
        return None
    entero = int(round(numero))
    if entero in NODATA_SUELO or not (1 <= entero <= 100):
        return None
    return float(entero)


# Clases OFICIALES del producto PSM. Los cortes estan en la Tabla 1 del manual
# de usuario (adaptacion de Edwards & McKee para la Region Pampeana) y el SLD
# `estilo_DSS_PSM` los publica valor por valor. Se usa la version del SLD porque
# es la unica que no deja ambiguo el borde: el manual escribe los intervalos
# abiertos ("16-84 Normal", "84-98 Humedo") y no dice de que lado cae el 84.
_CLASES_HUMEDAD = (
    (2, "extremadamente_seco"),
    (16, "seco"),
    (83, "normal"),
    (98, "humedo"),
    (100, "extremadamente_humedo"),
)


def humedad_percentil(valor) -> tuple[int | None, str | None]:
    """Devuelve `(percentil, clase_oficial)`. `0` y `255` son centinelas."""
    numero = _finito(valor)
    if numero is None:
        return None, None
    entero = int(round(numero))
    if entero in NODATA_SUELO or not (1 <= entero <= 100):
        return None, None
    for tope, clase in _CLASES_HUMEDAD:
        if entero <= tope:
            return entero, clase
    return entero, None
