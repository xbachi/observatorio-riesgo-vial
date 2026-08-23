"""El backfill progresivo de ERA5: que nunca le saque cuota al scheduler.

No se prueba la descarga (pega contra Open-Meteo y gasta cuota real). Se prueba
la aritmética que decide CUÁNTO se gasta, que es donde un error se paga con el
scheduler sin poder correr en todo el día.
"""

from __future__ import annotations

from datetime import date

from sources.reanalisis.backfill import (
    RESERVA_PARA_EL_SCHEDULER,
    Progreso,
    _fin_de_mes,
    _meses,
)


# --------------------------------------------------------------------------
# el calendario
# --------------------------------------------------------------------------


def test_meses_incluye_los_dos_extremos():
    assert _meses(date(2025, 1, 15), date(2025, 3, 2)) == [
        date(2025, 1, 1), date(2025, 2, 1), date(2025, 3, 1),
    ]


def test_meses_cruza_el_anio():
    """El caso que rompe cualquier `mes + 1` escrito rápido."""
    assert _meses(date(2024, 11, 5), date(2025, 2, 1)) == [
        date(2024, 11, 1), date(2024, 12, 1), date(2025, 1, 1), date(2025, 2, 1),
    ]


def test_un_solo_mes():
    assert _meses(date(2025, 6, 3), date(2025, 6, 28)) == [date(2025, 6, 1)]


def test_fin_de_mes_incluye_febrero_bisiesto():
    assert _fin_de_mes(date(2025, 1, 1)) == date(2025, 1, 31)
    assert _fin_de_mes(date(2025, 2, 1)) == date(2025, 2, 28)
    assert _fin_de_mes(date(2024, 2, 1)) == date(2024, 2, 29)   # bisiesto
    assert _fin_de_mes(date(2025, 12, 1)) == date(2025, 12, 31)  # cruza el año


# --------------------------------------------------------------------------
# el progreso: los números que se le muestran a una persona
# --------------------------------------------------------------------------


def test_faltantes_y_porcentaje():
    p = Progreso(meses_totales=9375, meses_hechos=744)
    assert p.meses_faltantes == 8631
    assert round(p.pct, 1) == 7.9


def test_faltantes_nunca_es_negativo():
    """Si alguien cargó de más por fuera, el reporte no puede decir '-40 faltan'."""
    assert Progreso(meses_totales=10, meses_hechos=50).meses_faltantes == 0


def test_sin_trabajo_no_estima_dias():
    """Terminado es terminado: no se inventa un 'faltan 0,3 corridas'."""
    assert Progreso(meses_totales=100, meses_hechos=100).dias_restantes(5000) is None


def test_sin_cuota_no_estima_dias():
    """Con 0 disponible la división sería por cero; tiene que devolver None."""
    assert Progreso(meses_totales=100, meses_hechos=0).dias_restantes(0) is None


def test_la_estimacion_baja_cuando_hay_mas_cuota():
    p = Progreso(meses_totales=1000, meses_hechos=0)
    assert p.dias_restantes(10_000) < p.dias_restantes(1_000)


# --------------------------------------------------------------------------
# LA REGLA QUE NO SE NEGOCIA
# --------------------------------------------------------------------------


def test_la_reserva_es_suficiente_para_el_scheduler():
    """Medido sobre tres días, las fuentes en vivo usaron 1.026, 1.633 y ~1.093
    llamadas. La reserva tiene que cubrir el peor de esos con margen: si un día
    el scheduler se dispara y el backfill ya se comió la cuota, las fuentes en
    vivo no corren --- y `tiepre` borra su archivo al día siguiente, así que esa
    hora se pierde para siempre. El reanálisis, en cambio, sigue estando mañana.
    """
    assert RESERVA_PARA_EL_SCHEDULER >= 2 * 1633


def test_el_mes_no_se_parte():
    """Un mes a medias se volvería a pedir entero mañana.

    `backfill` corta ANTES de arrancar un mes que no entra en la cuota
    disponible, en vez de bajar la mitad. Bajar media docena de celdas de un mes
    y dejar el resto haría que mañana el mes siga contando como faltante y que
    lo gastado hoy no haya servido para nada.
    """
    import inspect

    from sources.reanalisis import backfill as modulo

    fuente = inspect.getsource(modulo.backfill)
    assert "break" in fuente, "tiene que cortar, no seguir con el mes siguiente"
    assert "p.unidades_gastadas + costo > p.unidades_disponibles" in fuente


# --------------------------------------------------------------------------
# el vigilante de disco: avisar por TENDENCIA y no solo por nivel
# --------------------------------------------------------------------------
# Vive acá porque es la otra mitad del mismo problema: este backfill escribe
# millones de filas y la pregunta "¿entra?" no se contesta con un nivel.


def test_el_aviso_por_tendencia_llega_antes_que_el_de_nivel():
    """Un umbral de nivel no dice si 10 GB son tres días o tres años.

    Medido el 2026-08-23: `amenazas` crece 300-500 MB por día y NO se purga (es
    el insumo del backtest). Entre el WARNING de 10 GB y el CRÍTICO de 3 GB hay
    ~18 días a ese ritmo: muy poco para decidir e implementar una política de
    retención sobre una tabla que el proyecto declara intocable.

    El aviso por días tiene que dar bastante más margen que eso, o no sirve.
    """
    from scheduler import (
        DIAS_DE_AUTONOMIA_AVISO,
        GB_LIBRES_AVISO,
        GB_LIBRES_CRITICO,
    )

    gb_por_dia_medido = 0.4   # 400 MB/día, el promedio de los 7 días medidos
    dias_entre_umbrales = (GB_LIBRES_AVISO - GB_LIBRES_CRITICO) / gb_por_dia_medido

    assert dias_entre_umbrales < 20, "si esto crece, revisar el número de abajo"
    assert DIAS_DE_AUTONOMIA_AVISO > 2 * dias_entre_umbrales
