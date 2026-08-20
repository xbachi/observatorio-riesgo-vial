"""Fuente `conae`: la condicion antecedente del suelo, por celda de la grilla.

Ver FUENTE.md para el veredicto de accesibilidad de cada geoservicio, los
numeros de cobertura y como se engancha al motor.

LO QUE HAY QUE SABER ANTES DE TOCAR ESTO
----------------------------------------
1. NO HAY VIA DE DATOS MASIVA. WCS esta deshabilitado ("Service WCS is
   disabled") y WFS no expone ningun featureType. `GetMap` con
   `format=image/geotiff` devuelve la imagen YA COLOREADA con el SLD (8 bits,
   paleta RGB), no los valores. El unico acceso al valor del pixel es
   `GetFeatureInfo` punto a punto.

2. LO QUE SALVA EL COSTO es que el endpoint GLOBAL `/geoserver/wms` consulta
   capas de VARIOS workspaces en una sola llamada, con `query_layers=a,b,c` y
   `feature_count` > 1. Sin eso serian 4 llamadas por celda; con eso es una.

3. Se muestrea por CELDA de `celdas_clima` (2.145), no por tramo (20.345).
   Los tramos llegan igual, por el mapeo `tramo_celda_clima` que ya existe
   desde la migracion 040. Muestrear por tramo seria pedirle diez veces lo
   mismo al servidor de un organismo publico.

4. La fecha de cada capa se lee de GetCapabilities. Nunca del sufijo. Ver
   `capas.py`, que explica el dia en que el `_1` de una capa apuntaba a quince
   meses atras.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Iterable

import httpx

from core import http as http_pol
from core.db import obtener_conexion
from core.modelos import Observacion
from core.runner import SQL_CAPTURADO_EN, DocumentoCrudo, FuenteBase
from sources.conae import valores
from sources.conae.capas import Capa, elegir, parsear_capacidades

log = logging.getLogger(__name__)

# Los dos hosts. `geoservicios2` sirve los tres workspaces con cobertura
# nacional y por eso se consulta por su endpoint GLOBAL, que cruza workspaces.
WMS_GLOBAL_2 = "https://geoservicios2.conae.gov.ar/geoserver/wms"
WMS_HUMEDAD = "https://geoservicios3.conae.gov.ar/geoserver/HumedadDeSuelos/wms"

CAPACIDADES = {
    "estatus_hidrico": "https://geoservicios2.conae.gov.ar/geoserver/EstatusHidrico/wms",
    "inundaciones": "https://geoservicios2.conae.gov.ar/geoserver/Inundaciones/wms",
    "humedad": WMS_HUMEDAD,
}

# Es un servicio publico de un organismo y no hay que martillarlo. El
# User-Agent dice quien somos y como contactarnos: si les molesta el trafico,
# que puedan pedirnos que paremos sin tener que bloquear una IP a ciegas.
UA = "ObservatorioRiesgoVial/1.0 (observatorio interno de riesgo vial; spelella@gmail.com)"
ENCABEZADOS = {"User-Agent": UA}

# Reintentos, backoff y timeout salen de `config/politicas_http.yaml` (clave
# `conae`), aplicados por `core.http.cliente`.

# Ritmo. Igual que en `clima`, el limite es un PISO DE DURACION por llamada y no
# una pausa fija: la pausa que alcanza cuando el server tarda 400 ms sobra
# cuando tarda 40. 0,25 s ⇒ 4 consultas/segundo como techo.
#
# La CONAE no publica ningun limite de uso, asi que el numero no sale de un
# tope declarado: sale de elegir un ritmo que no le mueva la aguja a nadie.
# 4/s sobre ~3.150 llamadas es una corrida de ~13 minutos, UNA VEZ POR DIA.
SEGUNDOS_POR_CONSULTA = 0.25

# Celdas por `DocumentoCrudo`. Con 2.145 celdas son 9 documentos por corrida en
# vez de 2.145: `raw_documents` no se borra nunca y una fila por celda y por dia
# serian 783.000 documentos al año para guardar nueve numeros cada uno.
LOTE_CELDAS = 250

# Familias de capas. La clave es como la llamamos nosotros; el valor es la
# expresion regular contra el nombre de la capa (ver `capas.elegir` para por que
# regex y no prefijo).
FAMILIAS_HIDRICO = {
    "api": r"^MHS_GPMIMERG_APIDIARIO_\d+$",
    "percentil": r"^MHS_GPMIMERG_PCNTLAPI_\d+$",
    "cn": r"^MHS_GPMIMERG_CNDINAMICO_\d+$",
}
FAMILIA_AGUA = r"_FLD_\d+$"
FAMILIAS_SUELO = {
    "msm": r"^DSS_MSM_\d+$",
    "msm_kr": r"^DSS_MSMKR_\d+$",
    "psm": r"^DSS_PSM_\d+$",
    "psm_kr": r"^DSS_PSMKR_\d+$",
}

# Nombre de la PROPIEDAD que devuelve GetFeatureInfo para cada familia de capas.
#
# ESTO NO ES COSMETICO Y COSTO UNA CARGA ENTERA. `GetFeatureInfo` devuelve un
# feature por capa consultada en el orden de `query_layers`, PERO OMITE EN
# SILENCIO las capas cuyo bbox no cubre el punto -- no devuelve un hueco, no
# devuelve un aviso: devuelve una lista mas corta.
#
# Como el Numero de Curva solo cubre 1.024 de las 2.145 celdas, en las otras
# 1.121 la respuesta viene con 3 features en vez de 4. Apareando por POSICION,
# el valor del agua se leia como numero de curva y todo se corria un lugar; y
# descartar el punto entero (que fue el primer arreglo) tiraba tambien el API,
# que es la variable principal y esa SI estaba. Medido: 493 de las primeras 500
# celdas quedaron con `api_mm` en NULL.
#
# La unica forma correcta es aparear por el NOMBRE de la propiedad. Los cuatro
# nombres del grupo hidrico son distintos entre si, asi que la omision de una
# capa no arrastra a las demas.
PROPIEDAD = {
    "api": "APIDIARIO",
    "percentil": "PCNTLAPI",
    "cn": "CNDinamico",
    "agua": "FLD",
    # Las cuatro capas de suelo devuelven SOLO DOS nombres, repetidos: el crudo
    # y el krigeado comparten propiedad. Ahi el nombre no alcanza para
    # desambiguar y se cae al orden -- que es seguro en ESE grupo porque las
    # cuatro capas comparten bbox exacto: o responden todas o no responde
    # ninguna, nunca un subconjunto.
    "msm": "HUMEDAD_DE_SUELO",
    "msm_kr": "HUMEDAD_DE_SUELO",
    "psm": "PERCENTIL_HUMEDAD_DE_SUELO",
    "psm_kr": "PERCENTIL_HUMEDAD_DE_SUELO",
}
SQL_UPSERT = f"""
INSERT INTO condicion_antecedente (
    celda_id, lat, lon, fecha,
    api_mm, api_percentil, api_percentil_desde, api_percentil_hasta,
    cn_dinamico, agua_pct, agua_clase,
    humedad_suelo_pct, humedad_percentil, humedad_clase, humedad_fecha,
    humedad_krigeada, capas, capturado_en
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {SQL_CAPTURADO_EN})
ON CONFLICT (celda_id, fecha) DO UPDATE SET
    api_mm = EXCLUDED.api_mm,
    api_percentil = EXCLUDED.api_percentil,
    api_percentil_desde = EXCLUDED.api_percentil_desde,
    api_percentil_hasta = EXCLUDED.api_percentil_hasta,
    cn_dinamico = EXCLUDED.cn_dinamico,
    agua_pct = EXCLUDED.agua_pct,
    agua_clase = EXCLUDED.agua_clase,
    humedad_suelo_pct = EXCLUDED.humedad_suelo_pct,
    humedad_percentil = EXCLUDED.humedad_percentil,
    humedad_clase = EXCLUDED.humedad_clase,
    humedad_fecha = EXCLUDED.humedad_fecha,
    humedad_krigeada = EXCLUDED.humedad_krigeada,
    capas = EXCLUDED.capas,
    capturado_en = EXCLUDED.capturado_en
RETURNING (xmax = 0) AS insertada
"""


class ErrorConae(RuntimeError):
    """Error no recuperable de los geoservicios de la CONAE."""


# --------------------------------------------------------------------------
# Cliente WMS
# --------------------------------------------------------------------------


def _pedir(cliente: httpx.Client, url: str, parametros: dict) -> str:
    try:
        respuesta = cliente.get(url, params=parametros)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise ErrorConae(f"{url} sin respuesta: {exc}") from exc
    if 400 <= respuesta.status_code < 500:
        raise ErrorConae(
            f"{url} respondio {respuesta.status_code}: {(respuesta.text or '')[:300]}"
        )
    if respuesta.status_code >= 500:
        raise ErrorConae(f"{url} respondio {respuesta.status_code}")
    return respuesta.text


def capacidades(cliente: httpx.Client, url: str) -> list[Capa]:
    xml = _pedir(
        cliente, url, {"service": "WMS", "version": "1.3.0", "request": "GetCapabilities"}
    )
    return parsear_capacidades(xml)


def consultar_punto(
    cliente: httpx.Client, url: str, capas: list[str], lat: float, lon: float
) -> list:
    """Valor del pixel de cada capa en (lat, lon), en el orden de `capas`.

    El pixel se aisla con un bbox chico y una imagen de 3x3 de la que se
    consulta el centro: asi el punto pedido cae bien adentro del pixel central
    y no en un borde, donde el remuestreo del GeoServer podria devolver el
    vecino.
    """
    delta = 0.005
    parametros = {
        "service": "WMS",
        "version": "1.1.1",
        "request": "GetFeatureInfo",
        "layers": ",".join(capas),
        "query_layers": ",".join(capas),
        # GeoServer exige STYLES aunque se consulte el dato y no la imagen:
        # sin el contesta "GetMap STYLES parameter is mandatory".
        "styles": "," * (len(capas) - 1),
        "srs": "EPSG:4326",
        "bbox": f"{lon - delta},{lat - delta},{lon + delta},{lat + delta}",
        "width": "3",
        "height": "3",
        "x": "1",
        "y": "1",
        "info_format": "application/json",
        # Sin esto GeoServer devuelve SOLO la primera capa, en silencio.
        "feature_count": str(len(capas) + 1),
    }
    crudo = _pedir(cliente, url, parametros)
    try:
        rasgos = json.loads(crudo).get("features", [])
    except json.JSONDecodeError as exc:
        raise ErrorConae(f"GetFeatureInfo no devolvio JSON: {crudo[:200]}") from exc
    # Un feature por capa QUE CUBRE EL PUNTO, en el orden de `query_layers`.
    # Si una capa no cubre el punto, GeoServer la OMITE en silencio y la lista
    # viene mas corta: por eso se devuelve el NOMBRE de la propiedad junto al
    # valor, y el apareo lo hace `aparear_por_propiedad` (ver `PROPIEDAD`).
    pares: list[tuple[str, object]] = []
    for rasgo in rasgos:
        propiedades = rasgo.get("properties") or {}
        for nombre, valor in propiedades.items():
            # Algunas capas traen una banda auxiliar ("ALPHA_BAND" en la de
            # rayos): se toma solo la primera propiedad, que es la del dato.
            pares.append((nombre, valor))
            break
    return pares


def aparear_por_propiedad(respuesta: list[tuple[str, object]], familias: list[str]) -> list:
    """Aparea la respuesta de `consultar_punto` con las familias pedidas.

    `familias` son claves de `PROPIEDAD` en el orden en que se pidieron las
    capas. Devuelve un valor (o None) POR FAMILIA, en ese mismo orden.

    Se aparea por el NOMBRE de la propiedad, no por posicion, porque GeoServer
    omite las capas que no cubren el punto sin dejar hueco (ver `PROPIEDAD`).
    Cuando varias familias comparten nombre (crudo y krigeado de suelo), se
    reparten en el orden pedido: primera aparicion a la primera familia con
    ese nombre, segunda a la segunda. Es seguro SOLO porque esas capas
    comparten bbox exacto y responden todas o ninguna.
    """
    valores_por_nombre: dict[str, list] = {}
    for nombre, valor in respuesta:
        valores_por_nombre.setdefault(nombre, []).append(valor)

    resultado = []
    for familia in familias:
        cola = valores_por_nombre.get(PROPIEDAD[familia])
        resultado.append(cola.pop(0) if cola else None)
    return resultado


# --------------------------------------------------------------------------
# Fuente
# --------------------------------------------------------------------------


class FuenteConae(FuenteBase):
    """Un `DocumentoCrudo` por lote de celdas; escribe en `condicion_antecedente`."""

    clave = "conae"
    # La grilla es nacional: iterar corredores repetiria la misma descarga.
    itera_corredores = False

    def __init__(self) -> None:
        self._consultas = 0
        self._sin_humedad = 0
        self._celdas_vistas = 0

    # ---------------------------------------------------------------- celdas

    @staticmethod
    def _celdas() -> list[dict]:
        """Celdas vigentes de la grilla de clima (migracion 040).

        Abre su propia conexion, como hace `clima`: `descargar` corre antes de
        que el runner abra la transaccion del documento.
        """
        con = obtener_conexion()
        try:
            with con.cursor() as cur:
                cur.execute(
                    "SELECT id, lat, lon FROM celdas_clima WHERE vigente ORDER BY id"
                )
                celdas = [dict(f) for f in cur.fetchall()]
            con.commit()
        finally:
            con.close()
        return celdas

    # -------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        if corredor:
            log.info("conae: la grilla es nacional, se ignora --corredor %s", corredor)

        celdas = self._celdas()
        if not celdas:
            log.warning("celdas_clima esta vacia: no hay red_vial cargada")
            return

        with http_pol.cliente("conae", headers=ENCABEZADOS, follow_redirects=True) as cliente:
            plan = self._resolver_capas(cliente)
            if plan is None:
                return
            yield from self._recorrer(cliente, celdas, plan)

    def _resolver_capas(self, cliente: httpx.Client) -> dict | None:
        """Que capa concreta se consulta hoy, y a que dia corresponde."""
        hidrico = capacidades(cliente, CAPACIDADES["estatus_hidrico"])
        agua = capacidades(cliente, CAPACIDADES["inundaciones"])
        suelo = capacidades(cliente, CAPACIDADES["humedad"])

        capa_api = elegir(hidrico, FAMILIAS_HIDRICO["api"])
        if capa_api is None:
            log.error("no hay capa de API diario en el GetCapabilities: no se corre")
            return None
        fecha = capa_api.fecha

        # El dia lo manda el API, que es la variable principal y la unica con
        # cobertura nacional. Las demas se piden PARA ESE DIA: si una no lo
        # tiene, se deja en NULL en vez de pegar el dia de al lado, que
        # ensuciaria la serie sin que se note.
        capa_percentil = elegir(hidrico, FAMILIAS_HIDRICO["percentil"], fecha)
        capa_cn = elegir(hidrico, FAMILIAS_HIDRICO["cn"], fecha)
        capa_agua = elegir(agua, FAMILIA_AGUA, fecha)

        # La humedad de suelo va por su cuenta: es otro producto, otro host y
        # otro atraso (D-2 contra D-1). Tiene su propia fecha en la tabla.
        capa_msm = elegir(suelo, FAMILIAS_SUELO["msm"])
        fecha_suelo = capa_msm.fecha if capa_msm else None
        capas_suelo = [
            elegir(suelo, FAMILIAS_SUELO[k], fecha_suelo) if fecha_suelo else None
            for k in ("msm", "msm_kr", "psm", "psm_kr")
        ]

        for etiqueta, capa in (
            ("percentil del API", capa_percentil),
            ("numero de curva", capa_cn),
            ("agua en superficie", capa_agua),
        ):
            if capa is None:
                log.warning("sin capa de %s para %s: queda en NULL", etiqueta, fecha)

        hidricas = [capa_api, capa_percentil, capa_cn, capa_agua]
        log.info(
            "conae -> fecha=%s capas=%s | suelo fecha=%s capas=%s",
            fecha,
            [c.nombre if c else None for c in hidricas],
            fecha_suelo,
            [c.nombre if c else None for c in capas_suelo],
        )
        return {
            "fecha": fecha,
            "percentil_desde": capa_percentil.desde if capa_percentil else None,
            "percentil_hasta": capa_percentil.hasta if capa_percentil else None,
            "fecha_suelo": fecha_suelo,
            "hidricas": hidricas,
            "suelo": capas_suelo,
        }

    def _recorrer(
        self, cliente: httpx.Client, celdas: list[dict], plan: dict
    ) -> Iterable[DocumentoCrudo]:
        hidricas = plan["hidricas"]
        suelo = plan["suelo"]
        # Que capas se piden (las que existen hoy), en que familia cae cada una
        # y en que posicion de la tupla `hidrico`/`suelo` va su valor.
        fam_hidricas = ("api", "percentil", "cn", "agua")
        fam_suelo = ("msm", "msm_kr", "psm", "psm_kr")
        pedidas_h = [(i, f, c.nombre) for i, (f, c) in enumerate(zip(fam_hidricas, hidricas)) if c]
        pedidas_s = [(i, f, c.nombre) for i, (f, c) in enumerate(zip(fam_suelo, suelo)) if c]
        nombres_hidricos = [n for _, _, n in pedidas_h]
        familias_hidricas = [f for _, f, _ in pedidas_h]
        indices_hidricos = [i for i, _, _ in pedidas_h]
        nombres_suelo = [n for _, _, n in pedidas_s]
        familias_suelo = [f for _, f, _ in pedidas_s]
        indices_suelo = [i for i, _, _ in pedidas_s]

        capas_usadas = {
            "api": hidricas[0].nombre if hidricas[0] else None,
            "percentil": hidricas[1].nombre if hidricas[1] else None,
            "cn": hidricas[2].nombre if hidricas[2] else None,
            "agua": hidricas[3].nombre if hidricas[3] else None,
            "msm": suelo[0].nombre if suelo[0] else None,
            "msm_kr": suelo[1].nombre if suelo[1] else None,
            "psm": suelo[2].nombre if suelo[2] else None,
            "psm_kr": suelo[3].nombre if suelo[3] else None,
        }

        lotes = [celdas[i:i + LOTE_CELDAS] for i in range(0, len(celdas), LOTE_CELDAS)]
        log.info("conae -> %d celdas en %d lotes", len(celdas), len(lotes))

        listo_en = 0.0

        def _consultar(url: str, nombres: list[str], lat: float, lon: float) -> list:
            nonlocal listo_en
            espera = listo_en - time.monotonic()
            if espera > 0:
                time.sleep(espera)
            listo_en = time.monotonic() + SEGUNDOS_POR_CONSULTA
            self._consultas += 1
            return consultar_punto(cliente, url, nombres, lat, lon)

        for numero, lote in enumerate(lotes, start=1):
            medidas = []
            for celda in lote:
                lat, lon = float(celda["lat"]), float(celda["lon"])
                crudo_hidrico = [None, None, None, None]
                if nombres_hidricos:
                    leidos = aparear_por_propiedad(
                        _consultar(WMS_GLOBAL_2, nombres_hidricos, lat, lon),
                        familias_hidricas,
                    )
                    for posicion, valor in zip(indices_hidricos, leidos):
                        crudo_hidrico[posicion] = valor

                crudo_suelo = [None, None, None, None]
                # El producto de suelo solo existe en la region pampeana. Fuera
                # de su bbox la llamada devolveria vacio igual, asi que NO se
                # hace: son 1.137 llamadas por corrida que no se le piden al
                # organismo para que conteste "nada".
                if nombres_suelo and _en_bbox_suelo(lat, lon):
                    leidos = aparear_por_propiedad(
                        _consultar(WMS_HUMEDAD, nombres_suelo, lat, lon),
                        familias_suelo,
                    )
                    for posicion, valor in zip(indices_suelo, leidos):
                        crudo_suelo[posicion] = valor

                medidas.append(
                    {
                        "celda_id": int(celda["id"]),
                        "lat": lat,
                        "lon": lon,
                        "hidrico": crudo_hidrico,
                        "suelo": crudo_suelo,
                    }
                )

            cuerpo = {
                "fecha": plan["fecha"].isoformat(),
                "fecha_suelo": plan["fecha_suelo"].isoformat() if plan["fecha_suelo"] else None,
                "percentil_desde": plan["percentil_desde"].isoformat() if plan["percentil_desde"] else None,
                "percentil_hasta": plan["percentil_hasta"].isoformat() if plan["percentil_hasta"] else None,
                "capas": capas_usadas,
                "lote": numero,
                "lotes": len(lotes),
                "medidas": medidas,
            }
            yield DocumentoCrudo(
                # La URL lleva la fecha y el lote y NO la hora: dos corridas del
                # mismo dia con el mismo dato dan el mismo `contenido_hash` y el
                # runner las reconoce como el mismo documento en vez de
                # duplicar `raw_documents`.
                url=f"{WMS_GLOBAL_2}?conae={plan['fecha'].isoformat()}&lote={numero}",
                contenido_texto=json.dumps(cuerpo, ensure_ascii=False),
                content_type="application/json",
                metadatos={
                    "fecha": cuerpo["fecha"],
                    "lote": numero,
                    "lotes": len(lotes),
                    "celdas": len(medidas),
                    "capas": capas_usadas,
                },
            )

    # ------------------------------------------------------------ extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """No genera observaciones ni eventos: es una MEDICION.

        Un suelo saturado no es un hecho sobre la ruta y no corta nada por si
        solo. Va a `condicion_antecedente` y el motor la usa como modulador.
        """
        return []

    # ---------------------------------------------------------- persistencia

    @staticmethod
    def filas(doc: DocumentoCrudo) -> list[tuple]:
        """Aplana el JSON crudo a filas listas para el upsert.

        Es una funcion del documento y de nada mas: reprocesar un
        `raw_document` viejo con `cli.py reprocess` reescribe exactamente las
        mismas filas.
        """
        if not doc.contenido_texto:
            return []
        cuerpo = json.loads(doc.contenido_texto)
        fecha = date.fromisoformat(cuerpo["fecha"])
        fecha_suelo = (
            date.fromisoformat(cuerpo["fecha_suelo"]) if cuerpo.get("fecha_suelo") else None
        )
        desde = (
            date.fromisoformat(cuerpo["percentil_desde"])
            if cuerpo.get("percentil_desde")
            else None
        )
        hasta = (
            date.fromisoformat(cuerpo["percentil_hasta"])
            if cuerpo.get("percentil_hasta")
            else None
        )
        capas = json.dumps(cuerpo.get("capas") or {}, ensure_ascii=False)

        filas: list[tuple] = []
        for medida in cuerpo.get("medidas", []):
            crudo_api, crudo_pct, crudo_cn, crudo_agua = (
                list(medida.get("hidrico") or [None] * 4) + [None] * 4
            )[:4]
            crudo_msm, crudo_msm_kr, crudo_psm, crudo_psm_kr = (
                list(medida.get("suelo") or [None] * 4) + [None] * 4
            )[:4]

            clase_agua, agua_pct = valores.agua(crudo_agua)

            # Se prefiere el producto CRUDO y se cae al KRIGEADO solo si el
            # crudo no trae dato en ese pixel. El krigeado es una interpolacion
            # entre centroides de zonas homogeneas: es dato derivado, y el
            # motor tiene que poder saber cual de los dos esta leyendo.
            humedad = valores.humedad_suelo_pct(crudo_msm)
            percentil, clase = valores.humedad_percentil(crudo_psm)
            krigeada = None
            if humedad is not None or percentil is not None:
                krigeada = False
            else:
                humedad = valores.humedad_suelo_pct(crudo_msm_kr)
                percentil, clase = valores.humedad_percentil(crudo_psm_kr)
                if humedad is not None or percentil is not None:
                    krigeada = True

            filas.append(
                (
                    medida["celda_id"],
                    medida["lat"],
                    medida["lon"],
                    fecha,
                    valores.api_mm(crudo_api),
                    valores.api_percentil(crudo_pct),
                    desde,
                    hasta,
                    valores.cn_dinamico(crudo_cn),
                    agua_pct,
                    clase_agua,
                    humedad,
                    percentil,
                    clase,
                    fecha_suelo if (humedad is not None or percentil is not None) else None,
                    krigeada,
                    capas,
                )
            )
        return filas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        filas = self.filas(doc)
        if not filas:
            return {"encontrados": 0, "nuevos": 0}

        # La humedad de suelo NO cubre el pais y su ausencia era SILENCIOSA.
        # Medido el 2026-08-20 contra el GetCapabilities: las capas `DSS_*`
        # declaran un bbox de lon -68,3..-56,3 y lat -40,6..-28,0, o sea el
        # nucleo pampeano-litoral. Quedan afuera TODA la Patagonia, TODO Cuyo y
        # el norte de -28: 8.858 de 20.282 tramos de `red_vial` (43,7 %). Como
        # GeoServer omite en silencio la capa cuyo bbox no cubre el punto (ver
        # el modulo `capas` y el comentario de `_leer`), sin este contador no
        # queda registro de que la celda se pidio y volvio sin humedad.
        # NO es un error de la corrida: es cobertura de la fuente, y por eso se
        # cuenta y se reporta en vez de fallar.
        sin_humedad = sum(1 for f in filas if f[11] is None and f[12] is None)
        self._sin_humedad += sin_humedad
        self._celdas_vistas += len(filas)

        if cur is None:  # dry-run
            self._imprimir_dry_run(doc, filas)
            return {
                "encontrados": len(filas),
                "nuevos": 0,
                "celdas_sin_humedad": sin_humedad,
            }

        insertadas = 0
        for fila in filas:
            cur.execute(SQL_UPSERT, fila)
            if cur.fetchone()["insertada"]:
                insertadas += 1
        log.info(
            "conae lote %s -> %d celdas (%d nuevas)",
            (doc.metadatos or {}).get("lote"), len(filas), insertadas,
        )
        return {
            "encontrados": len(filas),
            "nuevos": insertadas,
            "celdas_sin_humedad": sin_humedad,
        }

    def finalizar(self) -> None:
        if self._consultas:
            log.info("conae: %d consultas GetFeatureInfo en la corrida", self._consultas)

    def nota(self) -> str | None:
        partes = []
        if self._consultas:
            partes.append(
                f"{self._consultas} consultas GetFeatureInfo a los geoservicios CONAE"
            )
        if self._celdas_vistas and self._sin_humedad:
            pct = 100.0 * self._sin_humedad / self._celdas_vistas
            partes.append(
                f"{self._sin_humedad} de {self._celdas_vistas} celdas sin humedad de suelo "
                f"({pct:.0f}%): fuera del bbox de las capas DSS_*, no es un fallo"
            )
        return "; ".join(partes) or None

    @staticmethod
    def _imprimir_dry_run(doc: DocumentoCrudo, filas: list[tuple]) -> None:
        meta = doc.metadatos or {}
        con_api = sum(1 for f in filas if f[4] is not None)
        con_pct = sum(1 for f in filas if f[5] is not None)
        con_humedad = sum(1 for f in filas if f[11] is not None)
        con_agua = sum(1 for f in filas if f[10] == "fraccion")
        print(
            f"\n[dry-run] condicion_antecedente lote={meta.get('lote')}/{meta.get('lotes')} "
            f"fecha={meta.get('fecha')} celdas={len(filas)} "
            f"(api={con_api} percentil={con_pct} humedad={con_humedad} agua={con_agua})"
        )
        cabecera = ("celda", "lat", "lon", "api_mm", "pctil", "cn", "agua", "hum%", "clase")
        print("  " + " ".join(str(c)[:14].ljust(14) for c in cabecera))
        for fila in filas[:5]:
            columnas = (fila[0], fila[1], fila[2], fila[4], fila[5], fila[8],
                        fila[10], fila[11], fila[13])
            print("  " + " ".join(str(c)[:14].ljust(14) for c in columnas))
        if len(filas) > 5:
            print(f"  ... {len(filas) - 5} celdas mas (no se escriben en dry-run)")


# Bbox del producto de humedad de suelo, declarado en su GetCapabilities. No es
# una limitacion de la ingesta: la CONAE solo GENERA el producto para la region
# pampeana, que es el dominio donde corre el modelo de suelos y cultivos en el
# que asimila la humedad superficial de SAOCOM. Fuera de ahi no hay producto y
# no lo va a haber por esperar.
BBOX_SUELO = (-40.6, -28.0, -68.3, -56.3)  # lat_min, lat_max, lon_min, lon_max


def _en_bbox_suelo(lat: float, lon: float) -> bool:
    lat_min, lat_max, lon_min, lon_max = BBOX_SUELO
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max
