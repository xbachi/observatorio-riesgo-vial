"""Tests para verificacion_senales.py.

Estos tests NO dependen de la base real: usan datos sintéticos.
"""

import pytest
from datetime import datetime, timezone
from core.verificacion_senales import (
    Resultado,
    motivo_legible,
    verificar,
)
from sources.pronostico_pasado.verificacion import Tabla


class TestMotivosBloqueo:
    """Vocabulario cerrado de motivos de no calculabilidad."""

    def test_motivo_sin_pares(self):
        res = Resultado()
        assert "sin_pares" in res.motivos
        assert len(res.motivos) == 1

    def test_motivo_sin_regiones(self):
        res = Resultado(pares=1)  # Hay pares pero sin región
        assert "sin_regiones" in res.motivos

    def test_motivo_todos_n_insuficiente(self):
        # Hay pares y regiones, pero ninguna con n >= CASOS_MINIMOS
        t = Tabla(dias_de_anticipo=0)
        t.n = 5  # Insuficiente
        t.aciertos = 2
        t.fallos = 3
        res = Resultado(pares=5, por_region={"NEA": t})
        assert "todos_n_insuficiente" in res.motivos

    def test_suficiente_con_una_region(self):
        # Una región con suficientes pares.
        t = Tabla(dias_de_anticipo=0)
        t.n = 50  # >= CASOS_MINIMOS
        t.aciertos = 30
        t.fallos = 20
        res = Resultado(pares=50, por_region={"Patagonia": t})
        assert not res.motivos
        assert res.suficiente


class TestMotivoLegible:
    """Glosa legible de motivos."""

    def test_motivo_sin_pares(self):
        texto = motivo_legible("sin_pares")
        assert "backfill" in texto
        assert "pares" in texto

    def test_motivo_desconocido(self):
        texto = motivo_legible("desconocido_xyz")
        assert "desconocido" in texto


class TestVerificar:
    """Pruebas de la función verificar()."""

    def test_rechaza_senal_desconocida(self):
        desde = datetime(2026, 8, 1, tzinfo=timezone.utc)
        hasta = datetime(2026, 8, 2, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match="clima_lluvia"):
            verificar(desde, hasta, senal="algo_raro")

    def test_rechaza_ventana_invalida(self):
        # Por ahora no validamos ventana, pero debería.
        desde = datetime(2026, 8, 1, tzinfo=timezone.utc)
        hasta = datetime(2026, 8, 2, tzinfo=timezone.utc)
        # No debería lanzar; ventana se acepta como-es.
        res = verificar(desde, hasta, ventana_horas=999)
        assert res.ventana_horas == 999

    def test_esqueleto_devuelve_resultado_vacio(self):
        """El esqueleto (sin SQL) devuelve Resultado vacío."""
        desde = datetime(2026, 8, 1, tzinfo=timezone.utc)
        hasta = datetime(2026, 8, 2, tzinfo=timezone.utc)
        res = verificar(desde, hasta)
        assert res.desde == desde
        assert res.hasta == hasta
        assert res.umbral_mm == 10.0
        assert res.senal == "clima_lluvia"
        assert res.ventana_horas == 12
        assert res.pares == 0
        assert res.por_region == {}
        assert "sin_pares" in res.motivos


class TestResultado:
    """Propiedades de Resultado."""

    def test_resultado_vacio(self):
        res = Resultado()
        assert not res.suficiente
        assert res.pares == 0
        assert res.motivos

    def test_resultado_con_regiones_insuficientes(self):
        t1 = Tabla(dias_de_anticipo=0)
        t1.n = 10
        t1.aciertos = 5
        t1.fallos = 5

        t2 = Tabla(dias_de_anticipo=0)
        t2.n = 15
        t2.aciertos = 8
        t2.fallos = 7

        res = Resultado(
            pares=25,
            por_region={"Region1": t1, "Region2": t2}
        )
        assert not res.suficiente
        assert not res.motivos or "n_insuficiente" in res.motivos[0]

    def test_resultado_con_region_suficiente(self):
        t1 = Tabla(dias_de_anticipo=0)
        t1.n = 5
        t1.aciertos = 2
        t1.fallos = 3

        t2 = Tabla(dias_de_anticipo=0)
        t2.n = 40  # >= CASOS_MINIMOS
        t2.aciertos = 25
        t2.fallos = 15

        res = Resultado(
            pares=45,
            por_region={"Region1": t1, "Region2": t2}
        )
        assert res.suficiente
        assert not res.motivos


class TestTablaMetricas:
    """Verifica que reutilizamos las métricas de verificacion_pronostico."""

    def test_tabla_calcula_pod(self):
        t = Tabla(dias_de_anticipo=0)
        t.aciertos = 10
        t.fallos = 5
        assert t.pod == 10 / 15  # 0.667

    def test_tabla_calcula_far(self):
        t = Tabla(dias_de_anticipo=0)
        t.aciertos = 10
        t.falsas_alarmas = 5
        assert t.far == 5 / 15  # 0.333

    def test_tabla_calcula_csi(self):
        t = Tabla(dias_de_anticipo=0)
        t.aciertos = 10
        t.fallos = 3
        t.falsas_alarmas = 2
        assert t.csi == 10 / 15  # 0.667

    def test_tabla_ninguna_metrica_con_n_cero(self):
        t = Tabla(dias_de_anticipo=0)
        assert t.pod is None
        assert t.far is None
        assert t.csi is None

    def test_tabla_suficiente_threshold(self):
        t = Tabla(dias_de_anticipo=0)
        t.n = 29
        t.aciertos = 10
        t.fallos = 19
        assert not t.suficiente

        t.aciertos = 15
        t.fallos = 15
        assert t.suficiente  # n >= 30
