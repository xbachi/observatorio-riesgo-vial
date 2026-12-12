"""Fuente `smn_acp`: Avisos a muy Corto Plazo (ACP) del SMN.

La unica anticipacion de 1 a 3 horas que ingiere el observatorio. El resto de
lo que sabemos del clima llega con 24 h (`smn_alertas`) o es medicion. Un ACP
dice "esta celda esta sobre esta area y en las proximas horas la tapa".

Se lee de la capa `Hosted/SMN_aviso_corto_plazo/FeatureServer/0` del portal GIS
del Ministerio de Seguridad (SINAME), autenticada con `ClienteSiname`. Ver
FUENTE.md para la evidencia de por que esa y no otra.

LO QUE HAY QUE SABER PARA LEER ESTE ARCHIVO
===========================================
Todo lo raro de este modulo sale de UN hecho documentado por el propio SMN en
la Nota Tecnica SMN 2022-134 ("Caracterizacion de los Avisos meteorologicos a
muy Corto Plazo en el Periodo 2014-2021"), seccion 3.2:

    "El origen de este problema reside en parte en la actual imposibilidad de
     cancelar un ACP en vigencia y/o de actualizar la forma del mismo."

O sea: **un ACP es inmutable**. No se re-emite con la ventana extendida, no se
corrige, no se cancela. Se emite una vez, vale 1, 2 o 3 horas y se apaga solo.
Eso decide las tres cosas importantes de esta fuente:

1. **La identidad.** Como el ACP no cambia, su identidad es su contenido: la
   hora de emision + el titulo + donde cae. Es la misma llave que usa el SMN
   en su propia Nota Tecnica para desduplicar su archivo historico ("Cuando la
   fecha, hora y titulo del ACP eran iguales, se eliminaron las filas
   duplicadas dejando solo una entrada por cada ACP"). Con la capa
   refrescandose cada 5 minutos, esto es lo que evita cientos de eventos
   duplicados por dia: el mismo ACP visto 12 veces por hora da SIEMPRE la
   misma `clave_estable` y por lo tanto UN evento.

   Y al reves, y esto importa igual: un ACP nuevo dibujado encima de uno
   vigente (el solapamiento que la Nota Tecnica describe como problema) es
   OTRO aviso, no una actualizacion del anterior. Por eso la identidad NO se
   reconstruye por continuidad geometrica entre corridas, que fue la primera
   idea y habria fusionado dos avisos distintos en uno.

2. **La ventana.** La duracion (1, 2 o 3 h desde la emision) la elige el
   pronosticador y **no se publica en ningun campo**. Asi que `ocurrido_hasta`
   queda en NULL: no se inventa. Lo unico que si esta publicado es la COTA:
   ningun ACP dura mas de 3 h. Esa cota va a `vigencia_hasta` (la columna
   deprecada que `marcar_vencidos` usa como regla 1) para que un aviso no se
   quede vivo las 6 h de la regla de silencio.

3. **El fin real.** Como el ACP no se cancela, la unica senal de que termino
   es que **desaparece de la capa**. `persistir_extra` cierra los eventos
   activos de esta fuente cuya clave ya no esta en el snapshot. Es el mismo
   lugar donde `shn` cierra por CESE, con la diferencia de que aca el cese es
   una ausencia y no un boletin.

POR QUE EL DOCUMENTO LLEVA EL `lastEditDate` ADENTRO
====================================================
El runner dedupea los crudos por `contenido_hash` y **se saltea el documento
repetido antes de llamar a `persistir_extra`** (ver `core/runner.py`, el
`continue` del `SELECT id FROM raw_documents WHERE contenido_hash`). El
snapshot sin avisos es byte a byte identico siempre, asi que el caso que mas
importa —"se apagaron todos los avisos"— nunca habria llegado al cierre.

Por eso el documento envuelve el GeoJSON junto con el `editingInfo.lastEditDate`
de la capa, que cambia cuando y solo cuando el ETL del Ministerio escribe. Un
snapshot vacio que sigue vacio es identico y se saltea (no escribe nada); el
snapshot vacio del momento en que se apagaron los avisos trae otro
`lastEditDate` y si entra. Cuesta un GET mas por corrida.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.http import ClaseFallo, clasificar_fallo, pausa_indicada
from core.runner import DocumentoCrudo, FuenteBase

from ..siname.cliente import ClienteSiname, consultar_geojson

log = logging.getLogger(__name__)

CLAVE = "smn_acp"

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/"
    "SMN_aviso_corto_plazo/FeatureServer/0"
)

# El SMN emite en Hora Oficial Argentina (Nota Tecnica 2022-134: "Fecha y hora
# en que fue emitido el ACP en Hora Oficial Argentina (HOA)"). `dc_date` es un
# campo de TEXTO en la capa, asi que si viene sin offset se interpreta ART.
TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

# Cota superior de validez publicada por el SMN (Tabla II de la Nota Tecnica:
# desde el 17/11/2021 el plazo es "1, 2 o 3 horas a partir del momento de la
# emision, la eleccion queda a criterio del pronosticador"). NO es la duracion
# del aviso —esa no se publica— sino el maximo posible. Ver `_ventana`.
HORAS_VALIDEZ_MAXIMA = 3

# Un ACP viejo no deberia estar en la capa (la capa publica lo vigente). Si
# aparece uno emitido hace mucho mas que la cota, es senal de que el ETL quedo
# pegado o de que `dc_date` no esta en la zona horaria que creemos. Se avisa en
# la nota de la corrida en vez de fallar: el aviso se ingiere igual.
HORAS_EMISION_SOSPECHOSA = 12

# El extractor lee campos con nombre, pero `tipo` y `severidad` salen de
# matchear palabras contra la lista oficial de titulos (Tabla A.II), que la
# propia Nota Tecnica documenta con erratas ("RAGAFAS", "CIADA DE GRANIZO") y
# con una opcion 14 de texto libre. Por eso 0.9 y no el 0.95 de `smn_alertas`.
CONFIANZA_EXTRACCION = 0.9

# --------------------------------------------------------------------------
# Vocabulario oficial de los titulos (Nota Tecnica SMN 2022-134, Tabla A.II)
# --------------------------------------------------------------------------
# Los umbrales que el SMN asocia a cada titulo, textuales:
#   TORMENTAS FUERTES  -> rafagas 60-90 km/h | 20-40 mm en 1 h | granizo 0,1-2 cm
#   TORMENTAS SEVERAS  -> rafagas >90 km/h   | >40 mm en 1 h   | granizo >2 cm
#                         | posible formacion de tornados F1 o superior
# El adjetivo ES la escala de intensidad: la Nota Tecnica dice que "la
# categoria 'tormenta fuerte' o 'tormenta severa' indica el nivel de intensidad
# de los fenomenos". No se inventa nada al mapearlo; lo que si se pierde es
# resolucion (dos niveles publicados contra cuatro nuestros).
SEVERIDAD_POR_INTENSIDAD = (
    ("sever", Severidad.CRITICA),
    ("fuerte", Severidad.ALTA),
)

# Fenomenos, en el orden en que se resuelve el `tipo` cuando el titulo trae
# varios (que es lo normal: los titulos combinan lluvia + rafagas + granizo).
#
# El orden es por impacto VIAL, no por peligrosidad meteorologica:
#   1. rafagas -> `viento_fuerte`. Es lo que vuelca un camion. El umbral del
#      propio SMN empieza en 60 km/h y el de "severas" en 90.
#   2. lluvias intensas -> `agua_sobre_calzada`. El titulo del SMN implica
#      "precipitacion acumulada entre 20 y 40 mm en 1 hora" (o >40 en severas),
#      o sea que el titulo YA es una afirmacion de acumulado. Es el mismo
#      criterio que `sources/smn` y `sources/shn`: el fenomeno mapea a un tipo
#      vial solo cuando la fuente afirma el mecanismo, no por analogia.
#   3. el resto (granizo, tornados, actividad electrica) -> `otro` con la causa
#      cargada. Un granizo no corta la calzada por si mismo y no hay tipo
#      nuestro para el, inventar uno seria peor que dejarlo como contexto.
FENOMENOS_VIALES = (
    (("rafaga", "viento"), TipoEvento.VIENTO_FUERTE),
    (("lluvia", "precipitacion"), TipoEvento.AGUA_SOBRE_CALZADA),
    (("niebla", "visibilidad", "neblina"), TipoEvento.VISIBILIDAD_REDUCIDA),
    (("nieve", "nevada"), TipoEvento.NIEVE_HIELO),
)

SIN_TITULO = "sin-titulo"
SIN_FECHA = "sin-fecha"

# Cierra los eventos de esta fuente que ya no estan en el snapshot. Mismo
# criterio que `sources/shn`: `vencido` y no un estado nuevo (un aviso que se
# apaga "termino", no "era mentira"), y `estado <> 'desmentido'` para respetar
# el veredicto humano.
#
# `least(vigencia_hasta, now())` y no un pisotazo: los dos valores son cotas
# nuestras y se toma la mas ajustada. `vigencia_hasta` traia emision + 3 h, que
# es el MAXIMO que el SMN declara; `now()` es el momento en que vimos que ya no
# estaba, que para un aviso de 1 o 2 h es mucho mas cerca de la verdad. Y si
# alguna vez el aviso siguiera en la capa despues de su cota, `least` impide
# afirmar que duro mas de lo que el organismo permite. En Postgres `least`
# ignora los NULL, asi que un evento sin cota queda con `now()`.
#
# El `LIKE` sobre el prefijo es exacto: TODA observacion de esta fuente lleva
# `id_externo`, asi que `clave_estable_de_observacion` siempre devuelve
# `smn_acp:<...>` y ningun evento nuestro queda sin ese prefijo.
SQL_CERRAR_AUSENTES = """
UPDATE events
   SET estado = 'vencido',
       vigencia_hasta = least(vigencia_hasta, now()),
       ultima_actualizacion = now()
 WHERE clave_estable LIKE %s
   AND estado = 'activo'
   AND NOT (clave_estable = ANY(%s))
RETURNING id, clave_estable
"""


# --------------------------------------------------------------------------
# Helpers puros
# --------------------------------------------------------------------------


def _texto(valor) -> str | None:
    if valor is None:
        return None
    limpio = " ".join(str(valor).split()).strip()
    return limpio or None


def normalizar(texto: str | None) -> str:
    """Minusculas, sin acentos y con espacios colapsados.

    Los titulos del SMN vienen en mayusculas, con acentos inconsistentes y con
    erratas documentadas por el propio organismo. Se normaliza para matchear y
    para armar la llave; el texto original se guarda tal cual en la
    descripcion.
    """
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", " ".join(str(texto).split()))
    return "".join(c for c in plano if not unicodedata.combining(c)).lower()


def parsear_fecha(valor) -> datetime | None:
    """`dc_date` -> datetime con zona. None si no se puede leer.

    `dc_date` es un campo de TEXTO en la capa (no un `esriFieldTypeDate`), asi
    que el formato lo fija quien haya escrito el ETL y no hay contrato. Se
    aceptan las formas que se pueden distinguir sin ambiguedad y **si no hay
    offset se asume ART**, que es lo que el SMN declara emitir (HOA).

    `dd/mm/yyyy` se lee al reves que `mm/dd/yyyy` y no hay forma de
    distinguirlos en el dia 1-12; se elige dd/mm porque es el formato argentino
    y el que muestra el propio sitio del SMN ("31/07/2026 18:32h").
    """
    if valor is None:
        return None
    if isinstance(valor, (int, float)):  # epoch en milisegundos
        try:
            return datetime.fromtimestamp(float(valor) / 1000, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    crudo = _texto(valor)
    if not crudo:
        return None

    texto = crudo.replace("Z", "+00:00").replace("h", "").strip()
    try:
        fecha = datetime.fromisoformat(texto)
    except ValueError:
        fecha = None
        for formato in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
                        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                fecha = datetime.strptime(texto, formato)
                break
            except ValueError:
                continue
    if fecha is None:
        log.warning("smn_acp: dc_date ilegible %r", crudo)
        return None
    if fecha.tzinfo is None:
        fecha = fecha.replace(tzinfo=TZ_ART)
    return fecha


def tipo_de_titulo(titulo: str | None) -> TipoEvento:
    """Tipo vial del ACP, leido del titulo oficial. Ver `FENOMENOS_VIALES`."""
    plano = normalizar(titulo)
    for palabras, tipo in FENOMENOS_VIALES:
        if any(p in plano for p in palabras):
            return tipo
    return TipoEvento.OTRO


def severidad_de_titulo(titulo: str | None) -> Severidad | None:
    """`severas` -> critica, `fuertes` -> alta. None si el titulo no lo dice.

    None y no un default: la opcion 14 del SMN es texto libre y ahi el
    organismo no declara intensidad. Inventarle una seria decir que el SMN
    dijo algo que no dijo (mismo criterio que `shn` con `severity=Unknown`).
    """
    plano = normalizar(titulo)
    for marca, severidad in SEVERIDAD_POR_INTENSIDAD:
        if marca in plano:
            return severidad
    return None


def _geometria(geometry: dict | None):
    """GeoJSON -> objeto shapely, o None si no sirve."""
    if not geometry or not geometry.get("coordinates"):
        return None
    from shapely.geometry import shape

    try:
        forma = shape(geometry)
    except Exception:
        log.warning("smn_acp: geometria ilegible %r", str(geometry)[:120])
        return None
    return None if forma.is_empty else forma


def ancla_geografica(forma) -> str:
    """Centroide redondeado a 0,1 grados (~11 km), para la llave del aviso.

    Grueso A PROPOSITO. El ACP no se puede actualizar, asi que su poligono no
    cambia entre corridas; lo que si puede cambiar es la precision con la que
    el ETL del Ministerio lo reescribe. A 0,1 grados eso no mueve la llave, y
    a la vez alcanza para separar dos ACP simultaneos con el mismo titulo en
    provincias distintas, que es lo unico que la fecha + titulo no separa.
    """
    if forma is None:
        return "sin-geom"
    centro = forma.centroid
    return f"{centro.y:.1f},{centro.x:.1f}"


def clave_de_aviso(titulo: str | None, emision: datetime | None, forma) -> str:
    """`id_externo` del ACP: hora de emision + titulo + donde cae.

    De aca sale `events.clave_estable = "smn_acp:<esto>"` via
    `core.dedup.clave_estable_de_observacion`.

    Es la llave que hace que la capa, refrescandose cada 5 minutos, no genere
    un evento nuevo por refresco: los tres componentes son propiedades del
    HECHO (el aviso emitido), no de la corrida que lo vio, y ninguno cambia
    mientras el aviso este vigente porque el SMN **no puede actualizar un ACP
    en vigencia** (Nota Tecnica 2022-134). Ver el docstring del modulo.

    Sin `dc_date` legible la llave queda degradada (`sin-fecha`): dos ACP con
    el mismo titulo sobre la misma area en dias distintos colapsarian en un
    evento. Se prefiere eso a no emitir el aviso —es la fuente mas anticipada
    que tenemos— y queda contado en la nota de la corrida.
    """
    fecha = emision.astimezone(TZ_ART).isoformat() if emision else SIN_FECHA
    nombre = normalizar(titulo)[:60] or SIN_TITULO
    return f"{fecha}|{nombre}|{ancla_geografica(forma)}"


def clave_estable(id_externo: str) -> str:
    """La `clave_estable` que va a terminar teniendo el evento."""
    return f"{CLAVE}:{id_externo}"


def _ventana(emision: datetime | None) -> tuple[datetime | None, datetime | None]:
    """(`ocurrido_desde`, cota de `vigencia_hasta`) a partir de la emision.

    * `ocurrido_desde` = la emision. Un ACP describe lo que pasa **desde que se
      emite** y durante las proximas horas; no hay un "empieza mas tarde".
    * el fin del fenomeno (`ocurrido_hasta`) queda en **None**: el SMN elige 1,
      2 o 3 h por aviso y no publica cual eligio. Inventarlo seria exactamente
      "inferir horarios".
    * lo que si se devuelve es la COTA publicada (emision + 3 h), que el
      llamador pone en `vigencia_hasta`. Ver el docstring del modulo.
    """
    if emision is None:
        return None, None
    return emision, emision + timedelta(hours=HORAS_VALIDEZ_MAXIMA)


def avisos_del_documento(datos: dict) -> list[dict]:
    """Features del envoltorio que arma `descargar` (o de un GeoJSON pelado).

    Acepta las dos formas para que `reprocess` y los tests puedan trabajar
    tanto con el documento nuestro como con la respuesta cruda de la capa.
    """
    if not isinstance(datos, dict):
        return []
    coleccion = datos.get("geojson") if "geojson" in datos else datos
    if not isinstance(coleccion, dict):
        return []
    return list(coleccion.get("features") or [])


def _identidad_de_feature(feature: dict) -> str | None:
    """`id_externo` de un feature, o None si el feature no es un aviso."""
    props = feature.get("properties") or {}
    titulo = _texto(props.get("title"))
    descripcion = _texto(props.get("descriptio"))
    if not titulo and not descripcion:
        return None
    return clave_de_aviso(
        titulo,
        parsear_fecha(props.get("dc_date")),
        _geometria(feature.get("geometry")),
    )


def claves_vigentes(datos: dict) -> list[str]:
    """`clave_estable` de cada aviso del snapshot, sin repetir y en orden.

    Funcion PURA y sin contadores: la usa `persistir_extra` para saber que NO
    cerrar. Se mantiene aparte de `extraer` a proposito — llamar a `extraer`
    dos veces por documento (el runner ya lo llamo) inflaria los contadores de
    la nota. Hay un test que exige que las dos vias den exactamente la misma
    lista, que es lo que impide que se separen.
    """
    claves: list[str] = []
    for feature in avisos_del_documento(datos):
        identidad = _identidad_de_feature(feature)
        if identidad is None:
            continue
        clave = clave_estable(identidad)
        if clave not in claves:
            claves.append(clave)
    return claves


# --------------------------------------------------------------------------


class FuenteSmnAcp(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por ACP vigente."""

    clave = CLAVE
    itera_corredores = False  # la capa es nacional
    # `persistir_extra` cierra los avisos que ya no estan en la capa: con un
    # crudo viejo cerraria hoy lo que ese dia no existia. Ver el hook.
    persistir_extra_en_reproceso = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        self._vistos = 0
        self._sin_fecha = 0
        self._duplicados = 0
        self._sospechosos = 0
        self._cerrados: list[int] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente

        # El `lastEditDate` se lee ANTES que los features a proposito: asi el
        # snapshot siempre es igual o mas nuevo que la marca que lo acompaña.
        # Al reves, un ETL que escribiera entre las dos llamadas nos dejaria
        # una marca nueva pegada a un contenido viejo, y el ciclo siguiente
        # (mismo contenido, misma marca) se saltearia por `contenido_hash`.
        try:
            meta = cliente.get(URL_CAPA)
            ultima_edicion = (meta.get("editingInfo") or {}).get("lastEditDate")
        except Exception as exc:
            if (clasificar_fallo(exc) in {ClaseFallo.RATE_LIMIT, ClaseFallo.AUTH}
                    or pausa_indicada(exc)):
                raise
            log.warning("smn_acp: no se pudo leer editingInfo de la capa", exc_info=True)
            ultima_edicion = None

        coleccion = consultar_geojson(cliente, URL_CAPA, where="1=1")
        cantidad = len(coleccion.get("features") or [])
        log.info("smn_acp: %d aviso(s) vigente(s)", cantidad)
        self._contar_emisiones_raras(coleccion)

        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where=1=1",
            contenido_texto=json.dumps(
                {
                    "capa": URL_CAPA,
                    "last_edit_date": ultima_edicion,
                    "geojson": coleccion,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            content_type="application/json",
            metadatos={
                "capa": URL_CAPA,
                "cantidad_avisos": cantidad,
                "last_edit_date": ultima_edicion,
            },
        )

    def _contar_emisiones_raras(self, coleccion: dict) -> None:
        """Avisa (en la nota) si la capa trae emisiones fuera de rango.

        Un ACP vale como mucho 3 h, asi que la capa no deberia tener nada
        emitido hace 12 h ni nada emitido en el futuro. Si aparece, o el ETL
        del Ministerio quedo pegado o `dc_date` no esta en la zona horaria que
        creemos. Se cuenta y se sigue: el aviso se ingiere igual, pero el
        problema queda visible en `ingestion_runs.nota` en vez de mudo.

        Va en `descargar` y no en `extraer` para que `extraer` siga siendo una
        funcion pura del documento (sin mirar el reloj).
        """
        ahora = datetime.now(timezone.utc)
        for feature in coleccion.get("features") or []:
            emision = parsear_fecha((feature.get("properties") or {}).get("dc_date"))
            if emision is None:
                continue
            horas = (ahora - emision).total_seconds() / 3600
            if horas > HORAS_EMISION_SOSPECHOSA or horas < -1:
                self._sospechosos += 1
                log.warning(
                    "smn_acp: aviso con emision %s (%.1f h respecto de ahora)",
                    emision.isoformat(), horas,
                )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        """Funcion PURA del documento: no mira la base ni el reloj.

        Es lo que hace que `cli.py reprocess` reconstruya exactamente las
        mismas claves estables y re-vincule los mismos eventos (migracion 038).
        """
        if not doc.contenido_texto:
            return []
        try:
            datos = json.loads(doc.contenido_texto)
        except ValueError:
            log.warning("smn_acp: documento no es JSON (%s)", doc.url)
            return []

        observaciones: list[Observacion] = []
        claves: set[str] = set()
        for feature in avisos_del_documento(datos):
            obs = self._observacion(feature)
            if obs is None:
                continue
            if obs.id_externo in claves:
                # Dos features con la misma identidad en el mismo snapshot:
                # mismo aviso duplicado por el ETL. Se cuenta y se descarta uno.
                self._duplicados += 1
                continue
            claves.add(obs.id_externo)
            observaciones.append(obs)

        self._vistos = len(observaciones)
        return observaciones

    def _observacion(self, feature: dict) -> Observacion | None:
        props = feature.get("properties") or {}
        titulo = _texto(props.get("title"))
        descripcion = _texto(props.get("descriptio"))
        if not titulo and not descripcion:
            # Sin titulo ni descripcion no hay aviso que reportar: es un
            # registro vacio del ETL, no un hecho.
            return None

        forma = _geometria(feature.get("geometry"))
        emision = parsear_fecha(props.get("dc_date"))
        if emision is None:
            self._sin_fecha += 1
        desde, cota = _ventana(emision)

        cabecera = titulo or "Aviso a muy corto plazo"
        if emision is not None:
            cabecera = f"{cabecera} (emitido {emision.astimezone(TZ_ART).isoformat()})"

        return Observacion(
            tipo=tipo_de_titulo(titulo or descripcion),
            descripcion_original=f"{cabecera}: {descripcion}" if descripcion else cabecera,
            # El ACP es un poligono sobre el territorio. El SMN no publica ruta
            # ni progresiva y el cruce con `red_vial` lo hace el motor por
            # geometria: aca no se infiere ni un km.
            ruta=None,
            km_desde=None,
            km_hasta=None,
            # La capa no publica localidad ni provincia (los campos son
            # `title`, `link`, `descriptio` y `dc_date`, nada mas). No se
            # derivan del poligono.
            localidad=None,
            provincia=None,
            causa=titulo,
            # `publicado_en`: la autoridad dice cuando lo emitio.
            publicado_en=emision,
            # DEPRECADOS pero vivos: `marcar_vencidos` usa `vigencia_hasta`
            # como regla 1. Se carga la COTA publicada (emision + 3 h), no una
            # duracion inventada: ver `_ventana` y el docstring del modulo.
            vigencia_desde=desde,
            vigencia_hasta=cota,
            # El fenomeno todavia no paso: es nowcasting a 1-3 h.
            ocurrido_desde=desde,
            ocurrido_hasta=None,
            naturaleza_ventana=NaturalezaVentana.PRONOSTICADA,
            severidad=severidad_de_titulo(titulo),
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA_EXTRACCION,
            # El SMN no publica probabilidad de ocurrencia (solo TomTom lo
            # hace, ver CLAUDE.md). None, que NO es lo mismo que 0.
            probabilidad_ocurrencia=None,
            id_externo=clave_de_aviso(titulo, emision, forma),
            geom_wkt=forma.wkt if forma is not None else None,
        )

    # ------------------------------------------------------------------ cierre

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> dict | None:
        """Cierra los avisos que ya no estan en la capa.

        El SMN no puede cancelar un ACP (Nota Tecnica 2022-134), asi que la
        unica senal de que termino es que desaparecio del snapshot. Sin esto un
        aviso de 1 hora se quedaria vivo hasta la cota de 3 h o hasta la regla
        de silencio, que para un producto de nowcasting es justo el falso
        positivo que lo vuelve inutil.

        Es reversible por construccion: la clave se deriva del contenido del
        aviso, asi que si el aviso vuelve a aparecer (por ejemplo porque
        cayeramos justo en el medio de una reescritura del ETL)
        `dedup._evento_por_clave_estable` reabre EL MISMO evento. Un cierre de
        mas cuesta una revision, no un evento duplicado.

        `reprocess` no llama a este hook (`persistir_extra_en_reproceso = False`,
        ver `core/runner.reprocesar_raw_document`), asi que reprocesar un crudo
        viejo no puede cerrar nada de hoy.

        Devuelve `None` a proposito: los contadores de `ingestion_runs` cuentan
        DOCUMENTOS, y lo que se cierra aca son eventos.
        """
        try:
            datos = json.loads(doc.contenido_texto or "{}")
        except ValueError:
            log.warning("smn_acp: documento ilegible, no se cierra nada")
            return None
        claves = claves_vigentes(datos)

        if cur is None:
            print(
                f"\n[dry-run] smn_acp: {len(claves)} aviso(s) vigente(s); "
                "se cerrarian los eventos activos de la fuente que no esten en "
                "esta lista. No se escribe nada."
            )
            return None

        cur.execute(SQL_CERRAR_AUSENTES, (f"{CLAVE}:%", claves))
        cerrados = cur.fetchall()
        self._cerrados.extend(f["id"] for f in cerrados)
        if cerrados:
            log.info(
                "smn_acp: %d aviso(s) desaparecieron de la capa y se cerraron: %s",
                len(cerrados), [f["id"] for f in cerrados],
            )
        return None

    # ----------------------------------------------------------------- resumen

    def nota(self) -> str | None:
        partes = [f"avisos vigentes: {self._vistos}"]
        if self._cerrados:
            partes.append(f"cerrados por ausencia: {sorted(set(self._cerrados))}")
        if self._sin_fecha:
            partes.append(f"sin dc_date legible (clave degradada): {self._sin_fecha}")
        if self._duplicados:
            partes.append(f"duplicados en el snapshot: {self._duplicados}")
        if self._sospechosos:
            partes.append(f"emision fuera de rango: {self._sospechosos}")
        return " — ".join(partes)
