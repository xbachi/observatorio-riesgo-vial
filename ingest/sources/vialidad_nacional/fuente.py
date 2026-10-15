"""Fuente Vialidad Nacional: estado de rutas de la red nacional.

Un solo GET al CSV de la Google Sheet publica que alimenta la tabla de
argentina.gob.ar. Ver FUENTE.md para el contrato, los conteos verificados y
las decisiones de mapeo.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx

from core import cache_llm
from core.db import conexion
from core.geo import normalizar_ruta
from core.llm import (
    ClienteLLM,
    ExtraccionFallida,
    LimiteSuscripcion,
    cargar_prompt,
    llm_disponible,
    motivo_llm_no_disponible,
)
from core.modelos import (
    ExtraidoPor,
    NaturalezaVentana,
    Observacion,
    ResultadoExtraccion,
    Sentido,
    Severidad,
    TipoEvento,
)
from core.restricciones import restriccion_explicita
from core.runner import DocumentoCrudo, FuenteBase
from core.texto import kms_en_texto, sentido_en_texto, sin_html

log = logging.getLogger(__name__)

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")

ID_SPREADSHEET = "17AqjqeNvM4nG6cOUsUFKFaKXMiNmztYfzHIxeM9FcXk"
HOJA = "tablavisible"
URL_CSV = (
    f"https://docs.google.com/spreadsheets/d/{ID_SPREADSHEET}"
    f"/gviz/tq?tqx=out:csv&sheet={HOJA}"
)

TIMEOUT_S = 30.0
REINTENTOS = 1

# El sheet cubre las 23 provincias y se ingieren todas: el observatorio es
# nacional. No hay filtro geografico en esta fuente.

CLAVE_PROVINCIA = "filtro-provincia"
CLAVE_RUTA = "filtro-ruta"
CLAVE_TRAMO = "filtro-tramo"
CLAVE_ESTADO = "estado"
CLAVE_CALZADA = "calzada"
CLAVE_EXTENSION = "extension"
CLAVE_CONOCE_MAS = "conoce-mas"
CLAVE_OBSERVACIONES = "observaciones"
CLAVE_ACTUALIZADO = "actualizado"

# El contrato completo de la fila 1 del gviz (ver FUENTE.md, "Contrato del
# servicio: encabezado esperado"). `filas_del_csv` exige este conjunto EXACTO
# antes de tocar el LLM: una columna que falta puede significar que el sheet
# perdio un dato que el codigo da por sentado (silencioso hasta que alguien lo
# nota en el dashboard); una columna nueva puede ser el primer sintoma de que
# Vialidad Nacional cambio la forma del sheet. Las ~16 columnas vacias al
# final de cada fila (artefacto del gviz, ver FUENTE.md) no forman parte de
# este conjunto: se descartan antes de comparar.
CABECERA_ESPERADA = frozenset(
    {
        CLAVE_PROVINCIA,
        CLAVE_RUTA,
        CLAVE_TRAMO,
        CLAVE_ESTADO,
        CLAVE_CALZADA,
        CLAVE_EXTENSION,
        CLAVE_CONOCE_MAS,
        CLAVE_OBSERVACIONES,
        CLAVE_ACTUALIZADO,
    }
)

# Horizonte maximo, contado desde la publicacion del parte, para aceptar un
# `vigencia_hasta` que devuelva el LLM. Ver `vigencia_hasta_confiable`.
HORIZONTE_VIGENCIA_DIAS = 90

ESTADOS = {
    "CORTE TOTAL": (TipoEvento.CORTE_TOTAL, Severidad.ALTA),
    "CORTE PARCIAL": (TipoEvento.CORTE_PARCIAL, Severidad.MEDIA),
    "RESTRINGIDA": (TipoEvento.RESTRICCION_VEHICULAR, Severidad.MEDIA),
}
ESTADO_SIN_NOVEDAD = "HABILITADA"

MODELO_EXTRACCION = "claude-sonnet-4-6"
MIN_CHARS_LLM = 40

# Presupuesto de LLM por corrida, en dolares. Reemplaza al viejo tope de
# llamadas, que estaba calibrado para 4 provincias y con el pais entero cortaba
# siempre (perdiendo tramos en silencio). Ver FUENTE.md para la justificacion
# del default. Se lee de `VN_PRESUPUESTO_LLM_USD` en cada corrida.
PRESUPUESTO_LLM_USD_DEFAULT = 0.50
VAR_PRESUPUESTO = "VN_PRESUPUESTO_LLM_USD"

# Orden en que se le da el LLM a los tramos cuando el presupuesto no alcanza
# para todos: primero el estado mas grave, y a igual estado el texto de
# `observaciones` mas largo (mas texto = mas para extraer).
PRIORIDAD_ESTADO = {
    "CORTE TOTAL": 0,
    "CORTE PARCIAL": 1,
    "RESTRINGIDA": 2,
}
PRIORIDAD_ESTADO_DESCONOCIDO = 3  # vocabulario nuevo, cae en 'otro'
PRIORIDAD_HABILITADA = 4  # confirmar un evento escondido es lo menos urgente

# Palabras que pueden esconder un evento en un tramo declarado HABILITADA.
# "banquina" NO esta: casi todo Santa Fe dice "corte de pasto en banquinas".
PALABRAS_FUERTES = ("corte", "intransitable", "anegad", "restricci", "desvío", "desvio", "obra")
# Mantenimiento de rutina que contiene una palabra fuerte pero no es evento.
FRASES_EXCLUIDAS = ("corte de pasto", "corte de malezas", "corte de yuyos")

# --------------------------------------------------------------------------
# Columna "ruta" del sheet: no siempre es un numero de ruta nacional
# --------------------------------------------------------------------------
#
# La columna trae ademas accesos (A005), variantes (1V09, V143, 1S40) y
# complementarias (24CA): codigos alfanumericos que DNV numera SIN el prefijo
# "RN" (verificado contra `mojones_km`, que los guarda tal cual: A002..A015,
# 1V03..1V66, V143, 1S40, 24CA/24CB/24CJ). El codigo viejo asumia que TODA la
# columna era una ruta nacional numerada y armaba `f"RN{ruta_cruda}"` a
# ciegas: para "A005" eso da "RNA005", que `core.geo.normalizar_ruta` no
# puede descomponer (su regex exige digitos pegados al prefijo) y su
# fallback devuelve intacto -> "RNA005" nunca aparece en `red_vial`. Mismo
# defecto para "1S40" -> "RN1S40".
#
# QUE ARREGLA ESTO Y QUE NO, medido y sin exagerar: los tres eventos
# afectados hoy (RNA005, RNA012, RN1S40) siguen sin matchear DESPUES del
# arreglo, y no por el nombre — es que ninguna de sus observaciones trae
# `km_desde`. El sheet publica "extension del tramo", no progresiva
# absoluta, y esta fuente no geocodifica (ver `_geom_de` mas abajo). Sin km
# no hay refuerzo por progresiva posible aunque el nombre sea correcto, y
# ese es OTRO hueco (falta de km) que no se tapa inventandolo.
#
# Lo que si cambia: el nombre guardado deja de ser un string inexistente y
# pasa a ser el real, que en `red_vial` tiene tramos con `km_oficial = true`
# (A012: 7 tramos, km 0-70) esperando la primera vez que este mismo corte se
# reporte con progresiva. Y el defecto es ACTIVO: el scheduler sigue
# corriendo esta fuente, asi que sin el arreglo cada novedad futura sobre
# estas 22 rutas se sigue guardando con un nombre que no existe. Mismo
# criterio que `4730ee3`, que tambien entrego 0 matches inmediatos.
#
# El propio sheet ademas no es prolijo: el mismo acceso aparece con guion
# ("A-001", "A-017") o en minuscula ("1v09") en distintas filas. Por eso se
# limpia todo signo antes de reconocer el codigo.
#
# Lo que NO se toca: nombres propios ("Au. Riccheri", "Compl A", "Ex 34") no
# tienen un codigo DNV que se pueda reconstruir con certeza -> siguen el
# camino viejo (nunca matchean, y no matcheaban antes tampoco). No es
# posible saber a que ruta pertenece una "Compl A" sin mas contexto, y
# Cordoba ya dejo el precedente de no inventar esa identidad.
_RE_COD_DNV_VN = re.compile(r"^(?:[0-9]?[A-Z]\d{1,4}|\d{2}C[A-Z])$")


def _ruta_vialidad_nacional(ruta_cruda: str) -> str | None:
    """`'9'` -> `'RN9'`; `'A-005'`/`'1v09'` -> `'A005'`/`'1V09'` (codigo DNV
    tal cual, sin el prefijo `RN` que no les corresponde); texto que no se
    puede identificar como codigo DNV sigue el camino viejo (no matchea).
    """
    texto = ruta_cruda.strip().upper()
    if not texto:
        return None
    if texto.isdigit():
        return normalizar_ruta(f"RN {int(texto)}")
    limpio = re.sub(r"[^0-9A-Z]", "", texto)
    if _RE_COD_DNV_VN.fullmatch(limpio):
        return limpio
    return normalizar_ruta(f"RN{ruta_cruda}")


class ErrorVialidadNacional(RuntimeError):
    """El CSV no llego o no tiene la forma esperada."""


@dataclass
class _Pendiente:
    """Un tramo candidato a pasar por el LLM.

    `obs` es la observacion que ya generaron las reglas (tramo no HABILITADA) o
    `None` cuando el tramo dice HABILITADA y hay que confirmarlo. `tramo` viaja
    con el pendiente para que reordenar la lista no rompa el emparejamiento.
    """

    texto: str
    tramo: dict
    estado: str
    obs: Observacion | None = None

    @property
    def orden(self) -> tuple[int, int]:
        if self.obs is None:
            prioridad = PRIORIDAD_HABILITADA
        else:
            prioridad = PRIORIDAD_ESTADO.get(self.estado, PRIORIDAD_ESTADO_DESCONOCIDO)
        return (prioridad, -len(self.texto))


def _tiene_novedad(tramo: dict) -> bool:
    """El tramo declara algo distinto de HABILITADA (=> genera observacion)."""
    return sin_html(tramo.get(CLAVE_ESTADO)).upper() not in ("", ESTADO_SIN_NOVEDAD)


def presupuesto_llm_usd() -> float:
    """Presupuesto de LLM de la corrida, en dolares (env o default)."""
    crudo = (os.getenv(VAR_PRESUPUESTO) or "").strip()
    if not crudo:
        return PRESUPUESTO_LLM_USD_DEFAULT
    try:
        valor = float(crudo)
    except ValueError:
        log.warning(
            "%s=%r no es un numero, uso el default US$%.2f",
            VAR_PRESUPUESTO, crudo, PRESUPUESTO_LLM_USD_DEFAULT,
        )
        return PRESUPUESTO_LLM_USD_DEFAULT
    if valor < 0:
        log.warning("%s es negativo, lo trato como 0 (sin LLM)", VAR_PRESUPUESTO)
        return 0.0
    return valor


def _fecha_art(valor: str | None) -> datetime | None:
    """'14/8/2026 09:00' -> datetime con tz de Argentina."""
    texto = (valor or "").strip()
    if not texto:
        return None
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).replace(tzinfo=TZ_ART)
        except ValueError:
            continue
    log.warning("Vialidad Nacional trajo una fecha ilegible: %r", valor)
    return None


def vigencia_hasta_confiable(
    valor: datetime | None, publicado_en: datetime | None
) -> datetime | None:
    """Fin de vigencia del LLM, aceptado solo si es plausible contra el parte.

    Por que hace falta un filtro y no se copia lo que dijo el modelo:

    - `vigencia_hasta` no es un dato mas. Es **el** campo que decide si el
      evento sigue `activo`: `core/dedup.marcar_vencidos` aplica la regla de las
      6 h sin reporte **solo cuando es NULL**. Con un valor lejano el evento se
      queda activo hasta esa fecha aunque Vialidad no lo vuelva a mencionar
      nunca mas (el caso que encontro el QA: un evento activo 19 meses).
    - El LLM de esta fuente recibe **solo el texto del tramo**: a diferencia de
      `medios`, nadie le pasa la fecha del parte. Sin ancla, cualquier fecha
      absoluta que devuelva es una conjetura, empezando por el año.

    Se acepta la ventana [publicacion - 1 dia, publicacion + HORIZONTE]. Fuera
    de ahi se registra y se devuelve `None`, que no es perder informacion sino
    volver al comportamiento correcto: sin fin declarado, el evento vive
    mientras la fuente lo siga reportando y vence 6 h despues de que deje de
    hacerlo. El margen de un dia hacia atras tolera el parte que se publica
    horas despues del inicio.

    OJO: esto acota el daño, no arregla la causa. Cualquier fuente que informe
    un `vigencia_hasta` lejano y despues deje de reportar el hecho deja un
    evento activo hasta esa fecha; la regla de vencimiento del core no mira
    `ultima_actualizacion` cuando hay fin declarado. Ver el informe.
    """
    if valor is None:
        return None
    if valor.tzinfo is None:  # el LLM se olvido el offset: se asume ART
        valor = valor.replace(tzinfo=TZ_ART)
    ancla = publicado_en or datetime.now(TZ_ART)
    piso = ancla - timedelta(days=1)
    techo = ancla + timedelta(days=HORIZONTE_VIGENCIA_DIAS)
    if not (piso <= valor <= techo):
        log.warning(
            "vialidad_nacional: descarto vigencia_hasta %s del LLM (parte del %s, "
            "fuera de [-1 d, +%d d]); el evento vence por falta de reporte",
            valor.isoformat(), ancla.isoformat(), HORIZONTE_VIGENCIA_DIAS,
        )
        return None
    return valor


def bajar_csv() -> str:
    """GET al gviz. Reintenta una vez ante 5xx o timeout."""
    ultimo: Exception | None = None
    for intento in range(REINTENTOS + 1):
        try:
            with httpx.Client(timeout=TIMEOUT_S, follow_redirects=True) as cliente:
                respuesta = cliente.get(URL_CSV)
            if 400 <= respuesta.status_code < 500:
                raise ErrorVialidadNacional(
                    f"El gviz respondio {respuesta.status_code}: la hoja pudo dejar de ser "
                    f"publica. Detalle: {(respuesta.text or '')[:200]}"
                )
            if respuesta.status_code >= 500:
                ultimo = ErrorVialidadNacional(f"El gviz respondio {respuesta.status_code}")
                log.warning("gviz %s (intento %d)", respuesta.status_code, intento + 1)
                continue
            respuesta.encoding = respuesta.encoding or "utf-8"
            return respuesta.text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            ultimo = exc
            log.warning("gviz sin respuesta (intento %d): %s", intento + 1, exc)
    raise ErrorVialidadNacional(f"No se pudo bajar el CSV tras {REINTENTOS + 1} intentos: {ultimo}")


def filas_del_csv(contenido: str) -> list[dict]:
    """Fila 1 = claves, fila 2 = titulos legibles, datos desde la fila 3.

    Se devuelve un dict por tramo, indexado **por clave** (nunca por posicion).
    """
    filas = list(csv.reader(io.StringIO(contenido)))
    if len(filas) < 3:
        raise ErrorVialidadNacional("El CSV tiene menos de 3 filas: no hay datos")
    claves = [c.strip() for c in filas[0]]
    # Las columnas vacias del final (artefacto del gviz) no son drift: se
    # descartan antes de comparar contra `CABECERA_ESPERADA`.
    presentes = {c for c in claves if c}
    faltan = CABECERA_ESPERADA - presentes
    nuevas = presentes - CABECERA_ESPERADA
    if faltan or nuevas:
        # Antes esto solo miraba `CLAVE_PROVINCIA` (el mensaje decia "¿login?"
        # porque esa era la unica forma de drift que se habia visto: el gviz
        # devolviendo HTML de login en vez de CSV). Exigir el conjunto
        # completo detecta ADEMAS que Vialidad Nacional agregue o saque una
        # columna sin cerrar la hoja, antes de gastar un solo token de LLM.
        raise ErrorVialidadNacional(f"drift de esquema: faltan {sorted(faltan)} / nuevas {sorted(nuevas)}")
    return [dict(zip(claves, fila)) for fila in filas[2:]]


def _completar_restriccion(obs: Observacion, *textos: str | None) -> None:
    """Rellena `restriccion_*` con `core.restricciones` solo si vinieron
    vacios (ni la regla ni el LLM aportaron nada). Nunca pisa un dato que ya
    esta puesto. `textos` es `observaciones` + `estado`: la columna `estado`
    rara vez trae la cifra, pero es texto de la fuente igual que
    `observaciones` y no cuesta nada sumarlo a la busqueda.
    """
    if (
        obs.restriccion_tonelaje_max_kg is not None
        and obs.restriccion_cadenas is not None
        and obs.restriccion_clase_vehiculo is not None
    ):
        return
    extraida = restriccion_explicita(" ".join(t for t in textos if t))
    if extraida is None:
        return
    if obs.restriccion_tonelaje_max_kg is None and extraida.tonelaje_max_kg is not None:
        log.debug(
            "vialidad_nacional: restriccion_tonelaje_max_kg=%s por regex (%s)",
            extraida.tonelaje_max_kg, extraida.evidencia,
        )
        obs.restriccion_tonelaje_max_kg = extraida.tonelaje_max_kg
    if obs.restriccion_cadenas is None and extraida.cadenas_obligatorias is not None:
        log.debug("vialidad_nacional: restriccion_cadenas=True por regex (%s)", extraida.evidencia)
        obs.restriccion_cadenas = extraida.cadenas_obligatorias
    if obs.restriccion_clase_vehiculo is None and extraida.clase_vehiculo is not None:
        log.debug(
            "vialidad_nacional: restriccion_clase_vehiculo=%s por regex (%s)",
            extraida.clase_vehiculo, extraida.evidencia,
        )
        obs.restriccion_clase_vehiculo = extraida.clase_vehiculo


class FuenteVialidadNacional(FuenteBase):
    """Un `DocumentoCrudo` (el CSV entero del pais) por corrida."""

    clave = "vialidad_nacional"

    # Un solo GET al CSV trae la Sheet ENTERA y `extraer` recorre todas las
    # filas: un tramo que vuelve a "sin novedad" desaparece del snapshot y eso
    # es el fin del hecho. El `id_externo` es `provincia|ruta|tramo`, estable
    # entre corridas.
    #
    # El riesgo propio de esta fuente lo cubre la guarda 4 del runner: parte de
    # sus observaciones las produce el LLM, y un JSON invalido deja
    # `extraction_failures` sin degradar la corrida a `parcial`. Sin esa guarda,
    # un mal dia del modelo cerraria tramos que la Sheet sigue publicando y la
    # corrida siguiente los recrearia — flapping puro.
    es_snapshot = True

    def __init__(self, dry_run: bool = False):
        # El runner reescribe `llm.dry_run` con el flag real de la corrida y
        # lee `llm.costo_acumulado_usd` para `ingestion_runs.costo_llm_usd`.
        self.llm = ClienteLLM(dry_run=dry_run)
        self._aviso_sin_api_key = False
        self._resumenes: list[str] = []

    # ---------------------------------------------------------------- descarga

    def descargar(self, corredor: str | None = None) -> Iterable[DocumentoCrudo]:
        contenido = bajar_csv()
        try:
            tramos = filas_del_csv(contenido)
            con_novedad = sum(1 for t in tramos if _tiene_novedad(t))
            provincias = len({(t.get(CLAVE_PROVINCIA) or "").strip() for t in tramos})
        except ErrorVialidadNacional:
            # El crudo se guarda igual: el runner necesita el documento para
            # poder reprocesarlo despues de arreglar el parser.
            tramos, con_novedad, provincias = [], 0, 0
        log.info(
            "vialidad_nacional: %d tramos en el sheet (%d provincias), %d con novedad",
            len(tramos), provincias, con_novedad,
        )
        yield DocumentoCrudo(
            url=URL_CSV,
            contenido_texto=contenido,
            content_type="text/csv",
            id_externo=f"{ID_SPREADSHEET}/{HOJA}",
            metadatos={
                "cantidad_tramos": len(tramos),
                "cantidad_provincias": provincias,
                "tramos_con_novedad": con_novedad,
            },
        )

    # -------------------------------------------------------------- extraccion

    def extraer(self, doc: DocumentoCrudo) -> list[Observacion]:
        if not doc.contenido_texto:
            return []

        observaciones: list[Observacion] = []
        pendientes: list[_Pendiente] = []
        tramos = filas_del_csv(doc.contenido_texto)

        for tramo in tramos:
            provincia = (tramo.get(CLAVE_PROVINCIA) or "").strip()
            estado = sin_html(tramo.get(CLAVE_ESTADO)).upper()
            texto_obs = " ".join((tramo.get(CLAVE_OBSERVACIONES) or "").split())

            if estado in ("", ESTADO_SIN_NOVEDAD):
                if estado == ESTADO_SIN_NOVEDAD and self._tiene_palabra_fuerte(texto_obs):
                    # Solo se convierte en observacion si el LLM lo confirma.
                    pendientes.append(_Pendiente(texto=texto_obs, tramo=tramo, estado=estado))
                continue

            obs = self._observacion_de_regla(tramo, provincia, estado, texto_obs)
            observaciones.append(obs)
            if len(texto_obs) > MIN_CHARS_LLM:
                pendientes.append(
                    _Pendiente(texto=texto_obs, tramo=tramo, estado=estado, obs=obs)
                )

        detalle_llm = self._aplicar_llm(observaciones, pendientes)
        con_novedad = sum(1 for t in tramos if _tiene_novedad(t))
        log.info(
            "vialidad_nacional: %d tramos, %d con novedad, %d observaciones. %s",
            len(tramos), con_novedad, len(observaciones), detalle_llm,
        )
        self._resumenes.append(
            f"{len(tramos)} tramos, {con_novedad} con novedad, "
            f"{len(observaciones)} observaciones. {detalle_llm}"
        )
        return observaciones

    def nota(self) -> str | None:
        """Resumen que el runner guarda en `ingestion_runs.nota`."""
        return " | ".join(self._resumenes) if self._resumenes else None

    @staticmethod
    def _tiene_palabra_fuerte(texto: str) -> bool:
        bajo = texto.lower()
        if not bajo or len(bajo) <= MIN_CHARS_LLM:
            return False
        if any(frase in bajo for frase in FRASES_EXCLUIDAS):
            bajo = bajo
            for frase in FRASES_EXCLUIDAS:
                bajo = bajo.replace(frase, " ")
        return any(palabra in bajo for palabra in PALABRAS_FUERTES)

    def _observacion_de_regla(
        self, tramo: dict, provincia: str, estado: str, texto_obs: str
    ) -> Observacion:
        tipo, severidad = ESTADOS.get(estado, (None, None))
        if tipo is None:
            log.warning(
                "vialidad_nacional: estado desconocido %r (%s / %s), lo mando a 'otro'",
                estado, provincia, tramo.get(CLAVE_TRAMO),
            )
            tipo, severidad = TipoEvento.OTRO, Severidad.BAJA

        ruta_cruda = (tramo.get(CLAVE_RUTA) or "").strip()
        ruta = _ruta_vialidad_nacional(ruta_cruda) if ruta_cruda else None
        nombre_tramo = (tramo.get(CLAVE_TRAMO) or "").strip() or None
        km_desde, km_hasta = kms_en_texto(texto_obs)

        descripcion = f"{nombre_tramo or '(sin tramo)'} — {estado}"
        if texto_obs:
            descripcion = f"{descripcion}: {texto_obs}"

        obs = Observacion(
            tipo=tipo,
            descripcion_original=descripcion,
            ruta=ruta,
            jurisdiccion="nacional",
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido_en_texto(texto_obs),
            localidad=nombre_tramo,
            provincia=provincia,
            causa=None,
            # La columna "actualizado" del sheet es cuando Vialidad Nacional
            # publico/reviso el parte, no cuando empezo el corte: eje
            # `publicado_en`. `ocurrido_desde` queda en None (no se infiere).
            # `vigencia_desde` deprecado, ver migracion 022.
            vigencia_desde=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            vigencia_hasta=None,
            publicado_en=_fecha_art(tramo.get(CLAVE_ACTUALIZADO)),
            naturaleza_ventana=NaturalezaVentana.DESCONOCIDA,
            severidad=severidad,
            extraido_por=ExtraidoPor.REGLA,
            confianza_extraccion=0.9,
            id_externo=f"{provincia}|{ruta or ruta_cruda}|{nombre_tramo or ''}",
            # El sheet no trae coordenadas y no se geocodifica.
            lat=None,
            lon=None,
        )
        # Estructurado (migracion 069) desde `observaciones` + `estado`, solo
        # si la regla no dejo nada puesto (ver `_completar_restriccion`).
        _completar_restriccion(obs, texto_obs, estado)
        return obs

    # -------------------------------------------------------------------- LLM

    def _llm_disponible(self) -> bool:
        if llm_disponible():
            return True
        if not self._aviso_sin_api_key:
            self._aviso_sin_api_key = True
            log.warning(
                "vialidad_nacional: LLM no disponible (%s), salteo el paso LLM. "
                "Quedan solo las observaciones de reglas; los tramos HABILITADA con "
                "palabras clave se ignoran (no se inventan eventos).",
                motivo_llm_no_disponible(),
            )
        return False

    def _aplicar_llm(
        self, observaciones: list[Observacion], pendientes: list[_Pendiente]
    ) -> str:
        """Enriquece/confirma con Sonnet hasta agotar el presupuesto.

        Devuelve una linea de resumen para el log y para `ingestion_runs.nota`.
        Al agotarse el presupuesto **no se corta la extraccion**: los tramos que
        quedan siguen con lo que dieron las reglas y se cuentan aparte.

        Dos niveles de caché por texto (migración 100, `core/cache_llm.py`):
        el `dict` en memoria de más abajo (primer nivel, muere con la corrida,
        ya existía) y `cache_extraccion_llm` en Postgres (segundo nivel,
        sobrevive entre corridas — es el que ahorra el ~95% del gasto real:
        `vialidad_nacional` manda las MISMAS ~33 llamadas con el MISMO texto
        corrida tras corrida). El caché de disco se consulta ANTES de mirar el
        presupuesto: un hit no cuesta nada, así que no tiene que competir con
        el presupuesto de la corrida ni con el tope mensual (eso lo aplica
        `core/llm.py` sólo en un MISS real).
        """
        if not pendientes:
            return "Sin candidatos para el LLM."
        if not self._llm_disponible():
            sin_enriquecer = sum(1 for p in pendientes if p.obs is not None)
            sin_confirmar = len(pendientes) - sin_enriquecer
            return (
                f"LLM salteado ({motivo_llm_no_disponible()}): {sin_enriquecer} tramos sin enriquecer "
                f"y {sin_confirmar} HABILITADA sin confirmar."
            )

        presupuesto = presupuesto_llm_usd()
        prompt = cargar_prompt("extraer_evento")
        cache: dict[str, Observacion | None] = {}
        llamadas = 0
        ahorradas = 0
        agotado = False
        sin_enriquecer = 0
        sin_confirmar = 0

        with conexion() as con, con.cursor() as cur:
            for pendiente in sorted(pendientes, key=lambda p: p.orden):
                if pendiente.texto not in cache:
                    hubo_hit, extraida_cacheada = self._buscar_en_cache(cur, prompt, pendiente.texto)
                    if hubo_hit:
                        ahorradas += 1
                        cache[pendiente.texto] = extraida_cacheada
                    else:
                        if self.llm.costo_acumulado_usd >= presupuesto:
                            if not agotado:
                                agotado = True
                                log.warning(
                                    "vialidad_nacional: presupuesto LLM agotado (US$%.4f de "
                                    "US$%.4f, %d llamadas). Sigo el resto solo con reglas.",
                                    self.llm.costo_acumulado_usd, presupuesto, llamadas,
                                )
                            if pendiente.obs is not None:
                                sin_enriquecer += 1
                            else:
                                sin_confirmar += 1
                            continue
                        llamadas += 1
                        cache[pendiente.texto] = self._extraer_con_llm(prompt, pendiente, cur=cur)
                extraida = cache[pendiente.texto]

                if pendiente.obs is not None:
                    self._completar(pendiente.obs, extraida)
                else:
                    nueva = self._observacion_confirmada(pendiente.tramo, pendiente.texto, extraida)
                    if nueva is not None:
                        observaciones.append(nueva)

        resumen = (
            f"LLM: {llamadas} llamadas sobre {len(pendientes)} candidatos "
            f"({ahorradas} ahorradas por caché en disco), "
            f"US${self.llm.costo_acumulado_usd:.4f} de US${presupuesto:.2f}."
        )
        if agotado:
            resumen += (
                f" PRESUPUESTO AGOTADO: {sin_enriquecer} tramos quedaron sin enriquecer "
                f"(siguen con reglas) y {sin_confirmar} HABILITADA sin confirmar."
            )
        return resumen

    def _buscar_en_cache(
        self, cur, prompt: str, texto: str
    ) -> tuple[bool, Observacion | None]:
        """Segundo nivel (disco). `(True, None)` es un HIT válido: el LLM ya
        dijo "nada que extraer" para este texto (ver `core/cache_llm.py`)."""
        hubo_hit, crudo = cache_llm.buscar(cur, self.clave, MODELO_EXTRACCION, prompt, texto)
        if not hubo_hit:
            return False, None
        if crudo is None:
            return True, None
        resultado = ResultadoExtraccion.model_validate(crudo)
        return True, (resultado.observaciones[0] if resultado.observaciones else None)

    def _guardar_en_cache(
        self, cur, prompt: str, texto: str, resultado: ResultadoExtraccion
    ) -> None:
        valor = resultado.model_dump(mode="json") if resultado.observaciones else None
        if cur is not None:
            cache_llm.guardar(cur, self.clave, MODELO_EXTRACCION, prompt, texto, valor)
            return
        # Sin cursor ambiente (p. ej. llamado directo, fuera de `_aplicar_llm`):
        # abre su propia conexión, mismo patrón que `_anotar_fallo`.
        with conexion() as con, con.cursor() as cur_nuevo:
            cache_llm.guardar(cur_nuevo, self.clave, MODELO_EXTRACCION, prompt, texto, valor)

    def _extraer_con_llm(
        self, prompt: str, pendiente: _Pendiente, cur=None
    ) -> Observacion | None:
        texto = pendiente.texto
        try:
            resultado, _, _ = self.llm.llamar_json(
                MODELO_EXTRACCION, prompt, texto, ResultadoExtraccion
            )
        except ExtraccionFallida as exc:
            log.warning("vialidad_nacional: el LLM no devolvio JSON valido: %s", exc.error)
            self._anotar_fallo(pendiente, MODELO_EXTRACCION, "extraer", exc.texto_crudo, exc.error)
            return None
        except LimiteSuscripcion:
            # Tope de uso de la suscripción: no es un fallo de ESTE documento.
            # Sube al runner (DLQ + corrida `parcial`, RATE_LIMIT) y la próxima
            # corrida del scheduler lo reintenta. Ver `core/llm_suscripcion.py`.
            raise
        except Exception as exc:  # red, cuota, key invalida: no tira la corrida
            log.warning("vialidad_nacional: fallo la llamada al LLM (%s), sigo con reglas", exc)
            return None
        if resultado is None:  # dry-run: Sonnet no se llama nunca (ver ClienteLLM)
            return None
        # En `--dry-run` se lee del caché (arriba) pero no se escribe: es la
        # misma invariante de siempre, "dry-run no persiste". Acá nunca se
        # llega con `dry_run=True` de todos modos (Sonnet no se llama), pero
        # la guarda queda explícita por si algún día deja de ser cierto.
        if not self.llm.dry_run:
            self._guardar_en_cache(cur, prompt, texto, resultado)
        return resultado.observaciones[0] if resultado.observaciones else None

    def _anotar_fallo(
        self, pendiente: _Pendiente, modelo: str, paso: str, texto_crudo: str, error: str
    ) -> None:
        """Deja el JSON invalido en `extraction_failures` (regla de CLAUDE.md).

        Sin esto la llamada a Sonnet se pagaba, el tramo se quedaba con lo que
        dieron las reglas y la corrida cerraba en `ok` sin dejar rastro: la
        unica huella era un `log.warning`. Mismo patron que
        `sources/medios/fuente.py`.

        `raw_document_id` va en null porque `extraer(doc)` no recibe el id del
        crudo. La referencia del tramo (provincia | ruta | tramo) queda en el
        mensaje de error.

        OJO, el motivo cambio: hasta la migracion 079 el crudo no existia todavia
        acá; desde entonces si, asi que la columna se podria llenar pasandole el
        id a `extraer`. Pendiente, no imposibilidad.

        Nunca tira la corrida: si no se puede anotar, se loguea y se sigue.
        """
        if self.llm.dry_run:
            return
        tramo = pendiente.tramo or {}
        referencia = " | ".join(
            (tramo.get(clave) or "").strip()
            for clave in (CLAVE_PROVINCIA, CLAVE_RUTA, CLAVE_TRAMO)
        )
        try:
            with conexion() as con, con.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO extraction_failures
                        (raw_document_id, source_id, modelo, paso, texto_crudo, error)
                    SELECT NULL, id, %s, %s, %s, %s FROM sources WHERE clave = %s
                    """,
                    (modelo, paso, texto_crudo, f"tramo {referencia}: {error}", self.clave),
                )
        except Exception:
            log.exception("vialidad_nacional: no se pudo anotar el fallo de extraccion")

    @staticmethod
    def _completar(obs: Observacion, extraida: Observacion | None) -> None:
        """El LLM solo rellena lo que la regla dejo en None. Nunca pisa.

        `vigencia_hasta` pasa ademas por `vigencia_hasta_confiable`: es el unico
        campo de esta lista que decide si el evento sigue `activo` (ver
        `core/dedup.marcar_vencidos`), asi que una fecha mal leida no queda como
        un dato flojo sino como un evento que no vence nunca.
        """
        if extraida is None:
            return
        aporto = False
        fin_llm = vigencia_hasta_confiable(extraida.vigencia_hasta, obs.publicado_en)
        aportes = {
            "causa": extraida.causa,
            "km_desde": extraida.km_desde,
            "km_hasta": extraida.km_hasta,
            "vigencia_hasta": fin_llm,
        }
        for campo, valor in aportes.items():
            if getattr(obs, campo) is None and valor is not None:
                setattr(obs, campo, valor)
                aporto = True
        if obs.sentido in (None, Sentido.DESCONOCIDO) and extraida.sentido not in (
            None, Sentido.DESCONOCIDO
        ):
            obs.sentido = extraida.sentido
            aporto = True
        if obs.km_desde is not None and obs.km_hasta is not None and obs.km_hasta < obs.km_desde:
            obs.km_desde, obs.km_hasta = obs.km_hasta, obs.km_desde
        if aporto:
            obs.extraido_por = ExtraidoPor.LLM
            obs.modelo_llm = MODELO_EXTRACCION

    @staticmethod
    def _observacion_confirmada(
        tramo: dict, texto: str, extraida: Observacion | None
    ) -> Observacion | None:
        """Tramo HABILITADA que el LLM confirma como evento (obra u otro)."""
        if extraida is None:
            return None
        provincia = (tramo.get(CLAVE_PROVINCIA) or "").strip() or None
        ruta_cruda = (tramo.get(CLAVE_RUTA) or "").strip()
        ruta = _ruta_vialidad_nacional(ruta_cruda) if ruta_cruda else None
        nombre_tramo = (tramo.get(CLAVE_TRAMO) or "").strip() or None
        tipo = TipoEvento.OBRA if extraida.tipo == TipoEvento.OBRA else TipoEvento.OTRO
        km_desde, km_hasta = kms_en_texto(texto)
        if km_desde is None:
            km_desde, km_hasta = extraida.km_desde, extraida.km_hasta
        sentido = sentido_en_texto(texto)
        if sentido == Sentido.DESCONOCIDO and extraida.sentido:
            sentido = extraida.sentido
        publicado = _fecha_art(tramo.get(CLAVE_ACTUALIZADO))
        # El prompt ya devuelve los ejes separados: manda `ocurrido_*` y
        # `vigencia_*` queda solo como espejo deprecado. Se lee primero el eje
        # bueno y se cae al espejo si el modelo todavia contesta a la vieja.
        inicio = extraida.ocurrido_desde or extraida.vigencia_desde
        # Mismo filtro que en `_completar`: el fin de la ventana es el campo que
        # decide si el evento vence, no se copia crudo del LLM.
        fin = vigencia_hasta_confiable(
            extraida.ocurrido_hasta or extraida.vigencia_hasta, publicado
        )

        obs = Observacion(
            tipo=tipo,
            descripcion_original=f"{nombre_tramo or '(sin tramo)'} — HABILITADA: {texto}",
            ruta=ruta,
            jurisdiccion="nacional",
            km_desde=km_desde,
            km_hasta=km_hasta,
            sentido=sentido,
            localidad=nombre_tramo,
            provincia=provincia,
            causa=extraida.causa,
            # Igual que la rama por reglas: "actualizado" es publicacion, y esa
            # la sabe la fuente mejor que el LLM (por eso `publicado_en` NO se
            # toma de `extraida`). Lo unico que habla del fenomeno es lo que el
            # LLM haya sacado del texto del parte (una obra con ventana
            # anunciada).
            vigencia_desde=publicado,
            vigencia_hasta=fin,
            publicado_en=publicado,
            ocurrido_desde=inicio,
            ocurrido_hasta=fin,
            # Manda lo que clasifico el modelo; la heuristica de "hay ventana =>
            # anunciada" queda solo de respaldo para cuando contesta
            # `desconocida` pero igual trajo fechas.
            naturaleza_ventana=(
                extraida.naturaleza_ventana
                if extraida.naturaleza_ventana != NaturalezaVentana.DESCONOCIDA
                else (
                    NaturalezaVentana.ANUNCIADA
                    if (inicio or fin)
                    else NaturalezaVentana.DESCONOCIDA
                )
            ),
            severidad=extraida.severidad or Severidad.BAJA,
            extraido_por=ExtraidoPor.LLM,
            modelo_llm=MODELO_EXTRACCION,
            confianza_extraccion=0.7,
            id_externo=f"{provincia}|{ruta or ruta_cruda}|{nombre_tramo or ''}",
        )
        # Estructurado (migracion 069), solo si ni la regla ni el LLM dejaron
        # algo puesto (ver `_completar_restriccion`).
        _completar_restriccion(obs, texto, tramo.get(CLAVE_ESTADO))
        return obs
