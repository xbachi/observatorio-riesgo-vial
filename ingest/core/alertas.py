"""Productor de alertas: cuando el sistema decide MOLESTAR A UNA PERSONA.

QUE PROBLEMA RESUELVE (y no es "notificar")
===========================================
El catalogo de `impactos` tiene miles de filas y CERO firmadas por un humano.
El backtest ya dijo que sin esas firmas va a seguir en "no calculable" por
muchas semanas que pasen: el recurso que falta no es tiempo de calendario, es
media hora por dia de alguien diciendo "esto paso" / "esto no paso".

Nadie sostiene media hora diaria de revisar una cola. Casi todo el mundo
responde un aviso que le llego. Entonces la apuesta de este modulo es que
**registrar la verdad de campo sea un SUBPRODUCTO de responder una alerta**:

    alerta emitida -> el operador contesta "que decidi / que paso"
                   -> fila en `impactos` con origen = 'manual'

Alertar no es una funcion de conveniencia. Es el desbloqueo de la calibracion.

EL ANTISPAM YA ESTABA HECHO
===========================
La alerta es un CAMBIO DE ESTADO, no un estado. Y esa semantica ya existia:
desde la migracion 034 `amenazas` es un REGISTRO DE CAMBIOS
(`core/probabilidad.cambio_significativo` no inserta si el tramo repite estado
y probabilidad +-delta). O sea que **un tramo evaluado dos veces sin cambiar de
estado no tiene fila nueva y por lo tanto no puede generar alerta**: no hubo que
inventar ninguna tabla de "ultimo aviso por tramo".

Lo unico que este modulo agrega encima es la comparacion contra el estado
ANTERIOR del mismo (tramo, ventana), porque una fila nueva tambien puede ser un
movimiento de probabilidad dentro del mismo estado o el latido de 12 h, y
ninguna de esas dos cosas merece despertar a nadie. Solo el ASCENSO alerta.

LO QUE NO SE PUDO RESOLVER Y SE ADMITE
======================================
El umbral (`estado_minimo: WATCH` en `config/alertas.yaml`) se eligio por
volumen y por semantica, NO por tasa de acierto: la tasa de acierto no existe
todavia. Es exactamente el numero que las respuestas a estas alertas van a
permitir corregir. Por eso el `tope_por_corrida` y por eso
`alertas_corridas.suprimidas` guarda el desglose: para poder auditarlo despues.

Ver `db/migrations/060_alertas.sql` para el modelo de datos y
`ingest/config/alertas.yaml` para cada decision de volumen con su porque.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import socket
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from core.probabilidad import (
    Aporte, cantidad_roles_independientes, reglas_por_defecto, senales_en_sombra,
)

log = logging.getLogger(__name__)

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_CONFIG = DIR_CONFIG / "alertas.yaml"

ESTADOS = ("INFO", "WATCH", "WARNING", "CRITICAL")
_ORDEN_ESTADO = {estado: i for i, estado in enumerate(ESTADOS)}

DECISIONES = ("sin_accion", "despacho", "demora", "desvia", "cancela")
CONSECUENCIAS = (
    "sin_impacto",
    "precaucion",
    "restriccion",
    "corte_parcial",
    "corte_total",
)

# La linea que va en TODAS las alertas y en el dashboard. No es una formula
# legal: con los umbrales sin calibrar y el 82,7 % de la red sin ninguna fuente
# que la mire, el silencio del sistema no significa que la ruta este bien.
LEYENDA = "Una ausencia de alerta no autoriza el despacho."

# El fenomeno del motor de probabilidad (`amenaza_evidencia.fenomeno`) no se
# llama igual que el del catalogo de impactos (`core/impactos.FENOMENOS`): alla
# la magnitud medible del viento es la RAFAGA. Solo se traduce lo que cambia de
# nombre; el resto pasa igual y lo que no existe en el catalogo se guarda con su
# nombre propio y sin magnitud, que es honesto: no hay columna que medir.
FENOMENO_A_IMPACTO = {"viento": "rafaga"}

# Los fenomenos REALES del motor (espejo de `core.probabilidad.FENOMENOS`; hay
# un test que verifica que no se desincronicen). Hace falta la lista porque
# `alertas.fenomenos` mezcla fenomenos con NOMBRES DE SEÑAL: las señales que no
# describen ningun fenomeno —`cierre_confirmado`, `tasa_base`— entran ahi por
# `COALESCE(fenomeno, senal)` para poder etiquetar el aviso. Eso esta bien para
# el mensaje y esta MAL para `impactos.fenomeno`, que es una dimension del
# catalogo de calibracion: meterle "cierre_confirmado" seria inventar un
# fenomeno meteorologico que no existe y ensuciar la unica tabla que se usa
# para calibrar umbrales.
FENOMENOS_DEL_MOTOR = frozenset(
    {"lluvia", "viento", "nieve", "visibilidad", "crecida", "fuego", "bloqueo", "conflicto"}
)

# Con que nombre entra al catalogo una alerta que NO nace de un fenomeno
# meteorologico (un cierre confirmado por una autoridad). No es un hueco: es un
# reporte vial, y merece su propio nombre en vez de disfrazarse de fenomeno.
FENOMENO_REPORTE = "reporte_vial"

# De donde sacar "hace cuanto" de una pieza de evidencia. Las claves son las que
# realmente escriben las señales del motor y estan en orden de preferencia:
# primero las que ya vienen en horas, despues las marcas de tiempo.
_CLAVES_HORAS = (
    "horas_desde_medicion",
    "horas_desde_reporte",
    "horas_sin_actualizar",
    "horas",
)
# Solo marcas de EMISION o MEDICION. `valido_en` queda deliberadamente afuera:
# es el instante para el que vale un pronostico, no cuando se lo hizo, y en una
# alerta emitida a las 11:50 sobre un pronostico valido a las 12:00 daria una
# "antiguedad" negativa. Un pronostico a futuro no es un dato viejo ni fresco:
# es otra cosa, y decir -0,2 h de antiguedad seria mentir con un numero.
_CLAVES_MOMENTO = (
    "medido_en",
    "emitido_en",
    "ultima_actualizacion",
    "actualizado_en",
)


def cargar_config(ruta: Path | str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_CONFIG
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


@lru_cache(maxsize=1)
def config_por_defecto() -> dict:
    return cargar_config()


def orden_estado(estado: str | None) -> int:
    """Posicion en la escala INFO < WATCH < WARNING < CRITICAL. -1 si no es una."""
    return _ORDEN_ESTADO.get(str(estado or "").upper(), -1)


# ---------------------------------------------------------------------------
# Funciones puras: todo lo que se puede testear sin base de datos
# ---------------------------------------------------------------------------


@dataclass
class Candidato:
    """Un tramo que cruzo hacia arriba en una corrida."""

    amenaza_id: int
    tramo_id: int
    ruta: str
    km_desde: float
    km_hasta: float
    provincia: str | None
    estado: str
    estado_previo: str | None
    probabilidad: float
    riesgo: float | None
    forzada_por_cierre: bool
    fenomenos: list[str]
    roles: list[str]
    corroborada: bool
    desde: datetime
    hasta: datetime
    version_reglas: str
    jurisdiccion: str | None = None
    novedad: str | None = None
    superada: bool = False
    eventos: tuple[int, ...] = ()

    @property
    def ambito(self) -> str:
        # Una RN puede continuar en otra provincia. Una RP homónima no.
        if self.ruta.upper().startswith("RP") or (self.jurisdiccion or "").lower() == "provincial":
            return "provincial:" + ((self.provincia or "").strip().casefold() or f"tramo-{self.tramo_id}")
        return self.jurisdiccion or ""

    @property
    def motivo(self) -> str:
        if self.novedad:
            return self.novedad
        return "primera_vez" if self.estado_previo is None else "ascenso"


@dataclass
class Grupo:
    """Un problema para una persona: tramos contiguos de la misma ruta."""

    ruta: str
    estado: str
    forzada_por_cierre: bool
    km_desde: float
    km_hasta: float
    tramos: list[Candidato] = field(default_factory=list)
    fenomenos: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    provincias: list[str] = field(default_factory=list)

    @property
    def lider(self) -> Candidato:
        """El tramo que representa al grupo: mayor riesgo, o mayor probabilidad.

        `riesgo` es None cuando no hay dato de transito, y eso NO es riesgo cero
        (migracion 056): por eso los sin aforo se ordenan por su otra magnitud y
        nunca ganan contra uno con riesgo medido. Es sobre el lider que se
        escribe la fila de `impactos` cuando el operador contesta.
        """
        return max(
            self.tramos,
            key=lambda c: (c.riesgo is not None, c.riesgo or 0.0, c.probabilidad),
        )

    @property
    def probabilidad_max(self) -> float:
        return max(c.probabilidad for c in self.tramos)

    @property
    def riesgo_max(self) -> float | None:
        valores = [c.riesgo for c in self.tramos if c.riesgo is not None]
        return max(valores) if valores else None

    @property
    def corroborada(self) -> bool:
        return any(c.corroborada for c in self.tramos)

    @property
    def motivo(self) -> str:
        return self.lider.motivo


def es_ascenso(estado: str, estado_previo: str | None) -> bool:
    """True si el tramo EMPEORO. Un descenso no despierta a nadie.

    `estado_previo is None` (el tramo nunca habia tenido fila) cuenta como
    ascenso: un tramo que aparece directamente en Critico es noticia. No se lo
    llama "ascenso" en el registro —`motivo` lo distingue— porque no se puede
    afirmar que empeoro: no habia contra que comparar.
    """
    if estado_previo is None:
        return True
    return orden_estado(estado) > orden_estado(estado_previo)


def agrupar(candidatos: list[Candidato], cfg: dict) -> list[Grupo]:
    """Veinte tramos contiguos cruzando a la vez son UN aviso, no veinte.

    Se agrupa por ruta + estado + caracter (cierre confirmado vs. inferencia) +
    contiguidad en km + INTERSECCION de fenomenos.

    Lo ultimo es lo que evita fundir un incendio con una crecida solo porque
    pasan por el mismo kilometro. Se pide interseccion y no igualdad de
    conjuntos porque un temporal que ademas tira viento en la mitad del tramo
    sigue siendo el mismo temporal.
    """
    ag = (cfg or {}).get("agrupamiento") or {}
    tolerancia = float(ag.get("tolerancia_km", 0.5))
    largo_maximo = float(ag.get("largo_maximo_km", 400))

    ordenados = sorted(candidatos, key=lambda c: (c.ruta, c.ambito, c.km_desde, c.km_hasta, c.tramo_id))
    grupos: list[Grupo] = []
    for c in ordenados:
        actual = grupos[-1] if grupos else None
        continua = (
            actual is not None
            and actual.ruta == c.ruta
            and actual.tramos[0].ambito == c.ambito
            and max(t.desde for t in actual.tramos) < c.hasta
            and min(t.hasta for t in actual.tramos) > c.desde
            and (c.estado != "WATCH" or actual.corroborada == c.corroborada)
            and actual.estado == c.estado
            and actual.forzada_por_cierre == c.forzada_por_cierre
            and (not c.forzada_por_cierre or actual.tramos[0].eventos == c.eventos)
            and c.km_desde <= actual.km_hasta + tolerancia
            # Sin fenomeno en ninguno de los dos lados no hay como decir que son
            # el mismo problema; se los deja juntar solo si ambos estan vacios
            # (`cierre_confirmado` y `tasa_base` no tienen fenomeno y eso no es
            # un hueco, ver migracion 030).
            and (
                bool(set(c.fenomenos).intersection(*(t.fenomenos for t in actual.tramos)))
                or (not actual.fenomenos and not c.fenomenos)
            )
            # Un aviso de 900 km no describe ningun lugar: se parte.
            and (max(actual.km_hasta, c.km_hasta) - actual.km_desde) <= largo_maximo
        )
        if continua:
            assert actual is not None
            actual.km_hasta = max(actual.km_hasta, c.km_hasta)
            actual.tramos.append(c)
            for f in c.fenomenos:
                if f not in actual.fenomenos:
                    actual.fenomenos.append(f)
            for r in c.roles:
                if r not in actual.roles:
                    actual.roles.append(r)
            if c.provincia and c.provincia not in actual.provincias:
                actual.provincias.append(c.provincia)
            continue

        grupos.append(
            Grupo(
                ruta=c.ruta,
                estado=c.estado,
                forzada_por_cierre=c.forzada_por_cierre,
                km_desde=c.km_desde,
                km_hasta=c.km_hasta,
                tramos=[c],
                fenomenos=list(c.fenomenos),
                roles=list(c.roles),
                provincias=[c.provincia] if c.provincia else [],
            )
        )

    for g in grupos:
        g.fenomenos.sort()
        g.roles.sort()
        g.provincias.sort()
    return sorted(grupos, key=gravedad, reverse=True)


def gravedad(g: Grupo) -> tuple:
    """Orden de prioridad: estado, cierre confirmado, riesgo, probabilidad.

    El riesgo entra DESPUES del estado y nunca en su lugar: el estado sale solo
    de la probabilidad, que es lo unico verificable contra la realidad, y el
    riesgo es un indice de prioridad (doctrina OMM). Los grupos sin aforo entran
    con `(False, 0.0)` y por lo tanto no le ganan a uno con riesgo medido, pero
    tampoco quedan al fondo: los desempata su probabilidad.
    """
    r = g.riesgo_max
    return (
        orden_estado(g.estado),
        g.forzada_por_cierre,
        r is not None,
        r or 0.0,
        g.probabilidad_max,
    )


def pasa_exigencias(g: Grupo, cfg: dict) -> bool:
    """Si el grupo merece molestar a una persona, mas alla de haber cruzado.

    LA REGLA, Y POR QUE (medido, no intuido)
    ----------------------------------------
    Con `estado_minimo = WATCH` y sin ninguna exigencia extra, el productor
    emite **103 alertas por dia** en regimen permanente. Eso no es un canal de
    alertas: es un canal que se silencia el martes. Casi todo ese volumen es un
    solo producto meteorologico —una alerta del SMN por lluvia sobre media
    provincia— pintando decenas de rutas provinciales a la vez.

    La exigencia es: en el estado MAS BAJO que alerta (WATCH), donde el motor
    esta menos calibrado y donde vive todo el ruido, hace falta algo mas que un
    pronostico solo. Alcanza con cualquiera de estas dos:

      * `forzada_por_cierre` — una autoridad con potestad sobre la calzada
        reporto el cierre. No es una estimacion nuestra;
      * `corroborada` — el fenomeno lo ven MAS DE UN ROL independiente (un
        pronostico y una observacion, o un parte en el terreno). Es la
        diferencia entre una alerta que un transportista cree y una que ignora,
        y ya estaba modelada en `amenaza_evidencia.rol` desde la v3 de las
        reglas.

    De WARNING para arriba no se exige nada: si el propio motor llego hasta ahi,
    pedirle ademas un segundo testigo seria callarnos justo lo mas grave.

    Efecto medido sobre la historia real (ventana 24 h, regimen permanente):
    103 alertas/dia -> **6,4 alertas/dia**, y las que quedan son 3 cierres
    confirmados por autoridad y 1 WATCH corroborada por fuego + bloqueo. Los
    117 grupos bloqueados no desaparecen: quedan contados en
    `alertas_corridas.suprimidas.sin_corroborar` y visibles en el dashboard.

    Esto NO es un umbral calibrado. Es un filtro de volumen elegido con datos,
    y es exactamente lo que las respuestas a estas alertas van a permitir
    corregir.
    """
    ex = (cfg or {}).get("exigencias") or {}
    if not ex.get("watch_requiere_corroboracion", True):
        return True
    piso = ex.get("estado_sin_exigencias", "WARNING")
    if orden_estado(g.estado) >= orden_estado(piso):
        return True
    return g.forzada_por_cierre or g.corroborada


def clave_episodio(g: Grupo, ventana: int, cfg: dict) -> str:
    """Identidad ESTABLE del episodio a traves de las corridas.

    Sin los km a proposito: un temporal avanza y el rango se corre solo. Si los
    km entraran, cada corrida veria un episodio nuevo y la ventana de silencio
    no serviria para nada.
    """
    partes = [f"v{ventana}", g.ruta, "cierre" if g.forzada_por_cierre else "inferencia"]
    if g.tramos[0].ambito:
        partes.append(g.tramos[0].ambito)
    partes.append(",".join(sorted(g.fenomenos)) or "-")
    if g.forzada_por_cierre and g.tramos[0].eventos:
        partes.append("hechos:" + ",".join(str(e) for e in g.tramos[0].eventos))
    if (cfg or {}).get("clave_incluye_km"):
        partes.append(f"{g.km_desde:.0f}-{g.km_hasta:.0f}")
    return "|".join(partes)


def silenciada(
    g: Grupo,
    previa: dict | None,
    ahora: datetime,
    cfg: dict,
) -> bool:
    """True si este episodio ya se aviso hace poco y no empeoro.

    `previa` es la ultima alerta de la MISMA clave, o None. La regla:

      * si no hay previa, no hay silencio;
      * si el estado subio por encima del ya avisado, el silencio SE ROMPE —
        que un tramo pase de Atencion a Critico es informacion nueva aunque
        hayan pasado diez minutos;
      * si paso mas de `silencio_horas`, se avisa de nuevo (el episodio sigue y
        el operador puede haber cambiado de turno);
      * si no, se calla.

    Un descenso nunca llega hasta aca: `es_ascenso` ya lo filtro.
    """
    if previa is None:
        return False
    if previa.get("hasta") and previa["hasta"] <= max(g.lider.desde, ahora):
        return False
    if previa.get("desde") and previa["desde"] >= g.lider.hasta:
        return False
    if g.motivo in ("confirmacion", "corroboracion") and not previa.get("corroborada"):
        return False
    if previa.get("km_desde") is not None and previa.get("km_hasta") is not None:
        tolerancia = float((cfg.get("agrupamiento") or {}).get("tolerancia_km", .5))
        distancia = tolerancia if g.forzada_por_cierre else float(cfg.get("distancia_silencio_km", 10))
        if (g.km_desde > float(previa["km_hasta"]) + distancia
                or float(previa["km_desde"]) > g.km_hasta + distancia):
            return False
    if orden_estado(g.estado) > orden_estado(previa.get("estado")):
        return False
    horas = (ahora - previa["emitida_en"]).total_seconds() / 3600.0
    return horas < float((cfg or {}).get("silencio_horas", 6))


def calcular_expiracion(
    hasta: datetime | None,
    emitida_en: datetime,
    ventana_horas: int,
    cfg: dict | None = None,
) -> datetime:
    """Cuando esta alerta deja de pedirle algo a alguien.

        expira_en = max(hasta, emitida_en) + gracia_expiracion_horas

    `hasta` es el fin de la ventana de la amenaza: sobre ese periodo la alerta
    afirma algo, y nadie va a demorar un despacho por una nevada que termino
    ayer. Sin esto la cola solo crece, y una cola que solo crece se deja de
    mirar — o sea que deja de producir respuestas, que es la unica verdad de
    campo que tiene el sistema.

    POR QUE `max(hasta, emitida_en)` Y NO `hasta` A SECAS
    Una corrida de `amenazas` se evalua hasta `frescura_maxima_horas` despues de
    calculada (hoy 3 h). Con una ventana corta, el `hasta` ya puede haber pasado
    en el instante de emitir, y la alerta naceria expirada: emitida y jamas
    vista por nadie, que es peor que el problema original. Con el maximo, toda
    alerta es visible al menos durante la gracia entera.

    POR QUE HAY GRACIA (12 h por defecto, ver `config/alertas.yaml`)
    El "que paso" SOLO se puede contestar DESPUES de que la ventana termine.
    Expirar en el instante en que el dato se vuelve contestable seria tirar
    justo el dato que falta.

    SI NO HAY `hasta` UTILIZABLE
    En la base no puede pasar (`alertas.hasta` es NOT NULL desde la migracion
    060 y sale de `amenazas.hasta`), pero el calculo no se apoya en eso: si
    llega None, se usa la duracion NOMINAL de la ventana de la inferencia
    (`emitida_en + ventana_horas + gracia`), que es lo que la alerta afirma por
    definicion. Lo que NO se hace es devolver None y dejarla viva para siempre
    en silencio: una alerta sin vencimiento es la que nadie cierra nunca. El
    NULL de la columna queda reservado para filas que no pasaron por aca.
    """
    gracia = timedelta(hours=float((cfg or {}).get("gracia_expiracion_horas", 12)))
    if not isinstance(hasta, datetime):
        return emitida_en + timedelta(hours=max(1, int(ventana_horas))) + gracia
    if hasta.tzinfo is None:
        hasta = hasta.replace(tzinfo=timezone.utc)
    return max(hasta, emitida_en) + gracia


def antiguedad_de_evidencia(detalle: dict, ahora: datetime) -> float | None:
    """Hace cuantas horas se midio/reporto lo que sostiene la alerta.

    Un aviso sin el porque se ignora a la segunda vez, y "hace cuanto" es la
    mitad del porque: no es lo mismo una nevada pronosticada hace 20 minutos que
    un corte que nadie confirma desde ayer. Cada señal escribe su antiguedad con
    un nombre distinto en `detalle` y por eso se busca por lista de claves en
    vez de asumir una sola.
    """
    if not isinstance(detalle, dict):
        return None
    for clave in _CLAVES_HORAS:
        valor = detalle.get(clave)
        if isinstance(valor, (int, float)):
            return round(float(valor), 2)
    for clave in _CLAVES_MOMENTO:
        valor = detalle.get(clave)
        if not isinstance(valor, str):
            continue
        try:
            momento = datetime.fromisoformat(valor)
        except ValueError:
            continue
        if momento.tzinfo is None:
            momento = momento.replace(tzinfo=timezone.utc)
        horas = (ahora - momento).total_seconds() / 3600.0
        # Negativo = la marca es del futuro. No es antiguedad; se dice que no se
        # sabe en vez de inventar un numero con signo.
        return round(horas, 2) if horas >= 0 else None
    return None


def redactar(valor, claves_secretas: list[str]):
    """Reemplaza por `[redactado]` el valor de toda clave que huela a secreto.

    Se aplica ANTES de serializar el cuerpo y antes de loguear cualquier cosa.
    La comparacion es por subcadena en minusculas sobre el NOMBRE de la clave:
    barata, y falla del lado seguro (redacta de mas, nunca de menos).
    """
    secretas = [str(s).lower() for s in (claves_secretas or [])]
    if isinstance(valor, dict):
        salida = {}
        for k, v in valor.items():
            nombre = str(k).lower()
            if any(s in nombre for s in secretas):
                salida[k] = "[redactado]"
            else:
                salida[k] = redactar(v, secretas)
        return salida
    if isinstance(valor, list):
        return [redactar(v, secretas) for v in valor]
    return valor


# ---------------------------------------------------------------------------
# EL CANAL: webhook, con las guardas puestas
# ---------------------------------------------------------------------------
# Adaptadas de la implementacion de referencia de la app paralela
# (`app/services/notifications.py`): https obligatorio, allowlist de hostname,
# timeout acotado, token SOLO en cabecera y redaccion de secretos antes de
# enviar. Lo que NO se copio es su dedup con Redis: aca el antispam sale del
# registro de cambios de `amenazas` y no hace falta ninguna infraestructura.
#
# Lo que se AGREGO sobre la referencia es el chequeo anti-SSRF: se resuelve el
# hostname y se rechaza si cae en una red privada, loopback o link-local. La
# allowlist sola no alcanza —un dominio publico puede resolver a 169.254.169.254
# y sacarle credenciales al metadata service de la nube— y este proceso corre en
# la misma maquina que la base.


class DestinoInvalido(Exception):
    """La URL del webhook no pasa las guardas. Falla CERRADO: no se envia."""


def _es_loopback(host: str) -> bool:
    if host in {"localhost", "127.0.0.1", "::1", "[::1]"}:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def validar_destino(url: str, cfg: dict, permitir_http_local: bool = False) -> str:
    """Valida la URL del webhook y devuelve el hostname. Tira `DestinoInvalido`.

    Falla cerrado en todo: allowlist vacia = no se envia a ningun lado.
    """
    partes = urlsplit(url or "")
    host = (partes.hostname or "").lower()
    if not host:
        raise DestinoInvalido("la URL del webhook no tiene host")
    # Credenciales en la URL: van a parar a cualquier log intermedio.
    if partes.username or partes.password:
        raise DestinoInvalido("la URL del webhook no puede llevar credenciales")

    loopback = _es_loopback(host)
    if partes.scheme == "http":
        if not (loopback and permitir_http_local and cfg.get("permitir_http_loopback")):
            raise DestinoInvalido(
                "el webhook exige https (http solo contra loopback y con "
                "ALERTAS_WEBHOOK_PERMITIR_HTTP_LOCAL=1)"
            )
    elif partes.scheme != "https":
        raise DestinoInvalido(f"esquema no soportado: {partes.scheme or '(vacio)'}")

    permitidos = {str(h).lower() for h in (cfg.get("hosts_permitidos") or [])}
    if host not in permitidos:
        # No se loguea la URL entera: puede llevar el token en la query de un
        # destino mal configurado, y ese log no se borra despues.
        raise DestinoInvalido(f"host '{host}' no esta en la allowlist del webhook")

    if not loopback:
        for direccion in _resolver(host):
            if (
                direccion.is_private
                or direccion.is_loopback
                or direccion.is_link_local
                or direccion.is_reserved
            ):
                raise DestinoInvalido(
                    f"host '{host}' resuelve a una direccion interna ({direccion})"
                )
    return host


def _resolver(host: str) -> list:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise DestinoInvalido(f"no se pudo resolver '{host}': {exc}") from exc
    direcciones = []
    for info in infos:
        try:
            direcciones.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    if not direcciones:
        raise DestinoInvalido(f"'{host}' no resolvio a ninguna direccion")
    return direcciones


def enviar_webhook(cuerpo: dict, cfg: dict | None = None) -> dict:
    """Manda la alerta al webhook. NUNCA propaga: devuelve el diagnostico.

    El registro no depende del canal. Si esto falla, la alerta ya esta en la
    base y visible en el dashboard: propagar la excepcion tiraria la corrida y
    perderiamos las alertas siguientes, que es exactamente al reves de lo que
    hay que priorizar.
    """
    cfg = cfg if cfg is not None else config_por_defecto()
    wcfg = (cfg or {}).get("webhook") or {}
    url = os.getenv("ALERTAS_WEBHOOK_URL", "").strip()
    if not url:
        return {"entrega": "sin_canal", "detalle": {"motivo": "sin ALERTAS_WEBHOOK_URL"}}

    permitir_http_local = os.getenv("ALERTAS_WEBHOOK_PERMITIR_HTTP_LOCAL") == "1"
    try:
        host = validar_destino(url, wcfg, permitir_http_local)
    except DestinoInvalido as exc:
        log.warning("webhook rechazado por las guardas: %s", exc)
        return {"entrega": "fallida", "detalle": {"error": str(exc), "guarda": True}}

    limpio = redactar(cuerpo, wcfg.get("claves_secretas") or [])
    crudo = json.dumps(limpio, ensure_ascii=False, default=str).encode("utf-8")
    tope = int(wcfg.get("cuerpo_maximo_bytes", 65536))
    if len(crudo) > tope:
        return {
            "entrega": "fallida",
            "detalle": {"error": f"cuerpo de {len(crudo)} bytes supera el tope de {tope}", "host": host},
        }

    cabeceras = {"Content-Type": "application/json"}
    token = os.getenv("ALERTAS_WEBHOOK_TOKEN", "").strip()
    if token:
        # SOLO en la cabecera. Nunca en el cuerpo ni en la query: el cuerpo se
        # guarda en `alertas.cuerpo` y la query queda en los logs del destino.
        cabeceras["Authorization"] = f"Bearer {token}"

    import httpx

    tiempo = httpx.Timeout(
        connect=float(wcfg.get("timeout_conexion_s", 3.0)),
        read=float(wcfg.get("timeout_lectura_s", 8.0)),
        write=float(wcfg.get("timeout_lectura_s", 8.0)),
        pool=float(wcfg.get("timeout_conexion_s", 3.0)),
    )
    try:
        # `follow_redirects=False`: un 302 puede llevar el Authorization a un
        # host que no esta en la allowlist, que es la allowlist evadida.
        with httpx.Client(timeout=tiempo, follow_redirects=False) as cliente:
            respuesta = cliente.post(url, content=crudo, headers=cabeceras)
        ok = 200 <= respuesta.status_code < 300
        return {
            "entrega": "entregada" if ok else "fallida",
            "detalle": {"host": host, "status": respuesta.status_code},
        }
    except Exception as exc:  # noqa: BLE001 - el canal nunca tira la corrida
        log.warning("fallo el envio del webhook a %s: %s", host, type(exc).__name__)
        return {
            "entrega": "fallida",
            "detalle": {"host": host, "error": f"{type(exc).__name__}: {exc}"},
        }


# ---------------------------------------------------------------------------
# EL MENSAJE
# ---------------------------------------------------------------------------


def cuerpo_de_alerta(
    g: Grupo,
    ventana: int,
    evidencia: list[dict],
    ahora: datetime,
    cfg: dict,
    verificacion: list[dict] | None = None,
) -> dict:
    """Lo mismo que dice la pantalla de detalle, y por el mismo motivo.

    Que tramo, que fenomeno, que señales la sostienen, con que antiguedad, y si
    esta corroborada por mas de un rol. Un aviso sin el porque se ignora a la
    segunda vez.

    Se congela tal cual en `alertas.cuerpo` (migracion 060): es la unica forma
    de auditar despues con QUE informacion delante decidio el operador.
    """
    lider = g.lider
    senales = []
    for ev in evidencia:
        detalle = ev.get("detalle") or {}
        sombra = detalle.get("en_sombra", ev.get("senal") in senales_en_sombra(reglas_por_defecto()))
        if sombra or (ev.get("aporte") is not None and ev["aporte"] <= 0):
            continue
        senales.append(
            {
                "senal": ev.get("senal"),
                "fenomeno": ev.get("fenomeno"),
                "rol": ev.get("rol"),
                "aporte": float(ev["aporte"]) if ev.get("aporte") is not None else None,
                "antiguedad_horas": antiguedad_de_evidencia(ev.get("detalle") or {}, ahora),
                "resumen": (ev.get("detalle") or {}).get("resumen"),
                "event_id": ev.get("event_id"),
            }
        )
    senales.sort(key=lambda s: (s["aporte"] or 0.0), reverse=True)

    return {
        "titulo": (
            f"{g.ruta} km {g.km_desde:.0f}–{g.km_hasta:.0f}: "
            f"{'cierre confirmado' if g.forzada_por_cierre else g.estado}"
        ),
        "estado": g.estado,
        "estado_previo": lider.estado_previo,
        "motivo": g.motivo,
        "ventana_horas": ventana,
        "desde": lider.desde,
        "hasta": lider.hasta,
        # Hasta cuando esto pide algo. Va en el cuerpo congelado y en el
        # webhook: quien recibe el aviso tiene que poder saber cuando deja de
        # ser relevante sin volver a consultarnos.
        "expira_en": calcular_expiracion(lider.hasta, ahora, ventana, cfg),
        "ruta": g.ruta,
        "km_desde": g.km_desde,
        "km_hasta": g.km_hasta,
        "provincias": g.provincias,
        "tramos": len(g.tramos),
        "tramo_lider": lider.tramo_id,
        "fenomenos": g.fenomenos,
        "roles": g.roles,
        # La distincion que decide si un transportista cree la alerta o la
        # ignora: un fenomeno visto por MAS DE UN ROL independiente (un
        # pronostico y una observacion) no es lo mismo que el mismo pronostico
        # leido dos veces.
        "corroborada": g.corroborada,
        "probabilidad_max": g.probabilidad_max,
        "riesgo_max": g.riesgo_max,
        # `forzada_por_cierre` no es una estimacion: una autoridad con potestad
        # sobre la calzada reporto el cierre. Va marcado aparte para que no se
        # lea como un numero del modelo.
        "cierre_confirmado_por_autoridad": g.forzada_por_cierre,
        "senales": senales,
        # Lo que un humano FIRMO sobre este tramo (`impactos.verificado_*`), y
        # que no es evidencia: no entro al calculo ni lo corrobora. Va aparte
        # porque contesta la otra pregunta —"¿alguien ya miro que paso aca?"— y
        # porque mezclarlo con `senales` seria calibrar el motor contra su
        # propia salida.
        #
        # `[]` significa "sin verificacion humana" y se DICE en el texto: una
        # clave ausente se leeria como que no aplica. **Una ausencia de firma no
        # autoriza el despacho**, igual que una ausencia de alerta.
        "verificacion_humana": list(verificacion or []),
        "version_reglas": lider.version_reglas,
        "emitida_en": ahora,
        "leyenda": str((cfg or {}).get("leyenda") or LEYENDA),
    }


def texto_de_alerta(cuerpo: dict) -> str:
    """El mismo cuerpo en una linea legible, para el CLI y para los logs."""
    partes = [cuerpo.get("titulo", "")]
    if cuerpo.get("fenomenos"):
        partes.append("por " + ", ".join(cuerpo["fenomenos"]))
    partes.append(f"{cuerpo.get('tramos', 1)} tramo(s)")
    partes.append(f"p={cuerpo.get('probabilidad_max')}")
    if cuerpo.get("corroborada"):
        partes.append(f"corroborada ({', '.join(cuerpo.get('roles') or [])})")
    # La ausencia de firma se dice con esas palabras. Si no se imprimiera, el
    # operador no podria distinguir "nadie miro" de "no se le pregunto a nadie".
    verificacion = cuerpo.get("verificacion_humana")
    if verificacion:
        ultima = verificacion[0]
        partes.append(
            f"verificado por {ultima.get('verificado_por')} "
            f"({ultima.get('consecuencia')}, {len(verificacion)} firma(s))"
        )
    else:
        partes.append("sin verificacion humana")
    return " · ".join(str(p) for p in partes if p)


# ---------------------------------------------------------------------------
# Lectura: candidatos de una corrida
# ---------------------------------------------------------------------------


def corridas_pendientes(cur, ventana: int, cfg: dict, ahora: datetime) -> list[dict]:
    """Corridas de `amenazas` de esa ventana que el productor no evaluo todavia.

    Las mas viejas que `frescura_maxima_horas` se devuelven marcadas para
    SALTEAR: un aviso sobre un cambio de estado de hace 15 h no es una alerta,
    es historia. Se marcan igual como evaluadas para que el cursor avance —si no,
    el primer arranque del job vaciaria toda la cola de golpe y despues
    reprocesaria lo mismo en cada pasada.
    """
    limite = int(cfg.get("corridas_max_por_pasada", 8))
    frescura = float(cfg.get("frescura_maxima_horas", 3))
    cur.execute(
        """
        SELECT DISTINCT a.calculado_en
          FROM amenazas a
         WHERE a.ventana_horas = %(v)s
           -- Nunca una corrida posterior a `ahora`: sin esto un `ahora`
           -- explicito (replay, tests) evaluaria el futuro.
           AND a.calculado_en <= %(ahora)s
           AND NOT EXISTS (
                 SELECT 1 FROM alertas_corridas c
                  WHERE c.ventana_horas = a.ventana_horas
                    AND c.calculado_en = a.calculado_en
               )
         ORDER BY a.calculado_en
        """,
        {"v": ventana, "ahora": ahora},
    )
    filas = cur.fetchall()
    # Se recortan las MAS VIEJAS y no las mas nuevas: si hay backlog, lo que
    # importa es llegar al presente, no procesar el pasado en orden.
    if len(filas) > limite:
        saltear = filas[: len(filas) - limite]
        filas = filas[len(filas) - limite :]
    else:
        saltear = []
    salida = [
        {"calculado_en": f["calculado_en"], "saltear": True, "motivo": "backlog"}
        for f in saltear
    ]
    for f in filas:
        vieja = (ahora - f["calculado_en"]).total_seconds() / 3600.0 > frescura
        salida.append(
            {
                "calculado_en": f["calculado_en"],
                "saltear": vieja,
                "motivo": "antiguedad" if vieja else None,
            }
        )
    return salida


def _resumir_senales(evidencia: list[dict]) -> tuple[list[str], list[str], set[str]]:
    """Los roles deben coincidir en un mismo fenómeno y tener raíz independiente."""
    reglas = reglas_por_defecto()
    sombras = senales_en_sombra(reglas)
    admitidos = set(reglas["correlacion"]["corroboracion"]["fenomenos_corroborables"])
    por_fenomeno: dict[str, list[Aporte]] = {}
    roles = set()
    for e in evidencia:
        if e["aporte"] <= 0 or e.get("en_sombra", e["senal"] in sombras):
            continue
        clave = e["fenomeno"] or e["senal"]
        ap = Aporte(e["senal"], e["aporte"], e, fenomeno=e["fenomeno"], rol=e["rol"])
        por_fenomeno.setdefault(clave, []).append(ap)
        if e["rol"]:
            roles.add(e["rol"])
    corroborados = {
        f for f, aportes in por_fenomeno.items()
        if f in admitidos and cantidad_roles_independientes(aportes) >= 2
    }
    return sorted(por_fenomeno), sorted(roles), corroborados


def leer_candidatos(cur, ventana: int, calculado_en: datetime, ahora: datetime | None = None) -> list[Candidato]:
    """Compara la elegibilidad de dos evaluaciones aunque el nivel sea igual."""
    cur.execute(
        """
        SELECT n.id AS amenaza_id, n.tramo_id, r.ruta, r.jurisdiccion,
               r.km_desde::float8 AS km_desde, r.km_hasta::float8 AS km_hasta, r.provincia,
               n.estado::text AS estado, p.estado::text AS estado_previo,
               n.probabilidad::float8 AS probabilidad, n.riesgo::float8 AS riesgo,
               n.forzada_por_cierre, p.forzada_por_cierre AS cierre_previo,
               n.desde, n.hasta, n.version_reglas, e.actual, e.anterior,
               (v.amenaza_id IS DISTINCT FROM n.id OR v.vigencia NOT IN ('vigente','futura')
                 OR v.vigente_hasta <= %(ahora)s) AS superada
          FROM amenazas n
          JOIN red_vial r ON r.id = n.tramo_id
          LEFT JOIN estado_actual_tramo v ON v.tramo_id = n.tramo_id
                       AND v.ventana_horas = n.ventana_horas
          LEFT JOIN LATERAL (
                SELECT a2.id, a2.estado, a2.forzada_por_cierre
                  FROM amenazas a2
                 WHERE a2.tramo_id = n.tramo_id AND a2.ventana_horas = n.ventana_horas
                   AND a2.calculado_en < n.calculado_en
                 ORDER BY a2.calculado_en DESC LIMIT 1
          ) p ON true
          CROSS JOIN LATERAL (
             SELECT jsonb_agg(d) FILTER (WHERE id = n.id) AS actual,
                    jsonb_agg(d) FILTER (WHERE id = p.id) AS anterior
               FROM (
                  SELECT ev.amenaza_id AS id, jsonb_build_object(
                             'senal',ev.senal,'fenomeno',ev.fenomeno,'rol',ev.rol,
                             'aporte',ev.aporte,'linajes',ev.detalle->'linajes',
                             'event_id',ev.event_id,'ocurrido_desde',ev.detalle->'ocurrido_desde',
                             'ocurrido_hasta',ev.detalle->'ocurrido_hasta',
                             'linaje',ev.detalle->'linaje','fuentes',ev.detalle->'fuentes')
                         || CASE WHEN ev.detalle ? 'en_sombra'
                                 THEN jsonb_build_object('en_sombra',ev.detalle->'en_sombra')
                                 ELSE '{}'::jsonb END AS d
                    FROM amenaza_evidencia ev
                   WHERE ev.amenaza_id IN (n.id,p.id) AND ev.aporte > 0
               ) evidencia
          ) e
         WHERE n.ventana_horas = %(v)s AND n.calculado_en = %(c)s AND n.estado <> 'INFO'
        """,
        {"v": ventana, "c": calculado_en, "ahora": ahora or calculado_en},
    )
    salida = []
    for f in cur.fetchall():
        actual = f.pop("actual") or []
        anterior = f.pop("anterior") or []
        fenomenos, roles, corroborados = _resumir_senales(actual)
        anteriores, _, previos = _resumir_senales(anterior)
        eventos = tuple(sorted({e["event_id"] for e in actual if e.get("event_id")}))
        if f["forzada_por_cierre"] and len(actual) == 1:
            # La ventana del motor puede ser mucho más larga que el corte.
            for campo, limite in (("desde", max), ("hasta", min)):
                fecha = actual[0].get("ocurrido_" + campo)
                if fecha:
                    f[campo] = limite(f[campo], datetime.fromisoformat(fecha))
            if f["hasta"] <= max(f["desde"], ahora or calculado_en):
                f["superada"] = True
        cierre_previo = f.pop("cierre_previo")
        novedad = None
        if f["estado"] == f["estado_previo"]:
            if f["forzada_por_cierre"] and not cierre_previo:
                novedad = "confirmacion"
            elif f["forzada_por_cierre"] and set(eventos) - {e.get("event_id") for e in anterior}:
                novedad = "nueva_evidencia"
            elif corroborados - previos:
                novedad = "corroboracion"
            elif fenomenos and anteriores and set(fenomenos).isdisjoint(anteriores):
                novedad = "nueva_evidencia"
        salida.append(Candidato(**f, fenomenos=fenomenos, roles=roles,
                                corroborada=bool(corroborados), novedad=novedad, eventos=eventos))
    return salida


def _leer_evidencia(cur, amenaza_id: int) -> list[dict]:
    """La evidencia del tramo lider, con la antiguedad REAL de cada reporte.

    Las señales que nacen de un hecho reportado no escriben ninguna marca de
    tiempo en su `detalle` (guardan `frescura`, que es un factor, no una hora).
    Se sale a buscar `events.ultima_actualizacion` por la FK: "hace cuánto que
    alguien confirmó esto" es exactamente lo que decide si un operador le cree
    al aviso, y dejarlo en "sin fecha" era tirar el dato teniendo la FK al lado.
    """
    cur.execute(
        """
        SELECT ev.senal, ev.fenomeno, ev.rol, ev.aporte, ev.event_id,
               CASE
                 WHEN e.id IS NULL THEN ev.detalle
                 ELSE ev.detalle || jsonb_build_object(
                        'ultima_actualizacion', e.ultima_actualizacion,
                        'resumen', COALESCE(ev.detalle ->> 'resumen', e.resumen))
               END AS detalle
          FROM amenaza_evidencia ev
          LEFT JOIN events e ON e.id = ev.event_id
         WHERE ev.amenaza_id = %s
         ORDER BY ev.aporte DESC NULLS LAST
        """,
        (amenaza_id,),
    )
    return cur.fetchall()


def _leer_verificacion_humana(cur, tramo_id: int, desde: datetime) -> list[dict]:
    """Las firmas humanas sobre el tramo lider, desde el inicio de la ventana.

    `impactos.verificado_por/verificado_en` (migracion 043) se escribian desde
    el dashboard y no los leia nadie: la firma existia en la base y no en el
    aviso. Una consecuencia que un humano MIRO y una que salio del pipeline no
    son la misma afirmacion, y el que recibe la alerta necesita saber cual de
    las dos tiene delante.

    NO es evidencia y no entra a `senales`: `impactos` no toca el motor. Se lee
    aparte, con su propia clave en el cuerpo.
    """
    cur.execute(
        """
        SELECT i.id, i.tramo_id, i.fenomeno, i.consecuencia::text AS consecuencia,
               i.origen::text AS origen, i.verificado_por, i.verificado_en, i.nota
          FROM impactos i
         WHERE i.tramo_id = %(t)s
           AND i.verificado_en IS NOT NULL
           AND i.hasta >= %(desde)s
         ORDER BY i.verificado_en DESC, i.fenomeno
        """,
        {"t": tramo_id, "desde": desde},
    )
    return cur.fetchall()


def _alertas_recientes(cur, claves: list[str], ahora: datetime, cfg: dict) -> dict[str, list[dict]]:
    if not claves:
        return {}
    # Puede haber varios episodios simultáneos de la misma ruta. Buscar sólo
    # el último silenciaría otro corte o perdería el silencio del primero.
    cur.execute(
        """
        SELECT clave, estado::text AS estado, emitida_en, desde, hasta,
               km_desde, km_hasta, corroborada
          FROM alertas_con_respuesta
         WHERE clave = ANY(%s) AND emitida_en BETWEEN %s AND %s
           AND vigencia IN ('vigente','parcial','sin_vencimiento')
         ORDER BY emitida_en DESC
        """,
        (claves, ahora - timedelta(hours=float(cfg.get("silencio_horas", 6))), ahora),
    )
    resultado: dict[str, list[dict]] = {}
    for f in cur.fetchall():
        resultado.setdefault(f["clave"], []).append(f)
    return resultado


def _omitir(cur, candidatos, motivo: str, dry_run: bool) -> None:
    if dry_run or not candidatos:
        return
    cur.execute(
        """INSERT INTO alertas_omisiones(amenaza_id,motivo)
           SELECT unnest(%s::bigint[]), %s ON CONFLICT DO NOTHING""",
        ([c.amenaza_id for c in candidatos], motivo),
    )


def evaluar(
    cur,
    cfg: dict | None = None,
    ahora: datetime | None = None,
    dry_run: bool = False,
    enviar: bool = True,
) -> dict:
    """Recorre las corridas pendientes de `amenazas` y emite las alertas.

    `dry_run` corre todo el pipeline e imprime sin escribir NADA: ni las
    alertas, ni el cursor de `alertas_corridas`, ni el webhook (misma semantica
    que el resto del proyecto).
    """
    cfg = cfg if cfg is not None else config_por_defecto()
    ahora = ahora or datetime.now(timezone.utc)
    ventanas = [int(v) for v in (cfg.get("ventanas") or [24])]
    minimo = orden_estado(cfg.get("estado_minimo", "WATCH"))
    tope = int(cfg.get("tope_por_corrida", 12))
    solo_ascensos = bool(cfg.get("solo_ascensos", True))

    resumen: dict = {
        "ahora": ahora,
        "dry_run": dry_run,
        "estado_minimo": str(cfg.get("estado_minimo", "WATCH")).upper(),
        "ventanas": ventanas,
        "corridas_evaluadas": 0,
        "corridas_salteadas": 0,
        "candidatos": 0,
        "grupos": 0,
        "emitidas": 0,
        "suprimidas": {"silencio": 0, "tope": 0, "sin_corroborar": 0, "superada": 0},
        "por_estado": {},
        "por_fenomeno": {},
        "alertas": [],
        "entrega": {"entregada": 0, "fallida": 0, "sin_canal": 0},
    }

    for ventana in ventanas:
        pendientes: set[tuple[int, str]] = set()
        for corrida in corridas_pendientes(cur, ventana, cfg, ahora):
            calculado_en = corrida["calculado_en"]
            if corrida["saltear"]:
                resumen["corridas_salteadas"] += 1
                if not dry_run:
                    _marcar_corrida(
                        cur, ventana, calculado_en, 0, 0, 0, {corrida["motivo"]: 1}
                    )
                continue

            resumen["corridas_evaluadas"] += 1
            filas = leer_candidatos(cur, ventana, calculado_en, ahora)
            candidatos = []
            superadas = []
            sin_cambio = []
            for c in filas:
                if orden_estado(c.estado) < minimo:
                    continue
                clave_previa = (c.tramo_id, c.estado)
                if c.superada:
                    if c.novedad or es_ascenso(c.estado, c.estado_previo):
                        pendientes.add(clave_previa)
                    superadas.append(c)
                    continue
                if solo_ascensos and not (es_ascenso(c.estado, c.estado_previo) or c.novedad):
                    if clave_previa not in pendientes:
                        sin_cambio.append(c)
                        continue
                    c.novedad = "nueva_evidencia"
                candidatos.append(c)
            _omitir(cur, superadas, "superada", dry_run)
            _omitir(cur, sin_cambio, "sin_cambio", dry_run)
            resumen["suprimidas"]["superada"] += len(superadas)
            resumen["candidatos"] += len(candidatos)

            todos = agrupar(candidatos, cfg)
            resumen["grupos"] += len(todos)

            # Un WATCH que sostiene un pronostico solo NO despierta a nadie:
            # es el 97 % del volumen y es donde el motor esta menos calibrado.
            # Ver `pasa_exigencias` para el numero medido.
            grupos = [g for g in todos if pasa_exigencias(g, cfg)]
            sin_corroborar = len(todos) - len(grupos)
            _omitir(cur, [c for g in todos if not pasa_exigencias(g, cfg) for c in g.tramos],
                    "sin_corroborar", dry_run)
            resumen["suprimidas"]["sin_corroborar"] += sin_corroborar

            claves = [clave_episodio(g, ventana, cfg) for g in grupos]
            previas = _alertas_recientes(cur, claves, ahora, cfg)

            emitibles = []
            silenciadas = 0
            for g, clave in zip(grupos, claves):
                if any(silenciada(g, previa, ahora, cfg) for previa in previas.get(clave, [])):
                    _omitir(cur, g.tramos, "silencio", dry_run)
                    silenciadas += 1
                    continue
                emitibles.append((g, clave))

            por_tope = max(0, len(emitibles) - tope)
            _omitir(cur, [c for g, _ in emitibles[tope:] for c in g.tramos], "tope", dry_run)
            emitibles = emitibles[:tope]
            suprimidas = {
                "superada": len(superadas),
                "silencio": silenciadas,
                "tope": por_tope,
                "sin_corroborar": sin_corroborar,
            }
            resumen["suprimidas"]["silencio"] += silenciadas
            resumen["suprimidas"]["tope"] += por_tope

            emitidas = 0
            for g, clave in emitibles:
                lider = g.lider
                evidencia = _leer_evidencia(cur, lider.amenaza_id)
                verificacion = _leer_verificacion_humana(
                    cur, lider.tramo_id, lider.desde
                )
                cuerpo = cuerpo_de_alerta(
                    g, ventana, evidencia, ahora, cfg, verificacion
                )
                if not dry_run:
                    alerta_id = _insertar(
                        cur, g, clave, ventana, calculado_en, cuerpo, ahora, cfg
                    )
                    if alerta_id is None:
                        continue
                    cuerpo["alerta_id"] = alerta_id
                resumen["alertas"].append(cuerpo)
                resumen["por_estado"][g.estado] = resumen["por_estado"].get(g.estado, 0) + 1
                for f in g.fenomenos or ["(sin fenomeno)"]:
                    resumen["por_fenomeno"][f] = resumen["por_fenomeno"].get(f, 0) + 1
                emitidas += 1
                if dry_run:
                    continue
                entrega = (
                    enviar_webhook(cuerpo, cfg)
                    if enviar
                    else {"entrega": "sin_canal", "detalle": {"motivo": "envio desactivado"}}
                )
                resumen["entrega"][entrega["entrega"]] = (
                    resumen["entrega"].get(entrega["entrega"], 0) + 1
                )
                cur.execute(
                    """
                    UPDATE alertas
                       SET entrega = %s::entrega_alerta,
                           entregada_en = CASE WHEN %s = 'entregada' THEN now() END,
                           entrega_detalle = %s::jsonb
                     WHERE id = %s
                    """,
                    (
                        entrega["entrega"],
                        entrega["entrega"],
                        json.dumps(entrega["detalle"], default=str),
                        alerta_id,
                    ),
                )

            resumen["emitidas"] += emitidas
            if not dry_run:
                # `grupos` es el total ANTES de las exigencias: el desglose de
                # por que no se emitio el resto esta en `suprimidas`, y sin el
                # total la auditoria del umbral no cierra.
                _marcar_corrida(
                    cur, ventana, calculado_en, len(candidatos), len(todos), emitidas, suprimidas
                )

    return resumen


def _marcar_corrida(
    cur,
    ventana: int,
    calculado_en: datetime,
    candidatos: int,
    grupos: int,
    emitidas: int,
    suprimidas: dict,
) -> None:
    cur.execute(
        """
        INSERT INTO alertas_corridas
               (ventana_horas, calculado_en, candidatos, grupos, emitidas, suprimidas)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (ventana_horas, calculado_en) DO NOTHING
        """,
        (ventana, calculado_en, candidatos, grupos, emitidas, json.dumps(suprimidas)),
    )


def _insertar(
    cur,
    g: Grupo,
    clave: str,
    ventana: int,
    calculado_en: datetime,
    cuerpo: dict,
    ahora: datetime,
    cfg: dict | None = None,
) -> int | None:
    lider = g.lider
    # La columna tiene que decir LO MISMO que el mensaje congelado: si el aviso
    # dijo "esto vence a las 20:00", el listado no puede opinar otra cosa. Por
    # eso se lee del cuerpo y solo se recalcula si el cuerpo no lo trae (un
    # llamador viejo); nunca se calcula dos veces en paralelo.
    expira_en = cuerpo.get("expira_en") or calcular_expiracion(
        lider.hasta, ahora, ventana, cfg
    )
    cur.execute(
        """
        INSERT INTO alertas (clave, emitida_en, calculado_en, ventana_horas, estado,
                             estado_previo, motivo, ruta, km_desde, km_hasta,
                             provincias, fenomenos, roles, corroborada,
                             forzada_por_cierre, tramos, tramo_id, amenaza_id,
                             probabilidad_max, riesgo_max, desde, hasta, expira_en,
                             version_reglas, cuerpo)
        VALUES (%s, %s, %s, %s, %s::estado_amenaza, %s::estado_amenaza,
                %s::motivo_alerta, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (clave, calculado_en, km_desde) DO NOTHING
        RETURNING id
        """,
        (
            clave,
            ahora,
            calculado_en,
            ventana,
            g.estado,
            lider.estado_previo,
            g.motivo,
            g.ruta,
            g.km_desde,
            g.km_hasta,
            g.provincias,
            g.fenomenos,
            g.roles,
            g.corroborada,
            g.forzada_por_cierre,
            len(g.tramos),
            lider.tramo_id,
            lider.amenaza_id,
            g.probabilidad_max,
            g.riesgo_max,
            lider.desde,
            lider.hasta,
            expira_en,
            lider.version_reglas,
            json.dumps(cuerpo, default=str),
        ),
    )
    fila = cur.fetchone()
    if fila is None:
        return None
    alerta_id = fila["id"]
    for c in g.tramos:
        cur.execute(
            """
            INSERT INTO alerta_amenaza (alerta_id, amenaza_id, tramo_id)
            VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
            """,
            (alerta_id, c.amenaza_id, c.tramo_id),
        )
    return alerta_id


# ---------------------------------------------------------------------------
# EL CIERRE DEL CIRCULO: la respuesta del operador -> `impactos` origen manual
# ---------------------------------------------------------------------------


def responder(
    cur,
    alerta_id: int,
    decision: str,
    respondido_por: str,
    que_paso: str | None = None,
    nota: str | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Guarda la respuesta y, si dice QUE PASO, escribe la verdad de campo.

    Las dos preguntas van separadas y no es un detalle: que el operador haya
    cancelado el despacho NO dice que la ruta estuviera cortada, dice que
    decidio no arriesgarse. Fundirlas convertiria la prudencia del operador en
    evidencia de que el modelo acerto.

    La fila de `impactos` sale con `origen = 'manual'` —no `corroborado`, porque
    no hay ninguna fila automatica detras que este confirmando— y con
    `verificado_por/verificado_en` puestos. Es el campo que hoy esta vacio y
    bloquea toda la calibracion.

    IMPORTANTE (principio que la app paralela documenta bien y se comparte): la
    verdad de campo NO se materializa como efecto colateral de la consolidacion
    de eventos. Que el operador diga "si, estaba cortada" es un dato
    INDEPENDIENTE de nuestra derivacion automatica, y tiene que quedar
    distinguible: por eso `origen` propio, `hecho_id` en NULL y el rastro hasta
    la alerta en `detalle`.
    """
    if decision not in DECISIONES:
        raise ValueError(f"decision invalida: {decision}")
    if que_paso is not None and que_paso not in CONSECUENCIAS:
        raise ValueError(f"consecuencia invalida: {que_paso}")
    ahora = ahora or datetime.now(timezone.utc)

    cur.execute(
        """
        SELECT id, tramo_id, ruta, km_desde, km_hasta, fenomenos, desde, hasta,
               estado::text AS estado, ventana_horas, tramos
          FROM alertas WHERE id = %s
        """,
        (alerta_id,),
    )
    alerta = cur.fetchone()
    if alerta is None:
        raise ValueError(f"no existe la alerta {alerta_id}")

    impacto_id = None
    if que_paso is not None:
        impacto_id = _escribir_impacto_manual(cur, alerta, que_paso, respondido_por, nota, ahora)

    cur.execute(
        """
        INSERT INTO alerta_respuestas (alerta_id, respondida_en, respondido_por,
                                       decision, que_paso, impacto_id, nota)
        VALUES (%s, %s, %s, %s::decision_operador, %s::consecuencia_impacto, %s, %s)
        ON CONFLICT (alerta_id) DO UPDATE SET
            respondida_en  = excluded.respondida_en,
            respondido_por = excluded.respondido_por,
            decision       = excluded.decision,
            -- Una respuesta posterior sin resultado NO borra el resultado que
            -- ya se sabia: el operador puede volver a tocar la decision.
            que_paso       = COALESCE(excluded.que_paso, alerta_respuestas.que_paso),
            impacto_id     = COALESCE(excluded.impacto_id, alerta_respuestas.impacto_id),
            nota           = COALESCE(excluded.nota, alerta_respuestas.nota)
        RETURNING id, impacto_id
        """,
        (alerta_id, ahora, respondido_por, decision, que_paso, impacto_id, nota),
    )
    fila = cur.fetchone()
    return {
        "respuesta_id": fila["id"],
        "impacto_id": fila["impacto_id"],
        "alerta_id": alerta_id,
        "decision": decision,
        "que_paso": que_paso,
    }


def _fenomeno_para_impacto(fenomenos: list[str] | None) -> str:
    """Con que nombre entra al catalogo. El primero por orden alfabetico estable.

    Se elige UNO y no todos porque el humano contesto UNA vez: escribir una fila
    por fenomeno multiplicaria un testimonio por tres. El resto de los fenomenos
    queda en `detalle.fenomenos` para que la fila siga siendo interpretable.
    """
    reales = sorted(f for f in (fenomenos or []) if f in FENOMENOS_DEL_MOTOR)
    if not reales:
        # Ninguno de los nombres es un fenomeno del motor: la alerta la sostiene
        # una señal sin fenomeno (cierre confirmado por autoridad, tasa base).
        # No es un hueco, es un reporte vial, y va al catalogo con ese nombre.
        return FENOMENO_REPORTE
    return FENOMENO_A_IMPACTO.get(reales[0], reales[0])


def _escribir_impacto_manual(
    cur,
    alerta: dict,
    que_paso: str,
    respondido_por: str,
    nota: str | None,
    ahora: datetime,
) -> int:
    """Una fila de `impactos` con `origen = 'manual'`. UNA, sobre el tramo lider.

    Una alerta puede agrupar 20 tramos; una persona que contesta hizo UNA
    observacion. Escribir 20 filas multiplicaria por veinte la evidencia de
    campo a partir de un solo testimonio y arruinaria justo la tabla que existe
    para calibrar. El alcance completo del grupo queda en `detalle`.

    La ventana es [desde, min(ahora, hasta)]: el operador solo puede atestiguar
    sobre lo que YA paso. Afirmar sobre el resto de la ventana seria inventar.
    """
    fenomeno = _fenomeno_para_impacto(alerta.get("fenomenos"))
    desde = alerta["desde"]
    hasta = min(alerta["hasta"], ahora)
    if hasta < desde:
        hasta = desde

    # Si hay medicion sobre ese tramo en esa ventana se adjunta: una fila con
    # magnitud sirve para calibrar un umbral, una sin magnitud solo cuenta como
    # verificacion. No siempre la hay y NO se inventa.
    magnitud = None
    try:
        from core.impactos import FENOMENOS as FENOMENOS_IMPACTO
        from core.impactos import magnitud_en_ventana

        if fenomeno in FENOMENOS_IMPACTO:
            magnitud = magnitud_en_ventana(cur, alerta["tramo_id"], fenomeno, desde, hasta)
    except Exception:  # noqa: BLE001 - sin medicion la fila vale igual
        log.debug("no se pudo adjuntar magnitud al impacto manual", exc_info=True)

    detalle = {
        "origen_dato": "respuesta_a_alerta",
        "alerta_id": alerta["id"],
        "estado_alertado": alerta["estado"],
        "ventana_horas": alerta["ventana_horas"],
        "ruta": alerta["ruta"],
        "km_desde": float(alerta["km_desde"]),
        "km_hasta": float(alerta["km_hasta"]),
        "tramos_del_grupo": alerta["tramos"],
        "fenomenos": list(alerta.get("fenomenos") or []),
        # Que esta fila es UN testimonio y no `tramos_del_grupo` testimonios.
        "testimonios": 1,
    }
    if magnitud:
        detalle |= {k: v for k, v in magnitud.items() if k not in {"magnitud", "unidad", "fuente"}}

    cur.execute(
        """
        INSERT INTO impactos (tramo_id, hecho_id, fenomeno, desde, hasta,
                              magnitud, magnitud_unidad, magnitud_fuente,
                              consecuencia, origen, verificado_por, verificado_en,
                              nota, detalle)
        VALUES (%(tramo)s, NULL, %(fenomeno)s, %(desde)s, %(hasta)s,
                %(magnitud)s, %(unidad)s, %(fuente)s,
                %(consecuencia)s::consecuencia_impacto, 'manual',
                %(por)s, %(cuando)s, %(nota)s, %(detalle)s::jsonb)
        ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL
        DO UPDATE SET
            consecuencia   = excluded.consecuencia,
            origen         = 'manual',
            verificado_por = excluded.verificado_por,
            verificado_en  = excluded.verificado_en,
            hasta          = excluded.hasta,
            nota           = COALESCE(excluded.nota, impactos.nota),
            detalle        = impactos.detalle || excluded.detalle
        RETURNING id
        """,
        {
            "tramo": alerta["tramo_id"],
            "fenomeno": fenomeno,
            "desde": desde,
            "hasta": hasta,
            "magnitud": (magnitud or {}).get("magnitud"),
            "unidad": (magnitud or {}).get("unidad"),
            "fuente": (magnitud or {}).get("fuente"),
            "consecuencia": que_paso,
            "por": respondido_por,
            "cuando": ahora,
            "nota": nota,
            "detalle": json.dumps(detalle, default=str),
        },
    )
    return cur.fetchone()["id"]


# ---------------------------------------------------------------------------
# Lectura para el CLI
# ---------------------------------------------------------------------------


def listar(
    cur,
    limite: int = 20,
    solo_sin_responder: bool = False,
    incluir_expiradas: bool = False,
) -> list[dict]:
    """Las alertas VIGENTES por defecto; el historico completo con el flag.

    Que el default sea "vigentes" es el punto: una lista que solo crece se deja
    de mirar. Pero el historico nunca se borra ni se esconde para siempre —
    `incluir_expiradas=True` lo devuelve entero.

    `vigencia = 'sin_vencimiento'` (expira_en NULL, o sea no calculable) NO se
    filtra nunca: no es ni vigente ni expirada, y esconderla seria decidir por
    ella. Se devuelve marcada para que el llamador la muestre aparte.
    """
    condiciones = []
    if solo_sin_responder:
        condiciones.append("NOT respondida")
    if not incluir_expiradas:
        condiciones.append("vigencia IN ('vigente','parcial','sin_vencimiento')")
    where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    cur.execute(
        f"""
        SELECT id, emitida_en, ruta, km_desde, km_hasta, estado::text AS estado,
               estado_previo::text AS estado_previo, motivo::text AS motivo,
               fenomenos, roles, corroborada, tramos, probabilidad_max,
               entrega::text AS entrega, respondida, con_verdad_de_campo,
               decision::text AS decision, que_paso::text AS que_paso, impacto_id,
               expira_en, vigencia, tramos_vigentes
          FROM alertas_con_respuesta
         {where}
         ORDER BY emitida_en DESC, id DESC
         LIMIT %s
        """,
        (limite,),
    )
    return cur.fetchall()


def rendimiento(cur) -> dict:
    cur.execute("SELECT * FROM alertas_rendimiento")
    return cur.fetchone() or {}


def expiradas_sin_responder(cur) -> dict:
    """El costo de filtrar por vigencia, contado y no escondido.

    Una alerta que vencio sin que nadie la contestara es verdad de campo que se
    perdio. Si este numero crece, el problema no es el vencimiento: es que la
    cola no se contesta, y hay que verlo al pie del listado y no descubrirlo
    dentro de seis meses.
    """
    cur.execute("SELECT * FROM alertas_expiradas_sin_responder")
    return cur.fetchone() or {"alertas": 0, "primera": None, "ultima": None}
