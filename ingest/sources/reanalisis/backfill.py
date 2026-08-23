"""Backfill de ERA5 a fuego lento: gasta el SOBRANTE de cuota, todos los días.

EL PROBLEMA
===========
La lluvia del pasado no está en la base: `weather_samples` tiene 7 filas
anteriores a 2026 (medido 2026-08-22). Sin eso, ninguno de los 738 hechos
históricos del corpus se puede explicar por el clima que había.

ERA5 la tiene, pero la cuota del plan gratuito de Open-Meteo es de **10.000
llamadas por día** y la comparten todas las fuentes que consultan ese proveedor.
Un año de la grilla entera cuesta **55.923 unidades**: 5,6 días del tope, con el
scheduler apagado. Bajarlo de una es imposible; bajarlo de a poco, no.

LA REGLA QUE NO SE NEGOCIA
==========================
**El scheduler tiene prioridad absoluta.** Sus fuentes en vivo publican datos
que desaparecen (`tiepre` borra su archivo al día siguiente y no admite
backfill), mientras que el reanálisis es el PASADO: determinista, reproducible,
y sigue estando ahí mañana. Si un día no entra, no se pierde nada.

Por eso el backfill nunca toca la `reserva`: consume
`tope_diario − gastado_hoy − reserva` y ni una llamada más. Medido sobre tres
días, el scheduler solo usa 1.026-1.633 llamadas diarias, así que una reserva de
3.000 le deja margen de sobra incluso si un día se dispara.

POR QUÉ UN CONJUNTO FIJO DE CELDAS
==================================
`celdas_objetivo` elige las celdas según los hechos de la ventana que se le
pida, así que pedir 2024 y pedir 2025 devuelve conjuntos DISTINTOS. Para un
backfill progresivo eso es veneno: la cobertura quedaría con forma de parche y
nunca se sabría qué falta.

Acá el conjunto se calcula UNA vez —las celdas que cubren algún caso del corpus,
375 al 2026-08-23— y la ventana se recorre entera sobre ese mismo conjunto. Así
"cuánto falta" es una resta y no una adivinanza.

RETOMA SOLA, Y ESO EXIGE COMMIT POR MES
=======================================
El trabajo se parte en `(celda, mes)`. Un mes se considera hecho si ya tiene
horas de ERA5 cargadas para esa celda, así que volver a correr el comando NO
vuelve a pedir lo que ya está. Es la misma idea que hace que `red-vial
elevacion` retome al agotarse la cuota.

⚠️ Para que eso sea CIERTO hay que confirmar cada mes por separado. La primera
versión de este módulo corría los 25 meses en UNA transacción, y con eso la
promesa de retomar era falsa: si el proceso moría a la media hora se perdía todo
lo bajado **y** la cuota gastada, que es el peor de los dos mundos —la cuota es
diaria y no vuelve—. Por eso `backfill` recibe la conexión y hace `commit()`
después de cada mes: lo que ya se bajó queda, pase lo que pase con el resto.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from core.cuotas import (
    llamadas_del_mes,
    periodo_hoy,
    sumar_llamadas,
    tope_diario,
)

from .carga import (
    TOPE_POR_DIA,
    Resultado,
    cargar,
    primera_observacion_viva,
    peso_por_celda,
)

log = logging.getLogger(__name__)

#: Llamadas que el backfill NUNCA usa, para que el scheduler siempre tenga con
#: qué correr. Medido sobre tres días: sus fuentes en vivo consumen 1.026, 1.093
#: y 1.633 llamadas diarias.
#:
#: Se elige **2,4 veces el pico observado** y no un margen justo, por la
#: asimetría del error: si el backfill se pasa, una fuente en vivo no corre, y
#: `tiepre` borra su archivo al día siguiente --- esa hora se pierde para
#: siempre. Si el backfill se queda corto, baja mañana. Un día de más de
#: reanálisis no le cuesta nada a nadie.
RESERVA_PARA_EL_SCHEDULER = 4_000

#: Las celdas que cubren algún caso del corpus histórico. Es el conjunto que
#: hace falta para poder explicar un hecho pasado por el clima que había.
SQL_CELDAS_DEL_CORPUS = """
SELECT DISTINCT c.id, c.lat, c.lon, count(*) OVER (PARTITION BY c.id) AS hechos
  FROM impactos i
  JOIN tramo_celda_clima tc ON tc.tramo_id = i.tramo_id
  JOIN celdas_clima c ON c.id = tc.celda_id AND c.vigente
 WHERE i.origen = 'parte_oficial'
 ORDER BY hechos DESC, c.id
"""

#: Meses que YA tienen ERA5 para cada celda. Se compara por `(celda, mes)` y no
#: por hora: pedir el mes entero de nuevo para rellenar un hueco de tres horas
#: gastaría lo mismo que pedirlo por primera vez.
SQL_MESES_CARGADOS = """
SELECT celda_id, date_trunc('month', medido_en)::date AS mes
  FROM weather_samples
 WHERE fuente = 'era5' AND celda_id IS NOT NULL
 GROUP BY 1, 2
"""


@dataclass
class Progreso:
    """Cuánto falta, en unidades comparables entre corridas."""

    celdas: int = 0
    meses_totales: int = 0
    meses_hechos: int = 0
    meses_pedidos_hoy: int = 0
    unidades_disponibles: int = 0
    unidades_gastadas: int = 0
    filas_escritas: int = 0
    desde: date | None = None
    hasta: date | None = None
    dry_run: bool = False
    detalle: list[str] = field(default_factory=list)

    @property
    def meses_faltantes(self) -> int:
        return max(0, self.meses_totales - self.meses_hechos)

    @property
    def pct(self) -> float:
        return 100.0 * self.meses_hechos / self.meses_totales if self.meses_totales else 0.0

    def dias_restantes(self, por_dia: int) -> float | None:
        """A este ritmo, cuántos días más. `None` si no se puede estimar."""
        if not self.meses_faltantes or por_dia <= 0:
            return None
        # Coste medio de un mes-celda, del propio presupuesto del cargador.
        unidades_por_mes = peso_por_celda(30)
        return (self.meses_faltantes * unidades_por_mes) / por_dia


def celdas_del_corpus(cur) -> list[dict]:
    """Celdas que cubren algún hecho del corpus, las que más cubren primero."""
    cur.execute(SQL_CELDAS_DEL_CORPUS)
    return [dict(f) for f in cur.fetchall()]


def _meses(desde: date, hasta: date) -> list[date]:
    """Primer día de cada mes del rango."""
    meses, m = [], date(desde.year, desde.month, 1)
    while m <= hasta:
        meses.append(m)
        m = date(m.year + (m.month == 12), (m.month % 12) + 1, 1)
    return meses


def _fin_de_mes(m: date) -> date:
    return date(m.year + (m.month == 12), (m.month % 12) + 1, 1) - timedelta(days=1)


def unidades_disponibles(cur, clave: str = "open_meteo",
                         reserva: int = RESERVA_PARA_EL_SCHEDULER) -> int:
    """Lo que el backfill puede gastar HOY sin tocar la reserva del scheduler."""
    tope = tope_diario(clave, por_defecto=TOPE_POR_DIA) or TOPE_POR_DIA
    gastado = llamadas_del_mes(cur, clave, periodo=periodo_hoy())
    return max(0, tope - gastado - reserva)


def backfill(
    cur,
    desde: date,
    hasta: date,
    *,
    reserva: int = RESERVA_PARA_EL_SCHEDULER,
    dry_run: bool = False,
    cfg: dict | None = None,
    con=None,
) -> Progreso:
    """Baja lo que falte del corpus mientras alcance el sobrante de cuota.

    `hasta` se RECORTA solo al borde de la observación en vivo: el reanálisis
    reconstruye el pasado que no tenemos, y donde ya medimos, la medición manda.
    Recortar en vez de fallar es a propósito — esto corre desatendido todos los
    días y no puede caerse porque el borde se movió.

    `con` es la conexión, y se pide para confirmar mes a mes (ver el docstring
    del módulo). Sin ella el trabajo igual corre, pero queda todo en una sola
    transacción y la promesa de retomar deja de valer.
    """
    celdas = celdas_del_corpus(cur)
    borde = primera_observacion_viva(cur, [c["id"] for c in celdas] if celdas else None)
    if borde is not None:
        limite = borde.date() - timedelta(days=1)
        if hasta > limite:
            hasta = limite
    if desde > hasta or not celdas:
        return Progreso(celdas=len(celdas), desde=desde, hasta=hasta, dry_run=dry_run)

    meses = _meses(desde, hasta)
    cur.execute(SQL_MESES_CARGADOS)
    hechos = {(f["celda_id"], f["mes"]) for f in cur.fetchall()}

    p = Progreso(
        celdas=len(celdas),
        meses_totales=len(celdas) * len(meses),
        desde=desde,
        hasta=hasta,
        dry_run=dry_run,
        unidades_disponibles=unidades_disponibles(cur, reserva=reserva),
    )
    p.meses_hechos = sum(
        1 for c in celdas for m in meses if (c["id"], m) in hechos
    )

    # Se recorre mes por mes y, adentro, todas las celdas que le falten: así el
    # pedido agrupa muchas celdas en pocos lotes, que es lo que abarata.
    for m in meses:
        faltan = [c for c in celdas if (c["id"], m) not in hechos]
        if not faltan:
            continue
        costo = round(peso_por_celda((_fin_de_mes(m) - m).days + 1) * len(faltan))
        if p.unidades_gastadas + costo > p.unidades_disponibles:
            # No se parte el mes a la mitad: un mes incompleto se volvería a
            # pedir entero mañana y la cuota gastada hoy no habria servido.
            p.detalle.append(
                f"{m:%Y-%m}: {len(faltan)} celdas, {costo:,} unidades — "
                "no entra en lo que queda de cuota, va mañana"
            )
            break
        if dry_run:
            p.unidades_gastadas += costo
            p.meses_pedidos_hoy += len(faltan)
            continue

        r: Resultado = cargar(
            cur, m, _fin_de_mes(m), dry_run=False, cfg=cfg, celdas=faltan,
        )
        p.unidades_gastadas += costo
        p.meses_pedidos_hoy += len(faltan)
        p.filas_escritas += r.filas_nuevas
        p.meses_hechos += len(faltan)
        # Dejar asentado lo consumido. `carga.py` pega con httpx crudo y no
        # toca `api_call_counters`, asi que sin esto el gasto del backfill es
        # invisible y la proxima corrida cree que hay mas cuota de la que hay.
        sumar_llamadas(cur, "open_meteo", costo)
        # Confirmar ACA y no al final: ver el docstring del modulo. Un mes
        # bajado y no confirmado es cuota gastada que hay que volver a gastar.
        if con is not None:
            con.commit()
        log.info("reanalisis backfill: %s, %d celdas, %d filas",
                 m.isoformat()[:7], len(faltan), r.filas_nuevas)

    return p
