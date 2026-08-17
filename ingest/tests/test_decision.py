"""Tests de `core/decision.py`: la última milla, todo puro (sin base).

Cada test construye a mano el dict que `consulta_ruta.py` va a producir
(documentado en el docstring del módulo) para no depender de que ese módulo ya
exista.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import pytest

from core.decision import (
    ESTADOS_EVALUACION,
    GLOSA_ABSTENCION,
    GLOSA_ESTADO,
    GLOSA_ORIGEN,
    GLOSA_RECOMENDACION,
    GRACIA_SIN_EVIDENCIA_HORAS,
    LEYENDA,
    ORIGENES_RAZON,
    RECOMENDACIONES,
    TIPOS_ABSTENCION,
    TIPOS_LIMITACION,
    decidir,
    razon_de_amenaza,
)

AHORA = datetime(2026, 8, 17, 12, 0, tzinfo=timezone.utc)


def amenaza(
    amenaza_id: int = 1,
    tramo_id: int = 100,
    ruta: str = "RN9",
    km_desde: float = 120.0,
    km_hasta: float = 130.0,
    estado: str = "WATCH",
    forzada: bool = False,
    riesgo: float | None = 0.4,
    desde: datetime = AHORA,
    hasta: datetime | None = None,
    evidencia: list[dict] | None = None,
    cobertura_degradada: bool | None = False,
) -> dict:
    return {
        "amenaza_id": amenaza_id,
        "tramo_id": tramo_id,
        "ruta": ruta,
        "km_desde": km_desde,
        "km_hasta": km_hasta,
        "ventana_horas": 24,
        "desde": desde,
        "hasta": hasta or (desde + timedelta(hours=24)),
        "estado": estado,
        "probabilidad": 0.5,
        "riesgo": riesgo,
        "forzada_por_cierre": forzada,
        "cobertura_degradada": cobertura_degradada,
        "evidencia": evidencia or [],
    }


def consulta(
    amenazas: list[dict] | None = None,
    eventos: list[dict] | None = None,
    abstenciones: list[dict] | None = None,
    procedencia: dict | None = None,
    ventana_hasta: datetime | None = None,
) -> dict:
    return {
        "itinerario_id": "camion-test",
        "generado_en": AHORA,
        "ventana_desde": AHORA,
        "ventana_hasta": ventana_hasta or (AHORA + timedelta(hours=8)),
        "amenazas": amenazas or [],
        "eventos": eventos or [],
        "abstenciones": abstenciones or [],
        "procedencia": procedencia
        or {
            "tramos_itinerario": 10,
            "tramos_sin_ninguna_fuente": 0,
            "fuentes_ciegas": [],
            "cobertura_degradada": False,
            "backtest_calibrado": False,
        },
    }


# ---------------------------------------------------------------------------
# Vocabulario: consistencia estructural
# ---------------------------------------------------------------------------


def test_toda_recomendacion_tiene_glosa():
    assert set(GLOSA_RECOMENDACION) == set(RECOMENDACIONES)


def test_todo_origen_tiene_glosa():
    assert set(GLOSA_ORIGEN) == set(ORIGENES_RAZON)


def test_todo_estado_tiene_glosa():
    assert set(GLOSA_ESTADO) == set(ESTADOS_EVALUACION)


def test_toda_abstencion_tiene_glosa():
    assert set(GLOSA_ABSTENCION) == set(TIPOS_ABSTENCION)


def test_leyenda_esta_en_las_cuatro_glosas_de_estado():
    """La doctrina del proyecto (`CLAUDE.md`, `core/alertas.LEYENDA`) tiene que
    sobrevivir en las CUATRO ramas, no sólo en la más favorable."""
    for estado in ESTADOS_EVALUACION:
        assert LEYENDA in GLOSA_ESTADO[estado]


def test_no_hay_un_estado_de_despacho_autorizado():
    """La decisión tomada en el módulo: no existe un "salir"/"despachar". El
    vocabulario cerrado de `ESTADOS_EVALUACION` es exactamente el de la app
    paralela (traducido), sin agregar ninguno afirmativo."""
    prohibidos = {"salir", "despachar", "go", "autorizado", "ok"}
    assert not (set(ESTADOS_EVALUACION) & prohibidos)


# ---------------------------------------------------------------------------
# Golden: nada sobre el itinerario
# ---------------------------------------------------------------------------


def test_itinerario_sin_nada_no_autoriza_despacho_y_lo_dice():
    d = decidir(consulta(), ahora=AHORA)
    assert d.estado == "sin_amenazas_consolidadas"
    assert d.razones == []
    assert LEYENDA in d.glosa
    assert d.leyenda == LEYENDA
    # La vigencia de un "no encontramos nada" no puede prometer más que la
    # frescura de la propia corrida del motor.
    assert d.vigente_hasta == AHORA + timedelta(hours=GRACIA_SIN_EVIDENCIA_HORAS)


# ---------------------------------------------------------------------------
# Golden: CRITICAL forzada por cierre
# ---------------------------------------------------------------------------


def test_critical_forzada_por_cierre_es_bloqueante_y_cita_a_la_autoridad():
    ev = {"senal": "cierre_confirmado", "fenomeno": None, "rol": "reporte",
          "event_id": 439, "observation_id": None, "aporte": 1.0, "detalle": {}}
    a = amenaza(estado="CRITICAL", forzada=True, evidencia=[ev])
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)

    assert d.estado == "bloqueado"
    assert len(d.razones) == 1
    razon = d.razones[0]
    assert razon.tipo == "no_despachar_hasta_validar"
    assert razon.origen == "autoridad"
    assert razon.event_id == 439
    assert razon.amenaza_id == a["amenaza_id"]
    assert razon.tramo_id == a["tramo_id"]
    # La razón, en su propio texto, dice que viene de una autoridad y no del
    # modelo (golden case explícito del pedido).
    assert "autoridad" in razon.texto.lower()
    assert "modelo" not in razon.texto.lower() or "no es una estimación del modelo" in razon.texto.lower()


def test_critical_de_modelo_bloquea_pero_se_distingue_de_la_forzada():
    """Si algún día el modelo solo llega a CRITICAL (hoy no pasa: máximo medido
    0,681 contra el umbral de 0,85), sigue siendo bloqueante -- pero el origen
    y la limitación de calibración tienen que decir que es del modelo."""
    a = amenaza(estado="CRITICAL", forzada=False)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)

    assert d.estado == "bloqueado"
    razon = d.razones[0]
    assert razon.origen == "modelo"
    assert razon.event_id is None
    assert any(l.tipo == "sin_calibracion" for l in d.limitaciones)


# ---------------------------------------------------------------------------
# Golden: WATCH del modelo solo
# ---------------------------------------------------------------------------


def test_watch_de_modelo_no_bloquea_pero_alcanza_para_revisar():
    a = amenaza(estado="WATCH", forzada=False)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)

    assert d.estado == "revisar"
    assert d.estado != "bloqueado"
    assert len(d.razones) == 1
    assert d.razones[0].tipo == "verificar_con_operador"
    assert d.razones[0].origen == "modelo"


def test_warning_de_modelo_tambien_revisa_pero_no_bloquea():
    a = amenaza(estado="WARNING", forzada=False)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert d.estado == "revisar"
    assert d.razones[0].tipo == "revisar_antes_de_despachar"


def test_info_no_genera_ninguna_razon():
    a = amenaza(estado="INFO", forzada=False)
    assert razon_de_amenaza(a) is None
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert d.estado == "sin_amenazas_consolidadas"
    assert d.razones == []


# ---------------------------------------------------------------------------
# Golden: mitad de los tramos sin observar
# ---------------------------------------------------------------------------


def test_mitad_de_tramos_sin_observar_viaja_como_limitacion():
    proc = {
        "tramos_itinerario": 10,
        "tramos_sin_ninguna_fuente": 5,
        "fuentes_ciegas": [],
        "cobertura_degradada": False,
        "backtest_calibrado": False,
    }
    d = decidir(consulta(procedencia=proc), ahora=AHORA)
    limitaciones_cobertura = [l for l in d.limitaciones if l.tipo == "cobertura_incompleta"]
    assert len(limitaciones_cobertura) == 1
    assert "5 de 10" in limitaciones_cobertura[0].texto
    # No es lo mismo que "sin_cobertura" (0 de 10 mirados): parcial y total no
    # pueden confundirse.
    assert not any(l.tipo == "sin_cobertura" for l in d.limitaciones)


# ---------------------------------------------------------------------------
# Golden: fuente ciega
# ---------------------------------------------------------------------------


def test_fuente_ciega_viaja_como_limitacion():
    proc = {
        "tramos_itinerario": 10,
        "tramos_sin_ninguna_fuente": 0,
        "fuentes_ciegas": ["tomtom"],
        "cobertura_degradada": False,
        "backtest_calibrado": False,
    }
    d = decidir(consulta(procedencia=proc), ahora=AHORA)
    fuente_ciega = [l for l in d.limitaciones if l.tipo == "fuente_ciega"]
    assert len(fuente_ciega) == 1
    assert "tomtom" in fuente_ciega[0].texto


# ---------------------------------------------------------------------------
# Golden adversarial: limpio-verificado != limpio-ciego
# ---------------------------------------------------------------------------


def test_itinerario_limpio_verificado_no_es_igual_a_itinerario_limpio_ciego():
    """El caso que hace o deshace este módulo: dos itinerarios sin ninguna
    amenaza no pueden dar la misma respuesta si uno se miró de verdad y el
    otro no tuvo ninguna fuente encima."""
    proc_verificado = {
        "tramos_itinerario": 10,
        "tramos_sin_ninguna_fuente": 0,
        "fuentes_ciegas": [],
        "cobertura_degradada": False,
        "backtest_calibrado": False,
    }
    proc_ciego = {
        "tramos_itinerario": 10,
        "tramos_sin_ninguna_fuente": 10,
        "fuentes_ciegas": [],
        "cobertura_degradada": False,
        "backtest_calibrado": False,
    }
    verificado = decidir(consulta(procedencia=proc_verificado), ahora=AHORA)
    ciego = decidir(consulta(procedencia=proc_ciego), ahora=AHORA)

    # Mismo estado agregado -- ninguno de los dos tiene con qué bloquear ni
    # revisar -- pero la respuesta COMPLETA no puede ser la misma.
    assert verificado.estado == ciego.estado == "sin_amenazas_consolidadas"
    assert verificado.limitaciones != ciego.limitaciones
    assert not any(l.tipo == "sin_cobertura" for l in verificado.limitaciones)
    assert any(l.tipo == "sin_cobertura" for l in ciego.limitaciones)
    assert asdict(verificado) != asdict(ciego)


# ---------------------------------------------------------------------------
# Golden: matcheo limitado
# ---------------------------------------------------------------------------


def test_evento_sin_ubicacion_sin_ninguna_amenaza_da_matcheo_limitado():
    ab = {"tipo": "sin_continuidad_vial", "event_id": 63980, "tramo_id": None,
          "detalle": "paso fluvial sin ruta que cruce"}
    d = decidir(consulta(abstenciones=[ab]), ahora=AHORA)
    assert d.estado == "matcheo_limitado"
    assert any(l.tipo == "sin_continuidad_vial" for l in d.limitaciones)


def test_abstenciones_de_clasificacion_no_activan_matcheo_limitado():
    """`sin_umbral` y `sin_fenomeno` son problemas de CLASIFICACIÓN, no de
    LUGAR: el hecho sí está ubicado. No tienen que bajar el estado a
    matcheo_limitado, pero sí tienen que aparecer como limitación."""
    ab = [
        {"tipo": "sin_umbral", "tramo_id": 500, "event_id": None, "detalle": ""},
        {"tipo": "sin_fenomeno", "tramo_id": None, "event_id": 77, "detalle": ""},
    ]
    d = decidir(consulta(abstenciones=ab), ahora=AHORA)
    assert d.estado == "sin_amenazas_consolidadas"
    tipos = {l.tipo for l in d.limitaciones}
    assert {"sin_umbral", "sin_fenomeno"} <= tipos


def test_matcheo_limitado_no_gana_si_hay_una_amenaza_que_revisa():
    """Con una razón real de por medio, el estado es "revisar" aunque además
    haya un hecho sin ubicar: la regla de agregación prioriza lo bloqueante y
    lo revisable por sobre el matcheo limitado (mismo orden que la app
    paralela)."""
    a = amenaza(estado="WATCH")
    ab = {"tipo": "sin_ubicacion", "event_id": 1, "tramo_id": None, "detalle": ""}
    d = decidir(consulta(amenazas=[a], abstenciones=[ab]), ahora=AHORA)
    assert d.estado == "revisar"
    assert any(l.tipo == "sin_ubicacion" for l in d.limitaciones)


def test_abstencion_con_tipo_desconocido_no_rompe_y_se_descarta(caplog):
    ab = {"tipo": "algo_que_no_existe", "event_id": None, "tramo_id": None}
    d = decidir(consulta(abstenciones=[ab]), ahora=AHORA)
    assert d.estado == "sin_amenazas_consolidadas"
    assert not any(l.tipo == "algo_que_no_existe" for l in d.limitaciones)


# ---------------------------------------------------------------------------
# riesgo no medido
# ---------------------------------------------------------------------------


def test_riesgo_no_medido_viaja_como_limitacion():
    a = amenaza(estado="WATCH", riesgo=None)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert any(l.tipo == "riesgo_no_medido" for l in d.limitaciones)


def test_riesgo_medido_no_genera_la_limitacion():
    a = amenaza(estado="WATCH", riesgo=0.7)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert not any(l.tipo == "riesgo_no_medido" for l in d.limitaciones)


# ---------------------------------------------------------------------------
# cobertura_degradada, en los dos niveles
# ---------------------------------------------------------------------------


def test_cobertura_degradada_por_amenaza_concreta():
    a = amenaza(estado="WATCH", cobertura_degradada=True)
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert any(l.tipo == "cobertura_degradada" for l in d.limitaciones)


def test_cobertura_degradada_por_procedencia_agregada():
    proc = {
        "tramos_itinerario": 10,
        "tramos_sin_ninguna_fuente": 0,
        "fuentes_ciegas": [],
        "cobertura_degradada": True,
        "backtest_calibrado": False,
    }
    d = decidir(consulta(procedencia=proc), ahora=AHORA)
    assert any(l.tipo == "cobertura_degradada" for l in d.limitaciones)


# ---------------------------------------------------------------------------
# Vigencia
# ---------------------------------------------------------------------------


def test_vigencia_con_razones_usa_el_hasta_mas_lejano():
    a1 = amenaza(amenaza_id=1, estado="WATCH", desde=AHORA, hasta=AHORA + timedelta(hours=6))
    a2 = amenaza(amenaza_id=2, estado="WARNING", desde=AHORA, hasta=AHORA + timedelta(hours=20))
    d = decidir(consulta(amenazas=[a1, a2], ventana_hasta=AHORA + timedelta(hours=48)), ahora=AHORA)
    assert d.vigente_hasta == AHORA + timedelta(hours=20)


def test_vigencia_nunca_supera_la_ventana_del_itinerario():
    a = amenaza(estado="WATCH", desde=AHORA, hasta=AHORA + timedelta(hours=40))
    d = decidir(consulta(amenazas=[a], ventana_hasta=AHORA + timedelta(hours=5)), ahora=AHORA)
    assert d.vigente_hasta == AHORA + timedelta(hours=5)


def test_vigencia_nunca_es_anterior_a_ahora():
    a = amenaza(estado="WATCH", desde=AHORA - timedelta(hours=10), hasta=AHORA - timedelta(hours=1))
    d = decidir(consulta(amenazas=[a]), ahora=AHORA)
    assert d.vigente_hasta >= AHORA


# ---------------------------------------------------------------------------
# Orden por severidad
# ---------------------------------------------------------------------------


def test_razones_ordenadas_por_severidad_critical_primero():
    watch = amenaza(amenaza_id=1, estado="WATCH")
    critical = amenaza(amenaza_id=2, estado="CRITICAL", forzada=True)
    warning = amenaza(amenaza_id=3, estado="WARNING")
    d = decidir(consulta(amenazas=[watch, critical, warning]), ahora=AHORA)
    assert [r.tipo for r in d.razones] == [
        "no_despachar_hasta_validar",
        "revisar_antes_de_despachar",
        "verificar_con_operador",
    ]


# ---------------------------------------------------------------------------
# Defensivo: consulta con claves faltantes no explota
# ---------------------------------------------------------------------------


def test_consulta_vacia_no_explota():
    d = decidir({}, ahora=AHORA)
    assert d.estado == "sin_amenazas_consolidadas"
    assert d.razones == []
    assert d.cobertura.tramos_itinerario is None
    # Y la falta de cobertura se DECLARA en vez de quedar en un `None` mudo: sin
    # eso, "no encontramos nada" y "nadie miró" se leen igual, que es la
    # distinción que este módulo existe para publicar.
    assert "sin_cobertura" in {lim.tipo for lim in d.limitaciones}


# ---------------------------------------------------------------------------
# LA COSTURA CON `consulta_ruta`: los tres defectos que sólo se vieron al
# correr la cadena entera
# ---------------------------------------------------------------------------
#
# Los tests de arriba fijan la forma PLANA de `procedencia`, que es la que este
# módulo definió cuando `consulta_ruta.py` todavía no existía. Cuando existió,
# resultó que produce otra: `cobertura_red` anidada, y `cobertura_degradada` como
# dict en vez de bool. Los tests seguían verdes porque probaban un contrato que
# nadie usaba — eso es lo que los hacía inofensivos.
#
# Los cinco de acá abajo prueban la forma REAL, y cada uno es el guardián de un
# defecto medido corriendo `cli.py ruta consultar --itinerario 1`.


def _procedencia_real(nunca_observados: int = 15, afectadas: int = 0) -> dict:
    """La forma que produce `core/consulta_ruta.py` de verdad."""
    return {
        "cobertura_red": {
            "tramos_consultados": 49,
            "tramos_nunca_observados": nunca_observados,
            "pct_nunca_observados": round(100.0 * nunca_observados / 49, 1),
            "detalle_nunca_observados": list(range(3362, 3362 + nunca_observados)),
        },
        "cobertura_degradada": {
            "amenazas_afectadas": afectadas,
            "de_total_cubriendo": 102,
            "detalle": [],
        },
        "backtest_calibrado": False,
    }


def test_lee_la_cobertura_anidada_que_produce_consulta_ruta():
    """DEFECTO 3: `decision` leía `procedencia["tramos_itinerario"]` y
    `consulta_ruta` escribe `procedencia["cobertura_red"]["tramos_consultados"]`.

    Nadie escribía las claves planas, así que la cobertura salía en `None` y la
    pantalla imprimía "?" con 15 tramos sin observar medidos ahí al lado.
    """
    d = decidir(consulta(procedencia=_procedencia_real()))
    assert d.cobertura.tramos_itinerario == 49
    assert d.cobertura.tramos_sin_ninguna_fuente == 15
    assert "cobertura_incompleta" in {lim.tipo for lim in d.limitaciones}


def test_un_dict_de_cobertura_degradada_con_cero_afectadas_no_es_una_limitacion():
    """DEFECTO 2, el error espejo: inventar una limitación que no existe.

    `cobertura_degradada` llega como dict, y un dict con `amenazas_afectadas: 0`
    **es truthy**. Con el `bool(...)` pelado que había, la decisión afirmaba "al
    menos una fuente está ciega" sobre un itinerario donde el número medido decía
    CERO. Una limitación falsa gasta la credibilidad de todas las demás.
    """
    d = decidir(consulta(procedencia=_procedencia_real(afectadas=0)))
    assert d.cobertura.cobertura_degradada is False
    assert "cobertura_degradada" not in {lim.tipo for lim in d.limitaciones}


def test_un_dict_de_cobertura_degradada_con_afectadas_si_es_una_limitacion():
    """El par del anterior: sin esto, un arreglo que devuelva siempre `False`
    pasaría por aprobado y la limitación REAL desaparecería."""
    d = decidir(consulta(procedencia=_procedencia_real(afectadas=7)))
    assert d.cobertura.cobertura_degradada is True
    assert "cobertura_degradada" in {lim.tipo for lim in d.limitaciones}


def test_una_abstencion_desconocida_viaja_igual_y_no_se_descarta():
    """DEFECTO 1, el más grave: este módulo ESCONDÍA lo que no entendía.

    Los dos vocabularios se fijaron por separado y sólo se cruzaban en
    `sin_continuidad_vial`. Ante un tipo desconocido,
    `_limitaciones_de_abstenciones` avisaba en el log y descartaba la fila — así
    que las 15 abstenciones `tramo_nunca_observado` del corredor c1 no llegaban a
    la respuesta.

    Un módulo cuyo trabajo es declarar lo que el sistema no sabe no puede tener,
    como comportamiento por defecto ante lo que él mismo no entiende, esconderlo.
    Que dos vocabularios se desincronicen es normal; que la limitación desaparezca
    de la respuesta no.
    """
    from core.decision import TIPO_ABSTENCION_DESCONOCIDA

    inventado = "un_tipo_que_esta_capa_no_conoce_todavia"
    assert inventado not in TIPOS_ABSTENCION
    d = decidir(
        consulta(
            abstenciones=[{"tipo": inventado, "tramo_id": 4821}],
            procedencia=_procedencia_real(nunca_observados=0),
        )
    )
    lims = [lim for lim in d.limitaciones if lim.tipo == TIPO_ABSTENCION_DESCONOCIDA]
    assert len(lims) == 1, "la abstención desconocida se perdió"
    # El tipo original tiene que estar en el texto: sin eso la limitación dice
    # "no sabemos algo" sin dejar rastro de qué era, y no se puede arreglar.
    assert inventado in lims[0].texto
    assert lims[0].tramo_id == 4821
    # Y el tipo de escape está en el vocabulario cerrado, así que un consumidor
    # que ramifica sobre `TIPOS_LIMITACION` puede recibirlo sin romperse.
    assert TIPO_ABSTENCION_DESCONOCIDA in TIPOS_LIMITACION


def test_todas_las_abstenciones_declaradas_tienen_glosa():
    """El guardián que evita que los vocabularios se vuelvan a desincronizar.

    Si `consulta_ruta` agrega un tipo y alguien lo declara acá sin explicarlo, la
    limitación sale con un nombre y sin sentido. Este test obliga a las dos cosas.
    """
    for tipo in TIPOS_ABSTENCION:
        assert tipo in GLOSA_ABSTENCION, f"falta la glosa de {tipo!r}"
        assert len(GLOSA_ABSTENCION[tipo]) > 40, f"la glosa de {tipo!r} no explica nada"
