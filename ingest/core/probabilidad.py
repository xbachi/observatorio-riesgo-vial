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

log = logging.getLogger(__name__)

DIR_CONFIG = Path(__file__).resolve().parents[1] / "config"
RUTA_REGLAS = DIR_CONFIG / "reglas_probabilidad.yaml"
RUTA_ESTACIONES = DIR_CONFIG / "estaciones_hidro.yaml"

ESTADOS = ("INFO", "WATCH", "WARNING", "CRITICAL")
_ORDEN_ESTADO = {estado: i for i, estado in enumerate(ESTADOS)}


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
    """Lo que una senal le suma a un tramo, con su rastro hasta el origen."""

    senal: str
    valor: float
    detalle: dict = field(default_factory=dict)
    event_id: int | None = None
    observation_id: int | None = None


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

    @property
    def senales(self) -> dict:
        """Desglose {senal: {aporte, veces, ...}} para la columna jsonb."""
        agrupado: dict[str, dict] = {}
        for ap in self.aportes:
            item = agrupado.setdefault(ap.senal, {"aporte": 0.0, "veces": 0, "detalles": []})
            item["veces"] += 1
            item["detalles"].append(ap.detalle | {"aporte": round(ap.valor, 4)})
        for nombre, item in agrupado.items():
            valores = [d["aporte"] for d in item["detalles"]]
            item["aporte"] = round(combinar_noisy_or(valores), 4)
        return agrupado


def combinar_noisy_or(valores: list[float]) -> float:
    """P(al menos una senal corta el tramo) suponiendolas independientes.

    Noisy-OR y no suma ni maximo: la suma se pasa de 1 con tres senales flojas y
    el maximo ignora la acumulacion (tres indicios distintos apuntando al mismo
    tramo dicen mas que uno solo). La independencia es una simplificacion
    conocida y optimista: una alerta de viento del SMN y una rafaga de
    Open-Meteo sobre el mismo punto NO son independientes y el resultado queda
    algo inflado. Corregirlo requiere datos que hoy no existen.
    """
    complemento = 1.0
    for valor in valores:
        acotado = max(0.0, min(1.0, float(valor)))
        complemento *= 1.0 - acotado
    return 1.0 - complemento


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

    clave_smn = smn.get("fuente", "smn_alertas")
    if clave_smn in fuentes:
        severidad = evento.get("severidad") or ""
        peso = float(
            (smn.get("peso_por_severidad") or {}).get(
                severidad, smn.get("peso_por_defecto", 0.1)
            )
        )
        senal = "alerta_smn"
    else:
        peso = float((ev.get("peso_por_tipo") or {}).get(tipo, ev.get("peso_por_defecto", 0.05)))
        senal = f"evento_{tipo}"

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
    f_nat = float((ev.get("factor_naturaleza") or {}).get(naturaleza, 1.0))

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
    )


def aportes_clima(clima: dict | None, cfg: dict) -> list[Aporte]:
    """Lluvia acumulada, rafaga maxima y nieve del punto de clima mas cercano."""
    if not clima:
        return []
    c = cfg.get("clima", {})
    salida: list[Aporte] = []

    lluvia = c.get("lluvia", {})
    valor = rampa(
        clima.get("precipitacion_mm"),
        float(lluvia.get("mm_min", 15)),
        float(lluvia.get("mm_max", 60)),
        float(lluvia.get("peso_max", 0.35)),
    )
    if valor > 0:
        salida.append(
            Aporte(
                "clima_lluvia",
                valor,
                {
                    "precipitacion_mm": round(float(clima["precipitacion_mm"]), 2),
                    "punto": clima.get("punto"),
                    "distancia_km": clima.get("distancia_km"),
                    "muestras": clima.get("muestras"),
                },
            )
        )

    rafaga = c.get("rafaga", {})
    valor = rampa(
        clima.get("rafaga_kmh"),
        float(rafaga.get("kmh_min", 60)),
        float(rafaga.get("kmh_max", 110)),
        float(rafaga.get("peso_max", 0.25)),
    )
    if valor > 0:
        salida.append(
            Aporte(
                "clima_rafaga",
                valor,
                {
                    "rafaga_kmh": round(float(clima["rafaga_kmh"]), 1),
                    "punto": clima.get("punto"),
                    "distancia_km": clima.get("distancia_km"),
                },
            )
        )

    nieve = c.get("nieve", {})
    valor = rampa(
        clima.get("nieve_cm"),
        float(nieve.get("cm_min", 2)),
        float(nieve.get("cm_max", 15)),
        float(nieve.get("peso_max", 0.45)),
    )
    if valor > 0:
        salida.append(
            Aporte(
                "clima_nieve",
                valor,
                {
                    "nieve_cm": round(float(clima["nieve_cm"]), 1),
                    "punto": clima.get("punto"),
                    "distancia_km": clima.get("distancia_km"),
                },
            )
        )
    return salida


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
    return Aporte("rio", valor, dict(subida))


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
    return Aporte("caudal", valor, dict(crecida) | {"factor_dispersion": round(factor, 4)})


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
    combinado = combinar_noisy_or([a.valor for a in afectados])
    if combinado > tope > 0:
        escala = tope / combinado
        for ap in afectados:
            ap.valor *= escala
            ap.detalle["escalado_por_tope_puente"] = round(escala, 4)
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
        return Amenaza(
            tramo_id=tramo_id,
            ventana_horas=ventana_horas,
            desde=desde,
            hasta=hasta,
            probabilidad=float(cc.get("probabilidad", 1.0)),
            estado="CRITICAL",
            forzada_por_cierre=True,
            aportes=aportes,
        )

    aportes: list[Aporte] = []
    for evento in eventos:
        ap = aporte_evento(evento, desde, hasta, cfg, ahora, ruta_tramo)
        if ap is not None and ap.valor > 0:
            aportes.append(ap)
    aportes.extend(aportes_clima(clima, cfg))
    ap_rio = aporte_rio(subida_rio, ventana_horas, cfg)
    if ap_rio is not None:
        aportes.append(ap_rio)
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

    probabilidad = min(
        float(cfg.get("tope_probabilidad", 0.99)),
        combinar_noisy_or([a.valor for a in aportes]),
    )
    return Amenaza(
        tramo_id=tramo_id,
        ventana_horas=ventana_horas,
        desde=desde,
        hasta=hasta,
        probabilidad=round(probabilidad, 3),
        estado=estado_por_probabilidad(probabilidad, cfg),
        forzada_por_cierre=False,
        aportes=aportes,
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
    """Punto de clima mas cercano a cada tramo, acumulado en la ventana.

    Para cada (punto, hora) se toma la emision MAS RECIENTE: desde la migracion
    025 conviven la prediccion y la observacion de la misma hora, y sumarlas
    duplicaria la precipitacion.
    """
    radio = int(cfg.get("matching", {}).get("radio_weather_m", 30000))
    cur.execute(
        """
        WITH puntos AS (
            SELECT DISTINCT lat_r, lon_r,
                   ST_SetSRID(ST_MakePoint(lon_r::float8, lat_r::float8), 4326)::geography AS g
              FROM weather_samples
        ),
        cercano AS (
            SELECT DISTINCT ON (r.id)
                   r.id AS tramo_id, p.lat_r, p.lon_r,
                   ST_Distance(r.geom, p.g) AS metros
              FROM red_vial r
              JOIN puntos p ON ST_DWithin(r.geom, p.g, %(radio)s)
             ORDER BY r.id, ST_Distance(r.geom, p.g)
        ),
        muestras AS (
            SELECT DISTINCT ON (lat_r, lon_r, medido_en)
                   lat_r, lon_r, medido_en, precipitacion_mm, rafaga_kmh, nieve_cm
              FROM weather_samples
             WHERE medido_en >= %(desde)s AND medido_en < %(hasta)s
             ORDER BY lat_r, lon_r, medido_en, emitido_en DESC
        )
        SELECT c.tramo_id, c.lat_r, c.lon_r, c.metros,
               sum(m.precipitacion_mm) AS precipitacion_mm,
               max(m.rafaga_kmh)       AS rafaga_kmh,
               max(m.nieve_cm)         AS nieve_cm,
               count(*)                AS muestras
          FROM cercano c
          JOIN muestras m ON m.lat_r = c.lat_r AND m.lon_r = c.lon_r
         GROUP BY c.tramo_id, c.lat_r, c.lon_r, c.metros
        """,
        {"radio": radio, "desde": desde, "hasta": hasta},
    )
    salida = {}
    for f in cur.fetchall():
        salida[f["tramo_id"]] = {
            "punto": f"{f['lat_r']},{f['lon_r']}",
            "distancia_km": round(float(f["metros"]) / 1000.0, 2),
            "precipitacion_mm": float(f["precipitacion_mm"]) if f["precipitacion_mm"] is not None else None,
            "rafaga_kmh": float(f["rafaga_kmh"]) if f["rafaga_kmh"] is not None else None,
            "nieve_cm": float(f["nieve_cm"]) if f["nieve_cm"] is not None else None,
            "muestras": f["muestras"],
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
        eventos = _leer_eventos_activos(cur)
        indice, metricas = matchear_eventos_tramos(cur, cfg)
        resumen["matching"] = metricas
        puentes = _leer_tramos_con_puente(cur, cfg)
        base_por_tramo, dias_historia = _leer_tasa_base(cur, cfg)
        resumen["dias_historia"] = round(dias_historia, 2)
        subidas_por_ruta = _leer_subidas_rio(cur, cfg)
        resumen["estaciones_con_subida"] = len(subidas_por_ruta)

        for ventana in ventanas:
            hasta = ahora + timedelta(hours=ventana)
            clima = _leer_clima_por_tramo(cur, cfg, ahora, hasta)
            crecidas = _leer_crecidas_pronosticadas(cur, cfg, ahora, hasta)

            candidatos = set(indice) | set(clima) | set(base_por_tramo) | set(crecidas)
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
                INSERT INTO amenaza_evidencia (amenaza_id, senal, event_id,
                                               observation_id, aporte, detalle)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    amenaza_id,
                    ap.senal,
                    ap.event_id,
                    ap.observation_id,
                    round(ap.valor, 3),
                    json.dumps(ap.detalle, default=str),
                ),
            )
    return escritas
