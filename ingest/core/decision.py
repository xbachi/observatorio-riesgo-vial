"""La última milla: convertir "esto hay sobre tu itinerario" en UNA decisión.

QUÉ PROBLEMA RESUELVE (y por qué es lógica pura)
=================================================
`core/consulta_ruta.py` (otro módulo, en construcción en paralelo) junta lo que
el resto del sistema sabe sobre un itinerario concreto en una ventana de tiempo:
qué amenazas del motor de probabilidad cruzan sus tramos, qué eventos las
sostienen, qué se abstuvo de decir algo y con qué cobertura se miró todo eso.
Este módulo NO agrega ningún dato nuevo ni toca la base: sólo traduce ese
paquete a una respuesta que una persona pueda leer sin tener que entender
`estado_amenaza`, `forzada_por_cierre` ni `amenaza_evidencia`.

Es lógica PURA (funciones sobre dicts) por la misma razón que separa
`core/backtest.py` del resto: una decisión que se apoya en la base viva no se
puede testear de forma determinística, y ésta es la pieza donde un error tiene
consecuencia en el mundo real (un camión sale o no sale).

EL CONTRATO DE ENTRADA (documentado acá porque `consulta_ruta.py` todavía no
existe; ver la nota de `decidir` más abajo)
=================================================
`decidir()` recibe el dict que devuelve `consulta_ruta.consultar(...)`, con
esta forma (todas las claves de nivel superior son obligatorias; todo lo
anidado admite ausencia salvo donde se aclara):

    {
        "itinerario_id": "camion-4821",
        "generado_en": datetime(2026, 8, 17, 9, 0, tzinfo=UTC),
        # Ventana que el consumidor pidió cubrir (ETA de salida a ETA de
        # llegada, con margen). `decidir` la usa para no prometer vigencia más
        # allá de lo que el propio itinerario declara relevante.
        "ventana_desde": datetime(2026, 8, 17, 10, 0, tzinfo=UTC),
        "ventana_hasta": datetime(2026, 8, 17, 18, 0, tzinfo=UTC),

        # Amenazas de `core/probabilidad.py` (tabla `amenazas`) que cruzan
        # ALGÚN tramo del itinerario en la ventana pedida. Se asume que
        # `consulta_ruta.py` ya hizo el filtro espacial y temporal: este
        # módulo no vuelve a comparar contra la ruta.
        "amenazas": [
            {
                "amenaza_id": 55231,
                "tramo_id": 4821,
                "ruta": "RN9",
                "km_desde": 120.0,
                "km_hasta": 130.0,
                "ventana_horas": 24,
                "desde": datetime(2026, 8, 17, 6, 0, tzinfo=UTC),
                "hasta": datetime(2026, 8, 17, 30, 0, tzinfo=UTC),
                "estado": "CRITICAL",       # INFO | WATCH | WARNING | CRITICAL
                "probabilidad": 0.92,
                "riesgo": None,              # float | None (None = sin TMDA)
                "forzada_por_cierre": True,
                "cobertura_degradada": False,
                # Espejo de `amenaza_evidencia` (migración 030), tal cual lo
                # lee `core/alertas._leer_evidencia`. `senal == "cierre_confirmado"`
                # es la que permite citar el EVENTO concreto que forzó el
                # CRITICAL, en vez de afirmarlo sin trazabilidad.
                "evidencia": [
                    {"senal": "cierre_confirmado", "fenomeno": None,
                     "rol": "reporte", "event_id": 439,
                     "observation_id": None, "aporte": 1.0, "detalle": {}},
                ],
            },
        ],

        # Los hechos consolidados (tabla `events`) que sostienen esa evidencia,
        # para poder mostrar el texto original si el consumidor lo pide. Este
        # módulo sólo los usa para resolver el `event_id` de una razón contra
        # su ruta/localidad si `consulta_ruta.py` no lo trae ya en la amenaza.
        "eventos": [
            {"event_id": 439, "tipo": "corte_total", "estado": "activo",
             "ruta": "RN9", "km_desde": 121.0, "km_hasta": 123.0,
             "localidad": None, "confianza": 0.85,
             "ocurrido_desde": datetime(2026, 8, 17, 5, 0, tzinfo=UTC),
             "ocurrido_hasta": None,
             "ultima_actualizacion": datetime(2026, 8, 17, 8, 30, tzinfo=UTC),
             "fuentes": ["dnv_obras"]},
        ],

        # Abstenciones DECLARADAS que ya existen en el resto del sistema y que
        # `consulta_ruta.py` recolecta para el recorte espacial/temporal de
        # este itinerario. Vocabulario cerrado: ver `TIPOS_ABSTENCION`.
        "abstenciones": [
            {"tipo": "sin_continuidad_vial", "event_id": 63980,
             "tramo_id": None,
             "detalle": "paso fronterizo fluvial, sin ruta que cruce"},
        ],

        # Cobertura del itinerario completo, no sólo de los tramos con
        # amenaza. Es la pieza que hace honesto el caso "no encontramos nada":
        # sin esto, un tramo sin fuente que lo mire y un tramo mirado y
        # tranquilo se ven idénticos.
        "procedencia": {
            "tramos_itinerario": 14,
            "tramos_sin_ninguna_fuente": 7,
            "fuentes_ciegas": ["tomtom"],
            "cobertura_degradada": True,
            "backtest_calibrado": False,
        },
    }

`decidir()` es defensivo con las claves faltantes (usa `.get` con default en
todos lados) porque el contrato de arriba lo fija ESTE módulo mientras el otro
agente construye `consulta_ruta.py` en paralelo; si el pegado final difiere en
algún nombre, el ajuste tiene que poder hacerse en un solo lugar sin que el
resto del módulo explote por un `KeyError`.

EL VOCABULARIO, TRADUCIDO DE LA APP PARALELA
=================================================
`/Users/sebpelella/Desktop/LOGISTICA-APP` (`app/api/schemas.py` y
`app/api/routes.py:2452-2465`) ya resolvió esto para un dominio parecido
(eventos consolidados vs. un plan de viaje) y vale la pena no reinventarlo.
Sus tres enums, traducidos, con el mismo rol:

  * `AlertRecommendation` -> `RECOMENDACIONES` (por AMENAZA puntual):
        DO_NOT_DISPATCH_UNTIL_VALIDATED -> no_despachar_hasta_validar
        REVIEW_BEFORE_DISPATCH          -> revisar_antes_de_despachar
        VERIFY_WITH_OPERATOR            -> verificar_con_operador
  * `AlertEvaluationStatus` -> `ESTADOS_EVALUACION` (agregado del itinerario):
        BLOCKED               -> bloqueado
        REVIEW                -> revisar
        MATCHING_LIMITED      -> matcheo_limitado
        NO_CONSOLIDATED_ALERTS-> sin_amenazas_consolidadas
  * `SuggestedOperatorAction` no se traduce aparte: en la app paralela es una
    proyección de `AlertRecommendation` a la acción concreta del operador, y
    acá esa distinción ya la hace el par (`tipo`, `origen`) de cada `Razon`
    (ver más abajo). Agregar un tercer enum redundante sería vocabulario sin
    información nueva.

LA REGLA DE AGREGACIÓN (lo que vale la pena de la app paralela) SE MANTIENE:
    alguna razón bloqueante         -> bloqueado
    hay razones (sin bloqueante)    -> revisar
    sin razones, pero con hechos
      que no se pudieron ubicar     -> matcheo_limitado
    nada de lo anterior             -> sin_amenazas_consolidadas

"HECHOS QUE NO SE PUDIERON UBICAR" tiene un matiz propio de este proyecto: acá
ya existen DOS abstenciones declaradas de naturaleza distinta (ver CLAUDE.md,
migración 077 y `core/probabilidad.eventos_sin_ubicacion_utilizable`):
`sin_continuidad_vial` / `sin_ubicacion` son problemas de LUGAR (el hecho no se
pudo poner en el mapa) y sí activan `matcheo_limitado`; `sin_umbral` /
`sin_fenomeno` son problemas de CLASIFICACIÓN (el hecho SÍ está en el mapa,
pero el motor no pudo puntuarlo contra un umbral o un fenómeno) y por eso NO
activan `matcheo_limitado` — igual viajan siempre como limitación, nunca se
pierden.

POR QUÉ NO HAY UN "SALIR" (decisión tomada, no supuesta)
=================================================
La app paralela tampoco tiene un estado que autorice el despacho: sus cuatro
valores son no-despachar / revisar / matcheo-limitado / sin-alertas, y hasta el
último de ésos se documenta explícitamente como "esto no autoriza el
despacho". No es descuido: es que ninguno de los dos sistemas tiene, HOY, con
qué sostener una afirmación positiva. Acá el caso es más fuerte todavía,
medido y no supuesto (ver CLAUDE.md):

  * las 295 CRITICAL de hoy son 100 % `forzada_por_cierre` — republicación de
    una autoridad, no una predicción; el máximo que el motor alcanza por
    cálculo propio es 0,681 contra un umbral de 0,85, así que ni siquiera la
    escalada más alta del modelo está probada todavía;
  * el 82,7 % de la red no tiene ninguna fuente que la mire: la ausencia de
    amenaza en un tramo no distingue "está tranquilo" de "nadie lo vio", y un
    "salir" necesitaría poder distinguir eso;
  * el backtest no puede validar nada (1,6 días de historia contra 42 que pide
    el umbral, `sin_impacto = 1` de 29.735 impactos, los 465 pares del Brier
    son circulares): no hay tasa de acierto que respalde una luz verde;
  * `riesgo` es NULL en el 82 % de las amenazas, así que ni siquiera hay con
    qué medir cuánto tráfico expone un "todo tranquilo".

Un "salir" sería, con estos números, la afirmación MÁS fuerte que el sistema
puede hacer, sostenida con la evidencia MÁS débil que tiene. Por eso
`ESTADOS_EVALUACION` no lo incluye: el caso más favorable que este módulo
puede emitir es `sin_amenazas_consolidadas`, y su propio texto (`GLOSA_ESTADO`)
y la `leyenda` que viaja en TODA `Decision` dicen, sin excepción, que eso no
autoriza a salir. Si algún día el backtest calibra el modelo y la cobertura
deja de tener el agujero del 82,7 %, agregar un estado afirmativo es un cambio
de una línea en `ESTADOS_EVALUACION` y en la regla de `decidir` — pero eso es
una decisión de PRODUCTO tomada con datos que hoy no existen, no un default de
este módulo.

Por la misma razón NO se modela "desvío" como recomendación: decidir que un
desvío sirve exige saber que una ruta ALTERNATIVA es más segura, y esa
comparación necesita el grafo de rutas (`core/itinerarios.py`, de otro agente,
fuera del alcance de este módulo) evaluando OTRO itinerario. Lo que este
módulo sí puede decir con la evidencia que tiene es "este itinerario, tal como
está planteado, no autoriza a salir" (`bloqueado`) — que es una afirmación
sobre ESTE itinerario, no una recomendación de tomar otro.

RAZONES TRAZABLES, NO PROSA
=================================================
Cada `Razon` es el mismo patrón que `MOTIVOS`/`GLOSA_MOTIVO` de
`core/backtest.py`: el campo que el consumidor puede usar para ramificar
(`tipo`, `origen`) es un enum cerrado, y el texto para humanos
(`GLOSA_RECOMENDACION`/`GLOSA_ORIGEN`) es un diccionario aparte que se arma a
partir de esos enums, nunca al revés. Lo que hace trazable a una razón no es
el texto: son `amenaza_id`, `tramo_id`, `event_id`, `ruta` y el rango de km,
que apuntan al registro concreto que la sostiene.

LAS LIMITACIONES VIAJAN EN EL TIPO, NO EN UNA NOTA AL PIE
=================================================
Misma lección que `core/backtest.py` (`calculable=False` con `motivos`) y
`core/alertas.py` (`LEYENDA` en cada cuerpo emitido, nunca sólo en el README):
un número o un "sin novedad" sin su advertencia al lado se copia a una
planilla sin la advertencia. Por eso `Decision.limitaciones` es una lista
SIEMPRE presente (puede estar vacía, pero el campo existe) y por eso el caso
adversarial de este módulo es explícito: un itinerario "limpio" con cobertura
completa y uno "limpio" porque el 100 % de sus tramos está ciego NO pueden
producir la misma `Decision` — el `estado` puede coincidir
(`sin_amenazas_consolidadas`, porque ninguno de los dos tiene con qué
bloquear o revisar), pero `limitaciones` los distingue: el segundo lleva
`tipo="sin_cobertura"`, el primero no lleva nada. Ver `test_decision.py` para
el caso construido.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# VOCABULARIO CERRADO
# ---------------------------------------------------------------------------
# Enums y no frases: el consumidor tiene que poder ramificar sobre `estado` y
# `tipo` sin parsear castellano. Las glosas van aparte (más abajo) y son las
# que pueden cambiar de redacción sin que el código que decide se entere.

#: Estado agregado del itinerario completo. Traducción de `AlertEvaluationStatus`
#: (`app/api/schemas.py` de la app paralela), con la regla de agregación
#: documentada en el docstring del módulo.
ESTADOS_EVALUACION = (
    "bloqueado",
    "revisar",
    "matcheo_limitado",
    "sin_amenazas_consolidadas",
)

#: Recomendación por AMENAZA puntual. Traducción de `AlertRecommendation`.
RECOMENDACIONES = (
    "no_despachar_hasta_validar",
    "revisar_antes_de_despachar",
    "verificar_con_operador",
)

#: De dónde sale una razón: una autoridad con potestad sobre la calzada
#: (`forzada_por_cierre`), o una inferencia propia del motor. La misma
#: distinción que ya hace `core/alertas.cuerpo_de_alerta` con
#: `cierre_confirmado_por_autoridad`, acá elevada a un campo de primera clase
#: de la razón porque es EXACTAMENTE lo que un caso golden de este módulo
#: exige poder distinguir.
ORIGENES_RAZON = ("autoridad", "modelo")

#: Abstenciones declaradas que ya existen en el resto del sistema (ver
#: CLAUDE.md: migración 077, `core/probabilidad.eventos_sin_ubicacion_utilizable`,
#: `sin_umbral`, `sin_fenomeno`) MÁS las que emite `core/consulta_ruta.py`.
#:
#: Las dos listas se escribieron por separado y **casi no se cruzaban**: este
#: módulo conocía cuatro tipos, `consulta_ruta` emitía otros seis, y el único en
#: común era `sin_continuidad_vial`. Corriendo la cadena de punta a punta sobre el
#: corredor c1, las 13 abstenciones `tramo_nunca_observado` —el 28,9 % del
#: corredor— se descartaban con un warning y **no llegaban a la decisión**. O sea
#: que el módulo cuyo trabajo es no esconder nada escondía justo eso.
TIPOS_ABSTENCION = (
    # --- problemas de LUGAR: el hecho existe y no se pudo poner en un tramo ---
    "sin_continuidad_vial",
    "sin_ubicacion",
    # --- problemas de CLASIFICACIÓN sobre un hecho que sí tiene lugar ---
    "sin_umbral",
    "sin_fenomeno",
    # --- lo que emite `consulta_ruta`: el tramo del itinerario que no se pudo
    #     responder, y por qué. Ninguno es una falla del hecho: son huecos de
    #     COBERTURA o de resolución de la pregunta.
    "tramo_nunca_observado",
    "tramo_sin_amenaza_calculada",
    "ventana_no_cubre_el_intervalo",
    "riesgo_no_calculable",
    "evidencia_no_sabible_en_instante",
    "evidencia_sin_revision",
    "resolucion_temporal",
)

#: Tipo de escape para una abstención que este módulo no conoce. Existe porque el
#: default correcto NO es descartarla: ver `_limitaciones_de_abstenciones`.
TIPO_ABSTENCION_DESCONOCIDA = "abstencion_no_clasificada"

# Las dos abstenciones que significan "no se pudo ubicar el hecho" (problema de
# LUGAR). Las otras dos son problemas de CLASIFICACIÓN sobre un hecho que sí
# tiene lugar: no activan `matcheo_limitado`, pero igual se listan como
# limitación (ver el docstring del módulo).
_ABSTENCIONES_DE_UBICACION = frozenset({"sin_continuidad_vial", "sin_ubicacion"})

#: Vocabulario cerrado de `Limitacion.tipo`. Incluye los cuatro tipos de
#: abstención (pasan derecho) más las limitaciones que arma este módulo a
#: partir de `procedencia` y de las propias razones.
TIPOS_LIMITACION = TIPOS_ABSTENCION + (
    "sin_cobertura",
    "cobertura_incompleta",
    "fuente_ciega",
    "cobertura_degradada",
    "sin_calibracion",
    "riesgo_no_medido",
    # El escape. Está en el vocabulario a propósito: un consumidor que ramifica
    # sobre `TIPOS_LIMITACION` tiene que poder recibirlo y saber que significa
    # "hay algo que no sabemos y esta capa no lo pudo nombrar".
    TIPO_ABSTENCION_DESCONOCIDA,
)

# La señal que marca, dentro de `amenaza.evidencia`, cuál es la que reporta un
# cierre confirmado por autoridad. Nombre fijo en todo el proyecto (migración
# 030, `core/probabilidad.py`, `core/alertas.py`): no se inventa acá.
_SENAL_CIERRE_CONFIRMADO = "cierre_confirmado"

# Estado de amenaza -> recomendación. INFO no genera razón: es la tasa base
# que el motor le pone a cualquier tramo (mismo criterio que
# `core/backtest.ESTADOS_AVISO`, que tampoco cuenta INFO como aviso).
_RECOMENDACION_POR_ESTADO = {
    "CRITICAL": "no_despachar_hasta_validar",
    "WARNING": "revisar_antes_de_despachar",
    "WATCH": "verificar_con_operador",
}

# Orden de severidad para mostrar primero lo más grave. Mismo criterio de
# `core/alertas.gravedad`: el estado manda.
_ORDEN_RECOMENDACION = {
    "no_despachar_hasta_validar": 2,
    "revisar_antes_de_despachar": 1,
    "verificar_con_operador": 0,
}

# La línea que va en TODA decisión, sin excepción. Mismo texto que
# `core/alertas.LEYENDA` y la misma razón: no es una fórmula legal, es el
# resumen honesto de que los umbrales no están calibrados y de que el 82,7 %
# de la red no tiene ninguna fuente que la mire. Se repite acá en vez de
# importarla de `core/alertas` para que este módulo no dependa de ningún otro
# `core/*` (es pura y se queda así aunque `alertas.py` cambie).
LEYENDA = "Una ausencia de alerta no autoriza el despacho."

# Vigencia por defecto cuando NO hay ninguna razón que la ancle a una ventana
# de amenaza concreta (el caso "limpio"). 3 h y no un número más largo: es la
# misma frescura que `core/alertas.corridas_pendientes` exige para no evaluar
# una corrida vieja (`frescura_maxima_horas`, default 3 en `alertas.yaml`). Una
# decisión "no encontramos nada" no puede prometer más vigencia que la propia
# corrida del motor que la sostiene: si el motor recalcula cada 30 min y se
# considera fresco hasta 3 h después, "no encontramos nada" tampoco vale más
# que eso.
GRACIA_SIN_EVIDENCIA_HORAS = 3.0


# ---------------------------------------------------------------------------
# Las glosas: texto para humanos, separado del enum que decide
# ---------------------------------------------------------------------------

GLOSA_ESTADO: dict[str, str] = {
    "bloqueado":
        "no despachar hasta validar las razones bloqueantes con la fuente o "
        "el operador responsable. " + LEYENDA,
    "revisar":
        "no hay nada bloqueante, pero sí razones que un operador tiene que "
        "revisar antes de despachar. " + LEYENDA,
    "matcheo_limitado":
        "no se pudo ubicar geográficamente al menos uno de los hechos sobre "
        "este itinerario (paso fronterizo sin continuidad vial, o evento sin "
        "ubicación utilizable): validar manualmente antes de despachar. " + LEYENDA,
    "sin_amenazas_consolidadas":
        "no hay amenazas ni hechos consolidados sobre este itinerario en la "
        "ventana consultada. " + LEYENDA,
}

GLOSA_RECOMENDACION: dict[str, str] = {
    "no_despachar_hasta_validar":
        "el itinerario cruza una amenaza en CRITICAL",
    "revisar_antes_de_despachar":
        "el itinerario cruza una amenaza en WARNING",
    "verificar_con_operador":
        "el itinerario cruza una amenaza en WATCH, el estado menos calibrado "
        "del motor (exige corroboración por más de un rol para siquiera "
        "generar una alerta, ver `core/alertas.pasa_exigencias`)",
}

GLOSA_ORIGEN: dict[str, str] = {
    "autoridad":
        "lo confirmó una autoridad con potestad sobre la calzada (cierre "
        "reportado), no es una estimación del modelo",
    "modelo":
        "es una inferencia propia del motor de probabilidad, no un hecho "
        "confirmado por una autoridad; hoy no está calibrada contra impacto "
        "real",
}

GLOSA_ABSTENCION: dict[str, str] = {
    "sin_continuidad_vial":
        "el hecho es de un paso fronterizo sin continuidad vial declarada "
        "(cruce por agua): no hay ruta a la que asignarlo, y eso no es lo "
        "mismo que 'no pasó nada' (migración 077)",
    "sin_ubicacion":
        "el hecho no tiene ubicación utilizable (sin geometría ni km): no se "
        "pudo ubicar sobre ningún tramo",
    "sin_umbral":
        "el tramo tiene clima medido pero no una región del SMN resuelta: el "
        "umbral no se aplicó",
    "sin_fenomeno":
        "la señal que sostiene la amenaza no describe un fenómeno "
        "meteorológico (un cierre confirmado o la tasa base histórica)",
    # --- las de `consulta_ruta`: huecos de la RESPUESTA, no del hecho ---
    "tramo_nunca_observado":
        "este tramo del itinerario no tiene ninguna fuente que lo mire, así que "
        "no hay amenaza que calcular: no es un tramo tranquilo, es un tramo "
        "sobre el que no sabemos nada",
    "tramo_sin_amenaza_calculada":
        "el tramo tiene alguna fuente pero el motor no dejó ninguna amenaza para "
        "él en esta ventana",
    "ventana_no_cubre_el_intervalo":
        "las amenazas del tramo existen pero ninguna de sus ventanas cubre entera "
        "la franja consultada: las ventanas del motor arrancan siempre AHORA, así "
        "que para una salida lejana no hay ninguna que la contenga",
    "riesgo_no_calculable":
        "no hay dato de tránsito (TMDA) para este tramo, así que no hay "
        "exposición y por lo tanto no hay riesgo — y eso NO es riesgo cero",
    "evidencia_no_sabible_en_instante":
        "parte de la evidencia de esta amenaza no era sabible en el instante "
        "consultado: se excluyó para no juzgarla con información del futuro",
    "resolucion_temporal":
        "la ventana incluye señales fuera del horario de viaje. Revisá la hora del parte o del pico",
    "evidencia_sin_revision":
        "la evidencia no tiene la revisión del evento con la que se calculó, así "
        "que no se puede reconstruir qué decía el hecho en ese momento",
}


# ---------------------------------------------------------------------------
# El tipo de retorno
# ---------------------------------------------------------------------------


@dataclass
class Razon:
    """Una razón trazable: apunta a UN registro concreto, no es prosa suelta."""

    tipo: str  # uno de RECOMENDACIONES
    origen: str  # uno de ORIGENES_RAZON
    texto: str
    estado_amenaza: str
    amenaza_id: int | None
    tramo_id: int | None
    event_id: int | None
    ruta: str | None
    km_desde: float | None
    km_hasta: float | None
    riesgo: float | None
    desde: datetime | None
    hasta: datetime | None
    cobertura_degradada: bool | None = None


@dataclass
class Limitacion:
    """Algo que el sistema NO sabe o no puede afirmar, con su trazabilidad."""

    tipo: str  # uno de TIPOS_LIMITACION
    texto: str
    tramo_id: int | None = None
    event_id: int | None = None


@dataclass
class Cobertura:
    """Con qué ojos se miró el itinerario. Siempre presente, nunca opcional.

    Es la pieza que distingue "no encontramos nada" de "nadie miró": sin esto
    las dos afirmaciones se leen igual en la pantalla.
    """

    tramos_itinerario: int | None
    tramos_sin_ninguna_fuente: int | None
    fuentes_ciegas: list[str] = field(default_factory=list)
    cobertura_degradada: bool | None = None
    backtest_calibrado: bool = False


@dataclass
class Decision:
    """La respuesta de este módulo. Un `estado` cerrado + todo lo que lo sostiene."""

    estado: str  # uno de ESTADOS_EVALUACION
    glosa: str
    razones: list[Razon]
    limitaciones: list[Limitacion]
    cobertura: Cobertura
    calculado_en: datetime
    vigente_hasta: datetime
    leyenda: str = LEYENDA


# ---------------------------------------------------------------------------
# Funciones puras
# ---------------------------------------------------------------------------


def _tz_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _event_id_del_cierre(amenaza: dict) -> int | None:
    """El evento concreto que reportó el cierre, si la evidencia lo trae.

    Sin esto una razón "autoridad" afirmaría el origen sin poder mostrar QUÉ
    reporte lo sostiene, que es exactamente la trazabilidad que este módulo
    exige de sí mismo (ver el docstring del módulo).
    """
    for ev in amenaza.get("evidencia") or []:
        if ev.get("senal") == _SENAL_CIERRE_CONFIRMADO and ev.get("event_id") is not None:
            return ev["event_id"]
    return None


def razon_de_amenaza(amenaza: dict) -> Razon | None:
    """Una amenaza WATCH+ se convierte en UNA razón. INFO no genera ninguna.

    `forzada_por_cierre` siempre da CRITICAL por regla de negocio de
    `core/probabilidad.py` (un cierre confirmado por autoridad fuerza CRITICAL
    sin pasar por el modelo), así que acá no hace falta re-decidir el estado:
    lo que hace falta es marcar de dónde sale, porque una CRITICAL forzada y
    una CRITICAL de cálculo propio son afirmaciones de naturaleza distinta
    (CLAUDE.md) y esta función es el único lugar donde esa distinción se
    decide.
    """
    estado = str(amenaza.get("estado") or "").upper()
    tipo = _RECOMENDACION_POR_ESTADO.get(estado)
    if tipo is None:
        return None
    forzada = bool(amenaza.get("forzada_por_cierre"))
    origen = "autoridad" if forzada else "modelo"
    texto = f"{GLOSA_RECOMENDACION[tipo]} ({GLOSA_ORIGEN[origen]})"
    return Razon(
        tipo=tipo,
        origen=origen,
        texto=texto,
        estado_amenaza=estado,
        amenaza_id=amenaza.get("amenaza_id"),
        tramo_id=amenaza.get("tramo_id"),
        event_id=_event_id_del_cierre(amenaza) if forzada else None,
        ruta=amenaza.get("ruta"),
        km_desde=amenaza.get("km_desde"),
        km_hasta=amenaza.get("km_hasta"),
        riesgo=amenaza.get("riesgo"),
        desde=amenaza.get("desde"),
        hasta=amenaza.get("hasta"),
        cobertura_degradada=amenaza.get("cobertura_degradada"),
    )


def _limitaciones_de_abstenciones(abstenciones: list[dict]) -> list[Limitacion]:
    salida = []
    for ab in abstenciones:
        tipo = ab.get("tipo")
        if tipo not in TIPOS_ABSTENCION:
            # UNA ABSTENCIÓN NO SE DESCARTA NUNCA, y esta rama existía haciendo
            # exactamente eso. El vocabulario cerrado es correcto —no se le
            # inventa una categoría a un tipo desconocido, porque se perdería qué
            # es en realidad— pero la conclusión de ahí no es "descartarla": es
            # dejarla pasar SIN clasificar, con su tipo original a la vista.
            #
            # Medido cuando se corrió la cadena entera por primera vez: este
            # módulo conocía cuatro tipos y `consulta_ruta` emitía otros seis, así
            # que las 13 abstenciones `tramo_nunca_observado` del corredor c1 —el
            # 28,9 % del corredor— se perdían con un warning en el log. Un módulo
            # cuyo trabajo es declarar lo que el sistema no sabe no puede tener,
            # como comportamiento por defecto ante lo que él mismo no entiende,
            # esconderlo. Que dos vocabularios se desincronicen es normal; que la
            # limitación desaparezca de la respuesta no.
            log.warning(
                "abstención con tipo no reconocido: %r (viaja igual, sin clasificar)",
                tipo,
            )
            salida.append(
                Limitacion(
                    tipo=TIPO_ABSTENCION_DESCONOCIDA,
                    texto=(
                        f"el sistema declaró una abstención de tipo {tipo!r} que "
                        "esta capa todavía no sabe interpretar. Se publica sin "
                        "clasificar: significa que hay algo que no sabemos sobre "
                        "el itinerario, aunque no se pueda decir qué"
                    ),
                    tramo_id=ab.get("tramo_id"),
                    event_id=ab.get("event_id"),
                )
            )
            continue
        salida.append(
            Limitacion(
                tipo=tipo,
                texto=GLOSA_ABSTENCION[tipo],
                tramo_id=ab.get("tramo_id"),
                event_id=ab.get("event_id"),
            )
        )
    return salida


def _cobertura_de_red(procedencia: dict) -> tuple[int | None, int | None]:
    """`(tramos del itinerario, tramos que nadie mira)` leídos de `procedencia`.

    ACEPTA DOS FORMAS, y no es indulgencia: es que las dos existen. La anidada
    (`cobertura_red.tramos_consultados` / `.tramos_nunca_observados`) es la que
    produce `core/consulta_ruta.py`; la plana (`tramos_itinerario` /
    `tramos_sin_ninguna_fuente`) es la que este módulo definió primero y contra la
    que están escritos sus tests.

    Se descubrió corriendo la cadena de punta a punta: los dos módulos fijaron su
    contrato por separado y `decision` leía claves que nadie escribía, así que la
    cobertura salía en `None` —y la pantalla imprimía "?"— con 15 tramos sin
    observar medidos ahí al lado. Devolver `None` es mejor que mentir, pero el
    silencio no alcanza: cuando ninguna de las dos formas está,
    `_limitaciones_de_cobertura` lo DECLARA como limitación en vez de callarse.
    """
    red = procedencia.get("cobertura_red")
    if isinstance(red, dict):
        return red.get("tramos_consultados"), red.get("tramos_nunca_observados")
    return (
        procedencia.get("tramos_itinerario"),
        procedencia.get("tramos_sin_ninguna_fuente"),
    )


def _hay_cobertura_degradada(procedencia: dict) -> bool:
    """¿Alguna amenaza del itinerario se calculó con una fuente ciega?

    `consulta_ruta` publica esto como un dict
    (`{"amenazas_afectadas": N, "de_total_cubriendo": M, "detalle": [...]}`), y un
    dict con `amenazas_afectadas = 0` **es truthy**. Con un `bool(...)` pelado
    —que es lo que había— la decisión afirmaba "al menos una fuente está ciega"
    sobre un itinerario donde el número medido decía CERO. Es el error espejo del
    que se acaba de arreglar en las abstenciones: ahí se escondía una limitación
    real, acá se inventaba una que no existía.
    """
    valor = procedencia.get("cobertura_degradada")
    if isinstance(valor, dict):
        return int(valor.get("amenazas_afectadas") or 0) > 0
    return bool(valor)


def _limitaciones_de_cobertura(procedencia: dict) -> list[Limitacion]:
    salida = []
    total, sin_fuente = _cobertura_de_red(procedencia)
    if total is None and sin_fuente is None:
        # No se pudo leer la cobertura. Eso ES una limitación: significa que la
        # respuesta no puede distinguir "no encontramos nada" de "nadie miró",
        # que es justamente la distinción que este módulo existe para publicar.
        salida.append(
            Limitacion(
                tipo="sin_cobertura",
                texto=(
                    "no se pudo leer la cobertura del itinerario, así que no hay "
                    "forma de saber si la ausencia de amenazas significa que la "
                    "ruta está tranquila o que nadie la miró"
                ),
            )
        )
    if isinstance(total, int) and isinstance(sin_fuente, int) and total > 0 and sin_fuente > 0:
        if sin_fuente >= total:
            salida.append(
                Limitacion(
                    tipo="sin_cobertura",
                    texto=(
                        "ninguna fuente mira este itinerario: la ausencia de "
                        "amenazas no dice que la ruta esté tranquila, dice "
                        "que nadie la observó"
                    ),
                )
            )
        else:
            salida.append(
                Limitacion(
                    tipo="cobertura_incompleta",
                    texto=(
                        f"{sin_fuente} de {total} tramos del itinerario no "
                        "tienen ninguna fuente mirándolos"
                    ),
                )
            )

    ciegas = sorted(str(f) for f in (procedencia.get("fuentes_ciegas") or []))
    if ciegas:
        salida.append(
            Limitacion(
                tipo="fuente_ciega",
                texto=f"fuente(s) sin datos actuales en este momento: {', '.join(ciegas)}",
            )
        )
    return salida


def _limitaciones_de_razones(razones: list[Razon], procedencia: dict) -> list[Limitacion]:
    """Limitaciones que dependen de LAS RAZONES concretas que sostienen la
    decisión (no de la cobertura del itinerario entero, ver
    `_limitaciones_de_cobertura`).

    `cobertura_degradada` se chequea en DOS niveles y con OR: el de
    `procedencia` (agregado de todo el itinerario, lo único disponible cuando
    no hay ninguna razón) y el de cada amenaza que sí generó una razón — más
    preciso, porque dice que la amenaza CONCRETA que sostiene esta decisión se
    calculó con menos ciclos de las fuentes que la alimentan, no sólo que
    "algo en el itinerario" está degradado.
    """
    salida = []
    cobertura_degradada = _hay_cobertura_degradada(procedencia) or any(
        r.cobertura_degradada for r in razones
    )
    if cobertura_degradada:
        salida.append(
            Limitacion(
                tipo="cobertura_degradada",
                texto=(
                    "al menos una fuente que alimenta este itinerario lleva "
                    "más ciclos sin datos que el tolerado: la amenaza es la "
                    "misma, calculada con menos evidencia disponible"
                ),
            )
        )
    if any(r.origen == "modelo" for r in razones):
        salida.append(
            Limitacion(
                tipo="sin_calibracion",
                texto=(
                    "fuera de un cierre confirmado por autoridad, el motor "
                    "no está calibrado contra impacto real todavía (el "
                    "backtest no puede validar nada con la historia actual): "
                    "estas razones son la mejor estimación disponible, no "
                    "una tasa de acierto probada"
                ),
            )
        )
    if any(r.riesgo is None for r in razones):
        salida.append(
            Limitacion(
                tipo="riesgo_no_medido",
                texto=(
                    "al menos una razón no tiene riesgo medido (sin TMDA no "
                    "hay exposición): la probabilidad es la única magnitud "
                    "verificable ahí, no hay con qué priorizar cuánto "
                    "tránsito queda expuesto"
                ),
            )
        )
    return salida


def _razones_del_viaje(amenazas: list[dict]) -> list[Razon]:
    """Mostrar un cierre una sola vez, aun si figura en varias ventanas."""
    razones = []
    vistos = set()
    for a in amenazas:
        alcance = a.get("alcance_viaje", "aplicable")
        if alcance not in {"aplicable", "horario_incierto"}:
            continue
        if a.get("forzada_por_cierre") and "alcance_viaje" in a:
            for ev in a.get("evidencia") or []:
                hecho = ev.get("event_id")
                if (ev.get("senal") != _SENAL_CIERRE_CONFIRMADO or not hecho or hecho in vistos
                        or not ev.get("aplica_al_viaje") or (ev.get("aporte") or 0) <= 0):
                    continue
                vistos.add(hecho)
                razon = razon_de_amenaza({**a, "evidencia": [ev], "desde": ev.get("desde"),
                                           "hasta": ev.get("hasta")})
                if razon:
                    razones.append(razon)
            continue
        # Un cálculo que mezcla señales de dentro y fuera del horario
        # requiere revisión. El nivel original permanece en la consulta.
        if alcance == "horario_incierto" and a.get("estado") == "CRITICAL":
            a = {**a, "estado": "WARNING"}
        if razon := razon_de_amenaza(a):
            razones.append(razon)
    return razones


def _vigencia(razones: list[Razon], consulta: dict, ahora: datetime) -> datetime:
    """Hasta cuándo vale esta decisión. Mismo criterio que `alertas.calcular_expiracion`.

    Con razones: `max(hasta de las amenazas que las sostienen, ahora)` — nunca
    antes de ahora, y nunca decidido por una amenaza que ya venció. Sin
    razones (el caso "limpio"): `ahora + GRACIA_SIN_EVIDENCIA_HORAS`, la misma
    frescura que exige `core/alertas.corridas_pendientes` para no evaluar una
    corrida vieja del motor. En los dos casos se recorta contra
    `ventana_hasta` del itinerario si está presente: la decisión no promete
    vigencia más allá de lo que el propio consumo declaró relevante.
    """
    candidatos = [_tz_aware(r.hasta) for r in razones if isinstance(r.hasta, datetime)]
    if candidatos:
        limite = max(max(candidatos), ahora)
    else:
        limite = ahora + timedelta(hours=GRACIA_SIN_EVIDENCIA_HORAS)

    limites = [consulta.get("hasta"), consulta.get("ventana_hasta")]
    limites.extend(a.get("vigente_hasta") for a in consulta.get("amenazas") or []
                   if a.get("alcance_viaje") in (None, "aplicable", "horario_incierto"))
    if consulta.get("hasta") is not None:
        limites.extend(candidatos)
    for vencimiento in limites:
        if isinstance(vencimiento, datetime):
            limite = min(limite, max(_tz_aware(vencimiento), ahora))
    return limite


def _cobertura(procedencia: dict) -> Cobertura:
    """Los cuatro números de cobertura, leídos de la forma que realmente llega.

    Pasa por los mismos adaptadores que las limitaciones (`_cobertura_de_red`,
    `_hay_cobertura_degradada`) y no por `.get` directo: leer las claves planas
    acá y las anidadas allá haría que la pantalla y la lista de limitaciones
    contaran historias distintas del mismo itinerario, que es exactamente el
    defecto que se acaba de arreglar.
    """
    total, sin_fuente = _cobertura_de_red(procedencia)
    return Cobertura(
        tramos_itinerario=total,
        tramos_sin_ninguna_fuente=sin_fuente,
        fuentes_ciegas=list(procedencia.get("fuentes_ciegas") or []),
        # `bool` y no el dict crudo: el tipo declara un booleano y devolver un
        # dict hacía que la pantalla imprimiera la estructura entera.
        cobertura_degradada=_hay_cobertura_degradada(procedencia),
        backtest_calibrado=bool(procedencia.get("backtest_calibrado", False)),
    )


def decidir(consulta: dict, *, ahora: datetime | None = None) -> Decision:
    """Traduce la salida de `consulta_ruta.py` (ver contrato en el docstring
    del módulo) a UNA `Decision`. Pura: no toca la base, no llama a nada.

    LA REGLA DE AGREGACIÓN (ver el docstring del módulo para el porqué):
        alguna razón bloqueante          -> "bloqueado"
        hay razones, ninguna bloqueante  -> "revisar"
        sin razones, con abstención
          de UBICACIÓN                    -> "matcheo_limitado"
        nada de lo anterior               -> "sin_amenazas_consolidadas"

    Las limitaciones (cobertura, calibración, riesgo no medido, abstenciones
    de clasificación) se calculan SIEMPRE, sin importar el `estado`: son la
    parte que hace que un itinerario "limpio" pero ciego no se confunda con
    uno "limpio" y verificado.
    """
    ahora = ahora or datetime.now(timezone.utc)
    amenazas = consulta.get("amenazas") or []
    abstenciones = consulta.get("abstenciones") or []
    procedencia = consulta.get("procedencia") or {}

    razones = _razones_del_viaje(amenazas)
    razones.sort(
        key=lambda r: (
            -_ORDEN_RECOMENDACION.get(r.tipo, -1),
            r.ruta or "",
            r.km_desde if r.km_desde is not None else 0.0,
        )
    )

    bloqueante = any(r.tipo == "no_despachar_hasta_validar" for r in razones)
    if bloqueante:
        estado = "bloqueado"
    elif razones:
        estado = "revisar"
    else:
        hay_ubicacion_perdida = any(
            ab.get("tipo") in _ABSTENCIONES_DE_UBICACION for ab in abstenciones
        )
        estado = "matcheo_limitado" if hay_ubicacion_perdida else "sin_amenazas_consolidadas"

    limitaciones = (
        _limitaciones_de_abstenciones(abstenciones)
        + _limitaciones_de_cobertura(procedencia)
        + _limitaciones_de_razones(razones, procedencia)
    )

    return Decision(
        estado=estado,
        glosa=GLOSA_ESTADO[estado],
        razones=razones,
        limitaciones=limitaciones,
        cobertura=_cobertura(procedencia),
        calculado_en=ahora,
        vigente_hasta=_vigencia(razones, consulta, ahora),
    )
