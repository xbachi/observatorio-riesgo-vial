"""Fuente `shn`: avisos de crecida del Servicio de Hidrografía Naval, en CAP.

Ver FUENTE.md para el contrato, la evidencia y los límites. Lo que hay que
saber para leer este archivo:

* Es una fuente de **hechos reportados** por una autoridad, así que va por el
  pipeline normal: `observations` -> `events`. No es una medición como `ina` o
  `ana`.
* La ventana es **`pronosticada`**: un aviso de crecida dice qué altura va a
  alcanzar el río dentro de unas horas, no qué altura tiene.
* Es la primera fuente del observatorio que **cancela sus propias alertas** en
  vez de dejarlas vencer por silencio. Todo el trabajo raro de este módulo es
  para que esa cancelación cierre el evento que corresponde.

LA PARTE QUE NO ES OBVIA: DE DÓNDE SALE LA IDENTIDAD DEL EPISODIO
=================================================================
CAP tiene dos mecanismos para esto y **el SHN no usa ninguno de los dos**:

* el `identifier` es `urn:oid:SHN<timestamp de sent>`, o sea que cambia en cada
  boletín. Un episodio de sudestada son varios boletines: usar el `identifier`
  como identidad daría un evento nuevo cada vez, que es el falso positivo que
  esta fuente venía a eliminar.
* `<cap:references>`, que es como CAP vincula una cancelación con lo cancelado,
  **no aparece en ningún boletín observado**.

Así que el hilo del episodio se reconstruye acá, y se reconstruye desde
`raw_documents`, que es la tabla append-only que el proyecto ya trata como
fuente de verdad:

    el último crudo de esta zona -> su `metadatos->>'episodio'` y `ciclo`
      * si ese boletín cerró (CESE) o estaba vacío  -> este abre un episodio nuevo
      * si venía abierto                            -> este continúa el mismo
      * si este dice "NUMERO 1"                     -> abre uno nuevo igual (control)

El `episodio` es el `sent` del PRIMER boletín del hilo, en ISO. La clave estable
que sale de ahí es `shn:<zona>:<episodio>` (vía `Observacion.id_externo`, que es
de donde `core.dedup.clave_estable_de_observacion` arma `<fuente>:<id_externo>`).

Se resuelve en `descargar()` y se guarda en `doc.metadatos` **a propósito**:
así `extraer()` es una función pura del documento, y `cli.py reprocess` —que
reconstruye el `DocumentoCrudo` desde la fila guardada, metadatos incluidos—
recalcula exactamente la misma clave y re-vincula el mismo evento en vez de
crear uno nuevo. Si la identidad se resolviera dentro de `extraer()` contra el
estado actual de la base, reprocesar un crudo viejo le daría otra identidad.

POR QUÉ EL CESE NO EMITE OBSERVACIÓN
====================================
`ejecutar_fuente` llama `extraer()` y después `persistir_extra(cur, doc)`, y
recién después inserta las observaciones. O sea que `persistir_extra` corre
ANTES de consolidar. Eso fija el diseño:

* el CESE devuelve `[]` en `extraer()` y cierra el evento en `persistir_extra`;
* si además emitiera una observación con la misma clave, `consolidar_observacion`
  la insertaría DESPUÉS del cierre y `_evento_por_clave_estable` **reabriría el
  evento que acabamos de cerrar** (reabrir un `vencido` es su comportamiento
  documentado y correcto). El cese se anularía a sí mismo.

No se pierde evidencia: el boletín de cese se guarda entero en `raw_documents`,
que es inmutable por trigger. Lo que no se crea es una observación que diría
"hay una crecida" cuando el boletín dice lo contrario.
"""

from __future__ import annotations

import logging
from typing import Iterable

import httpx

from core.db import obtener_conexion
from core.modelos import ExtraidoPor, NaturalezaVentana, Observacion, Severidad, TipoEvento
from core.runner import DocumentoCrudo, FuenteBase

from .cap import BoletinCap, Ciclo, ErrorCap, parsear

log = logging.getLogger(__name__)

CLAVE = "shn"
TIMEOUT_S = 45.0
REINTENTOS = 2

# HTTPS y User-Agent de navegador, las dos cosas obligatorias.
#
# Medido el 2026-08-16, y las dos veces el error es MUDO (no es un 500 que se
# note, es un 403 con cuerpo HTML que un parser de XML rechaza como si el dato
# no existiera):
#   * `http://` -> 301 a `https://`. httpx no sigue redirecciones por defecto.
#   * UA de curl/httpx sobre https -> **403** con una página de "Web Application
#     Firewall" de 35 kB. Con UA de Chrome, el mismo pedido da 200 y el XML.
# Una investigación previa dio estos endpoints por caídos justamente por esto.
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
ENCABEZADOS = {"User-Agent": UA, "Accept": "application/xml,text/xml,*/*"}

# Las dos zonas que publica el SHN. La clave corta (`rp`, `costa`) entra en la
# clave estable del evento, así que **no se puede cambiar** sin partir la
# identidad de los episodios ya guardados.
ZONAS: dict[str, dict[str, str]] = {
    "rp": {
        "url": "https://www.hidro.gob.ar/cap/CapRP_xml.asp",
        "nombre": "Río de la Plata",
    },
    "costa": {
        "url": "https://www.hidro.gob.ar/cap/CapCosta_xml.asp",
        "nombre": "Costa Atlántica Bonaerense",
    },
}

# Un aviso de crecida SÍ es agua sobre calzada: el boletín dice que el río va a
# estar N cm por encima de la tabla de marea sobre una franja costera, que es
# exactamente el mecanismo por el que se anegan los accesos al AMBA y la costa.
# Mismo criterio que `sources/smn` (ver `tipo_de_alerta`): el fenómeno mapea a
# un tipo vial sólo cuando el texto de la fuente afirma el anegamiento; si no,
# es contexto (`otro`) con la causa cargada y sin inventar el efecto.
PALABRAS_AGUA = ("CRECIDA", "SUDESTADA", "INUNDAC", "ANEGAM")

# Confianza del extractor en su lectura (NO probabilidad de ocurrencia; ver
# CLAUDE.md). Es un parser de XML estructurado sobre campos con nombre, sin
# LLM y sin heurística de texto para nada que se guarde: 0.95.
CONFIANZA_EXTRACCION = 0.95

SQL_ULTIMO_CRUDO = """
SELECT r.metadatos
  FROM raw_documents r
  JOIN sources s ON s.id = r.source_id
 WHERE s.clave = %s
   AND r.metadatos ->> 'zona' = %s
 ORDER BY r.capturado_en DESC, r.id DESC
 LIMIT 1
"""

# Cierra el episodio. `estado = 'vencido'` y no un estado nuevo: el enum
# `estado_evento` tiene activo|vencido|desmentido|dudoso y un cese es
# exactamente "esto terminó", no "esto era falso" (`desmentido` es un veredicto
# humano sobre la veracidad y no se toca desde una fuente).
#
# `vigencia_hasta` se pisa con el `sent` del cese aunque ya tuviera valor: la
# autoridad que emitió el aviso está diciendo cuándo termina de verdad, y eso
# gana sobre cualquier fin estimado antes.
#
# El `WHERE estado <> 'desmentido'` respeta el veredicto humano, igual que
# `_evento_por_clave_estable`.
SQL_CERRAR = """
UPDATE events
   SET estado = 'vencido',
       vigencia_hasta = %s,
       ultima_actualizacion = now()
 WHERE clave_estable = %s
   AND estado <> 'desmentido'
RETURNING id
"""


def es_agua_sobre_calzada(boletin: BoletinCap) -> bool:
    texto = " ".join(t for t in (boletin.evento, boletin.titular) if t).upper()
    return any(p in texto for p in PALABRAS_AGUA)


def tipo_de_boletin(boletin: BoletinCap) -> TipoEvento:
    return TipoEvento.AGUA_SOBRE_CALZADA if es_agua_sobre_calzada(boletin) else TipoEvento.OTRO


def clave_de_episodio(zona: str, episodio: str) -> str:
    """La `clave_estable` que va a terminar teniendo el evento del episodio."""
    return f"{CLAVE}:{id_externo_de_episodio(zona, episodio)}"


def id_externo_de_episodio(zona: str, episodio: str) -> str:
    return f"{zona}:{episodio}"


def resolver_episodio(boletin: BoletinCap, ultimo: dict | None) -> str | None:
    """Identidad del episodio al que pertenece `boletin`, o None si no aplica.

    `ultimo` son los `metadatos` del crudo anterior de la misma zona (o None si
    es el primero que vemos). Ver el docstring del módulo para el porqué.

    Devuelve None para el centinela vacío: no hay episodio que identificar.
    """
    if boletin.ciclo is Ciclo.VACIO or boletin.sent is None:
        return None

    previo = (ultimo or {}).get("episodio")
    ciclo_previo = (ultimo or {}).get("ciclo")

    # Un boletín "NUMERO 1" abre episodio aunque creamos que hay uno abierto.
    # Es el control contra un hilo que se nos quedó pegado (por ejemplo si nos
    # perdimos el cese por una corrida fallida).
    primero = boletin.numero_de_boletin == 1

    hilo_cortado = previo is None or ciclo_previo in (Ciclo.CESE.value, Ciclo.VACIO.value)

    if hilo_cortado or primero:
        # El episodio se nombra por el `sent` del boletín que lo abre.
        return boletin.sent.isoformat()
    return previo


class FuenteShn(FuenteBase):
    """Avisos de crecida del SHN (Río de la Plata y Costa Atlántica), en CAP."""

    clave = CLAVE
    itera_corredores = False
    # El hook cierra el episodio ante un CESE: es una mutacion de eventos, no
    # una serie, y un reproceso no cambia el estado de ningun evento.
    persistir_extra_en_reproceso = False

    def __init__(self) -> None:
        self._zonas_vacias: list[str] = []
        self._zonas_con_aviso: list[str] = []
        self._cerrados: list[int] = []
        self._fallos: list[str] = []

    # ---------------------------------------------------------------- descarga

    def _bajar(self, url: str) -> str:
        ultimo_error: Exception | None = None
        for intento in range(1, REINTENTOS + 1):
            try:
                r = httpx.get(
                    url,
                    headers=ENCABEZADOS,
                    timeout=TIMEOUT_S,
                    follow_redirects=True,  # http -> https, ver el comentario de UA
                )
                r.raise_for_status()
                return r.text
            except Exception as exc:
                ultimo_error = exc
                log.warning("shn: intento %d/%d falló para %s: %s",
                            intento, REINTENTOS, url, exc)
        raise RuntimeError(f"no se pudo bajar {url}: {ultimo_error}")

    def _ultimo_metadato(self, zona: str) -> dict | None:
        """Metadatos del crudo anterior de esta zona. None si no hay o si falla.

        Que un fallo de lectura devuelva None es deliberado: en el peor caso el
        episodio se abre de nuevo (un evento de más, visible), en vez de tirar
        la corrida entera y quedarnos sin el aviso.
        """
        try:
            con = obtener_conexion()
        except Exception as exc:
            log.warning("shn: sin base para resolver el episodio de %s: %s", zona, exc)
            return None
        try:
            with con.cursor() as cur:
                cur.execute(SQL_ULTIMO_CRUDO, (CLAVE, zona))
                fila = cur.fetchone()
            return (fila or {}).get("metadatos") or None
        except Exception:
            log.exception("shn: no se pudo leer el último crudo de %s", zona)
            return None
        finally:
            con.rollback()
            con.close()

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        for zona, cfg in ZONAS.items():
            try:
                xml = self._bajar(cfg["url"])
            except Exception as exc:
                self._fallos.append(f"{zona}: {exc}")
                log.exception("shn: no se pudo bajar la zona %s", zona)
                continue

            try:
                boletin = parsear(xml)
            except ErrorCap as exc:
                # El crudo se guarda igual: es evidencia y `reprocess` puede
                # volver sobre él cuando el parser mejore.
                self._fallos.append(f"{zona}: {exc}")
                log.warning("shn: boletín ilegible en %s: %s", zona, exc)
                yield DocumentoCrudo(
                    url=cfg["url"], contenido_texto=xml, content_type="text/xml",
                    metadatos={"zona": zona, "ciclo": Ciclo.DESCONOCIDO.value,
                               "error_parseo": str(exc)},
                )
                continue

            episodio = resolver_episodio(boletin, self._ultimo_metadato(zona))

            if boletin.vacio:
                self._zonas_vacias.append(zona)
            elif boletin.abre_o_sostiene:
                self._zonas_con_aviso.append(zona)

            metadatos = {
                "zona": zona,
                "zona_nombre": cfg["nombre"],
                "ciclo": boletin.ciclo.value,
                "episodio": episodio,
                "identifier": boletin.identifier,
                "sent": boletin.sent.isoformat() if boletin.sent else None,
                "msg_type": boletin.msg_type,
                "numero_de_boletin": boletin.numero_de_boletin,
            }
            yield DocumentoCrudo(
                url=cfg["url"],
                contenido_texto=xml,
                content_type="text/xml",
                id_externo=boletin.identifier,
                metadatos=metadatos,
            )

    # --------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Función PURA del documento (ver el docstring del módulo).

        Devuelve `[]` en tres casos, todos correctos:
          * centinela "no hay avisos": no hay hecho que reportar;
          * CESE: el hecho terminó, y emitir una observación lo reabriría;
          * boletín ilegible: ya quedó guardado el crudo.
        """
        texto = doc.contenido_texto or ""
        if not texto.strip():
            return []
        try:
            boletin = parsear(texto)
        except ErrorCap as exc:
            log.warning("shn: no se pudo extraer de %s: %s", doc.url, exc)
            return []

        if not boletin.abre_o_sostiene:
            return []

        meta = doc.metadatos or {}
        zona = meta.get("zona")
        episodio = meta.get("episodio")
        if not zona or not episodio:
            # Sin identidad de episodio no se emite: un evento sin clave
            # estable de esta fuente se re-crearía en cada boletín, que es
            # justo lo que hay que evitar. Se ve en la nota de la corrida.
            log.warning("shn: boletín %s sin episodio resuelto, no se emite",
                        boletin.identifier)
            return []

        area = boletin.area_principal
        return [
            Observacion(
                tipo=tipo_de_boletin(boletin),
                descripcion_original=boletin.texto_completo(),
                causa=boletin.evento,
                # El SHN NO publica ruta ni progresiva. Se dejan en None: el
                # evento se ubica por el polígono del área. Inventar una ruta
                # a partir del `areaDesc` sería exactamente "inferir km".
                ruta=None,
                km_desde=None,
                km_hasta=None,
                localidad=area.descripcion if area else None,
                provincia=None,
                # `publicado_en` es el `sent` del boletín: la autoridad dice
                # cuándo lo emitió, no hace falta estimarlo.
                publicado_en=boletin.sent,
                # Vigente desde que se emite. El fin sólo si el boletín trae
                # `<cap:expires>` (ningún boletín observado lo trae): si no,
                # queda None y lo cierra el CESE, o la regla de vencimiento por
                # silencio. NUNCA se parsean los horarios del texto libre.
                vigencia_desde=boletin.sent,
                vigencia_hasta=boletin.expira,
                # Un aviso de crecida dice qué va a pasar dentro de unas horas.
                naturaleza_ventana=NaturalezaVentana.PRONOSTICADA,
                # `Unknown` en CAP -> None. No se deriva del texto.
                severidad=Severidad(boletin.severidad) if boletin.severidad else None,
                extraido_por=ExtraidoPor.REGLA,
                confianza_extraccion=CONFIANZA_EXTRACCION,
                # De acá sale `clave_estable = shn:<zona>:<episodio>`.
                id_externo=id_externo_de_episodio(zona, episodio),
                geom_wkt=area.polygon_wkt if area else None,
            )
        ]

    # -------------------------------------------------------------- cierre CESE

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        """Cierra el episodio cuando el boletín es un CESE.

        En dry-run el runner pasa `cur=None`: se imprime lo que se haría y no
        se escribe.
        """
        meta = doc.metadatos or {}
        if meta.get("ciclo") != Ciclo.CESE.value:
            return None

        zona, episodio = meta.get("zona"), meta.get("episodio")
        if not zona or not episodio:
            log.warning("shn: CESE sin episodio resuelto, no hay qué cerrar")
            return None

        clave = clave_de_episodio(zona, episodio)
        sent = meta.get("sent")

        if cur is None:
            print(f"[dry-run] shn: el CESE cerraría el evento con clave {clave}")
            return None

        cur.execute(SQL_CERRAR, (sent, clave))
        cerrados = [f["id"] for f in cur.fetchall()]
        self._cerrados.extend(cerrados)
        if cerrados:
            log.info("shn: CESE cerró el/los evento(s) %s (clave %s)", cerrados, clave)
        else:
            # Que no haya nada que cerrar es normal y NO es un error: pasa si
            # el episodio ya se había vencido por silencio y se limpió, o si el
            # cese llega en la primera corrida que hacemos.
            log.info("shn: CESE sin evento abierto para la clave %s", clave)
        return None

    # ------------------------------------------------------------------- resumen

    def nota(self) -> str | None:
        partes: list[str] = []
        if self._zonas_con_aviso:
            partes.append(f"con aviso: {', '.join(sorted(set(self._zonas_con_aviso)))}")
        if self._zonas_vacias:
            partes.append(f"sin avisos: {', '.join(sorted(set(self._zonas_vacias)))}")
        if self._cerrados:
            partes.append(f"cerrados por CESE: {sorted(set(self._cerrados))}")
        if self._fallos:
            partes.append(f"fallos: {'; '.join(self._fallos)}")
        return " — ".join(partes) if partes else None
