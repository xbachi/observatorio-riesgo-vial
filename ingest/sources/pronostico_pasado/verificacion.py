"""¿Acierta el pronóstico? Verificación contra pluviómetros reales.

QUÉ CONTESTA, Y QUÉ NO
======================
Contesta si el **pronóstico del tiempo** acierta: cuánta lluvia dijo que iba a
caer y cuánta midió un instrumento en el suelo, por día de anticipo.

**No** contesta si el motor acierta. Que llueva 30 mm y que la RN9 quede
intransitable son dos hechos distintos; el segundo lo mide `core/backtest.py` y
hoy no es calculable (faltan días de historia y nadie firmó completitud del
corpus). Esto es la mitad **previa**: si el pronóstico no sirve, nada de lo que
se construya encima puede servir — y si sirve, el error que quede es del motor.

Por eso esta verificación existe aparte: **no depende de la verdad de campo
vial**, así que se puede correr hoy.

CONTRA QUÉ SE COMPARA
=====================
Contra `weather_samples` de estación real (`estacion IS NOT NULL`): los
pluviómetros del INA y las estaciones del OHMC. **No** contra el análisis del
propio modelo, que sería el modelo calificándose a sí mismo.

La diaria del INA cierra a las **09:00 ART** y acumula las 24 h previas (ver
`sources/ina/pluviometros.py`), así que el pronóstico se acumula sobre la MISMA
ventana que cierra en ese instante. Comparar un acumulado de calendario contra
uno de 09:00 a 09:00 mezcla dos días distintos y ensucia el resultado sin que se
note.

LAS MÉTRICAS, Y POR QUÉ NO ALCANZA CON EL ERROR MEDIO
=====================================================
El error medio en mm dice poco para decidir un despacho: casi todos los días son
de 0 mm, así que un modelo que pronostique "nunca llueve" tiene error medio
bajísimo y es inútil. Lo que importa es el comportamiento **en el umbral**:

  * **POD** (probability of detection) — de las veces que llovió por encima del
    umbral, cuántas se habían pronosticado. Es el recall del pronóstico.
  * **FAR** (false alarm ratio) — de las veces que se pronosticó por encima del
    umbral, cuántas no ocurrieron. Es lo que quema la confianza del despachador.
  * **CSI** (critical success index) — aciertos / (aciertos + fallos + falsas
    alarmas). Ignora los negativos correctos, que en lluvia son la abrumadora
    mayoría y harían que cualquier cosa parezca buena.
  * **Sesgo de frecuencia** — cuántas veces avisó dividido cuántas veces pasó.
    >1 es un modelo que exagera, <1 uno que se queda corto.

Los cuatro se publican **por día de anticipo**, nunca agregados: un pronóstico
que sirve a 24 h y no a 5 días es un resultado, no un promedio.

MÍNIMOS
=======
Se publica igual, pero se marca `suficiente=False` por debajo de 30 casos
positivos observados: con menos, POD y FAR son dos o tres episodios y no una
tasa. Mismo criterio que `IMPACTOS_MINIMOS` en `core/backtest.py`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from core.db import obtener_conexion

log = logging.getLogger(__name__)

# Umbral por defecto, en mm/24 h. 10 mm es el orden del umbral amarillo de lluvia
# del SMN en varias de sus regiones, pero acá NO se usa como umbral oficial: es
# un corte de verificación y se mueve con `--umbral`. Que el número se parezca no
# lo vuelve el umbral del organismo.
UMBRAL_MM = 10.0

# Por debajo de esto, POD y FAR son episodios sueltos y no tasas.
CASOS_MINIMOS = 30

# QUE FUENTES SE PUEDEN USAR COMO OBSERVACION, Y POR QUE NO CUALQUIERA
# ====================================================================
# Esta verificación acumula el PRONÓSTICO sobre 24 h y lo compara contra UNA
# fila de `weather_samples`. Eso sólo es correcto si esa fila ya es un acumulado
# de 24 h.
#
# `weather_samples.precipitacion_mm` no tiene columna de período: en toda la
# tabla es el acumulado de una hora, salvo en las series que la fuente declara
# de otro período con su propio `fuente` (ver el docstring de
# `sources/ina/pluviometros.py`). Así que comparar contra `ohmc` o contra
# `ina-pluviometro` —las dos horarias— pondría 1 h de lluvia medida contra 24 h
# de lluvia pronosticada, y el resultado sería un pronóstico que "exagera"
# siempre, por 24 veces, sin que nada lo delate.
#
# Medido 2026-08-21: `ohmc` tiene 11.597 filas en 180 días y NINGUNA llega a
# 5 mm, justamente porque son horarias. Con el umbral de 10 mm/24 h daría POD
# indefinido y FAR = 1 para todo, y eso se leería como "el pronóstico no sirve".
#
# Por eso hay una lista blanca y no un `--observacion` libre: una comparación
# mal alineada es peor que ninguna.
ACUMULADO_24H: dict[str, str] = {
    "ina-pluviometro-diario": "pluviómetros del INA, 09:00 → 09:00 ART",
}

HORARIAS = ("ohmc", "ina-pluviometro", "smn-tiepre", "open-meteo", "era5")


class ObservacionNoComparable(ValueError):
    """La fuente pedida no publica acumulados de 24 h."""

SQL_PARES = """
WITH obs AS (
    SELECT lat_r, lon_r, estacion, medido_en AS cierre,
           sum(precipitacion_mm) AS mm
      FROM weather_samples
     WHERE NOT es_pronostico
       AND estacion IS NOT NULL
       AND precipitacion_mm IS NOT NULL
       AND fuente = %(fuente_obs)s
       AND medido_en >= %(desde)s
       AND medido_en < %(hasta)s
     GROUP BY 1, 2, 3, 4
),
pron AS (
    -- El acumulado pronosticado sobre LA MISMA ventana de 24 h que cierra en
    -- `cierre`.
    --
    -- El join va por `lat_pedida`/`lon_pedida` y NO por `lat`/`lon`: todo
    -- endpoint de Open-Meteo devuelve el punto de la grilla DEL MODELO, no el
    -- que se pidió (migración 128). Unir por la coordenada de la respuesta da
    -- CERO pares, y un cero por join fallido se ve exactamente igual que un
    -- pronóstico sin destreza. Pasó de verdad la primera vez que corrió esto.
    SELECT o.lat_r, o.lon_r, o.estacion, o.cierre, o.mm AS observado,
           p.dias_de_anticipo,
           sum(p.valor) AS pronosticado
      FROM obs o
      JOIN pronostico_pasado p
        ON round(p.lat_pedida::numeric, 4) = o.lat_r
       AND round(p.lon_pedida::numeric, 4) = o.lon_r
       AND p.variable = 'precipitation'
       AND p.medido_en >  o.cierre - interval '24 hours'
       AND p.medido_en <= o.cierre
     GROUP BY 1, 2, 3, 4, 5, 6
    -- Ventana completa o no se compara: 23 horas de pronóstico contra 24 de
    -- pluviómetro subestima siempre, y el sesgo que eso mete no se ve.
    HAVING count(*) = 24
)
SELECT dias_de_anticipo, observado, pronosticado FROM pron
"""


@dataclass
class Tabla:
    """Tabla de contingencia de un día de anticipo."""

    dias_de_anticipo: int
    aciertos: int = 0        # pronosticó >= umbral y ocurrió
    falsas_alarmas: int = 0  # pronosticó >= umbral y no ocurrió
    fallos: int = 0          # no pronosticó y ocurrió
    correctos: int = 0       # no pronosticó y no ocurrió
    error_abs: float = 0.0
    sesgo_mm: float = 0.0
    n: int = 0

    @property
    def observados(self) -> int:
        return self.aciertos + self.fallos

    @property
    def avisados(self) -> int:
        return self.aciertos + self.falsas_alarmas

    @property
    def pod(self) -> float | None:
        return self.aciertos / self.observados if self.observados else None

    @property
    def far(self) -> float | None:
        return self.falsas_alarmas / self.avisados if self.avisados else None

    @property
    def csi(self) -> float | None:
        den = self.aciertos + self.fallos + self.falsas_alarmas
        return self.aciertos / den if den else None

    @property
    def sesgo_frecuencia(self) -> float | None:
        return self.avisados / self.observados if self.observados else None

    @property
    def mae(self) -> float | None:
        return self.error_abs / self.n if self.n else None

    @property
    def sesgo_medio_mm(self) -> float | None:
        return self.sesgo_mm / self.n if self.n else None

    @property
    def suficiente(self) -> bool:
        """`False` no invalida los números: dice que todavía no son tasas."""
        return self.observados >= CASOS_MINIMOS


@dataclass
class Resultado:
    desde: date | None = None
    hasta: date | None = None
    umbral_mm: float = UMBRAL_MM
    fuente_observacion: str = ""
    pares: int = 0
    tablas: list[Tabla] = field(default_factory=list)

    @property
    def suficiente(self) -> bool:
        return any(t.suficiente for t in self.tablas)


def verificar(
    desde: date,
    hasta: date,
    *,
    umbral_mm: float = UMBRAL_MM,
    fuente_observacion: str = "ina-pluviometro-diario",
) -> Resultado:
    """Compara el pronóstico contra el instrumento, por día de anticipo."""
    if fuente_observacion not in ACUMULADO_24H:
        detalle = ("es una serie HORARIA: cada fila es 1 h de lluvia, y esto "
                   "compara contra 24 h de pronóstico"
                   if fuente_observacion in HORARIAS
                   else "no está en la lista de series de acumulado diario")
        raise ObservacionNoComparable(
            f"`{fuente_observacion}` {detalle}. Comparables hoy: "
            f"{', '.join(sorted(ACUMULADO_24H))}. Ver el encabezado de "
            "sources/pronostico_pasado/verificacion.py."
        )

    res = Resultado(desde=desde, hasta=hasta, umbral_mm=umbral_mm,
                    fuente_observacion=fuente_observacion)
    por_anticipo: dict[int, Tabla] = {}

    with obtener_conexion() as con, con.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '300s'")
        cur.execute(SQL_PARES, {"desde": desde, "hasta": hasta,
                                "fuente_obs": fuente_observacion})
        for fila in cur.fetchall():
            a = int(fila["dias_de_anticipo"])
            obs = float(fila["observado"])
            pro = float(fila["pronosticado"])
            t = por_anticipo.setdefault(a, Tabla(dias_de_anticipo=a))
            t.n += 1
            t.error_abs += abs(pro - obs)
            t.sesgo_mm += pro - obs
            if pro >= umbral_mm and obs >= umbral_mm:
                t.aciertos += 1
            elif pro >= umbral_mm:
                t.falsas_alarmas += 1
            elif obs >= umbral_mm:
                t.fallos += 1
            else:
                t.correctos += 1
            res.pares += 1

    res.tablas = [por_anticipo[k] for k in sorted(por_anticipo)]
    return res


def _fmt(valor, patron="{:.2f}") -> str:
    return "-" if valor is None else patron.format(valor)


def imprimir(res: Resultado) -> None:
    print(f"verificación del pronóstico contra {res.fuente_observacion} — "
          f"{res.desde} .. {res.hasta} — umbral {res.umbral_mm:g} mm/24 h")
    print(f"pares comparables: {res.pares:,}")
    if not res.tablas:
        print("  sin pares: falta backfill "
              "(`cli.py pronostico-pasado cargar --en-estaciones`) o no hay "
              "observación de estación en el rango")
        return
    print()
    print(f"  {'antic':>5} {'casos':>7} {'llovió':>7} {'avisó':>6} "
          f"{'POD':>6} {'FAR':>6} {'CSI':>6} {'sesgo':>6} {'MAE mm':>7} {'sesgo mm':>9}")
    for t in res.tablas:
        marca = "" if t.suficiente else "  <- pocos casos"
        etiqueta = "mejor" if t.dias_de_anticipo == 0 else f"{t.dias_de_anticipo} d"
        print(f"  {etiqueta:>5} {t.n:>7,} {t.observados:>7} {t.avisados:>6} "
              f"{_fmt(t.pod):>6} {_fmt(t.far):>6} {_fmt(t.csi):>6} "
              f"{_fmt(t.sesgo_frecuencia):>6} {_fmt(t.mae):>7} "
              f"{_fmt(t.sesgo_medio_mm, '{:+.2f}'):>9}{marca}")
    print()
    print("  POD   = de lo que pasó, cuánto se había pronosticado (más alto, mejor)")
    print("  FAR   = de lo que se avisó, cuánto NO pasó (más bajo, mejor)")
    print("  CSI   = aciertos / (aciertos + fallos + falsas alarmas); ignora los")
    print("          negativos correctos, que en lluvia son casi todo")
    print("  sesgo = veces que avisó / veces que pasó (>1 exagera, <1 se queda corto)")
    print("  'mejor' = la mejor estimación para esa hora, NO un pronóstico: es la")
    print("          vara, y su error contra el pluviómetro es el piso de todo")
    if not res.suficiente:
        print()
        print(f"  AVISO: ningún anticipo llega a {CASOS_MINIMOS} casos observados por")
        print("    encima del umbral. Estos números describen episodios sueltos, no")
        print("    tasas. No los uses para decidir: bajá el umbral o ampliá el rango.")


__all__ = ["ACUMULADO_24H", "CASOS_MINIMOS", "HORARIAS", "ObservacionNoComparable",
           "Resultado", "Tabla", "UMBRAL_MM", "imprimir", "verificar"]
