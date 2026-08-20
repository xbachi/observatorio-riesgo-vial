"""Fuente `ruta0`: estado de tramos viales con traza, de un sitio privado.

Ver `FUENTE.md` en esta carpeta para la evaluacion de la fuente (que aporta,
que republica y de que hay que desconfiar). Lo indispensable para leer el
codigo:

* No hay API ni contrato. La pagina `/estado-de-rutas/` arma el mapa con
  bloques `capas[<id>] = {...}` escritos inline en el HTML, y completa las
  trazas con el endpoint AJAX interno `?ajax=near_geo&ids=...`. Todo lo que
  esta fuente sabe leer esta declarado en `config/ruta0.yaml` y lo verifica
  `contrato.py` ANTES de tipar nada: si el sitio cambia, la corrida falla
  ruidosamente (ver el docstring de `contrato`).
* **El color de la polilinea es el tipo de evento.** No hay un campo "estado".
* Tres llamadas HTTP por corrida, ni una mas: es un servicio de terceros.
* `ruta0` NO es una autoridad vial y no esta en
  `cierre_confirmado.autoridades_viales` (`config/reglas_probabilidad.yaml`).
  No puede confirmar un cierre por si sola, y no se la agrega ahi.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Iterable

import httpx

from core.geo import normalizar_ruta
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

from .contrato import (
    EsquemaRuta0Cambiado,
    cargar_config,
    exigir_json,
    fecha_relativa,
    parsear_alertas_dnv,
    parsear_capas,
    provincia_de_url,
    verificar_capas,
    verificar_geometrias,
    verificar_leyenda,
    verificar_pasos,
    wkt_de_polilinea,
)

log = logging.getLogger(__name__)

BASE = "https://www.ruta0.com"
URL_ESTADO = f"{BASE}/estado-de-rutas/"
URL_GEO = f"{BASE}/estado_rutas.aspx?ajax=near_geo&ids="
URL_PASOS = f"{BASE}/estado_rutas.aspx?ajax=pasos"

TIMEOUT_S = 30.0

# User-Agent honesto: es un servicio de terceros al que le estamos pidiendo un
# favor. Se identifica quien consulta y para que, no se finge un navegador.
CABECERAS = {
    "User-Agent": "ObservatorioRiesgoVial/1.0 (observatorio interno de riesgo vial; +uso no comercial)",
    "Accept-Language": "es-AR,es;q=0.9",
}
CABECERAS_AJAX = {**CABECERAS, "X-Requested-With": "XMLHttpRequest"}

# Tope de ids por llamada a `near_geo`: el propio sitio corta en 400.
IDS_POR_LOTE = 400

# Confianza de la EXTRACCION (que tan seguros estamos de haber leido bien).
#
# 0.70 y no 0.9 como en `rutas_ra` por un motivo concreto y verificable: la
# leyenda del propio sitio rotula `#dc2626` como "Dificil / cortado", o sea que
# el mismo color cubre "ruta en mal estado" y "ruta cortada". El panel de
# alertas del sitio los lista como CORTE TOTAL, y por eso los mapeamos asi,
# pero la lectura no es inequivoca y el numero tiene que decirlo.
CONFIANZA = 0.70

# Severidad maxima que esta fuente puede emitir. `critica` queda reservada a
# quien tiene la potestad de cerrar la ruta; ruta0 no la tiene.
SEVERIDAD_MAXIMA = Severidad.ALTA

_RE_LETRAS = re.compile(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]")
_RE_DIGITOS = re.compile(r"\d")


def ruta_publicada(valor: str | None) -> str | None:
    """Normaliza la ruta del tramo, descartando lo que no identifica nada.

    `normalizar_ruta` tiene un fallback que devuelve el texto en mayusculas
    cuando no reconoce una ruta numerada, y ruta0 publica tramos con `ruta: '.'`
    (calles sin nombre de ruta). Un `'.'` normalizado matchea con cualquier otro
    `'.'`, asi que dos tramos sin relacion terminarian en el mismo evento. Si el
    valor no tiene ni un digito ni letras suficientes para ser un nombre, no
    identifica una ruta y va a null: sin ruta el dedup simplemente no fusiona,
    que es lo correcto.
    """
    normalizada = normalizar_ruta(valor)
    if not normalizada:
        return None
    if _RE_DIGITOS.search(normalizada):
        return normalizada
    if len(_RE_LETRAS.findall(normalizada)) >= 3:
        return normalizada
    return None


class FuenteRuta0(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por tramo con novedad."""

    clave = "ruta0"
    itera_corredores = False  # la pagina es nacional: iterar corredores solo repetiria

    # Un GET a la pagina nacional trae TODAS las capas con su color, y `extraer`
    # emite una observacion por cada capa cuyo color mapea a un tipo. No hay
    # ventana temporal ni paginado: el dominio entero entra en una pasada, asi
    # que una capa que deja de tener novedad terminó. Y si la pagina cambia de
    # forma o de leyenda, `verificar_capas`/`verificar_leyenda` tiran y la
    # corrida no queda en `ok`, con lo que no se cierra nada.
    es_snapshot = True

    def __init__(self, cliente: httpx.Client | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        self._resumen: dict = {}

    # ---------------------------------------------------------------- descarga

    def _get(self, url: str, cabeceras: dict) -> httpx.Response:
        cliente = self._cliente
        if cliente is None:
            cliente = httpx.Client(timeout=TIMEOUT_S, follow_redirects=True)
            self._cliente = cliente
        respuesta = cliente.get(url, headers=cabeceras)
        respuesta.raise_for_status()
        return respuesta

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cfg = cargar_config()

        # 1. La pagina, que trae los tramos con estado y la leyenda.
        html = self._get(URL_ESTADO, CABECERAS).text
        verificar_leyenda(html, cfg)          # cambio de SEMANTICA
        capas = parsear_capas(html)
        verificar_capas(capas, cfg)           # cambio de FORMA

        con_novedad = {
            cid: c for cid, c in capas.items() if cfg["colores"][c["color"]]["tipo"]
        }

        # 2. Las trazas, solo de los tramos con novedad (no gastamos una llamada
        #    en las polilineas de los tramos transitables, que no ingerimos).
        geo: dict = {}
        ids = sorted(con_novedad)
        for i in range(0, len(ids), IDS_POR_LOTE):
            lote = ids[i : i + IDS_POR_LOTE]
            respuesta = self._get(URL_GEO + ",".join(lote), CABECERAS_AJAX)
            parcial = exigir_json(
                respuesta.text, respuesta.headers.get("content-type"), "near_geo"
            )
            if not isinstance(parcial, dict):
                raise EsquemaRuta0Cambiado(
                    f"near_geo: se esperaba un objeto y vino {type(parcial).__name__}"
                )
            geo.update(parcial)
        verificar_geometrias(ids, geo, cfg)

        # 3. Los pasos fronterizos. NO generan observaciones (ver FUENTE.md):
        #    se bajan como canario del esquema y para poder contrastar contra
        #    `pasos_ar` / `pasos_gna` / `pasos_cl`, que ya los cubren.
        respuesta = self._get(URL_PASOS, CABECERAS_AJAX)
        pasos = exigir_json(
            respuesta.text, respuesta.headers.get("content-type"), "pasos"
        )
        verificar_pasos(pasos, cfg)

        # 4. El panel "Alertas Vialidad Nacional", tambien solo para contraste.
        dnv = parsear_alertas_dnv(html)

        procedencias: dict[str, int] = {}
        for capa in con_novedad.values():
            etiqueta = capa.get("estadoSrc") or "(sin declarar)"
            procedencias[etiqueta] = procedencias.get(etiqueta, 0) + 1
        desconocidas = sorted(set(procedencias) - set(cfg["procedencias"]))
        if desconocidas:
            log.warning(
                "ruta0: procedencias no declaradas en config/ruta0.yaml: %s", desconocidas
            )

        self._resumen = {
            "tramos_con_estado": len(capas),
            "tramos_con_novedad": len(con_novedad),
            "con_traza": sum(1 for cid in ids if geo.get(cid)),
            "procedencias": procedencias,
            "procedencias_no_declaradas": desconocidas,
            "pasos": len(pasos),
            "alertas_dnv": len(dnv),
        }
        log.info(
            "ruta0: %d tramos con estado, %d con novedad, %d con traza; "
            "%d pasos y %d alertas de Vialidad (solo contraste)",
            len(capas), len(con_novedad), self._resumen["con_traza"], len(pasos), len(dnv),
        )

        # Un unico documento: el hash cubre la foto entera de la corrida. NO se
        # mete la hora de captura en el contenido (iria en cada hash y ninguna
        # corrida seria nunca "repetida"); va en metadatos, que no se hashean.
        contenido = {
            "capas": con_novedad,
            "geometria": {cid: geo.get(cid) for cid in ids},
            "pasos": pasos,
            "alertas_vialidad_nacional": dnv,
        }
        yield DocumentoCrudo(
            url=URL_ESTADO,
            contenido_texto=json.dumps(contenido, ensure_ascii=False, sort_keys=True),
            content_type="application/json",
            metadatos={
                "capturado_en": datetime.now(timezone.utc).isoformat(),
                **self._resumen,
            },
        )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.close()
            self._cliente = None

    def nota(self) -> str | None:
        if not self._resumen:
            return None
        r = self._resumen
        procedencias = ", ".join(
            f"{k}: {v}" for k, v in sorted(r["procedencias"].items(), key=lambda x: -x[1])
        )
        partes = [
            f"{r['tramos_con_novedad']} de {r['tramos_con_estado']} tramos con novedad "
            f"({r['con_traza']} con traza)",
            f"procedencia declarada por el sitio: {procedencias}",
            f"{r['pasos']} pasos y {r['alertas_dnv']} alertas de Vialidad Nacional "
            "bajadas solo para contraste (no generan observaciones)",
        ]
        if r["procedencias_no_declaradas"]:
            partes.append(
                "procedencias nuevas sin declarar en config/ruta0.yaml: "
                + ", ".join(r["procedencias_no_declaradas"])
            )
        return ". ".join(partes)

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        cfg = cargar_config()
        geo = datos.get("geometria") or {}
        ahora = datetime.now(timezone.utc)

        observaciones = [
            obs
            for cid, capa in sorted((datos.get("capas") or {}).items())
            if (obs := self._observacion(cid, capa, geo.get(cid), cfg, ahora)) is not None
        ]
        log.info("ruta0: %d observaciones", len(observaciones))
        return observaciones

    def _observacion(
        self, cid: str, capa: dict, polilinea: str | None, cfg: dict, ahora: datetime
    ) -> Observacion | None:
        mapeo = cfg["colores"].get(capa.get("color"))
        if not mapeo or not mapeo.get("tipo"):
            return None
        tipo = TipoEvento(mapeo["tipo"])
        severidad = Severidad(mapeo["severidad"])
        if severidad == Severidad.CRITICA:  # defensa, no deberia pasar nunca
            severidad = SEVERIDAD_MAXIMA

        desde = (capa.get("desde") or "").strip()
        hasta = (capa.get("hasta") or "").strip()
        localidad = " - ".join(p for p in (desde, hasta) if p) or None

        ruta = ruta_publicada(capa.get("ruta"))
        provincia = provincia_de_url(capa.get("url"), cfg)
        etiqueta_fecha = (capa.get("fechaRel") or "").strip()
        publicado_en = fecha_relativa(etiqueta_fecha, ahora)
        procedencia = (capa.get("estadoSrc") or "sin declarar").strip()
        # El sitio no declara `#ea580c` en la leyenda del mapa: se dice, no se
        # disimula (ver la nota de `colores` en config/ruta0.yaml).
        leyenda = cfg["leyenda_declarada"].get(
            capa["color"], f"{capa['color']}, sin leyenda declarada por el sitio"
        )

        descripcion = (
            f"{ruta or 'sin ruta'} — {tipo.value.replace('_', ' ').upper()} "
            f"({leyenda}): {localidad or 'tramo sin nombrar'}. "
            f"Procedencia declarada por ruta0: {procedencia}"
            + (f" ({etiqueta_fecha})" if etiqueta_fecha else "")
        )

        # Geometria: la traza si el sitio la tiene; si no, el punto de arranque
        # del tramo, que tambien lo publica. Nada de puntos medios calculados.
        geom_wkt = wkt_de_polilinea(polilinea) if polilinea else None
        lat = lon = None
        if geom_wkt is None:
            lat, lon = capa.get("dLat"), capa.get("dLon")
            if not lat or not lon:  # 0 o None: no hay posicion
                lat = lon = None

        return Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            ruta=ruta,
            # ruta0 no publica jurisdiccion: no se deduce del prefijo.
            jurisdiccion=None,
            # Regla dura del proyecto: los km salen del texto o no salen. El
            # bloque `capas` no trae ni progresivas ni texto libre.
            km_desde=None,
            km_hasta=None,
            sentido=None,
            localidad=localidad,
            provincia=provincia,
            causa=None,
            # `vigencia_desde` sigue por compatibilidad con el dashboard
            # (deprecado, migracion 022). El fin lo pone `marcar_vencidos`.
            vigencia_desde=publicado_en,
            vigencia_hasta=None,
            # El parte describe el estado que se VIO en el tramo, no una
            # ventana anunciada ni pronosticada: la ventana empieza cuando se
            # reporto y no tiene fin declarado.
            ocurrido_desde=publicado_en,
            ocurrido_hasta=None,
            publicado_en=publicado_en,
            naturaleza_ventana=NaturalezaVentana.OBSERVADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            # ruta0 no informa probabilidad de ocurrencia (solo TomTom lo hace).
            probabilidad_ocurrencia=None,
            # El tipo VA en la llave a proposito. `clave_estable` es
            # `<fuente>:<id_externo>` y `_evento_por_clave_estable` NO compara
            # tipo: con la sola id del tramo, un tramo que pasa de corte parcial
            # a corte total colgaria la observacion nueva del evento viejo, que
            # sigue diciendo "parcial". Con el tipo adentro son dos hechos y
            # cada uno sigue su propio evento, igual que en
            # `_evento_por_id_externo`.
            id_externo=f"{cid}:{tipo.value}",
            lat=lat,
            lon=lon,
            geom_wkt=geom_wkt,
        )
