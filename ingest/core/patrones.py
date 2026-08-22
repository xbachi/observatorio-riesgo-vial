"""¿Qué condiciones había cuando el hecho ocurrió? Estudio caso-control.

QUÉ CONTESTA
============
Toma hechos PASADOS con fecha y lugar (`impactos` con `origen='parte_oficial'`,
partes de organismos oficiales) y reconstruye qué decía el instrumento en ese
lugar en esa fecha. Hoy: el nivel del río para los hechos de `crecida`.

POR QUÉ ESTO NO ESTÁ BLOQUEADO Y EL BACKTEST SÍ
===============================================
El backtest evalúa al MOTOR, así que necesita historia de `amenazas`, que son
6,9 días (medido 2026-08-22). Esto no evalúa al motor: estudia el fenómeno. Le
alcanza con la historia del INSTRUMENTO, que en `niveles_rio` son **711.583
filas desde 1996 en 398 estaciones**. Por eso puede correr hoy.

⛔ EL CONTROL NO ES OPCIONAL
===========================
Mirar sólo los casos dice *«cuando hubo crecida, el río estaba a 4 metros»*. No
dice *«cuando el río está a 4 metros, hay crecida»* — para eso hacen falta las
veces que estuvo a 4 metros y no pasó nada. Es la misma trampa que bloquea el
Brier (*la ausencia de un impacto no es un 0*), y un estudio retrospectivo sin
controles la comete entera.

Acá el control **es exacto y sale gratis**: se compara el nivel del caso contra
los percentiles de ESA MISMA estación sobre TODA su historia. Un percentil tiene
tasa base conocida por definición —el 5 % de los días de cualquier estación está
sobre su propio p95— así que la comparación no depende de elegir un grupo de
control ni de inventar un umbral. Si los casos no se distinguieran del azar, el
5 % de ellos caería sobre p95.

LO QUE ESTE MÓDULO NO HACE
==========================
* **No entrena nada.** Cuenta y compara contra una tasa base conocida.
* **No inventa umbrales.** Los percentiles son de la propia serie de la estación.
* **No afirma causalidad.** Que el río estuviera alto cuando cortaron la ruta no
  prueba que la crecida haya cortado la ruta: el parte declara la causa, y acá
  sólo se mide si el instrumento la respalda.
* **No usa la estación de aguas arriba.** Usa la más cercana, porque no hay
  topología de red hidrográfica cargada. Para un río grande la más cercana puede
  no ser la que gobierna ese tramo. Es una limitación real, no un detalle.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

#: Radio para buscar la estación que verifica. Es de ESTACIÓN, no de evento: los
#: 2.000 m de `radio_geom_m` son para geometrías de evento. Medido el
#: 2026-08-22: a 25 km, 185 de 282 tramos con crecida tienen estación; a 50 km,
#: 242; a 100 km, 274. Se elige 25 km porque más lejos la estación deja de
#: describir el agua que pasa por ese tramo.
RADIO_ESTACION_M = 25_000

#: Margen previo al inicio declarado del hecho. El parte fecha cuándo se
#: reportó, no cuándo empezó a subir el agua.
MARGEN_PREVIO_DIAS = 2

#: Debajo de esto no se publica una tasa: son episodios sueltos, no estadística.
#: Mismo criterio que `CASOS_MINIMOS` en la verificación de pronóstico.
CASOS_MINIMOS = 30

#: Vocabulario CERRADO de por qué no se puede publicar un número. Mismo contrato
#: que `core/backtest.py`: un número que no se puede defender no sale con
#: formato de número.
MOTIVOS = {
    "sin_casos": "no hay hechos de ese fenómeno en la ventana pedida",
    "sin_instrumento": (
        "ningún caso tiene estación a menos del radio: no se puede reconstruir "
        "nada, y eso NO significa que no haya pasado"
    ),
    "sin_lectura_en_la_fecha": (
        "hay estación cerca pero no publicó dato en la fecha del hecho"
    ),
    "muestra_insuficiente": f"menos de {CASOS_MINIMOS} casos con lectura",
    "concentrado_en_pocas_estaciones": (
        "los casos se apilan en muy pocas estaciones: no son observaciones "
        "independientes y la tasa no se puede leer como si lo fueran"
    ),
}


@dataclass
class Resultado:
    """Casos contra la tasa base de su propia estación."""

    fenomeno: str = ""
    radio_m: int = RADIO_ESTACION_M
    #: Hechos del fenómeno en la ventana.
    casos: int = 0
    #: De ésos, cuántos tienen estación dentro del radio.
    con_estacion: int = 0
    #: De ésos, cuántos además tienen lectura en la fecha. Es el n que vale.
    con_lectura: int = 0
    estaciones: int = 0
    #: `{umbral: cuántos casos lo superan}`, con `umbral` en {p50,p90,p95,p99}.
    sobre: dict[str, int] = field(default_factory=dict)
    #: Desglose por `nivel2` del parte: `{subtipo: {casos, estaciones, sobre_p95}}`.
    por_subtipo: dict[str, dict] = field(default_factory=dict)

    #: Tasa base de cada umbral, conocida por definición del percentil.
    ESPERADO = {"p50": 0.50, "p90": 0.10, "p95": 0.05, "p99": 0.01}

    @property
    def motivos(self) -> list[str]:
        if self.casos == 0:
            return ["sin_casos"]
        if self.con_estacion == 0:
            return ["sin_instrumento"]
        if self.con_lectura == 0:
            return ["sin_lectura_en_la_fecha"]
        malos = []
        if self.con_lectura < CASOS_MINIMOS:
            malos.append("muestra_insuficiente")
        # 3 casos por estación es el piso arbitrario y se declara como tal: por
        # debajo, "120 casos" son en realidad un puñado de ríos repetidos.
        if self.estaciones and self.con_lectura / self.estaciones > 20:
            malos.append("concentrado_en_pocas_estaciones")
        return malos

    def enriquecimiento(self, umbral: str) -> float | None:
        """Cuántas veces más seguido de lo esperable por azar. `None` si no hay n."""
        if not self.con_lectura or umbral not in self.ESPERADO:
            return None
        observado = self.sobre.get(umbral, 0) / self.con_lectura
        return observado / self.ESPERADO[umbral]


#: Se ejecutan de a una: psycopg no acepta varias sentencias con parámetros en
#: un mismo `execute` ("cannot insert multiple commands into a prepared
#: statement"). Van en tuple y no en un string con `;` a propósito.
SQL_CRECIDA: tuple[str, ...] = (
    # Catálogo de estaciones. Se materializa porque el `DISTINCT` sobre las 776
    # mil filas de la serie no entra en el `statement_timeout` de 30 s.
    """CREATE TEMP TABLE _est_rio AS
       SELECT DISTINCT ON (codigo_estacion) codigo_estacion, geom
         FROM niveles_rio WHERE geom IS NOT NULL
        ORDER BY codigo_estacion, medido_en DESC""",
    "CREATE INDEX ON _est_rio USING gist (geom)",
    "ANALYZE _est_rio",
    # Cada caso con su estación más cercana dentro del radio.
    # `ST_DWithin` sobre `geography` SIN cast a `geometry`: el cast anula el
    # índice GiST y vuelve esto un cartesiano.
    """CREATE TEMP TABLE _caso_est AS
       SELECT i.id AS impacto_id, i.desde, i.hasta,
              i.detalle->>'nivel2' AS subtipo, e.codigo_estacion
         FROM impactos i
         JOIN LATERAL (
              SELECT e.codigo_estacion
                FROM red_vial rv
                JOIN _est_rio e ON ST_DWithin(rv.geom, e.geom, %(radio)s)
               WHERE rv.id = i.tramo_id
               ORDER BY ST_Distance(rv.geom, e.geom) LIMIT 1
         ) e ON true
        WHERE i.origen = 'parte_oficial' AND i.fenomeno = 'crecida'
          AND i.desde >= %(desde)s AND i.desde < %(hasta)s""",
    "CREATE INDEX ON _caso_est (codigo_estacion)",
    "ANALYZE _caso_est",
    # El nivel más alto que alcanzó el río en la ventana del hecho.
    """CREATE TEMP TABLE _nivel_caso AS
       SELECT c.impacto_id, c.codigo_estacion, c.subtipo, max(n.nivel_cm) AS nivel_max
         FROM _caso_est c
         JOIN niveles_rio n ON n.codigo_estacion = c.codigo_estacion
          AND n.medido_en >= c.desde - %(margen)s::interval
          AND n.medido_en <= c.hasta
          AND n.nivel_cm IS NOT NULL
        GROUP BY 1, 2, 3""",
    "ANALYZE _nivel_caso",
    # EL CONTROL: los percentiles propios de cada estación sobre TODA su
    # historia. Una sola pasada; con subconsulta correlacionada no entra en 30 s.
    """CREATE TEMP TABLE _umbral AS
       SELECT codigo_estacion,
              count(*) AS n_hist,
              percentile_cont(0.50) WITHIN GROUP (ORDER BY nivel_cm) AS p50,
              percentile_cont(0.90) WITHIN GROUP (ORDER BY nivel_cm) AS p90,
              percentile_cont(0.95) WITHIN GROUP (ORDER BY nivel_cm) AS p95,
              percentile_cont(0.99) WITHIN GROUP (ORDER BY nivel_cm) AS p99
         FROM niveles_rio
        WHERE nivel_cm IS NOT NULL
          AND codigo_estacion IN (SELECT codigo_estacion FROM _nivel_caso)
        GROUP BY 1""",
    "ANALYZE _umbral",
)


def estudiar_crecida(cur, desde, hasta, *, radio_m: int = RADIO_ESTACION_M) -> Resultado:
    """Dónde estaba el río cuando un organismo reportó una crecida sobre la ruta.

    `cur` tiene que venir de una conexión propia y **la transacción se descarta**
    afuera: sólo crea tablas temporales y lee. No escribe nada persistente.
    """
    res = Resultado(fenomeno="crecida", radio_m=radio_m)

    cur.execute(
        "SELECT count(*) AS n FROM impactos "
        " WHERE origen='parte_oficial' AND fenomeno='crecida'"
        "   AND desde >= %(desde)s AND desde < %(hasta)s",
        {"desde": desde, "hasta": hasta},
    )
    res.casos = cur.fetchone()["n"]
    if not res.casos:
        return res

    params = {
        "radio": radio_m,
        "desde": desde,
        "hasta": hasta,
        "margen": f"{MARGEN_PREVIO_DIAS} days",
    }
    for sentencia in SQL_CRECIDA:
        cur.execute(sentencia, params)

    cur.execute("SELECT count(*) AS n FROM _caso_est")
    res.con_estacion = cur.fetchone()["n"]

    cur.execute(
        "SELECT count(*) AS n, count(DISTINCT codigo_estacion) AS est FROM _nivel_caso"
    )
    fila = cur.fetchone()
    res.con_lectura, res.estaciones = fila["n"], fila["est"]
    if not res.con_lectura:
        return res

    cur.execute(
        """
        SELECT count(*) FILTER (WHERE nc.nivel_max >= u.p50) AS p50,
               count(*) FILTER (WHERE nc.nivel_max >= u.p90) AS p90,
               count(*) FILTER (WHERE nc.nivel_max >= u.p95) AS p95,
               count(*) FILTER (WHERE nc.nivel_max >= u.p99) AS p99
          FROM _nivel_caso nc JOIN _umbral u USING (codigo_estacion)
        """
    )
    res.sobre = {k: int(v) for k, v in cur.fetchone().items()}

    cur.execute(
        """
        SELECT coalesce(nc.subtipo, '—') AS subtipo,
               count(*) AS casos,
               count(DISTINCT nc.codigo_estacion) AS estaciones,
               count(*) FILTER (WHERE nc.nivel_max >= u.p95) AS sobre_p95,
               count(*) FILTER (WHERE nc.nivel_max <  u.p50) AS bajo_mediana
          FROM _nivel_caso nc JOIN _umbral u USING (codigo_estacion)
         GROUP BY 1 ORDER BY 2 DESC
        """
    )
    res.por_subtipo = {f["subtipo"]: dict(f) for f in cur.fetchall()}
    return res
