"""Fuente `smn_alertas`: alertas y avisos del SMN publicados en el portal GIS.

Capa `Hosted/Alertas_SMN/FeatureServer/0` del portal del Ministerio de
Seguridad (SINAME), autenticada, 168 poligonos de zona. Ver FUENTE.md.

La alerta es por **zona meteorologica**, no por ruta: `ruta` siempre queda en
None y la posicion es el poligono completo. Sirve para contexto y anticipacion,
no para localizar un corte.

---------------------------------------------------------------------------
Una alerta LEVANTADA se cierra; no se espera a su fin declarado
---------------------------------------------------------------------------
La capa es un SNAPSHOT: 168 zonas x 4 dias con el nivel de cada fenomeno. Que
una zona-dia deje de tener nivel >= amarillo no es silencio de la fuente, es la
fuente diciendo que **ya no hay alerta ahi**. Hasta la auditoria del 2026-08-19
eso no se leia: el evento seguia `activo` hasta su `ocurrido_hasta` declarado
(las 00:00 del dia siguiente al de la ventana) y hasta entonces seguia
aportando `alerta_smn`, que es la señal mas grande del motor.

Medido ese dia: **17 eventos zona-dia activos que el portal ya habia levantado**
(9 de nevadas amarillo en el NOA, 2 de viento, 6 de lluvia), todos con
`ocurrido_hasta` el 20 o el 21/08 y su ultima observacion entre las 01:28 y las
05:51. El motor los estaba usando para calcular probabilidad a las 12:06.

El cierre va por `persistir_extra`, con el mismo patron que `dnv_obras`, `shn` y
`smn_acp`; y por eso mismo `persistir_extra_en_reproceso = False` (ver la
declaracion en la clase).
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from core.dedup import clave_estable_de_observacion
from core.geoservicios import serializar_estable
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    Severidad,
    TipoEvento,
)
from core.runner import DocumentoCrudo, FuenteBase

from ..siname.cliente import ClienteSiname, consultar_geojson

log = logging.getLogger(__name__)

URL_CAPA = (
    "https://gis.minseg.gob.ar/server/rest/services/Hosted/Alertas_SMN/FeatureServer/0"
)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

CONFIANZA = 0.95  # los campos son categoricos, no hay parseo de texto libre

# Codigo de fenomeno del SMN -> nombre. Verificado contra la simbologia del
# propio portal (items "Alerta Lluvias 24 hs", "Alerta Viento 24 hs", ...),
# no inferido. Los campos son `max_level<N>_<cod>` y `desc<N>_<cod>` con
# N = 1..4, la ventana, que se corresponde con `date1`..`date4`.
FENOMENOS = {
    "37": "Lluvias",
    "39": "Viento",
    "40": "Advertencias",
    "41": "Tormentas",
    "42": "Nevadas",
    "47": "Viento Zonda",
}

# Fenomenos con tipo fijo. El resto se decide por el texto del aviso.
TIPOS_FIJOS = {
    "39": TipoEvento.VIENTO_FUERTE,
    "47": TipoEvento.VIENTO_FUERTE,
    "42": TipoEvento.NIEVE_HIELO,
}

# Escala de color del SMN: 1 = sin alerta.
COLORES = {
    "3": ("Amarillo", Severidad.MEDIA),
    "4": ("Naranja", Severidad.ALTA),
    "5": ("Rojo", Severidad.CRITICA),
}
# `heatlevel` / `cold_level` usan otra escala, corrida en uno.
COLORES_TEMPERATURA = {
    "2": ("Amarillo", Severidad.MEDIA),
    "3": ("Naranja", Severidad.ALTA),
    "4": ("Rojo", Severidad.CRITICA),
}

# Temperaturas extremas: un solo nivel (no hay ventanas) y su propio `*_update`.
TEMPERATURAS = {
    "heat": ("heatlevel", "Altas temperaturas"),
    "cold": ("cold_level", "Bajas temperaturas"),
}

SIN_DATOS = "sin datos"

# Prefijo de `events.clave_estable` de esta fuente (ver
# `dedup.clave_estable_de_observacion`, formato 1: `<fuente>:<id_externo>`).
PREFIJO_CLAVE = "smn_alertas:"

# El aviso desaparecio del snapshot: el SMN lo levanto. `vencido` y no un estado
# nuevo, igual que `dnv_obras`/`shn`/`smn_acp`.
#
# Sobre los ejes temporales, y esto es lo delicado:
#
# * `ocurrido_desde` NO SE TOCA. Es cuando la alerta decia que empezaba el
#   fenomeno, y eso es lo que la fuente afirmo; cambiarlo destruiria la unica
#   base sobre la que se mide anticipacion.
# * `ocurrido_hasta` se ACORTA hasta ahora, nunca se extiende (`LEAST`), y
#   nunca queda antes de `ocurrido_desde` (`GREATEST`). El caso que obliga al
#   `GREATEST`: un aviso para MAÑANA que hoy se levanta tiene su
#   `ocurrido_desde` en el futuro, y poner `now()` a secas dejaria una ventana
#   invertida. Con la guarda queda una ventana de largo cero, que es
#   exactamente lo que corresponde a un pronostico retirado antes de empezar.
# * `LEAST`/`GREATEST` ignoran los NULL en Postgres, asi que un evento sin fin
#   declarado tambien queda cerrado en `now()`.
SQL_CERRAR_LEVANTADAS = """
UPDATE events
   SET estado = 'vencido',
       ocurrido_hasta = LEAST(ocurrido_hasta, GREATEST(now(), ocurrido_desde)),
       vigencia_hasta = LEAST(vigencia_hasta, GREATEST(now(), ocurrido_desde)),
       ultima_actualizacion = now()
 WHERE clave_estable LIKE %s
   AND estado = 'activo'
   AND NOT (clave_estable = ANY(%s))
RETURNING id, clave_estable
"""

# Un aviso de lluvia/tormenta solo es agua sobre calzada si el texto habla de
# acumulados o anegamientos; si no, es contexto (`otro`) con la causa cargada.
PALABRAS_AGUA = ("acumulad", "anegam", "anegad", "inundac", "milimetros", "mm ")
PALABRAS_VISIBILIDAD = ("niebla", "visibilidad", "neblina")


def _texto(valor) -> str | None:
    if valor is None:
        return None
    limpio = " ".join(str(valor).split()).strip()
    return limpio or None


def _nivel(valor) -> str | None:
    """Los niveles vienen como string (`'3'`), pero toleramos enteros."""
    if valor is None:
        return None
    return str(valor).strip() or None


def descripcion_util(desc: str | None) -> str | None:
    """`'Sin datos'` significa que no hay texto de aviso: se trata como None."""
    limpio = _texto(desc)
    if limpio is None or limpio.lower() == SIN_DATOS:
        return None
    return limpio


def tipo_de_alerta(cod: str, texto: str | None) -> TipoEvento:
    """Tipo de evento del fenomeno `cod`, mirando el texto cuando hace falta."""
    fijo = TIPOS_FIJOS.get(cod)
    if fijo is not None:
        return fijo
    plano = (texto or "").lower()
    if any(p in plano for p in PALABRAS_VISIBILIDAD):
        return TipoEvento.VISIBILIDAD_REDUCIDA
    if cod in ("37", "41") and any(p in plano for p in PALABRAS_AGUA):
        return TipoEvento.AGUA_SOBRE_CALZADA
    return TipoEvento.OTRO


def dia_de_ventana(fecha: str | None) -> date | None:
    """`'2026-08-15'` (o `'2026-08-15 00:00:00'`) -> `date(2026, 8, 15)`."""
    limpio = _texto(fecha)
    if not limpio:
        return None
    try:
        return datetime.strptime(limpio[:10], "%Y-%m-%d").date()
    except ValueError:
        log.warning("smn_alertas: fecha de ventana ilegible %r", fecha)
        return None


def ventana_del_dia(fecha: str | None) -> tuple[datetime, datetime] | None:
    """`'2026-08-15'` -> (00:00, 24:00) de ese dia en hora argentina."""
    dia = dia_de_ventana(fecha)
    if dia is None:
        return None
    inicio = datetime.combine(dia, time.min, tzinfo=TZ_ART)
    return inicio, inicio + timedelta(days=1)


def clave_de_ventana(id_zona, cod: str, fecha: str | None) -> str | None:
    """`id_externo` de una alerta: zona + fenomeno + **el dia real** del aviso.

    El indice de la ventana (1..4) NO sirve como llave: es una posicion relativa
    al dia de la corrida. `date1` es hoy en esta corrida y manana en la que
    viene, asi que `zona:cod:1` apuntaba cada dia a otra ventana. Como
    `core/dedup._evento_por_id_externo` usa `id_externo` como la señal mas
    fuerte (y aca es la unica: la alerta es por zona, sin ruta), el evento de
    ayer se quedaba con la observacion de hoy, se le corria `vigencia_hasta` y
    no vencia nunca; y el aviso para manana, que ayer vino como `:2` y hoy como
    `:1`, quedaba partido en dos eventos.

    Con la fecha, la misma ventana real conserva su llave entre corridas: el
    aviso para el 2026-08-16 es `zona:cod:2026-08-16` lo vea quien lo vea.

    Devuelve `None` si la capa no trae fecha legible: sin dia no se puede
    identificar la ventana y **no se inventa una llave** (la observacion se
    guarda igual, sin `id_externo`).
    """
    dia = dia_de_ventana(fecha)
    if dia is None:
        return None
    return f"{id_zona}:{cod}:{dia.isoformat()}"


class FuenteSmnAlertas(FuenteBase):
    """Un `DocumentoCrudo` por corrida; una `Observacion` por (zona, fenomeno, ventana)."""

    clave = "smn_alertas"
    itera_corredores = False  # la capa es nacional, se baja entera una sola vez

    # `persistir_extra` CIERRA EVENTOS segun lo que falta en el snapshot, y un
    # crudo viejo no puede decidir que alerta esta levantada HOY (misma razon
    # que `dnv_obras`, `shn` y `smn_acp`; ver `runner._reprocesar_crudo`).
    #
    # El costo, escrito para que nadie lo descubra por sorpresa: el hook tambien
    # persiste los 168 poligonos de `zonas_smn`, asi que reprocesar un crudo de
    # esta fuente ya no los reescribe. No se pierde nada — la geometria de las
    # zonas es un catalogo casi estatico que la corrida en vivo refresca cada
    # 30 min, y hay una copia congelada en `config/zonas_smn_geom.geojson`—,
    # pero cerrar en falso lo de hoy con la foto de ayer si costaria.
    persistir_extra_en_reproceso = False

    def __init__(self, cliente: ClienteSiname | None = None):
        self._cliente = cliente
        self._propio = cliente is None
        self._cerradas: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        cliente = self._cliente or ClienteSiname()
        self._cliente = cliente
        coleccion = consultar_geojson(cliente, URL_CAPA, where="1=1")
        cantidad = len(coleccion["features"])
        log.info("smn_alertas: %d zonas", cantidad)
        # Orden estable por `id` de zona: ver `serializar_estable`.
        texto = serializar_estable(coleccion, clave=lambda f: (f.get("properties") or {}).get("id"))
        yield DocumentoCrudo(
            url=f"{URL_CAPA}/query?where=1=1",
            contenido_texto=texto,
            content_type="application/json",
            metadatos={"capa": URL_CAPA, "cantidad_zonas": cantidad},
        )

    def finalizar(self) -> None:
        if self._propio and self._cliente is not None:
            self._cliente.cerrar()
            self._cliente = None

    # ----------------------------------------------------------- persistencia

    def claves_vigentes(self, datos: dict) -> set[str]:
        """`clave_estable` de cada zona-dia que el snapshot publica con nivel
        >= amarillo.

        Es EXACTAMENTE el mismo recorrido que `extraer` (misma funcion,
        `_observaciones_de_zona`), asi que no hay forma de que el conjunto que
        se conserva y el que se escribe se separen: cualquier alerta que genere
        observacion queda en el conjunto por construccion.
        """
        claves: set[str] = set()
        for zona in datos.get("features") or []:
            for obs in self._observaciones_de_zona(zona):
                clave = clave_estable_de_observacion(obs, fuente=self.clave)
                if clave:
                    claves.add(clave)
        return claves

    def cerrar_levantadas(self, cur, doc: DocumentoCrudo) -> list[str]:
        """Cierra los eventos de esta fuente que ya no estan en el snapshot.

        Guarda de servidor caido: si el documento no trae NINGUNA zona no se
        cierra nada (mismo criterio que `dnv_obras`). Ojo con la asimetria, que
        es deliberada: 168 zonas y CERO alertas si es un estado real del pais
        —"no hay ningun aviso vigente"— y en ese caso hay que cerrar todo. Lo
        que no puede pasar es que una respuesta vacia del portal borre el
        tablero.
        """
        try:
            datos = json.loads(doc.contenido_texto or "{}")
        except ValueError:
            log.warning("smn_alertas: documento ilegible, no se cierra ningun evento")
            return []
        zonas = len(datos.get("features") or [])
        if zonas == 0:
            log.warning("smn_alertas: el snapshot no trae zonas; no se cierra ningun evento")
            return []

        claves = sorted(self.claves_vigentes(datos))
        if cur is None:
            return self._dry_run_cierre(zonas, claves)

        cur.execute(SQL_CERRAR_LEVANTADAS, (f"{PREFIJO_CLAVE}%", claves))
        cerradas = [f["clave_estable"] for f in cur.fetchall()]
        self._cerradas.extend(cerradas)
        if cerradas:
            log.info(
                "smn_alertas: %d alerta(s) levantadas por el SMN, se cierran: %s",
                len(cerradas), sorted(cerradas),
            )
        return cerradas

    @staticmethod
    def _dry_run_cierre(zonas: int, claves: list[str]) -> list[str]:
        """Cuenta contra la base (SOLO SELECT) cuantas cerraria, y no escribe."""
        from core.db import obtener_conexion

        candidatas: list[str] = []
        try:
            con = obtener_conexion()
        except Exception as exc:  # sin base: se informa igual lo que se sabe
            log.warning("smn_alertas: sin base para contar el cierre en dry-run (%s)", exc)
            con = None
        if con is not None:
            try:
                with con.cursor() as c:
                    c.execute(
                        "SELECT clave_estable FROM events "
                        " WHERE clave_estable LIKE %s AND estado = 'activo' "
                        "   AND NOT (clave_estable = ANY(%s)) ORDER BY clave_estable",
                        (f"{PREFIJO_CLAVE}%", claves),
                    )
                    candidatas = [f["clave_estable"] for f in c.fetchall()]
            finally:
                con.rollback()
                con.close()
        print(
            f"\n[dry-run] smn_alertas: {zonas} zonas, {len(claves)} zona-dia con "
            f"nivel >= amarillo; se cerrarian {len(candidatas)} evento(s) que el "
            "SMN ya levanto. No se escribe nada."
        )
        for clave in candidatas:
            print(f"  cerraria {clave}")
        return candidatas

    def persistir_extra(self, cur, doc: DocumentoCrudo) -> None:
        """Guarda los 168 poligonos de zona como GEOGRAFIA, no como eventos.

        El mismo documento que trae los niveles de alerta trae la geometria de
        las zonas, que es lo que le falta al motor para saber que umbral
        regionalizado le corresponde a cada tramo de `red_vial`. Va por este
        hook y no por `extraer` porque un poligono de zona no es un hecho
        reportado: no vence, no se contradice y no se deduplica. Es el mismo
        camino por el que `clima` escribe `weather_samples`. Ver
        `sources/smn/zonas.py` y `db/migrations/041_zonas_smn.sql`.

        Devuelve `None` a proposito: si devolviera un dict, el runner pisaria
        con el los contadores de `ingestion_runs`, y lo que esa fuente cuenta
        son ALERTAS, no zonas.
        """
        if not doc.contenido_texto:
            return None

        # Primero el cierre y despues las zonas: si el snapshot esta roto, la
        # guarda de `cerrar_levantadas` corta antes de tocar nada.
        self.cerrar_levantadas(cur, doc)

        from .zonas import persistir_zonas

        resumen = persistir_zonas(cur, json.loads(doc.contenido_texto))
        if cur is None:
            print(
                f"\n[dry-run] zonas_smn: {resumen['zonas']} zonas "
                f"({resumen['sin_region']} sin region asignada); no se escribe nada"
            )
            return None
        log.info(
            "zonas_smn: %d zonas persistidas (%d nuevas, %d redibujadas, "
            "%d sin region)",
            resumen["zonas"], resumen["nuevas"], resumen["redibujadas"],
            resumen["sin_region"],
        )
        return None

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []
        datos = json.loads(doc.contenido_texto)
        observaciones: list[Observacion] = []
        for zona in datos.get("features") or []:
            observaciones.extend(self._observaciones_de_zona(zona))
        log.info("smn_alertas: %d observaciones con alerta activa", len(observaciones))
        return observaciones

    def _observaciones_de_zona(self, zona: dict) -> list[Observacion]:
        props = zona.get("properties") or {}
        geom_wkt = self._geometria(zona.get("geometry"))
        nombre = _texto(props.get("name")) or "zona sin nombre"
        id_zona = props.get("id")
        salida: list[Observacion] = []

        for cod, fenomeno in FENOMENOS.items():
            for ventana in (1, 2, 3, 4):
                nivel = _nivel(props.get(f"max_level{ventana}_{cod}"))
                color = COLORES.get(nivel or "")
                if color is None:  # nivel 1 (sin alerta), vacio o desconocido
                    continue
                rango = ventana_del_dia(props.get(f"date{ventana}"))
                # El texto puede venir "Sin datos" aunque el nivel diga que hay
                # alerta (pasa en la capa real): manda el nivel, no el texto.
                texto = descripcion_util(props.get(f"desc{ventana}_{cod}"))
                salida.append(
                    self._observacion(
                        nombre=nombre,
                        fenomeno=fenomeno,
                        cod=cod,
                        color=color,
                        texto=texto,
                        rango=rango,
                        id_externo=clave_de_ventana(
                            id_zona, cod, props.get(f"date{ventana}")
                        ),
                        geom_wkt=geom_wkt,
                        fecha=_texto(props.get(f"date{ventana}")),
                    )
                )

        # Temperaturas extremas: un unico nivel, sin ventanas. Se le asigna la
        # ventana 1 (el dia de hoy segun `date1`).
        rango_hoy = ventana_del_dia(props.get("date1"))
        for cod, (campo, fenomeno) in TEMPERATURAS.items():
            color = COLORES_TEMPERATURA.get(_nivel(props.get(campo)) or "")
            if color is None:
                continue
            salida.append(
                self._observacion(
                    nombre=nombre,
                    fenomeno=fenomeno,
                    cod=cod,
                    color=color,
                    texto=None,
                    rango=rango_hoy,
                    id_externo=clave_de_ventana(id_zona, cod, props.get("date1")),
                    geom_wkt=geom_wkt,
                    fecha=_texto(props.get("date1")),
                )
            )
        return salida

    def _observacion(
        self,
        *,
        nombre: str,
        fenomeno: str,
        cod: str,
        color: tuple[str, Severidad],
        texto: str | None,
        rango: tuple[datetime, datetime] | None,
        id_externo: str | None,
        geom_wkt: str | None,
        fecha: str | None,
    ) -> Observacion:
        etiqueta, severidad = color
        cabecera = f"{nombre} — Alerta {fenomeno} {etiqueta}"
        if fecha:
            cabecera = f"{cabecera} ({fecha})"
        return Observacion(
            tipo=tipo_de_alerta(cod, texto),
            descripcion_original=f"{cabecera}: {texto}" if texto else cabecera,
            # La alerta es por zona meteorologica: no hay ruta ni km.
            ruta=None,
            km_desde=None,
            km_hasta=None,
            # `name` es el nombre de la zona del SMN ("CORDILLERA NEUQUEN NORTE",
            # "MAR DEL PLATA"), no una localidad ni una provincia: va en
            # `localidad` tal cual y `provincia` queda en None.
            localidad=nombre,
            provincia=None,
            causa=texto,
            # La ventana `dateN` es un PRONOSTICO a 24-48 h: el fenomeno todavia
            # no paso y puede no pasar. Va al eje "cuando pasa el fenomeno" con
            # naturaleza `pronosticada`. La capa no publica fecha de emision del
            # aviso, asi que `publicado_en` queda en None (no se infiere).
            # `vigencia_*` deprecado, ver migracion 022.
            vigencia_desde=rango[0] if rango else None,
            vigencia_hasta=rango[1] if rango else None,
            ocurrido_desde=rango[0] if rango else None,
            ocurrido_hasta=rango[1] if rango else None,
            naturaleza_ventana=NaturalezaVentana.PRONOSTICADA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=CONFIANZA,
            id_externo=id_externo,
            geom_wkt=geom_wkt,
        )

    def nota(self) -> str | None:
        if not self._cerradas:
            return None
        return f"alertas levantadas por el SMN y cerradas: {len(set(self._cerradas))}"

    @staticmethod
    def _geometria(geometry: dict | None) -> str | None:
        """GeoJSON -> WKT (`POLYGON` / `MULTIPOLYGON`). None si no sirve."""
        if not geometry or not geometry.get("coordinates"):
            return None
        from shapely.geometry import shape

        try:
            forma = shape(geometry)
        except Exception:
            log.warning("smn_alertas: geometria ilegible %r", str(geometry)[:120])
            return None
        if forma.is_empty:
            return None
        return forma.wkt
