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

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml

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
    # Desglose {fenomeno_o_senal: {...}} para la columna jsonb. Lo calcula
    # `combinar_aportes` junto con la probabilidad, porque es literalmente el
    # rastro de esa cuenta: recalcularlo aparte permitiria que divergieran.
    senales: dict = field(default_factory=dict)


FENOMENOS = ("lluvia", "viento", "nieve", "visibilidad", "crecida", "bloqueo", "conflicto")
ROLES = ("pronostico", "observacion", "reporte")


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
      sobre el mismo fenomeno valen mas que una.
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

    extras = max(0, len(roles) - 1)
    if extras > 0:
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


def combinar_aportes(aportes: list[Aporte], cfg: dict) -> tuple[float, dict]:
    """(probabilidad, desglose por fenomeno). El corazon de la v3.

    DENTRO de un fenomeno: MAXIMO x factor de corroboracion. No noisy-OR, porque
    dos señales del mismo fenomeno son la misma cosa medida dos veces y sumarlas
    como evidencia independiente infla el numero (caso medido: Calingasta).

    ENTRE fenomenos: noisy-OR, que es donde la independencia se defiende.

    Los aportes SIN fenomeno (tasa base, cierre confirmado, alertas de
    temperatura extrema) no entran a ninguna de las dos reglas nuevas: cada
    señal arma su propio grupo y adentro se combina con noisy-OR, exactamente
    como antes de la v3. Sin fenomeno no hay correlacion que argumentar.

    El desglose que devuelve es el que se persiste en `amenazas.senales`: no se
    recalcula en otro lado justamente para que no pueda divergir del numero.
    """
    grupos: dict[str, list[Aporte]] = {}
    for ap in aportes:
        grupos.setdefault(ap.fenomeno or ap.senal, []).append(ap)

    desglose: dict[str, dict] = {}
    parciales: list[float] = []
    for clave, grupo in grupos.items():
        fenomeno = grupo[0].fenomeno
        roles = sorted({ap.rol for ap in grupo if ap.rol})
        item: dict = {
            "fenomeno": fenomeno,
            "veces": len(grupo),
            "roles": roles,
            "senales": sorted({ap.senal for ap in grupo}),
            "detalles": [
                ap.detalle | {"aporte": round(ap.valor, 4), "senal": ap.senal, "rol": ap.rol}
                for ap in grupo
            ],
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
                "corroborada": len(roles) > 1,
                "corroborable": corroborable,
                "factor_corroboracion": round(factor, 4),
                "motivo": motivo,
                "combinacion": "maximo_x_corroboracion",
            }
        nivel = _peor_nivel(grupo)
        if nivel is not None:
            item["nivel"] = nivel
        # Se combina el valor SIN redondear: el redondeo es para mostrar. Con el
        # valor redondeado la probabilidad final se movia ±0,001 sin que hubiera
        # cambiado ninguna evidencia.
        parciales.append(valor)
        desglose[clave] = item

    return combinar_noisy_or(parciales), desglose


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


def rutas_compatibles(ruta_a: str | None, ruta_b: str | None) -> bool:
    """True si dos designaciones de ruta pueden ser la misma vía.

    Compara solo la parte numerica: `AU158` y `RN158` son la autopista y la ruta
    del mismo corredor y conviven como tramos distintos en `red_vial`, asi que
    tratarlas como rutas ajenas descartaria matches correctos. Si a alguna le
    falta el numero, devuelve True: no se puede decidir y el filtro no debe
    inventar una negativa.
    """
    if not ruta_a or not ruta_b:
        return True
    num_a = "".join(c for c in str(ruta_a) if c.isdigit())
    num_b = "".join(c for c in str(ruta_b) if c.isdigit())
    if not num_a or not num_b:
        return True
    return num_a == num_b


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
    """
    cc = cfg.get("cierre_confirmado", {})
    if cc.get("exigir_ruta_compatible", True) and not rutas_compatibles(
        evento.get("ruta"), ruta_tramo
    ):
        return False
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
        if solape_horas(
            evento.get("ocurrido_desde"), evento.get("ocurrido_hasta"), desde, hasta
        ) <= 0:
            return False
    return True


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

    clave_smn = smn.get("fuente", "smn_alertas")
    nivel_smn = None
    fenomeno_smn = None
    if clave_smn in fuentes:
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
        rol = rol_de_senal(senal, cfg, "pronostico")
    else:
        peso = float((ev.get("peso_por_tipo") or {}).get(tipo, ev.get("peso_por_defecto", 0.05)))
        senal = f"evento_{tipo}"
        fenomeno_aporte = fenomeno_de_tipo_evento(tipo, cfg)
        # Un evento es siempre un REPORTE: alguien en el terreno afirma que esta
        # pasando. Es el rol que puede corroborar un pronostico meteorologico.
        rol = "reporte"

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
        "tipo": tipo,
        "ruta": evento.get("ruta"),
        "fuentes": sorted(fuentes),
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

    if evento.get("contradicciones"):
        # La penalidad ya viene aplicada dentro de `confianza`; se anota para que
        # la amenaza no esconda que hay fuentes discrepando.
        detalle["contradicha"] = True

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


def _base_umbral(fenomeno: str, region: str | None) -> str:
    """Estatus epistemico del umbral que se aplico. NO es decorativo.

    Umbrales.pdf pag. 5: los umbrales de lluvia de la Patagonia salieron de un
    estudio de impacto (Anaya y otros, 2020); los del resto del pais son
    PERCENTIL CLIMATOLOGICO. Un naranja del NEA dice "llovio mas que casi
    nunca"; uno de Chubut dice "hubo consecuencias". No son la misma afirmacion
    y el motor no puede borrar la diferencia al convertirlos en un numero.

    El PDF declara la base SOLO para lluvia. Para viento y nieve no dice de
    donde salen los umbrales, y eso se reporta como `no_declarada` en vez de
    suponerlo: inventar la procedencia seria peor que no tenerla.
    """
    if fenomeno != "lluvia":
        return "no_declarada"
    return (cargar_umbrales()["lluvia"].get(region) or {}).get("base") or "no_declarada"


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

    def _agregar(senal, fenomeno, nivel_crudo, pico, detalle):
        if nivel_crudo == VERDE:
            return
        antelacion = horas_antelacion(pico, ahora)
        nivel = nivel_por_plazo(nivel_crudo, antelacion)
        peso = float((pesos.get(fenomeno) or {}).get(nivel, 0.0))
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
                    "base_umbral": _base_umbral(fenomeno, region),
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
        _agregar(
            "clima_nieve",
            "nieve",
            crudo,
            clima.get("nieve_pico"),
            {
                "variable": variable,
                "magnitud": round(magnitud, 2),
                "ventana_umbral_h": ventana,
                "perfil_nieve": perfil_nieve(region, altitud),
                "umbral_aplicado": _escala_umbral(
                    "nieve", region, altitud, variable=variable
                ).get(crudo),
                "escala": _escala_umbral("nieve", region, altitud, variable=variable),
            },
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


def aporte_rio(subida: dict | None, ventana_horas: int, cfg: dict) -> Aporte | None:
    """Subida del rio aguas arriba, si la onda puede llegar dentro de la ventana.

    `subida` viene de `_leer_subidas_rio`: {estacion, subida_cm, propagacion_dias_min}.
    """
    if not subida:
        return None
    r = cfg.get("rio", {})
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
        "rio",
        valor,
        dict(subida),
        fenomeno=fenomeno_de_senal("rio", cfg),
        rol=rol_de_senal("rio", cfg, "observacion"),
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


def estado_por_probabilidad(probabilidad: float, cfg: dict) -> str:
    u = cfg.get("umbrales", {})
    if probabilidad >= float(u.get("critical", 0.85)):
        return "CRITICAL"
    if probabilidad >= float(u.get("warning", 0.65)):
        return "WARNING"
    if probabilidad >= float(u.get("watch", 0.40)):
        return "WATCH"
    return "INFO"


def aplicar_trampa_del_puente(
    aportes: list[Aporte],
    tiene_puente: bool,
    confirmado: bool,
    cfg: dict,
) -> list[Aporte]:
    """Donde la ruta cruza un cauce, lo hidrico no alcanza para inferir el corte.

    Un poligono de inundacion puede cruzar la ruta mientras el puente sigue
    transitable varios metros mas arriba. Sin elevacion no hay forma de
    distinguirlo. Entonces: se atenuan las senales hidricas y su aporte conjunto
    se topea por debajo de WATCH, salvo que haya CONFIRMACION ADICIONAL (un
    evento de corte reportado por una autoridad sobre ese mismo tramo).

    El topeo reescala proporcionalmente en vez de recortar el mayor: mantiene el
    orden relativo entre senales y no vuelve arbitraria la evidencia mostrada.

    El tope se mide con `combinar_aportes`, no con `combinar_noisy_or`: desde la
    v3 lo hidrico puede quedar CORROBORADO (lluvia pronosticada + agua sobre
    calzada reportada son el mismo fenomeno con dos roles) y el factor > 1
    empujaria el conjunto por encima del tope si se midiera con la regla vieja.
    Como el factor no es lineal en los valores, se reescala iterando hasta
    entrar debajo del tope; converge en dos o tres pasos.
    """
    if not tiene_puente or confirmado:
        return aportes
    p = cfg.get("puentes", {})
    hidricas = set(p.get("senales_hidricas") or [])
    factor = float(p.get("factor_sin_confirmacion", 0.3))
    tope = float(p.get("tope_sin_confirmacion", 0.39))

    afectados = [a for a in aportes if a.senal in hidricas]
    if not afectados:
        return aportes
    for ap in afectados:
        ap.valor *= factor
        ap.detalle["puente_sin_confirmacion"] = True

    if tope > 0:
        acumulada = 1.0
        for _ in range(20):
            combinado, _ = combinar_aportes(afectados, cfg)
            if combinado <= tope:
                break
            escala = tope / combinado
            acumulada *= escala
            for ap in afectados:
                ap.valor *= escala
        if acumulada < 1.0:
            for ap in afectados:
                ap.detalle["escalado_por_tope_puente"] = round(acumulada, 4)
    return aportes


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
    prior_crecida: dict | None = None,
) -> Amenaza | None:
    """Evalua un tramo para una ventana. `None` si no hay ninguna senal."""
    ahora = ahora or desde
    hasta = desde + timedelta(hours=ventana_horas)

    # ------------------------------------------------------------------
    # BLOQUEO DURO, antes del calculo.
    # ------------------------------------------------------------------
    cierres = [e for e in eventos if es_cierre_confirmado(e, desde, hasta, cfg, ruta_tramo)]
    if cierres:
        cc = cfg.get("cierre_confirmado", {})
        aportes = [
            Aporte(
                "cierre_confirmado",
                float(cc.get("probabilidad", 1.0)),
                {
                    "event_id": e.get("id"),
                    "tipo": e.get("tipo"),
                    "ruta": e.get("ruta"),
                    "fuentes": sorted(set(e.get("fuentes") or [])),
                    "resumen": (e.get("resumen") or "")[:200],
                    "metodo_match": e.get("metodo_match"),
                    "observation_ids": e.get("observaciones") or [],
                },
                event_id=e.get("id"),
                observation_id=e.get("ultima_observacion"),
            )
            for e in cierres
        ]
        # Sin fenomeno a proposito: el cierre confirmado no es una lectura de un
        # fenomeno sino un hecho de autoridad, y su probabilidad esta forzada.
        # El desglose se arma igual para que la evidencia tenga la misma forma.
        return Amenaza(
            tramo_id=tramo_id,
            ventana_horas=ventana_horas,
            desde=desde,
            hasta=hasta,
            probabilidad=float(cc.get("probabilidad", 1.0)),
            estado="CRITICAL",
            forzada_por_cierre=True,
            aportes=aportes,
            senales=combinar_aportes(aportes, cfg)[1],
        )

    aportes: list[Aporte] = []
    for evento in eventos:
        ap = aporte_evento(evento, desde, hasta, cfg, ahora, ruta_tramo)
        if ap is not None and ap.valor > 0:
            aportes.append(ap)
    aportes.extend(aportes_clima(clima, cfg, zona, ahora))
    ap_vis = aporte_visibilidad(visibilidad, ventana_horas, cfg)
    if ap_vis is not None:
        aportes.append(ap_vis)
    ap_rio = aporte_rio(subida_rio, ventana_horas, cfg)
    if ap_rio is not None:
        aportes.append(ap_rio)
    ap_umbral = aporte_rio_umbral(nivel_umbral, cfg)
    if ap_umbral is not None:
        aportes.append(ap_umbral)
    ap_prior = aporte_prior_crecida(prior_crecida, ventana_horas, cfg)
    if ap_prior is not None:
        aportes.append(ap_prior)
    ap_caudal = aporte_caudal(crecida_caudal, cfg)
    if ap_caudal is not None:
        aportes.append(ap_caudal)
    ap_base = aporte_tasa_base(tasa_base[0], tasa_base[1], ventana_horas, cfg)
    if ap_base is not None:
        aportes.append(ap_base)

    if not aportes:
        return None

    tipos_conf = set(cfg.get("puentes", {}).get("tipos_confirmacion") or [])
    autoridades = set(cfg.get("cierre_confirmado", {}).get("autoridades_viales") or [])
    confirmado = any(
        e.get("tipo") in tipos_conf and set(e.get("fuentes") or []) & autoridades
        for e in eventos
    )
    aportes = aplicar_trampa_del_puente(aportes, tiene_puente, confirmado, cfg)
    aportes = [a for a in aportes if a.valor > 0]
    if not aportes:
        return None

    cruda, desglose = combinar_aportes(aportes, cfg)
    probabilidad = min(float(cfg.get("tope_probabilidad", 0.99)), cruda)
    return Amenaza(
        tramo_id=tramo_id,
        ventana_horas=ventana_horas,
        desde=desde,
        hasta=hasta,
        probabilidad=round(probabilidad, 3),
        estado=estado_por_probabilidad(probabilidad, cfg),
        forzada_por_cierre=False,
        aportes=aportes,
        senales=desglose,
    )


# ---------------------------------------------------------------------------
# Lectura de evidencia desde la base
# ---------------------------------------------------------------------------


def _leer_eventos_activos(cur) -> dict[int, dict]:
    cur.execute(
        """
        SELECT e.id,
               e.tipo::text                AS tipo,
               e.severidad::text           AS severidad,
               e.ruta,
               e.resumen,
               e.confianza,
               e.probabilidad_ocurrencia,
               e.ocurrido_desde,
               e.ocurrido_hasta,
               e.ultima_actualizacion,
               e.naturaleza_ventana::text  AS naturaleza_ventana,
               e.contradicciones,
               coalesce(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                        '{}') AS fuentes,
               coalesce(array_agg(DISTINCT o.id) FILTER (WHERE o.id IS NOT NULL),
                        '{}') AS observaciones,
               (SELECT o2.id FROM observations o2
                 WHERE o2.event_id = e.id
                 ORDER BY o2.creado_en DESC, o2.id DESC LIMIT 1) AS ultima_observacion
          FROM events e
          LEFT JOIN observations o ON o.event_id = e.id
          LEFT JOIN sources s      ON s.id = o.source_id
         WHERE e.estado = 'activo'
         GROUP BY e.id
        """
    )
    eventos = {}
    for fila in cur.fetchall():
        fila["fuentes"] = list(fila["fuentes"] or [])
        fila["observaciones"] = list(fila["observaciones"] or [])
        fila["confianza"] = float(fila["confianza"] or 0)
        if fila["probabilidad_ocurrencia"] is not None:
            fila["probabilidad_ocurrencia"] = float(fila["probabilidad_ocurrencia"])
        eventos[fila["id"]] = fila
    return eventos


def matchear_eventos_tramos(cur, cfg: dict) -> tuple[dict[int, list[tuple[int, str]]], dict]:
    """(tramo_id -> [(event_id, metodo)]) mas metricas de cobertura.

    GEOMETRIA COMO CAMINO PRINCIPAL, km como refuerzo. Es un hallazgo medido, no
    una preferencia: el match por progresiva casi no funciona (las fuentes rara
    vez publican km, y sin filtrar `km_oficial` un "RP13 km 4" cae en la RP13 de
    cada provincia que publica una RP13, porque en la red provincial el km es un
    desplazamiento sobre la traza y no una progresiva oficial).
    """
    m = cfg.get("matching", {})
    radio = int(m.get("radio_geom_m", 2000))
    tol = float(m.get("tolerancia_km_refuerzo", 0))

    cur.execute(
        """
        SELECT r.id AS tramo_id, e.id AS event_id
          FROM events e
          JOIN red_vial r ON ST_DWithin(e.geom, r.geom, %s)
         WHERE e.estado = 'activo' AND e.geom IS NOT NULL AND r.geom IS NOT NULL
        """,
        (radio,),
    )
    por_geom = {(f["tramo_id"], f["event_id"]) for f in cur.fetchall()}

    # Refuerzo por progresiva: SOLO sobre tramos con km_oficial (red nacional).
    cur.execute(
        """
        SELECT r.id AS tramo_id, e.id AS event_id
          FROM events e
          JOIN red_vial r
            ON r.km_oficial
           AND r.ruta = e.ruta
           AND coalesce(e.km_hasta, e.km_desde) >= r.km_desde - %s
           AND e.km_desde < r.km_hasta + %s
         WHERE e.estado = 'activo' AND e.ruta IS NOT NULL AND e.km_desde IS NOT NULL
        """,
        (tol, tol),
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

    cur.execute("SELECT count(*) AS n FROM events WHERE estado = 'activo'")
    activos = cur.fetchone()["n"]
    metricas = {
        "eventos_activos": activos,
        "eventos_matcheados": len({e for _, e in pares}),
        "eventos_solo_geom": len({e for (t, e), md in pares.items() if md == "geom"}),
        "eventos_por_km": len({e for (t, e), md in pares.items() if md in ("km", "geom+km")}),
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
                   celda_id, medido_en, es_pronostico,
                   coalesce(precipitacion_mm, 0) AS precipitacion_mm,
                   rafaga_kmh, viento_kmh,
                   coalesce(nieve_cm, 0)         AS nieve_cm
              FROM weather_samples
             WHERE celda_id IS NOT NULL
               AND medido_en >= %(desde)s - make_interval(hours => %(retro)s)
               AND medido_en <  %(hasta)s
             ORDER BY celda_id, medido_en, emitido_en DESC
        ),
        movil AS (
            SELECT celda_id, medido_en, rafaga_kmh, viento_kmh, es_pronostico,
                   sum(precipitacion_mm) OVER w12 AS mm_12h,
                   sum(precipitacion_mm) OVER w24 AS mm_24h,
                   sum(nieve_cm)         OVER w24 AS nieve_cm_24h,
                   sum(precipitacion_mm) FILTER (WHERE nieve_cm > 0) OVER w12 AS eq_12h,
                   sum(precipitacion_mm) FILTER (WHERE nieve_cm > 0) OVER w24 AS eq_24h
              FROM muestras
            WINDOW w12 AS (PARTITION BY celda_id ORDER BY medido_en
                           RANGE BETWEEN interval '11 hours' PRECEDING AND CURRENT ROW),
                   w24 AS (PARTITION BY celda_id ORDER BY medido_en
                           RANGE BETWEEN interval '23 hours' PRECEDING AND CURRENT ROW)
        ),
        agg AS (
            SELECT celda_id,
                   count(*)                                       AS muestras,
                   -- Rol de la señal (v3): si hay una sola fila pronosticada,
                   -- la lectura es un pronostico. Solo una ventana enteramente
                   -- observada puede corroborar a otra fuente.
                   bool_or(es_pronostico)                         AS hay_pronostico,
                   max(mm_12h)                                    AS mm_12h,
                   (array_agg(medido_en ORDER BY mm_12h DESC))[1] AS mm_12h_pico,
                   max(mm_24h)                                    AS mm_24h,
                   (array_agg(medido_en ORDER BY mm_24h DESC))[1] AS mm_24h_pico,
                   max(rafaga_kmh)                                AS rafaga_kmh,
                   max(viento_kmh)                                AS viento_kmh,
                   (array_agg(medido_en ORDER BY rafaga_kmh DESC NULLS LAST))[1] AS rafaga_pico,
                   max(nieve_cm_24h)                                    AS nieve_cm_24h,
                   (array_agg(medido_en ORDER BY nieve_cm_24h DESC))[1] AS nieve_pico,
                   max(coalesce(eq_12h, 0))                       AS nieve_mm_eq_12h,
                   max(coalesce(eq_24h, 0))                       AS nieve_mm_eq_24h
              FROM movil
             WHERE medido_en >= %(desde)s
             GROUP BY celda_id
        )
        SELECT t.tramo_id, c.lat_r, c.lon_r, t.metros, a.*
          FROM tramo_celda_clima t
          JOIN celdas_clima c ON c.id = t.celda_id
          JOIN agg a          ON a.celda_id = t.celda_id
         WHERE t.metros <= %(radio)s
        """,
        {"radio": radio, "desde": desde, "hasta": hasta, "retro": retro},
    )
    numericos = (
        "mm_12h", "mm_24h", "rafaga_kmh", "viento_kmh",
        "nieve_cm_24h", "nieve_mm_eq_12h", "nieve_mm_eq_24h",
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

    La consulta filtra por umbral ANTES de cruzar con `red_vial`: con la niebla
    real de hoy eso deja 6 estaciones de 121, y el `ST_DWithin` sale por indice.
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
               AND visibilidad_m IS NOT NULL
               AND visibilidad_m <= %(umbral)s
               AND medido_en >= %(ahora)s - make_interval(mins => %(vigencia_min)s)
               AND medido_en <= %(ahora)s
             ORDER BY estacion, medido_en DESC
        )
        SELECT DISTINCT ON (r.id)
               r.id AS tramo_id, e.estacion, e.visibilidad_m, e.estado_tiempo,
               e.medido_en, ST_Distance(r.geom, e.geom) AS metros
          FROM red_vial r
          JOIN estaciones e ON ST_DWithin(r.geom, e.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
         ORDER BY r.id, e.visibilidad_m, ST_Distance(r.geom, e.geom)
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


def _leer_subidas_rio(cur, cfg: dict) -> dict[str, dict]:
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
           AND medido_en >= now() - make_interval(hours => %s)
        WINDOW w AS (PARTITION BY codigo_estacion ORDER BY medido_en
                     ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
        """,
        (codigos, horas),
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


def _leer_niveles_sobre_umbral(cur, cfg: dict, prior: dict | None = None) -> dict[int, dict]:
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
                   ORDER BY medido_en DESC
                   LIMIT 1
              ) n ON true
             WHERE e.operador = %(operador)s
               AND e.activa
               AND e.nivel_alerta_cm IS NOT NULL
               AND e.codigo = ANY(%(codigos)s)
               AND n.medido_en >= now() - make_interval(hours => %(frescura)s)
               AND n.nivel_cm >= e.nivel_alerta_cm
        )
        SELECT r.id AS tramo_id, v.codigo, v.nombre, v.rio,
               v.nivel_cm, v.nivel_alerta_cm, v.nivel_evacuacion_cm, v.medido_en,
               ST_Distance(r.geom, v.geom) AS metros,
               extract(epoch FROM (now() - v.medido_en)) / 3600.0 AS horas
          FROM vivo v
          JOIN red_vial r ON ST_DWithin(r.geom, v.geom, %(radio)s)
         WHERE r.geom IS NOT NULL
        """,
        {
            "operador": r.get("operador", "ina"),
            "codigos": codigos,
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
             GROUP BY punto
        ),
        serie AS (
            SELECT p.punto, p.nombre_punto, p.rio, p.geom, p.fecha, p.caudal_m3s,
                   p.caudal_p25_m3s, p.caudal_p75_m3s, p.dias_antelacion, p.emitido_en
              FROM pronostico_caudal p
              JOIN ultima u ON u.punto = p.punto AND u.emitido_en = p.emitido_en
             WHERE NOT p.sospechoso AND p.caudal_m3s IS NOT NULL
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
          JOIN puentes_limitados p
            ON (p.geom IS NOT NULL AND r.geom IS NOT NULL
                AND ST_DWithin(r.geom, p.geom, %s))
            OR (r.km_oficial AND p.km IS NOT NULL AND r.ruta = p.ruta
                AND p.km >= r.km_desde AND p.km < r.km_hasta)
        """,
        (radio,),
    )
    return {f["id"] for f in cur.fetchall()}


def _leer_tasa_base(cur, cfg: dict) -> tuple[dict[int, int], float]:
    """Eventos historicos YA CERRADOS por tramo, y dias de historia disponibles.

    Se cuentan solo los eventos que ya no estan activos: los activos ya aportan
    por su propia senal y contarlos otra vez seria sumar dos veces la misma
    evidencia. Con la historia actual esto da 0 para practicamente todos los
    tramos; el `dias_minimos` del YAML corta antes de que eso importe.
    """
    radio = int(cfg.get("matching", {}).get("radio_geom_m", 2000))
    cur.execute(
        """
        SELECT r.id AS tramo_id, count(DISTINCT e.id) AS n
          FROM events e
          JOIN red_vial r ON ST_DWithin(e.geom, r.geom, %s)
         WHERE e.estado <> 'activo' AND e.geom IS NOT NULL AND r.geom IS NOT NULL
         GROUP BY r.id
        """,
        (radio,),
    )
    por_tramo = {f["tramo_id"]: f["n"] for f in cur.fetchall()}

    cur.execute("SELECT min(primera_vez_visto) AS desde FROM events")
    fila = cur.fetchone()
    if not fila or fila["desde"] is None:
        return por_tramo, 0.0
    dias = (datetime.now(timezone.utc) - fila["desde"]).total_seconds() / 86400.0
    return por_tramo, max(0.0, dias)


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

    avisos: list[str] = []
    for origen, clave in claves:
        if clave not in estado:
            avisos.append(f"{origen}: la fuente '{clave}' no existe en `sources`")
        elif not estado[clave]:
            avisos.append(f"{origen}: la fuente '{clave}' está desactivada")
        elif not corridas.get(clave):
            avisos.append(
                f"{origen}: la fuente '{clave}' está activa pero nunca corrió "
                "(0 corridas reales)"
            )

    for aviso in avisos:
        log.warning("reglas_probabilidad.yaml — %s", aviso)
    if avisos:
        log.warning(
            "%d de %d fuentes declaradas en las reglas no aportan nada: la regla "
            "que las usa cubre menos de lo que aparenta",
            len(avisos), len(claves),
        )
    return avisos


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
    minimo = _ORDEN_ESTADO.get(str(cfg.get("persistir_estado_minimo", "INFO")).upper(), 0)

    resumen: dict = {
        "calculado_en": ahora,
        "ventanas": {},
        "version_reglas": str(cfg.get("version", "0")),
        "dry_run": dry_run,
    }

    with con.cursor() as cur:
        # Antes de calcular nada: avisar si las reglas nombran fuentes que no
        # existen, están desactivadas o nunca corrieron (ver `validar_reglas`).
        resumen["avisos_reglas"] = validar_reglas(cur, cfg)

        eventos = _leer_eventos_activos(cur)
        indice, metricas = matchear_eventos_tramos(cur, cfg)
        resumen["matching"] = metricas
        puentes = _leer_tramos_con_puente(cur, cfg)
        base_por_tramo, dias_historia = _leer_tasa_base(cur, cfg)
        resumen["dias_historia"] = round(dias_historia, 2)
        subidas_por_ruta = _leer_subidas_rio(cur, cfg)
        resumen["estaciones_con_subida"] = len(subidas_por_ruta)
        # Las dos señales del umbral oficial del INA. El prior por estacion se
        # lee UNA vez y se le pasa a las dos lecturas: es un agregado sobre
        # 711.583 filas historicas y calcularlo dos veces no cambia el resultado
        # pero si el tiempo de corrida.
        prior_estaciones = _leer_prior_crecida_estaciones(cur, cfg)
        niveles_umbral = _leer_niveles_sobre_umbral(cur, cfg, prior_estaciones)
        prior_por_tramo = _leer_prior_crecida(cur, cfg, prior_estaciones)
        resumen["estaciones_con_umbral"] = len(prior_estaciones)
        resumen["estaciones_umbral_sospechoso"] = sum(
            1 for p in prior_estaciones.values() if p["umbral_sospechoso"]
        )
        resumen["tramos_sobre_nivel_alerta"] = len(niveles_umbral)
        resumen["tramos_con_prior_crecida"] = len(prior_por_tramo)
        zonas = _leer_zonas_por_tramo(cur)
        # La visibilidad es una OBSERVACION: no depende de la ventana, se lee una
        # sola vez. Quien decide si aplica a cada ventana es `aporte_visibilidad`.
        visibilidad = _leer_visibilidad_por_tramo(cur, cfg, ahora)
        resumen["tramos_con_visibilidad_baja"] = len(visibilidad)

        for ventana in ventanas:
            hasta = ahora + timedelta(hours=ventana)
            clima = _leer_clima_por_tramo(cur, cfg, ahora, hasta)
            crecidas = _leer_crecidas_pronosticadas(cur, cfg, ahora, hasta)

            # Tramos con clima pero SIN region: no se les puede aplicar ningun
            # umbral y la señal no se emite. No es lo mismo que "no hay riesgo",
            # asi que se cuenta y se reporta en vez de desaparecer.
            sin_umbral = sum(
                1 for t in clima if not (zonas.get(t) or {}).get("region")
            )

            candidatos = (
                set(indice) | set(clima) | set(base_por_tramo) | set(crecidas)
                | set(niveles_umbral) | set(prior_por_tramo)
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
            for tramo_id in sorted(candidatos):
                del_tramo = []
                for event_id, metodo in indice.get(tramo_id, []):
                    evento = eventos.get(event_id)
                    if evento is None:
                        continue
                    del_tramo.append(evento | {"metodo_match": metodo})
                amenaza = evaluar_tramo(
                    tramo_id=tramo_id,
                    eventos=del_tramo,
                    clima=clima.get(tramo_id),
                    subida_rio=subidas_por_ruta.get(rutas.get(tramo_id)),
                    tasa_base=(base_por_tramo.get(tramo_id, 0), dias_historia),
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
                    prior_crecida=prior_por_tramo.get(tramo_id),
                )
                if amenaza is not None and _ORDEN_ESTADO[amenaza.estado] >= minimo:
                    amenazas.append(amenaza)

            distribucion = {estado: 0 for estado in ESTADOS}
            for a in amenazas:
                distribucion[a.estado] += 1
            datos = {
                "amenazas": len(amenazas),
                "tramos_evaluados": len(candidatos),
                "distribucion": distribucion,
                "forzadas_por_cierre": sum(1 for a in amenazas if a.forzada_por_cierre),
                "maxima": max((a.probabilidad for a in amenazas), default=0.0),
                "tramos_con_crecida": len(crecidas),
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
                "escritas": 0,
            }
            resumen["ventanas"][ventana] = datos

            if not dry_run:
                datos["escritas"] = _persistir(
                    cur, amenazas, ahora, str(cfg.get("version", "0")), cfg, ventana
                )

    if not dry_run:
        con.commit()
    return resumen


def _ultimas_amenazas(cur, ventana: int) -> dict[int, dict]:
    """Ultima amenaza registrada de cada tramo para esa ventana."""
    cur.execute(
        """
        SELECT DISTINCT ON (tramo_id) tramo_id, estado::text AS estado,
               probabilidad, calculado_en
          FROM amenazas
         WHERE ventana_horas = %s
         ORDER BY tramo_id, calculado_en DESC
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
    sea ambiguo (silencio por "no cambio" vs. silencio por "no corrio").
    """
    if anterior is None:
        return True
    ret = cfg.get("retencion", {})
    if anterior["estado"] != amenaza.estado:
        return True
    delta = abs(float(anterior["probabilidad"]) - amenaza.probabilidad)
    if delta >= float(ret.get("delta_minimo", 0.05)):
        return True
    horas = (ahora - anterior["calculado_en"]).total_seconds() / 3600.0
    return horas >= float(ret.get("heartbeat_horas", 12))


def _persistir(
    cur,
    amenazas: list[Amenaza],
    calculado_en: datetime,
    version: str,
    cfg: dict,
    ventana: int,
) -> int:
    previas = _ultimas_amenazas(cur, ventana)
    escritas = 0
    for a in amenazas:
        if not cambio_significativo(previas.get(a.tramo_id), a, calculado_en, cfg):
            continue
        escritas += 1
        cur.execute(
            """
            INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                                  probabilidad, estado, forzada_por_cierre, senales,
                                  version_reglas)
            VALUES (%s, %s, %s, %s, %s, %s, %s::estado_amenaza, %s, %s::jsonb, %s)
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
                json.dumps(a.senales, default=str),
                version,
            ),
        )
        fila = cur.fetchone()
        if fila is None:
            continue
        amenaza_id = fila["id"]
        for ap in a.aportes:
            cur.execute(
                """
                INSERT INTO amenaza_evidencia (amenaza_id, senal, fenomeno, rol,
                                               event_id, observation_id, aporte,
                                               detalle)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    amenaza_id,
                    ap.senal,
                    ap.fenomeno,
                    ap.rol,
                    ap.event_id,
                    ap.observation_id,
                    round(ap.valor, 3),
                    # `fenomeno` y `rol` van tambien DENTRO del jsonb, no por
                    # duplicar: el tablero lee `detalle` y no la columna, y sin
                    # esto la pantalla no puede explicar por que una amenaza
                    # esta corroborada. Las columnas son para consultar en SQL.
                    json.dumps(
                        ap.detalle | {"fenomeno": ap.fenomeno, "rol": ap.rol},
                        default=str,
                    ),
                ),
            )
    return escritas
