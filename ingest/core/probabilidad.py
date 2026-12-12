"""Motor de probabilidad por tramo: P(tramo no transitable | evidencia).

Reglas EXPLICITAS, no modelo entrenado. La razon es de datos, no de gusto: al
escribir esto el observatorio tiene dias de historia y cero verdad de campo
(nadie salio a verificar si el tramo estaba efectivamente cortado). Entrenar
algo con eso produciria un numero con aspecto de rigor y sin contenido. Las
reglas, en cambio, se pueden leer, discutir y corregir una por una, y cada
amenaza queda con el desglose de que senal aporto cuanto.

Todos los pesos y umbrales viven en `config/reglas_probabilidad.yaml`. Si en
este archivo aparece un numero magico, es un bug.

Salida: filas en `amenazas` (+ `amenaza_evidencia`), NUNCA en `events`. Un
evento es un hecho que reporto alguien; una amenaza es una conclusion nuestra.
Mezclarlas destruiria la metrica de anticipacion, que es la que define si esto
es un negocio.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml

from core.alcance import huella_evidencia, registrar_ventana
from core.partes import leer_partes_cierre, respaldo_en_ventana, rutas_compatibles
from sources.smn.umbrales import (
    NIVELES,
    VERDE,
    VIOLETA,
    SinUmbral,
    cargar_umbrales,
    clasificar,
    clasificar_viento,
    horas_equivalente_agua,
    perfil_nieve,
    perfil_viento,
)

log = logging.getLogger(__name__)

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_REGLAS = DIR_CONFIG / "reglas_probabilidad.yaml"
RUTA_ESTACIONES = DIR_CONFIG / "estaciones_hidro.yaml"

ESTADOS = ("INFO", "WATCH", "WARNING", "CRITICAL")
_ORDEN_ESTADO = {estado: i for i, estado in enumerate(ESTADOS)}

# Nivel del SMN -> categoria de intensidad de su matriz de decision. No es un
# mapeo nuestro: los umbrales de `umbrales_smn.yaml` SON la columna
# "intensidad" de esa matriz (PreguntasFrecuentes.pdf, preg. 5), leida al reves.
_INTENSIDAD_POR_NIVEL = {
    VERDE: "leve",
    "amarillo": "moderado",
    "naranja": "alto",
    "rojo": "extremo",
}
_ORDEN_NIVEL = {nivel: i for i, nivel in enumerate(NIVELES)}


def cargar_reglas(ruta: Path | str | None = None) -> dict:
    archivo = Path(ruta) if ruta else RUTA_REGLAS
    return yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}


def hash_reglas_contenido(cfg: dict) -> str:
    """Hash SHA256 corto y estable del contenido de las reglas.

    Serializa el dict parseado de forma determinista (JSON con claves
    ordenadas, igual patrón que DocumentoCrudo.hash()) y devuelve los
    primeros 16 caracteres hex del SHA256.

    Sirve para distinguir dos corridas cuyo YAML tiene el mismo `version:`
    pero contenido distinto. Sin esto, olvidar incrementar el numero a mano
    es silencioso, y cambios reales de reglas quedan indistinguibles en la
    base.
    """
    serializado = json.dumps(cfg, ensure_ascii=False, sort_keys=True)
    sha = hashlib.sha256(serializado.encode("utf-8")).hexdigest()
    return sha[:16]


@lru_cache(maxsize=1)
def reglas_por_defecto() -> dict:
    return cargar_reglas()


def cargar_estaciones_hidro(ruta: Path | str | None = None) -> list[dict]:
    """Estaciones de `config/estaciones_hidro.yaml`, si el archivo existe.

    El enganche con la fuente ANA (tabla `niveles_rio`) es opcional a proposito:
    si el YAML o la tabla no existen, el motor sigue funcionando sin la senal.
    """
    archivo = Path(ruta) if ruta else RUTA_ESTACIONES
    if not archivo.is_file():
        return []
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}
    return [e for e in (datos.get("estaciones") or []) if e.get("activa", True)]


# ---------------------------------------------------------------------------
# Funciones puras: todo lo que se puede testear sin base de datos
# ---------------------------------------------------------------------------


@dataclass
class Aporte:
    """Lo que una senal le suma a un tramo, con su rastro hasta el origen.

    `fenomeno` y `rol` son los dos ejes de la CORRELACION entre señales (v3):
    de que habla el aporte y desde donde lo mira. Los dos salen del bloque
    `correlacion` del YAML, nunca de una constante de este archivo.

    `fenomeno = None` significa "este aporte no describe un fenomeno" (la tasa
    base historica, el cierre confirmado, una alerta de temperatura extrema).
    No es lo mismo que "no sabemos su fenomeno": es que no tiene, y por eso se
    lo sigue tratando como una pieza de evidencia independiente.
    """

    senal: str
    valor: float
    detalle: dict = field(default_factory=dict)
    event_id: int | None = None
    observation_id: int | None = None
    fenomeno: str | None = None
    rol: str | None = None
    # DE QUE ESTA HECHO ESTE APORTE: quien puso el umbral y con que base, y que
    # el peso es nuestro y sin calibrar. Lo llena `anotar_procedencias` en un
    # solo lugar (ver ahi por que) y NUNCA el constructor de cada señal. Vacio
    # significa "todavia no se resolvio", no "calibrado": al persistir se lee
    # con `.get("clase") or NO_DECLARADA`.
    procedencia: dict = field(default_factory=dict)


@dataclass
class Modulador:
    """Algo que MULTIPLICA la probabilidad de un fenomeno sin aportar por si solo.

    Es el "factor adverso" del criterio de alerta del SMN (v4, bloque
    `moduladores` del YAML). No tiene `fenomeno` ni `rol` propios: no es una
    mirada sobre el hecho, es una condicion que cambia su impacto. Por eso no
    entra en `Amenaza.aportes` ni cuenta para la corroboracion, y por eso NO
    puede crear una amenaza donde no habia ninguna señal.

    `aplicado = False` significa que el modulador se resolvio (hay dato, hay
    tramo) pero decidio no actuar, y `motivo` dice por que. Se conserva igual en
    el desglose: que un modulador se haya abstenido tambien es informacion.
    """

    nombre: str
    fenomenos: tuple[str, ...]
    factor: float
    detalle: dict = field(default_factory=dict)
    # Tope al noisy-OR de TODOS los fenomenos que modula (la trampa del puente:
    # "lo hidrico junto no pasa de INFO"). `None` = sin tope conjunto.
    tope_conjunto: float | None = None
    aplicado: bool = True
    motivo: str | None = None
    # Si es True y el aporte dominante del fenomeno ya lleva
    # `confirmado_por_mecanismo`, el modulador se abstiene (humo: no contar dos
    # veces la misma columna de humo).
    omitir_si_dominante_confirmado: bool = False


@dataclass
class Amenaza:
    tramo_id: int
    ventana_horas: int
    desde: datetime
    hasta: datetime
    probabilidad: float
    estado: str
    forzada_por_cierre: bool
    aportes: list[Aporte]
    # LECTURAS QUE NO APORTAN (v4): observaciones que se consultaron y dieron
    # VERDE (la estacion mas cercana midio 20 km/h; el pluviometro sumo 3 mm).
    # No entran a `aportes` —valor 0, no cuentan como rol, no corroboran— pero
    # se persisten en `amenaza_evidencia` con `aporte = 0`, porque son la
    # diferencia entre "nadie lo vio" y "una estacion a 12 km midio y no lo
    # vio". Es lo que hace auditable la penalidad al pronostico sin respaldo.
    lecturas: list[Aporte] = field(default_factory=list)
    # Desglose {fenomeno_o_senal: {...}} para la columna jsonb. Lo calcula
    # `combinar_aportes` junto con la probabilidad, porque es literalmente el
    # rastro de esa cuenta: recalcularlo aparte permitiria que divergieran.
    senales: dict = field(default_factory=dict)
    # ------------------------------------------------------------------
    # RIESGO = probabilidad x exposicion x vulnerabilidad (doctrina OMM).
    # ------------------------------------------------------------------
    # Referencia: WMO-No. 1150, "WMO Guidelines on Multi-hazard Impact-based
    # Forecast and Warning Services" (2015; segunda parte, 2021).
    # ------------------------------------------------------------------
    # Los tres son CAMPOS APARTE y ninguno participa del calculo de
    # `probabilidad` ni de `estado`. `probabilidad` significa P(tramo no
    # transitable) y es lo unico verificable contra la realidad; si se le
    # multiplicara el transito, el backtest se volveria imposible para siempre.
    # `exposicion = None` es "no sabemos cuanto pasa por aca", que NO es cero, y
    # arrastra `riesgo = None`: el tramo se ordena por probabilidad y se dice.
    exposicion: float | None = None
    vulnerabilidad: float | None = None
    riesgo: float | None = None
    # {motivos: [...], base: 1.0, ...}: por que la vulnerabilidad no es la base.
    riesgo_detalle: dict = field(default_factory=dict)
    # ------------------------------------------------------------------
    # DE QUE ESTA HECHO EL NUMERO (ver `composicion_de_aportes`).
    # ------------------------------------------------------------------
    # `version_reglas` ya decia QUE reglas corrieron; esto dice si esas reglas
    # estan calibradas y por quien, que es otra pregunta y la que le importa a
    # quien consume la amenaza. Un naranja del NEA (percentil climatologico) y
    # uno de Chubut (calibrado contra impacto) dejan de salir iguales.
    # `None` es un cuarto caso y no un default olvidado: una fila de CIERRE
    # (`amenaza_de_cierre`) no tiene señales, asi que no hay de que este hecha.
    # Ver ahi por que no se colapsa a ninguno de los cuatro valores.
    composicion: str | None = "con_senal_sin_declarar"
    procedencia: dict = field(default_factory=dict)
    # ------------------------------------------------------------------
    # CON QUE OJOS SE MIRO (ver `anotar_cobertura`, migracion 072).
    # ------------------------------------------------------------------
    # True = alguna fuente que alimenta estas señales lleva mas ciclos de
    # atraso que `cobertura.atraso_maximo_ciclos`. **NO cambia `estado` ni
    # `probabilidad`**: la amenaza es la misma, calculada con menos evidencia
    # disponible. `None` = todavia no se evaluo (nadie le paso el atraso de las
    # fuentes), que NO es lo mismo que "cobertura sana"; por eso la columna es
    # nullable y no arranca en False.
    cobertura_degradada: bool | None = None


FENOMENOS = (
    "lluvia", "viento", "nieve", "visibilidad", "crecida",
    # `fuego` es el primer fenomeno del sistema con los TRES roles cubiertos por
    # fuentes independientes: el indice de peligro del SNMF (pronostico), los
    # focos de VIIRS (observacion) y los incendios reportados por `snmf`
    # (reporte). Ver el bloque `fuego` de reglas_probabilidad.yaml.
    "fuego",
    "bloqueo", "conflicto",
)
ROLES = ("pronostico", "observacion", "reporte")

#: De qué rol es el aporte de un EVENTO, según el eje temporal que el propio
#: evento declara (`events.naturaleza_ventana`, migración 022).
#:
#: Es una tabla y no una constante porque un evento no es siempre un reporte de
#: campo: un aviso del SMN o del SHN es un pronóstico y lo dice en su propia
#: ventana. Ver la explicación larga en `aporte_evento`, que es donde se usa y
#: donde está medido el daño que hacía tratarlos a todos igual.
#:
#: `desconocida` y la ausencia mapean a `None` a propósito: el aporte suma pero
#: no participa de la corroboración entre roles. "No sabemos cuándo pasa esto" no
#: puede corroborar a nadie ni ser corroborado.
#: `anunciada` va a `pronostico` y es la única de las cuatro que se decidió sin
#: medición previa (24 eventos en total, 8 vivos: el agente que midió el bug no
#: la encontró en su muestra). El razonamiento: un cierre ANUNCIADO por una
#: autoridad tampoco es "alguien en el terreno afirma que está pasando" —todavía
#: no pasó—, así que dejarlo en `reporte` conservaría exactamente el mismo error
#: en versión más chica. Ponerlo en `pronostico` lo mete en el mismo balde que un
#: modelo meteorológico, que es discutible: una declaración administrativa es
#: mucho más certera que un pronóstico de nieve. Si algún día eso molesta, el
#: lugar correcto para distinguirlo NO es un rol nuevo sino el eje
#: `procedencia`/`calibracion`, que ya existe para separar de dónde viene la
#: afirmación (ver la explicación en `aporte_evento`).
ROL_POR_NATURALEZA: dict[str, str | None] = {
    "observada": "reporte",
    "pronosticada": "pronostico",
    "anunciada": "pronostico",
    "desconocida": None,
}


def combinar_noisy_or(valores: list[float]) -> float:
    """P(al menos una senal corta el tramo) suponiendolas INDEPENDIENTES.

    Noisy-OR y no suma ni maximo: la suma se pasa de 1 con tres senales flojas y
    el maximo ignora la acumulacion (tres indicios distintos apuntando al mismo
    tramo dicen mas que uno solo).

    Desde la v3 esta funcion ya no se aplica a la bolsa entera de aportes sino
    solo ENTRE FENOMENOS DISTINTOS (ver `combinar_aportes`), que es donde la
    independencia se puede defender. Antes se le pasaban tambien pares como
    `clima_nieve` + `alerta_smn`, que son el mismo fenomeno visto dos veces, y
    el resultado quedaba inflado. Sus argumentos, ahora, son razonablemente
    independientes; sigue siendo una simplificacion, pero ya no una falsedad.
    """
    complemento = 1.0
    for valor in valores:
        acotado = max(0.0, min(1.0, float(valor)))
        complemento *= 1.0 - acotado
    return 1.0 - complemento


# ---------------------------------------------------------------------------
# CORRELACION: fenomeno + rol
# ---------------------------------------------------------------------------


def _correlacion(cfg: dict) -> dict:
    return cfg.get("correlacion") or {}


def fenomeno_de_senal(senal: str, cfg: dict) -> str | None:
    """Fenomeno declarado para una señal fija. `None` = no describe ninguno."""
    valor = (_correlacion(cfg).get("fenomeno_por_senal") or {}).get(senal)
    return valor if valor in FENOMENOS else None


def fenomeno_de_tipo_evento(tipo: str | None, cfg: dict) -> str | None:
    """Fenomeno de un evento reportado, por su `tipo`. `otro` no tiene."""
    valor = (_correlacion(cfg).get("fenomeno_por_tipo_evento") or {}).get(tipo)
    return valor if valor in FENOMENOS else None


def fenomeno_de_fuente_evento(fuentes, cfg: dict) -> str | None:
    """Fenomeno de un evento por QUIEN lo publica, cuando el tipo no lo dice.

    Existe por un caso concreto: los incendios del SNMF entran como
    `tipo = otro` a proposito (migracion 050), porque `tipo_evento` describe el
    EFECTO VIAL y la capa no publica ninguno. El FENOMENO, en cambio, lo dice la
    fuente: el sistema federal de manejo del fuego solo carga incendios.

    Sin esto el incendio reportado quedaria sin fenomeno y se combinaria por
    noisy-OR contra el foco de VIIRS y contra el indice de peligro, o sea que el
    mismo fuego se contaria hasta tres veces como si fueran hechos separados.

    Si mas de una fuente del evento declara fenomeno se devuelve `None`: dos
    fuentes que dicen que el hecho es de fenomenos distintos no se resuelven
    eligiendo una por orden alfabetico.
    """
    tabla = (_correlacion(cfg).get("fenomeno_por_fuente_evento") or {})
    candidatos = {tabla.get(f) for f in (fuentes or [])} - {None}
    if len(candidatos) != 1:
        return None
    valor = candidatos.pop()
    return valor if valor in FENOMENOS else None


def rol_de_senal(senal: str, cfg: dict, defecto: str | None = None) -> str | None:
    valor = (_correlacion(cfg).get("rol_por_senal") or {}).get(senal, defecto)
    return valor if valor in ROLES else None


def _antelacion_del_aporte(ap: Aporte) -> float:
    """Horas que faltan para el fenomeno segun ESE aporte.

    Sin el dato se devuelve 0, que es lo mismo que hace `probabilidad_por_plazo`
    con `None`: se lo trata como "ya empezo". Es la lectura conservadora y evita
    que un aporte se salve de la penalidad por no traer fecha.
    """
    horas = ap.detalle.get("horas_antelacion")
    return 0.0 if horas is None else max(0.0, float(horas))


def _peor_nivel(aportes: list[Aporte]) -> str | None:
    """El nivel del SMN mas alto entre los aportes que traen uno."""
    niveles = [
        ap.detalle.get("nivel") for ap in aportes if ap.detalle.get("nivel") in _ORDEN_NIVEL
    ]
    return max(niveles, key=lambda n: _ORDEN_NIVEL[n]) if niveles else None


def linajes_de_aporte(ap: Aporte) -> set[str]:
    """Un medio que reproduce un parte comparte la raíz de la publicación."""
    detalle = ap.detalle or {}
    if detalle.get("linaje"):
        return {str(detalle["linaje"])}
    raices = detalle.get("linajes") or fuentes_de_aporte(ap) or {ap.senal}
    alias = {"pna_web": "pna", "smn_cap": "smn_alertas"}
    return {alias.get(r, r) for r in raices}


def cantidad_roles_independientes(aportes: list[Aporte]) -> int:
    """Máximo de roles distintos que pueden justificarse con raíces distintas."""
    opciones: dict[str, set[str]] = {}
    for ap in aportes:
        if ap.rol and ap.valor > 0:
            opciones.setdefault(ap.rol, set()).update(linajes_de_aporte(ap))

    # A lo sumo pronóstico, observación y reporte. Una raíz se asigna a un
    # único rol aunque se republique con otra etiqueta.
    asignadas: dict[str, str] = {}

    def asignar(rol: str, vistas: set[str]) -> bool:
        for fuente in sorted(opciones[rol] - vistas):
            vistas.add(fuente)
            if fuente not in asignadas or asignar(asignadas[fuente], vistas):
                asignadas[fuente] = rol
                return True
        return False

    return sum(asignar(rol, set()) for rol in opciones)


def factor_corroboracion(
    fenomeno: str,
    roles: list[str],
    aportes: list[Aporte],
    cfg: dict,
) -> tuple[float, str, bool]:
    """(factor, motivo, corroborable) para un fenomeno con sus aportes.

    Tres situaciones y las tres dicen algo distinto:

    * **Mas de un rol independiente** (un pronostico y una observacion; un
      pronostico y el parte de una vialidad): factor > 1. Dos miradas distintas
      sobre el mismo fenomeno valen mas que una. **Solo si el fenomeno figura
      en `fenomenos_corroborables`**: ver abajo.
    * **Un solo rol, y es `pronostico`, y el fenomeno YA TENDRIA QUE ESTAR
      PASANDO**: factor < 1. Ahi el silencio de los demas canales es
      informacion: nadie en el terreno lo esta viendo.
    * **Todo lo demas**: 1.0. Un pronostico para mañana sin respaldo no se
      penaliza —todavia no paso nada que respaldar—, y un fenomeno sin canal
      capaz de corroborarlo tampoco, porque eso seria castigar la falta de un
      sensor que no tenemos.

    "Ya empezo" se mide sobre el aporte DOMINANTE (el que dio el maximo, o sea
    el que sostiene el numero), no sobre el mas temprano del grupo. Es un caso
    medido: el tramo 647 recibe cuatro alertas de nieve del SMN, la amarilla de
    hoy y la naranja de mañana. Con el criterio del mas temprano, la naranja de
    mañana quedaba penalizada porque la amarilla de hoy no tiene confirmacion
    —se castigaba una lectura por el silencio sobre OTRA—. La pregunta correcta
    es si la lectura que sostiene el numero ya deberia ser visible.
    """
    c = _correlacion(cfg).get("corroboracion") or {}
    corroborable = fenomeno in set(c.get("fenomenos_corroborables") or [])

    # El BONO tambien esta gateado por `fenomenos_corroborables`, no solo la
    # penalidad. `bloqueo` y `conflicto` estan fuera de esa lista porque el YAML
    # los declara "siempre reportes, no hay nada que respaldar" — pero desde que
    # `ROL_POR_NATURALEZA` deriva el rol de `naturaleza_ventana`, un corte en
    # curso (`observada` -> reporte) y un corte anunciado (`anunciada` ->
    # pronostico) sobre el mismo tramo dan DOS roles, y sin este gate el grupo se
    # llevaba x1,20 rotulado `corroborada_por_rol_independiente` por dos partes
    # de la MISMA vialidad sobre la misma obra. Eso no es corroboracion.
    # Medido al cerrarlo: 823 tramos con bloqueo activo, CERO con dos roles, o
    # sea que el gate no cambia ningun numero de hoy y cierra el agujero.
    extras = max(0, len(roles) - 1)
    if extras > 0:
        if not corroborable:
            # Motivo propio, no `rol_unico`: hay mas de un rol y decir lo
            # contrario seria mentir en la composicion que se publica.
            return 1.0, "roles_multiples_sin_canal_corroborador", False
        if aportes:
            extras = cantidad_roles_independientes(aportes) - 1
            if extras <= 0:
                return 1.0, "roles_con_mismo_linaje", True
        factor = float(c.get("factor_por_rol_extra", 1.0)) ** extras
        tope = float(c.get("factor_max", factor))
        return min(factor, tope), "corroborada_por_rol_independiente", corroborable

    if roles == ["pronostico"] and corroborable and aportes:
        dominante = max(aportes, key=lambda a: a.valor)
        antelacion = _antelacion_del_aporte(dominante)
        if antelacion <= float(c.get("antelacion_max_horas", 0)):
            return (
                float(c.get("factor_pronostico_sin_respaldo", 1.0)),
                "pronostico_en_curso_sin_respaldo",
                True,
            )
        return 1.0, "pronostico_todavia_no_empezado", True

    return 1.0, "rol_unico", corroborable


def _tope_modulacion(base: float, cfg: dict) -> float:
    """Lo que la señal sola mas la corroboracion podrian dar: `base x factor_max`.

    Es el techo que ningun modulador puede superar (v4). Se mide sobre la BASE
    del fenomeno y no sobre el valor ya corroborado, para que corroboracion y
    modulacion no se apilen: x1,20 x1,30 no puede dar mas que x1,40.
    """
    c = _correlacion(cfg).get("corroboracion") or {}
    return max(0.0, min(1.0, base * float(c.get("factor_max", 1.0))))


def _aplicar_moduladores_al_grupo(
    fenomeno: str,
    grupo: list[Aporte],
    base: float,
    valor: float,
    moduladores: list[Modulador],
    cfg: dict,
) -> tuple[float, dict]:
    """(valor modulado, rastro) para UN fenomeno. Ver el bloque `moduladores`.

    El rastro es lo que va a `amenazas.senales[fenomeno]`: cada modulador que
    hablaba de este fenomeno, actuara o no, con su factor y su motivo. Si un
    modulador actua y no queda rastro, la amenaza miente sobre de que esta
    hecha.
    """
    rastro: list[dict] = []
    factor_total = 1.0
    dominante = max(grupo, key=lambda a: a.valor) if grupo else None
    for m in moduladores:
        if fenomeno not in m.fenomenos:
            continue
        aplicado = bool(m.aplicado)
        motivo = m.motivo
        if (
            aplicado
            and m.omitir_si_dominante_confirmado
            and dominante is not None
            and dominante.detalle.get("confirmado_por_mecanismo")
        ):
            aplicado = False
            motivo = "confirmacion_ya_en_la_senal_dominante"
        if aplicado:
            factor_total *= float(m.factor)
        rastro.append(
            {
                "modulador": m.nombre,
                "fenomeno": fenomeno,
                "factor": round(float(m.factor), 4),
                "aplicado": aplicado,
                "motivo": motivo,
                # `tope_conjunto` viaja aca porque es lo que explica un
                # reescalado posterior (`escalado_por_tope_conjunto`).
                "tope_conjunto": m.tope_conjunto,
            }
            | dict(m.detalle)
        )
    if not rastro:
        return valor, {}

    modulado = valor * factor_total
    tope = _tope_modulacion(base, cfg)
    topeado = False
    if factor_total > 1.0 and modulado > tope:
        modulado = tope
        topeado = True
    modulado = max(0.0, min(1.0, modulado))
    return modulado, {
        "moduladores": rastro,
        "factor_modulacion": round(factor_total, 4),
        "aporte_sin_modular": round(valor, 4),
        "tope_modulacion": round(tope, 4),
        "topeado_por_modulacion": topeado,
    }


def _aplicar_topes_conjuntos(
    desglose: dict[str, dict],
    valores: dict[str, float],
    moduladores: list[Modulador],
) -> None:
    """Reescala en conjunto los fenomenos de un modulador con `tope_conjunto`.

    Es la segunda mitad de la trampa del puente: ademas de atenuar cada
    fenomeno hidrico, su noisy-OR no puede pasar del tope. Como el noisy-OR no
    es lineal se itera hasta entrar; converge en dos o tres pasos. Se
    reescala proporcionalmente para no volver arbitrario el orden entre
    fenomenos. Muta `valores` y anota en `desglose`.
    """
    for m in moduladores:
        if m.tope_conjunto is None or not m.aplicado:
            continue
        claves = [
            k for k, item in desglose.items()
            if item.get("fenomeno") in m.fenomenos
            and any(
                r.get("modulador") == m.nombre and r.get("aplicado")
                for r in item.get("moduladores") or []
            )
        ]
        if not claves:
            continue
        tope = float(m.tope_conjunto)
        acumulada = 1.0
        for _ in range(20):
            combinado = combinar_noisy_or([valores[k] for k in claves])
            if combinado <= tope:
                break
            escala = tope / combinado
            acumulada *= escala
            for k in claves:
                valores[k] *= escala
        if acumulada < 1.0:
            for k in claves:
                desglose[k]["escalado_por_tope_conjunto"] = round(acumulada, 4)
                desglose[k]["aporte"] = round(valores[k], 4)


@lru_cache(maxsize=8)
def _sombras_de(claves: tuple[str, ...]) -> frozenset[str]:
    return frozenset(claves)


def senales_en_sombra(cfg: dict) -> frozenset[str]:
    """Las senales declaradas `en_sombra` en el YAML: se guardan y no deciden."""
    corr = cfg.get("correlacion") or {}
    return _sombras_de(tuple(corr.get("senales_en_sombra") or ()))


def _techo_del_modelo(amenazas: list, cfg: dict) -> dict:
    """Hasta donde llego la INFERENCIA, sin contar los cierres forzados.

    Un cierre confirmado por autoridad entra con probabilidad 1,0 saltando el
    modelo: mezclarlo con lo inferido haria parecer que el motor llega a
    CRITICAL cuando en realidad lo esta relayando. Por eso se cuenta aparte.
    """
    propias = [a for a in amenazas if not a.forzada_por_cierre]
    if not propias:
        return {"n": 0, "techo": None, "warning": 0, "critical": 0}
    umbrales = (cfg or {}).get("umbrales", {})
    warning = float(umbrales.get("warning", 0.65))
    critical = float(umbrales.get("critical", 0.85))
    return {
        "n": len(propias),
        "techo": round(max(a.probabilidad for a in propias), 3),
        "warning": sum(1 for a in propias if a.probabilidad >= warning),
        "critical": sum(1 for a in propias if a.probabilidad >= critical),
    }


def combinar_aportes(
    aportes: list[Aporte],
    cfg: dict,
    moduladores: list[Modulador] | tuple[Modulador, ...] = (),
) -> tuple[float, dict]:
    """(probabilidad, desglose por fenomeno). El corazon de la v3 (+ v4).

    DENTRO de un fenomeno: MAXIMO x factor de corroboracion. No noisy-OR, porque
    dos señales del mismo fenomeno son la misma cosa medida dos veces y sumarlas
    como evidencia independiente infla el numero (caso medido: Calingasta).

    Despues (v4), y todavia dentro del fenomeno: x los MODULADORES que le
    hablan, con tope `base x factor_max` (`_aplicar_moduladores_al_grupo`), y
    el tope conjunto de los que lo declaran (`_aplicar_topes_conjuntos`).

    ENTRE fenomenos: noisy-OR, que es donde la independencia se defiende.

    Los aportes SIN fenomeno (tasa base, cierre confirmado, alertas de
    temperatura extrema) no entran a ninguna de las dos reglas nuevas: cada
    señal arma su propio grupo y adentro se combina con noisy-OR, exactamente
    como antes de la v3. Sin fenomeno no hay correlacion que argumentar, y
    tampoco modulador: los moduladores se declaran por fenomeno.

    El desglose que devuelve es el que se persiste en `amenazas.senales`: no se
    recalcula en otro lado justamente para que no pueda divergir del numero.
    """
    moduladores = list(moduladores or ())
    sombras = senales_en_sombra(cfg)
    grupos: dict[str, list[Aporte]] = {}
    for ap in aportes:
        # SEÑALES EN SOMBRA: se calculan y se PERSISTEN, pero no deciden.
        #
        # Van a su propio grupo (`<fenomeno>_sombra`) en vez de al del fenomeno,
        # por una razon concreta: dentro del grupo la combinacion es el MAXIMO, y
        # una senal en sombra metida ahi decidiria igual cada vez que fuera la
        # mas alta. Aparte, no puede.
        #
        # Existe para poder comparar una senal nueva contra la que ya decide,
        # sobre las MISMAS amenazas y sin cambiar lo que el tablero dice, hasta
        # tener evidencia escrita para encenderla. Es el camino que siguio
        # `rio_pronostico` (ver docs/validacion_rio_pronostico.md), pero hecho
        # explicito: antes habia que elegir entre no calcularla —y entonces no
        # hay con que comparar— o encenderla a ciegas.
        clave = ap.fenomeno or ap.senal
        if ap.senal in sombras:
            clave = f"{clave}_sombra"
        grupos.setdefault(clave, []).append(ap)

    desglose: dict[str, dict] = {}
    valores: dict[str, float] = {}
    for clave, grupo in grupos.items():
        fenomeno = grupo[0].fenomeno
        roles = sorted({ap.rol for ap in grupo if ap.rol})
        item: dict = {
            "fenomeno": fenomeno,
            "veces": len(grupo),
            "roles": roles,
            "senales": sorted({ap.senal for ap in grupo}),
            "detalles": [
                ap.detalle
                | {
                    "aporte": round(ap.valor, 4),
                    "senal": ap.senal,
                    "rol": ap.rol,
                    # La procedencia viaja PEGADA a cada lectura y no solo
                    # agregada arriba: dentro de un mismo fenomeno pueden
                    # convivir un umbral oficial y un peso propio (crecida:
                    # `rio_umbral` del INA y `caudal` de GloFAS), y el promedio
                    # de los dos no describe a ninguno.
                    "procedencia": ap.procedencia or {"clase": NO_DECLARADA},
                }
                for ap in grupo
            ],
            # Resumen del grupo, que es lo que lee la pantalla sin abrir el
            # detalle: la clase del aporte DOMINANTE (el que sostiene el numero
            # de este fenomeno) y el conjunto completo de clases presentes.
            "procedencia": {
                "clases": sorted(
                    {(ap.procedencia or {}).get("clase") or NO_DECLARADA for ap in grupo}
                ),
                "dominante": (
                    max(grupo, key=lambda a: a.valor).procedencia or {}
                ).get("clase")
                or NO_DECLARADA,
                "organismos": sorted(
                    {
                        (ap.procedencia or {}).get("organismo")
                        for ap in grupo
                        if (ap.procedencia or {}).get("organismo")
                    }
                ),
            },
        }
        if fenomeno is None:
            base = valor = combinar_noisy_or([ap.valor for ap in grupo])
            item |= {
                "base": round(base, 4),
                "aporte": round(valor, 4),
                "corroborada": False,
                "corroborable": False,
                "factor_corroboracion": 1.0,
                "motivo": "sin_fenomeno",
                "combinacion": "noisy_or",
            }
        else:
            base = max(ap.valor for ap in grupo)
            factor, motivo, corroborable = factor_corroboracion(fenomeno, roles, grupo, cfg)
            valor = max(0.0, min(1.0, base * factor))
            item |= {
                "base": round(base, 4),
                "aporte": round(valor, 4),
                "corroborada": motivo == "corroborada_por_rol_independiente",
                "corroborable": corroborable,
                "factor_corroboracion": round(factor, 4),
                "motivo": motivo,
                "combinacion": "maximo_x_corroboracion",
            }
            # v4: los moduladores, DESPUES de la corroboracion y con su tope.
            valor, rastro = _aplicar_moduladores_al_grupo(
                fenomeno, grupo, base, valor, moduladores, cfg
            )
            if rastro:
                item |= rastro | {"aporte": round(valor, 4)}
        nivel = _peor_nivel(grupo)
        if nivel is not None:
            item["nivel"] = nivel
        # Se combina el valor SIN redondear: el redondeo es para mostrar. Con el
        # valor redondeado la probabilidad final se movia ±0,001 sin que hubiera
        # cambiado ninguna evidencia.
        valores[clave] = valor
        desglose[clave] = item

    _aplicar_topes_conjuntos(desglose, valores, moduladores)
    # Las sombras salen de `valores` (no deciden) pero quedan en `desglose` (se
    # persisten). El orden importa: se sacan DESPUES de los topes conjuntos para
    # que el numero que se guarda sea el que la senal habria aportado de verdad,
    # y no uno calculado a medias.
    for clave in list(valores):
        if clave.endswith("_sombra"):
            desglose[clave]["en_sombra"] = True
            desglose[clave]["nota_sombra"] = (
                "Se calcula y se guarda, pero NO entra en la probabilidad. "
                "Existe para compararla contra la senal que hoy decide."
            )
            del valores[clave]
    return combinar_noisy_or(list(valores.values())), desglose


# ---------------------------------------------------------------------------
# MODULADORES (v4): resolucion de cada uno a partir del dato del tramo
# ---------------------------------------------------------------------------
# Ver el bloque `moduladores` del YAML. Aca solo esta la traduccion dato ->
# factor; que hace el factor lo decide `combinar_aportes`.


def _moduladores_cfg(cfg: dict) -> dict:
    return cfg.get("moduladores") or {}


def factor_por_puntos(
    valor: float | None,
    puntos: list,
    piso: float,
    techo: float,
    sin_dato: float = 1.0,
) -> float:
    """Lineal por tramos entre `puntos = [[x, factor], ...]`, saturada en los bordes.

    Fuera del primer y del ultimo punto NO se extrapola: se satura en el factor
    del borde (y ademas se acota a `piso`/`techo`). `None` devuelve `sin_dato`:
    nunca se supone saturacion por ausencia de informacion.
    """
    if valor is None:
        return float(sin_dato)
    pares = sorted((float(x), float(f)) for x, f in (puntos or []))
    if not pares:
        return float(sin_dato)
    x = float(valor)
    if x <= pares[0][0]:
        f = pares[0][1]
    elif x >= pares[-1][0]:
        f = pares[-1][1]
    else:
        f = pares[-1][1]
        for (x0, f0), (x1, f1) in zip(pares, pares[1:]):
            if x0 <= x <= x1:
                f = f0 if x1 == x0 else f0 + (f1 - f0) * (x - x0) / (x1 - x0)
                break
    return max(float(piso), min(float(techo), f))


def confirmacion_puente(
    eventos: list[dict], desde: datetime, hasta: datetime, ruta: str | None, tramo_id: int, cfg: dict
) -> dict | None:
    """Respaldo localizado de una afectación actual sobre el tramo con puente.

    El listado de fuentes del evento incluye versiones superadas. Sólo el
    parte individual puede acreditar el hecho. Un corte programado conserva
    su propia regla de cierre, sin certificar presencia de agua.
    """
    tipos = cfg.get("puentes", {}).get("tipos_confirmacion") or []
    autoridades = cfg.get("cierre_confirmado", {}).get("autoridades_viales") or []
    for e in eventos:
        p = e.get("parte_cierre")
        if not p or not p.get("id") or not e.get("id") or e.get("estado", "activo") != "activo":
            continue
        if p.get("tramo_id", tramo_id) != tramo_id:
            continue
        if e.get("tipo") not in tipos or abstencion_cierre(e, cfg):
            continue
        if p.get("tipo") != e["tipo"] or p.get("clave") not in autoridades:
            continue
        if p.get("event_id", e.get("id")) != e.get("id"):
            continue
        if not rutas_compatibles(e.get("ruta"), ruta) or not rutas_compatibles(p.get("ruta"), ruta):
            continue
        if any(f.get("naturaleza_ventana") == "anunciada" for f in (p, e)):
            continue
        if respaldo_en_ventana([p], e, desde, hasta):
            return {
                "event_id": e["id"], "observation_id": p["id"], "fuente": p["clave"],
                "tipo": p["tipo"], "raw_document_id": p.get("raw_document_id"),
            }
    return None


def modulador_puente(tiene_puente: bool, confirmado: bool, cfg: dict) -> Modulador | None:
    """La trampa del puente como modulador (v4). Ver `moduladores.puente`.

    `None` si el tramo no tiene puente: no hay nada que declarar. Con puente y
    CONFIRMACION de una autoridad vial se devuelve el modulador con
    `aplicado = False`, para que el desglose diga que el puente estaba y que la
    confirmacion lo levanto.
    """
    p = _moduladores_cfg(cfg).get("puente") or {}
    if not tiene_puente or not p:
        return None
    return Modulador(
        nombre="puente",
        fenomenos=tuple(p.get("fenomenos") or ("lluvia", "crecida")),
        factor=float(p.get("factor", 0.3)),
        tope_conjunto=(
            float(p["tope_conjunto"]) if p.get("tope_conjunto") is not None else None
        ),
        aplicado=not confirmado,
        motivo="confirmado_por_autoridad" if confirmado else None,
        detalle={"tiene_puente": True, "confirmado": bool(confirmado)},
    )


def modulador_antecedente(antecedente: dict | None, cfg: dict) -> Modulador | None:
    """Precipitacion antecedente de la CONAE (percentil del API) como modulador.

    `antecedente` viene de `_leer_antecedente_por_tramo`: {api_percentil,
    api_mm, fecha, dias_atraso, humedad_clase, agua_clase, ...}. `None` (sin
    fila para el tramo) devuelve `None`: no hay nada que declarar. Con fila
    pero sin percentil, o con dato viejo, el modulador existe con factor
    `sin_dato` (1,00) y lo dice: nunca se supone saturacion por ausencia.
    """
    a = _moduladores_cfg(cfg).get("precipitacion_antecedente") or {}
    if antecedente is None or not a:
        return None
    variable = str(a.get("variable", "api_percentil"))
    valor = antecedente.get(variable)
    atraso = antecedente.get("dias_atraso")
    motivo = None
    if valor is None:
        motivo = "sin_dato"
        factor = float(a.get("sin_dato", 1.0))
    elif atraso is not None and float(atraso) > float(a.get("dias_atraso_max", 3)):
        motivo = "dato_viejo"
        factor = float(a.get("sin_dato", 1.0))
    else:
        factor = factor_por_puntos(
            float(valor),
            a.get("puntos") or [],
            float(a.get("piso", 0.85)),
            float(a.get("techo", 1.30)),
            float(a.get("sin_dato", 1.0)),
        )
    return Modulador(
        nombre="precipitacion_antecedente",
        fenomenos=tuple(a.get("fenomenos") or ("lluvia", "crecida")),
        factor=factor,
        aplicado=motivo is None,
        motivo=motivo,
        detalle={
            "variable": variable,
            "valor": float(valor) if valor is not None else None,
            "api_mm": antecedente.get("api_mm"),
            "fecha": antecedente.get("fecha"),
            "dias_atraso": atraso,
            "humedad_clase": antecedente.get("humedad_clase"),
            "agua_clase": antecedente.get("agua_clase"),
            "organismo": "conae",
        },
    )


def modulador_humo(humo: dict | None, cfg: dict) -> Modulador | None:
    """Humo o polvo en suspension declarado por una estacion cerca del tramo.

    `humo` viene de `_leer_humo_por_tramo`: {estacion, estado_tiempo,
    mecanismo, distancia_km, medido_en, horas_desde_medicion}. Ver
    `moduladores.humo_observado` para por que esto NO reemplaza la
    confirmacion del foco y por que se abstiene cuando el dominante ya esta
    confirmado.
    """
    h = _moduladores_cfg(cfg).get("humo_observado") or {}
    if not humo or not h:
        return None
    return Modulador(
        nombre="humo_observado",
        fenomenos=tuple(h.get("fenomenos") or ("fuego",)),
        factor=float(h.get("factor", 1.25)),
        omitir_si_dominante_confirmado=bool(h.get("omitir_si_dominante_confirmado", True)),
        detalle=dict(humo) | {"organismo": "smn"},
    )


def resolver_moduladores(
    cfg: dict,
    *,
    tiene_puente: bool = False,
    confirmado: bool = False,
    antecedente: dict | None = None,
    humo: dict | None = None,
) -> list[Modulador]:
    """Todos los moduladores que le hablan a este tramo, actuen o no."""
    salida = [
        modulador_puente(tiene_puente, confirmado, cfg),
        modulador_antecedente(antecedente, cfg),
        modulador_humo(humo, cfg),
    ]
    return [m for m in salida if m is not None]


def rampa(valor: float | None, minimo: float, maximo: float, peso_max: float) -> float:
    """Rampa lineal: 0 hasta `minimo`, `peso_max` desde `maximo`."""
    if valor is None or maximo <= minimo:
        return 0.0
    if valor <= minimo:
        return 0.0
    if valor >= maximo:
        return peso_max
    return peso_max * (float(valor) - minimo) / (maximo - minimo)


def factor_frescura(horas: float | None, cfg: dict) -> float:
    """Decaimiento lineal por antiguedad del reporte, con piso."""
    ev = cfg.get("eventos", {})
    piso = float(ev.get("piso_frescura", 0.3))
    vida = float(ev.get("vida_media_horas", 24))
    if horas is None or vida <= 0:
        return 1.0
    if horas <= 0:
        return 1.0
    return max(piso, 1.0 - float(horas) / vida)


# ---------------------------------------------------------------------------
# PLAZO: cuanto se le cree a un pronostico segun cuanto falta para el fenomeno
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _escalones_de_plazo() -> list[tuple[float, str]]:
    """[(horas, probabilidad)] ordenado, de `umbrales_smn.yaml`.

    Los escalones (24 h alta, 48 h media, 72 h baja) NO se copian a
    `reglas_probabilidad.yaml`: son criterio oficial del SMN
    (`matriz_decision.probabilidad_por_plazo`, PreguntasFrecuentes.pdf preg. 1
    y 5) y viven en el archivo oficial. Lo nuestro es cuanto vale cada escalon.
    """
    tabla = (cargar_umbrales().get("matriz_decision") or {}).get("probabilidad_por_plazo") or {}
    escalones = [(float(str(k).rstrip("hH")), v) for k, v in tabla.items()]
    return sorted(escalones)


def probabilidad_por_plazo(horas_antelacion: float | None) -> str:
    """`alta` | `media` | `baja` segun cuanto falta para que empiece el fenomeno.

    Un pronostico para dentro de 3 h y uno para dentro de 3 dias no merecen el
    mismo credito. El SMN lo resuelve asi y nosotros usamos sus escalones.

    Mas alla del ultimo escalon el SMN directamente NO EMITE alerta. Nosotros no
    podemos no emitir (la ventana de 168 h existe y hay que decir algo), asi que
    se devuelve el escalon mas bajo publicado: la lectura conservadora.

    `None` (no sabemos cuando empieza) se trata como "ya empezo": es lo que hace
    el resto del motor con las ventanas abiertas, y bajarle el credito a un
    hecho por no traer fecha seria penalizar la ausencia de dato.
    """
    escalones = _escalones_de_plazo()
    if not escalones:
        return "alta"
    horas = 0.0 if horas_antelacion is None else max(0.0, float(horas_antelacion))
    for tope, probabilidad in escalones:
        if horas <= tope:
            return probabilidad
    return escalones[-1][1]


def nivel_por_plazo(nivel: str, horas_antelacion: float | None) -> str:
    """Degrada un nivel de intensidad segun la probabilidad de su plazo.

    Es la matriz probabilidad x intensidad del SMN (`matriz_decision.niveles`),
    aplicada tal cual: con probabilidad alta es la identidad, con probabilidad
    baja un rojo a 72 h se emite amarillo. El clasificador de
    `sources/smn/umbrales.py` responde "que intensidad tiene esto"; esta funcion
    responde "que color le corresponde dado cuando lo estamos viendo".
    """
    if nivel in (VERDE, VIOLETA) or nivel not in _INTENSIDAD_POR_NIVEL:
        # El violeta no tiene escala: no se degrada ni se sube.
        return nivel
    matriz = (cargar_umbrales().get("matriz_decision") or {}).get("niveles") or {}
    fila = matriz.get(probabilidad_por_plazo(horas_antelacion))
    if not fila:
        return nivel
    return fila.get(_INTENSIDAD_POR_NIVEL[nivel], nivel)


def horas_antelacion(momento: datetime | None, ahora: datetime) -> float:
    """Horas que faltan para `momento`. 0 si ya paso o si no se sabe."""
    if momento is None:
        return 0.0
    return max(0.0, (momento - ahora).total_seconds() / 3600.0)


def solape_horas(
    desde_a: datetime | None,
    hasta_a: datetime | None,
    desde_b: datetime,
    hasta_b: datetime,
) -> float:
    """Horas de solape entre dos ventanas. `None` = abierta por ese lado."""
    inicio = max(desde_a or desde_b, desde_b)
    fin = min(hasta_a or hasta_b, hasta_b)
    if fin <= inicio:
        return 0.0
    return (fin - inicio).total_seconds() / 3600.0


def factor_solape(
    ocurrido_desde: datetime | None,
    ocurrido_hasta: datetime | None,
    desde: datetime,
    hasta: datetime,
    cfg: dict,
) -> float:
    """Fraccion de la ventana de la amenaza cubierta por la del evento.

    Un evento sin `ocurrido_hasta` cubre toda la ventana (no sabemos cuando
    termina y `marcar_vencidos` es quien lo cierra). El piso evita que un evento
    que termina dentro de la primera hora desaparezca de la ventana de 24 h:
    sigue siendo informacion sobre el tramo.
    """
    total = (hasta - desde).total_seconds() / 3600.0
    if total <= 0:
        return 0.0
    horas = solape_horas(ocurrido_desde, ocurrido_hasta, desde, hasta)
    piso = float(cfg.get("eventos", {}).get("piso_solape", 0.5))
    return max(piso, min(1.0, horas / total))


#: Motivos por los que un cierre afirmado por autoridad NO fuerza CRITICAL en
#: un tramo (A-8). Vocabulario cerrado: viaja en `procedencia.cierres_no_forzados`
#: y en las metricas de la corrida, y una nota al pie libre no se puede contar.
ABSTENCION_GEOMETRIA_DISPERSA = "geometria_dispersa"
ABSTENCION_OBSERVACION_LEJOS = "observacion_lejos"
ABSTENCIONES_CIERRE = (
    ABSTENCION_GEOMETRIA_DISPERSA, ABSTENCION_OBSERVACION_LEJOS,
    "contradiccion", "revision_pendiente", "sin_parte_vigente",
)


def abstencion_cierre(evento: dict, cfg: dict) -> str | None:
    """Por que este evento, aunque afirme un cierre, NO puede forzar el tramo.

    `None` = no hay motivo de abstencion (la decision sigue por las reglas de
    `es_cierre_confirmado`). Se separa de esa funcion para que `evaluar_tramo`
    pueda DECLARAR la abstencion en la amenaza —un CRITICAL que no se forzo por
    una guarda tiene que poder auditarse— sin duplicar la regla.

    La corrida exige un parte vigente localizado, sin contradicción ni
    revisión pendiente. Además conserva las guardas geométricas originales:

    * `geometria_dispersa`: evento SIN `ruta` cuya geometria abarca mas de
      `cierre_confirmado.extension_maxima_km` (diagonal de la caja). Un paso
      fronterizo es un punto, o dos puntos a pocos km (lado AR y lado CL); un
      `MultiPoint` de 2.934 km es la dedup fusionando pasos distintos, y un
      bloqueo duro no puede salir de un registro incoherente. El evento sigue
      entrando al calculo normal con el peso de `frontera_cerrada`. Con `ruta`
      la guarda no aplica: ahi ya decide `rutas_compatibles`.
    * `observacion_lejos`: el evento tiene observaciones de autoridad que
      afirman el cierre CON geometria, y ninguna esta a menos del radio de
      match de ESTE tramo (`cierre_localizado` = False, lo resuelve
      `leer_partes_cierre` para cada par evento y tramo). La afirmacion se
      hizo en un lugar; fuerza ahi y no en el resto del footprint. `None` en
      esa clave significa "no hay nada que localizar" y no abstiene.
    """
    cc = cfg.get("cierre_confirmado", {})
    extension = evento.get("extension_km")
    maxima = float(cc.get("extension_maxima_km", 50))
    if evento.get("ruta") is None and extension is not None and extension > maxima:
        return ABSTENCION_GEOMETRIA_DISPERSA
    if evento.get("cierre_localizado") is False:
        return ABSTENCION_OBSERVACION_LEJOS
    if evento.get("contradicciones") or evento.get("estado") == "dudoso":
        return "contradiccion"
    if evento.get("revision_pendiente"):
        return "revision_pendiente"
    if evento.get("naturaleza_ventana") == "pronosticada":
        return "sin_parte_vigente"
    if "parte_cierre" in evento:
        parte = evento["parte_cierre"]
        if not parte or parte.get("naturaleza_ventana") == "pronosticada":
            return "sin_parte_vigente"
    return None


def localizacion_de_cierre(
    event_id: int,
    tramo_id: int,
    metodo: str,
    pares: set[tuple[int, int]],
    eventos_con_afirmacion: set[int],
) -> bool | None:
    """Valor de `cierre_localizado` para ESTE par evento x tramo.

    Es una propiedad del PAR y no del evento: el mismo `MultiPoint` de pasos
    esta localizado sobre el tramo del paso que lo reporto y no sobre los otros.

    Tres valores y los tres significan cosas distintas:
      * `None`  — no hay nada que localizar. O el evento no tiene ninguna
        observacion de autoridad con geometria que afirme el cierre (nada contra
        que medir), o el par entro por PROGRESIVA (`km` / `geom+km`), que ya es
        una localizacion: la ruta y el km del evento contra la ruta y el km del
        tramo. Exigirle ademas cercania al punto de la observacion rechazaria un
        corte reportado "del km 100 al 150" en todos los tramos lejos del punto.
      * `True`  — alguna observacion que afirma el cierre esta a menos del radio
        de match de este tramo.
      * `False` — las hay, y ninguna llega. Es la unica que abstiene.
    """
    if event_id not in eventos_con_afirmacion:
        return None
    if metodo != "geom":
        return None
    return (event_id, tramo_id) in pares


def _afirma_cierre(evento: dict, desde: datetime, hasta: datetime, cfg: dict) -> bool:
    """Si el evento AFIRMA un cierre, mirando SOLO al evento y a la ventana.

    Autoridad con potestad + tipo que cierra + solape con la ventana evaluada.
    No mira el tramo: eso lo deciden `rutas_compatibles` y `abstencion_cierre`.
    Esta separado justamente por eso — sin el, no se podrian CONTAR las
    abstenciones, porque un evento que ni siquiera afirma un cierre no se
    abstuvo de nada y no tiene por que aparecer declarado en la amenaza.
    """
    cc = cfg.get("cierre_confirmado", {})
    fuentes = set(evento.get("fuentes") or [])
    tipo = evento.get("tipo")

    viales = set(cc.get("autoridades_viales") or [])
    frontera = set(cc.get("autoridades_frontera") or [])
    tipos_vial = set(cc.get("tipos_cierre_vial") or [])
    tipos_frontera = set(cc.get("tipos_cierre_frontera") or [])

    afirma = (tipo in tipos_vial and fuentes & viales) or (
        tipo in tipos_frontera and fuentes & (frontera | viales)
    )
    if not afirma:
        return False

    if cc.get("exigir_solape_ventana", True):
        # Un cierre anunciado para dentro de tres dias no fuerza CRITICAL en la
        # ventana de 6 h.
        if (
            solape_horas(
                evento.get("ocurrido_desde"), evento.get("ocurrido_hasta"), desde, hasta
            )
            <= 0
        ):
            return False
    return True


def abstenciones_de_cierre(
    eventos: list[dict],
    desde: datetime,
    hasta: datetime,
    cfg: dict,
    ruta_tramo: str | None = None,
) -> list[dict]:
    """Eventos que AFIRMAN un cierre sobre este tramo y aun asi no lo forzaron.

    Es la mitad que hay que publicar: una amenaza que dejo de ser CRITICAL
    porque una guarda se interpuso no puede parecer una amenaza que nunca tuvo
    un cierre encima. Viaja en `procedencia.cierres_no_forzados` de la amenaza y
    se cuenta por motivo en las metricas de la corrida (vocabulario cerrado,
    `ABSTENCIONES_CIERRE`).

    La incompatibilidad de ruta no entra: no es una
    abstencion sino la afirmacion de que el cierre es de OTRA via, ya declarada
    en el YAML desde antes y sin caso ambiguo que auditar.
    """
    cc = cfg.get("cierre_confirmado", {})
    exigir_ruta = cc.get("exigir_ruta_compatible", True)
    fuera: list[dict] = []
    for evento in eventos:
        motivo = abstencion_cierre(evento, cfg)
        if motivo is None:
            continue
        if exigir_ruta and not rutas_compatibles(evento.get("ruta"), ruta_tramo):
            continue
        if not _afirma_cierre(evento, desde, hasta, cfg):
            continue
        fuera.append(
            {
                "event_id": evento.get("id"),
                "motivo": motivo,
                "tipo": evento.get("tipo"),
                "ruta": evento.get("ruta"),
                "localidad": evento.get("localidad"),
                "extension_km": (
                    round(float(evento["extension_km"]), 1)
                    if evento.get("extension_km") is not None
                    else None
                ),
                "metodo_match": evento.get("metodo_match"),
                "fuentes": sorted(set(evento.get("fuentes") or [])),
            }
        )
    return fuera


def es_cierre_confirmado(
    evento: dict,
    desde: datetime,
    hasta: datetime,
    cfg: dict,
    ruta_tramo: str | None = None,
) -> bool:
    """True si una autoridad con potestad de cerrar afirma que esta cerrado.

    Bloqueo duro: se evalua ANTES del calculo y lo cortocircuita. Un hecho
    reportado por quien tiene la potestad de cerrar la ruta no se discute con
    una probabilidad.

    Con una excepcion medida: el bloqueo exige que la ruta del evento sea
    COMPATIBLE con la del tramo. El match geometrico a 2 km agarra tambien la
    ruta que cruza o corre en paralelo, y sobre los datos reales el 35% de los
    bloqueos duros caia sobre un tramo de otra ruta (un corte en la RN144
    marcando CRITICAL un tramo de la RN143 que pasa cerca). Un bloqueo que
    saltea el modelo tiene que estar bien localizado; el evento igual entra al
    calculo normal con su peso de `corte_total`, que es alto.

    Y dos guardas mas del mismo espiritu, para cuando `ruta` es NULL y
    `rutas_compatibles` no puede decir nada (los pasos fronterizos): ver
    `abstencion_cierre`. Las lee del propio dict del evento (`extension_km`,
    `cierre_localizado`), que llena `calcular_amenazas`; un evento armado a
    mano sin esas claves se comporta como antes.
    """
    cc = cfg.get("cierre_confirmado", {})
    if cc.get("exigir_ruta_compatible", True) and not rutas_compatibles(
        evento.get("ruta"), ruta_tramo
    ):
        return False
    if abstencion_cierre(evento, cfg) is not None:
        return False
    return _afirma_cierre(evento, desde, hasta, cfg)


def aporte_evento(
    evento: dict,
    desde: datetime,
    hasta: datetime,
    cfg: dict,
    ahora: datetime,
    ruta_tramo: str | None = None,
) -> Aporte | None:
    """Aporte de UN evento reportado sobre el tramo.

    peso_del_tipo x confianza x frescura x solape x naturaleza [x probabilidad]

    La `confianza` entra como factor porque responde a otra pregunta que el
    peso: el peso dice cuanto corta ese tipo de hecho, la confianza cuanto le
    creemos a que el hecho sea cierto. P(corta) = P(es cierto) x P(corta | cierto).
    """
    ev = cfg.get("eventos", {})
    smn = cfg.get("alertas_smn", {})
    tipo = evento.get("tipo") or "otro"
    fuentes = set(evento.get("fuentes") or [])

    # Ventana del evento fuera de la ventana de la amenaza: no aporta nada.
    if solape_horas(evento.get("ocurrido_desde"), evento.get("ocurrido_hasta"), desde, hasta) <= 0:
        # Sin ventana informada (`ocurrido_desde` NULL) el solape da la ventana
        # completa, asi que llegar aca significa que el evento ya termino o
        # todavia no empieza.
        return None

    antelacion = horas_antelacion(evento.get("ocurrido_desde"), ahora)

    # La fuente de la señal `alerta_smn`, MÁS su respaldo público.
    #
    # `smn_alertas` entra por el portal del MinSeg con la credencial SINAME y es
    # la señal más grande del motor. Si esa credencial se corta, hasta hoy la
    # señal **desaparecía**: el evento del SMN seguía llegando por `smn_cap`
    # —feed CAP público, CC BY 4.0— pero entraba como un `evento_*` cualquiera,
    # con el peso genérico del tipo en vez del peso por NIVEL del SMN.
    #
    # Con el respaldo, el mismo aviso conserva su tratamiento venga por donde
    # venga. No es la migración (esa decisión sigue abierta, ver
    # `cli.py smn comparar`): es que el corte degrade en vez de romper.
    #
    # **Que los dos aporten a la vez es seguro, y está verificado en el código
    # de al lado**: dentro de un fenómeno, `base = max(ap.valor ...)` —no suma,
    # así que el mismo aviso por dos canales no infla nada— y `roles` es un
    # `set`, así que los dos `pronostico` colapsan en uno y no hay bono de
    # corroboración. Además `smn_cap` declara `linaje_raiz = 'smn_alertas'`.
    #
    # Y la decodificación de severidad sirve para los dos: medido el 2026-08-18,
    # las dos fuentes usan el mismo vocabulario (`media`, `alta`), que es lo que
    # `severidad_a_nivel` traduce a amarillo/naranja.
    claves_smn = {smn.get("fuente", "smn_alertas")}
    respaldo = smn.get("fuente_respaldo")
    if respaldo:
        claves_smn.add(respaldo)
    nivel_smn = None
    fenomeno_smn = None
    if claves_smn & fuentes:
        # La `severidad` de un evento de smn_alertas ES el nivel del SMN
        # codificado al entrar (`sources/smn/fuente.COLORES`). Se decodifica y
        # el peso sale de la MISMA tabla `peso_por_nivel` que usa la señal de
        # clima. Antes habia un `peso_por_severidad` paralelo: dos veces el
        # mismo criterio con numeros distintos.
        severidad = evento.get("severidad") or ""
        nivel_smn = (smn.get("severidad_a_nivel") or {}).get(severidad)
        fenomeno_smn = (smn.get("tipo_a_fenomeno") or {}).get(tipo, "otro")
        escala = (cfg.get("peso_por_nivel") or {}).get(fenomeno_smn) or {}
        peso = float(escala.get(nivel_smn, smn.get("peso_por_defecto", 0.05)))
        senal = "alerta_smn"
        # El fenomeno de la alerta sale de `tipo_a_fenomeno`, que es la misma
        # tabla que elige la columna de `peso_por_nivel`: no hay dos criterios.
        # `otro` (temperaturas extremas) NO es un fenomeno vial y queda en None.
        fenomeno_aporte = fenomeno_smn if fenomeno_smn in FENOMENOS else None
        # El rol lo sigue decidiendo la VENTANA del evento, no la fuente.
        #
        # Esta rama antes forzaba `pronostico` para todo lo que entrara por
        # `smn_alertas`, y daba igual porque esa capa sólo publica pronósticos.
        # Al sumar `smn_cap` como respaldo dejó de dar igual: un CAP puede venir
        # con `naturaleza_ventana = 'observada'`, y forzarlo a `pronostico`
        # deshacía en silencio el arreglo de `ROL_POR_NATURALEZA` — el mismo que
        # sacó del motor 28.098 filas de corroboración inventada.
        #
        # Se usa EXACTAMENTE la misma tabla que la rama de abajo, incluido su
        # `None` para `desconocida`. Un default a `pronostico` habría deshecho
        # la otra mitad del arreglo de ayer: **un evento que no dice cuándo pasa
        # no puede ser el segundo ojo de nadie**, y darle rol lo habilita a
        # corroborar. Medido antes de sacarlo: las dos fuentes del SMN declaran
        # SIEMPRE su ventana (4.124 y 157 eventos, ninguno `desconocida`), así
        # que el default no cubría ningún caso real y sólo abría el agujero.
        rol = ROL_POR_NATURALEZA.get(str(evento.get("naturaleza_ventana") or ""))
    else:
        peso = float((ev.get("peso_por_tipo") or {}).get(tipo, ev.get("peso_por_defecto", 0.05)))
        senal = f"evento_{tipo}"
        # El TIPO manda; la fuente solo responde cuando el tipo no dice nada
        # (`otro`). Ver `fenomeno_de_fuente_evento`: es el camino por el que un
        # incendio del SNMF llega al fenomeno `fuego` sin inventar un enum.
        fenomeno_aporte = fenomeno_de_tipo_evento(tipo, cfg) or fenomeno_de_fuente_evento(
            fuentes, cfg
        )
        # EL ROL SALE DE LA NATURALEZA DE LA VENTANA, no es una constante.
        #
        # Hasta el 2026-08-17 acá decía `rol = "reporte"` fijo, con el comentario
        # "un evento es siempre un REPORTE: alguien en el terreno afirma que esta
        # pasando. Es el rol que puede corroborar un pronostico meteorologico" —
        # que describe exactamente por qué la constante hacía daño.
        #
        # Un aviso del SMN (`smn_cap`, `smn_acp`) o del SHN **es un pronóstico**:
        # el propio evento lo dice en `naturaleza_ventana`. Tratarlo como reporte
        # inventaba corroboración entre roles, que es **el único camino donde
        # corroborar SUBE la probabilidad** y la exigencia que deja pasar un WATCH
        # a alerta (`alertas.pasa_exigencias`). Medido antes de arreglarlo: 28.098
        # filas de evidencia con `rol='reporte'` (el 41,9 % del total) salían de
        # eventos `pronosticada`, y la PRIMERA señal alta que el motor produjo por
        # cálculo propio —0,960 sobre RP190— estaba marcada "corroborada por rol
        # independiente" con sus dos roles siendo pronósticos de nieve:
        # Open-Meteo y el aviso CAP del SMN. Nadie había mirado la ruta.
        #
        # Por qué NO se creó un rol nuevo para "pronóstico oficial": el YAML ya
        # trata `alerta_smn` (autoridad) y `clima_nieve` (modelo) los dos como
        # `pronostico`, y la distinción autoridad-vs-modelo vive en el otro eje,
        # `procedencia`/`calibracion`, que el propio archivo documenta como "SON
        # DOS EJES, NO UNO". Además `roles` es un `set`: dos señales `pronostico`
        # colapsan solas y dejan de corroborarse entre sí, que es justo lo que
        # faltaba.
        #
        # `desconocida` va a `None`, no a `reporte` ni a `pronostico`. Son 1.106
        # filas de partes de vialidades (`vialidad_nacional`, `rutas_ra`,
        # `vialidad_cordoba`) sobre cortes en curso, con el campo simplemente sin
        # setear en la extracción: son reportes reales con un dato vacío. Mapearlas
        # a pronóstico sería inventar en la dirección contraria, y dejarlas como
        # reporte pleno es el mismo error en chico —"no sabemos" tratado como
        # "sabemos que es un hecho"—. Con `None` el aporte sigue sumando al máximo
        # del fenómeno pero no cuenta para `roles`: ni corrobora ni puede ser
        # corroborado por algo que no sabemos qué es. Mismo patrón que
        # `prior_crecida`. Medido: 0 cambios de estado hoy.
        rol = ROL_POR_NATURALEZA.get(
            evento.get("naturaleza_ventana") or "desconocida", None
        )

    confianza = float(evento.get("confianza") or 0.0)
    horas = None
    ultima = evento.get("ultima_actualizacion")
    if ultima is not None:
        horas = (ahora - ultima).total_seconds() / 3600.0
    frescura = factor_frescura(horas, cfg)
    solape = factor_solape(
        evento.get("ocurrido_desde"), evento.get("ocurrido_hasta"), desde, hasta, cfg
    )
    naturaleza = evento.get("naturaleza_ventana") or "desconocida"
    # `pronosticada` no es un numero plano: depende de la antelacion, con los
    # escalones del SMN. El resto de las naturalezas si son escalares (una
    # ventana observada ya paso: no hay plazo que ponderar).
    crudo_nat = (ev.get("factor_naturaleza") or {}).get(naturaleza, 1.0)
    if isinstance(crudo_nat, dict):
        plazo = probabilidad_por_plazo(antelacion)
        f_nat = float(crudo_nat.get(plazo, min(float(v) for v in crudo_nat.values())))
    else:
        plazo = None
        f_nat = float(crudo_nat)

    valor = peso * confianza * frescura * solape * f_nat

    # El match geometrico a 2 km no distingue la ruta cortada de la que pasa al
    # lado. Se atenua fuerte en vez de descartar: el cruce mismo puede estar
    # bloqueado y el desvio le cae encima, pero afirmar el corte seria inventar.
    f_ruta = 1.0
    if not rutas_compatibles(evento.get("ruta"), ruta_tramo):
        f_ruta = float(ev.get("factor_ruta_incompatible", 0.25))
        valor *= f_ruta

    detalle = {
        "event_id": evento.get("id"),
        "revisado_en": evento.get("revisado_en"),
        "tipo": tipo,
        "ruta": evento.get("ruta"),
        "fuentes": sorted(fuentes),
        "linajes": sorted(evento.get("linajes") or fuentes),
        "peso_tipo": round(peso, 4),
        "confianza": round(confianza, 4),
        "frescura": round(frescura, 4),
        "solape": round(solape, 4),
        "naturaleza": naturaleza,
        "metodo_match": evento.get("metodo_match"),
    }
    if plazo is not None:
        detalle["horas_antelacion"] = round(antelacion, 1)
        detalle["probabilidad_plazo"] = plazo
        detalle["factor_naturaleza"] = round(f_nat, 4)
    if nivel_smn is not None or senal == "alerta_smn":
        detalle["nivel_smn"] = nivel_smn
        detalle["fenomeno"] = fenomeno_smn
    if f_ruta != 1.0:
        detalle["ruta_incompatible"] = True
        detalle["factor_ruta"] = f_ruta
        detalle["ruta_tramo"] = ruta_tramo

    prob = evento.get("probabilidad_ocurrencia")
    if ev.get("usar_probabilidad_ocurrencia", True) and prob is not None:
        # NULL no es 0 ni 1: es ausencia de informacion y no aplica factor.
        valor *= float(prob)
        detalle["probabilidad_ocurrencia"] = float(prob)

    if evento.get("revision_pendiente"):
        detalle["revision_pendiente"] = True
    if evento.get("contradicciones"):
        # La penalidad ya viene aplicada dentro de `confianza`; se anota para que
        # la amenaza no esconda que hay fuentes discrepando.
        detalle["contradicha"] = True

    # `contradicha` dice que HAY desacuerdo; `estado_evento` dice de que lado
    # esta este evento. Un `dudoso` es el lado NO oficial de esa disputa (ver
    # `ESTADOS_QUE_ALIMENTAN` y `dedup.estado_por_contradiccion`) y sigue
    # alimentando el motor con la confianza ya penalizada: pesa poco, pero
    # entra. Se anota EN EL DETALLE, congelado con el resto del aporte, y no se
    # deja librado al `estado` que el evento tenga el dia que alguien mire la
    # pantalla: la pregunta es con que lo calculamos, no como esta hoy. Solo se
    # escribe cuando no es `activo`, para no ensuciar el desglose de los miles
    # de aportes normales.
    estado_evento = evento.get("estado")
    if estado_evento and estado_evento != "activo":
        detalle["estado_evento"] = estado_evento

    obs = evento.get("observaciones") or []
    if obs:
        detalle["observation_ids"] = obs

    return Aporte(
        senal=senal,
        valor=max(0.0, min(1.0, valor)),
        detalle=detalle,
        event_id=evento.get("id"),
        observation_id=evento.get("ultima_observacion"),
        fenomeno=fenomeno_aporte,
        rol=rol,
    )


def _escala_umbral(
    fenomeno: str,
    region: str | None,
    altitud: str,
    *,
    variable: str | None = None,
    horas: int = 12,
) -> dict:
    """La fila de `umbrales_smn.yaml` contra la que se comparo la magnitud.

    SOLO PARA LA EVIDENCIA: quien decide el nivel es `clasificar()`, que no se
    reimplementa aca. Esto devuelve la misma escala que `clasificar()` consulto,
    para que la amenaza pueda mostrar contra que numeros se midio y no solo el
    color que salio.
    """
    tabla = cargar_umbrales()
    if fenomeno == "lluvia":
        return dict((tabla["lluvia"].get(region) or {}).get(f"{horas}h") or {})
    if fenomeno == "viento":
        return dict(tabla["viento"][perfil_viento(region, altitud, tabla)].get(variable) or {})
    if fenomeno == "nieve":
        return dict(tabla["nieve"][perfil_nieve(region, altitud, tabla)].get(variable) or {})
    return {}


def _base_umbral(fenomeno: str, region: str | None, altitud: str = "llanura") -> str:
    """Estatus epistemico del umbral que se aplico. NO es decorativo.

    Umbrales.pdf pag. 5: los umbrales de lluvia de la Patagonia salieron de un
    estudio de impacto (Anaya y otros, 2020); los del resto del pais son
    PERCENTIL CLIMATOLOGICO. Un naranja del NEA dice "llovio mas que casi
    nunca"; uno de Chubut dice "hubo consecuencias". No son la misma afirmacion
    y el motor no puede borrar la diferencia al convertirlos en un numero.

    El PDF declara la base SOLO para lluvia. Para viento, nieve y advertencias
    no dice de donde salen los umbrales, y eso se lee del propio
    `umbrales_smn.yaml` como `no_declarada` en vez de suponerlo aca: inventar la
    procedencia seria peor que no tenerla, y hardcodearla en este archivo
    significaria que el dia que el SMN la publique haya que tocar codigo.

    La fila es distinta segun el fenomeno porque el SMN indexa distinto: lluvia
    por REGION, viento y nieve por PERFIL (que sale de region + altitud).
    """
    tabla = cargar_umbrales()
    if fenomeno == "lluvia":
        fila = tabla["lluvia"].get(region) or {}
    elif fenomeno == "viento":
        fila = tabla["viento"].get(perfil_viento(region, altitud, tabla)) or {}
    elif fenomeno == "nieve":
        fila = tabla["nieve"].get(perfil_nieve(region, altitud, tabla)) or {}
    elif fenomeno == "visibilidad":
        fila = tabla.get("advertencias") or {}
    else:
        return "no_declarada"
    return fila.get("base") or "no_declarada"


# ---------------------------------------------------------------------------
# PROCEDENCIA: de que esta hecho el numero
# ---------------------------------------------------------------------------
# Ver el bloque `procedencia` de reglas_probabilidad.yaml, que es donde vive la
# argumentacion. Aca solo esta la resolucion.
#
# ⚠️ SON DOS EJES Y ESTE VOCABULARIO DESCRIBE UNO SOLO: **el umbral**, o sea
# quien puso el corte que decide el nivel. El otro eje —quien puso la traduccion
# de ese nivel a P(tramo no transitable)— hoy es siempre nuestro y siempre sin
# calibrar, y viaja aparte en `peso_global`. Ninguna señal del motor esta
# calibrada de punta a punta, ni siquiera la lluvia patagonica.

#: Vocabulario CERRADO. Tiene que coincidir con `procedencia.vocabulario` del
#: YAML y con el CHECK de `amenaza_evidencia.calibracion` (migracion 061). Los
#: tres los compara `tests/test_procedencia.py`: si divergen, se cae.
CALIBRACIONES = (
    "umbral_oficial_calibrado_impacto",
    "umbral_oficial_climatologico",
    "umbral_oficial_operativo",
    "umbral_oficial_sin_base_declarada",
    "afirmacion_de_autoridad",
    "juicio_propio_sin_calibrar",
    "no_declarada",
)

#: El default. NUNCA se asume calibrada: se asume que nadie lo dijo.
NO_DECLARADA = "no_declarada"

#: De que esta hecha una amenaza entera. Mismo criterio de vocabulario cerrado.
COMPOSICIONES = (
    "con_senal_sin_declarar",
    "solo_origen_oficial",
    "mixta",
    "solo_juicio_propio",
)


def _proc(cfg: dict) -> dict:
    return cfg.get("procedencia") or {}


def clase_es_oficial(clase: str, cfg: dict) -> bool:
    """True si el corte lo puso un organismo. Sale del YAML, no de una lista aca."""
    return bool(((_proc(cfg).get("vocabulario") or {}).get(clase) or {}).get("oficial"))


def procedencia_de_senal(senal: str, cfg: dict, zona: dict | None = None) -> dict:
    """De que esta hecha ESTA señal, con su clase del vocabulario cerrado.

    Devuelve siempre un dict con al menos `clase`, `oficial` y `peso`. Cuando la
    señal no esta declarada en ningun lado, `clase` es `no_declarada`: es el
    unico default honesto y es el que hace que olvidarse sea VISIBLE.

    La resolucion tiene tres caminos, en este orden:

    1. `por_senal[senal].base_desde` — la clase DEPENDE DEL TRAMO. Es el caso de
       las tres señales de clima: el mismo `clima_lluvia` es
       `umbral_oficial_calibrado_impacto` en Chubut y
       `umbral_oficial_climatologico` en el NEA, porque el SMN calibro contra
       impacto solo en la Patagonia. Esa es exactamente la distincion que hasta
       hoy se perdia al convertir las dos cosas en un numero.
    2. `por_senal[senal].clase` — fija.
    3. `por_familia` por prefijo (`evento_`), porque agregar un `tipo_evento`
       obliga a agregarle un peso nuestro y ese peso es nuestro por construccion.

    Sin region no se puede resolver el camino 1: se devuelve `no_declarada` y NO
    se cae en el escalon oficial mas alto. Un tramo sin zona es un tramo sobre el
    que no sabemos con que umbral se lo midio, igual que `clasificar()` levanta
    `SinUmbral` en vez de devolver verde.
    """
    p = _proc(cfg)
    fila = dict((p.get("por_senal") or {}).get(senal) or {})
    if not fila:
        for prefijo, familia in (p.get("por_familia") or {}).items():
            if senal.startswith(str(prefijo)):
                fila = dict(familia or {})
                fila["familia"] = prefijo
                break

    clase = fila.get("clase")
    base = None
    if not clase and fila.get("base_desde"):
        zona = zona or {}
        region = zona.get("region")
        fenomeno = str(fila["base_desde"])
        # `advertencias` no depende de la region; el resto si.
        if region or fenomeno == "advertencias":
            base = _base_umbral(
                "visibilidad" if fenomeno == "advertencias" else fenomeno,
                region,
                zona.get("altitud") or "llanura",
            )
            clase = (p.get("base_a_clase") or {}).get(base)

    if clase not in CALIBRACIONES:
        clase = str(p.get("clase_por_defecto") or NO_DECLARADA)
    if clase not in CALIBRACIONES:
        clase = NO_DECLARADA

    salida = {
        "clase": clase,
        "oficial": clase_es_oficial(clase, cfg),
        # El segundo eje. Va en CADA señal y no solo en la amenaza a proposito:
        # es lo que impide leer `umbral_oficial_calibrado_impacto` como "numero
        # calibrado". El umbral es del organismo; el peso, nuestro y sin ajustar.
        "peso": str(p.get("peso_global") or "juicio_propio_sin_calibrar"),
        "declarada": clase != NO_DECLARADA,
    }
    for clave in ("organismo", "referencia", "nota", "familia"):
        if fila.get(clave):
            salida[clave] = fila[clave]
    if base:
        salida["base_declarada"] = base
    return salida


def anotar_procedencias(
    aportes: list[Aporte], cfg: dict, zona: dict | None = None
) -> list[Aporte]:
    """Le cuelga a cada aporte su procedencia. Un solo lugar, a proposito.

    Se resuelve aca y no en cada constructor de `Aporte` por dos razones: el
    camino `base_desde` necesita la zona del tramo (que los constructores de
    eventos no reciben) y, sobre todo, porque un solo punto de resolucion es lo
    que permite que la regla "sin declarar ⇒ visible" no tenga excepciones.
    """
    for ap in aportes:
        ap.procedencia = procedencia_de_senal(ap.senal, cfg, zona)
    return aportes


# ---------------------------------------------------------------------------
# DISTANCIA: una lectura lejana vale menos, igual que una vieja
# ---------------------------------------------------------------------------
#
# EL AGUJERO QUE TAPA
# Hasta hoy el aporte decaia con el TIEMPO (`factor_frescura`) y no con la
# DISTANCIA. O sea: una lectura de hace 12 h valia la mitad, pero una estacion a
# 14,9 km valia lo MISMO que una sobre la calzada. Las dos son la misma clase de
# incertidumbre y no habia razon para tratarlas distinto; simplemente no estaba.
#
# La consecuencia se ve en la escopeta: cada estacion de rio marca por igual
# todo lo que tenga a 15 km, cada foco de calor todo lo que tenga a 20 km, y el
# tramo que esta al lado del instrumento no se distingue del que esta en el
# borde del radio. Con el umbral de WATCH en 0,40, eso es la diferencia entre
# avisar sobre 3 tramos o sobre 15.
#
# QUE HACE Y QUE NO
# El radio NO se toca: seguir viendo hasta 15 o 20 km es correcto, lo que estaba
# mal era que todos valieran igual adentro. Y no se descarta nada: el piso
# garantiza que un tramo en el borde siga aportando, porque el instrumento
# efectivamente informa sobre el.
#
# POR QUE UNA PASADA CENTRAL Y NO EN CADA `aporte_*`
# Misma razon que `anotar_procedencias` (ver ahi): un solo punto de resolucion
# es lo que hace que la regla no tenga excepciones. Hay diez constructores de
# aporte y agregar el factor en cada uno garantiza que el proximo se olvide.
#
# POR QUE NO SE APLICA A LAS SENALES DE CELDA
# `clima_lluvia` y `clima_nieve` salen de una celda de 0,35 grados, no de un
# punto: la "distancia a la celda" no es la misma magnitud que la distancia a un
# pluviometro, y atenuar por ella castigaria a un tramo por estar lejos del
# CENTRO de un area que lo contiene entera. Ese caso lo resuelve la elevacion
# (migracion 131), que es la variable que de verdad separa un tramo de otro
# adentro de una misma celda de montana.
#
# POR QUE NO SE APLICA A LOS EVENTOS
# No hace falta excluirlos: sus aportes no traen `distancia_km`. El match
# geometrico de eventos ya es de 2 km (`radio_geom_m`) y tiene su propia
# atenuacion por ruta incompatible.

# Claves donde cada senal deja su distancia al tramo. No hay una sola porque
# cada lector la nombro distinto y renombrarlas seria reescribir diez consultas.
CLAVES_DISTANCIA = ("distancia_km", "dist_ruta_km")


def distancia_del_aporte(detalle: dict) -> float | None:
    """La distancia en km que declaro el aporte, o `None` si no declaro ninguna."""
    for clave in CLAVES_DISTANCIA:
        valor = detalle.get(clave)
        if valor is None:
            continue
        try:
            km = float(valor)
        except (TypeError, ValueError):
            continue
        if km >= 0:
            return km
    return None


def factor_distancia(km: float | None, radio_km: float | None, piso: float) -> float:
    """Decaimiento lineal por distancia al instrumento, con piso.

    Misma forma que `factor_frescura` a proposito: 1,0 sobre el punto, `piso` en
    el borde del radio, lineal en el medio. No se eligio una gaussiana ni un
    inverso del cuadrado porque cualquiera de las dos pretende describir como se
    propaga el fenomeno, y eso no lo sabemos; lo unico que se esta afirmando es
    "mas lejos, menos seguro", que es lo que la rampa dice y nada mas.

    `km is None` devuelve 1,0: no declarar distancia no es estar lejos.
    """
    if km is None or radio_km is None or radio_km <= 0:
        return 1.0
    if km <= 0:
        return 1.0
    if km >= radio_km:
        return piso
    return piso + (1.0 - piso) * (1.0 - km / radio_km)


def atenuar_por_distancia(aportes: list[Aporte], cfg: dict) -> list[Aporte]:
    """Aplica `factor_distancia` a los aportes que declaran distancia.

    Muta los aportes en el lugar y deja `factor_distancia` y `radio_km` en el
    detalle, al lado de `frescura`, para que la atenuacion sea auditable desde
    la ficha sin tener que reproducir la cuenta.

    OJO: `combinar_aportes` toma el MAXIMO del fenomeno, asi que esto no solo
    baja un valor -- puede cambiar CUAL aporte gana y con eso la senal dominante
    que se publica. Es el efecto buscado (que gane el instrumento mas cercano),
    pero es la razon por la que el cambio se mide antes de darlo por bueno.
    """
    dcfg = (cfg.get("matching") or {}).get("distancia") or {}
    if not dcfg.get("activa", False):
        return aportes
    pisos = dcfg.get("piso_por_senal") or {}
    radios = dcfg.get("radio_km_por_senal") or {}
    for ap in aportes:
        piso = pisos.get(ap.senal)
        if piso is None:  # senal no declarada: no se atenua
            continue
        km = distancia_del_aporte(ap.detalle or {})
        if km is None:
            continue
        radio = radios.get(ap.senal)
        f = factor_distancia(km, None if radio is None else float(radio), float(piso))
        if f >= 1.0:
            continue
        ap.valor = round(ap.valor * f, 6)
        ap.detalle = dict(ap.detalle or {})
        ap.detalle["factor_distancia"] = round(f, 4)
        ap.detalle["radio_km"] = radio
    return aportes


def composicion_de_aportes(aportes: list[Aporte], cfg: dict) -> dict:
    """De que esta hecha la amenaza entera, mirando todas sus señales.

    El orden de las reglas no es arbitrario: `con_senal_sin_declarar` gana sobre
    todo lo demas porque una amenaza con un hueco no se puede describir por lo
    que si declaro. Despues, "solo oficial" exige que TODAS lo sean: alcanza un
    peso propio para que la amenaza sea mixta, que es la lectura conservadora.
    """
    clases = [
        (ap.procedencia or {}).get("clase") or NO_DECLARADA for ap in aportes
    ]
    conteo: dict[str, int] = {}
    for clase in clases:
        conteo[clase] = conteo.get(clase, 0) + 1
    sin_declarar = sorted(
        {
            ap.senal
            for ap in aportes
            if ((ap.procedencia or {}).get("clase") or NO_DECLARADA) == NO_DECLARADA
        }
    )
    oficiales = [c for c in clases if clase_es_oficial(c, cfg)]
    propias = [c for c in clases if c == "juicio_propio_sin_calibrar"]

    if sin_declarar:
        composicion = "con_senal_sin_declarar"
    elif oficiales and not propias:
        composicion = "solo_origen_oficial"
    elif propias and not oficiales:
        composicion = "solo_juicio_propio"
    else:
        composicion = "mixta"

    return {
        "composicion": composicion,
        "clases": dict(sorted(conteo.items())),
        "senales_sin_declarar": sin_declarar,
        # El segundo eje, en la amenaza y no solo en la señal: aunque la
        # composicion diga `solo_origen_oficial`, el numero paso por un peso
        # nuestro sin calibrar. Sin esta linea, `solo_origen_oficial` se leeria
        # como "amenaza calibrada", que es falso para todas.
        "peso": str(_proc(cfg).get("peso_global") or "juicio_propio_sin_calibrar"),
        "version_vocabulario": str(_proc(cfg).get("version_vocabulario") or "0"),
    }


#: Señales fijas que el motor sabe emitir, ademas de la familia `evento_<tipo>`.
#: Es una lista a mano y tiene que serlo: no hay forma de derivarla del YAML
#: (una señal nueva nace en el codigo, no en la configuracion). Justamente por
#: eso `validar_procedencias` NO es la unica defensa — ver su docstring.
SENALES_FIJAS = (
    "alerta_smn",
    "clima_lluvia",
    "clima_rafaga",
    "clima_nieve",
    "clima_visibilidad",
    "viento_observado",
    "lluvia_observada",
    "rio",
    "rio_umbral",
    "pna_umbral",
    "prior_crecida",
    "caudal",
    # Apagada por defecto (`rio_pronostico.habilitada = false`), pero
    # DECLARABLE: tiene que poder validar su procedencia aunque nunca se
    # emita, para que activarla algun dia no la deje sin declarar.
    "rio_pronostico",
    "indice_fuego",
    "foco_calor",
    "cierre_confirmado",
    "tasa_base",
)


def senales_declarables(cfg: dict) -> list[str]:
    """Todas las señales que esta configuracion puede producir.

    `SENALES_FIJAS` mas un `evento_<tipo>` por cada tipo con peso en el YAML.
    """
    tipos = sorted((cfg.get("eventos", {}).get("peso_por_tipo") or {}))
    return sorted(set(SENALES_FIJAS) | {f"evento_{t}" for t in tipos})


def validar_procedencias(cfg: dict) -> list[str]:
    """Avisa por cada señal declarable que NO resuelva una procedencia.

    Es la PRIMERA de las tres defensas contra "una señal nueva entro sin decir de
    que esta hecha", y ninguna de las tres alcanza sola:

    1. **Esta**, estatica: corre en cada `calcular_amenazas` (via
       `validar_reglas`) y en un test. Agarra el caso comun —alguien agrega un
       `tipo_evento` o toca `por_senal`— pero NO puede agarrar una señal nueva
       inventada en el codigo, porque no hay de donde enumerarla.
    2. **El default**, en runtime: `procedencia_de_senal` devuelve
       `no_declarada` y eso viaja a `amenaza_evidencia.calibracion` y al
       desglose. La señal nueva aparece marcada en cada fila que produce.
    3. **La composicion**, agregada: cualquier amenaza que la toque queda con
       `composicion = con_senal_sin_declarar`, que es lo que cuenta el resumen de
       la corrida y lo que muestra la pantalla. Una señal sin declarar no puede
       esconderse en el promedio: contamina la amenaza entera, a proposito.

    El vocabulario tambien se valida: si el YAML declara una clase que no esta en
    `CALIBRACIONES` (o al reves), el CHECK de la migracion 061 la rechazaria al
    escribir y el error saldria recien en la base. Mejor que salga aca.
    """
    avisos: list[str] = []
    p = _proc(cfg)
    if not p:
        return ["procedencia: falta el bloque entero en reglas_probabilidad.yaml"]

    del_yaml = set(p.get("vocabulario") or {})
    if del_yaml != set(CALIBRACIONES):
        faltan = sorted(set(CALIBRACIONES) - del_yaml)
        sobran = sorted(del_yaml - set(CALIBRACIONES))
        avisos.append(
            "procedencia.vocabulario no coincide con core.probabilidad.CALIBRACIONES"
            + (f"; faltan {faltan}" if faltan else "")
            + (f"; sobran {sobran}" if sobran else "")
        )

    for senal in senales_declarables(cfg):
        # Se resuelve con una zona ficticia con region: sin region las señales de
        # clima no pueden resolver su base y darian un falso positivo. Lo que se
        # esta chequeando aca es que la señal ESTE DECLARADA, no que un tramo
        # concreto tenga umbral.
        clase = procedencia_de_senal(senal, cfg, {"region": "nea"})["clase"]
        if clase == NO_DECLARADA:
            avisos.append(
                f"procedencia: la señal '{senal}' no declara de que esta hecha; "
                "va a salir como `no_declarada` y va a contaminar la composicion "
                "de toda amenaza que la use"
            )
    return avisos


def mecanismo_visibilidad(estado_tiempo: str | None, cfg: dict) -> str | None:
    """Cual de los cuatro fenomenos que el SMN advierte declara el observador.

    `None` = la visibilidad esta baja por otra cosa (lluvia, llovizna). No
    descalifica la señal: 300 m son 300 m. Lo que hace es impedir que la
    amenaza se presente como una advertencia del SMN cuando no lo es.
    """
    texto = " ".join((estado_tiempo or "").lower().split())
    if not texto:
        return None
    for mecanismo, palabras in (cfg.get("visibilidad", {}).get("mecanismos_smn") or {}).items():
        if any(str(p).lower() in texto for p in palabras or []):
            return mecanismo
    return None


# ---------------------------------------------------------------------------
# NIEVE Y ALTURA: la celda no distingue el paso del valle, la altura si
# ---------------------------------------------------------------------------
#
# EL PROBLEMA MEDIDO
# `clima_nieve` llega al tramo por `tramo_celda_clima`, sobre una grilla de 0,35
# grados con radio de 30 km. En la cordillera esa celda cubre a la vez un paso a
# 3.500 m y un camino de valle a 1.200 m, y hasta hoy los dos recibian el mismo
# pronostico. De las 118 amenazas WATCH+ que el motor infiere SOLO de medicion
# (2026-08-21), 47 son de nieve y son las unicas 11 que llegan a WARNING.
#
# QUE **NO** SE HACE
# Inventar un umbral de altura ("arriba de 2.000 m nieva"). Cada cordon tiene el
# suyo, cambia con la estacion y con cada frente, y elegir un numero seria
# exactamente lo que este proyecto no hace con umbrales.
#
# QUE SE HACE: EL NIVEL DE CONGELAMIENTO, QUE NO LO ELEGIMOS NOSOTROS
# Se calcula la altura a la que el propio modelo pone los 0 grados, con tres
# numeros que no son nuestros:
#
#   * `temperatura_c` de la celda durante las horas que nieva  (Open-Meteo)
#   * `elevation` que el modelo le asigna a esa celda           (Open-Meteo)
#   * el gradiente termico vertical estandar, 6,5 grados C/km   (atmosfera estandar)
#
#       nivel_congelamiento = elev_celda + (temp_celda / 6,5) * 1000
#
# Un tramo POR ENCIMA de ese nivel recibe nieve; uno por DEBAJO recibe lo mismo
# que cae, pero derretido. Es fisica de manual, no un peso operativo.
#
# LA BANDA DE TRANSICION TAMPOCO ES NUESTRA
# La nieve no se convierte en lluvia exactamente en el 0: sigue llegando al
# suelo unos cientos de metros por debajo del nivel de congelamiento porque
# derretirse lleva tiempo y enfria el aire alrededor. La convencion operativa
# usual es ~300 m. Se usa esa, declarada como convencion y no como medicion
# nuestra, y se atenua en rampa dentro de la banda en vez de cortar en seco: un
# escalon afirmaria que 1 metro de altura cambia el pronostico.
#
# LA ABSTENCION ES LA FALLA SEGURA
# Sin la elevacion del tramo, sin la de la celda o sin temperatura, el factor es
# 1,0 y no se corrige nada. La carga de elevacion es progresiva (`cli.py
# red-vial elevacion`, se corta con la cuota diaria y retoma) y a mitad de camino
# corregir a medias seria peor que no corregir: la mitad de los tramos quedaria
# atenuada y la otra no, sin que nada lo dijera.

# Gradiente termico vertical de la atmosfera estandar (ICAO), en grados C por
# km. No es un parametro a tocar: es la definicion.
GRADIENTE_ESTANDAR_C_KM = 6.5


def nivel_de_congelamiento_m(temp_c: float | None, elev_celda_m: float | None) -> float | None:
    """Altura, en metros, a la que el modelo pone los 0 grados.

    `None` si falta cualquiera de los dos datos: sin ellos no hay nivel que
    calcular y devolver un numero seria inventarlo.
    """
    if temp_c is None or elev_celda_m is None:
        return None
    return float(elev_celda_m) + (float(temp_c) / GRADIENTE_ESTANDAR_C_KM) * 1000.0


def factor_nieve_por_altura(
    elev_tramo_m: float | None,
    elev_celda_m: float | None,
    temp_c: float | None,
    cfg: dict,
) -> tuple[float, dict]:
    """Cuanto de la nieve de la celda le llega COMO NIEVE a este tramo.

    Devuelve `(factor, detalle)`. El detalle viaja al aporte para que la
    atenuacion se pueda auditar sin rehacer la cuenta.
    """
    ncfg = ((cfg.get("nieve") or {}).get("altura") or {})
    if not ncfg.get("activa", False):
        return 1.0, {}
    h0 = nivel_de_congelamiento_m(temp_c, elev_celda_m)
    if h0 is None or elev_tramo_m is None:
        # Abstencion declarada: se dice POR QUE no se corrigio, para que un
        # tramo sin altura no se confunda con uno que no necesitaba correccion.
        return 1.0, {"altura_sin_corregir": (
            "sin elevacion del tramo" if elev_tramo_m is None
            else "sin temperatura o sin elevacion de la celda")}
    banda = float(ncfg.get("banda_transicion_m", 300.0))
    piso = float(ncfg.get("piso", 0.2))
    delta = float(elev_tramo_m) - h0
    if delta >= 0:
        factor = 1.0
    elif delta <= -banda:
        factor = piso
    else:
        factor = piso + (1.0 - piso) * (1.0 + delta / banda)
    detalle = {
        "elev_tramo_m": round(float(elev_tramo_m), 1),
        "elev_celda_m": round(float(elev_celda_m), 1),
        "temp_celda_c": round(float(temp_c), 1),
        "nivel_congelamiento_m": round(h0, 1),
        "metros_bajo_congelamiento": round(-delta, 1) if delta < 0 else 0.0,
        "factor_altura": round(factor, 4),
    }
    return factor, detalle


def aportes_clima(
    clima: dict | None,
    cfg: dict,
    zona: dict | None = None,
    ahora: datetime | None = None,
) -> list[Aporte]:
    """Lluvia, viento y nieve del punto de grilla mas cercano, contra el SMN.

    Dos cosas cambiaron respecto de la v1 y las dos son estructurales:

    1. **La magnitud ya no se compara contra umbrales nuestros.** Se clasifica
       con `sources/smn/umbrales.clasificar()`, que aplica la tabla oficial de
       la REGION del tramo. Sin region no hay umbral y la señal NO se emite: un
       tramo sin region no es un tramo sin riesgo, es un tramo sobre el que no
       podemos afirmar nada (por eso `clasificar` levanta `SinUmbral` en vez de
       devolver verde, y por eso aca no se inventa un default).

    2. **El acumulado es un MAXIMO MOVIL de la ventana del umbral, no el total
       de la ventana de la amenaza.** La ventana de la amenaza dice CUANDO
       puede pasar; el acumulado del umbral dice CON QUE INTENSIDAD. Sumar 168 h
       de lluvia contra un umbral de 12 h pintaba el pais entero.

    Ademas se aplica la matriz probabilidad x intensidad del SMN: el nivel se
    degrada segun la antelacion del pico (ver `nivel_por_plazo`).
    """
    if not clima:
        return []
    zona = zona or {}
    region = zona.get("region")
    altitud = zona.get("altitud") or "llanura"
    if not region:
        return []
    ahora = ahora or datetime.now(timezone.utc)
    pesos = cfg.get("peso_por_nivel") or {}
    salida: list[Aporte] = []

    def _agregar(senal, fenomeno, nivel_crudo, pico, detalle, factor=1.0):
        if nivel_crudo == VERDE:
            return
        antelacion = horas_antelacion(pico, ahora)
        nivel = nivel_por_plazo(nivel_crudo, antelacion)
        peso = float((pesos.get(fenomeno) or {}).get(nivel, 0.0))
        # El NIVEL no se toca: sigue siendo el que el SMN le pone a esa magnitud
        # en esa region, y es lo que la ficha muestra. Lo que se atenua es el
        # PESO, o sea cuanto de ese nivel le llega a ESTE tramo. Degradar el
        # nivel seria decir que el SMN clasifico distinto, y no lo hizo.
        peso *= float(factor)
        if peso <= 0:
            return
        salida.append(
            Aporte(
                senal,
                peso,
                fenomeno=fenomeno,
                # La grilla es pronostico salvo que TODAS las muestras de la
                # ventana sean observacion (`es_pronostico = false`, migracion
                # 025). Se pide `bool_or` y no `bool_and`: si hay una sola fila
                # pronosticada, la señal es un pronostico. Con las ventanas que
                # se evaluan —siempre hacia adelante— esto casi nunca cambia,
                # pero cuando cambia importa: una observacion puede corroborar.
                rol=(
                    rol_de_senal(senal, cfg, "pronostico")
                    if clima.get("hay_pronostico", True)
                    else "observacion"
                ),
                detalle=dict(detalle)
                | {
                    "fenomeno": fenomeno,
                    "region": region,
                    "altitud": altitud,
                    "zona_smn": zona.get("zona"),
                    "nivel": nivel,
                    "nivel_intensidad": nivel_crudo,
                    "base_umbral": _base_umbral(fenomeno, region, altitud),
                    "pico_en": pico.isoformat() if pico else None,
                    "horas_antelacion": round(antelacion, 1),
                    "probabilidad_plazo": probabilidad_por_plazo(antelacion),
                    "punto": clima.get("punto"),
                    "distancia_km": clima.get("distancia_km"),
                    "muestras": clima.get("muestras"),
                },
            )
        )

    # --- LLUVIA: 12 h y 24 h son DOS umbrales distintos, no uno reescalado ---
    # El SMN define amarillo y naranja sobre 12 h y rojo sobre 24 h (y en la
    # Patagonia publica ambas ventanas para los tres niveles). Se evaluan las
    # dos y gana la que da el nivel mas alto.
    mejor = None
    for horas in cfg.get("clima", {}).get("ventanas_lluvia_horas") or (12, 24):
        horas = int(horas)
        mm = clima.get(f"mm_{horas}h")
        if mm is None:
            continue
        try:
            crudo = clasificar("lluvia", float(mm), region, altitud, horas=horas)
        except SinUmbral as exc:
            log.debug("lluvia sin umbral (region=%s): %s", region, exc)
            continue
        if crudo == VERDE:
            continue
        if mejor is None or _ORDEN_NIVEL[crudo] > _ORDEN_NIVEL[mejor[0]]:
            mejor = (crudo, horas, float(mm))
    if mejor is not None:
        crudo, horas, mm = mejor
        _agregar(
            "clima_lluvia",
            "lluvia",
            crudo,
            clima.get(f"mm_{horas}h_pico"),
            {
                "precipitacion_mm": round(mm, 2),
                "ventana_umbral_h": horas,
                "umbral_aplicado_mm": _escala_umbral("lluvia", region, altitud, horas=horas).get(
                    crudo
                ),
                "escala_mm": _escala_umbral("lluvia", region, altitud, horas=horas),
            },
        )

    # --- VIENTO: sostenido O rafaga, lo que primero cruce su umbral ----------
    # NO se aplica el criterio Zonda aunque la zona lo tenga habilitado: el
    # Zonda se define por rafaga PERO tambien por ser Zonda, y de un numero de
    # ráfaga de Open-Meteo no se puede saber si el viento es Zonda o no.
    # Usar la escala del Zonda (naranja desde 65 km/h) sobre cualquier ráfaga
    # de Cuyo inflaria los naranjas sin evidencia.
    sostenido = clima.get("viento_kmh")
    rafaga = clima.get("rafaga_kmh")
    if sostenido is not None or rafaga is not None:
        try:
            crudo = clasificar_viento(
                region,
                altitud,
                sostenido_kmh=float(sostenido) if sostenido is not None else None,
                rafaga_kmh=float(rafaga) if rafaga is not None else None,
            )
        except SinUmbral as exc:
            log.debug("viento sin umbral (region=%s): %s", region, exc)
            crudo = VERDE
        _agregar(
            "clima_rafaga",
            "viento",
            crudo,
            clima.get("rafaga_pico"),
            {
                "rafaga_kmh": round(float(rafaga), 1) if rafaga is not None else None,
                "viento_kmh": round(float(sostenido), 1) if sostenido is not None else None,
                "perfil_viento": perfil_viento(region, altitud),
                "escala_rafaga_kmh": _escala_umbral(
                    "viento", region, altitud, variable="rafaga_kmh"
                ),
                "escala_sostenido_kmh": _escala_umbral(
                    "viento", region, altitud, variable="sostenido_kmh"
                ),
            },
        )

    # --- VIENTO TRANSVERSAL (EN SOMBRA): lo que cruza la calzada ------------
    # Se clasifica con la MISMA escala que `clima_rafaga` a proposito: sigue
    # siendo una velocidad de viento en km/h, sólo que la componente que cruza.
    # Usar otra escala haría incomparables las dos, y compararlas es justo para
    # lo que existe una señal en sombra.
    transversal = componente_transversal(
        rafaga, clima.get("direccion_viento_grados"), clima.get("rumbo_tramo")
    )
    if transversal is not None:
        try:
            crudo_t = clasificar_viento(region, altitud, rafaga_kmh=transversal)
        except SinUmbral:
            crudo_t = VERDE
        _agregar(
            "viento_transversal",
            "viento",
            crudo_t,
            clima.get("rafaga_pico"),
            {
                "transversal_kmh": round(transversal, 1),
                "rafaga_kmh": round(float(rafaga), 1) if rafaga is not None else None,
                "direccion_viento_grados": clima.get("direccion_viento_grados"),
                "rumbo_tramo_grados": clima.get("rumbo_tramo"),
                # Que fraccion de la rafaga cruza la calzada. 1,0 = perpendicular,
                # 0,0 = el viento corre a lo largo de la ruta.
                "fraccion_transversal": (
                    round(transversal / float(rafaga), 3)
                    if rafaga and float(rafaga) > 0 else None
                ),
            },
        )

    # --- NIEVE: centimetros acumulados O equivalente en agua -----------------
    # La ventana del equivalente en agua NO es la misma en todas partes: 12 h en
    # cordillera, 24 h en Patagonia. Se la pide a `horas_equivalente_agua` en
    # vez de fijarla, que es el error facil.
    try:
        horas_eq = horas_equivalente_agua(region, altitud)
    except SinUmbral:
        horas_eq = None
    candidatos = []
    cm = clima.get("nieve_cm_24h")
    if cm is not None:
        try:
            candidatos.append(
                (
                    clasificar("nieve", float(cm), region, altitud, variable="cm_24h"),
                    "cm_24h",
                    float(cm),
                    24,
                )
            )
        except SinUmbral as exc:
            log.debug("nieve sin umbral (region=%s): %s", region, exc)
    mm_eq = clima.get(f"nieve_mm_eq_{horas_eq}h") if horas_eq else None
    if mm_eq is not None:
        try:
            candidatos.append(
                (
                    clasificar("nieve", float(mm_eq), region, altitud, variable="mm_equivalente"),
                    "mm_equivalente",
                    float(mm_eq),
                    int(horas_eq),
                )
            )
        except SinUmbral:
            pass
    if candidatos:
        crudo, variable, magnitud, ventana = max(
            candidatos, key=lambda c: _ORDEN_NIVEL[c[0]]
        )
        # La celda dice que nieva; la altura del tramo decide si le llega como
        # nieve o ya derretida. Ver `factor_nieve_por_altura`.
        f_altura, det_altura = factor_nieve_por_altura(
            clima.get("elev_tramo_m"), clima.get("elev_celda_m"),
            clima.get("temp_nevando_c"), cfg,
        )
        _agregar(
            "clima_nieve",
            "nieve",
            crudo,
            clima.get("nieve_pico"),
            det_altura | {
                "variable": variable,
                "magnitud": round(magnitud, 2),
                "ventana_umbral_h": ventana,
                "perfil_nieve": perfil_nieve(region, altitud),
                "umbral_aplicado": _escala_umbral(
                    "nieve", region, altitud, variable=variable
                ).get(crudo),
                "escala": _escala_umbral("nieve", region, altitud, variable=variable),
            },
            factor=f_altura,
        )
    return salida


def aporte_visibilidad(
    vis: dict | None,
    ventana_horas: int,
    cfg: dict,
) -> Aporte | None:
    """Visibilidad OBSERVADA por una estacion de superficie del SMN.

    Camino de lectura propio, separado del de la grilla, y radio propio: ver
    `_leer_visibilidad_por_tramo` y el bloque `visibilidad` del YAML.

    Tres decisiones que no son de estilo:

    * **Es observacion, no pronostico.** No se extrapola a ventanas largas
      (`ventana_max_horas`): un banco de niebla visto hace una hora no dice nada
      de la ruta dentro de cuatro dias. El unico pronostico de visibilidad que
      existe es el del modelo, y esta medido que no ve la niebla (18 de 20
      casos, sobreestimando ~30x).
    * **Un solo nivel, violeta.** El SMN trata la reduccion de visibilidad como
      ADVERTENCIA, sin escala de colores. No se inventa un naranja aunque
      tengamos el numero de metros.
    * **El mecanismo se informa, no filtra.** Si la visibilidad no la baja uno
      de los cuatro fenomenos del SMN, la evidencia lo dice y la señal igual
      cuenta: 300 m son 300 m los cause lo que los cause.
    """
    if not vis:
        return None
    v = cfg.get("visibilidad", {})
    if ventana_horas > float(v.get("ventana_max_horas", 12)):
        return None
    metros = vis.get("visibilidad_m")
    if metros is None or float(metros) > float(v.get("umbral_m", 1000)):
        return None

    vigencia = float(v.get("vigencia_horas", 6))
    horas = vis.get("horas_desde_medicion")
    frescura = 1.0
    if horas is not None and vigencia > 0:
        if float(horas) > vigencia:
            return None
        frescura = max(float(v.get("piso_frescura", 0.3)), 1.0 - float(horas) / vigencia)

    peso = float(((cfg.get("peso_por_nivel") or {}).get("visibilidad") or {}).get(VIOLETA, 0.0))
    valor = peso * frescura
    if valor <= 0:
        return None

    mecanismo = mecanismo_visibilidad(vis.get("estado_tiempo"), cfg)
    return Aporte(
        "clima_visibilidad",
        valor,
        fenomeno=fenomeno_de_senal("clima_visibilidad", cfg),
        # El unico rol `observacion` meteorologico del sistema: es el que puede
        # corroborar un pronostico de niebla en vez de repetirlo.
        rol=rol_de_senal("clima_visibilidad", cfg, "observacion"),
        detalle={
            "nivel": VIOLETA,
            "visibilidad_m": round(float(metros)),
            "umbral_m": float(v.get("umbral_m", 1000)),
            "estacion": vis.get("estacion"),
            "estado_tiempo": vis.get("estado_tiempo"),
            "mecanismo_smn": mecanismo,
            "es_advertencia_smn": mecanismo is not None,
            "distancia_km": vis.get("distancia_km"),
            "medido_en": vis.get("medido_en"),
            "horas_desde_medicion": round(float(horas), 2) if horas is not None else None,
            "frescura": round(frescura, 4),
            "observada": True,
        },
    )


def _frescura_observacion(horas: float | None, bloque: dict) -> float | None:
    """Decaimiento lineal con piso, o `None` si la lectura ya vencio.

    Misma forma que `visibilidad`: 1,0 a las 0 h, `piso_frescura` a las
    `vigencia_horas`, y afuera de eso la observacion no se usa.
    """
    vigencia = float(bloque.get("vigencia_horas", 3))
    if horas is None or vigencia <= 0:
        return 1.0
    if float(horas) > vigencia:
        return None
    return max(float(bloque.get("piso_frescura", 0.3)), 1.0 - float(horas) / vigencia)


def _lectura_observacion(
    senal: str,
    fenomeno: str,
    valor: float,
    detalle: dict,
    cfg: dict,
    *,
    aporta: bool,
) -> Aporte:
    """Un `Aporte` de observacion (v4), aporte o lectura verde segun `aporta`.

    La lectura VERDE conserva `rol = observacion` (ES una observacion: desde ahi
    mira) pero vale 0 y NO entra a `Amenaza.aportes`, solo a `Amenaza.lecturas`:
    asi nunca cuenta como rol en `factor_corroboracion` y no corrobora nada. Va
    a la evidencia con `aporte = 0` y `aporta = false`. Su procedencia se
    resuelve igual que la de un aporte real (mismo umbral, misma clase): lo que
    dice es "medi contra este umbral y dio verde".
    """
    return Aporte(
        senal,
        valor if aporta else 0.0,
        detalle | {"observada": True, "aporta": aporta},
        fenomeno=fenomeno,
        rol=rol_de_senal(senal, cfg, "observacion"),
    )


def aporte_viento_observado(
    obs: dict | None,
    ventana_horas: int,
    cfg: dict,
    zona: dict | None = None,
) -> tuple[Aporte | None, Aporte | None]:
    """Viento SOSTENIDO observado por la estacion del SMN mas cercana (v4).

    Devuelve `(aporte, lectura_verde)`: a lo sumo uno de los dos no es `None`.

    `obs` viene de `_leer_viento_por_tramo`: {estacion, viento_kmh, medido_en,
    horas_desde_medicion, distancia_km, estado_tiempo}.

    Es el segundo ojo del fenomeno `viento` y entra por el MISMO camino que la
    visibilidad (lectura propia por cercania, no por la grilla) y por el MISMO
    umbral que `clima_rafaga`: `clasificar_viento` con la tabla de SOSTENIDO
    de la region del tramo. Sin region no hay umbral y no se emite nada, igual
    que la señal de clima. Nunca se suma al pronostico: comparte `fenomeno` y
    `combinar_aportes` los combina por maximo x corroboracion.

    La lectura que da VERDE no aporta ni corrobora, pero se devuelve aparte
    para que la amenaza pueda decir "la estacion midio y no lo vio".
    """
    if not obs:
        return None, None
    v = cfg.get("viento_observado") or {}
    if ventana_horas > float(v.get("ventana_max_horas", 12)):
        return None, None
    zona = zona or {}
    region = zona.get("region")
    altitud = zona.get("altitud") or "llanura"
    if not region:
        return None, None
    kmh = obs.get("viento_kmh")
    if kmh is None:
        return None, None
    frescura = _frescura_observacion(obs.get("horas_desde_medicion"), v)
    if frescura is None:
        return None, None
    try:
        # SOLO sostenido: el archivo del SMN no publica rafaga y la escala de
        # rafaga es otra (ver el bloque del YAML).
        nivel = clasificar_viento(region, altitud, sostenido_kmh=float(kmh), rafaga_kmh=None)
    except SinUmbral as exc:
        log.debug("viento observado sin umbral (region=%s): %s", region, exc)
        return None, None

    peso = float(((cfg.get("peso_por_nivel") or {}).get("viento") or {}).get(nivel, 0.0))
    valor = peso * frescura
    horas = obs.get("horas_desde_medicion")
    detalle = {
        "fenomeno": "viento",
        "nivel": nivel,
        "nivel_intensidad": nivel,
        "viento_kmh": round(float(kmh), 1),
        "variable": str(v.get("variable", "sostenido_kmh")),
        "region": region,
        "altitud": altitud,
        "zona_smn": zona.get("zona"),
        "perfil_viento": perfil_viento(region, altitud),
        "escala_sostenido_kmh": _escala_umbral("viento", region, altitud, variable="sostenido_kmh"),
        "umbral_aplicado_kmh": _escala_umbral(
            "viento", region, altitud, variable="sostenido_kmh"
        ).get(nivel),
        "base_umbral": _base_umbral("viento", region, altitud),
        "estacion": obs.get("estacion"),
        "estado_tiempo": obs.get("estado_tiempo"),
        "distancia_km": obs.get("distancia_km"),
        "medido_en": obs.get("medido_en"),
        "horas_desde_medicion": round(float(horas), 2) if horas is not None else None,
        "frescura": round(frescura, 4),
        # Es una observacion: ya esta pasando.
        "horas_antelacion": 0.0,
    }
    if nivel == VERDE or valor <= 0:
        return None, _lectura_observacion(
            "viento_observado", "viento", 0.0, detalle, cfg, aporta=False
        )
    return _lectura_observacion(
        "viento_observado", "viento", valor, detalle, cfg, aporta=True
    ), None


def aporte_lluvia_observada(
    obs: dict | None,
    ventana_horas: int,
    cfg: dict,
    zona: dict | None = None,
) -> tuple[Aporte | None, Aporte | None]:
    """Lluvia MEDIDA por el pluviometro mas cercano (v4). `(aporte, lectura_verde)`.

    `obs` viene de `_leer_lluvia_observada_por_tramo`: {estacion, mm_12h,
    mm_24h, medido_en, horas_desde_medicion, distancia_km, fuente}.

    Se clasifica contra el MISMO umbral oficial de acumulado 12 h / 24 h del
    SMN de la region del tramo que usa `clima_lluvia`, y gana la ventana que da
    el nivel mas alto (mismo criterio que la grilla). La medicion es del INA;
    el umbral, del SMN. Ver el bloque `lluvia_observada`: la señal esta cableada
    y se activa cuando la capa se cargue en `weather_samples`.
    """
    if not obs:
        return None, None
    ll = cfg.get("lluvia_observada") or {}
    if ventana_horas > float(ll.get("ventana_max_horas", 12)):
        return None, None
    zona = zona or {}
    region = zona.get("region")
    altitud = zona.get("altitud") or "llanura"
    if not region:
        return None, None
    frescura = _frescura_observacion(obs.get("horas_desde_medicion"), ll)
    if frescura is None:
        return None, None

    mejor = None
    for horas in cfg.get("clima", {}).get("ventanas_lluvia_horas") or (12, 24):
        horas = int(horas)
        mm = obs.get(f"mm_{horas}h")
        if mm is None:
            continue
        try:
            crudo = clasificar("lluvia", float(mm), region, altitud, horas=horas)
        except SinUmbral as exc:
            log.debug("lluvia observada sin umbral (region=%s): %s", region, exc)
            continue
        if mejor is None or _ORDEN_NIVEL[crudo] > _ORDEN_NIVEL[mejor[0]]:
            mejor = (crudo, horas, float(mm))
    if mejor is None:
        return None, None
    nivel, horas_umbral, mm = mejor
    peso = float(((cfg.get("peso_por_nivel") or {}).get("lluvia") or {}).get(nivel, 0.0))
    valor = peso * frescura
    hd = obs.get("horas_desde_medicion")
    detalle = {
        "fenomeno": "lluvia",
        "nivel": nivel,
        "nivel_intensidad": nivel,
        "precipitacion_mm": round(mm, 2),
        "ventana_umbral_h": horas_umbral,
        "mm_12h": obs.get("mm_12h"),
        "mm_24h": obs.get("mm_24h"),
        "region": region,
        "altitud": altitud,
        "zona_smn": zona.get("zona"),
        "umbral_aplicado_mm": _escala_umbral(
            "lluvia", region, altitud, horas=horas_umbral
        ).get(nivel),
        "escala_mm": _escala_umbral("lluvia", region, altitud, horas=horas_umbral),
        "base_umbral": _base_umbral("lluvia", region, altitud),
        "estacion": obs.get("estacion"),
        "fuente": obs.get("fuente"),
        "distancia_km": obs.get("distancia_km"),
        "medido_en": obs.get("medido_en"),
        "horas_desde_medicion": round(float(hd), 2) if hd is not None else None,
        "frescura": round(frescura, 4),
        "horas_antelacion": 0.0,
    }
    if nivel == VERDE or valor <= 0:
        return None, _lectura_observacion(
            "lluvia_observada", "lluvia", 0.0, detalle, cfg, aporta=False
        )
    return _lectura_observacion(
        "lluvia_observada", "lluvia", valor, detalle, cfg, aporta=True
    ), None


# ---------------------------------------------------------------------------
# FUEGO: pronostico (indice de peligro) + observacion (foco de calor)
# ---------------------------------------------------------------------------


def aporte_indice_fuego(indice: dict | None, cfg: dict, ahora: datetime) -> Aporte | None:
    """Indice de peligro de incendio del SNMF sobre el tramo. Rol `pronostico`.

    `indice` viene de `_leer_indice_fuego_por_tramo`: {estacion, region, clase,
    fwi, umbrales, valido_en, indice_reproducible, ...}.

    **LA CLASE ES DEL ORGANISMO.** El SNMF publica `indice_de_peligro` (1..5) y
    los cuatro cortes de clase de CADA estacion, distintos en cada una. Aca no
    se reclasifica nada: se busca el peso de la clase publicada. Lo unico
    nuestro es cuanto vale cada clase para un camion, y esta topeado bajo a
    proposito (0,12 en la clase 5): la cadena que va de "peligro extremo" a
    "ruta cortada" tiene cinco eslabones y no medimos ninguno.

    Se degrada por PLAZO con los mismos escalones del SMN que usa el resto del
    motor (24 h alta / 48 h media / 72 h baja): el indice publica hoy + 3 dias y
    el de pasado maniana no merece el mismo credito que el de hoy.

    La antelacion queda en el detalle porque es lo que mira
    `factor_corroboracion`: un peligro que YA deberia estar transcurriendo y que
    ningun foco ni ningun incendio reportado acompaña se penaliza, y ahi el
    silencio de los otros dos roles es informacion real.
    """
    if not indice:
        return None
    f = (cfg.get("fuego") or {}).get("indice") or {}
    pesos = {int(k): float(v) for k, v in (f.get("peso_por_clase") or {}).items()}
    clase = indice.get("clase")
    if clase is None:
        return None
    peso = pesos.get(int(clase), 0.0)
    if peso <= 0:
        return None

    antelacion = horas_antelacion(indice.get("valido_en"), ahora)
    plazo = probabilidad_por_plazo(antelacion)
    factor = float((f.get("factor_por_plazo") or {}).get(plazo, 1.0))
    valor = peso * factor
    if valor <= 0:
        return None
    return Aporte(
        "indice_fuego",
        max(0.0, min(1.0, valor)),
        dict(indice)
        | {
            "valido_en": (
                indice["valido_en"].isoformat() if indice.get("valido_en") else None
            ),
            "peso_clase": round(peso, 4),
            "horas_antelacion": round(antelacion, 1),
            "probabilidad_plazo": plazo,
            "factor_plazo": factor,
            # De donde sale la clase, leido del dato y no fijo en el codigo: la
            # capa publica DOS indices distintos en las mismas columnas de
            # umbral (`fwi_estacion` clasifica el FWI con cortes propios de
            # cada estacion; `ffmc_patagonia` clasifica el FFMC y comparte un
            # unico cuarteto). Las dos escalas se llaman 1..5 y NO significan
            # lo mismo — la clase 5 patagonica se enciende 3 dias de cada 4 —
            # asi que `indice_de_peligro` ya viene homologado a la escala
            # comun y `indice_publicado` conserva lo que dijo el organismo.
            # Ver migracion 058 y `sources/fwi/FUENTE.md`.
            "escala": indice.get("escala"),
            "clase_publicada": indice.get("indice_publicado"),
        },
        fenomeno=fenomeno_de_senal("indice_fuego", cfg),
        rol=rol_de_senal("indice_fuego", cfg, "pronostico"),
    )


def es_antorcha(foco: dict, cfg: dict) -> tuple[bool, str | None]:
    """¿Es quema de gas en boca de pozo y no un incendio? (veredicto, motivo).

    DOS DISCRIMINADORES, Y SOLO UNO SE PUEDE USAR HOY.

    1. **REINCIDENCIA (el robusto).** Un pixel que reaparece noche tras noche en
       la misma coordenada con potencia baja es infraestructura, no fuego nuevo.
       Necesita una semana de historia de `focos_calor`; hoy la tabla tiene dos
       dias. Esta implementado y **se activa solo** cuando la historia alcance:
       `_leer_focos_por_tramo` ya cuenta las noches distintas por pixel y los
       dias de historia disponibles.

    2. **POTENCIA RADIATIVA BAJA + PASADA NOCTURNA (la aproximacion).** Es lo
       que se aplica mientras tanto y **hay que decir que es una aproximacion**:
       tira tambien incendios reales chicos que arden de noche. Por eso el
       llamador ATENUA y no descarta, y por eso el motivo viaja hasta la
       evidencia.

    Cuando hay historia suficiente manda el discriminador 1 y el 2 no se
    consulta: si el pixel NO reincide, el FRP bajo deja de ser sospechoso —
    exactamente el incendio chico que la aproximacion se comia.
    """
    a = ((cfg.get("fuego") or {}).get("foco") or {}).get("antorcha") or {}
    r = a.get("reincidencia") or {}
    frp = foco.get("frp_mw")
    frp_max = float(a.get("frp_max_mw", 5.0))
    potencia_baja = frp is not None and float(frp) <= frp_max

    dias = foco.get("dias_historia")
    noches = foco.get("noches_pixel")
    if (
        dias is not None
        and noches is not None
        and float(dias) >= float(r.get("dias_minimos_historia", 7))
    ):
        if int(noches) >= int(r.get("noches_minimas", 3)) and potencia_baja:
            return True, "reincidencia_nocturna"
        return False, None

    if potencia_baja and (
        not a.get("exigir_nocturno", True) or foco.get("dia_noche") == "N"
    ):
        return True, "potencia_baja_nocturna"
    return False, None


def aporte_foco_calor(foco: dict | None, cfg: dict, ahora: datetime) -> Aporte | None:
    """Foco de calor satelital cerca del tramo. Rol `observacion`.

    `foco` viene de `_leer_focos_por_tramo`: {medido_en, frp_mw, dia_noche,
    confirmado, estacion, estado_tiempo, visibilidad_m, noches_pixel, ...}.

    TRES DECISIONES QUE NO SON DE ESTILO:

    * **No emite ningun evento, y la regla del proyecto sigue intacta.** Un foco
      de calor no se convierte en un hecho reportado: esto es una AMENAZA, que
      es una conclusion nuestra sobre un tramo, no una afirmacion de que alguien
      vio algo en la calzada. `focos_viirs.extraer()` sigue devolviendo `[]`.

    * **La confirmacion mira el MECANISMO, no el numero de metros.** El peso
      salta de `peso_sin_confirmar` a `peso_confirmado` solo si una estacion de
      superficie declara HUMO o POLVO EN SUSPENSION cerca del foco y cerca en el
      tiempo. Esta medido por que: los 4 focos que el 2026-08-16 tenian estacion
      a menos de 50 km quedaban emparejados con Neuquen reportando 300 m de
      visibilidad con "Parcialmente nublado con niebla". Con el criterio ingenuo
      de "visibilidad < 5.000 m" esos 4 daban confirmados y el mecanismo era
      niebla de invierno. En junio y julio ese criterio confirmaria todos los
      focos del sur del pais, que es cuando MENOS incendios hay.

    * **Las antorchas se atenuan, no se descartan** (ver `es_antorcha`), y la
      atenuacion NO se aplica si la visibilidad observada confirmo el humo: un
      observador viendo humo le gana a cualquier heuristica nuestra.
    """
    if not foco:
        return None
    f = (cfg.get("fuego") or {}).get("foco") or {}
    vigencia = float(f.get("vigencia_horas", 24))
    horas = foco.get("horas_desde_medicion")
    frescura = 1.0
    if horas is not None and vigencia > 0:
        if float(horas) > vigencia:
            return None
        frescura = max(float(f.get("piso_frescura", 0.3)), 1.0 - float(horas) / vigencia)

    confirmado = bool(foco.get("confirmado"))
    base = float(f.get("peso_confirmado" if confirmado else "peso_sin_confirmar", 0.0))
    valor = base * frescura

    antorcha, motivo = (False, None) if confirmado else es_antorcha(foco, cfg)
    factor_antorcha = 1.0
    if antorcha:
        factor_antorcha = float(
            ((f.get("antorcha") or {}).get("factor", 0.25))
        )
        valor *= factor_antorcha
    if valor <= 0:
        return None

    detalle = dict(foco) | {
        "medido_en": foco["medido_en"].isoformat() if foco.get("medido_en") else None,
        "confirmado_por_mecanismo": confirmado,
        "peso_base": round(base, 4),
        "frescura": round(frescura, 4),
        "antorcha_probable": antorcha,
        "motivo_antorcha": motivo,
        "factor_antorcha": factor_antorcha,
        # El proyecto no puede afirmar que esto este resuelto: el discriminador
        # robusto necesita historia que todavia no hay.
        "discriminador_antorcha": (
            "reincidencia" if motivo == "reincidencia_nocturna" else "aproximacion_frp"
        ),
    }
    return Aporte(
        "foco_calor",
        max(0.0, min(1.0, valor)),
        detalle,
        fenomeno=fenomeno_de_senal("foco_calor", cfg),
        # ⚠️ UN FOCO QUE CREEMOS ANTORCHA NO DECLARA ROL, y esto NO es un detalle:
        # sin esto, un pixel que nosotros mismos atenuamos 4 veces por sospechar
        # que es quema de gas seguia contando como una OBSERVACION independiente
        # y multiplicaba por 1,20 el pronostico de peligro sobre el mismo tramo.
        # Medido en la corrida del 2026-08-16: 31 de las 289 amenazas de fuego
        # "corroboradas" lo estaban asi, todas en Neuquen y Rio Negro, o sea las
        # antorchas de Vaca Muerta corroborandose a si mismas.
        #
        # Es el mismo criterio que ya usa `prior_crecida`: aporta como piso
        # dentro del fenomeno (la v3 combina por maximo) pero no como mirada
        # independiente. La evidencia queda entera, con su motivo, y el dia que
        # el discriminador por reincidencia diga que el pixel NO es antorcha, el
        # rol vuelve solo.
        rol=None if antorcha else rol_de_senal("foco_calor", cfg, "observacion"),
    )


def aporte_rio(
    subida: dict | None,
    ventana_horas: int,
    cfg: dict,
    senal: str = "rio",
) -> Aporte | None:
    """Subida del rio aguas arriba, si la onda puede llegar dentro de la ventana.

    `subida` viene de `_leer_subidas_rio`: {estacion, subida_cm, propagacion_dias_min}.

    `senal` existe para que la MISMA rampa sirva a las dos lecturas relativas sin
    que compartan nombre: `rio` son las 8 estaciones de ANA que declaran sus
    rutas a mano en el YAML y hoy DECIDEN, y `rio_relativo` son las estaciones
    sin umbral oficial, asociadas por geometria, que arrancan EN SOMBRA. Si
    compartieran nombre, poner una en sombra apagaria la otra.
    """
    if not subida:
        return None
    r = cfg.get(senal, {}) or cfg.get("rio", {})
    dias_min = float(subida.get("propagacion_dias_min") or 0)
    if dias_min * 24.0 > ventana_horas:
        # La onda no llega dentro de la ventana: la senal no aplica todavia.
        return None
    valor = rampa(
        subida.get("subida_cm"),
        float(r.get("subida_cm_min", 50)),
        float(r.get("subida_cm_max", 300)),
        float(r.get("peso_max", 0.35)),
    )
    if valor <= 0:
        return None
    # `rio` (medicion de ANA) y `caudal` (pronostico GloFAS) son el MISMO
    # fenomeno `crecida` con roles distintos. Si algun dia disparan las dos, es
    # el caso de corroboracion mas limpio que tiene el sistema.
    return Aporte(
        senal,
        valor,
        dict(subida),
        fenomeno=fenomeno_de_senal(senal, cfg),
        rol=rol_de_senal(senal, cfg, "observacion"),
    )


def aporte_rio_umbral(nivel: dict | None, cfg: dict) -> Aporte | None:
    """Nivel medido EN EL PUNTO contra el umbral OFICIAL de esa misma estacion.

    `nivel` viene de `_leer_niveles_sobre_umbral`: {estacion, sobre_alerta_cm,
    rango_cm, medido_en, ...}.

    Es la unica senal ABSOLUTA de crecida del motor, y la unica que no se compara
    contra si misma. `rio` mide la subida de una serie contra su propio pasado y
    `caudal` mide el crecimiento contra el caudal de hoy: los dos son relativos
    porque ni ANA ni GloFAS publican umbral. El INA publica `nivel_alerta` y
    `nivel_evacuacion` al lado del dato, referidos al cero de ESA regla, asi que
    aca la magnitud es cuantos centimetros hay por encima del umbral oficial.

    TRES DIFERENCIAS CON `aporte_rio`, y ninguna es cosmetica:

    1. **No hay compuerta de propagacion.** `aporte_rio` corta cuando
       `propagacion_dias_min * 24 > ventana_horas` porque la estacion de ANA mide
       en Brasil y la onda tarda de 1 a 45 dias; con ventanas de 6/12/24 h esa
       senal no dispara nunca. Las estaciones del INA estan sobre el punto (a
       mediana 1,3 km del tramo, tope 15 km): no hay onda que esperar. La senal
       aplica en las cinco ventanas, y eso es lo que la desbloquea.
    2. **La rampa no tiene ningun numero nuestro en los extremos.** Empieza en el
       nivel de alerta y termina en el de evacuacion, los dos publicados por el
       INA y distintos en cada estacion (20 a 300 cm de diferencia, mediana 50).
       Lo unico nuestro es el `peso_max`, o sea cuanto vale llegar arriba.
    3. **Es monotona y continua, a proposito.** Los visores oficiales clasifican
       el estado con expresiones de renderer (`evacuacion <= registro`,
       `registro >= alerta AND registro <> evacuacion`) que tienen un hueco justo
       en `registro = evacuacion` y solapan dos categorias por encima; su propia
       documentacion lo admite. Eso sirve para elegir un color, no para ser una
       funcion de riesgo. Aca: a mas centimetros, mas aporte, siempre.

    Lo que la senal NO afirma: que el agua este sobre la calzada. El nivel de
    evacuacion es el de la poblacion ribereña; la ruta puede estar terraplenada
    varios metros por encima. Por eso `rio_umbral` esta en `senales_hidricas` y
    la trampa del puente la topea igual que a las demas.
    """
    if not nivel:
        return None
    r = cfg.get("rio_umbral", {})
    rango = nivel.get("rango_cm")
    por_defecto = rango is None or float(rango) <= 0
    if por_defecto:
        # 8 de las 92 estaciones publican alerta pero no evacuacion. Se usa la
        # mediana de las que si la publican, y queda marcado en la evidencia:
        # es lo unico que se puede hacer sin inventar un umbral por estacion.
        rango = float(r.get("rango_cm_defecto", 50.0))
    valor = rampa(
        nivel.get("sobre_alerta_cm"), 0.0, float(rango), float(r.get("peso_max", 0.55))
    )
    if valor <= 0:
        # Exactamente EN el nivel de alerta el aporte es cero por construccion:
        # la rampa arranca ahi. El tramo igual puede recibir el prior.
        return None
    return Aporte(
        "rio_umbral",
        valor,
        dict(nivel) | {"rango_cm_aplicado": round(float(rango), 1),
                       "rango_por_defecto": por_defecto},
        fenomeno=fenomeno_de_senal("rio_umbral", cfg),
        rol=rol_de_senal("rio_umbral", cfg, "observacion"),
    )


def aporte_pna_umbral(nivel: dict | None, cfg: dict) -> Aporte | None:
    """Nivel de un puerto de Prefectura contra el umbral oficial de ESE puerto.

    Misma construccion que `aporte_rio_umbral` —rampa de alerta a evacuacion,
    monotona y continua, sin ningun numero nuestro en los extremos— sobre otro
    organismo, otro catalogo de puntos y **otra unidad: metros**.

    Por que existe teniendo `rio_umbral`, y hasta donde llega: de los 722
    tramos que cubre Prefectura a 15 km, **631 ya los cubria el INA**. La
    cobertura nueva son 91 tramos. En los 631 solapados no aporta
    corroboracion: declara el mismo rol (`observacion`) que `rio_umbral`, y el
    factor de corroboracion cuenta ROLES distintos, no fuentes. Lo que hace ahi
    es entrar al maximo del fenomeno — si el puerto esta sobre su alerta y la
    estacion del INA mas cercana no, el tramo deja de estar mudo.

    Lo que la senal NO afirma, igual que su gemela: que el agua este sobre la
    calzada. El nivel de evacuacion de un puerto es el de la poblacion
    ribereña. Como declara `fenomeno = crecida`, la trampa del puente la atenua
    y la topea junto con el resto de lo hidrico sin necesidad de nombrarla.
    """
    if not nivel:
        return None
    r = cfg.get("pna_umbral", {})
    if not r.get("habilitada", False):
        return None
    rango = nivel.get("rango_m")
    por_defecto = rango is None or float(rango) <= 0
    if por_defecto:
        rango = float(r.get("rango_m_defecto", 0.50))
    valor = rampa(
        nivel.get("sobre_alerta_m"), 0.0, float(rango), float(r.get("peso_max", 0.55))
    )
    if valor <= 0:
        # Exactamente EN el nivel de alerta el aporte es cero por construccion,
        # igual que en `rio_umbral`. Hoy es un caso real y no teorico: BOCA
        # GUALEGUAYCHU esta clavado en su alerta (2,900 sobre 2,900).
        return None
    return Aporte(
        "pna_umbral",
        valor,
        dict(nivel) | {"rango_m_aplicado": round(float(rango), 3),
                       "rango_por_defecto": por_defecto},
        fenomeno=fenomeno_de_senal("pna_umbral", cfg),
        rol=rol_de_senal("pna_umbral", cfg, "observacion"),
    )


def aporte_rio_pronostico(pronostico: dict | None, cfg: dict) -> Aporte | None:
    """Nivel PRONOSTICADO por el INA contra su propio umbral oficial, dentro
    de la ventana de la amenaza.

    `pronostico` viene de `_leer_pronostico_nivel_por_tramo`: {estacion,
    codigo_estacion, rio, serie_id, valor_cm, nivel_alerta_cm,
    nivel_evacuacion_cm, sobre_alerta_cm, cruza_alerta, cruza_evacuacion,
    valido_en, emitido_en, dist_ruta_km}.

    Es el rol `pronostico OFICIAL ARGENTINO` de `crecida` que
    `reglas_probabilidad.yaml` dejaba anotado como pendiente en el bloque
    `rio_umbral` ("Cuando llegue el pronostico del INA es un bloque nuevo con
    su propio peso"): MISMO umbral oficial que `rio_umbral`, pero mirando lo
    que el propio organismo dice que va a pasar en vez de lo que midio hoy.
    Hermanas geometricamente (mismo radio estacion-tramo) y por fuente (las
    dos son INA), pero con ROLES distintos: `rio_umbral` es `observacion` y
    esta es `pronostico`, asi que las dos pueden corroborarse entre si dentro
    del mismo fenomeno `crecida` -- exactamente el caso que la v3 dice que
    quiere premiar.

    ENCENDIDA EL 2026-08-20 contra `docs/validacion_rio_pronostico.md`: sobre
    52 corridas en 6 dias le gana a la persistencia a 24-48 h (+47,6 %) y a
    48-72 h (+78,4 %), con 3 aciertos, 1 falsa alarma y 0 sorpresas en 12
    corridas clasificables. El join estacion-tramo se habia verificado en vivo
    el 2026-08-17 contra `estaciones_hidro.codigo`, no `.serie_id` (ver
    `sources/ina_pronostico/FUENTE.md`).

    DOS ADVERTENCIAS QUE VIAJAN CON LA SEÑAL, las dos medidas: por debajo de
    24 h es PEOR que la persistencia (-16,3 %), y sobreestima de forma
    sistematica (+9 a +20 cm en los cuatro bins), o sea que falla hacia la
    falsa alarma y no hacia la sorpresa. De la segunda sale el tope de abajo.
    N = 12 corridas: es evidencia para encender, no una calibracion.

    DOS PESOS DISCRETOS, no una rampa como `rio_umbral`: el ensamble que trae
    `datosProno` no viene con percentiles con nombre (ver FUENTE.md, "El
    ensamble") y el ingestor ya lo colapso al MAXIMO; construir una rampa
    lineal encima de un maximo sin metadatos de dispersion seria una segunda
    interpolacion sin base. Se usa el peor cruce dentro de la ventana:
    `evacuacion` si el maximo pronosticado llega al nivel de evacuacion de esa
    estacion, `alerta` si solo llega al de alerta.
    """
    if not pronostico:
        return None
    r = cfg.get("rio_pronostico", {})
    if not r.get("habilitada", False):
        return None

    # TOPE POR BANDA ESTRECHA. No se reclama `evacuacion` cuando la distancia
    # entre los dos umbrales de esa estacion cabe dentro del error conocido de
    # la fuente: el pronostico del INA sobreestima de forma sistematica (+18 a
    # +20 cm segun `docs/validacion_rio_pronostico.md`) y hay estaciones con
    # banda de 20 cm justos (Zarate 200/220, Reconquista 510/530). Ahi el
    # salto de 0,35 a 0,50 lo produciria el sesgo, no el rio.
    #
    # No se descarta la lectura ni se apaga la señal: se emite con el peso de
    # `alerta`, y queda escrito en la evidencia POR QUE, para que un backtest
    # no lea un `cruza_evacuacion: true` sin explicacion.
    detalle = dict(pronostico)
    cruza_evac = bool(pronostico.get("cruza_evacuacion"))
    banda_min = float(r.get("banda_evacuacion_min_cm", 0) or 0)
    alerta_cm = pronostico.get("nivel_alerta_cm")
    evac_cm = pronostico.get("nivel_evacuacion_cm")
    banda_cm = (
        float(evac_cm) - float(alerta_cm)
        if evac_cm is not None and alerta_cm is not None
        else None
    )
    if cruza_evac and banda_cm is not None and banda_cm <= banda_min:
        cruza_evac = False
        detalle["evacuacion_topada"] = True
        detalle["banda_cm"] = round(banda_cm, 1)
        detalle["motivo_tope"] = (
            f"la banda alerta->evacuacion ({banda_cm:.0f} cm) no supera el sesgo "
            f"medido de la fuente ({banda_min:.0f} cm)"
        )

    peso = float(r.get("evacuacion", 0.50)) if cruza_evac else float(r.get("alerta", 0.35))
    if peso <= 0:
        return None
    return Aporte(
        "rio_pronostico",
        peso,
        detalle,
        fenomeno=fenomeno_de_senal("rio_pronostico", cfg),
        rol=rol_de_senal("rio_pronostico", cfg, "pronostico"),
    )


def aporte_prior_crecida(
    prior: dict | None,
    ventana_horas: int,
    cfg: dict,
) -> Aporte | None:
    """Cada cuanto, en ESTE punto, el rio supera su nivel de alerta oficial.

    `prior` viene de `_leer_prior_crecida`: {estacion, tasa_diaria, dias,
    dias_alerta, ...}, calculado sobre 30 años de serie del INA (`es_historico`)
    contra el MISMO umbral oficial que usa la senal en vivo.

    Es la unica tasa base del observatorio que no esta cortocircuitada por falta
    de historia: `aporte_tasa_base` cuenta eventos reportados por tramo y hay
    menos de un dia de esos. Acá hay 711.583 estacion-dia.

    DOS DECISIONES QUE CAMBIAN EL RESULTADO:

    * **Declara `fenomeno = crecida`**, asi que dentro de ese fenomeno la v3 lo
      combina por MAXIMO con la lectura en vivo: el prior es un PISO y nunca un
      sumando. Si hoy el rio esta sobre el umbral, la lectura de hoy manda y el
      prior desaparece de la cuenta. Sumarlos seria contar dos veces la misma
      crecida (una vez medida y otra vez promediada).
    * **No declara rol.** Una climatologia no es una mirada independiente sobre
      el hecho de hoy: si declarara `observacion` corroboraria falsamente al
      pronostico de GloFAS sobre el mismo tramo sin que nadie haya mirado el rio.

    El factor `peso_max` es P(tramo no transitable | el rio de al lado esta sobre
    su nivel de alerta) y NO esta medido. Es bajo a proposito: el prior dice
    "aca pasa seguido", no "esta pasando".
    """
    if not prior:
        return None
    p = (cfg.get("rio_umbral", {}).get("prior")) or {}
    tasa = prior.get("tasa_diaria")
    if not tasa:
        return None
    if float(prior.get("dias") or 0) < float(p.get("dias_minimos", 365)):
        return None
    # P(al menos un dia de la ventana con el rio sobre el umbral), acotada a 1:
    # misma forma que `aporte_tasa_base`, que escala la frecuencia a la ventana.
    p_ventana = min(1.0, float(tasa) * (ventana_horas / 24.0))
    valor = p_ventana * float(p.get("peso_max", 0.10))
    if valor <= 0:
        return None
    return Aporte(
        "prior_crecida",
        valor,
        dict(prior) | {"probabilidad_ventana": round(p_ventana, 4)},
        fenomeno=fenomeno_de_senal("prior_crecida", cfg),
        # Sin rol a proposito: ver el docstring y el bloque `correlacion` del YAML.
        rol=None,
    )


def aporte_caudal(crecida: dict | None, cfg: dict) -> Aporte | None:
    """Crecimiento RELATIVO del caudal pronosticado dentro de la ventana.

    `crecida` viene de `_leer_crecidas_pronosticadas`:
    {punto, caudal_hoy, caudal_max, razon, dispersion, fecha_pico, ...}.

    La senal es una RAZON y nunca un valor absoluto, y eso no es una eleccion
    estetica: GloFAS dice cuantos m3/s vienen, y convertir eso en "tramo no
    transitable" necesita la curva nivel-caudal del punto y la cota de calzada,
    que no tenemos. La API tampoco publica umbral de inundacion ni periodo de
    retorno. Un umbral absoluto en m3/s seria un numero inventado y produciria
    cortes falsos. "Por ahi va a pasar el doble de agua que hoy" es, en cambio,
    algo que la fuente sostiene.

    Se pondera por la dispersion del ensamble de 50 miembros ((p75-p25)/caudal):
    cuanto mas abierta la banda, menos se le cree. Ademas los dos puntos aguas
    abajo de represas (Concordia, Posadas) pronostican el agua que LLEGA, no la
    que el operador suelta: otra razon para que el techo de esta senal sea bajo.
    """
    if not crecida:
        return None
    c = cfg.get("caudal", {})
    valor = rampa(
        crecida.get("razon"),
        float(c.get("razon_min", 1.3)),
        float(c.get("razon_max", 2.5)),
        float(c.get("peso_max", 0.3)),
    )
    if valor <= 0:
        return None
    dispersion = crecida.get("dispersion")
    factor = 1.0
    if dispersion is not None:
        piso = float(c.get("piso_factor_dispersion", 0.4))
        factor = max(piso, min(1.0, 1.0 - float(dispersion)))
        valor *= factor
    return Aporte(
        "caudal",
        valor,
        dict(crecida) | {"factor_dispersion": round(factor, 4)},
        fenomeno=fenomeno_de_senal("caudal", cfg),
        rol=rol_de_senal("caudal", cfg, "pronostico"),
    )


def aporte_tasa_base(
    eventos_historicos: int,
    dias_observados: float,
    ventana_horas: int,
    cfg: dict,
) -> Aporte | None:
    """Frecuencia historica del tramo, escalada a la ventana.

    Con dias de datos esto da 0 para casi todos los tramos y esta bien: es la
    respuesta honesta. `dias_minimos` es un cortocircuito explicito para no
    dividir por un denominador ridiculo ni inventar un prior alto.
    """
    tb = cfg.get("tasa_base", {})
    dias_minimos = float(tb.get("dias_minimos", 7))
    if not eventos_historicos or dias_observados < dias_minimos or dias_observados <= 0:
        return None
    por_dia = eventos_historicos / dias_observados
    valor = min(float(tb.get("tope", 0.15)), por_dia * (ventana_horas / 24.0))
    if valor <= 0:
        return None
    return Aporte(
        "tasa_base",
        valor,
        {
            "eventos_historicos": eventos_historicos,
            "dias_observados": round(dias_observados, 2),
            "eventos_por_dia": round(por_dia, 4),
        },
    )


# ---------------------------------------------------------------------------
# EXPOSICION, VULNERABILIDAD, RIESGO
# ---------------------------------------------------------------------------
# Todo lo de este bloque corre DESPUES de que la probabilidad y el estado ya
# estan decididos, y no puede modificarlos: son funciones que reciben la
# probabilidad ya calculada y devuelven un numero nuevo. Esa separacion no es
# estilistica — es la garantia de que `amenazas.probabilidad` sigue queriendo
# decir P(tramo no transitable) y que la serie historica sigue siendo
# comparable contra el catalogo `impactos`.


def factor_vulnerabilidad(
    tiene_puente: bool,
    prior_crecida: dict | None,
    cfg: dict,
) -> tuple[float, dict]:
    """(factor >= 1, detalle) segun lo que sabemos de la fragilidad del tramo.

    Se construye SOLO con datos que ya estan en la base y arranca en la base
    (1,00), que significa "no sabemos nada malo de este tramo". Un default de
    1,00 es la unica opcion honesta: cualquier otro numero estaria afirmando
    algo sobre los 20.000 tramos de los que no tenemos ningun atributo.

    Dos motivos hoy, los dos del YAML:

    * **Puente con limitacion de peso.** Cuello de botella estructural: el
      camion pesado ya esta restringido ahi en dia normal. NO es doble conteo
      con la trampa del puente, que baja la probabilidad por una razon
      EPISTEMICA (no distinguimos agua sobre calzada de agua bajo el tablero);
      esto sube la vulnerabilidad por una razon de CONSECUENCIA. Ver el YAML.
    * **Tasa base historica de crecida** (`prior_crecida_estacion`, 30 años del
      INA). Es la unica tasa base real del observatorio. Solapa con el aporte
      `prior_crecida` de la probabilidad y eso queda declarado en el YAML: no
      se disimula, se anota como lo primero a revisar cuando haya calibracion.
    """
    v = cfg.get("vulnerabilidad") or {}
    base = float(v.get("base", 1.0))
    factor = base
    motivos: list[dict] = []

    if tiene_puente:
        inc = float(v.get("puente_limitado", 0.0))
        if inc > 0:
            factor += inc
            motivos.append(
                {
                    "motivo": "puente_limitado",
                    "incremento": round(inc, 4),
                    "glosa": "el tramo tiene un puente con limitación de peso "
                             "(`puentes_limitados`): cuello de botella sin alternativa",
                }
            )

    p = v.get("prior_crecida") or {}
    tasa = (prior_crecida or {}).get("tasa_diaria")
    inc = rampa(
        tasa,
        float(p.get("tasa_min", 0.01)),
        float(p.get("tasa_max", 0.15)),
        float(p.get("incremento_max", 0.0)),
    )
    if inc > 0:
        factor += inc
        motivos.append(
            {
                "motivo": "prior_crecida",
                "incremento": round(inc, 4),
                "tasa_diaria": round(float(tasa), 4),
                "estacion": (prior_crecida or {}).get("estacion"),
                "dias": (prior_crecida or {}).get("dias"),
                "glosa": "tasa base histórica de crecida del punto (INA, 30 años)",
            }
        )

    tope = float(v.get("tope", factor))
    factor = min(factor, tope)
    return factor, {
        "base": round(base, 4),
        "factor": round(factor, 4),
        "tope": round(tope, 4),
        "motivos": motivos,
        "sobre_la_base": factor > base,
    }


def calcular_riesgo(
    probabilidad: float,
    exposicion: float | None,
    vulnerabilidad: float,
    cfg: dict,
) -> float | None:
    """`probabilidad x exposicion x vulnerabilidad`, o `None` sin exposicion.

    **`None` y no 0.** Es la trampa clasica del modelo multiplicativo: con
    exposicion cero cualquier riesgo da cero, y "no sabemos cuanto transito pasa
    por aca" no es "no pasa nadie". Un tramo sin TMDA queda sin riesgo, se
    ordena por probabilidad y la pantalla lo dice; no se hunde al fondo de la
    lista con un cero que nadie midio.
    """
    if exposicion is None:
        return None
    tope = float((cfg.get("riesgo") or {}).get("tope", 1.0))
    valor = float(probabilidad) * float(exposicion) * float(vulnerabilidad)
    return round(max(0.0, min(tope, valor)), 4)


def anotar_riesgo(
    amenaza: Amenaza,
    exposicion: float | None,
    tiene_puente: bool,
    prior_crecida: dict | None,
    cfg: dict,
) -> Amenaza:
    """Le cuelga a la amenaza exposicion/vulnerabilidad/riesgo. No toca nada mas.

    Se llama DESPUES de construir la amenaza, con la probabilidad y el estado ya
    fijados. La firma recibe la amenaza ya hecha justamente para que no exista
    ningun camino por el cual la exposicion pueda influir en el estado.
    """
    factor, detalle = factor_vulnerabilidad(tiene_puente, prior_crecida, cfg)
    amenaza.exposicion = exposicion
    amenaza.vulnerabilidad = round(factor, 3)
    amenaza.riesgo = calcular_riesgo(amenaza.probabilidad, exposicion, factor, cfg)
    amenaza.riesgo_detalle = detalle | {
        "exposicion": exposicion,
        "riesgo": amenaza.riesgo,
        # Que la exposicion sea desconocida es informacion, no un hueco: se dice
        # en la propia fila para que la UI no tenga que adivinarlo.
        "exposicion_desconocida": exposicion is None,
    }
    return amenaza


def estado_por_probabilidad(probabilidad: float, cfg: dict) -> str:
    u = cfg.get("umbrales", {})
    if probabilidad >= float(u.get("critical", 0.85)):
        return "CRITICAL"
    if probabilidad >= float(u.get("warning", 0.65)):
        return "WARNING"
    if probabilidad >= float(u.get("watch", 0.40)):
        return "WATCH"
    return "INFO"


def anotar_lecturas_negativas(desglose: dict, lecturas: list[Aporte]) -> dict:
    """Le cuelga a cada fenomeno del desglose la observacion que dio VERDE (v4).

    Solo si el fenomeno esta en el desglose: una estacion que mide calma no dice
    nada de una amenaza de fuego. No toca ningun numero; es rastro. Es lo que
    convierte la penalidad `pronostico_en_curso_sin_respaldo` de "nadie lo vio"
    en "la estacion X a Y km midio Z y no lo vio".
    """
    for lectura in lecturas:
        item = desglose.get(lectura.fenomeno or lectura.senal)
        if item is None:
            continue
        item["observacion_negativa"] = {
            "senal": lectura.senal,
            "nivel": lectura.detalle.get("nivel"),
            "estacion": lectura.detalle.get("estacion"),
            "distancia_km": lectura.detalle.get("distancia_km"),
            "medido_en": lectura.detalle.get("medido_en"),
            "horas_desde_medicion": lectura.detalle.get("horas_desde_medicion"),
            "magnitud": (
                lectura.detalle.get("viento_kmh")
                if lectura.senal == "viento_observado"
                else lectura.detalle.get("precipitacion_mm")
            ),
            "confirma": False,
        }
    return desglose


def evaluar_tramo(
    tramo_id: int,
    eventos: list[dict],
    clima: dict | None,
    subida_rio: dict | None,
    tasa_base: tuple[int, float],
    tiene_puente: bool,
    ventana_horas: int,
    desde: datetime,
    cfg: dict,
    ahora: datetime | None = None,
    ruta_tramo: str | None = None,
    crecida_caudal: dict | None = None,
    zona: dict | None = None,
    visibilidad: dict | None = None,
    nivel_umbral: dict | None = None,
    nivel_pna: dict | None = None,
    prior_crecida: dict | None = None,
    pronostico_nivel: dict | None = None,
    indice_fuego: dict | None = None,
    ensemble: dict | None = None,
    foco_calor: dict | None = None,
    exposicion: float | None = None,
    viento_obs: dict | None = None,
    lluvia_obs: dict | None = None,
    antecedente: dict | None = None,
    humo: dict | None = None,
    # Estaciones sin umbral oficial, asociadas por geometria. EN SOMBRA.
    subida_rio_tramo: dict | None = None,
) -> Amenaza | None:
    """Evalua un tramo para una ventana. `None` si no hay ninguna senal.

    `exposicion` NO participa del calculo: entra por el ultimo parametro de la
    v3, se usa en `anotar_riesgo` sobre la amenaza YA construida y no toca
    `probabilidad` ni `estado`. Es la separacion que mantiene verificable la
    probabilidad.

    v4: `viento_obs` y `lluvia_obs` son el segundo ojo (observacion) de viento y
    lluvia; `antecedente` y `humo` alimentan MODULADORES, que no aportan por si
    solos (ver `resolver_moduladores`).

    Un cierre que una guarda no dejo forzar (A-8) NO desaparece: se declara en
    `procedencia.cierres_no_forzados` de la amenaza que igual se construye. El
    evento sigue entrando al calculo normal por `aporte_evento` con el peso alto
    de su tipo, asi que abstenerse baja la amenaza de CRITICAL a lo que el
    modelo diga, no a nada.

    `pronostico_nivel` es el rol `pronostico OFICIAL ARGENTINO` de `crecida`
    que `reglas_probabilidad.yaml` dejaba anotado como pendiente en el bloque
    `rio_umbral`: nivel PRONOSTICADO por el propio INA contra su mismo umbral
    oficial (`aporte_rio_pronostico`, señal `rio_pronostico`, apagada por
    defecto — ver `sources/ina_pronostico/FUENTE.md`).
    """
    ahora = ahora or desde
    hasta = desde + timedelta(hours=ventana_horas)

    # ------------------------------------------------------------------
    # BLOQUEO DURO, antes del calculo.
    # ------------------------------------------------------------------
    # Las dos mitades de la misma decision, y se calculan juntas: los cierres
    # que SI fuerzan y los que afirmaron un cierre y una guarda no dejo forzar.
    # La segunda se declara en la amenaza (`procedencia.cierres_no_forzados`)
    # tanto si al final hubo bloqueo duro por otro evento como si no: una
    # amenaza que dejo de ser CRITICAL por una guarda no puede parecer una que
    # nunca tuvo un cierre encima.
    cierres = [e for e in eventos if es_cierre_confirmado(e, desde, hasta, cfg, ruta_tramo)]
    no_forzados = abstenciones_de_cierre(eventos, desde, hasta, cfg, ruta_tramo)
    if cierres:
        cc = cfg.get("cierre_confirmado", {})
        aportes = [
            Aporte(
                "cierre_confirmado",
                float(cc.get("probabilidad", 1.0)),
                {
                    "event_id": e.get("id"),
                    "revisado_en": e.get("revisado_en"),
                    "tipo": e.get("tipo"),
                    "ruta": e.get("ruta"),
                    "fuentes": [p["clave"]] if p else sorted(set(e.get("fuentes") or [])),
                    "resumen": ((p or {}).get("descripcion_original") or e.get("resumen") or "")[:200],
                    "metodo_match": e.get("metodo_match"),
                    "observation_ids": [p["id"]] if p else (e.get("observaciones") or []),
                    "raw_document_id": p["raw_document_id"] if p else None,
                    "naturaleza": (p or e).get("naturaleza_ventana"),
                    "ocurrido_desde": (p or e).get("ocurrido_desde"),
                    "ocurrido_hasta": (p or e).get("ocurrido_hasta"),
                    "publicado_en": (p or e).get("publicado_en"),
                },
                event_id=e.get("id"),
                observation_id=p["id"] if p else e.get("ultima_observacion"),
            )
            for e in cierres
            for p in (e.get("parte_cierre"),)
        ]
        # Sin fenomeno a proposito: el cierre confirmado no es una lectura de un
        # fenomeno sino un hecho de autoridad, y su probabilidad esta forzada.
        # El desglose se arma igual para que la evidencia tenga la misma forma.
        #
        # La procedencia SI se anota, y en este camino es lo mas informativo que
        # hay: el 1,00 no es un numero calibrado, es una definicion
        # (`afirmacion_de_autoridad`). Sin esto, el unico estado que el sistema
        # afirma con certeza seria tambien el unico sin declarar de que esta
        # hecho.
        atenuar_por_distancia(aportes, cfg)
        anotar_procedencias(aportes, cfg, zona)
        composicion = composicion_de_aportes(aportes, cfg)
        if no_forzados:
            composicion["cierres_no_forzados"] = no_forzados
        return anotar_riesgo(
            Amenaza(
                tramo_id=tramo_id,
                ventana_horas=ventana_horas,
                desde=desde,
                hasta=hasta,
                probabilidad=float(cc.get("probabilidad", 1.0)),
                estado="CRITICAL",
                forzada_por_cierre=True,
                aportes=aportes,
                senales=combinar_aportes(aportes, cfg)[1],
                composicion=composicion["composicion"],
                procedencia=composicion,
            ),
            # Un cierre confirmado tambien tiene riesgo, y es justamente donde
            # mas importa el orden: 26 tramos CRITICAL con el mismo 1,00 de
            # probabilidad no son 26 problemas del mismo tamaño.
            exposicion,
            tiene_puente,
            prior_crecida,
            cfg,
        )

    aportes: list[Aporte] = []
    lecturas: list[Aporte] = []
    for evento in eventos:
        ap = aporte_evento(evento, desde, hasta, cfg, ahora, ruta_tramo)
        if ap is not None and ap.valor > 0:
            aportes.append(ap)
    aportes.extend(aportes_clima(clima, cfg, zona, ahora))
    ap_vis = aporte_visibilidad(visibilidad, ventana_horas, cfg)
    if ap_vis is not None:
        aportes.append(ap_vis)
    # EN SOMBRA (`correlacion.senales_en_sombra`): se calcula y se guarda, pero
    # `combinar_aportes` lo manda a su propio grupo y no lo deja decidir. Es la
    # unica senal del motor cuyo valor no pasa por un peso nuestro: es la
    # fraccion de miembros del ensemble que superan el umbral del SMN.
    ap_ens = aporte_ensemble(ensemble, cfg)
    if ap_ens is not None:
        aportes.append(ap_ens)
    # v4: el segundo ojo de viento y de lluvia. Comparten fenomeno con el
    # pronostico, asi que `combinar_aportes` los combina por MAXIMO x
    # corroboracion, nunca por suma. La lectura VERDE no aporta ni corrobora,
    # pero queda escrita.
    ap_viento, verde_viento = aporte_viento_observado(viento_obs, ventana_horas, cfg, zona)
    if ap_viento is not None:
        aportes.append(ap_viento)
    if verde_viento is not None:
        lecturas.append(verde_viento)
    ap_lluvia, verde_lluvia = aporte_lluvia_observada(lluvia_obs, ventana_horas, cfg, zona)
    if ap_lluvia is not None:
        aportes.append(ap_lluvia)
    if verde_lluvia is not None:
        lecturas.append(verde_lluvia)
    ap_rio = aporte_rio(subida_rio, ventana_horas, cfg)
    # EN SOMBRA (`correlacion.senales_en_sombra`): misma rampa que `rio` pero
    # sobre las estaciones sin umbral oficial, asociadas por geometria. Se
    # calcula y se persiste; `combinar_aportes` la manda a `crecida_sombra` y no
    # la deja decidir hasta tener la comparacion escrita.
    ap_rio_rel = aporte_rio(subida_rio_tramo, ventana_horas, cfg, senal="rio_relativo")
    if ap_rio is not None:
        aportes.append(ap_rio)
    if ap_rio_rel is not None:
        aportes.append(ap_rio_rel)
    ap_umbral = aporte_rio_umbral(nivel_umbral, cfg)
    if ap_umbral is not None:
        aportes.append(ap_umbral)
    ap_pna = aporte_pna_umbral(nivel_pna, cfg)
    if ap_pna is not None:
        aportes.append(ap_pna)
    ap_prior = aporte_prior_crecida(prior_crecida, ventana_horas, cfg)
    if ap_prior is not None:
        aportes.append(ap_prior)
    ap_caudal = aporte_caudal(crecida_caudal, cfg)
    if ap_caudal is not None:
        aportes.append(ap_caudal)
    ap_pronostico = aporte_rio_pronostico(pronostico_nivel, cfg)
    if ap_pronostico is not None:
        aportes.append(ap_pronostico)
    # Los dos roles de `fuego` que no son eventos. El tercero (el incendio
    # reportado por `snmf`) ya entro arriba por `aporte_evento`, y los tres
    # comparten fenomeno: se combinan por MAXIMO y no por noisy-OR, que es lo
    # que impide contar el mismo fuego tres veces.
    ap_indice = aporte_indice_fuego(indice_fuego, cfg, ahora)
    if ap_indice is not None:
        aportes.append(ap_indice)
    ap_foco = aporte_foco_calor(foco_calor, cfg, ahora)
    if ap_foco is not None:
        aportes.append(ap_foco)
    ap_base = aporte_tasa_base(tasa_base[0], tasa_base[1], ventana_horas, cfg)
    if ap_base is not None:
        aportes.append(ap_base)

    aportes = [a for a in aportes if a.valor > 0]
    if not aportes:
        # Sin señal no hay amenaza, y un modulador no puede crearla: el suelo
        # saturado no corta nada por si solo.
        return None

    respaldo = (
        confirmacion_puente(eventos, desde, hasta, ruta_tramo, tramo_id, cfg)
        if tiene_puente else None
    )
    # v4: la trampa del puente, la precipitacion antecedente y el humo entran
    # por la misma puerta. Se resuelven aca (dato -> factor) y actuan adentro de
    # `combinar_aportes`, por fenomeno, con tope y dejando rastro.
    moduladores = resolver_moduladores(
        cfg,
        tiene_puente=tiene_puente,
        confirmado=respaldo is not None,
        antecedente=antecedente,
        humo=humo,
    )
    for modulador in moduladores:
        if respaldo and modulador.nombre == "puente":
            modulador.detalle["confirmacion"] = respaldo

    # ANTES de combinar: la procedencia tiene que estar resuelta cuando
    # `combinar_aportes` arma el desglose que se persiste, porque ese desglose es
    # el que lee la pantalla. Si se anotara despues, `amenazas.senales` saldria
    # sin procedencia y la unica forma de verla seria la tabla de evidencia.
    # ANTES de anotar y de combinar: la atenuacion cambia el VALOR del aporte, y
    # el desglose que se persiste tiene que mostrar el valor ya atenuado o la
    # ficha diria un numero y la probabilidad saldria de otro.
    atenuar_por_distancia(aportes, cfg)
    atenuar_por_distancia(lecturas, cfg)
    anotar_procedencias(aportes, cfg, zona)
    anotar_procedencias(lecturas, cfg, zona)
    composicion = composicion_de_aportes(aportes, cfg)
    if no_forzados:
        composicion["cierres_no_forzados"] = no_forzados

    cruda, desglose = combinar_aportes(aportes, cfg, moduladores)
    # Una lectura verde solo dice algo FRENTE a un pronostico o un reporte del
    # mismo fenomeno: una estacion en calma no es evidencia de una amenaza de
    # fuego, y persistirla ahi seria ruido (medido: 1.841 filas por ventana
    # colgadas de amenazas que no hablaban de viento).
    lecturas = [l for l in lecturas if (l.fenomeno or l.senal) in desglose]
    anotar_lecturas_negativas(desglose, lecturas)
    probabilidad = min(float(cfg.get("tope_probabilidad", 0.99)), cruda)
    # El estado sale de la probabilidad y SOLO de la probabilidad. La exposicion
    # entra recien en la linea siguiente, sobre la amenaza ya construida.
    return anotar_riesgo(
        Amenaza(
            tramo_id=tramo_id,
            ventana_horas=ventana_horas,
            desde=desde,
            hasta=hasta,
            probabilidad=round(probabilidad, 3),
            estado=estado_por_probabilidad(probabilidad, cfg),
            forzada_por_cierre=False,
            aportes=aportes,
            lecturas=lecturas,
            senales=desglose,
            composicion=composicion["composicion"],
            procedencia=composicion,
        ),
        exposicion,
        tiene_puente,
        prior_crecida,
        cfg,
    )


# ---------------------------------------------------------------------------
# Lectura de evidencia desde la base
# ---------------------------------------------------------------------------

# Los estados de `events` que ALIMENTAN la inferencia. No es lo mismo que
# "cuantos hechos vigentes hay": los tableros que cuentan eventos vigentes
# siguen contando solo `activo`, y esta constante no se usa ahi a proposito.
#
# `dudoso` entra (`dedup.estado_por_contradiccion`): es el lado NO oficial de
# una contradiccion contra una autoridad vial. Sigue siendo un hecho VIVO que
# alguien reporta, no un evento cerrado ni desmentido, y ya paga el precio de
# estar en disputa dentro de su propia `confianza` (-0.30, `confianza.yaml`).
# Como el aporte de un evento es proporcional a su confianza, un `dudoso` pesa
# poco pero no desaparece — que es exactamente lo que se busca. Esconderlo
# seria peor en las dos direcciones: si la autoridad tiene razon el aporte ya
# es minusculo, y si la que esta desactualizada es la pagina oficial nos
# quedariamos sin la unica advertencia que teniamos. Misma decision declarada
# que `eventos_sin_ubicacion` y `cobertura_degradada`: se cuenta y se marca, no
# se tapa (el detalle del aporte lleva `estado_evento`, ver `aporte_de_evento`).
#
# `vencido` y `desmentido` NO entran: uno ya termino y el otro es veredicto
# humano de que el hecho era falso. El filtro se abre a `dudoso` y a nada mas.
ESTADOS_QUE_ALIMENTAN = ("activo", "dudoso")

# El mismo criterio como fragmento SQL, para interpolar en los `WHERE`. Se
# interpola con f-string y no con parametro porque tiene que poder aparecer en
# constantes de modulo (`SQL_EVENTOS_SIN_UBICACION`, que lee tambien `cli.py`).
SQL_ESTADOS_QUE_ALIMENTAN = "('activo', 'dudoso')"


def _leer_eventos_activos(cur, ahora: datetime | None = None) -> dict[int, dict]:
    """Los eventos que alimentan la inferencia: `activo` y `dudoso`.

    Ver `ESTADOS_QUE_ALIMENTAN`. Se trae `estado` en el SELECT porque el aporte
    lo anota en su detalle: un `dudoso` no puede entrar de incognito.
    """
    cur.execute(
        """
        SELECT e.id,
               e.tipo::text                AS tipo,
               e.severidad::text           AS severidad,
               e.estado::text              AS estado,
               e.ruta,
               e.resumen,
               e.confianza,
               e.probabilidad_ocurrencia,
               e.ocurrido_desde,
               e.ocurrido_hasta,
               e.ultima_actualizacion,
               e.revisado_en,
               e.naturaleza_ventana::text  AS naturaleza_ventana,
               e.contradicciones,
               EXISTS (SELECT FROM revision_partes rp
                        WHERE rp.event_id=e.id AND rp.resuelta_en IS NULL) AS revision_pendiente,
               -- Cuanto abarca la geometria del evento, en km (diagonal de su
               -- caja). Lo lee `abstencion_cierre`: un cierre sin ruta cuya
               -- geometria abarca cientos de km no es un hecho localizado sino
               -- un defecto de dedup, y no puede forzar CRITICAL en ningun lado.
               -- Un punto da 0; NULL si el evento no tiene geometria.
               CASE WHEN e.geom IS NULL THEN NULL
                    ELSE ST_Length(ST_BoundingDiagonal(e.geom::geometry)::geography) / 1000.0
               END                         AS extension_km,
               CASE WHEN e.geom IS NULL THEN NULL
                    ELSE ST_GeometryType(e.geom::geometry)
               END                         AS tipo_geom,
               coalesce(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                        '{}') AS fuentes,
               coalesce(array_agg(DISTINCT coalesce(s.linaje_raiz, s.clave))
                        FILTER (WHERE s.clave IS NOT NULL), '{}') AS linajes,
               coalesce(array_agg(DISTINCT o.id) FILTER (WHERE o.id IS NOT NULL),
                        '{}') AS observaciones,
               (SELECT o2.id FROM observations o2
                 WHERE o2.event_id = e.id AND o2.creado_en <= %(corte)s
                 ORDER BY o2.creado_en DESC, o2.id DESC LIMIT 1) AS ultima_observacion
          FROM events e
          LEFT JOIN observations o ON o.event_id = e.id AND o.creado_en <= %(corte)s
          LEFT JOIN sources s      ON s.id = o.source_id
         WHERE e.primera_vez_visto <= %(corte)s
           AND e.ultima_actualizacion <= %(corte)s
           AND e.estado IN """
        + SQL_ESTADOS_QUE_ALIMENTAN
        + """
         GROUP BY e.id
        """,
        {"corte": ahora or datetime.now(timezone.utc)},
    )
    eventos = {}
    for fila in cur.fetchall():
        fila["fuentes"] = list(fila["fuentes"] or [])
        fila["observaciones"] = list(fila["observaciones"] or [])
        fila["confianza"] = float(fila["confianza"] or 0)
        if fila["probabilidad_ocurrencia"] is not None:
            fila["probabilidad_ocurrencia"] = float(fila["probabilidad_ocurrencia"])
        if fila.get("extension_km") is not None:
            fila["extension_km"] = float(fila["extension_km"])
        # Quien use este evento fuera de la corrida tampoco puede atribuir
        # un cierre sin resolver antes la observación de ese tramo y ventana.
        fila["parte_cierre"] = None
        eventos[fila["id"]] = fila
    return eventos


# Eventos que NO pueden entrar a ninguno de los dos indices de
# `matchear_eventos_tramos`: sin `geom` no hay match espacial y sin `km_desde`
# no hay match por progresiva. La condicion es que falten LAS DOS: con una sola
# de las dos el evento sigue matcheando como siempre.
#
# Mismo universo que el motor (`ESTADOS_QUE_ALIMENTAN`): esto cuenta a los que
# el motor QUISO usar y no pudo ubicar, asi que si un `dudoso` alimenta la
# inferencia, un `dudoso` sin ubicacion tiene que aparecer en el hueco.
SQL_EVENTOS_SIN_UBICACION = """
    SELECT e.id,
           e.tipo::text      AS tipo,
           e.severidad::text AS severidad,
           e.ruta,
           e.resumen,
           e.primera_vez_visto,
           e.ultima_actualizacion,
           coalesce(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                    '{}') AS fuentes
      FROM events e
      LEFT JOIN observations o ON o.event_id = e.id
      LEFT JOIN sources s      ON s.id = o.source_id
     WHERE e.estado IN """ + SQL_ESTADOS_QUE_ALIMENTAN + """
       AND e.geom IS NULL
       AND e.km_desde IS NULL
     GROUP BY e.id
     ORDER BY e.ultima_actualizacion DESC, e.id
"""


def eventos_sin_ubicacion_utilizable(cur) -> list[dict]:
    """Los eventos vivos que se caen del calculo por no tener donde caer.

    ABSTENCION DECLARADA, no imputacion. Un evento sin `geom` y sin `km_desde`
    no entra al indice espacial ni al kilometrico de `matchear_eventos_tramos`:
    no llega a ningun tramo, no aporta a ninguna amenaza y hasta ahora se caia
    **en silencio** — sin error, sin contador y sin log, detectable solo
    restando a mano `eventos_matcheados` de `eventos_activos`.

    Lo unico que se hace aca es dejar de esconder el numero. NO se le inventa
    ubicacion: ni la ruta entera, ni el centroide de la provincia, ni el tramo
    mas probable (`CLAUDE.md`: **nunca inferir km**). Es la misma figura que
    `sin_umbral` (tramo con clima pero sin region: la señal no se emite y se
    cuenta), `sin_fenomeno` en el desglose de aportes y `aplicado=False` en los
    moduladores: el sistema declara de que se abstiene en vez de rellenar.

    Se devuelve el detalle —id, tipo, ruta, fuentes— y no solo el conteo,
    porque el numero por si solo no es accionable: lo que hace falta es poder
    ir a mirar CUALES son y de QUE fuente vienen, que es lo que decide si el
    arreglo es del scraper, del extractor o del publicador.

    Es la misma consulta que muestran `cli.py cobertura` y `/cobertura` en el
    dashboard: los tres numeros tienen que coincidir siempre.
    """
    cur.execute(SQL_EVENTOS_SIN_UBICACION)
    filas = []
    for fila in cur.fetchall():
        fila["fuentes"] = list(fila["fuentes"] or [])
        filas.append(fila)
    return filas


# ---------------------------------------------------------------------------
# El OTRO hueco: eventos que SI tienen ubicacion y aun asi no llegan a un tramo
# ---------------------------------------------------------------------------
#
# `eventos_sin_ubicacion_utilizable` cuenta a los que no tenian donde caer.
# Pero la resta no cerraba: sobre 274 eventos vivos matcheaban 220, o sea 54 se
# caian, y solo 26 eran "sin ubicacion". Los otros 28 traen geometria o
# progresiva —el dato ESTA— y tampoco llegan a ningun tramo. Ese hueco es de
# otra naturaleza y se arregla en otro lugar, asi que se cuenta aparte y
# desagregado por CAUSA: sin la causa el numero no dice donde mirar.
#
# Las causas son mutuamente excluyentes y suman el total, para que
# `sin_ubicacion + con_ubicacion_sin_tramo + matcheados == vivos` cierre exacto.

# Tiene `km_desde` pero no `ruta`: no hay ruta sobre la que interpretar el km.
CAUSA_KM_SIN_RUTA = "km_sin_ruta"
# La `ruta` del evento no existe en `red_vial` con ese nombre. Es un problema de
# NOMBRE (o de una ruta que no cargamos), no de kilometro.
CAUSA_RUTA_DESCONOCIDA = "ruta_desconocida"
# La ruta existe en `red_vial` pero NINGUN tramo suyo tiene `km_oficial`, asi
# que el match por progresiva esta vedado por diseño (ver el docstring de
# `matchear_eventos_tramos`): en la red provincial el km de un tramo es un
# desplazamiento sobre la traza, no una progresiva oficial, y aceptarlo pondria
# "RP13 km 4" en la RP13 de las siete provincias que tienen una RP13.
#
# MEDIDO, y el resultado cierra la puerta: el arreglo tentador es acotar el match
# por `provincia` (los eventos la traen). No se puede, y no por falta de ganas.
#
#   * No hay con que validarlo: CERO mojones provinciales en `mojones_km`
#     (27.140 puntos, 107 rutas, todas nacionales) y CERO en `anclas_km` (70.556
#     de DNV). Tampoco hay un solo par (ruta provincial, km, coordenada) en
#     `aparcaderos`, `puentes_limitados`, `observations` ni `events`. La capa de
#     mojones de SINAME es de rutas nacionales por definicion.
#   * Se midio igual, por el unico camino disponible: correr EL MISMO algoritmo
#     provincial (`sources.red_vial.carga.tramos_provinciales`) sobre las rutas
#     NACIONALES, que son las unicas con verdad de referencia, y comparar el km
#     que ese eje le asigna a cada mojon contra el km oficial del mojon. Sobre
#     26.316 mojones de 77 rutas: mediana 311 km de error, p90 1.479 km, max
#     3.280 km. El 95,3 % de los mojones cae en OTRO tramo de 10 km. Aun en las
#     26 rutas que quedan en una sola cadena continua (sin error de
#     fragmentacion): mediana 127 km.
#   * La traza no es el problema; el EJE lo es. Quitando offset y signo por
#     cadena, el residual es de 0,29 km de mediana: 10 km de traza son 10 km de
#     progresiva. Lo que esta mal es de donde arranca y para donde crece el eje
#     — `_orientar` lo fuerza de oeste a este, y el 74 % de las cadenas corre AL
#     REVES que la progresiva oficial. Corregir origen y sentido pide un ancla
#     oficial, que es exactamente lo que no existe en provinciales.
#   * En la red provincial de `red_vial` el eje ademas no es continuo: 10,5 % de
#     los pares de tramos consecutivos saltan mas de 1 km en el terreno (maximo
#     1.711 km) y 14.713 km del eje no tienen ningun tramo.
#
# Con `tolerancia_km_refuerzo = 0` y tramos de 10 km, la tolerancia del match es
# de 10 km sin holgura: el error medido es uno o dos ordenes de magnitud mayor.
# El arreglo no recuperaria los 9 eventos, los ubicaria mal — y ubicar mal es
# peor que no ubicar (`CLAUDE.md`: **nunca inferir km**). De hecho ni siquiera
# los recuperaria: el evento 18 pide RP13 km 4-5 y en la RP13 de Cordoba el
# primer tramo es km 0-3,04 y el segundo km 10-11,7, asi que el km 4 cae en un
# hueco de la grilla; el 23 pide RP1 km 50 y esa ruta llega al km 42; y el 13938
# es RP2 de Buenos Aires, donde la traza la publica `DVP Buenos Aires`, que no
# esta en `PROVINCIA_POR_FDC` y por lo tanto tiene `provincia` en NULL.
#
# Que lo desbloquearia: una fuente de progresiva provincial (mojones o anclas de
# alguna DPV) que permita anclar origen y sentido por ruta y por provincia.
CAUSA_RUTA_SIN_KM_OFICIAL = "ruta_sin_km_oficial"
# La ruta tiene tramos con `km_oficial` y el km del evento cae fuera de todos.
CAUSA_KM_FUERA_DE_RANGO = "km_fuera_de_rango"
# Tiene geometria y el tramo mas cercano esta a mas de `radio_geom_m`.
CAUSA_GEOM_LEJOS = "geom_lejos"
# ABSTENCION DECLARADA, no una falla del matcheo (migracion 077). El evento es de
# un paso fronterizo que el catalogo `paso_continuidad_vial` clasifico como cruce
# por AGUA: no hay ruta que cruce, asi que no hay tramo al que llegar.
#
# Es la mitad de la decision que introdujo el radio de frontera. La otra mitad
# —un paso terrestre cuya traza termina antes del hito— se recupera ampliando el
# radio; este NO, y no por falta de radio: los mismos 5 km que rescatan a Agua
# Negra le colgarian a "Puerto Candelaria - Campichuelo" 3 tramos sobre la RN12 y
# una provincial. Eso no seria recuperar un hecho sino afirmar que la RN12 esta
# cortada porque no sale una lancha sobre el Parana.
#
# Se separa de `geom_lejos` porque dice algo distinto: `geom_lejos` es "el radio
# no alcanzo" (y quiza haya que revisarlo), esto es "decidimos no llegar". Mismo
# patron que `sin_umbral` y `cobertura_degradada`: la abstencion se declara y se
# cuenta, no se disfraza de dato faltante.
CAUSA_SIN_CONTINUIDAD_VIAL = "sin_continuidad_vial"

CAUSAS_SIN_TRAMO = (
    # La abstencion declarada va primera: es la unica de la lista que no es una
    # falla, y leerla al lado de las cuatro que si lo son invita a "arreglarla".
    CAUSA_SIN_CONTINUIDAD_VIAL,
    CAUSA_GEOM_LEJOS,
    CAUSA_RUTA_SIN_KM_OFICIAL,
    CAUSA_RUTA_DESCONOCIDA,
    CAUSA_KM_FUERA_DE_RANGO,
    CAUSA_KM_SIN_RUTA,
)

# Los valores del enum `continuidad_vial` (migracion 077). `terrestre` es el unico
# que habilita el radio de recupero; `fluvial` es el unico que cambia la causa. Un
# paso `desconocida` —o sin fila en el catalogo— no recibe ningun trato especial,
# que es la falla segura: en la duda, el radio estricto y la causa `geom_lejos`.
CONTINUIDAD_TERRESTRE = "terrestre"
CONTINUIDAD_FLUVIAL = "fluvial"

# Tope para medir a que distancia quedo un evento del tramo mas cercano. NO es
# un umbral de negocio: es un limite de COSTO. La distancia exacta a la red
# entera cuesta ~2,8 s con una banda de 100 km y ~1,4 s con 25 km, porque las
# geometrias de evento llegan a 11.000 vertices y `ST_Distance` sobre
# `geography` es esferoidal. Con 25 km alcanza para separar las dos historias
# que importan ("apenas afuera del radio" vs "no hay ruta ahi"). `distancia_m`
# en NULL con geometria presente significa **mas lejos que el tope**, no
# "sin dato".
#
# Desde la migracion 074 la distancia no se recalcula por lectura: la mide el
# trigger de `evento_match` cuando el evento no llega a ningun tramo, y este
# tope es el que se siembra en `match_geo_meta.tope_m`.
TOPE_DISTANCIA_DIAGNOSTICO_M = 25000


# ---------------------------------------------------------------------------
# El match evento<->tramo persistido (migracion 074)
# ---------------------------------------------------------------------------
#
# `ST_DWithin` sobre `geography` cuesta ~0,43 ms por par con geometrias de
# evento de hasta 11.060 vertices, y el match aparecia cuatro veces: una en cada
# `amenazas calcular` y tres en cada carga de `/cobertura`. Como `red_vial` es
# fija por diseño, el match es funcion pura de `events.geom` y lo mantiene un
# trigger; aca solo se LEE, y se verifica que lo persistido corresponda a la
# configuracion actual.


def estado_match(cur, cfg: dict) -> dict:
    """Con que parametros y cuando se construyo el match persistido.

    Devuelve tambien `desactualizado` y `motivo`, que es la unica pregunta que
    importa: un match calculado con otro radio, o de antes de que alguien
    recargara `red_vial`, NO es el match. Mostrarlo como si fuera de ahora seria
    peor que recalcularlo, asi que quien lee tiene que poder enterarse.
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_geom_m", 2000))
    frontera = int(m.get("radio_frontera_m", radio))
    tope = int(TOPE_DISTANCIA_DIAGNOSTICO_M)

    cur.execute(
        """
        SELECT radio_m, tope_m, radio_frontera_m, reconstruido_en, red_vial_tocada_en
          FROM match_geo_meta WHERE unica
        """
    )
    fila = cur.fetchone()
    if fila is None:
        return {
            "radio_m": None,
            "tope_m": None,
            "radio_frontera_m": None,
            "reconstruido_en": None,
            "red_vial_tocada_en": None,
            "radio_esperado": radio,
            "tope_esperado": tope,
            "radio_frontera_esperado": frontera,
            "desactualizado": True,
            "motivo": "sin_meta",
        }

    motivo = None
    # El radio de frontera entra a la comparacion por el mismo motivo que el
    # radio general: un match construido con otro radio de recupero no es este
    # match, y la diferencia se ve justamente en los eventos que estan al borde.
    if (
        int(fila["radio_m"]) != radio
        or int(fila["tope_m"]) != tope
        or int(fila["radio_frontera_m"]) != frontera
    ):
        motivo = "config_cambiada"
    elif (
        fila["red_vial_tocada_en"] is not None
        and fila["red_vial_tocada_en"] > fila["reconstruido_en"]
    ):
        motivo = "red_vial_cambiada"

    return {
        "radio_m": int(fila["radio_m"]),
        "tope_m": int(fila["tope_m"]),
        "radio_frontera_m": int(fila["radio_frontera_m"]),
        "reconstruido_en": fila["reconstruido_en"],
        "red_vial_tocada_en": fila["red_vial_tocada_en"],
        "radio_esperado": radio,
        "tope_esperado": tope,
        "radio_frontera_esperado": frontera,
        "desactualizado": motivo is not None,
        "motivo": motivo,
    }


def reconstruir_match(cur, cfg: dict) -> int:
    """Reconstruye el match completo con el radio, el tope y el radio de frontera.

    Escribe: sirve desde el motor y desde `red-vial cargar`, no desde una
    lectura. Medido el 2026-08-19 sobre 878 eventos y 9.388 observaciones con
    geometria (contra 20.345 tramos): **~2 min 43 s**, muy por encima de los
    ~15 s de la ultima vez que se midio (471 eventos) porque crece con las TRES
    tablas, no solo con eventos.

    El mismo dia, `ALTER DATABASE ... SET statement_timeout` quedo en 30 s de
    default (ver CLAUDE.md, incidente del cartesiano contra `red_vial`): esta
    es la UNICA operacion legitima que no entra ahi, asi que sube su propio
    limite con `SET LOCAL` antes de llamar a la funcion. Es `SET LOCAL` y no un
    tope permanente a proposito: dura lo que dura ESTA transaccion (la del
    motor o la de `red-vial cargar`), nunca una conexion entera.
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_geom_m", 2000))
    frontera = int(m.get("radio_frontera_m", radio))
    # El mismo invariante que el CHECK de `match_geo_meta`, chequeado acá para
    # que el error diga QUE hay que arreglar en el YAML. El radio de frontera
    # puede ampliar y nunca angostar: mas chico que el general haria que un paso
    # clasificado terrestre matchee MENOS que un evento cualquiera, o sea lo
    # contrario de lo que ese radio existe para hacer.
    if frontera < radio:
        raise ValueError(
            f"matching.radio_frontera_m ({frontera} m) no puede ser menor que "
            f"matching.radio_geom_m ({radio} m): es un radio de RECUPERO, sólo "
            "amplía. Igualalos para desactivar el recupero."
        )
    cur.execute("SET LOCAL statement_timeout = '10min'")
    cur.execute(
        "SELECT match_geo_reconstruir(%s, %s, %s) AS n",
        (radio, int(TOPE_DISTANCIA_DIAGNOSTICO_M), frontera),
    )
    return cur.fetchone()["n"]


SQL_EVENTOS_CON_UBICACION = """
    SELECT e.id,
           e.tipo::text      AS tipo,
           e.severidad::text AS severidad,
           e.estado::text    AS estado,
           e.ruta,
           e.provincia,
           e.km_desde,
           e.km_hasta,
           e.resumen,
           e.geom IS NOT NULL AS tiene_geom,
           e.primera_vez_visto,
           e.ultima_actualizacion,
           -- Continuidad vial declarada del paso (migracion 077). NULL = la
           -- localidad del evento no esta en el catalogo, y entonces no hay
           -- clasificacion: ni radio ampliado ni abstencion.
           c.continuidad::text AS continuidad,
           coalesce(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                    '{}') AS fuentes
      FROM events e
      LEFT JOIN observations o ON o.event_id = e.id
      LEFT JOIN sources s      ON s.id = o.source_id
      LEFT JOIN paso_continuidad_vial c
             ON c.localidad = paso_localidad_clave(e.localidad)
     WHERE e.estado IN """ + SQL_ESTADOS_QUE_ALIMENTAN + """
       AND (e.geom IS NOT NULL OR e.km_desde IS NOT NULL)
     GROUP BY e.id, c.continuidad
     ORDER BY e.ultima_actualizacion DESC, e.id
"""


def _causa_sin_tramo(fila: dict, rutas_red: set[str], rutas_con_km: set[str]) -> str:
    """Por que este evento con ubicacion no llego a ningun tramo.

    UNA causa por evento, para que los conteos sumen el total exacto. La via
    del km gana sobre la de la geometria cuando el evento trae las dos, porque
    es la mas especifica y la que dice donde esta el arreglo (un nombre de ruta,
    una progresiva); el detalle igual lleva `distancia_m`, asi que el hecho de
    que la geometria tambien quedo lejos no se pierde.

    `sin_continuidad_vial` entra DESPUES de la via del km y no antes, aunque sea
    una abstencion y las otras cuatro sean fallas: si un evento de paso trajera
    ruta y kilometro, el problema concreto es ese km y taparlo con la abstencion
    esconderia un bug del scraper. Reemplaza a `geom_lejos`, que es el lugar
    donde estos eventos caian sin decir por que.
    """
    if fila["km_desde"] is not None:
        if not fila["ruta"]:
            return CAUSA_KM_SIN_RUTA
        if fila["ruta"] not in rutas_red:
            return CAUSA_RUTA_DESCONOCIDA
        if fila["ruta"] not in rutas_con_km:
            return CAUSA_RUTA_SIN_KM_OFICIAL
        return CAUSA_KM_FUERA_DE_RANGO
    if fila.get("continuidad") == CONTINUIDAD_FLUVIAL:
        return CAUSA_SIN_CONTINUIDAD_VIAL
    return CAUSA_GEOM_LEJOS


def eventos_con_ubicacion_sin_tramo(
    cur, cfg: dict, ids_matcheados: set[int] | None = None
) -> list[dict]:
    """Los eventos que TIENEN ubicacion y aun asi no caen en ningun tramo.

    El hueco que `eventos_sin_ubicacion_utilizable` no explicaba. Aca el dato
    llego: hay geometria, o hay ruta y kilometro. Lo que falla es el puente
    entre ese dato y `red_vial`, y falla de maneras distintas que se arreglan en
    lugares distintos — por eso cada fila viene con su `causa`:

      * `sin_continuidad_vial` el evento es de un paso fronterizo que el
                               catalogo `paso_continuidad_vial` (migracion 077)
                               clasifico como cruce por AGUA. No es que el radio
                               no alcanzo: es que no hay ruta que cruce, y
                               arrastrarlo hasta la que pasa a 5 km inventaria un
                               corte de esa ruta. Abstencion declarada.
      * `geom_lejos`           la geometria esta a mas de `radio_geom_m` del
                               tramo mas cercano. Con `distancia_m` se separa
                               "apenas afuera del radio" (un paso terrestre a
                               2,6 km, donde la ruta existe) de "no hay ruta
                               ahi" (el centroide de una zona cordillerana a
                               47 km, que es un hueco de la RED, no del match).
      * `ruta_sin_km_oficial`  la ruta existe en `red_vial` pero ningun tramo
                               suyo tiene `km_oficial`. No es un bug: es la
                               contencion deliberada del match por progresiva.
      * `ruta_desconocida`     el nombre de ruta no existe en `red_vial`.
      * `km_fuera_de_rango`    la ruta tiene km oficial y el km cae fuera.
      * `km_sin_ruta`          hay km y no hay ruta donde colgarlo.

    MISMA FIGURA QUE `eventos_sin_ubicacion_utilizable`: se cuenta, no se
    imputa. No se normalizan nombres de ruta y no se inventa geometria
    (`CLAUDE.md`: **nunca inferir km**). Cada una de esas cosas podria ser un
    arreglo legitimo, pero es una DECISION —cambia que eventos entran a la
    inferencia— y no puede colarse como efecto secundario de querer que un
    numero baje.

    LO UNICO QUE SI SE DECIDIO (migracion 077) es el radio de los pasos
    fronterizos, y se decidio partido en dos porque los dos casos son distintos:
    un paso TERRESTRE cuya traza termina antes del hito se recupera con
    `radio_frontera_m` (segundo intento, solo si el estricto no matcheo nada), y
    un cruce FLUVIAL no se recupera nunca y aparece como
    `sin_continuidad_vial`. El radio general de 2 km no se movio.

    `ids_matcheados` es una optimizacion, no una variante: `matchear_eventos_tramos`
    ya lo tiene armado y lo pasa para no repetir la consulta. Desde la migracion
    074 la parte cara ya no esta aca (el match geometrico se lee de
    `evento_tramo`), asi que el atajo pasa a valer poco; se conserva porque el
    resultado tiene que ser identico con y sin el, y un test lo fija.
    """
    m = cfg.get("matching", {})
    tol = float(m.get("tolerancia_km_refuerzo", 0))

    if ids_matcheados is None:
        ids_matcheados = _ids_eventos_matcheados(cur, tol)

    cur.execute(SQL_EVENTOS_CON_UBICACION)
    huerfanos = [f for f in cur.fetchall() if f["id"] not in ids_matcheados]
    if not huerfanos:
        return []

    # Las rutas que `red_vial` conoce, y de esas las que admiten match por
    # progresiva. Dos sets chicos: separan "no existe esa ruta" de "existe pero
    # no tiene km oficial", que son dos arreglos distintos.
    cur.execute("SELECT DISTINCT ruta FROM red_vial WHERE ruta IS NOT NULL")
    rutas_red = {f["ruta"] for f in cur.fetchall()}
    cur.execute("SELECT DISTINCT ruta FROM red_vial WHERE km_oficial AND ruta IS NOT NULL")
    rutas_con_km = {f["ruta"] for f in cur.fetchall()}

    # Distancia al tramo mas cercano: ya la midio el trigger de `evento_match`
    # (migracion 074) cuando el evento no llego a ningun tramo. Antes se
    # recalculaba en cada lectura y costaba ~2 s para 18 eventos, porque
    # `ST_Distance` sobre `geography` con 11.000 vertices es esferoidal.
    # `distancia_m` NULL con fila presente sigue significando "mas lejos que el
    # tope de medicion", no "sin dato".
    con_geom = [f["id"] for f in huerfanos if f["tiene_geom"]]
    distancias: dict[int, float] = {}
    if con_geom:
        cur.execute(
            """
            SELECT event_id AS id, distancia_m
              FROM evento_match
             WHERE event_id = ANY(%s)
            """,
            (con_geom,),
        )
        distancias = {
            f["id"]: float(f["distancia_m"])
            for f in cur.fetchall()
            if f["distancia_m"] is not None
        }

    for fila in huerfanos:
        fila["fuentes"] = list(fila["fuentes"] or [])
        fila["causa"] = _causa_sin_tramo(fila, rutas_red, rutas_con_km)
        fila["distancia_m"] = distancias.get(fila["id"]) if fila["tiene_geom"] else None
        fila["km_desde"] = float(fila["km_desde"]) if fila["km_desde"] is not None else None
        fila["km_hasta"] = float(fila["km_hasta"]) if fila["km_hasta"] is not None else None
    return huerfanos


def _ids_eventos_matcheados(cur, tol: float) -> set[int]:
    """Los ids que SI llegan a algun tramo, por geometria o por progresiva.

    Las mismas dos condiciones que `matchear_eventos_tramos`, pero devolviendo
    solo el conjunto de eventos en vez de los pares (tramo, evento). Existe
    para que `eventos_con_ubicacion_sin_tramo` se pueda usar sola —desde
    `cli.py cobertura`— sin tener que construir el indice completo.

    La via geometrica se LEE de `evento_tramo` (migracion 074): es el mismo
    `ST_DWithin` con el mismo radio, ya calculado por el trigger. El radio ya no
    aparece aca justamente por eso; quien tiene que confrontarlo con el YAML es
    `estado_match`, que mira `match_geo_meta`.
    """
    cur.execute(
        f"""
        SELECT DISTINCT e.id
          FROM events e
          JOIN tramos_por_geometria et ON et.event_id = e.id
         WHERE e.estado IN {SQL_ESTADOS_QUE_ALIMENTAN}
        UNION
        SELECT DISTINCT e.id
          FROM events e JOIN tramos_por_km(%s::numeric) k ON k.event_id=e.id
         WHERE e.estado IN {SQL_ESTADOS_QUE_ALIMENTAN}
        """,
        (tol,),
    )
    return {f["id"] for f in cur.fetchall()}


def eventos_recuperados_por_frontera(cur) -> list[dict]:
    """Los eventos que llegaron a un tramo SOLO por el radio de frontera.

    El contrapeso obligado de la abstencion: si `sin_continuidad_vial` cuenta a
    quien decidimos dejar afuera, este numero cuenta a quien decidimos meter
    adentro. Sin los dos, la migracion 077 se leeria como una mejora sin costo.

    Sale de `evento_match.radio_aplicado_m`, que el trigger llena con el radio
    con el que EFECTIVAMENTE se resolvio cada evento. No se recalcula la
    condicion: preguntarle al match persistido es la unica forma de que este
    numero corresponda a los tramos que el motor esta usando.
    """
    cur.execute(
        f"""
        SELECT e.id,
               e.tipo::text AS tipo,
               e.localidad,
               m.tramos,
               m.radio_aplicado_m,
               coalesce(array_agg(DISTINCT s.clave)
                        FILTER (WHERE s.clave IS NOT NULL), '{{}}') AS fuentes
          FROM events e
          JOIN evento_match m ON m.event_id = e.id
          JOIN match_geo_meta g ON g.unica
          LEFT JOIN observations o ON o.event_id = e.id
          LEFT JOIN sources s      ON s.id = o.source_id
         WHERE e.estado IN {SQL_ESTADOS_QUE_ALIMENTAN}
           AND m.radio_aplicado_m > g.radio_m
         GROUP BY e.id, e.tipo, e.localidad, m.tramos, m.radio_aplicado_m
         ORDER BY e.id
        """
    )
    filas = cur.fetchall()
    for fila in filas:
        fila["fuentes"] = list(fila["fuentes"] or [])
    return filas


def contar_por_causa(filas: list[dict]) -> dict[str, int]:
    """Conteo por causa, con las seis claves siempre presentes.

    Las claves en cero se dejan a proposito: un tablero que solo muestra las
    causas que hoy tienen filas no permite ver que una causa APARECIO. Y el
    orden es fijo (`CAUSAS_SIN_TRAMO`), no por frecuencia, para que la lectura
    entre corridas sea comparable.
    """
    conteo = {causa: 0 for causa in CAUSAS_SIN_TRAMO}
    for fila in filas:
        conteo[fila["causa"]] = conteo.get(fila["causa"], 0) + 1
    return conteo


def matchear_eventos_tramos(cur, cfg: dict) -> tuple[dict[int, list[tuple[int, str]]], dict]:
    """(tramo_id -> [(event_id, metodo)]) mas metricas de cobertura.

    GEOMETRIA COMO CAMINO PRINCIPAL, km como refuerzo. Es un hallazgo medido, no
    una preferencia: el match por progresiva casi no funciona (las fuentes rara
    vez publican km, y sin filtrar `km_oficial` un "RP13 km 4" cae en la RP13 de
    cada provincia que publica una RP13, porque en la red provincial el km es un
    desplazamiento sobre la traza y no una progresiva oficial).

    La via geometrica se lee de `evento_tramo` (migracion 074) en vez de
    recalcularse. ANTES DE LEERLA se verifica que lo persistido corresponda a la
    configuracion actual, y si no, se reconstruye: leer un match calculado con
    otro radio —o de antes de que se recargara `red_vial`— seria inferir sobre
    una relacion que ya no es la que declara el YAML. El motor es el lugar
    correcto para esa reconstruccion porque es el unico de los lectores que
    escribe, y el scheduler lo corre cada 30 min.
    """
    m = cfg.get("matching", {})
    tol = float(m.get("tolerancia_km_refuerzo", 0))

    estado = estado_match(cur, cfg)
    if estado["desactualizado"]:
        log.warning(
            "match evento<->tramo desactualizado (%s): radio persistido=%s esperado=%s. "
            "Reconstruyendo.",
            estado["motivo"],
            estado["radio_m"],
            estado["radio_esperado"],
        )
        reconstruir_match(cur, cfg)
        estado = estado_match(cur, cfg)

    cur.execute(
        f"""
        SELECT et.tramo_id AS tramo_id, e.id AS event_id
          FROM events e
          JOIN tramos_por_geometria et ON et.event_id = e.id
         WHERE e.estado IN {SQL_ESTADOS_QUE_ALIMENTAN}
        """
    )
    por_geom = {(f["tramo_id"], f["event_id"]) for f in cur.fetchall()}

    # Refuerzo por progresiva: SOLO sobre tramos con km_oficial (red nacional).
    cur.execute(
        f"""
        SELECT k.tramo_id, e.id AS event_id
          FROM events e JOIN tramos_por_km(%s::numeric) k ON k.event_id=e.id
         WHERE e.estado IN {SQL_ESTADOS_QUE_ALIMENTAN}
        """,
        (tol,),
    )
    por_km = {(f["tramo_id"], f["event_id"]) for f in cur.fetchall()}

    pares: dict[tuple[int, int], str] = {}
    for par in por_geom:
        pares[par] = "geom"
    for par in por_km:
        pares[par] = "geom+km" if par in por_geom else "km"

    indice: dict[int, list[tuple[int, str]]] = {}
    for (tramo_id, event_id), metodo in pares.items():
        indice.setdefault(tramo_id, []).append((event_id, metodo))

    # Denominador de la cobertura: tiene que ser el MISMO universo que las dos
    # consultas de arriba (`ESTADOS_QUE_ALIMENTAN`), o `eventos_matcheados`
    # podria superar a `eventos_activos` y la resta dejaria de cerrar.
    cur.execute(
        f"SELECT count(*) AS n FROM events WHERE estado IN {SQL_ESTADOS_QUE_ALIMENTAN}"
    )
    activos = cur.fetchone()["n"]
    # Los que no entraron a NINGUNA de las dos consultas de arriba. Se cuentan
    # y se nombran; no se les inventa tramo (ver `eventos_sin_ubicacion_utilizable`).
    sin_ubicacion = eventos_sin_ubicacion_utilizable(cur)
    # Y los que SI tenian ubicacion y tampoco llegaron. Se le pasa el conjunto
    # ya matcheado para no repetir la consulta espacial, que es la parte cara.
    matcheados = {e for _, e in pares}
    sin_tramo = eventos_con_ubicacion_sin_tramo(cur, cfg, ids_matcheados=matcheados)
    # Los que entraron por el radio de frontera (migracion 077). Va al lado de
    # los huecos a proposito: son las dos mitades de la misma decision, y una
    # sola de las dos se leeria como una mejora sin costo.
    recuperados = eventos_recuperados_por_frontera(cur)
    metricas = {
        "eventos_activos": activos,
        "eventos_matcheados": len(matcheados),
        # Con que radio y cuando se construyo el match que se acaba de leer. Va
        # en las metricas para que la corrida deje rastro de la procedencia del
        # match, igual que `cobertura_degradada` deja rastro de lo que falto.
        "match_radio_m": estado["radio_m"],
        "match_reconstruido_en": estado["reconstruido_en"],
        "match_desactualizado": estado["desactualizado"],
        "eventos_solo_geom": len({e for (t, e), md in pares.items() if md == "geom"}),
        "eventos_por_km": len({e for (t, e), md in pares.items() if md in ("km", "geom+km")}),
        "eventos_sin_ubicacion": len(sin_ubicacion),
        "detalle_sin_ubicacion": [
            {
                "id": f["id"],
                "tipo": f["tipo"],
                "ruta": f["ruta"],
                "fuentes": f["fuentes"],
            }
            for f in sin_ubicacion
        ],
        # El otro hueco, desagregado por causa: sin la causa el numero no dice
        # donde mirar (un nombre de ruta que no normaliza, una ruta provincial
        # sin km oficial y un punto a 47 km de la red son tres problemas).
        "eventos_con_ubicacion_sin_tramo": len(sin_tramo),
        "sin_tramo_por_causa": contar_por_causa(sin_tramo),
        "detalle_con_ubicacion_sin_tramo": [
            {
                "id": f["id"],
                "tipo": f["tipo"],
                "ruta": f["ruta"],
                "causa": f["causa"],
                "distancia_m": f["distancia_m"],
                "fuentes": f["fuentes"],
            }
            for f in sin_tramo
        ],
        # La otra mitad de la decision de la migracion 077, y va en las metricas
        # por eso: `sin_tramo_por_causa["sin_continuidad_vial"]` cuenta a quien
        # decidimos dejar afuera, esto cuenta a quien decidimos meter adentro.
        # Publicar sola la primera dejaria leer el radio de frontera como una
        # mejora sin costo.
        "eventos_recuperados_por_frontera": len(recuperados),
        "detalle_recuperados_por_frontera": [
            {
                "id": f["id"],
                "tipo": f["tipo"],
                "localidad": f["localidad"],
                "tramos": f["tramos"],
                "radio_aplicado_m": f["radio_aplicado_m"],
                "fuentes": f["fuentes"],
            }
            for f in recuperados
        ],
        "pares": len(pares),
        "tramos_con_evento": len(indice),
    }
    return indice, metricas


def _leer_clima_por_tramo(cur, cfg: dict, desde: datetime, hasta: datetime) -> dict[int, dict]:
    """Celda de clima mas cercana a cada tramo, con MAXIMOS MOVILES de 12 h y 24 h.

    Para cada (celda, hora) se toma la emision MAS RECIENTE: desde la migracion
    025 conviven la prediccion y la observacion de la misma hora, y sumarlas
    duplicaria la precipitacion.

    El vecino mas cercano NO se calcula aca (migracion 040). Antes esta funcion
    resolvia un `DISTINCT ON` con `ST_DWithin` contra toda `red_vial`, una vez
    por ventana y por corrida: 20.345 tramos x 5 ventanas x 48 corridas al dia,
    ~2 minutos por pasada. Ahora lee `tramo_celda_clima`, que es cuasi-estatico
    y lo recalcula `refrescar_grilla_clima()`. `radio_weather_m` se sigue
    aplicando aca y no al materializar, para que cambiar el radio en el YAML no
    obligue a recalcular el mapeo.

    Solo se miran las muestras con `celda_id`: las filas anteriores a la 040
    (53 puntos sobre la traza de 3 corredores) son una serie muerta, y si se
    las dejara competir por "punto mas cercano" un tramo del corredor podria
    quedar enganchado a un punto que ya no se actualiza nunca mas. `smn-tiepre`
    tambien escribe con `celda_id` NULL (migracion 042) y por eso NO entra aca:
    su fila ganaria el `DISTINCT ON` por emision y borraria la lluvia
    pronosticada del tramo. La visibilidad se lee aparte.

    ------------------------------------------------------------------------
    LO QUE CAMBIO: acumulado del UMBRAL, no total de la VENTANA
    ------------------------------------------------------------------------
    Antes esto hacia `sum(precipitacion_mm)` sobre toda la ventana de la
    amenaza, que llega a 168 h, y el motor comparaba ese total contra un umbral
    que el SMN define sobre 12 h. Con umbrales inventados de 15 mm apenas se
    notaba; con los oficiales habria pintado el pais entero. Medido sobre los
    datos reales, ventana de 72 h: 258 amarillos + 88 naranjas con el total,
    contra 50 amarillos + 0 naranjas con el maximo movil.

    Ahora se calculan sumas moviles de 12 h y 24 h y se toma el MAXIMO de las
    ventanas moviles que TERMINAN dentro de la ventana de la amenaza. Por eso la
    consulta lee `retro_horas` hacia atras de `desde`: para que el primer
    acumulado movil de la ventana este completo y no arranque en cero. La
    ventana de la amenaza dice CUANDO puede pasar; el acumulado dice CON QUE
    INTENSIDAD.

    Tambien se devuelve, por metrica, el instante del pico: es lo que permite
    aplicar la matriz probabilidad x intensidad del SMN (a mayor antelacion,
    menor credito). `array_agg(medido_en ORDER BY <metrica> DESC)[1]` es el
    argmax; se usa eso y no un `DISTINCT ON` extra por metrica para no repetir
    la ventana cuatro veces.

    Nieve: `weather_samples.nieve_cm` es el `snowfall` HORARIO de Open-Meteo, no
    la altura acumulada en el suelo, asi que el umbral del SMN (`cm/24 h`) exige
    sumarlo, no tomar el maximo — que es lo que hacia la v1 y subestimaba.
    El equivalente en agua se aproxima con la precipitacion de las horas en que
    efectivamente nieva: es el mismo `precipitation` de Open-Meteo, que ya
    incluye el agua de la nieve derretida. No se convierte cm a mm con ninguna
    razon fija: eso seria un numero inventado.
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_weather_m", 30000))
    retro = int(cfg.get("clima", {}).get("retro_horas", 24))
    cur.execute(
        """
        WITH muestras AS (
            SELECT DISTINCT ON (celda_id, medido_en)
                   celda_id, medido_en, emitido_en, capturado_en, es_pronostico,
                   precipitacion_mm, rafaga_kmh, viento_kmh, direccion_viento_grados,
                   nieve_cm, temperatura_c
              FROM weather_samples
             WHERE celda_id IS NOT NULL
               AND emitido_en <= %(desde)s AND capturado_en <= %(desde)s
               AND NOT es_reanalisis
               AND medido_en >= %(desde)s - make_interval(hours => %(retro)s)
               AND medido_en <  %(hasta)s
             ORDER BY celda_id, medido_en, emitido_en DESC, capturado_en DESC, id DESC
        ),
        movil AS (
            SELECT celda_id, medido_en, emitido_en, capturado_en, rafaga_kmh, viento_kmh, es_pronostico,
                   precipitacion_mm,
                   direccion_viento_grados,
                   nieve_cm,
                   sum(precipitacion_mm) OVER w12 AS mm_12h,
                   sum(precipitacion_mm) OVER w24 AS mm_24h,
                   sum(nieve_cm)         OVER w24 AS nieve_cm_24h,
                   sum(precipitacion_mm) FILTER (WHERE nieve_cm > 0) OVER w12 AS eq_12h,
                   sum(precipitacion_mm) FILTER (WHERE nieve_cm > 0) OVER w24 AS eq_24h,
                   temperatura_c
              FROM muestras
            WINDOW w12 AS (PARTITION BY celda_id ORDER BY medido_en
                           RANGE BETWEEN interval '11 hours' PRECEDING AND CURRENT ROW),
                   w24 AS (PARTITION BY celda_id ORDER BY medido_en
                           RANGE BETWEEN interval '23 hours' PRECEDING AND CURRENT ROW)
        ),
        agg AS (
            SELECT celda_id,
                   count(*) AS muestras, max(emitido_en) AS emitido_en,
                   max(medido_en) AS ultima_hora, max(capturado_en) AS captura,
                   count(precipitacion_mm) AS lluvia_horas,
                   count(rafaga_kmh) AS rafaga_horas,
                   count(nieve_cm) AS nieve_horas,
                   count(temperatura_c) AS temperatura_horas,
                   -- Rol de la señal (v3): si hay una sola fila pronosticada,
                   -- la lectura es un pronostico. Solo una ventana enteramente
                   -- observada puede corroborar a otra fuente.
                   bool_or(es_pronostico)                         AS hay_pronostico,
                   max(mm_12h)                                    AS mm_12h,
                   (array_agg(medido_en ORDER BY mm_12h DESC NULLS LAST, medido_en))[1] AS mm_12h_pico,
                   max(mm_24h)                                    AS mm_24h,
                   (array_agg(medido_en ORDER BY mm_24h DESC NULLS LAST, medido_en))[1] AS mm_24h_pico,
                   max(rafaga_kmh)                                AS rafaga_kmh,
                   max(viento_kmh)                                AS viento_kmh,
                   (array_agg(medido_en ORDER BY rafaga_kmh DESC NULLS LAST, medido_en))[1] AS rafaga_pico,
                   -- La direccion EN LA HORA DE LA RAFAGA MAXIMA, no el promedio
                   -- de la ventana. Mismo criterio que `temp_nevando_c`: lo que
                   -- decide si el viento cruza la calzada es de donde soplaba en
                   -- el momento del pico, y promediar angulos ademas es un error
                   -- de por si (350 grados y 10 grados promedian 180, o sea el
                   -- viento exactamente contrario).
                   (array_agg(direccion_viento_grados ORDER BY rafaga_kmh DESC NULLS LAST, medido_en))[1]
                       AS direccion_viento_grados,
                   max(nieve_cm_24h)                                    AS nieve_cm_24h,
                   (array_agg(medido_en ORDER BY nieve_cm_24h DESC NULLS LAST, medido_en))[1] AS nieve_pico,
                   max(eq_12h)                                    AS nieve_mm_eq_12h,
                   max(eq_24h)                                    AS nieve_mm_eq_24h,
                   -- La temperatura de la celda DURANTE LAS HORAS QUE NIEVA, no
                   -- el promedio de la ventana: lo que decide si esa nieve llega
                   -- como nieve al tramo es la temperatura del momento en que
                   -- cae. Se toma la MINIMA, que es la lectura conservadora --
                   -- con la mas fria el nivel de congelamiento queda mas bajo y
                   -- se atenua MENOS.
                   min(temperatura_c) FILTER (WHERE nieve_cm > 0)  AS temp_nevando_c
              FROM movil
             WHERE medido_en >= %(desde)s
             GROUP BY celda_id
        )
        SELECT t.tramo_id, c.lat_r, c.lon_r, t.metros, a.*,
               -- Las dos mitades de la correccion por altura. Cualquiera de las
               -- dos en NULL y la correccion se ABSTIENE (factor 1,0): la carga
               -- de elevacion es progresiva y a mitad de camino aplicarla a
               -- medias seria peor que no aplicarla.
               c.elevacion_m AS elev_celda_m,
               r.elevacion_m AS elev_tramo_m,
               -- Orientacion del tramo, [0,180). Con la direccion del viento da
               -- la componente transversal (migracion 139).
               r.rumbo_grados AS rumbo_tramo
          FROM tramo_celda_clima t
          JOIN celdas_clima c ON c.id = t.celda_id
          JOIN agg a          ON a.celda_id = t.celda_id
          JOIN red_vial r     ON r.id = t.tramo_id
         WHERE t.metros <= %(radio)s
        """,
        {"radio": radio, "desde": desde, "hasta": hasta, "retro": retro},
    )
    numericos = (
        "mm_12h", "mm_24h", "rafaga_kmh", "viento_kmh",
        "nieve_cm_24h", "nieve_mm_eq_12h", "nieve_mm_eq_24h",
        "temp_nevando_c", "elev_celda_m", "elev_tramo_m",
        "direccion_viento_grados", "rumbo_tramo",
    )
    salida = {}
    for f in cur.fetchall():
        fila = {
            "punto": f"{f['lat_r']},{f['lon_r']}",
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
            "muestras": f["muestras"],
            "hay_pronostico": bool(f["hay_pronostico"]),
        }
        for clave in numericos:
            fila[clave] = float(f[clave]) if f[clave] is not None else None
        for clave in ("mm_12h_pico", "mm_24h_pico", "rafaga_pico", "nieve_pico"):
            fila[clave] = f[clave]
        # La lluvia de ayer no basta para atribuir un pronóstico a hoy.
        # Un acumulado parcial sí puede superar el umbral. Se declara como tal.
        for variable, campos in (
            ("lluvia", ("mm_12h", "mm_24h", "mm_12h_pico", "mm_24h_pico")),
            ("nieve", ("nieve_cm_24h", "nieve_pico", "nieve_mm_eq_12h", "nieve_mm_eq_24h")),
            ("rafaga", ("rafaga_pico",)),
        ):
            if not f[variable + "_horas"]:
                fila.update(dict.fromkeys(campos))
        horas = int((hasta - desde).total_seconds() // 3600)
        validas = {v: f[v + "_horas"] for v in ("lluvia", "nieve", "rafaga", "temperatura")}
        fila["cobertura_clima"] = {
            "celda_id": f["celda_id"],
            "horas_solicitadas": horas,
            "horas_validas": validas,
            "ultima_hora": f["ultima_hora"].isoformat(),
            "emision": f["emitido_en"].isoformat(),
            "captura": f["captura"].isoformat(),
            "incompleta": any(n < horas for n in validas.values()),
        }
        salida[f["tramo_id"]] = fila
    return salida


def _leer_zonas_por_tramo(cur) -> dict[int, dict]:
    """Zona del SMN de cada tramo: region + altitud, o sea el UMBRAL que le toca.

    Lee el cruce ya materializado por la migracion 041 (`tramo_zona_smn`), no un
    `ST_Intersects` por corrida: las zonas del SMN cambian cuando el SMN
    rezonifica y la red cuando se corre `red-vial cargar`.

    Un tramo que no aparece aca, o que aparece con `region` NULL, es un tramo
    SIN UMBRAL. No se le asigna una region por defecto: eso seria afirmar un
    riesgo (o su ausencia) sobre un lugar del que no sabemos nada.
    """
    cur.execute(
        """
        SELECT t.tramo_id, z.nombre, z.region, z.altitud, z.zonda
          FROM tramo_zona_smn t
          JOIN zonas_smn z ON z.id_smn = t.zona_id
         WHERE t.principal
        """
    )
    return {
        f["tramo_id"]: {
            "zona": f["nombre"],
            "region": f["region"],
            "altitud": f["altitud"] or "llanura",
            "zonda": bool(f["zonda"]),
        }
        for f in cur.fetchall()
    }


# ---------------------------------------------------------------------------
# ENSEMBLE: la probabilidad de superar el umbral, CONTADA en vez de elegida
# ---------------------------------------------------------------------------
#
# QUE HACE DISTINTO A ESTA SEÑAL
# Todas las demas senales de pronostico hacen lo mismo: toman UN valor
# determinista y lo pasan por una rampa cuyo `peso_max` elegimos nosotros por
# criterio operativo. `amenazas` lo confiesa en cada fila
# (`"peso": "juicio_propio_sin_calibrar"`).
#
# Esta no. El aporte es la FRACCION DE MIEMBROS del ensemble que superan el
# umbral del SMN para esa region y esa ventana. Las dos mitades vienen de
# afuera: el umbral lo publica el SMN (`config/umbrales_smn.yaml`) y la
# frecuencia son 50 corridas del modelo contadas. Es el unico numero del motor
# que no elegimos.
#
# LO QUE SIGUE SIN SER
# Probabilidad de que la ruta se corte. Que llueva mas de 40 mm y que la RN9
# quede intransitable son dos hechos distintos, y el segundo necesita
# `impactos`, no meteorologia. Esto acerca la primera mitad y no toca la
# segunda.
#
# POR QUE ARRANCA EN SOMBRA
# Porque `clima_lluvia`/`clima_nieve` y esta senal son el MISMO fenomeno y el
# MISMO rol (`pronostico`), asi que `combinar_aportes` tomaria el maximo y no
# los sumaria. Correcto, pero significa que encenderla no es AGREGAR: es
# REEMPLAZAR. Eso se decide con evidencia escrita y no de paso, asi que hasta
# entonces vive en `correlacion.senales_en_sombra` y se guarda al lado sin
# decidir.
#
# LA VENTANA: 12 h O 24 h, NUNCA OTRA
# El SMN publica umbrales de lluvia para 12 h y para 24 h y NO se interpolan ni
# se reescalan entre ventanas (lo dice `sources/smn/umbrales.py`). El ensemble
# tiene acumulados de 6/12/24/72/168 h. Se usa el acumulado de 12 h contra el
# umbral de 12 h y el de 24 h contra el de 24 h; para las ventanas de amenaza de
# 72 h y 168 h se usa el de 24 h, que es el maximo que el organismo declara.
# Para la ventana de 6 h NO hay umbral y la senal no aporta: inventar uno
# escalando el de 12 h seria exactamente lo que no se hace.
VENTANA_ENSEMBLE_POR_AMENAZA = {6: None, 12: 12, 24: 24, 72: 24, 168: 24}

# El nivel del SMN contra el que se cuenta. `amarillo` y no `naranja` porque es
# el primero que el organismo declara como digno de aviso; contra `naranja` la
# senal casi nunca dispararia y no se podria comparar con nada.
NIVEL_ENSEMBLE = "amarillo"


SQL_ENSEMBLE = """
SELECT tc.tramo_id,
       e.variable,
       e.modelo,
       e.emitido_en,
       e.desde,
       e.hasta,
       e.n_miembros,
       e.miembros,
       e.p50,
       e.p90,
       e.maximo,
       -- La celda pedida es la de `celdas_clima`, no la del modelo: unir por
       -- (lat, lon) daria cero filas (migracion 126/128).
       c.id AS celda_id
  FROM ensemble_clima e
  JOIN celdas_clima c
    ON c.lat_r = round(e.lat_pedida::numeric, 4)
   AND c.lon_r = round(e.lon_pedida::numeric, 4)
  JOIN tramo_celda_clima tc ON tc.celda_id = c.id
 WHERE e.ventana_horas = %(ventana)s
   AND e.variable = 'precipitation'
   AND e.capturado_en <= %(ahora)s AND e.hasta > %(ahora)s
   AND e.emitido_en = (
         SELECT max(e2.emitido_en) FROM ensemble_clima e2
          WHERE e2.ventana_horas = e.ventana_horas
            AND e2.variable = e.variable
            AND e2.emitido_en <= %(ahora)s AND e2.capturado_en <= %(ahora)s
            AND e2.lat_r = e.lat_r AND e2.lon_r = e.lon_r)
"""


def _leer_ensemble_por_tramo(
    cur, cfg: dict, ventana_horas: int, zonas: dict[int, dict], ahora: datetime | None = None
) -> dict[int, dict]:
    """Fraccion de miembros que superan el umbral del SMN, por tramo.

    Devuelve `{tramo_id: {probabilidad, umbral_mm, nivel, region, ...}}`.

    Un tramo SIN region no recibe nada: sin region no hay umbral, y ponerle uno
    por defecto seria afirmar un riesgo sobre un lugar del que no sabemos nada.
    Mismo criterio que el resto del motor.
    """
    ventana_umbral = VENTANA_ENSEMBLE_POR_AMENAZA.get(ventana_horas)
    if ventana_umbral is None:
        return {}
    cur.execute("SELECT to_regclass('public.ensemble_clima') AS t")
    if cur.fetchone()["t"] is None:
        return {}

    cur.execute(SQL_ENSEMBLE, {"ventana": ventana_umbral, "ahora": ahora or datetime.now(timezone.utc)})
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        tramo_id = f["tramo_id"]
        zona = zonas.get(tramo_id) or {}
        region = zona.get("region")
        if not region:
            continue
        escala = _escala_umbral("lluvia", region, zona.get("altitud") or "llanura",
                                horas=ventana_umbral)
        umbral = escala.get(NIVEL_ENSEMBLE)
        if umbral is None:
            # El SMN no declara ese nivel para esa ventana y esa region (pasa con
            # `rojo` en 12 h fuera de Patagonia). No se sustituye por otro.
            continue
        miembros = [float(m) for m in (f["miembros"] or [])]
        if not miembros:
            continue
        supera = sum(1 for m in miembros if m >= float(umbral))
        p = supera / len(miembros)
        # Un tramo puede caer en dos celdas; se queda la de mayor probabilidad,
        # que es la lectura conservadora y la misma que usa el resto del motor.
        previo = salida.get(tramo_id)
        if previo is not None and previo["probabilidad"] >= p:
            continue
        salida[tramo_id] = {
            "probabilidad": round(p, 4),
            "miembros_sobre_umbral": supera,
            "n_miembros": len(miembros),
            "umbral_mm": float(umbral),
            "nivel_smn": NIVEL_ENSEMBLE,
            "region": region,
            "ventana_umbral_horas": ventana_umbral,
            "modelo": f["modelo"],
            "emitido_en": f["emitido_en"],
            "desde": f["desde"],
            "hasta": f["hasta"],
            "p50_mm": None if f["p50"] is None else float(f["p50"]),
            "p90_mm": None if f["p90"] is None else float(f["p90"]),
            "maximo_mm": None if f["maximo"] is None else float(f["maximo"]),
            "celda_id": f["celda_id"],
        }
    return salida


def componente_transversal(rafaga_kmh, direccion_grados, rumbo_grados):
    """Cuanto del viento cruza la calzada. `None` si falta cualquiera de los tres.

    Lo que voltea un semirremolque con lona no es la velocidad de la rafaga: es
    la componente PERPENDICULAR al eje de la ruta. Un tramo norte-sur con zonda
    del oeste a 100 km/h es un problema; el mismo viento sobre un tramo
    este-oeste es casi nada. Hasta el 2026-08-23 el motor los trataba igual,
    porque `weather_samples` no guardaba direccion.

        transversal = rafaga x |sin(direccion - rumbo)|

    ⚠️ EL VALOR ABSOLUTO NO ES COSMETICO. Un tramo no tiene sentido, tiene
    ORIENTACION: da lo mismo que la geometria se haya cargado de sur a norte o
    al reves, y da lo mismo que el viento venga del este o del oeste. Sin el
    `abs()`, la misma ruta con el mismo viento daria "peligroso" desde un lado y
    "nada" desde el otro. Por eso `red_vial.rumbo_grados` ya viene normalizado a
    [0,180) y el seno se toma en modulo.

    Devuelve `None` --- y no 0 --- cuando falta un dato: sin direccion no
    sabemos si el viento cruza o corre a lo largo, y un 0 afirmaria que no cruza.
    La abstencion es la falla segura, mismo criterio que `factor_nieve_por_altura`
    cuando no hay elevacion.
    """
    if rafaga_kmh is None or direccion_grados is None or rumbo_grados is None:
        return None
    angulo = math.radians(float(direccion_grados) - float(rumbo_grados))
    return float(rafaga_kmh) * abs(math.sin(angulo))


def aporte_ensemble(lectura: dict | None, cfg: dict) -> Aporte | None:
    """La fraccion de miembros ES el aporte. No hay rampa ni `peso_max`.

    Esa ausencia es el punto entero de la senal: cualquier peso que le
    pusieramos encima volveria a meter un numero nuestro en el unico lugar del
    motor donde no hace falta.
    """
    if not lectura:
        return None
    p = float(lectura.get("probabilidad") or 0.0)
    if p <= 0:
        # Cero miembros sobre el umbral es informacion, pero no es un aporte:
        # un aporte de 0 no cambia el maximo y ensucia el desglose.
        return None
    return Aporte(
        "clima_ensemble",
        p,
        dict(lectura),
        fenomeno=fenomeno_de_senal("clima_ensemble", cfg) or "lluvia",
        rol=rol_de_senal("clima_ensemble", cfg, "pronostico"),
    )


def _leer_visibilidad_por_tramo(cur, cfg: dict, ahora: datetime) -> dict[int, dict]:
    """Estacion de superficie con visibilidad BAJO UMBRAL mas cercana a cada tramo.

    Camino de lectura SEPARADO del de la grilla, y no por prolijidad: si se le
    colgara `celda_id` a estas filas para que entraran por el camino comun, el
    `DISTINCT ON (celda_id, medido_en) ORDER BY emitido_en DESC` de
    `_leer_clima_por_tramo` se quedaria con la fila de la estacion —que no trae
    precipitacion ni rafaga— y borraria la lluvia pronosticada de ese tramo. Por
    eso la migracion 042 dejo `celda_id` en NULL a proposito.

    Radio propio (`radio_visibilidad_m`, 25 km) y no `radio_weather_m` (30 km):
    la visibilidad es mucho mas local que la lluvia. Ver la justificacion medida
    en `reglas_probabilidad.yaml`.

    Elegimos primero el último reporte de cada estación. Aplicar el umbral
    antes de eso resucitaría la niebla aunque la estación ya la haya descartado.
    """
    v = cfg.get("visibilidad", {})
    fuente = v.get("fuente", "smn-tiepre")
    umbral = float(v.get("umbral_m", 1000))
    vigencia = float(v.get("vigencia_horas", 6))
    radio = int(cfg.get("matching", {}).get("radio_visibilidad_m", 25000))

    cur.execute(
        """
        WITH estaciones AS (
            SELECT DISTINCT ON (estacion)
                   estacion, visibilidad_m, estado_tiempo, medido_en,
                   ST_MakePoint(lon, lat)::geography AS geom
              FROM weather_samples
             WHERE fuente = %(fuente)s
               AND estacion IS NOT NULL
               AND medido_en >= %(ahora)s - make_interval(mins => %(vigencia_min)s)
               AND medido_en <= %(ahora)s
               AND emitido_en <= %(ahora)s AND capturado_en <= %(ahora)s
               AND NOT es_reanalisis
             ORDER BY estacion, medido_en DESC, emitido_en DESC, capturado_en DESC, id DESC
        )
        SELECT DISTINCT ON (r.id)
               r.id AS tramo_id, e.estacion, e.visibilidad_m, e.estado_tiempo,
               e.medido_en, ST_Distance(r.geom, e.geom) AS metros
          FROM red_vial r
          JOIN estaciones e ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
           AND e.visibilidad_m <= %(umbral)s
         ORDER BY r.id, e.visibilidad_m, ST_Distance(r.geom, e.geom), e.estacion
        """,
        {
            "fuente": fuente,
            "umbral": umbral,
            "ahora": ahora,
            # `make_interval` no acepta horas fraccionarias: se pasa en minutos.
            "vigencia_min": int(round(vigencia * 60)),
            "radio": radio,
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        salida[f["tramo_id"]] = {
            "estacion": f["estacion"],
            "visibilidad_m": float(f["visibilidad_m"]),
            "estado_tiempo": f["estado_tiempo"],
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": (ahora - f["medido_en"]).total_seconds() / 3600.0,
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
        }
    return salida


def _leer_viento_por_tramo(cur, cfg: dict, ahora: datetime) -> dict[int, dict]:
    """Estacion del SMN MAS CERCANA a cada tramo con viento sostenido vigente (v4).

    Mismo camino SEPARADO de la grilla que la visibilidad, y por la misma
    razon: `smn-tiepre` escribe con `celda_id` NULL a proposito (migracion
    042). Si se le colgara la celda, el `DISTINCT ON (celda_id, medido_en)
    ORDER BY emitido_en DESC` de `_leer_clima_por_tramo` se quedaria con la
    fila de la estacion —que no trae precipitacion ni rafaga— y BORRARIA el
    pronostico de esa hora.

    A diferencia de la visibilidad, NO se filtra por umbral en SQL: se trae la
    lectura de la estacion mas cercana sea la que sea, porque una lectura
    VERDE tambien es informacion (es la que hace auditable la penalidad al
    pronostico sin respaldo). Quien clasifica es `aporte_viento_observado`,
    con el umbral de la region del TRAMO, que la consulta no conoce.

    Radio propio (`radio_viento_m`, 25 km): ver la justificacion medida en el
    YAML. Se elige la estacion mas cercana y no la de mayor viento del radio
    (`criterio_estacion: mas_cercana`).
    """
    v = cfg.get("viento_observado") or {}
    fuente = v.get("fuente", "smn-tiepre")
    vigencia = float(v.get("vigencia_horas", 3))
    radio = int(cfg.get("matching", {}).get("radio_viento_m", 25000))
    cur.execute(
        """
        WITH estaciones AS (
            SELECT DISTINCT ON (estacion)
                   estacion, viento_kmh, estado_tiempo, medido_en,
                   ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography AS geom
              FROM weather_samples
             WHERE fuente = %(fuente)s
               AND estacion IS NOT NULL
               AND viento_kmh IS NOT NULL
               AND medido_en >= %(ahora)s - make_interval(mins => %(vigencia_min)s)
               AND medido_en <= %(ahora)s
               AND emitido_en <= %(ahora)s AND capturado_en <= %(ahora)s
               AND NOT es_reanalisis
             ORDER BY estacion, medido_en DESC, emitido_en DESC, capturado_en DESC, id DESC
        )
        SELECT DISTINCT ON (r.id)
               r.id AS tramo_id, e.estacion, e.viento_kmh, e.estado_tiempo,
               e.medido_en, ST_Distance(r.geom, e.geom) AS metros
          FROM red_vial r
          JOIN estaciones e ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
         ORDER BY r.id, ST_Distance(r.geom, e.geom)
        """,
        {
            "fuente": fuente,
            "ahora": ahora,
            "vigencia_min": int(round(vigencia * 60)),
            "radio": radio,
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        salida[f["tramo_id"]] = {
            "estacion": f["estacion"],
            "viento_kmh": float(f["viento_kmh"]),
            "estado_tiempo": f["estado_tiempo"],
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": (ahora - f["medido_en"]).total_seconds() / 3600.0,
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
        }
    return salida


def _leer_lluvia_observada_por_tramo(cur, cfg: dict, ahora: datetime) -> dict[int, dict]:
    """Pluviometro MAS CERCANO a cada tramo, con sus acumulados de 12 h y 24 h (v4).

    Lee `weather_samples` de las `fuentes` declaradas en `lluvia_observada`
    (pluviometros en tierra: HOY NINGUNA CARGADA, ver el YAML). `open-meteo` no
    entra aunque escriba `es_pronostico = false`: es un modelo, y el segundo
    ojo tiene que ser un instrumento. Camino separado de la grilla por la misma
    razon que tiepre (`celda_id` NULL).

    Los acumulados son sumas de la lluvia MEDIDA en las ultimas 12 h y 24 h de
    la estacion —no maximos moviles hacia adelante como la grilla, porque una
    observacion no tiene futuro—. Se exige que la ultima lectura este dentro de
    `vigencia_horas`; una serie diaria no sirve para 12 h y no entra.
    """
    ll = cfg.get("lluvia_observada") or {}
    fuentes = [str(f) for f in (ll.get("fuentes") or [])]
    if not fuentes:
        return {}
    vigencia = float(ll.get("vigencia_horas", 3))
    radio = int(cfg.get("matching", {}).get("radio_lluvia_observada_m", 25000))
    cur.execute(
        """
        WITH muestras AS (
            SELECT DISTINCT ON (fuente, estacion, medido_en)
                   fuente, estacion, medido_en, precipitacion_mm, lat, lon
              FROM weather_samples
             WHERE fuente = ANY(%(fuentes)s)
               AND estacion IS NOT NULL
               AND NOT es_pronostico
               AND precipitacion_mm IS NOT NULL
               AND medido_en >  %(ahora)s - interval '24 hours'
               AND medido_en <= %(ahora)s
               AND emitido_en <= %(ahora)s AND capturado_en <= %(ahora)s
               AND NOT es_reanalisis
             ORDER BY fuente, estacion, medido_en, emitido_en DESC, capturado_en DESC, id DESC
        ),
        estaciones AS (
            SELECT fuente, estacion,
                   max(medido_en) AS medido_en,
                   sum(precipitacion_mm)
                       FILTER (WHERE medido_en > %(ahora)s - interval '12 hours') AS mm_12h,
                   sum(precipitacion_mm) AS mm_24h,
                   count(*) AS muestras,
                   ST_SetSRID(ST_MakePoint(min(lon), min(lat)), 4326)::geography AS geom
              FROM muestras
             GROUP BY fuente, estacion
            HAVING max(medido_en) >= %(ahora)s - make_interval(mins => %(vigencia_min)s)
        )
        SELECT DISTINCT ON (r.id)
               r.id AS tramo_id, e.fuente, e.estacion, e.mm_12h, e.mm_24h,
               e.muestras, e.medido_en, ST_Distance(r.geom, e.geom) AS metros
          FROM red_vial r
          JOIN estaciones e ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
         ORDER BY r.id, ST_Distance(r.geom, e.geom)
        """,
        {
            "fuentes": fuentes,
            "ahora": ahora,
            "vigencia_min": int(round(vigencia * 60)),
            "radio": radio,
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        salida[f["tramo_id"]] = {
            "fuente": f["fuente"],
            "estacion": f["estacion"],
            "mm_12h": float(f["mm_12h"]) if f["mm_12h"] is not None else None,
            "mm_24h": float(f["mm_24h"]) if f["mm_24h"] is not None else None,
            "muestras": int(f["muestras"]),
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": (ahora - f["medido_en"]).total_seconds() / 3600.0,
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
        }
    return salida


def _leer_humo_por_tramo(cur, cfg: dict, ahora: datetime) -> dict[int, dict]:
    """Estacion mas cercana a cada tramo que declara HUMO o POLVO vigente (v4).

    Alimenta el modulador `humo_observado` (ver el YAML). Es la misma consulta
    que la confirmacion del foco (`_leer_focos_por_tramo`, CTE `mecanismo`)
    pero medida desde el TRAMO y no desde el fuego. Radio y vigencia propios
    del bloque del modulador.
    """
    h = _moduladores_cfg(cfg).get("humo_observado") or {}
    if not h:
        return {}
    mecanismos = [str(m).lower() for m in (h.get("mecanismos") or [])]
    if not mecanismos:
        return {}
    cur.execute(
        """
        WITH estaciones AS (
            SELECT DISTINCT ON (estacion)
                   estacion, estado_tiempo, visibilidad_m, medido_en,
                   ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography AS geom
              FROM weather_samples
             WHERE fuente = %(fuente)s
               AND estacion IS NOT NULL
               AND medido_en >= %(ahora)s - make_interval(mins => %(vigencia_min)s)
               AND medido_en <= %(ahora)s
               AND emitido_en <= %(ahora)s AND capturado_en <= %(ahora)s
               AND NOT es_reanalisis
             ORDER BY estacion, medido_en DESC, emitido_en DESC, capturado_en DESC, id DESC
        )
        SELECT DISTINCT ON (r.id)
               r.id AS tramo_id, e.estacion, e.estado_tiempo, e.visibilidad_m,
               e.medido_en, ST_Distance(r.geom, e.geom) AS metros
          FROM red_vial r
          JOIN estaciones e ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE r.geom IS NOT NULL AND e.estado_tiempo ILIKE ANY(%(patrones)s)
         ORDER BY r.id, ST_Distance(r.geom, e.geom)
        """,
        {
            "fuente": h.get("fuente", "smn-tiepre"),
            "patrones": [f"%{m}%" for m in mecanismos],
            "ahora": ahora,
            "vigencia_min": int(round(float(h.get("vigencia_horas", 3)) * 60)),
            "radio": int(h.get("radio_m", 50000)),
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        texto = (f["estado_tiempo"] or "").lower()
        salida[f["tramo_id"]] = {
            "estacion": f["estacion"],
            "estado_tiempo": f["estado_tiempo"],
            "mecanismo": next((m for m in mecanismos if m in texto), None),
            "visibilidad_m": (
                float(f["visibilidad_m"]) if f["visibilidad_m"] is not None else None
            ),
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": round(
                (ahora - f["medido_en"]).total_seconds() / 3600.0, 2
            ),
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
        }
    return salida


def _leer_antecedente_por_tramo(cur, cfg: dict) -> dict[int, dict]:
    """Condicion antecedente del suelo (CONAE) por tramo, para el modulador (v4).

    Lee la vista `condicion_antecedente_por_tramo` (migracion 064), que ya
    resuelve tramo -> celda por `tramo_celda_clima`. Si la vista no existe
    (base sin migrar) o esta vacia (la fuente `conae` todavia no corrio: es el
    estado al escribir esto) devuelve vacio y el modulador simplemente no
    aparece, igual que hace el motor con ANA, con GloFAS y con el INA.

    NO filtra por `dias_atraso` aca: se trae la ultima fila y quien decide si es
    fresca es `modulador_antecedente`, que la deja escrita como `dato_viejo` en
    vez de hacerla desaparecer.
    """
    cur.execute("SELECT to_regclass('public.condicion_antecedente_por_tramo') AS t")
    if cur.fetchone()["t"] is None:
        log.info("condicion_antecedente_por_tramo no existe: se omite el modulador")
        return {}
    cur.execute(
        """
        SELECT tramo_id, api_mm, api_percentil, fecha, dias_atraso,
               humedad_clase, agua_clase
          FROM condicion_antecedente_por_tramo
        """
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        salida[f["tramo_id"]] = {
            "api_mm": float(f["api_mm"]) if f["api_mm"] is not None else None,
            "api_percentil": (
                float(f["api_percentil"]) if f["api_percentil"] is not None else None
            ),
            "fecha": f["fecha"].isoformat() if f["fecha"] else None,
            "dias_atraso": int(f["dias_atraso"]) if f["dias_atraso"] is not None else None,
            "humedad_clase": f["humedad_clase"],
            "agua_clase": f["agua_clase"],
        }
    return salida


def _leer_indice_fuego_por_tramo(
    cur, cfg: dict, desde: datetime, hasta: datetime
) -> dict[int, dict]:
    """Peor clase de peligro de incendio que alcanza a cada tramo en la ventana.

    Devuelve `{tramo_id -> {estacion, clase, fwi, valido_en, ...}}`.

    CUATRO COSAS QUE LA CONSULTA IMPONE Y POR QUE:

    * **Una sola emision, la MAS RECIENTE de cada (estacion, dia).** La tabla
      guarda todas a proposito, para poder medir despues si el pronostico
      acerto; mezclarlas seria mezclar lo que sabiamos ayer con lo que sabemos
      hoy. Mismo criterio que `_leer_crecidas_pronosticadas` con GloFAS.
    * **El dia se cruza contra la ventana por DIA CALENDARIO.** El indice es
      diario: vale para todo el dia, no para el instante de las 12. Sin esto,
      una ventana de 6 h que no contuviera el mediodia no veria ningun indice.
    * **Se filtran en SQL las clases sin peso.** Las clases 1 y 2 valen cero en
      el YAML y son la mayoria de las filas: traerlas para descartarlas en
      Python significaria cruzar 20.345 tramos contra 250 estaciones-dia de mas.
      El corte sale del YAML, no de un numero aca.
    * **Radio propio (`fuego.indice.radio_m`, 60 km).** Es la mitad de la
      mediana de distancia entre estaciones vecinas de la red del SNMF (120 km):
      nunca se afirma peligro mas cerca de otra estacion que de la que lo
      sostiene. Cubre el 46 % de `red_vial`, y el 54 % restante NO es "tramo sin
      peligro": es tramo sobre el que la red no permite afirmar nada.

    Si la tabla no existe (base sin migrar) se devuelve vacio y el motor sigue
    sin la señal, igual que hace con ANA, con GloFAS y con el INA.
    """
    cur.execute("SELECT to_regclass('public.indices_peligro_fuego') AS t")
    if cur.fetchone()["t"] is None:
        log.info("indices_peligro_fuego no existe: se omite la senal de peligro de incendio")
        return {}

    f = (cfg.get("fuego") or {}).get("indice") or {}
    pesos = {int(k): float(v) for k, v in (f.get("peso_por_clase") or {}).items()}
    con_peso = [c for c, p in pesos.items() if p > 0]
    if not con_peso:
        return {}

    cur.execute(
        """
        WITH ultima AS (
            SELECT codigo, fecha, max(calculado_en) AS calculado_en
              FROM indices_peligro_fuego
             WHERE fuente = %(fuente)s
               AND capturado_en <= %(desde)s AND (calculado_en IS NULL OR calculado_en <= %(desde)s)
               AND fecha >= (%(desde)s AT TIME ZONE %(tz)s)::date
               AND fecha <= (%(hasta)s AT TIME ZONE %(tz)s)::date
             GROUP BY codigo, fecha
        ),
        vigente AS (
            SELECT i.*
              FROM indices_peligro_fuego i
              JOIN ultima u
                ON u.codigo = i.codigo AND u.fecha = i.fecha
               AND u.calculado_en IS NOT DISTINCT FROM i.calculado_en
             WHERE i.fuente = %(fuente)s AND i.capturado_en <= %(desde)s
               AND i.indice_de_peligro = ANY(%(clases)s)
        )
        SELECT r.id AS tramo_id, v.codigo, v.estacion, v.region, v.tipo_estacion,
               v.fecha, v.valido_en, v.dias_antelacion, v.es_pronostico,
               v.indice_de_peligro, v.indice_publicado, v.escala,
               v.funcion, v.indice_reproducible,
               v.fwi, v.umbral_0, v.umbral_1, v.umbral_2, v.umbral_3,
               ST_Distance(r.geom, v.geom) AS metros
          FROM vigente v
          JOIN red_vial r ON ST_DWithin(r.geom, v.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
        """,
        {
            "fuente": f.get("fuente", "snmf-indices-kriging"),
            "desde": desde,
            "hasta": hasta,
            "tz": "America/Argentina/Buenos_Aires",
            "clases": sorted(con_peso),
            "radio": int(f.get("radio_m", 60000)),
        },
    )
    salida: dict[int, dict] = {}
    for fila in cur.fetchall():
        datos = {
            "estacion": fila["estacion"],
            "codigo_estacion": fila["codigo"],
            "region_snmf": fila["region"],
            "tipo_estacion": fila["tipo_estacion"],
            "fecha": fila["fecha"].isoformat() if fila["fecha"] else None,
            "valido_en": fila["valido_en"],
            "dias_antelacion_publicados": fila["dias_antelacion"],
            "es_pronostico": bool(fila["es_pronostico"]),
            "clase": int(fila["indice_de_peligro"]),
            "funcion": fila["funcion"],
            # La capa publica DOS indices distintos en las mismas columnas de
            # umbral, y `funcion` dice cual. `fwi_estacion` clasifica el FWI
            # con cortes propios de cada estacion; `ffmc_patagonia` clasifica
            # el FFMC contra un unico cuarteto compartido (y su `umbral_1` ni
            # siquiera es un corte de FFMC: es viento en km/h).
            #
            # Las dos escalas se llaman 1..5 y NO significan lo mismo: la clase
            # 5 de `fwi_estacion` ocurre el 12,7 % de los dias y la de
            # `ffmc_patagonia` el 73,6 % — tres dias de cada cuatro, todo el
            # anio. Cobrarles el mismo peso era el bug. `indice_de_peligro` ya
            # viene homologado a la escala comun (migracion 058) y
            # `indice_publicado` conserva lo que dijo el organismo, para que la
            # evidencia pueda mostrar las dos cosas sin mezclarlas.
            "escala": fila["escala"],
            "indice_publicado": fila["indice_publicado"],
            "indice_reproducible": fila["indice_reproducible"],
            "fwi": float(fila["fwi"]) if fila["fwi"] is not None else None,
            "umbrales_clase": [
                float(fila[f"umbral_{i}"]) if fila[f"umbral_{i}"] is not None else None
                for i in range(4)
            ],
            "distancia_km": round(float(fila["metros"]) / 1000.0, 2),
        }
        actual = salida.get(fila["tramo_id"])
        # Gana la clase mas alta; a igual clase, la que empieza antes (la que ya
        # esta pasando pesa mas que la de dentro de tres dias); a igual dia, la
        # estacion mas cerca.
        if actual is None or (
            datos["clase"],
            -(datos["dias_antelacion_publicados"] or 0),
            -datos["distancia_km"],
        ) > (
            actual["clase"],
            -(actual["dias_antelacion_publicados"] or 0),
            -actual["distancia_km"],
        ):
            salida[fila["tramo_id"]] = datos
    return salida


def _leer_focos_por_tramo(cur, cfg: dict, ahora: datetime) -> tuple[dict[int, dict], dict]:
    """Focos de calor vigentes cerca de cada tramo, ya confirmados y clasificados.

    Devuelve `({tramo_id -> foco}, metricas)`.

    ---------------------------------------------------------------------
    LA CONFIRMACION MIRA EL MECANISMO, NO LA VISIBILIDAD
    ---------------------------------------------------------------------
    `confirmado` exige que una estacion de superficie (`smn-tiepre`) declare
    HUMO o POLVO EN SUSPENSION en `estado_tiempo`, cerca del foco y cerca en el
    tiempo. NO alcanza con que la visibilidad este baja, y esta medido: los
    unicos 4 focos que el 2026-08-16 tenian estacion a menos de 50 km quedaban
    emparejados con Neuquen reportando 300 m de visibilidad con "Parcialmente
    nublado con niebla". Con "visibilidad < 5.000 m ⇒ confirmado" esos 4 daban
    confirmados y el mecanismo era niebla de invierno; en junio y julio ese
    criterio confirmaria todos los focos del sur del pais.

    Se cuenta igual cuantos confirmaria el criterio ingenuo
    (`confirmables_solo_por_visibilidad`), para que el costo de la regla buena
    —menos confirmaciones— se vea al lado de lo que evita.

    ---------------------------------------------------------------------
    EL DISCRIMINADOR DE ANTORCHAS QUE TODAVIA NO SE PUEDE USAR
    ---------------------------------------------------------------------
    `noches_pixel` cuenta cuantas NOCHES DISTINTAS aparecio un foco en el mismo
    pixel (coordenada redondeada), y `dias_historia` cuantos dias de serie hay
    en `focos_calor`. Los dos viajan hasta `es_antorcha`, que usa la
    reincidencia cuando la historia alcanza y la aproximacion por potencia
    radiativa mientras no. Hoy la tabla tiene 2 dias de historia contra los 7
    que pide el YAML: manda la aproximacion, y eso queda dicho en la evidencia
    de cada foco (`discriminador_antorcha`).
    """
    cur.execute("SELECT to_regclass('public.focos_calor') AS t")
    if cur.fetchone()["t"] is None:
        log.info("focos_calor no existe: se omite la senal de foco de calor")
        return {}, {}

    f = (cfg.get("fuego") or {}).get("foco") or {}
    c = f.get("confirmacion") or {}
    reinc = (f.get("antorcha") or {}).get("reincidencia") or {}
    mecanismos = [str(m).lower() for m in (c.get("mecanismos") or [])]
    patrones = [f"%{m}%" for m in mecanismos] or ["%\x00%"]

    cur.execute(
        """
        WITH vigentes AS (
            SELECT id, geom, medido_en, frp_mw, dia_noche, confianza, satelite,
                   lat_r, lon_r,
                   round(lat::numeric, %(dec)s) AS lat_p,
                   round(lon::numeric, %(dec)s) AS lon_p,
                   extract(epoch FROM (%(ahora)s - medido_en)) / 3600.0 AS horas
              FROM focos_calor
             WHERE fuente = %(serie)s AND capturado_en <= %(ahora)s AND medido_en <= %(ahora)s
               AND medido_en >= %(ahora)s - make_interval(hours => %(vigencia)s)
        ),
        -- Estado del tiempo OBSERVADO. Se toma la ultima emision de cada
        -- (estacion, instante), igual que hace la señal de visibilidad.
        estacion AS (
            SELECT DISTINCT ON (estacion, medido_en)
                   estacion, medido_en, visibilidad_m, estado_tiempo,
                   ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography AS g
              FROM weather_samples
             WHERE fuente = %(tiepre)s
               AND medido_en <= %(ahora)s AND emitido_en <= %(ahora)s AND capturado_en <= %(ahora)s
               AND medido_en >= %(ahora)s - make_interval(hours => %(vigencia)s + %(vent)s)
             ORDER BY estacion, medido_en, emitido_en DESC
        ),
        -- CONFIRMACION POR MECANISMO: humo o polvo en suspension.
        mecanismo AS (
            SELECT DISTINCT ON (v.id)
                   v.id, e.estacion, e.estado_tiempo, e.visibilidad_m,
                   ST_Distance(v.geom, e.g) AS metros
              FROM vigentes v
              JOIN estacion e
                ON ST_DWithin(v.geom, e.g, %(radio_conf)s)
               AND e.medido_en BETWEEN v.medido_en - make_interval(hours => %(vent)s)
                                   AND v.medido_en + make_interval(hours => %(vent)s)
             WHERE e.estado_tiempo ILIKE ANY(%(patrones)s)
             ORDER BY v.id, ST_Distance(v.geom, e.g)
        ),
        -- SOLO PARA LA METRICA: a cuantos focos les confirmaria el criterio
        -- ingenuo de "visibilidad baja". No entra en ninguna decision.
        ingenua AS (
            SELECT DISTINCT v.id
              FROM vigentes v
              JOIN estacion e
                ON ST_DWithin(v.geom, e.g, %(radio_conf)s)
               AND e.medido_en BETWEEN v.medido_en - make_interval(hours => %(vent)s)
                                   AND v.medido_en + make_interval(hours => %(vent)s)
             WHERE e.visibilidad_m IS NOT NULL AND e.visibilidad_m <= %(vis_ingenua)s
        ),
        -- Reincidencia por pixel: el discriminador robusto de antorchas. Se
        -- calcula sobre TODA la historia de la tabla, no sobre la ventana
        -- vigente: la pregunta es si ese pixel se prende todas las noches.
        pixel AS (
            SELECT round(lat::numeric, %(dec)s) AS lat_p,
                   round(lon::numeric, %(dec)s) AS lon_p,
                   count(DISTINCT (medido_en AT TIME ZONE %(tz)s)::date)
                       FILTER (WHERE dia_noche = 'N') AS noches
              FROM focos_calor
             WHERE fuente = %(serie)s AND capturado_en <= %(ahora)s AND medido_en <= %(ahora)s
             GROUP BY 1, 2
        )
        SELECT r.id AS tramo_id, v.id AS foco_id, v.medido_en, v.horas,
               v.frp_mw, v.dia_noche, v.confianza, v.satelite,
               v.lat_r, v.lon_r,
               (m.id IS NOT NULL)  AS confirmado,
               (i.id IS NOT NULL)  AS confirmaria_ingenua,
               m.estacion, m.estado_tiempo, m.visibilidad_m,
               m.metros AS metros_estacion,
               coalesce(p.noches, 0) AS noches_pixel,
               ST_Distance(r.geom, v.geom) AS metros
          FROM vigentes v
          JOIN red_vial r  ON ST_DWithin(r.geom, v.geom, %(radio)s)
          LEFT JOIN mecanismo m ON m.id = v.id
          LEFT JOIN ingenua   i ON i.id = v.id
          LEFT JOIN pixel     p ON p.lat_p = v.lat_p AND p.lon_p = v.lon_p
         WHERE r.geom IS NOT NULL
        """,
        {
            "serie": f.get("fuente", "viirs-firms"),
            "tiepre": (cfg.get("visibilidad") or {}).get("fuente", "smn-tiepre"),
            "ahora": ahora,
            "vigencia": int(f.get("vigencia_horas", 24)),
            "radio": int(f.get("radio_m", 20000)),
            "radio_conf": int(c.get("radio_m", 50000)),
            "vent": int(c.get("ventana_horas", 3)),
            "vis_ingenua": float(c.get("visibilidad_ingenua_m", 5000)),
            "patrones": patrones,
            "dec": int(reinc.get("decimales", 2)),
            "tz": "America/Argentina/Buenos_Aires",
        },
    )
    filas = cur.fetchall()

    # Dias de historia de la tabla: es lo que decide si el discriminador robusto
    # de antorchas puede reemplazar a la aproximacion.
    cur.execute(
        """
        SELECT extract(epoch FROM (max(medido_en) - min(medido_en))) / 86400.0 AS dias
          FROM focos_calor WHERE fuente = %s
        """,
        (f.get("fuente", "viirs-firms"),),
    )
    fila_dias = cur.fetchone()
    dias_historia = float(fila_dias["dias"] or 0.0) if fila_dias else 0.0

    salida: dict[int, dict] = {}
    vistos: set[int] = set()
    confirmados: set[int] = set()
    ingenuos: set[int] = set()
    atenuados: set[int] = set()
    for fila in filas:
        foco = {
            "foco_id": fila["foco_id"],
            "medido_en": fila["medido_en"],
            "horas_desde_medicion": round(float(fila["horas"]), 2),
            "frp_mw": float(fila["frp_mw"]) if fila["frp_mw"] is not None else None,
            "dia_noche": fila["dia_noche"],
            "confianza_viirs": fila["confianza"],
            "satelite": fila["satelite"],
            "lat": float(fila["lat_r"]),
            "lon": float(fila["lon_r"]),
            "confirmado": bool(fila["confirmado"]),
            "estacion": fila["estacion"],
            "estado_tiempo": fila["estado_tiempo"],
            "visibilidad_m": (
                float(fila["visibilidad_m"]) if fila["visibilidad_m"] is not None else None
            ),
            "distancia_estacion_km": (
                round(float(fila["metros_estacion"]) / 1000.0, 2)
                if fila["metros_estacion"] is not None
                else None
            ),
            "noches_pixel": int(fila["noches_pixel"]),
            "dias_historia": round(dias_historia, 2),
            "distancia_km": round(float(fila["metros"]) / 1000.0, 2),
        }
        vistos.add(fila["foco_id"])
        if foco["confirmado"]:
            confirmados.add(fila["foco_id"])
        if fila["confirmaria_ingenua"]:
            ingenuos.add(fila["foco_id"])
        antorcha, _ = (False, None) if foco["confirmado"] else es_antorcha(foco, cfg)
        if antorcha:
            atenuados.add(fila["foco_id"])

        actual = salida.get(fila["tramo_id"])
        # Gana el confirmado; entre no confirmados, el de mayor potencia (que es
        # el menos sospechoso de ser una antorcha) y despues el mas cercano.
        clave = (foco["confirmado"], foco["frp_mw"] or 0.0, -foco["distancia_km"])
        if actual is None or clave > (
            actual["confirmado"], actual["frp_mw"] or 0.0, -actual["distancia_km"]
        ):
            salida[fila["tramo_id"]] = foco

    metricas = {
        "focos_vigentes_cerca_de_ruta": len(vistos),
        "focos_confirmados_por_mecanismo": len(confirmados),
        # Lo que se evito: cuantos confirmaria "visibilidad baja" a secas.
        "focos_confirmables_solo_por_visibilidad": len(ingenuos),
        "focos_atenuados_por_antorcha": len(atenuados),
        "dias_historia_focos": round(dias_historia, 2),
        "discriminador_antorcha": (
            "reincidencia"
            if dias_historia >= float(reinc.get("dias_minimos_historia", 7))
            else "aproximacion_frp"
        ),
    }
    return salida, metricas


def _leer_subidas_rio(cur, cfg: dict, ahora: datetime | None = None) -> dict[str, dict]:
    """Subida de cada estacion hidrologica en las ultimas `horas_tendencia`.

    Devuelve `{ruta -> {estacion, subida_cm, propagacion_dias_min, ...}}` con la
    mayor subida por ruta. Si la fuente ANA no esta (tabla ausente o vacia, o
    sin YAML de estaciones) devuelve vacio y el motor sigue sin la senal: el
    enganche es opcional a proposito.
    """
    estaciones = cargar_estaciones_hidro()
    if not estaciones:
        return {}
    cur.execute("SELECT to_regclass('public.niveles_rio') AS t")
    if cur.fetchone()["t"] is None:
        log.info("niveles_rio no existe: se omite la senal de rio")
        return {}

    horas = int(cfg.get("rio", {}).get("horas_tendencia", 48))
    ahora = ahora or datetime.now(timezone.utc)
    codigos = [str(e["codigo"]) for e in estaciones]
    cur.execute(
        """
        SELECT DISTINCT ON (codigo_estacion) codigo_estacion,
               first_value(nivel_cm) OVER w  AS nivel_viejo,
               last_value(nivel_cm)  OVER w  AS nivel_nuevo,
               max(medido_en)        OVER w  AS ultimo
          FROM niveles_rio
         WHERE codigo_estacion = ANY(%s)
           AND nivel_cm IS NOT NULL
           AND NOT es_historico
           AND medido_en >= %s - make_interval(hours => %s)
           AND medido_en <= %s AND emitido_en <= %s AND capturado_en <= %s
        WINDOW w AS (PARTITION BY codigo_estacion ORDER BY medido_en
                     ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
        """,
        (codigos, ahora, horas, ahora, ahora, ahora),
    )
    subidas = {
        f["codigo_estacion"]: (float(f["nivel_nuevo"]) - float(f["nivel_viejo"]), f["ultimo"])
        for f in cur.fetchall()
    }

    por_ruta: dict[str, dict] = {}
    for est in estaciones:
        subida, ultimo = subidas.get(str(est["codigo"]), (None, None))
        if subida is None:
            continue
        for ruta in est.get("rutas_afectadas") or []:
            actual = por_ruta.get(ruta)
            if actual is None or subida > actual["subida_cm"]:
                por_ruta[ruta] = {
                    "estacion": est.get("nombre"),
                    "codigo_estacion": str(est["codigo"]),
                    "rio": est.get("rio"),
                    "subida_cm": round(subida, 1),
                    "horas_tendencia": horas,
                    "propagacion_dias_min": est.get("propagacion_dias_min"),
                    "propagacion_dias_max": est.get("propagacion_dias_max"),
                    "ultima_medicion": ultimo.isoformat() if ultimo else None,
                }
    return por_ruta


def _leer_prior_crecida_estaciones(cur, cfg: dict) -> dict[str, dict]:
    """Prior historico y veredicto del umbral, POR ESTACION (vista de la 048).

    Lee `prior_crecida_estacion`, que agrega los 30 años de serie del INA
    (`es_historico`, nunca lo vivo) contra el umbral oficial de cada estacion y
    devuelve ademas si ese umbral es usable.

    La vista vive en la base y no aca porque el mismo criterio de "umbral
    sospechoso" ya lo usa `cli.py ina catalogo`: dos copias de esa consulta
    divergen y el dia que una se afine el catalogo va a avisar de una estacion
    que el motor sigue usando. Si la vista no existe (base sin migrar) se
    devuelve vacio y el motor sigue sin las dos senales, igual que hace con ANA
    y con GloFAS: el enganche es opcional a proposito.
    """
    cur.execute("SELECT to_regclass('public.prior_crecida_estacion') AS t")
    if cur.fetchone()["t"] is None:
        log.info("prior_crecida_estacion no existe: se omiten las senales de umbral de rio")
        return {}
    r = cfg.get("rio_umbral", {})
    cur.execute(
        """
        SELECT codigo, nombre, rio, nivel_alerta_cm, nivel_evacuacion_cm, rango_cm,
               dias, dias_alerta, tasa_diaria, mediana_cm,
               umbral_sospechoso, mediana_sobre_umbral, umbrales_no_monotonos
          FROM prior_crecida_estacion
         WHERE operador = %s
        """,
        (r.get("operador", "ina"),),
    )
    salida: dict[str, dict] = {}
    for f in cur.fetchall():
        salida[f["codigo"]] = {
            "codigo_estacion": f["codigo"],
            "estacion": f["nombre"],
            "rio": f["rio"],
            "nivel_alerta_cm": float(f["nivel_alerta_cm"]),
            "rango_cm": float(f["rango_cm"]) if f["rango_cm"] is not None else None,
            "dias": int(f["dias"]),
            "dias_alerta": int(f["dias_alerta"]),
            "tasa_diaria": float(f["tasa_diaria"] or 0.0),
            "mediana_cm": float(f["mediana_cm"]) if f["mediana_cm"] is not None else None,
            "umbral_sospechoso": bool(f["umbral_sospechoso"]),
            "motivo_sospecha": (
                "mediana_sobre_umbral"
                if f["mediana_sobre_umbral"]
                else ("umbrales_no_monotonos" if f["umbrales_no_monotonos"] else None)
            ),
        }
    return salida


def _codigos_usables(prior: dict[str, dict], cfg: dict) -> list[str]:
    """Estaciones cuyo umbral se puede usar. Excluye las SOSPECHOSAS.

    Un umbral que no corresponde al cero de la regla que la estacion publica hoy
    rompe las DOS senales, no solo el prior: si la mediana de la serie ya esta
    por encima del umbral, la lectura de hoy tambien va a estarlo casi siempre.
    Federacion (embalse de Salto Grande, alerta 3,90 m contra una serie de
    mediana 34,20 m) marcaria crecida el 94,8 % de los dias.
    """
    if not (cfg.get("rio_umbral", {}).get("prior") or {}).get(
        "excluir_umbral_sospechoso", True
    ):
        return sorted(prior)
    return sorted(c for c, p in prior.items() if not p["umbral_sospechoso"])


def _leer_subidas_rio_por_tramo(cur, cfg: dict, ahora: datetime | None = None) -> dict[int, dict]:
    """Subida reciente de las estaciones SIN umbral oficial, por tramo.

    Devuelve `{tramo_id -> {estacion, subida_cm, medido_en, dist_ruta_km, ...}}`
    quedandose con la mayor subida cuando hay varias estaciones cerca del mismo
    tramo.

    POR QUE EXISTE, y por que no es un parche de `_leer_subidas_rio`:

    `_leer_subidas_rio` devuelve `{ruta -> ...}` porque las 8 estaciones de ANA
    declaran `rutas_afectadas` A MANO en `config/estaciones_hidro.yaml`. Las del
    INA salen de un catalogo remoto: medido el 2026-08-25, de **473** estaciones
    **96** tienen umbral oficial (y alimentan `rio_umbral`), **377** no lo tienen
    —**ningun organismo lo publica**— y de esas **288 reportaron en las ultimas
    48 h** sin alimentar NADA. Tienen `rutas_afectadas` vacio y en cambio tienen
    geometria, asi que la asociacion correcta es geometrica.

    Y es `ST_DWithin` sobre `geography` y NO `estaciones_hidro.tramo_id`, por la
    misma razon que ya documenta `_leer_niveles_sobre_umbral`: ese campo guarda
    UN tramo de 10 km, el mas cercano, y una crecida no afecta un tramo sino todo
    lo que tiene alrededor.

    LO QUE ESTA SEÑAL NO HACE: no inventa un umbral. Compara la serie contra SU
    PROPIO PASADO, que es lo unico que se puede afirmar sin el numero del
    organismo. Derivar un umbral de percentiles y guardarlo en `nivel_alerta_cm`
    esta explicitamente prohibido y hay un precedente medido de por que
    (`sources/ina/catalogo.py::SQL_UMBRAL_SOSPECHOSO`: una estacion con el umbral
    mal referido daba 94,8 % de los dias "en alerta").

    `NOT es_historico` no es opcional: la carga historica del INA son 30 años de
    serie validada a posteriori, y usarla como lectura de hoy seria fuga
    retrospectiva pura.
    """
    r = cfg.get("rio_relativo", {})
    horas = int(r.get("horas_tendencia", cfg.get("rio", {}).get("horas_tendencia", 48)))
    radio_km = float(r.get("radio_km", 15.0))
    cur.execute(
        """
        WITH serie AS (
            SELECT e.id AS estacion_id, e.codigo, e.nombre, e.rio, e.geom,
                   e.propagacion_dias_min, e.propagacion_dias_max,
                   first_value(n.nivel_cm) OVER w AS nivel_viejo,
                   last_value(n.nivel_cm)  OVER w AS nivel_nuevo,
                   max(n.medido_en)        OVER w AS medido_en
              FROM estaciones_hidro e
              JOIN niveles_rio n
                ON n.codigo_estacion = e.operador || ':' || e.codigo
             WHERE e.activa
               -- SIN umbral oficial: las que lo tienen ya alimentan `rio_umbral`
               -- y meterlas aca las contaria dos veces.
               AND e.nivel_alerta_cm IS NULL
               AND e.geom IS NOT NULL
               AND NOT n.es_historico
               AND n.nivel_cm IS NOT NULL
               AND n.medido_en >= %(ahora)s - make_interval(hours => %(horas)s)
               AND n.medido_en <= %(ahora)s
               AND n.emitido_en <= %(ahora)s AND n.capturado_en <= %(ahora)s
            WINDOW w AS (PARTITION BY e.id ORDER BY n.medido_en
                         ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
        ), subida AS (
            SELECT DISTINCT ON (estacion_id)
                   estacion_id, codigo, nombre, rio, geom, medido_en,
                   propagacion_dias_min, propagacion_dias_max,
                   (nivel_nuevo - nivel_viejo) AS subida_cm
              FROM serie
        )
        SELECT DISTINCT ON (rv.id)
               rv.id AS tramo_id, s.codigo, s.nombre, s.rio, s.subida_cm,
               s.medido_en, s.propagacion_dias_min, s.propagacion_dias_max,
               round((ST_Distance(rv.geom, s.geom) / 1000.0)::numeric, 2) AS dist_ruta_km
          FROM subida s
          JOIN red_vial rv
            ON ST_DWithin(rv.geom, s.geom, %(radio_m)s)
         WHERE s.subida_cm > 0
         ORDER BY rv.id, s.subida_cm DESC
        """,
        {"horas": horas, "radio_m": radio_km * 1000.0, "ahora": ahora or datetime.now(timezone.utc)},
    )
    return {
        f["tramo_id"]: {
            "estacion": f["codigo"],
            "nombre": f["nombre"],
            "rio": f["rio"],
            "subida_cm": float(f["subida_cm"]),
            "medido_en": f["medido_en"],
            "dist_ruta_km": float(f["dist_ruta_km"]) if f["dist_ruta_km"] is not None else None,
            "propagacion_dias_min": f["propagacion_dias_min"],
            "propagacion_dias_max": f["propagacion_dias_max"],
        }
        for f in cur.fetchall()
    }


def _leer_niveles_sobre_umbral(
    cur, cfg: dict, prior: dict | None = None, ahora: datetime | None = None
) -> dict[int, dict]:
    """Tramos con una estacion del INA EN O POR ENCIMA de su nivel de alerta.

    Devuelve `{tramo_id -> {estacion, sobre_alerta_cm, sobre_evacuacion_cm,
    rango_cm, medido_en, dist_ruta_km, ...}}`, quedandose con la estacion mas
    excedida cuando hay varias cerca del mismo tramo.

    NO es un parche de `_leer_subidas_rio` y no puede serlo: aquella devuelve
    `{ruta -> ...}` porque las 8 estaciones de ANA declaran `rutas_afectadas` a
    mano en el YAML. Las 92 del INA salen de un catalogo remoto, tienen
    `rutas_afectadas` vacio y en cambio tienen geometria; la asociacion correcta
    es geometrica.

    Y es `ST_DWithin(r.geom, e.geom, radio)` y no `estaciones_hidro.tramo_id`:
    ese campo guarda el tramo MAS CERCANO, uno solo de 10 km, y una crecida no
    afecta un tramo sino todo lo que tiene alrededor. Medido: por `tramo_id`
    serian 92 tramos; por radio de 15 km son 761 tramos sobre 155 rutas.

    `NOT es_historico` no es opcional: la carga historica del INA son 30 años de
    serie validada a posteriori y usarla como lectura de hoy seria fuga
    retrospectiva pura. El prior mira lo contrario y las dos no se mezclan.
    """
    prior = _leer_prior_crecida_estaciones(cur, cfg) if prior is None else prior
    codigos = _codigos_usables(prior, cfg)
    if not codigos:
        return {}
    r = cfg.get("rio_umbral", {})
    cur.execute(
        """
        WITH vivo AS (
            SELECT e.codigo, e.nombre, e.rio, e.geom,
                   e.nivel_alerta_cm, e.nivel_evacuacion_cm,
                   n.nivel_cm, n.medido_en
              FROM estaciones_hidro e
              JOIN LATERAL (
                  SELECT nivel_cm, medido_en
                    FROM niveles_rio
                   WHERE codigo_estacion = e.operador || ':' || e.codigo
                     AND NOT es_historico
                     AND nivel_cm IS NOT NULL
                     AND medido_en <= %(ahora)s AND emitido_en <= %(ahora)s
                     AND capturado_en <= %(ahora)s
                   ORDER BY medido_en DESC, capturado_en DESC, id DESC
                   LIMIT 1
              ) n ON true
             WHERE e.operador = %(operador)s
               AND e.activa
               AND e.nivel_alerta_cm IS NOT NULL
               AND e.codigo = ANY(%(codigos)s)
               AND n.medido_en >= %(ahora)s - make_interval(hours => %(frescura)s)
               AND n.nivel_cm >= e.nivel_alerta_cm
        )
        SELECT r.id AS tramo_id, v.codigo, v.nombre, v.rio,
               v.nivel_cm, v.nivel_alerta_cm, v.nivel_evacuacion_cm, v.medido_en,
               ST_Distance(r.geom, v.geom) AS metros,
               extract(epoch FROM (%(ahora)s - v.medido_en)) / 3600.0 AS horas
          FROM vivo v
          JOIN red_vial r ON ST_DWithin(r.geom, v.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
        """,
        {
            "operador": r.get("operador", "ina"),
            "codigos": codigos,
            "ahora": ahora or datetime.now(timezone.utc),
            "frescura": int(r.get("horas_frescura", 72)),
            "radio": int(r.get("radio_m", 15000)),
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        alerta = float(f["nivel_alerta_cm"])
        evac = f["nivel_evacuacion_cm"]
        fila = {
            "estacion": f["nombre"],
            "codigo_estacion": f["codigo"],
            "rio": f["rio"],
            "nivel_cm": float(f["nivel_cm"]),
            "nivel_alerta_cm": alerta,
            "nivel_evacuacion_cm": float(evac) if evac is not None else None,
            "sobre_alerta_cm": round(float(f["nivel_cm"]) - alerta, 1),
            "sobre_evacuacion_cm": (
                round(float(f["nivel_cm"]) - float(evac), 1) if evac is not None else None
            ),
            "rango_cm": round(float(evac) - alerta, 1) if evac is not None else None,
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": round(float(f["horas"]), 1),
            "dist_ruta_km": round(float(f["metros"]) / 1000.0, 2),
        }
        actual = salida.get(f["tramo_id"])
        if actual is None or fila["sobre_alerta_cm"] > actual["sobre_alerta_cm"]:
            salida[f["tramo_id"]] = fila
    return salida


def _leer_niveles_pna_sobre_umbral(cur, cfg: dict, ahora: datetime | None = None) -> dict[int, dict]:
    """Tramos con un puerto de Prefectura EN O POR ENCIMA de su nivel de alerta.

    Gemela de `_leer_niveles_sobre_umbral` con TRES diferencias que no son
    cosmeticas:

    1. **La unidad es METROS.** `alturas_pna` publica `registro`, `alerta` y
       `evacuacion` en metros; `estaciones_hidro` los publica en centimetros.
       Las dos senales NO comparten ni configuracion ni campos de evidencia por
       esto: un `sobre_alerta_cm` de 0,24 y un `sobre_alerta_m` de 0,24 son
       cosas distintas y confundirlas no rompe nada visible.
    2. **La lectura se toma por puerto y no por operador.** No hay columna
       `activa` ni catalogo de operadores: `puertos_pna` es la lista, y los 4
       puertos sin umbral publicado quedan afuera solos (`alerta IS NOT NULL`).
    3. **Se mira la lectura mas nueva sin importar por que camino entro.**
       `alturas_pna` recibe de `pna_web` (sitio publico) y de `pna` (capa
       SINAME, hoy pausada por AUTH). Son el MISMO organismo publicando el
       mismo dato: quedarse con la mas nueva es lo correcto, y filtrar por
       fuente dejaria la senal muda si se cae el camino elegido.

    La frescura corta duro a `horas_frescura` (36 h medidas, no elegidas). Un
    puerto que no publica hace mas que eso no dice nada de hoy.
    """
    r = cfg.get("pna_umbral", {})
    if not r.get("habilitada", False):
        return {}
    cur.execute(
        """
        WITH vivo AS (
            SELECT DISTINCT ON (p.id_externo)
                   p.id_externo, p.estacion, p.rio, p.geom,
                   p.alerta AS alerta_m, p.evacuacion AS evacuacion_m,
                   a.registro AS registro_m, a.medido_en, a.fuente
              FROM puertos_pna p
              JOIN alturas_pna a ON a.id_externo = p.id_externo
             WHERE p.geom IS NOT NULL
               AND p.alerta IS NOT NULL
               AND a.registro IS NOT NULL
               AND a.medido_en >= %(ahora)s - make_interval(hours => %(frescura)s)
               AND a.medido_en <= %(ahora)s AND a.emitido_en <= %(ahora)s
               AND a.capturado_en <= %(ahora)s
             ORDER BY p.id_externo, a.medido_en DESC, a.capturado_en DESC, a.id DESC
        )
        SELECT r.id AS tramo_id, v.id_externo, v.estacion, v.rio,
               v.registro_m, v.alerta_m, v.evacuacion_m, v.medido_en, v.fuente,
               ST_Distance(r.geom, v.geom) AS metros,
               extract(epoch FROM (%(ahora)s - v.medido_en)) / 3600.0 AS horas
          FROM vivo v
          JOIN red_vial r ON ST_DWithin(r.geom, v.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
           AND v.registro_m >= v.alerta_m
        """,
        {
            "ahora": ahora or datetime.now(timezone.utc),
            "frescura": int(r.get("horas_frescura", 36)),
            "radio": int(r.get("radio_m", 15000)),
        },
    )
    excluir_sospechoso = bool(r.get("excluir_umbral_sospechoso", True))
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        alerta = float(f["alerta_m"])
        evac = f["evacuacion_m"]
        evac = float(evac) if evac is not None else None
        # Sin rampa que construir: la evacuacion tiene que estar POR ENCIMA de
        # la alerta. Se descarta el umbral, no el puerto: la rampa cae al ancho
        # por defecto y queda marcado en la evidencia.
        if excluir_sospechoso and evac is not None and evac <= alerta:
            evac = None
        fila = {
            "puerto": f["estacion"],
            "fuentes": ["pna_web" if f["fuente"] == "pna_web" else "pna"],
            "linaje": "pna",
            "id_externo": f["id_externo"],
            "rio": f["rio"],
            "registro_m": float(f["registro_m"]),
            "alerta_m": alerta,
            "evacuacion_m": evac,
            "sobre_alerta_m": round(float(f["registro_m"]) - alerta, 3),
            "sobre_evacuacion_m": (
                round(float(f["registro_m"]) - evac, 3) if evac is not None else None
            ),
            "rango_m": round(evac - alerta, 3) if evac is not None else None,
            "medido_en": f["medido_en"].isoformat() if f["medido_en"] else None,
            "horas_desde_medicion": round(float(f["horas"]), 1),
            "dist_ruta_km": round(float(f["metros"]) / 1000.0, 2),
        }
        actual = salida.get(f["tramo_id"])
        if actual is None or fila["sobre_alerta_m"] > actual["sobre_alerta_m"]:
            salida[f["tramo_id"]] = fila
    return salida


def _leer_prior_crecida(cur, cfg: dict, prior: dict | None = None) -> dict[int, dict]:
    """Tasa base de inundacion por TRAMO, desde el prior por estacion.

    Mismo criterio de asociacion que `_leer_niveles_sobre_umbral` (radio, no
    `tramo_id`) para que el piso y la lectura en vivo hablen de los mismos
    tramos. Cuando dos estaciones alcanzan el mismo tramo gana la de mayor tasa:
    el prior es "cada cuanto se inunda ACA", y el punto mas expuesto manda.
    """
    prior = _leer_prior_crecida_estaciones(cur, cfg) if prior is None else prior
    p = (cfg.get("rio_umbral", {}).get("prior")) or {}
    dias_minimos = float(p.get("dias_minimos", 365))
    utiles = {
        c: d
        for c, d in prior.items()
        if c in set(_codigos_usables(prior, cfg))
        and d["dias_alerta"] > 0
        and d["dias"] >= dias_minimos
    }
    if not utiles:
        return {}
    r = cfg.get("rio_umbral", {})
    cur.execute(
        """
        SELECT r.id AS tramo_id, e.codigo,
               ST_Distance(r.geom, e.geom) AS metros
          FROM estaciones_hidro e
          JOIN red_vial r ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE e.operador = %(operador)s AND e.activa
           AND e.codigo = ANY(%(codigos)s) AND r.geom IS NOT NULL
        """,
        {
            "operador": r.get("operador", "ina"),
            "codigos": sorted(utiles),
            "radio": int(r.get("radio_m", 15000)),
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        datos = utiles[f["codigo"]] | {"dist_ruta_km": round(float(f["metros"]) / 1000.0, 2)}
        actual = salida.get(f["tramo_id"])
        if actual is None or datos["tasa_diaria"] > actual["tasa_diaria"]:
            salida[f["tramo_id"]] = datos
    return salida


def _leer_pronostico_nivel_por_tramo(
    cur, cfg: dict, desde: datetime, hasta: datetime
) -> dict[int, dict]:
    """Tramos con una estacion del INA cuyo PRONOSTICO de nivel cruza su
    propio umbral oficial dentro de `[desde, hasta]`.

    Devuelve `{tramo_id -> {...}}`. Vacio si la señal esta apagada
    (`rio_pronostico.habilitada`, `false` por defecto) o si `pronostico_nivel`
    todavia no existe (enganche opcional, mismo criterio que ANA y GloFAS).

    JOIN CORREGIDO CONTRA LO ASUMIDO AL PRINCIPIO: no es por
    `estaciones_hidro.serie_id` -- ese es el id de la serie OBSERVADA del
    catalogo `a5` (migracion 047), un espacio de ids DISTINTO del catalogo de
    pronostico. Verificado en vivo el 2026-08-17 (estacion 19, Corrientes:
    `serie_id` observado = 19, `seriesid` de pronostico = 1540): lo que
    coincide entre los dos catalogos del INA es el CODIGO DE ESTACION
    (`estaciones_hidro.codigo` = `sitecode`/`estacion_id` del catalogo de
    pronostico), que es lo que guarda `pronostico_nivel.estacion`. Ver
    `sources/ina_pronostico/FUENTE.md`.

    Mismo criterio geometrico que `_leer_niveles_sobre_umbral`: `ST_DWithin`
    contra TODA `red_vial` con el radio de `rio_umbral` (no `tramo_id`, que
    es solo el tramo mas cercano), y mismo criterio de "una corrida de modelo
    por serie": se usa la emision MAS RECIENTE de cada `serie_id` que no sea
    mas vieja que `antiguedad_emision_max_horas` (verificado en vivo: una de
    las calibraciones de San Nicolas/Ramallo llevaba casi 2 meses sin correr,
    y sus valores futuros igual habrian caido dentro de cualquier ventana si
    no se corta por edad de la CORRIDA, no de la lectura pronosticada).
    """
    r = cfg.get("rio_pronostico", {})
    if not r.get("habilitada", False):
        return {}
    cur.execute("SELECT to_regclass('public.pronostico_nivel') AS t")
    if cur.fetchone()["t"] is None:
        log.info("pronostico_nivel no existe: se omite la senal rio_pronostico")
        return {}

    radio = int((cfg.get("rio_umbral") or {}).get("radio_m", 15000))
    antiguedad_max = int(r.get("antiguedad_emision_max_horas", 168))
    cur.execute(
        """
        WITH ultima_emision AS (
            SELECT DISTINCT ON (serie_id) serie_id, emitido_en
              FROM pronostico_nivel
             WHERE emitido_en >= %(desde)s - make_interval(hours => %(antiguedad_max)s)
               AND emitido_en <= %(desde)s AND capturado_en <= %(desde)s
             ORDER BY serie_id, emitido_en DESC
        ),
        en_ventana AS (
            SELECT p.serie_id, p.estacion, p.valor, p.unidad, p.valido_en, p.emitido_en
              FROM pronostico_nivel p
              JOIN ultima_emision u
                ON u.serie_id = p.serie_id AND u.emitido_en = p.emitido_en
             WHERE p.valido_en >= %(desde)s AND p.valido_en < %(hasta)s
               AND p.capturado_en <= %(desde)s
        ),
        pico AS (
            SELECT DISTINCT ON (serie_id)
                   serie_id, estacion, valor, unidad, valido_en, emitido_en
              FROM en_ventana
             ORDER BY serie_id, valor DESC
        )
        SELECT r.id AS tramo_id, pico.serie_id, e.codigo, e.nombre, e.rio,
               pico.valor, pico.unidad, pico.valido_en, pico.emitido_en,
               e.nivel_alerta_cm, e.nivel_evacuacion_cm,
               ST_Distance(r.geom, e.geom) AS metros
          FROM pico
          JOIN estaciones_hidro e
            ON e.operador = %(operador)s AND e.codigo = pico.estacion
          JOIN red_vial r ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE e.activa AND e.nivel_alerta_cm IS NOT NULL AND r.geom IS NOT NULL
        """,
        {
            "operador": r.get("operador", "ina"),
            "radio": radio,
            "antiguedad_max": antiguedad_max,
            "desde": desde,
            "hasta": hasta,
        },
    )
    salida: dict[int, dict] = {}
    for f in cur.fetchall():
        unidad = (f["unidad"] or "m").strip().lower()
        if unidad not in ("m", "metros", "meter", "meters"):
            # Unidad que no sabemos convertir sin inventar un factor: se
            # descarta esta fila en vez de comparar cm contra otra cosa.
            continue
        alerta = float(f["nivel_alerta_cm"])
        evac = f["nivel_evacuacion_cm"]
        valor_cm = float(f["valor"]) * 100.0
        if valor_cm < alerta:
            continue
        fila = {
            "estacion": f["nombre"],
            "codigo_estacion": f["codigo"],
            "rio": f["rio"],
            "serie_id": f["serie_id"],
            "valor_cm": round(valor_cm, 1),
            "nivel_alerta_cm": alerta,
            "nivel_evacuacion_cm": float(evac) if evac is not None else None,
            "sobre_alerta_cm": round(valor_cm - alerta, 1),
            "cruza_alerta": True,
            "cruza_evacuacion": evac is not None and valor_cm >= float(evac),
            "valido_en": f["valido_en"].isoformat() if f["valido_en"] else None,
            "emitido_en": f["emitido_en"].isoformat() if f["emitido_en"] else None,
            "dist_ruta_km": round(float(f["metros"]) / 1000.0, 2),
        }
        actual = salida.get(f["tramo_id"])
        if actual is None or fila["sobre_alerta_cm"] > actual["sobre_alerta_cm"]:
            salida[f["tramo_id"]] = fila
    return salida


def _leer_crecidas_pronosticadas(
    cur, cfg: dict, desde: datetime, hasta: datetime
) -> dict[int, dict]:
    """Crecimiento relativo del caudal pronosticado, por tramo de red_vial.

    Devuelve `{tramo_id -> crecida}`. Vacio si la fuente `inundacion` todavia no
    corrio (tabla ausente o sin filas utiles): el enganche es opcional, igual
    que el de ANA.

    Tres condiciones que impone la fuente y que estan CABLEADAS en la consulta:
      * `NOT sospechoso`: a 0,05 grados la celda puede caer fuera del cauce y la
        API devuelve un numero plausible y falso sin avisar. Esas filas son dato
        ausente y no se promedian ni se miran.
      * una sola emision, la MAS RECIENTE de cada punto: la tabla guarda todas a
        proposito para poder medir despues si el pronostico acerto, y mezclarlas
        seria mezclar lo que sabiamos ayer con lo que sabemos hoy.
      * la referencia es el caudal del dia 0 de ESA misma emision, o sea el
        estado de hoy del mismo punto. Comparar contra otro punto o contra
        `caudal_referencia_m3s` (que es un ancla de orden de magnitud para
        detectar celdas corridas, no una media historica) daria cualquier cosa.
    """
    cur.execute("SELECT to_regclass('public.pronostico_caudal') AS t")
    if cur.fetchone()["t"] is None:
        log.info("pronostico_caudal no existe: se omite la senal de caudal")
        return {}

    c = cfg.get("caudal", {})
    radio_m = int(float(c.get("radio_km", 50)) * 1000)
    rutas_por_punto = _rutas_por_punto_hidro()

    cur.execute(
        """
        WITH ultima AS (
            SELECT punto, max(emitido_en) AS emitido_en
              FROM pronostico_caudal
             WHERE NOT sospechoso
               AND emitido_en <= %(desde)s AND capturado_en <= %(desde)s
             GROUP BY punto
        ),
        serie AS (
            SELECT p.punto, p.nombre_punto, p.rio, p.geom, p.fecha, p.caudal_m3s,
                   p.caudal_p25_m3s, p.caudal_p75_m3s, p.dias_antelacion, p.emitido_en
              FROM pronostico_caudal p
              JOIN ultima u ON u.punto = p.punto AND u.emitido_en = p.emitido_en
             WHERE NOT p.sospechoso AND p.caudal_m3s IS NOT NULL AND p.capturado_en <= %(desde)s
        ),
        hoy AS (
            SELECT DISTINCT ON (punto) punto, caudal_m3s AS caudal_hoy
              FROM serie ORDER BY punto, dias_antelacion
        ),
        pico AS (
            SELECT DISTINCT ON (punto)
                   punto, nombre_punto, rio, geom, fecha, caudal_m3s,
                   caudal_p25_m3s, caudal_p75_m3s, emitido_en
              FROM serie
             WHERE fecha >= (%(desde)s AT TIME ZONE 'UTC')::date
               AND fecha <= (%(hasta)s AT TIME ZONE 'UTC')::date
             ORDER BY punto, caudal_m3s DESC
        )
        SELECT pico.*, hoy.caudal_hoy
          FROM pico JOIN hoy ON hoy.punto = pico.punto
        """,
        {"desde": desde, "hasta": hasta},
    )
    filas = cur.fetchall()

    por_tramo: dict[int, dict] = {}
    for f in filas:
        caudal_hoy = float(f["caudal_hoy"] or 0)
        caudal_max = float(f["caudal_m3s"] or 0)
        if caudal_hoy <= 0:
            # Sin referencia no hay razon posible; no se inventa una.
            continue
        razon = caudal_max / caudal_hoy
        p25, p75 = f["caudal_p25_m3s"], f["caudal_p75_m3s"]
        dispersion = None
        if p25 is not None and p75 is not None and caudal_max > 0:
            dispersion = (float(p75) - float(p25)) / caudal_max
        crecida = {
            "punto": f["punto"],
            "nombre_punto": f["nombre_punto"],
            "rio": f["rio"],
            "caudal_hoy_m3s": round(caudal_hoy, 1),
            "caudal_max_m3s": round(caudal_max, 1),
            "razon": round(razon, 3),
            "fecha_pico": f["fecha"].isoformat() if f["fecha"] else None,
            "dispersion": round(dispersion, 4) if dispersion is not None else None,
            "emitido_en": f["emitido_en"].isoformat() if f["emitido_en"] else None,
        }
        rutas = rutas_por_punto.get(f["punto"]) or []
        if not rutas:
            continue
        cur.execute(
            """
            SELECT r.id FROM red_vial r
             WHERE r.ruta = ANY(%s) AND r.geom IS NOT NULL
               AND ST_DWithin(r.geom, %s::geography, %s)
            """,
            (rutas, f["geom"], radio_m),
        )
        for fila in cur.fetchall():
            actual = por_tramo.get(fila["id"])
            if actual is None or crecida["razon"] > actual["razon"]:
                por_tramo[fila["id"]] = crecida
    return por_tramo


@lru_cache(maxsize=1)
def _rutas_por_punto_hidro() -> dict[str, list[str]]:
    """`{clave_punto -> rutas_afectadas}` de config/puntos_hidro_pronostico.yaml."""
    archivo = DIR_CONFIG / "puntos_hidro_pronostico.yaml"
    if not archivo.is_file():
        return {}
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8")) or {}
    return {
        p["clave"]: list(p.get("rutas_afectadas") or [])
        for p in (datos.get("puntos") or [])
        if p.get("activo", True)
    }


def _leer_tramos_con_puente(cur, cfg: dict) -> set[int]:
    """Tramos donde la ruta cruza un cauce, aproximados por `puentes_limitados`.

    Proxy imperfecto y documentado: el listado de la DNV es de puentes con
    limitacion de PESO, no un inventario de cruces. Donde hay puente hay cruce,
    pero hay cruces sin puente listado, y solo cubre la red nacional.
    """
    cur.execute("SELECT count(*) AS n FROM puentes_limitados")
    if cur.fetchone()["n"] == 0:
        return set()
    radio = int(cfg.get("puentes", {}).get("radio_m", 2000))
    cur.execute(
        """
        SELECT DISTINCT r.id
          FROM red_vial r
          JOIN puentes_limitados p ON codigo_via(p.ruta) = codigo_via(r.ruta)
           AND provincia_compatible(r.ruta,p.provincia,r.provincia)
           AND CASE WHEN r.km_oficial AND p.km IS NOT NULL
                    THEN p.km >= r.km_desde AND p.km < r.km_hasta
                    ELSE ST_DWithin(r.geom, p.geom, %s)
               END
        """,
        (radio,),
    )
    return {f["id"] for f in cur.fetchall()}


def _leer_tasa_base(
    cur, cfg: dict, ahora: datetime | None = None,
    dias_por_tramo: dict[int, float] | None = None,
) -> tuple[dict[int, int], float]:
    """Eventos historicos YA CERRADOS por tramo, y dias de historia disponibles.

    Los vivos ya aportan como señal. Los desmentidos, los no viales y las
    copias unificadas tampoco son antecedentes de un incidente real.
    Para cada tramo se mide el tiempo transcurrido desde su propio primer
    antecedente admisible. Es una cota del plazo con datos. No garantiza
    actividad continua del proveedor durante todo ese tiempo.

    DOS DECISIONES MEDIDAS, NO DE GUSTO (2026-08-19):

    1. Se lee el match PERSISTIDO (`evento_tramo`, migracion 074), no un
       `ST_DWithin` contra `red_vial`. El join espacial sobre TODOS los
       eventos cerrados (608, geometrias de hasta 12.634 vertices) tardaba
       24-28 s cada 30 min —al borde del `statement_timeout` de 30 s— y el
       19/08 a las 11:06 un `QueryCanceled` aca tiro la corrida ENTERA de
       amenazas. Con `evento_tramo` el mismo resultado (7.218 tramos, conteo
       identico) sale en 0,07 s. Es ademas el mismo match que usa el motor para
       los eventos vivos: un evento que matcheo a un tramo cuando estaba activo
       es el que se cuenta como historia de ESE tramo cuando vence, y no otro
       calculado con otro radio.
    2. Se CORTOCIRCUITA por `dias_minimos` ANTES de consultar. Si la historia
       no alcanza, `aporte_tasa_base` devuelve `None` para todos los tramos y
       el conteo es trabajo inutil: ni siquiera entra al calculo. Devolver `{}`
       no cambia ninguna amenaza (ningun tramo recibia aporte) y saca de
       `candidatos` a los tramos que solo estaban ahi por su historia, que de
       todos modos terminaban en `evaluar_tramo -> None`.
    """
    ahora = ahora or datetime.now(timezone.utc)
    cur.execute("""
        SELECT min(primera_vez_visto) AS desde FROM hechos_viales_evaluables
         WHERE estado <> 'desmentido' AND primera_vez_visto <= %s
           AND coalesce(veredicto_humano::text, '') NOT IN ('incorrecto', 'no_es_vial')
    """, (ahora,))
    fila = cur.fetchone()
    if not fila or fila["desde"] is None:
        return {}, 0.0
    dias = max(0.0, (ahora - fila["desde"]).total_seconds() / 86400.0)

    dias_minimos = float(cfg.get("tasa_base", {}).get("dias_minimos", 7))
    if dias < dias_minimos:
        return {}, dias

    cur.execute(
        """
        SELECT et.tramo_id, count(DISTINCT et.event_id) AS n,
               min(e.primera_vez_visto) AS inicio
          FROM evento_tramo et
          JOIN hechos_viales_evaluables e ON e.id = et.event_id
         WHERE e.estado = 'vencido' AND e.primera_vez_visto <= %s
           AND e.ultima_actualizacion <= %s
           AND coalesce(e.veredicto_humano::text, '') NOT IN ('incorrecto', 'no_es_vial')
           AND NOT EXISTS (SELECT 1 FROM eventos_unificados u WHERE u.origen_id=e.id)
         GROUP BY et.tramo_id
        """, (ahora, ahora),
    )
    por_tramo = {}
    for f in cur.fetchall():
        plazo = (ahora - f["inicio"]).total_seconds() / 86400
        if plazo >= dias_minimos:
            por_tramo[f["tramo_id"]] = f["n"]
            if dias_por_tramo is not None:
                dias_por_tramo[f["tramo_id"]] = plazo
    return por_tramo, dias


def _leer_exposicion_por_tramo(cur) -> tuple[dict[int, dict], dict]:
    """`({tramo_id -> {exposicion, tmda, ...}}, metricas)` desde `red_vial`.

    La exposicion es un ATRIBUTO PERMANENTE del tramo, no una señal: se calcula
    una vez al cargar el TMDA (`sources/red_vial/tmda.py`, migracion 056) y aca
    solo se lee. Por eso no depende de la ventana ni se recalcula por corrida.

    Si las columnas no existen (base sin migrar) se devuelve vacio y el motor
    sigue calculando amenazas sin riesgo, exactamente igual que hace con ANA,
    con GloFAS y con el INA: el enganche es opcional a proposito.

    **Un tramo que no figura aca NO tiene exposicion cero: no tiene exposicion.**
    El diccionario devuelto solo trae los tramos CON dato, y `calcular_amenazas`
    le pasa `None` a los demas. Un `0.0` por defecto convertiria en cero el
    riesgo de toda la red provincial.
    """
    cur.execute(
        """
        SELECT count(*) AS n FROM information_schema.columns
         WHERE table_name = 'red_vial' AND column_name = 'exposicion'
        """
    )
    if not cur.fetchone()["n"]:
        log.info("red_vial.exposicion no existe: se omite el calculo de riesgo")
        return {}, {"columnas_presentes": False}

    cur.execute(
        """
        SELECT id, exposicion, tmda, tmda_anio, tmda_fuente, tmda_estacion,
               jurisdiccion
          FROM red_vial
         WHERE exposicion IS NOT NULL
        """
    )
    salida = {
        f["id"]: {
            "exposicion": float(f["exposicion"]),
            "tmda": int(f["tmda"]) if f["tmda"] is not None else None,
            "tmda_anio": f["tmda_anio"],
            "tmda_fuente": f["tmda_fuente"],
            "tmda_estacion": f["tmda_estacion"],
        }
        for f in cur.fetchall()
    }

    # La cobertura se reporta SIEMPRE, tenga el valor que tenga: si el 82 % de
    # la red queda sin dato, eso tiene que estar en el resumen de la corrida y
    # no escondido detras de un ranking que solo muestra a los que si tienen.
    cur.execute(
        """
        SELECT jurisdiccion,
               count(*)                                    AS tramos,
               count(*) FILTER (WHERE exposicion IS NOT NULL) AS con_exposicion
          FROM red_vial
         GROUP BY jurisdiccion
        """
    )
    por_jurisdiccion = {
        (f["jurisdiccion"] or "sin_jurisdiccion"): {
            "tramos": f["tramos"],
            "con_exposicion": f["con_exposicion"],
        }
        for f in cur.fetchall()
    }
    total = sum(d["tramos"] for d in por_jurisdiccion.values())
    con = sum(d["con_exposicion"] for d in por_jurisdiccion.values())
    metricas = {
        "columnas_presentes": True,
        "tramos_red": total,
        "tramos_con_exposicion": con,
        "tramos_sin_exposicion": total - con,
        "cobertura_pct": round(100.0 * con / total, 1) if total else 0.0,
        "por_jurisdiccion": por_jurisdiccion,
    }
    return salida, metricas


def _leer_rutas_de_tramos(cur, tramo_ids: list[int]) -> dict[int, str]:
    if not tramo_ids:
        return {}
    cur.execute("SELECT id, ruta FROM red_vial WHERE id = ANY(%s)", (tramo_ids,))
    return {f["id"]: f["ruta"] for f in cur.fetchall()}


# ---------------------------------------------------------------------------
# Orquestacion
# ---------------------------------------------------------------------------


def validar_reglas(cur, cfg: dict) -> list[str]:
    """Avisa por cada fuente nombrada en las reglas que no exista o esté inactiva.

    El YAML lista fuentes por su `clave` y nadie chequeaba que existieran. El
    resultado medido: de las seis autoridades declaradas en
    `cierre_confirmado.autoridades_viales`, **tres no producen nada** —`dvba`
    está activa e implementada pero con 0 corridas, y `vialidad_santa_fe` y
    `vialidad_buenos_aires` están desactivadas—. La regla del cierre confirmado
    lleva probabilidad 1.00: una lista que parece cubrir seis provincias y en
    realidad cubre tres es exactamente el tipo de sobreconfianza silenciosa que
    arruina la calibración, porque el hueco no se ve en ningún número.

    Sólo LOGUEA, no corrige ni corta. Las claves del YAML son configuración
    editable a mano y borrarlas es una decisión del que mantiene las reglas, no
    del motor: puede haber una fuente declarada a propósito porque está a punto
    de implementarse. Lo que no puede pasar es que el hueco sea invisible.

    Devuelve la lista de avisos (además de loguearlos) para poder testearlo sin
    capturar logs.
    """
    claves: list[tuple[str, str]] = []
    cierre = cfg.get("cierre_confirmado") or {}
    for grupo in ("autoridades_viales", "autoridades_frontera"):
        for clave in cierre.get(grupo) or []:
            claves.append((f"cierre_confirmado.{grupo}", str(clave)))
    fuente_smn = (cfg.get("alertas_smn") or {}).get("fuente")
    if fuente_smn:
        claves.append(("alertas_smn.fuente", str(fuente_smn)))

    if not claves:
        return []

    cur.execute(
        "SELECT clave, activa FROM sources WHERE clave = ANY(%s)",
        (sorted({c for _, c in claves}),),
    )
    estado = {f["clave"]: f["activa"] for f in cur.fetchall()}

    # Una fuente puede estar activa y no haber corrido nunca: `dvba` es justo
    # ese caso y es el más engañoso, porque `sources list` la muestra sana.
    cur.execute(
        """
        SELECT s.clave, count(r.id) FILTER (WHERE NOT r.dry_run) AS corridas
          FROM sources s LEFT JOIN ingestion_runs r ON r.source_id = s.id
         WHERE s.clave = ANY(%s)
         GROUP BY s.clave
        """,
        (sorted({c for _, c in claves}),),
    )
    corridas = {f["clave"]: f["corridas"] for f in cur.fetchall()}

    # Mismo criterio que las fuentes: se avisa, no se corrige. Una señal sin
    # procedencia declarada no corta la corrida —el dato igual sale, marcado—
    # pero no puede pasar en silencio.
    de_fuentes: list[str] = []
    for origen, clave in claves:
        if clave not in estado:
            de_fuentes.append(f"{origen}: la fuente '{clave}' no existe en `sources`")
        elif not estado[clave]:
            de_fuentes.append(f"{origen}: la fuente '{clave}' está desactivada")
        elif not corridas.get(clave):
            de_fuentes.append(
                f"{origen}: la fuente '{clave}' está activa pero nunca corrió "
                "(0 corridas reales)"
            )

    avisos = de_fuentes
    for aviso in avisos:
        log.warning("reglas_probabilidad.yaml — %s", aviso)
    if de_fuentes:
        log.warning(
            "%d de %d fuentes declaradas en las reglas no aportan nada: la regla "
            "que las usa cubre menos de lo que aparenta",
            len(de_fuentes), len(claves),
        )
    return avisos


def _tabla_fenomeno_rol(amenazas: list[Amenaza]) -> dict:
    """{fenomeno: {rol: {filas, aportan, senales}}} sobre la evidencia de la ventana.

    Es la tabla del diagnostico de la v4, VIVA. `filas` cuenta aportes y
    lecturas verdes; `aportan` solo los que suman probabilidad. `senales` dice
    que señales sostienen la celda (o sea, cuantas fuentes distintas la
    alimentan).
    """
    tabla: dict[str, dict[str, dict]] = {}
    for a in amenazas:
        for ap in list(a.aportes) + list(a.lecturas):
            if not ap.fenomeno:
                continue
            rol = ap.rol or "sin_rol"
            celda = tabla.setdefault(ap.fenomeno, {}).setdefault(
                rol, {"filas": 0, "aportan": 0, "senales": set()}
            )
            celda["filas"] += 1
            if ap.valor > 0:
                celda["aportan"] += 1
            celda["senales"].add(ap.senal)
    return {
        f: {
            r: {"filas": c["filas"], "aportan": c["aportan"], "senales": sorted(c["senales"])}
            for r, c in roles.items()
        }
        for f, roles in tabla.items()
    }


def _tabla_moduladores(amenazas: list[Amenaza]) -> dict:
    """{modulador: {declarados, aplicados, topeados, subieron, bajaron}} de la ventana."""
    tabla: dict[str, dict[str, int]] = {}
    for a in amenazas:
        for item in a.senales.values():
            for m in item.get("moduladores") or []:
                fila = tabla.setdefault(
                    m["modulador"],
                    {"declarados": 0, "aplicados": 0, "topeados": 0, "subieron": 0, "bajaron": 0},
                )
                fila["declarados"] += 1
                if m.get("aplicado"):
                    fila["aplicados"] += 1
                    if float(m.get("factor", 1.0)) > 1.0:
                        fila["subieron"] += 1
                    elif float(m.get("factor", 1.0)) < 1.0:
                        fila["bajaron"] += 1
                    if item.get("topeado_por_modulacion"):
                        fila["topeados"] += 1
    return tabla


#: Fuente que sostiene cada señal fija, para la tabla fenomeno x rol. Los
#: `evento_<tipo>` traen sus fuentes en `detalle.fuentes` y no figuran aca.
#: Tiene que coincidir con `FUENTE_POR_SENAL` de web/lib/amenazas.ts.
FUENTE_POR_SENAL = {
    "clima_lluvia": "open-meteo",
    "clima_rafaga": "open-meteo",
    "clima_nieve": "open-meteo",
    "clima_visibilidad": "smn-tiepre",
    "viento_observado": "smn-tiepre",
    "lluvia_observada": "ina-pluviometro",
    "alerta_smn": "smn_alertas",
    "rio": "ana",
    "rio_umbral": "ina",
    "prior_crecida": "ina",
    "caudal": "glofas",
    # Apagada por defecto (ver `rio_pronostico.habilitada` en el YAML): la
    # entrada queda igual para que la tabla no le mienta a nadie el dia que se
    # active. `web/lib/amenazas.ts` tiene la misma clave.
    "rio_pronostico": "ina",
    "indice_fuego": "snmf",
    "foco_calor": "viirs-firms",
}

# ---------------------------------------------------------------------------
# COBERTURA DEGRADADA: "no pasa nada" vs. "no estamos mirando"
# ---------------------------------------------------------------------------
# `cobertura_fuentes.atraso_ciclos` (migracion 039) existia y nadie lo leia del
# lado del calculo. Un tramo cuya unica fuente vial lleva diez ciclos sin correr
# se calculaba igual que uno al dia.
#
# ⚠️ ESTO DECLARA, NO DECIDE. Una amenaza marcada tiene EXACTAMENTE el mismo
# `estado` y la misma `probabilidad` que tendria sin la marca. Es el patron de
# abstencion declarada que ya usan `aplicado = False`, `sin_umbral`,
# `sin_fenomeno` y `eventos_sin_ubicacion`: el hueco se cuenta, no se tapa.

#: Señal del motor -> claves de `sources` que la alimentan.
#:
#: ⚠️ NO ES `FUENTE_POR_SENAL` Y NO SE PUEDE REUSAR AQUELLA. Esa tabla tiene
#: nombres de PROVEEDOR para la pantalla ("open-meteo", "viirs-firms",
#: "glofas", "smn-tiepre"), que son ademas los valores de `weather_samples.fuente`
#: y de los bloques del YAML. `sources.clave` —lo unico con lo que se puede
#: mirar `ingestion_runs` y por lo tanto el atraso— es OTRO vocabulario:
#: "open-meteo" es la fuente `clima`, "viirs-firms" es `focos_viirs`, "glofas"
#: es `inundacion` (Open-Meteo Flood) y "snmf" como indice de peligro es la
#: fuente `fwi` (la clave `snmf` es la de los incendios REPORTADOS, que entran
#: por `evento_*` y no por `indice_fuego`). Cruzarlas daria atraso NULL en
#: silencio: la marca nunca se prenderia y nadie se enteraria.
#:
#: Es una TUPLA por señal porque una lectura puede tener mas de un ojo: los
#: niveles del INA llegan por la API a5 (`ina`, la que trae el umbral oficial) y
#: por la capa WFS (`ina_wfs`, la que trae la densidad). Alcanza con que UNA
#: este atrasada para que la lectura este degradada — no se puede saber cual de
#: las dos aporto la fila concreta, y suponer que fue la sana seria la lectura
#: optimista.
#:
#: `cierre_confirmado`, `alerta_smn` y la familia `evento_<tipo>` NO estan aca a
#: proposito: sus fuentes viajan en `detalle["fuentes"]` (claves de `sources`
#: reales, las que dedup consolido) y esa lista es mas precisa que cualquier
#: mapeo estatico. `tasa_base` tampoco: es historia acumulada de `events`, no
#: tiene una fuente viva que pueda atrasarse.
CLAVE_FUENTE_POR_SENAL: dict[str, tuple[str, ...]] = {
    "clima_lluvia": ("clima",),
    "clima_rafaga": ("clima",),
    "clima_ensemble": ("clima_ensemble",),
    "viento_transversal": ("clima",),
    "clima_nieve": ("clima",),
    "clima_visibilidad": ("tiepre",),
    "viento_observado": ("tiepre",),
    "lluvia_observada": ("ina_pluviometros",),
    "rio": ("ana",),
    "rio_umbral": ("ina", "ina_wfs"),
    "prior_crecida": ("ina", "ina_wfs"),
    "caudal": ("inundacion",),
    "rio_pronostico": ("ina_pronostico",),
    "indice_fuego": ("fwi",),
    "foco_calor": ("focos_viirs",),
}


def _cobertura_cfg(cfg: dict) -> dict:
    return cfg.get("cobertura") or {}


def fuentes_de_aporte(ap: Aporte) -> set[str]:
    """Claves de `sources` que alimentan este aporte.

    Dos caminos y ninguno alcanza solo: el mapeo estatico para las señales
    fijas, y `detalle["fuentes"]` para todo lo que nace de un evento (que ya
    trae las claves reales que la dedup consolido, incluidas las que ninguna
    tabla del codigo podria enumerar de antemano).
    """
    fuentes = set(CLAVE_FUENTE_POR_SENAL.get(ap.senal, ()))
    fuentes |= {str(f) for f in (ap.detalle or {}).get("fuentes") or []}
    if ap.senal == "pna_umbral" and not fuentes:
        fuentes.add("pna")
    return fuentes


def fuentes_degradadas(
    atrasos: dict[str, dict], claves: set[str], cfg: dict
) -> dict[str, dict]:
    """De `claves`, las que estan ciegas segun `cobertura.atraso_maximo_ciclos`.

    **Se decide sobre `atraso_ciclos_ok`, no sobre `atraso_ciclos`** (migracion
    078). La diferencia no es un detalle: hasta esa migracion se miraba cuando
    habia corrido el PROCESO, y una corrida que termina en error refrescaba ese
    numero igual que una que trae datos. Dos fuentes vivian de ese agujero —
    `tomtom` con 12 errores `401` seguidos y `clima` (Open-Meteo, que sostiene
    toda la rama meteorologica) cayendo desde hacia 35 h— y las dos se veian
    sanas: `atraso_ciclos` 2,02 y 0,88 contra un tope de 3, mientras
    `atraso_ciclos_ok` daba 9,45 y 4,39.

    Cuatro casos, y el segundo es nuevo:

    * atraso de DATOS > tope ⇒ degradada. Estricto: el tope es "hasta aca es
      normal".
    * corrio y NUNCA trajo datos ⇒ degradada con motivo `nunca_ok`. Se separa de
      `sin_corridas` porque para el que la tiene que arreglar son dos problemas
      distintos: uno es un scheduler o un registro que falta, el otro es una
      credencial o un formato que cambio.
    * nunca corrio (`ultima_corrida IS NULL`) ⇒ degradada si
      `sin_corridas_es_degradada`. Es el caso `dvba`: activa, nombrada en las
      reglas, cero corridas. Tratarla como sana seria la lectura al reves.
    * `frecuencia_minutos = 0` o fuente inexistente ⇒ NO degradada. Una fuente
      sin frecuencia declarada no tiene ciclo del que atrasarse (`reanalisis`
      es un backfill, no un latido), y una clave que no esta en `sources` es un
      problema de otra naturaleza: lo reporta `validar_reglas`.
    """
    tope = float(_cobertura_cfg(cfg).get("atraso_maximo_ciclos", 3))
    sin_corridas = bool(_cobertura_cfg(cfg).get("sin_corridas_es_degradada", True))
    ciegas: dict[str, dict] = {}
    for clave in claves:
        info = atrasos.get(clave)
        if info is None or not info.get("frecuencia_minutos"):
            continue
        # La edad del último éxito no describe lo que faltó en el lote
        # más reciente. Sólo usar entregas cerradas y nunca los dry-run.
        if info.get("entrega_parcial") or info.get("serie_incompleta"):
            motivo = ("interrumpida" if info.get("interrumpida")
                      else "serie_incompleta" if info.get("serie_incompleta")
                      else "entrega_parcial")
            ciegas[clave] = dict(info) | {"motivo": motivo}
            continue
        ciclos = info.get("atraso_ciclos_ok")
        if ciclos is None:
            # No hay atraso de datos que medir: o nunca corrio, o corrio y nunca
            # salio bien. Las dos son ceguera, pero se nombran distinto.
            if info.get("ultima_corrida") is not None:
                ciegas[clave] = dict(info) | {"motivo": "nunca_ok"}
            elif sin_corridas:
                ciegas[clave] = dict(info) | {"motivo": "sin_corridas"}
            continue
        if float(ciclos) > tope:
            ciegas[clave] = dict(info) | {"motivo": "atrasada"}
    return ciegas


def cobertura_de_aportes(
    aportes: list[Aporte],
    lecturas: list[Aporte],
    atrasos: dict[str, dict],
    cfg: dict,
) -> dict:
    """Que fuentes de esta amenaza estan ciegas, con que señales y fenomenos.

    Las LECTURAS VERDES entran igual que los aportes: una estacion que midio y
    no vio nada es justamente el caso donde importa saber si esa estacion sigue
    publicando. Una lectura verde de una fuente caida no es "no pasa nada".
    """
    por_clave: dict[str, dict] = {}
    for ap in list(aportes) + list(lecturas):
        for clave in fuentes_de_aporte(ap):
            item = por_clave.setdefault(clave, {"senales": set(), "fenomenos": set()})
            item["senales"].add(ap.senal)
            if ap.fenomeno:
                item["fenomenos"].add(ap.fenomeno)

    ciegas = fuentes_degradadas(atrasos, set(por_clave), cfg)
    detalle = [
        {
            "clave": clave,
            "motivo": info.get("motivo"),
            # El atraso que DECIDIO la marca (migracion 078): datos, no proceso.
            "atraso_ciclos_ok": (
                float(info["atraso_ciclos_ok"])
                if info.get("atraso_ciclos_ok") is not None else None
            ),
            "ultima_corrida_ok": info.get("ultima_corrida_ok"),
            # Y el de proceso al lado, porque es lo que separa "no corre" de
            # "corre y falla", que se arreglan en lugares distintos.
            "atraso_ciclos": (
                float(info["atraso_ciclos"]) if info.get("atraso_ciclos") is not None else None
            ),
            "frecuencia_minutos": info.get("frecuencia_minutos"),
            "ultima_corrida": info.get("ultima_corrida"),
            "corridas_fallidas": info.get("corridas_fallidas"),
            "senales": sorted(por_clave[clave]["senales"]),
            "fenomenos": sorted(por_clave[clave]["fenomenos"]),
        }
        for clave, info in sorted(ciegas.items())
    ]
    return {
        "degradada": bool(detalle),
        "tope_ciclos": float(_cobertura_cfg(cfg).get("atraso_maximo_ciclos", 3)),
        # Todas las fuentes que alimentan la amenaza, atrasadas o no: sin el
        # denominador, "1 fuente ciega" no dice si el tramo quedo a ciegas o si
        # le falta uno de cinco ojos.
        "fuentes_evaluadas": sorted(por_clave),
        "fuentes": detalle,
    }


def anotar_cobertura(
    amenaza: Amenaza, atrasos: dict[str, dict], cfg: dict, clima: dict | None = None,
) -> Amenaza:
    """Le cuelga a la amenaza YA CONSTRUIDA si se calculo con algun ojo cerrado.

    Se aplica aca y no adentro de `evaluar_tramo` por la misma razon que
    `anotar_riesgo`: es una anotacion SOBRE el resultado, no un insumo del
    calculo. Que este fuera del camino de la probabilidad no es prolijidad, es
    la garantia: `estado` y `probabilidad` ya estan decididos cuando esta
    funcion corre y esta funcion no los toca.
    """
    cobertura = cobertura_de_aportes(amenaza.aportes, amenaza.lecturas, atrasos, cfg)
    alcance = (clima or {}).get("cobertura_clima")
    if alcance and "clima" in cobertura["fuentes_evaluadas"]:
        cobertura["clima"] = alcance
        cobertura["degradada"] |= alcance["incompleta"]
    amenaza.cobertura_degradada = cobertura["degradada"]
    # El detalle vive en `procedencia` (migracion 061), que ya es el lugar donde
    # la amenaza dice de que esta hecha. Una tabla nueva para entre cero y tres
    # claves de texto por fila no se paga.
    amenaza.procedencia = dict(amenaza.procedencia or {}) | {"cobertura": cobertura}
    return amenaza


def _leer_atraso_fuentes(cur) -> dict[str, dict]:
    """`{clave: {atraso_ciclos_ok, frecuencia_minutos, ultima_corrida_ok, ...}}`.

    Sale de `cobertura_fuentes` (migracion 039) y no de una consulta propia a
    proposito: el numero que el motor usa para marcar tiene que ser EL MISMO que
    muestran `cli.py cobertura` y `/cobertura`. Dos definiciones del atraso
    divergirian el dia que alguien cambie el criterio de `dry_run` en una sola.

    Se traen las DOS familias de columnas, y no es redundancia: `ultima_corrida` /
    `atraso_ciclos` dicen que el PROCESO corrio, `ultima_corrida_ok` /
    `atraso_ciclos_ok` que entro un DATO (migracion 078). El motor decide sobre
    las segundas; las primeras viajan igual porque son las que permiten explicar
    la marca en la pantalla ("corrio hace 20 min y falla desde hace 35 h" es un
    diagnostico distinto de "no corre desde hace 35 h").
    """
    cur.execute(
        """
        SELECT clave, activa, frecuencia_minutos,
               ultima_corrida, atraso_min, atraso_ciclos,
               ultima_corrida_ok, atraso_ciclos_ok,
               corridas, corridas_ok, corridas_fallidas,
               coalesce(ult.parcial, false) AS entrega_parcial,
               coalesce(ult.serie, false) AS serie_incompleta,
               coalesce(ult.interrumpida, false) AS interrumpida
          FROM cobertura_fuentes c
          LEFT JOIN LATERAL (
              SELECT r.estado = 'parcial' AS parcial,
                     r.estado = 'parcial' AND r.detalle_cobertura @> '{"serie":true}' AS serie,
                     r.detalle_cobertura @> '{"interrumpida":true}' AS interrumpida
                FROM ingestion_runs r
               WHERE r.source_id = c.source_id AND NOT r.dry_run AND r.terminada_en IS NOT NULL
               ORDER BY r.iniciada_en DESC, r.id DESC LIMIT 1
          ) ult ON true
        """
    )
    return {f["clave"]: dict(f) for f in cur.fetchall()}


#: La consulta de la tabla fenomeno x rol VIVA (v4). La comparte `cli.py
#: cobertura` (via `tabla_fenomeno_rol_vigente`) y `/cobertura`
#: (web/lib/consultas.ts): los dos numeros tienen que coincidir siempre.
#: La misma vista descarta retiros y ventanas que perdieron vigencia.
SQL_FENOMENO_ROL_VIGENTE = """
    WITH vig AS (
        SELECT amenaza_id AS id, evaluado_en AS calculado_en
          FROM estado_actual_tramo
         WHERE vigencia = 'vigente'
           AND evaluado_en >= now() - make_interval(hours => %(horas)s)
    )
    SELECT ae.fenomeno,
           coalesce(ae.rol, 'sin_rol')                 AS rol,
           count(*)                                    AS filas,
           count(*) FILTER (WHERE ae.aporte > 0)       AS aportan,
           count(DISTINCT vig.id)                      AS amenazas,
           array_agg(DISTINCT ae.senal)                AS senales,
           coalesce(array_agg(DISTINCT f.fuente) FILTER (WHERE f.fuente IS NOT NULL),
                    '{}')                              AS fuentes_evento,
           max(vig.calculado_en)                       AS ultima
      FROM vig
      JOIN amenaza_evidencia ae ON ae.amenaza_id = vig.id
      LEFT JOIN LATERAL jsonb_array_elements_text(
            CASE WHEN jsonb_typeof(ae.detalle -> 'fuentes') = 'array'
                 THEN ae.detalle -> 'fuentes' ELSE '[]'::jsonb END) AS f(fuente) ON true
     WHERE ae.fenomeno IS NOT NULL
     GROUP BY 1, 2
     ORDER BY 1, 2
"""


def tabla_fenomeno_rol_vigente(cur, horas: int = 24) -> dict:
    """{fenomeno: {rol: {filas, aportan, amenazas, senales, fuentes}}} desde la base.

    Es la tabla del diagnostico de la v4 leida de `amenaza_evidencia` (no del
    resumen en memoria): la misma que muestra `/cobertura`. Las celdas
    ausentes son las que estan en rojo en la pantalla: fenomeno sin ese ojo.
    """
    cur.execute(SQL_FENOMENO_ROL_VIGENTE, {"horas": int(horas)})
    tabla: dict[str, dict[str, dict]] = {}
    for f in cur.fetchall():
        senales = sorted(f["senales"] or [])
        fuentes = set(f["fuentes_evento"] or [])
        for s_ in senales:
            if s_ in FUENTE_POR_SENAL:
                fuentes.add(FUENTE_POR_SENAL[s_])
        tabla.setdefault(f["fenomeno"], {})[f["rol"]] = {
            "filas": int(f["filas"]),
            "aportan": int(f["aportan"]),
            "amenazas": int(f["amenazas"]),
            "senales": senales,
            "fuentes": sorted(fuentes),
            "ultima": f["ultima"],
        }
    return tabla


def calcular_amenazas(
    con,
    ventanas: list[int] | None = None,
    dry_run: bool = False,
    cfg: dict | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Calcula (y persiste, salvo `dry_run`) las amenazas de cada ventana."""
    cfg = cfg if cfg is not None else reglas_por_defecto()
    ventanas = [int(v) for v in (ventanas or cfg.get("ventanas_horas") or [6, 12, 24])]
    ahora = ahora or datetime.now(timezone.utc)
    iniciada_en = datetime.now(timezone.utc)
    minimo = _ORDEN_ESTADO.get(str(cfg.get("persistir_estado_minimo", "INFO")).upper(), 0)

    resumen: dict = {
        "calculado_en": ahora,
        "ventanas": {},
        "version_reglas": str(cfg.get("version", "0")),
        "hash_reglas": hash_reglas_contenido(cfg),
        # Version del vocabulario de procedencia. Va al lado de `version_reglas`
        # porque son dos cosas que cambian por separado: se puede recalibrar un
        # peso sin tocar el vocabulario, y al reves.
        "version_procedencia": str(
            (cfg.get("procedencia") or {}).get("version_vocabulario") or "0"
        ),
        "dry_run": dry_run,
    }

    with con.cursor() as cur:
        # Antes de calcular nada: avisar si las reglas nombran fuentes que no
        # existen, están desactivadas o nunca corrieron (ver `validar_reglas`).
        resumen["avisos_reglas"] = validar_reglas(cur, cfg)
        # Y si alguna señal que este motor puede emitir no declara de que esta
        # hecha. Eje aparte del de las fuentes a proposito: `validar_reglas`
        # contesta "¿existe quien publique esto?" y esto contesta "¿sabemos con
        # que criterio lo convertimos en un numero?". Se avisa, no se corrige:
        # el dato igual sale, marcado `no_declarada`, y contamina la composicion
        # de toda amenaza que lo use para que no pueda pasar en silencio.
        resumen["avisos_procedencia"] = validar_procedencias(cfg)
        for aviso in resumen["avisos_procedencia"]:
            log.warning("reglas_probabilidad.yaml — %s", aviso)

        eventos = _leer_eventos_activos(cur, ahora)
        indice, metricas = matchear_eventos_tramos(cur, cfg)
        indice = {t: pares for t, pares in indice.items() if any(e in eventos for e, _ in pares)}
        resumen["matching"] = metricas
        # Que un evento vivo no llegue a ningun tramo es un dato del
        # observatorio, no un detalle de implementacion: se avisa en cada
        # corrida en vez de esperar a que alguien reste dos numeros a mano.
        if metricas["eventos_sin_ubicacion"]:
            log.warning(
                "%s de %s eventos que alimentan el motor estan sin ubicacion utilizable "
                "(sin geom y sin km_desde): no entran a ningun tramo. ids=%s",
                metricas["eventos_sin_ubicacion"],
                metricas["eventos_activos"],
                [f["id"] for f in metricas["detalle_sin_ubicacion"]],
            )
        # El otro hueco, y va POR CAUSA porque cada causa se arregla en otro
        # lado: si esto se resumiera en un solo numero volveria a ser un dato
        # que nadie puede accionar.
        #
        # La ABSTENCION sale aparte y en INFO, no acá. Un WARNING que dice "no
        # caen en ningun tramo" es un pedido de arreglo, y los cruces por agua no
        # hay que arreglarlos: decidimos no llegar (migracion 077). Sumarlos al
        # WARNING haria que el numero suba cuando alguien CLASIFICA un paso, o
        # sea que hacer bien las cosas empeore el semaforo.
        por_causa = metricas["sin_tramo_por_causa"]
        fallas = {c: n for c, n in por_causa.items() if n and c != CAUSA_SIN_CONTINUIDAD_VIAL}
        if fallas:
            ids_falla = [
                f["id"]
                for f in metricas["detalle_con_ubicacion_sin_tramo"]
                if f["causa"] != CAUSA_SIN_CONTINUIDAD_VIAL
            ]
            log.warning(
                "%s de %s eventos que alimentan el motor TIENEN ubicacion y no caen "
                "en ningun tramo: %s. ids=%s",
                sum(fallas.values()),
                metricas["eventos_activos"],
                ", ".join(f"{causa}={n}" for causa, n in fallas.items()),
                ids_falla,
            )
        if por_causa.get(CAUSA_SIN_CONTINUIDAD_VIAL):
            log.info(
                "%s eventos de paso fronterizo sin continuidad vial: cruce por agua, "
                "no hay ruta a la que llegar. Es abstencion declarada, no un hueco. "
                "Del otro lado de la misma decision, %s eventos entraron por el radio "
                "de frontera.",
                por_causa[CAUSA_SIN_CONTINUIDAD_VIAL],
                metricas["eventos_recuperados_por_frontera"],
            )
        # La lectura también sirve para agua y cortes parciales. Esos pares
        # no entran en el conteo de cierres totales y de frontera.
        partes_cierre = leer_partes_cierre(cur, cfg, ahora)
        cc = cfg.get("cierre_confirmado", {})
        tipos_cierre = set(cc.get("tipos_cierre_vial", [])) | set(cc.get("tipos_cierre_frontera", []))
        cierres = {par for par, partes in partes_cierre.items() if partes[0]["tipo"] in tipos_cierre}
        resumen["cierres_localizados"] = {
            "eventos_con_afirmacion_ubicable": len({eid for eid, _ in cierres}),
            "pares_localizados": len(cierres),
        }
        puentes = _leer_tramos_con_puente(cur, cfg)
        dias_por_tramo: dict[int, float] = {}
        base_por_tramo, dias_historia = _leer_tasa_base(cur, cfg, ahora, dias_por_tramo)
        resumen["dias_historia"] = round(dias_historia, 2)
        subidas_por_ruta = _leer_subidas_rio(cur, cfg, ahora)
        resumen["estaciones_con_subida"] = len(subidas_por_ruta)
        # Las estaciones SIN umbral oficial, por geometria. En sombra.
        subidas_por_tramo = _leer_subidas_rio_por_tramo(cur, cfg, ahora)
        resumen["tramos_con_subida_relativa"] = len(subidas_por_tramo)
        # Las dos señales del umbral oficial del INA. El prior por estacion se
        # lee UNA vez y se le pasa a las dos lecturas: es un agregado sobre
        # 711.583 filas historicas y calcularlo dos veces no cambia el resultado
        # pero si el tiempo de corrida.
        prior_estaciones = _leer_prior_crecida_estaciones(cur, cfg)
        niveles_umbral = _leer_niveles_sobre_umbral(cur, cfg, prior_estaciones, ahora)
        # Prefectura: otro organismo, mismo rol. No comparte el prior del INA.
        niveles_pna = _leer_niveles_pna_sobre_umbral(cur, cfg, ahora)
        prior_por_tramo = _leer_prior_crecida(cur, cfg, prior_estaciones)
        resumen["estaciones_con_umbral"] = len(prior_estaciones)
        resumen["estaciones_umbral_sospechoso"] = sum(
            1 for p in prior_estaciones.values() if p["umbral_sospechoso"]
        )
        resumen["tramos_sobre_nivel_alerta"] = len(niveles_umbral)
        resumen["tramos_sobre_alerta_pna"] = len(niveles_pna)
        resumen["tramos_sobre_alerta_solo_pna"] = len(
            set(niveles_pna) - set(niveles_umbral)
        )
        resumen["tramos_con_prior_crecida"] = len(prior_por_tramo)
        zonas = _leer_zonas_por_tramo(cur)
        # La visibilidad es una OBSERVACION: no depende de la ventana, se lee una
        # sola vez. Quien decide si aplica a cada ventana es `aporte_visibilidad`.
        visibilidad = _leer_visibilidad_por_tramo(cur, cfg, ahora)
        resumen["tramos_con_visibilidad_baja"] = len(visibilidad)
        # v4: el segundo ojo. Viento sostenido de las estaciones del SMN y
        # lluvia de pluviometro (esta ultima vacia hasta que la capa del INA se
        # cargue). Observaciones: no dependen de la ventana, se leen una vez.
        viento_obs = _leer_viento_por_tramo(cur, cfg, ahora)
        lluvia_obs = _leer_lluvia_observada_por_tramo(cur, cfg, ahora)
        resumen["tramos_con_viento_observado"] = len(viento_obs)
        resumen["tramos_con_lluvia_observada"] = len(lluvia_obs)
        # v4: los datos de los MODULADORES. Tampoco dependen de la ventana.
        antecedentes = _leer_antecedente_por_tramo(cur, cfg)
        humos = _leer_humo_por_tramo(cur, cfg, ahora)
        resumen["tramos_con_antecedente"] = len(antecedentes)
        resumen["tramos_con_humo_observado"] = len(humos)
        # Focos de calor: tambien es una OBSERVACION y tampoco depende de la
        # ventana (un pixel caliente no se pronostica). Se lee una sola vez.
        focos, metricas_focos = _leer_focos_por_tramo(cur, cfg, ahora)
        resumen["fuego"] = dict(metricas_focos) | {"tramos_con_foco": len(focos)}
        # EXPOSICION: atributo permanente del tramo, no señal. No depende de la
        # ventana ni entra en el calculo de la probabilidad.
        exposiciones, metricas_exp = _leer_exposicion_por_tramo(cur)
        resumen["exposicion"] = metricas_exp
        # COBERTURA: hace cuantos ciclos que cada fuente no corre. No depende de
        # la ventana ni del tramo, se lee una sola vez. No entra en ningun
        # calculo: se le cuelga a la amenaza YA CONSTRUIDA, igual que el riesgo.
        atrasos = _leer_atraso_fuentes(cur)
        ciegas_ahora = fuentes_degradadas(atrasos, set(atrasos), cfg)
        resumen["cobertura"] = {
            "tope_ciclos": float(_cobertura_cfg(cfg).get("atraso_maximo_ciclos", 3)),
            "fuentes_evaluadas": len(atrasos),
            "fuentes_degradadas": sorted(ciegas_ahora),
            "detalle": {
                clave: {
                    "motivo": info.get("motivo"),
                    # El que decidio la marca, y el de proceso al lado: ver
                    # `cobertura_de_aportes` y la migracion 078.
                    "atraso_ciclos_ok": (
                        float(info["atraso_ciclos_ok"])
                        if info.get("atraso_ciclos_ok") is not None
                        else None
                    ),
                    "ultima_corrida_ok": info.get("ultima_corrida_ok"),
                    "atraso_ciclos": (
                        float(info["atraso_ciclos"])
                        if info.get("atraso_ciclos") is not None
                        else None
                    ),
                    "frecuencia_minutos": info.get("frecuencia_minutos"),
                    "ultima_corrida": info.get("ultima_corrida"),
                    "corridas_fallidas": info.get("corridas_fallidas"),
                }
                for clave, info in sorted(ciegas_ahora.items())
            },
        }
        # Que una fuente este ciega es un dato del observatorio, no un detalle
        # de implementacion: se avisa en cada corrida (mismo criterio que
        # `eventos_sin_ubicacion`), aunque ninguna amenaza termine marcada.
        for clave, info in sorted(ciegas_ahora.items()):
            # El log dice "sin traer DATOS" y no "sin correr", y muestra los dos
            # atrasos: desde la migracion 078 la marca la decide el de datos, y
            # una fuente que corre cada 20 min y falla desde hace 35 h se veia
            # sana con el viejo. Sin los dos numeros al lado, el que lee el log no
            # puede distinguir "el scheduler no la llama" de "la llama y revienta".
            log.warning(
                "cobertura degradada: fuente '%s', %s (frecuencia %s min). "
                "Último dato: %s. Última corrida: %s. Fallidas: %s",
                clave,
                info.get("motivo") or "sin diagnóstico",
                info.get("frecuencia_minutos") or "sin informar",
                info.get("ultima_corrida_ok") or "sin registro",
                info.get("ultima_corrida") or "sin registro",
                info.get("corridas_fallidas") or 0,
            )

        for ventana in ventanas:
            hasta = ahora + timedelta(hours=ventana)
            clima = _leer_clima_por_tramo(cur, cfg, ahora, hasta)
            crecidas = _leer_crecidas_pronosticadas(cur, cfg, ahora, hasta)
            # rio_pronostico SI depende de la ventana (el pronostico del INA
            # se mira dentro de [ahora, ahora+ventana], igual que crecidas de
            # GloFAS). Apagada por defecto: devuelve {} sin tocar la base mas
            # que un `to_regclass`. Ver `_leer_pronostico_nivel_por_tramo`.
            pronosticos_nivel = _leer_pronostico_nivel_por_tramo(cur, cfg, ahora, hasta)
            # El indice de peligro SI depende de la ventana: publica hoy + 3
            # dias y la ventana decide cuales de esos dias entran.
            indices_fuego = _leer_indice_fuego_por_tramo(cur, cfg, ahora, hasta)
            # El ensemble depende de la ventana igual que los anteriores, pero
            # por otro motivo: el SMN declara umbrales de 12 h y de 24 h y NO se
            # interpolan entre ventanas, asi que la de 6 h se queda sin umbral y
            # la senal no aporta. Ver `VENTANA_ENSEMBLE_POR_AMENAZA`.
            ensembles = _leer_ensemble_por_tramo(cur, cfg, ventana, zonas, ahora)

            # Tramos con clima pero SIN region: no se les puede aplicar ningun
            # umbral y la señal no se emite. No es lo mismo que "no hay riesgo",
            # asi que se cuenta y se reporta en vez de desaparecer.
            sin_umbral = sum(
                1 for t in clima if not (zonas.get(t) or {}).get("region")
            )

            candidatos = (
                set(indice) | set(clima) | set(base_por_tramo) | set(crecidas)
                | set(niveles_umbral) | set(prior_por_tramo) | set(pronosticos_nivel)
                | set(subidas_por_tramo)
                | set(indices_fuego) | set(focos)
                # v4: una observacion de viento fuerte o de lluvia intensa
                # tiene que poder crear la amenaza aunque el modelo no la haya
                # pronosticado. Los MODULADORES no entran aca a proposito: sin
                # señal no hay amenaza que modular.
                | set(viento_obs) | set(lluvia_obs) | set(visibilidad) | set(niveles_pna)
                # El ensemble NO entra a `candidatos`: esta en sombra, no decide,
                # y crear una amenaza que no existiria sin el seria decidir por
                # la puerta de atras. Solo se le cuelga a los tramos que ya
                # tienen amenaza por otra senal, que son los que despues se van a
                # poder comparar.
            )
            rutas = _leer_rutas_de_tramos(cur, sorted(candidatos))
            if subidas_por_ruta:
                cur.execute(
                    "SELECT id, ruta FROM red_vial WHERE ruta = ANY(%s)",
                    (list(subidas_por_ruta),),
                )
                for fila in cur.fetchall():
                    candidatos.add(fila["id"])
                    rutas[fila["id"]] = fila["ruta"]

            amenazas: list[Amenaza] = []
            abstenciones: dict[str, int] = {m: 0 for m in ABSTENCIONES_CIERRE}
            for tramo_id in sorted(candidatos):
                del_tramo = []
                for event_id, metodo in indice.get(tramo_id, []):
                    evento = eventos.get(event_id)
                    if evento is None:
                        continue
                    partes = partes_cierre.get((event_id, tramo_id), [])
                    parte = respaldo_en_ventana(partes, evento, ahora, hasta)
                    del_tramo.append(evento | {"metodo_match": metodo, "parte_cierre": parte})
                amenaza = evaluar_tramo(
                    tramo_id=tramo_id,
                    eventos=del_tramo,
                    clima=clima.get(tramo_id),
                    subida_rio=subidas_por_ruta.get(rutas.get(tramo_id)),
                    tasa_base=(base_por_tramo.get(tramo_id, 0), dias_por_tramo.get(tramo_id, 0)),
                    tiene_puente=tramo_id in puentes,
                    ventana_horas=ventana,
                    desde=ahora,
                    cfg=cfg,
                    ahora=ahora,
                    ruta_tramo=rutas.get(tramo_id),
                    crecida_caudal=crecidas.get(tramo_id),
                    zona=zonas.get(tramo_id),
                    visibilidad=visibilidad.get(tramo_id),
                    nivel_umbral=niveles_umbral.get(tramo_id),
                    subida_rio_tramo=subidas_por_tramo.get(tramo_id),
                    nivel_pna=niveles_pna.get(tramo_id),
                    prior_crecida=prior_por_tramo.get(tramo_id),
                    pronostico_nivel=pronosticos_nivel.get(tramo_id),
                    indice_fuego=indices_fuego.get(tramo_id),
                    ensemble=ensembles.get(tramo_id),
                    foco_calor=focos.get(tramo_id),
                    # `.get(...)` sin default: un tramo sin TMDA recibe None y
                    # queda sin riesgo. Cero seria afirmar que no pasa nadie.
                    exposicion=(exposiciones.get(tramo_id) or {}).get("exposicion"),
                    viento_obs=viento_obs.get(tramo_id),
                    lluvia_obs=lluvia_obs.get(tramo_id),
                    antecedente=antecedentes.get(tramo_id),
                    humo=humos.get(tramo_id),
                )
                if amenaza is None:
                    continue
                # Se cuentan ANTES del filtro por `persistir_estado_minimo`: una
                # abstencion que ademas baja la amenaza por debajo del piso es
                # justamente el caso mas fuerte, y contarla solo si sobrevive
                # haria que el numero desaparezca cuando mas dice.
                for ab in (amenaza.procedencia or {}).get("cierres_no_forzados") or []:
                    abstenciones[ab["motivo"]] = abstenciones.get(ab["motivo"], 0) + 1
                if _ORDEN_ESTADO[amenaza.estado] >= minimo:
                    # DESPUES de que el estado esta decidido, y a proposito: la
                    # cobertura declara, no decide. Si esta llamada moviera
                    # `estado` o `probabilidad`, el punto entero se perderia.
                    anotar_cobertura(amenaza, atrasos, cfg, clima.get(tramo_id))
                    amenazas.append(amenaza)

            if sum(abstenciones.values()):
                # INFO y no WARNING, por la misma razon que `sin_continuidad_vial`:
                # es una abstencion declarada, no un hueco que haya que arreglar.
                log.info(
                    "ventana %s h: %s pares evento x tramo afirmaban un cierre y no "
                    "forzaron CRITICAL (%s); el evento igual entro al calculo normal "
                    "con el peso de su tipo",
                    ventana,
                    sum(abstenciones.values()),
                    ", ".join(f"{m}={n}" for m, n in sorted(abstenciones.items()) if n),
                )

            # A-4: los tramos que se CAYERON del calculo. Un tramo cuya ultima
            # fila no es INFO y que esta corrida no evaluo no escribe nada, y su
            # CRITICAL queda vigente para siempre (`amenaza_de_cierre` tiene la
            # medicion). Se escribe una fila de cierre por cada uno.
            #
            # Se compara contra `amenazas` —la lista ya filtrada por
            # `persistir_estado_minimo`— y no contra `candidatos`: un tramo que
            # se evaluo y quedo por debajo del piso tampoco va a escribir nada,
            # asi que tambien hay que cerrarlo. Los que SI se persisten ya se
            # corrigen solos por `cambio_significativo` (les cambia el estado).
            evaluados = {a.tramo_id for a in amenazas}
            cierres = [
                amenaza_de_cierre(tramo_id, ventana, ahora, previa)
                for tramo_id, previa in sorted(_ultimas_no_info(cur, ventana).items())
                if tramo_id not in evaluados
            ]
            if cierres:
                # WARNING y no INFO: cada una de estas filas es una amenaza que
                # el tablero venia mostrando como vigente sin que nada la
                # sostuviera. No es una abstencion declarada, es un error que se
                # esta corrigiendo, y si el numero no baja hay que mirar por que.
                log.warning(
                    "ventana %s h: %s tramos con amenaza vigente no-INFO salieron del "
                    "calculo y se cierran (probabilidad 0, sin señales). Peor caso: %s",
                    ventana,
                    len(cierres),
                    max(
                        (
                            (c.procedencia["cierre"]["estado_anterior"], c.tramo_id)
                            for c in cierres
                        ),
                        key=lambda p: _ORDEN_ESTADO.get(p[0], 0),
                        default=None,
                    ),
                )

            distribucion = {estado: 0 for estado in ESTADOS}
            for a in amenazas:
                distribucion[a.estado] += 1
            datos = {
                "amenazas": len(amenazas),
                "tramos_evaluados": len(candidatos),
                "distribucion": distribucion,
                "forzadas_por_cierre": sum(1 for a in amenazas if a.forzada_por_cierre),
                # HASTA DONDE LLEGA EL MODELO POR SU CUENTA.
                #
                # Medido el 2026-08-23 sobre 1.089.530 amenazas no forzadas con
                # reglas v4: solo 1.687 (0,15 %) alcanzan WARNING y NUEVE en
                # total alcanzan CRITICAL. El 97,5 % de lo que supera 0,40 vive
                # entre 0,40 y 0,70.
                #
                # O sea que de los tres niveles del tablero el modelo alcanza
                # practicamente el primero, y CRITICAL en la practica significa
                # "una autoridad ya cerro la ruta" --- no "el modelo cree que se
                # va a cortar". El 47 % de las alertas emitidas es ese relay.
                #
                # No se cambian los umbrales: bajarlos para que las tres bandas
                # se usen seria calibrar contra la estetica del tablero, sin
                # ninguna evidencia de que 0,60 signifique "probable". Lo que se
                # hace es PUBLICARLO en cada corrida, para que quien lea el
                # tablero sepa que banda esta mirando y quede en el historico.
                "modelo_solo": _techo_del_modelo(amenazas, cfg),
                # La otra mitad de la misma decision, y va al lado por eso
                # (mismo criterio que `sin_continuidad_vial` vs
                # `eventos_recuperados_por_frontera`): cuantos pares
                # evento x tramo afirmaban un cierre y una guarda no dejo
                # forzar, POR MOTIVO. Publicar solo `forzadas_por_cierre`
                # dejaria leer las guardas como una mejora sin costo, y el dia
                # que una guarda apague un cierre legitimo el numero es lo unico
                # que lo va a mostrar. Vocabulario cerrado: `ABSTENCIONES_CIERRE`.
                "cierres_no_forzados": sum(abstenciones.values()),
                "cierres_no_forzados_por_motivo": dict(abstenciones),
                # A-4: tramos que TENIAN una amenaza vigente no-INFO y salieron
                # del calculo. No son amenazas: son filas que dicen que la
                # amenaza anterior ya no esta sostenida por nada. Se cuentan
                # aparte de `amenazas` a proposito, y desagregadas por el estado
                # que se cierra, porque cerrar un CRITICAL forzado por autoridad
                # y cerrar un WATCH del modelo no son el mismo hecho.
                "cerradas_por_ausencia": len(cierres),
                "cerradas_por_ausencia_por_estado": {
                    e: sum(
                        1
                        for c in cierres
                        if c.procedencia["cierre"]["estado_anterior"] == e
                    )
                    for e in ESTADOS
                    if e != "INFO"
                },
                "maxima": max((a.probabilidad for a in amenazas), default=0.0),
                "tramos_con_crecida": len(crecidas),
                # `rio_pronostico`, apagada por defecto: 0 mientras
                # `rio_pronostico.habilitada` sea `false` en el YAML.
                "tramos_con_pronostico_nivel": len(pronosticos_nivel),
                # Cuantas amenazas tienen el fenomeno `crecida` visto desde MAS
                # DE UN ROL (el nivel medido del INA o de ANA, y el pronostico de
                # GloFAS). Es el unico camino de la v3 donde la corroboracion
                # SUBE la probabilidad en vez de bajarla, y hasta que entro el
                # umbral del INA nunca se habia ejecutado con datos reales.
                "crecidas_corroboradas": sum(
                    1
                    for a in amenazas
                    if (a.senales.get("crecida") or {}).get("corroborada")
                ),
                "tramos_clima_sin_umbral": sin_umbral,
                # FUEGO, por ROL y por separado. Es la primera vez que el
                # sistema puede contestar "cuantos tramos ve cada uno de los
                # tres ojos", y hay que poder verlo desagregado: si un rol
                # cubre 900 tramos y otro 50, la corroboracion que aparezca no
                # es una propiedad del fenomeno sino de la cobertura.
                "fuego_pronostico": sum(
                    1 for a in amenazas if any(ap.senal == "indice_fuego" for ap in a.aportes)
                ),
                "fuego_observacion": sum(
                    1 for a in amenazas if any(ap.senal == "foco_calor" for ap in a.aportes)
                ),
                "fuego_reporte": sum(
                    1
                    for a in amenazas
                    if any(ap.fenomeno == "fuego" and ap.rol == "reporte" for ap in a.aportes)
                ),
                # Amenazas donde el fuego lo sostiene MAS DE UN ROL. Es el
                # camino de la v3 que nunca se habia ejecutado con tres roles.
                "fuego_corroborado": sum(
                    1 for a in amenazas if (a.senales.get("fuego") or {}).get("corroborada")
                ),
                "fuego_tres_roles": sum(
                    1
                    for a in amenazas
                    if len((a.senales.get("fuego") or {}).get("roles") or []) >= 3
                ),
                # Amenazas cuyo pronostico de fuego sale de una estacion cuya
                # clase NO se puede auditar contra sus propios umbrales (las 12
                # patagonicas de `fun2`). No se descartan —la clase la define el
                # organismo— pero el numero tiene que ser visible: el 2026-08-16
                # tres tramos de la RN22 llegan a WATCH sostenidos por NEUQUEN
                # AERO en clase 5 con un FWI de 5,77 que en cualquier otra
                # estacion es clase 1.
                "fuego_indice_no_auditable": sum(
                    1
                    for a in amenazas
                    for ap in a.aportes
                    if ap.senal == "indice_fuego"
                    and ap.detalle.get("indice_reproducible") is False
                ),
                # Cuantas amenazas de WATCH o peor las sostiene MAS DE UNA
                # SEÑAL. Se conserva tal cual estaba para poder comparar contra
                # las corridas de la v2, pero ya NO es la metrica de "alerta
                # fiable": dos señales pueden ser el mismo fenomeno visto dos
                # veces (Calingasta), que es exactamente lo que la v3 dejo de
                # contar como evidencia acumulada.
                "multi_senal_watch_o_peor": sum(
                    1
                    for a in amenazas
                    if _ORDEN_ESTADO[a.estado] >= _ORDEN_ESTADO["WATCH"]
                    and len({ap.senal for ap in a.aportes}) > 1
                ),
                # Las dos metricas que SI dicen algo desde la v3:
                #   * mas de un FENOMENO distinto: cosas separadas apuntando al
                #     mismo tramo (nieve y ademas un corte reportado).
                #   * CORROBORADA: un mismo fenomeno visto desde mas de un rol
                #     independiente (un pronostico y una observacion). Es la
                #     diferencia entre una alerta que un transportista cree y
                #     una que ignora.
                "multi_fenomeno_watch_o_peor": sum(
                    1
                    for a in amenazas
                    if _ORDEN_ESTADO[a.estado] >= _ORDEN_ESTADO["WATCH"]
                    and len({ap.fenomeno for ap in a.aportes if ap.fenomeno}) > 1
                ),
                "corroboradas_watch_o_peor": sum(
                    1
                    for a in amenazas
                    if _ORDEN_ESTADO[a.estado] >= _ORDEN_ESTADO["WATCH"]
                    and any(g.get("corroborada") for g in a.senales.values())
                ),
                "corroboradas": sum(
                    1 for a in amenazas if any(g.get("corroborada") for g in a.senales.values())
                ),
                # v4: LA TABLA FENOMENO x ROL, la metrica que ordena que fuente
                # sigue. Filas de evidencia por (fenomeno, rol) en esta ventana,
                # contando tambien las lecturas verdes (aporte 0) por separado:
                # "el sensor esta y no vio nada" no es "no hay sensor".
                "evidencia_por_fenomeno_rol": _tabla_fenomeno_rol(amenazas),
                # Corroboradas POR FENOMENO: hasta la v4 eran casi todas de fuego.
                "corroboradas_por_fenomeno": {
                    f: sum(
                        1 for a in amenazas if (a.senales.get(f) or {}).get("corroborada")
                    )
                    for f in FENOMENOS
                },
                # Pronosticos penalizados por falta de respaldo cuya evidencia
                # incluye una lectura verde: el negativo MEDIDO, no el silencio.
                "sin_respaldo_con_lectura_negativa": sum(
                    1
                    for a in amenazas
                    if any(
                        g.get("motivo") == "pronostico_en_curso_sin_respaldo"
                        and g.get("observacion_negativa")
                        for g in a.senales.values()
                    )
                ),
                # MODULADORES que actuaron, por nombre, y cuantas veces el tope
                # los freno.
                "moduladores": _tabla_moduladores(amenazas),
                # Pronosticos en curso a los que ningun otro rol respalda: la
                # penalidad de la v3. Si este numero es alto, lo que el motor
                # esta diciendo es que casi nada de lo que pronostica se ve
                # confirmado en el terreno.
                "pronosticos_sin_respaldo": sum(
                    1
                    for a in amenazas
                    if any(
                        g.get("motivo") == "pronostico_en_curso_sin_respaldo"
                        for g in a.senales.values()
                    )
                ),
                # RIESGO. Se reportan las dos mitades por separado a proposito:
                # cuantas amenazas se pueden priorizar y cuantas NO. Si un dia
                # el segundo numero es el 80 %, el ranking por riesgo esta
                # hablando de una quinta parte de la red y hay que saberlo.
                # DE QUE ESTAN HECHAS LAS AMENAZAS DE ESTA VENTANA.
                # Este es EL numero que dice qué tan lejos estamos de poder
                # afirmar algo: no cuántas alertas hay, sino cuántas se apoyan
                # en un corte que puso un organismo y cuántas son enteramente
                # criterio nuestro sin calibrar. Va desagregado y no promediado
                # porque un promedio de composiciones no significa nada.
                "composicion": {
                    c: sum(1 for a in amenazas if a.composicion == c)
                    for c in COMPOSICIONES
                },
                # Cuántas amenazas de WATCH o peor —o sea, las que un
                # transportista efectivamente ve— no tienen ningún umbral de
                # organismo detrás.
                "solo_juicio_propio_watch_o_peor": sum(
                    1
                    for a in amenazas
                    if _ORDEN_ESTADO[a.estado] >= _ORDEN_ESTADO["WATCH"]
                    and a.composicion == "solo_juicio_propio"
                ),
                # Señales que entraron sin declarar de qué están hechas. Tiene
                # que ser 0; si no lo es, hay una señal nueva sin procedencia y
                # el número de arriba está contaminado a propósito para que se
                # vea (ver `validar_procedencias`).
                "senales_sin_procedencia": sorted(
                    {
                        s
                        for a in amenazas
                        for s in (a.procedencia or {}).get("senales_sin_declarar") or []
                    }
                ),
                # CON QUE OJOS SE MIRO ESTA VENTANA. Es el numero que dice
                # cuanto de lo que afirmamos se afirmo a ciegas. Va junto al de
                # composicion y por la misma razon: las dos preguntas son sobre
                # la CALIDAD de la afirmacion, no sobre su magnitud.
                #
                # `watch_o_peor` aparte porque es el que importa: una INFO
                # calculada con una fuente caida no cambia ninguna decision;
                # una WATCH sostenida por el silencio de una fuente que no
                # publica, si.
                "cobertura_degradada": sum(1 for a in amenazas if a.cobertura_degradada),
                "cobertura_degradada_watch_o_peor": sum(
                    1
                    for a in amenazas
                    if a.cobertura_degradada
                    and _ORDEN_ESTADO[a.estado] >= _ORDEN_ESTADO["WATCH"]
                ),
                # Que fuentes ciegas aparecen efectivamente colgadas de alguna
                # amenaza. Es un subconjunto de `resumen["cobertura"]`: una
                # fuente puede estar atrasada y no alimentar ningun tramo.
                "fuentes_degradadas_en_uso": sorted(
                    {
                        f["clave"]
                        for a in amenazas
                        for f in ((a.procedencia or {}).get("cobertura") or {}).get(
                            "fuentes"
                        )
                        or []
                    }
                ),
                "con_riesgo": sum(1 for a in amenazas if a.riesgo is not None),
                "sin_exposicion": sum(1 for a in amenazas if a.exposicion is None),
                "riesgo_maximo": max(
                    (a.riesgo for a in amenazas if a.riesgo is not None), default=0.0
                ),
                "vulnerables_sobre_la_base": sum(
                    1 for a in amenazas if (a.riesgo_detalle or {}).get("sobre_la_base")
                ),
                "escritas": 0,
            }
            resumen["ventanas"][ventana] = datos

            if not dry_run:
                # Las de cierre van por la MISMA puerta que las demas: pasan por
                # `cambio_significativo` (que las deja pasar porque el estado
                # cambia de no-INFO a INFO) y por el mismo INSERT. Sin aportes
                # ni lecturas no escriben ninguna fila de `amenaza_evidencia`,
                # que es lo correcto: no hay evidencia de una ausencia.
                datos["escritas"] = _persistir(
                    cur,
                    amenazas + cierres,
                    ahora,
                    str(cfg.get("version", "0")),
                    hash_reglas_contenido(cfg),
                    cfg,
                    ventana,
                )
                registrar_ventana(
                    cur, ventana, ahora, candidatos, evaluados, clima, datos, resumen, cfg
                )

    if not dry_run:
        _registrar_corrida(con, resumen, iniciada_en, ahora)
        con.commit()
    return resumen


def _registrar_corrida(con, resumen: dict, iniciada_en: datetime, ahora: datetime) -> None:
    """Una fila ligera en `motor_corridas`: el motor miro, haya escrito o no.

    Con el latido de INFO a 48 h, "no hay fila reciente" ya no distingue "no
    cambio" de "no corrio"; esta tabla si. `combinaciones_evaluadas` cuenta los
    pares (tramo, ventana) evaluados, incluidos los que no produjeron señal, y
    `filas_escritas` los insertados en `amenazas`.
    """
    ventanas = resumen.get("ventanas", {})
    evaluadas = sum(int(d.get("tramos_evaluados", 0)) for d in ventanas.values())
    escritas = sum(int(d.get("escritas", 0)) for d in ventanas.values())
    with con.cursor() as cur:
        cur.execute(
            """
            INSERT INTO motor_corridas (iniciada_en, terminada_en,
                                        combinaciones_evaluadas, filas_escritas,
                                        version_reglas)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (iniciada_en, datetime.now(timezone.utc), evaluadas, escritas,
             resumen.get("version_reglas")),
        )


#: Por que se escribio una fila de CIERRE (una amenaza que no salio de ninguna
#: señal, sino de que dejo de haberla). Vocabulario cerrado, mismo criterio que
#: `ABSTENCIONES_CIERRE`: viaja en `procedencia.cierre.motivo` y se cuenta.
CIERRE_SIN_SENAL = "sin_senal_en_la_corrida"
MOTIVOS_CIERRE = (CIERRE_SIN_SENAL,)


def _ultimas_no_info(cur, ventana: int) -> dict[int, dict]:
    """También las vencidas. Una pérdida de señal exige un retiro explícito."""
    cur.execute(
        """
        SELECT tramo_id, estado::text AS estado, probabilidad, calculado_en, hasta,
               forzada_por_cierre
          FROM amenaza_vigente WHERE ventana_horas = %s AND estado <> 'INFO'
        """,
        (ventana,),
    )
    return {f["tramo_id"]: f for f in cur.fetchall()}


def amenaza_de_cierre(
    tramo_id: int,
    ventana_horas: int,
    ahora: datetime,
    anterior: dict,
) -> Amenaza:
    """La fila que dice "este tramo dejo de tener señal", y por que existe.

    EL PROBLEMA (A-4, medido el 2026-08-19). `evaluar_tramo` devuelve `None`
    cuando no hay ninguna señal y `calcular_amenazas` solo agrega las amenazas
    que existen, asi que un tramo que sale del calculo **no escribe nada**. Y
    `amenazas` es un registro de cambios que se lee por la ultima fila: cuando
    el evento que forzaba `cierre_confirmado` pasa a `vencido`, el tramo
    desaparece del calculo y su ultima fila —CRITICAL, probabilidad 1,00— queda
    vigente para siempre. El heartbeat tampoco lo corrige, porque tambien exige
    que el tramo se evalue. Evidencia: 126 filas vigentes CRITICAL forzadas por
    cierre sobre 26 tramos y 13 eventos ya `vencido`; el tramo 8504 (RP214)
    llevaba 28 h en CRITICAL con el evento 106696 cerrado.

    ESTA FILA NO ES UNA AMENAZA: es la afirmacion de que ya no hay ninguna.
    `probabilidad = 0`, `estado = INFO`, `senales = {}`, `aportes = []` (asi que
    no escribe una sola fila en `amenaza_evidencia`) y `forzada_por_cierre =
    False`. `composicion` queda en NULL A PROPOSITO y no en uno de los cuatro
    valores del vocabulario: no hay señales, asi que no hay de que este hecha
    —decir `mixta` o `solo_juicio_propio` seria inventar—; el por que esta
    escrito en `procedencia.cierre`, que es el lugar donde una amenaza declara
    su origen. `exposicion`/`riesgo` en NULL por el CHECK de la 059 y porque un
    tramo sin amenaza no tiene riesgo que priorizar.

    NO ES UN CERO DEL BRIER ni un negativo observado. Es exactamente lo
    contrario: es el sistema diciendo "dejamos de mirar esto", que es la misma
    distincion que sostiene `impactos` (la ausencia de fila no es un 0). Quien
    lea `amenazas_vigentes` y vea esta fila tiene que poder saberlo, y por eso
    el motivo viaja en un vocabulario cerrado y no en texto libre.
    """
    horas = (ahora - anterior["calculado_en"]).total_seconds() / 3600.0
    return Amenaza(
        tramo_id=tramo_id,
        ventana_horas=ventana_horas,
        desde=ahora,
        hasta=ahora + timedelta(hours=ventana_horas),
        probabilidad=0.0,
        estado="INFO",
        forzada_por_cierre=False,
        aportes=[],
        lecturas=[],
        senales={},
        composicion=None,
        procedencia={
            "cierre": {
                "motivo": CIERRE_SIN_SENAL,
                # Que habia antes. Sin esto la fila de cierre no se puede
                # auditar: "paso de CRITICAL forzado a nada" y "paso de WATCH a
                # nada" no son el mismo hecho, y el primero es el que hay que
                # poder revisar.
                "estado_anterior": anterior["estado"],
                "probabilidad_anterior": float(anterior["probabilidad"]),
                "forzada_por_cierre_anterior": bool(
                    anterior.get("forzada_por_cierre") or False
                ),
                "calculado_en_anterior": anterior["calculado_en"],
                "horas_sin_evaluar": round(horas, 2),
            }
        },
        # `None` y no `False`: nadie evaluo la cobertura de esta fila, y "no
        # miramos si estabamos mirando" no es "estabamos mirando".
        cobertura_degradada=None,
    )


def _ultimas_amenazas(cur, ventana: int) -> dict[int, dict]:
    """Ultima amenaza registrada de cada tramo para esa ventana.

    Lee `amenaza_vigente`, la tabla de estado que mantiene el trigger
    `tr_amenazas_vigente` (migracion 129), y NO la historia de `amenazas`.

    POR QUE NO SE PREGUNTA MAS SOBRE `amenazas`
    `amenazas` es un REGISTRO DE CAMBIOS que crece ~168 k filas y ~415 MB por
    dia y que **no se puede purgar** (migracion 034: es la serie de predicciones
    y el insumo del backtest). Preguntarle "la ultima de cada tramo" con un
    `DISTINCT ON` escaneaba la historia entera: medido el 2026-08-21 con
    1.010.604 filas, **Parallel Seq Scan + sort a disco, 7,1 s por ventana**, o
    sea ~35 s por ciclo contra un `statement_timeout` de 30 s. `calcular_amenazas`
    fallo 5 veces en 29 h, y cada fallo es un ciclo entero sin amenazas. El costo
    crecia solo: el mismo dia, esa tabla llego a llenar el disco de la maquina.

    La tabla nueva tiene una fila por `(tramo, ventana)` —79.771 en total contra
    el millon de la historia— y deriva 100 % de `amenazas`: la migracion la
    reconstruye entera y se verifico `EXCEPT` en los dos sentidos = 0 filas.
    """
    cur.execute(
        """
        SELECT tramo_id, estado::text AS estado, probabilidad, calculado_en,
               riesgo::text AS riesgo, composicion,
               -- Viaja como TEXTO ('true'/'false'/NULL) a proposito: hay que
               -- poder distinguir los tres casos, y el tercero es "no evaluado",
               -- que NO es "cobertura sana". Mismo criterio que antes.
               cobertura_degradada::text AS cobertura_degradada,
               huella_evidencia, hash_reglas, es_retiro
          FROM amenaza_vigente
         WHERE ventana_horas = %s
        """,
        (ventana,),
    )
    return {f["tramo_id"]: f for f in cur.fetchall()}


def cambio_significativo(
    anterior: dict | None,
    amenaza: Amenaza,
    ahora: datetime,
    cfg: dict,
) -> bool:
    """True si la amenaza hay que registrarla; False si repite la anterior.

    `amenazas` es un REGISTRO DE CAMBIOS, no un muestreo: el scheduler corre
    cada 30 min y el estado de un tramo no cambia 48 veces por dia. Escribir la
    misma fila cada media hora son ~830.000 filas diarias de las que casi todas
    son copias. No se pierde informacion: el valor en cualquier instante se
    reconstruye leyendo el ultimo cambio anterior a ese instante.

    El heartbeat fuerza igual una fila cada tantas horas para que el silencio no
    sea ambiguo (silencio por "no cambio" vs. silencio por "no corrio"). Es mas
    largo para INFO (`horas_de_latido`); para saber que el motor corrio sin
    mirar filas esta `motor_corridas`.
    """
    if anterior is None:
        return True
    ret = cfg.get("retencion", {})
    if anterior["estado"] != amenaza.estado:
        return True
    # Que el tramo PASE a tener riesgo (o lo pierda) es un cambio en lo que
    # sabemos de el, aunque la probabilidad no se haya movido un decimal: el dia
    # que entra el TMDA, la fila vigente pasa de "no priorizable" a
    # "priorizable". Sin esto habria que esperar al latido de 12 h para que el
    # tablero pudiera ordenar por riesgo.
    if (anterior.get("riesgo") is None) != (amenaza.riesgo is None):
        return True
    # Que cambie DE QUE ESTA HECHO el numero es un cambio en lo que sabemos,
    # aunque la probabilidad no se mueva un decimal: una amenaza que pasa de
    # `solo_origen_oficial` a `mixta` afirma otra cosa. Y ademas es lo que hace
    # que la migracion 061 se pueble sola: la fila vigente tiene `composicion`
    # NULL, asi que la primera corrida despues de migrar reescribe una vez cada
    # tramo y despues se asienta. Mismo mecanismo que uso `riesgo`.
    # Se mira `in` y no `.get()`: la clave AUSENTE significa "quien llamo no
    # sabe la composicion de la fila anterior" y no se puede concluir nada de
    # eso; la clave presente en NULL significa "fila anterior a la 061", que si
    # es una diferencia real y es la que dispara el backfill.
    if "composicion" in anterior and anterior["composicion"] != amenaza.composicion:
        return True
    # Que el tramo PASE a calcularse a ciegas (o deje de estarlo) es un cambio
    # en lo que sabemos, aunque la probabilidad no se mueva: la misma amenaza
    # sostenida por una fuente que ya no publica afirma otra cosa. Sin esta
    # linea habria que esperar al latido de 12 h para que la pantalla lo diga.
    #
    # Se compara como TEXTO tres-valuado ('true'/'false'/None) y no con `bool`:
    # `None` es "fila anterior a la 072, no evaluada" y es distinto de `false`.
    # Esa diferencia es la que hace que la migracion se pueble sola en la
    # primera corrida, igual que hizo `composicion` con la 061.
    if "cobertura_degradada" in anterior and anterior["cobertura_degradada"] != (
        None if amenaza.cobertura_degradada is None
        else ("true" if amenaza.cobertura_degradada else "false")
    ):
        return True
    delta = abs(float(anterior["probabilidad"]) - amenaza.probabilidad)
    if delta >= float(ret.get("delta_minimo", 0.05)):
        return True
    horas = (ahora - anterior["calculado_en"]).total_seconds() / 3600.0
    return horas >= horas_de_latido(amenaza.estado, ret)


#: Claves de cada `detalles` de `lluvia` que lee la verificacion del pronostico
#: (`verificacion_senales.SQL_CLIMA_LLUVIA`). Es lo unico de `senales` de un INFO
#: que algo consulta ademas de los nombres.
_DETALLE_LLUVIA_CLAVES = ("senal", "precipitacion_mm", "umbral_aplicado_mm", "zona_smn")


def compactar_info(a: Amenaza) -> tuple[dict, dict]:
    """(`senales`, `procedencia`) que se guardan para la fila de esta amenaza.

    Una amenaza INFO es "no pasa nada": su explicacion completa pesaba ~1,4 kB
    por fila y la purga (migracion 141, `dias_senales_info`) la vacia a los 14
    dias de todos modos. Se guarda ya recortada, SIN perder lo que se consulta:

    * las claves de `senales` y su lista `senales` por fenomeno, que son las que
      derivan `senales_nombres` y `solo_medicion` (trigger
      `tr_amenazas_derivadas`, que solo recalcula con `senales` no vacio);
    * los `detalles` de `clima_lluvia` con las 4 claves que lee la verificacion
      del pronostico de lluvia, que no filtra por estado.

    En `procedencia` se conservan las abstenciones de cierre y los faltantes de cobertura. NO se recorta nada de WATCH
    o peor, ni las filas de cierre (`procedencia.cierre`), que son auditoria.
    `composicion` y `riesgo_detalle` no se tocan: el gate compara `composicion`.
    """
    if a.estado != "INFO" or a.forzada_por_cierre or "cierre" in (a.procedencia or {}):
        return a.senales, a.procedencia
    compacto: dict = {}
    for clave, grupo in (a.senales or {}).items():
        if not isinstance(grupo, dict):
            compacto[clave] = {}
            continue
        item: dict = {"senales": grupo.get("senales", [])}
        lluvia = [
            {k: d[k] for k in _DETALLE_LLUVIA_CLAVES if k in d}
            for d in grupo.get("detalles") or []
            if isinstance(d, dict) and d.get("senal") == "clima_lluvia"
        ]
        if lluvia:
            item["detalles"] = lluvia
        puentes = [m for m in grupo.get("moduladores") or [] if m.get("modulador") == "puente"]
        if puentes:
            item["moduladores"] = puentes
        compacto[clave] = item
    # Una discrepancia o una edición no puede desaparecer al compactar un
    # INFO. Es precisamente el motivo para que lo revise una persona.
    procedencia = {k: v for k, v in (a.procedencia or {}).items() if k == "cierres_no_forzados"}
    cobertura = (a.procedencia or {}).get("cobertura") or {}
    if cobertura.get("clima") or cobertura.get("degradada"):
        procedencia["cobertura"] = cobertura
    return compacto, procedencia


def horas_de_latido(estado: str, ret: dict) -> float:
    """Cada cuantas horas se re-escribe una fila que no cambio.

    Los INFO (97 % de las filas) usan `heartbeat_horas_info` (48 h por defecto
    en el YAML); WATCH o peor siguen con `heartbeat_horas` (12 h), porque ahi si
    importa que la serie no tenga huecos. Que el motor miro aunque no escriba
    queda probado por `motor_corridas`, no por el latido.
    """
    base = float(ret.get("heartbeat_horas", 12))
    if estado == "INFO":
        return float(ret.get("heartbeat_horas_info", base))
    return base


def _persistir(
    cur,
    amenazas: list[Amenaza],
    calculado_en: datetime,
    version: str,
    hash_reglas: str,
    cfg: dict,
    ventana: int,
) -> int:
    previas = _ultimas_amenazas(cur, ventana)
    escritas = 0
    for a in amenazas:
        previa = previas.get(a.tramo_id)
        huella = huella_evidencia(a)
        if (previa is not None and previa.get("hash_reglas") == hash_reglas
                and previa.get("huella_evidencia") == huella
                and previa.get("es_retiro") == ("cierre" in (a.procedencia or {}))
                and not cambio_significativo(previa, a, calculado_en, cfg)):
            continue
        senales, procedencia = compactar_info(a)
        cur.execute(
            """
            INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                                  probabilidad, estado, forzada_por_cierre, senales,
                                  version_reglas, hash_reglas, composicion, procedencia,
                                  cobertura_degradada,
                                  exposicion, vulnerabilidad, riesgo, riesgo_detalle, huella_evidencia)
            VALUES (%s, %s, %s, %s, %s, %s, %s::estado_amenaza, %s, %s::jsonb, %s, %s,
                    %s, %s::jsonb,
                    %s,
                    %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (tramo_id, ventana_horas, calculado_en) DO NOTHING
            RETURNING id
            """,
            (
                a.tramo_id,
                a.ventana_horas,
                calculado_en,
                a.desde,
                a.hasta,
                a.probabilidad,
                a.estado,
                a.forzada_por_cierre,
                json.dumps(senales, default=str),
                version,
                hash_reglas,
                # `version_reglas` dice QUE reglas corrieron; esto dice si esas
                # reglas estan calibradas y por quien. Son dos preguntas y hasta
                # hoy solo se respondia la primera.
                a.composicion,
                # El detalle de QUE fuentes estan ciegas viaja adentro de
                # `procedencia` (clave `cobertura`), no en una tabla nueva:
                # mismo patron que la 061, que ya es el lugar donde la amenaza
                # dice de que esta hecha.
                json.dumps(procedencia, default=str),
                # NULL cuando nadie evaluo la cobertura. No se colapsa a False:
                # "no miramos si estabamos mirando" no es "estabamos mirando".
                a.cobertura_degradada,
                # `exposicion` y `riesgo` viajan como NULL cuando no hay TMDA:
                # es el dato, no un hueco que haya que rellenar con 0.
                a.exposicion,
                a.vulnerabilidad,
                a.riesgo,
                json.dumps(a.riesgo_detalle, default=str),
                huella,
            ),
        )
        fila = cur.fetchone()
        if fila is None:
            continue
        escritas += 1
        amenaza_id = fila["id"]
        # v4: las lecturas verdes se persisten con `aporte = 0` DESPUES de los
        # aportes reales, con la misma forma. Es evidencia de que el sensor
        # miro y no vio; sin esto la tabla fenomeno x rol no distingue "no hay
        # sensor" de "el sensor dio verde".
        for ap in list(a.aportes) + list(a.lecturas):
            cur.execute(
                """
                INSERT INTO amenaza_evidencia (amenaza_id, senal, fenomeno, rol,
                                               calibracion,
                                               event_id, observation_id, aporte,
                                               detalle)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    amenaza_id,
                    ap.senal,
                    ap.fenomeno,
                    ap.rol,
                    # Columna y no solo jsonb: es lo que permite contar la
                    # composicion de la red en SQL. El CHECK de la 061 la ata al
                    # vocabulario cerrado, asi que no puede ser texto libre.
                    (ap.procedencia or {}).get("clase") or NO_DECLARADA,
                    ap.event_id,
                    ap.observation_id,
                    round(ap.valor, 3),
                    # `fenomeno` y `rol` van tambien DENTRO del jsonb, no por
                    # duplicar: el tablero lee `detalle` y no la columna, y sin
                    # esto la pantalla no puede explicar por que una amenaza
                    # esta corroborada. Las columnas son para consultar en SQL.
                    json.dumps(
                        ap.detalle
                        | {
                            "en_sombra": ap.senal in senales_en_sombra(cfg),
                            "linajes": sorted(linajes_de_aporte(ap)),
                            "fenomeno": ap.fenomeno,
                            "rol": ap.rol,
                            "procedencia": ap.procedencia or {"clase": NO_DECLARADA},
                        },
                        default=str,
                    ),
                ),
            )
    return escritas


# ---------------------------------------------------------------------------
# Quien mira la calzada, region por region
# ---------------------------------------------------------------------------

def cobertura_por_autoridad_vial(cur, dias: int = 14) -> list[dict]:
    """Por region: cuantos tramos tuvieron a una AUTORIDAD VIAL mirandolos.

    POR QUE ESTE NUMERO Y NO "CUANTAS FUENTES DISTINTAS"
    Contar fuentes distintas por region da una respuesta tranquilizadora y
    falsa. Medido el 2026-08-23:

        centro_buenos_aires  12 fuentes distintas  ->  deteccion 19 %
        patagonia_sur         8 fuentes distintas  ->  deteccion 94 %

    Mas fuentes, peor deteccion. La asimetria NO es cantidad de fuentes, y
    creerse esa historia habria mandado a buscar fuentes nuevas donde no era el
    problema.

    Lo que si la explica es QUIEN mira. `pampeana_sur` tiene 1.528 tramos
    cubiertos por alertas del SMN y siete por una autoridad vial: una alerta
    meteorologica nunca produce un `cierre_confirmado` --- no tiene potestad
    sobre la calzada, y con razon ---, asi que la region puede estar
    perfectamente cubierta de pronosticos y ciega a los cortes.

    LO MEDIDO, y es el numero mas duro que dio esta pasada:

        patagonia_sur        821/1060 tramos  77,5 %
        patagonia_norte      144/2619         5,5 %
        cuyo                 140/3519         4,0 %
        litoral_misiones     119/3149         3,8 %
        cordillera            17/615          2,8 %
        nea                   58/3455         1,7 %
        centro_buenos_aires   38/4003         0,9 %
        pampeana_sur           7/1862         0,4 %

    O sea que la capacidad del sistema de saber que una ruta esta cortada es,
    esencialmente, UNA provincia: Santa Cruz, donde la AGVP publica la traza por
    tramo. El resto del pais esta entre 0,4 % y 5,5 %.

    La definicion de "autoridad vial" NO se inventa aca: es la misma lista
    `cierre_confirmado.autoridades_viales` que decide si un corte fuerza
    CRITICAL. Dos definiciones de lo mismo terminan diciendo cosas distintas.
    """
    autoridades = (
        (cargar_reglas().get("cierre_confirmado") or {}).get("autoridades_viales") or []
    )
    cur.execute(
        """
        WITH t AS (
            SELECT z.region, rv.id AS tramo_id
              FROM red_vial rv
              JOIN tramo_zona_smn tz ON tz.tramo_id = rv.id AND tz.principal
              JOIN zonas_smn z ON z.id_smn = tz.zona_id
        ), v AS (
            SELECT DISTINCT et.tramo_id
              FROM evento_tramo et
              JOIN observations o ON o.event_id = et.event_id
              JOIN sources s ON s.id = o.source_id
             WHERE s.clave = ANY(%(autoridades)s)
               AND o.creado_en > now() - make_interval(days => %(dias)s)
        )
        SELECT t.region,
               count(*)                                              AS tramos,
               count(*) FILTER (WHERE v.tramo_id IS NOT NULL)         AS con_autoridad
          FROM t LEFT JOIN v ON v.tramo_id = t.tramo_id
         GROUP BY 1
         ORDER BY (count(*) FILTER (WHERE v.tramo_id IS NOT NULL))::numeric / count(*)
        """,
        {"autoridades": autoridades, "dias": dias},
    )
    return list(cur.fetchall())


def techo_por_senal(cur, dias: int = 7) -> list[dict]:
    """Por sub-senal: cuanto llego a aportar y en cuantos avisos participo.

    POR QUE EXISTE ESTE COMANDO
    Lo escribi despues de equivocarme con el, y el error es instructivo. Midiendo
    sobre una ventana de 48 h concluí que `alerta_smn` tenia un techo de 0,073 y
    era "practicamente inerte", y que `clima_visibilidad` (0,219) y `clima_nieve`
    (0,200) estaban muertas. Sobre 7 dias:

        alerta_smn          techo 0,346   participo en 12.371 avisos
        clima_nieve         techo 0,800   participo en  1.856 avisos
        clima_visibilidad   techo 0,228   participo en    381 avisos

    Las tres estaban vivas. Lo que pasaba es que esas 48 h no tenian ni una
    alerta naranja ni roja --- el 99,3 % de las alertas del SMN son amarillas
    (7.435 contra 50 altas en 14 dias), y amarillo pesa 0,08-0,10 A PROPOSITO.

    O sea que el techo de una senal es una propiedad de LA VENTANA tanto como de
    la senal, y una ventana corta sobre un fenomeno episodico devuelve el peso
    del caso tranquilo. Sin un comando, cada vez que alguien quiera saber si una
    senal sirve va a escribir el SQL a mano, elegir una ventana por comodidad, y
    tener una chance alta de concluir lo contrario de lo que pasa.

    `veces` cuenta apariciones en el desglose y `en_aviso` cuantas de esas
    estaban en una amenaza que NO era INFO. Las dos juntas: una senal que aparece
    un millon de veces y nunca en un aviso no esta decidiendo nada, y eso no se
    ve mirando solo el techo.

    Se leen los aportes individuales de `amenaza_evidencia`. En una fila INFO
    compactada, `amenazas.senales` sólo guarda los nombres y algunos campos
    del pronóstico de lluvia. Las lecturas sin aporte pertenecen al análisis
    de cobertura. Para INFO el histórico se limita a `dias_evidencia_info`.
    """
    cur.execute("SET LOCAL statement_timeout = '10min'")
    cur.execute(
        """
        SELECT ev.senal, count(*) AS veces, max(ev.aporte) AS techo,
               count(*) FILTER (WHERE a.estado <> 'INFO') AS en_aviso
          FROM amenazas a JOIN amenaza_evidencia ev ON ev.amenaza_id = a.id
         WHERE a.calculado_en > statement_timestamp() - make_interval(days => %(dias)s)
           AND a.calculado_en <= statement_timestamp() AND ev.aporte > 0
         GROUP BY ev.senal
         ORDER BY max(ev.aporte) DESC, ev.senal
        """,
        {"dias": dias},
    )
    return list(cur.fetchall())
