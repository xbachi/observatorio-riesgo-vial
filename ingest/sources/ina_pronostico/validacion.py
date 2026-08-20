"""Validacion del pronostico de nivel del INA contra lo que efectivamente paso.

POR QUE ESTE MODULO EXISTE
--------------------------
La señal `rio_pronostico` esta escrita y APAGADA (`rio_pronostico.habilitada`,
`false` en `config/reglas_probabilidad.yaml`) por una razon declarada: es una
fuente nueva sin corridas reales todavia. Este modulo produce la evidencia con
la que se decide encenderla, y NO decide por si mismo.

QUE SE MIDE Y POR QUE
---------------------
1. Error por horizonte, con su N al lado. Una media sin N no se lee.

2. Tabla de contingencia contra el UMBRAL OFICIAL, que es lo que la señal
   realmente usa. El motor no consume centimetros: consume "cruza alerta,
   si/no". Un pronostico puede tener un error medio bajisimo y aun asi no
   acertar nunca el unico cruce que importaba. Aciertos, falsas alarmas y
   sorpresas van SEPARADOS: un solo porcentaje esconde cual de los dos errores
   se esta cometiendo, y no son intercambiables (una falsa alarma cuesta
   credibilidad, una sorpresa cuesta un camion).

3. Comparacion contra PERSISTENCIA ("dentro de N horas el rio esta donde esta
   ahora"). Es el criterio de decision, no un adorno: un pronostico que no le
   gana a la prediccion trivial no aporta informacion, y encenderlo seria
   agregar ruido con sello oficial.

   La persistencia se calcula con la ultima observacion DISPONIBLE AL MOMENTO
   DE EMITIR (`medido_en <= emitido_en`), nunca con la mas cercana de hoy. Si
   se usara una observacion posterior a la emision, la linea de base estaria
   viendo el futuro y ganaria siempre: seria fuga retrospectiva, el mismo error
   que `NOT es_historico` evita en el motor.

4. Cuantos puntos por corrida son HINDCAST (`valido_en < emitido_en`). No es un
   defecto a arreglar: la consulta del motor
   (`_leer_pronostico_nivel_por_tramo`) filtra `valido_en BETWEEN ahora AND
   hasta`, asi que ya quedan afuera. Se cuenta para dejar por escrito que se
   verifico, porque un lector que vea esas filas en la tabla va a sospechar.

APAREAMIENTO PRONOSTICO-OBSERVACION
-----------------------------------
El pronostico es horario y la observacion tambien, pero no caen exactamente en
el mismo instante. Se aparea contra la observacion mas cercana dentro de
`TOLERANCIA_MIN`; si no hay ninguna, el punto NO se aparea y se cuenta aparte.
Rellenar con la observacion mas cercana sin tope convertiria un hueco de la
serie en un acierto o un error inventado.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

# Ventana maxima entre el instante pronosticado y la observacion con la que se
# lo compara. La serie del INA es horaria: media hora es "el mismo dato".
TOLERANCIA_MIN = 30

# Bins de horizonte, en horas. El corte en 24/48/72 no es arbitrario: es el
# rango donde una decision vial todavia se puede tomar (un corte anunciado a
# 72 h se puede esquivar; uno a 6 h ya no).
BINS = ((0, 24), (24, 48), (48, 72), (72, 10_000))

UNIDADES_METRO = ("m", "metros", "meter", "meters")

# Fraccion minima de la parte YA TRANSCURRIDA de la ventana que tiene que estar
# observada para clasificar una corrida. Con menos que esto el pico observado
# puede estar escondido en un hueco, y un "no cruzo" seria una ausencia
# disfrazada de dato.
COBERTURA_MIN = 0.8

# Largo minimo del tramo verificado. Clasificar una corrida contra las dos
# primeras horas de su ventana no dice nada: el rio todavia esta donde estaba.
MIN_HORAS_VERIFICADAS = 24


@dataclass
class Bin:
    """Error del pronostico y de la persistencia en un rango de horizonte."""

    desde_h: int
    hasta_h: int
    n: int = 0
    suma_abs_prono: float = 0.0
    suma_sesgo_prono: float = 0.0
    n_persistencia: int = 0
    suma_abs_persist: float = 0.0
    # Error del pronostico SOLO en los puntos donde tambien hay persistencia.
    # Sin esto, `mejora_pct` compararia dos muestras distintas.
    suma_abs_prono_pareado: float = 0.0

    @property
    def eam_prono_cm(self) -> float | None:
        """Error absoluto medio, en cm."""
        return self.suma_abs_prono / self.n if self.n else None

    @property
    def sesgo_prono_cm(self) -> float | None:
        """Sesgo medio (positivo = el pronostico sobreestima), en cm."""
        return self.suma_sesgo_prono / self.n if self.n else None

    @property
    def eam_persist_cm(self) -> float | None:
        return self.suma_abs_persist / self.n_persistencia if self.n_persistencia else None

    @property
    def mejora_pct(self) -> float | None:
        """Cuanto mejor que la persistencia, en %. Negativo = es PEOR.

        Se calcula solo sobre los puntos que tienen las dos cosas, asi que
        `n_persistencia` puede ser menor que `n` y las dos medias de arriba no
        son comparables entre si. Esta si.
        """
        if not self.n_persistencia or not self.suma_abs_persist:
            return None
        # Recalculado sobre el subconjunto apareado: ver `_acumular`.
        eam_p = self.suma_abs_persist / self.n_persistencia
        eam_f = self.suma_abs_prono_pareado / self.n_persistencia
        if eam_p == 0:
            return None
        return 100.0 * (eam_p - eam_f) / eam_p


@dataclass
class Contingencia:
    """Cruce del umbral: lo que el pronostico dijo contra lo que paso."""

    aciertos: int = 0          # dijo que cruza y cruzo
    falsas_alarmas: int = 0    # dijo que cruza y no cruzo
    sorpresas: int = 0         # no lo dijo y cruzo
    correctos_negativos: int = 0
    casos: list[dict] = field(default_factory=list)

    @property
    def n(self) -> int:
        return self.aciertos + self.falsas_alarmas + self.sorpresas + self.correctos_negativos

    @property
    def eventos_observados(self) -> int:
        return self.aciertos + self.sorpresas


@dataclass
class Resultado:
    desde: datetime
    hasta: datetime
    corridas: int = 0
    series: int = 0
    estaciones: int = 0
    puntos: int = 0
    puntos_hindcast: int = 0
    puntos_futuros: int = 0
    puntos_sin_observacion: int = 0
    puntos_unidad_desconocida: int = 0
    corridas_pendientes: int = 0
    corridas_mal_cubiertas: int = 0
    bins: list[Bin] = field(default_factory=list)
    contingencia: Contingencia = field(default_factory=Contingencia)


SQL_PUNTOS = """
    SELECT p.serie_id, p.estacion, p.valor, p.unidad, p.valido_en, p.emitido_en,
           e.nombre, e.nivel_alerta_cm
      FROM pronostico_nivel p
      JOIN estaciones_hidro e
        ON e.operador = 'ina' AND e.codigo = p.estacion
     WHERE p.emitido_en >= %(desde)s AND p.emitido_en <= %(hasta)s
     ORDER BY p.serie_id, p.emitido_en, p.valido_en
"""

# Observaciones de las mismas estaciones en el rango util, en una sola pasada.
# `NOT es_historico`: la carga historica es serie validada a posteriori y
# compararse contra ella no seria el mismo ejercicio.
SQL_OBS = """
    SELECT e.codigo, n.medido_en, n.nivel_cm
      FROM niveles_rio n
      JOIN estaciones_hidro e
        ON e.operador = 'ina' AND n.codigo_estacion = 'ina:' || e.codigo
     WHERE NOT n.es_historico
       AND n.nivel_cm IS NOT NULL
       AND n.medido_en >= %(desde)s - interval '2 days'
       AND n.medido_en <= %(hasta)s + interval '15 days'
     ORDER BY e.codigo, n.medido_en
"""


def _observacion_mas_cercana(serie: list[tuple[datetime, float]], t: datetime):
    """Observacion a menos de `TOLERANCIA_MIN` de `t`, o None.

    `serie` viene ordenada por tiempo. Busqueda lineal a proposito: son pocas
    estaciones y pocos dias, y un bisect aca solo agregaria una forma mas de
    equivocarse.
    """
    mejor = None
    mejor_delta = timedelta(minutes=TOLERANCIA_MIN)
    for momento, valor in serie:
        delta = abs(momento - t)
        if delta <= mejor_delta:
            mejor_delta = delta
            mejor = valor
        elif momento > t and mejor is not None:
            break
    return mejor


def _ultima_observacion_hasta(serie: list[tuple[datetime, float]], t: datetime):
    """Ultima observacion con `medido_en <= t`. La base de la persistencia.

    El tope es lo que evita la fuga: al validar una corrida emitida el 15 no se
    puede usar lo que se midio el 16.
    """
    ultima = None
    for momento, valor in serie:
        if momento > t:
            break
        ultima = valor
    return ultima


def validar(cur, desde: datetime, hasta: datetime) -> Resultado:
    """Compara cada corrida de `pronostico_nivel` contra `niveles_rio`."""
    res = Resultado(desde=desde, hasta=hasta)

    cur.execute(SQL_OBS, {"desde": desde, "hasta": hasta})
    obs: dict[str, list[tuple[datetime, float]]] = {}
    for f in cur.fetchall():
        obs.setdefault(str(f["codigo"]), []).append((f["medido_en"], float(f["nivel_cm"])))

    cur.execute(SQL_PUNTOS, {"desde": desde, "hasta": hasta})
    filas = cur.fetchall()

    res.bins = [Bin(a, b) for a, b in BINS]
    corridas: set[tuple] = set()
    series: set = set()
    estaciones: set = set()

    # (serie_id, emitido_en) -> datos para la contingencia de esa corrida
    por_corrida: dict[tuple, dict] = {}

    for f in filas:
        serie_id, codigo = f["serie_id"], str(f["estacion"])
        emitido_en, valido_en = f["emitido_en"], f["valido_en"]
        corridas.add((serie_id, emitido_en))
        series.add(serie_id)
        estaciones.add(codigo)
        res.puntos += 1

        unidad = (f["unidad"] or "m").strip().lower()
        if unidad not in UNIDADES_METRO:
            # Misma decision que el motor: no se inventa un factor.
            res.puntos_unidad_desconocida += 1
            continue
        valor_cm = float(f["valor"]) * 100.0

        if valido_en < emitido_en:
            res.puntos_hindcast += 1
            continue

        serie_obs = obs.get(codigo, [])
        observado = _observacion_mas_cercana(serie_obs, valido_en)
        if observado is None:
            # Un instante posterior a la ultima observacion de esa estacion no
            # es un hueco: es futuro. Contarlos juntos haria parecer rota una
            # serie que simplemente todavia no llego.
            ultima = serie_obs[-1][0] if serie_obs else None
            if ultima is None or valido_en > ultima:
                res.puntos_futuros += 1
            else:
                res.puntos_sin_observacion += 1
        else:
            horizonte_h = (valido_en - emitido_en).total_seconds() / 3600.0
            base = _ultima_observacion_hasta(serie_obs, emitido_en)
            _acumular(res.bins, horizonte_h, valor_cm, observado, base)

        clave = (serie_id, emitido_en)
        c = por_corrida.setdefault(clave, {
            "codigo": codigo,
            "nombre": f["nombre"],
            "alerta": float(f["nivel_alerta_cm"]),
            "emitido_en": emitido_en,
            "pico_prono_cm": None,
            "pico_obs_cm": None,
            "puntos": 0,
            "verificados": 0,
            "transcurridos": 0,
            "ver_desde": None,
            "ver_hasta": None,
            "ultima_obs": None,
            "hasta": valido_en,
        })
        c["puntos"] += 1
        c["hasta"] = max(c["hasta"], valido_en)
        c["ultima_obs"] = serie_obs[-1][0] if serie_obs else None
        # EL PICO PRONOSTICADO SE ACUMULA SOLO SOBRE PUNTOS VERIFICADOS.
        #
        # Medido el 2026-08-20 y por eso esta escrito asi: tomar el pico de
        # TODA la ventana pronosticada y compararlo contra el pico observado
        # de la parte que YA TRANSCURRIO fabrica falsas alarmas. La corrida de
        # Zarate emitida el 19/08 18:00 pronostica 233 cm para dentro de dos
        # dias; contra las pocas horas ya medidas (119 cm) parece un error de
        # 114 cm, cuando en realidad todavia no paso nada de lo que anuncio.
        # Se compara ventana contra ventana o no se compara. Como los
        # horizontes llegan a 14 dias y la serie de pronosticos tiene pocos
        # dias, NINGUNA ventana transcurre entera todavia: esperar a que
        # termine dejaria la contingencia vacia para siempre. Lo correcto es
        # TRUNCAR LAS DOS SERIES al tramo ya observado -- el pico
        # pronosticado se acumula solo sobre los puntos que tienen
        # observacion, igual que el observado.
        if observado is not None:
            c["verificados"] += 1
            if c["pico_prono_cm"] is None or valor_cm > c["pico_prono_cm"]:
                c["pico_prono_cm"] = valor_cm
            if c["pico_obs_cm"] is None or observado > c["pico_obs_cm"]:
                c["pico_obs_cm"] = observado
            c["ver_desde"] = min(c.get("ver_desde") or valido_en, valido_en)
            c["ver_hasta"] = max(c.get("ver_hasta") or valido_en, valido_en)
        if c["ultima_obs"] is not None and valido_en <= c["ultima_obs"]:
            c["transcurridos"] += 1

    res.corridas = len(corridas)
    res.series = len(series)
    res.estaciones = len(estaciones)
    _contingencia(res, por_corrida)
    return res


def _acumular(bins: list[Bin], horizonte_h: float, prono_cm: float,
              obs_cm: float, base_cm: float | None) -> None:
    for b in bins:
        if b.desde_h <= horizonte_h < b.hasta_h:
            err = prono_cm - obs_cm
            b.n += 1
            b.suma_abs_prono += abs(err)
            b.suma_sesgo_prono += err
            if base_cm is not None:
                b.n_persistencia += 1
                b.suma_abs_persist += abs(base_cm - obs_cm)
                b.suma_abs_prono_pareado += abs(err)
            return


def _contingencia(res: Resultado, por_corrida: dict[tuple, dict]) -> None:
    """2x2 sobre el cruce del umbral, una fila por corrida y estacion.

    Solo entran las corridas ENTERAMENTE transcurridas y observadas. Dos
    razones distintas, las dos medidas:

    - sin observacion no hay verdad contra la cual clasificar, y contarlo como
      "no cruzo" convertiria un hueco de la serie en un correcto negativo;
    - una ventana a medio transcurrir subestima el observado y sobrestima las
      falsas alarmas (ver el comentario largo en `validar`), asi que se compara
      el tramo TRUNCADO: los dos picos sobre los mismos instantes.

    Y se exige que ese tramo dure al menos `MIN_HORAS_VERIFICADAS` y este
    cubierto en al menos `COBERTURA_MIN`.
    """
    for datos in por_corrida.values():
        if datos["pico_obs_cm"] is None or datos["pico_prono_cm"] is None:
            res.corridas_pendientes += 1
            continue
        horas = 0.0
        if datos["ver_desde"] and datos["ver_hasta"]:
            horas = (datos["ver_hasta"] - datos["ver_desde"]).total_seconds() / 3600.0
        if horas < MIN_HORAS_VERIFICADAS:
            # Tramo verificado demasiado corto para decir nada.
            res.corridas_pendientes += 1
            continue
        cobertura = (
            datos["verificados"] / datos["transcurridos"] if datos["transcurridos"] else 0.0
        )
        if cobertura < COBERTURA_MIN:
            # La ventana transcurrio pero la serie observada tiene demasiados
            # huecos: el pico observado podria estar justo en uno de ellos, y
            # entonces "no cruzo" no seria una observacion sino una ausencia.
            res.corridas_mal_cubiertas += 1
            continue
        datos["horas_verificadas"] = round(horas, 1)
        dijo = datos["pico_prono_cm"] >= datos["alerta"]
        paso = datos["pico_obs_cm"] >= datos["alerta"]
        c = res.contingencia
        if dijo and paso:
            c.aciertos += 1
        elif dijo and not paso:
            c.falsas_alarmas += 1
        elif not dijo and paso:
            c.sorpresas += 1
        else:
            c.correctos_negativos += 1
        if dijo or paso:
            c.casos.append({
                "estacion": datos["nombre"],
                "emitido_en": datos["emitido_en"],
                "horas_verificadas": datos.get("horas_verificadas"),
                "alerta_cm": datos["alerta"],
                "pico_prono_cm": round(datos["pico_prono_cm"], 1),
                "pico_obs_cm": round(datos["pico_obs_cm"], 1),
                "dijo": dijo,
                "paso": paso,
            })
