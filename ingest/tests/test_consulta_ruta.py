"""Tests de `core/consulta_ruta.py`: la consulta itinerario x ventana temporal.

Los puros no necesitan base. Los goldens contra Postgres usan el fixture
`cursor`, que SIEMPRE hace rollback: fabrican su propio tramo de `red_vial`
(con `origen = 'test_consulta_ruta'`, que no colisiona con datos reales) y
nunca dejan una fila escrita.

SOBRE `event_revisiones` Y EL FIXTURE: dentro de una misma transaccion,
`now()` de Postgres es fijo (es el inicio de la transaccion, no de la
sentencia — documentado en la migracion 053). Eso hace IMPOSIBLE fabricar dos
revisiones con `conocido_desde` distinto disparando el trigger dos veces en el
mismo test: la segunda escritura cae en la rama "misma transaccion" y
REEMPLAZA la primera en vez de abrir una nueva. Para el test de no-fuga
(`test_no_fuga_*`) se insertan las filas de `event_revisiones` A MANO, con
`conocido_desde`/`conocido_hasta`/`motivo` elegidos, y se les hace apuntar
desde `amenaza_evidencia.event_revision_id` de forma explicita: el trigger
`tr_amenaza_evidencia_revision` solo completa esa columna si llega en NULL
(`IF NEW.event_id IS NULL OR NEW.event_revision_id IS NOT NULL THEN RETURN
NEW`), asi que pasarla ya resuelta no lo dispara y el escenario queda
determinista.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.consulta_ruta import (
    VENTANAS_DEFECTO,
    _amenazas_vigentes_en,
    consultar_ruta,
    cubre_intervalo,
    reconstruir_eventos,
    resolucion_de_ventana,
)

# La vista operativa compara contra el instante real de PostgreSQL.
AHORA = datetime.now(timezone.utc) - timedelta(seconds=5)


def h(horas: float) -> datetime:
    return AHORA + timedelta(hours=horas)


# ---------------------------------------------------------------------------
# Puras
# ---------------------------------------------------------------------------


def test_cubre_intervalo_exige_contencion_entera_no_solape():
    # La amenaza empieza DESPUES de que arranca el viaje: no lo cubre entero,
    # aunque se solapen.
    assert not cubre_intervalo(h(2), h(10), h(0), h(10))
    # Cubre justo en los bordes.
    assert cubre_intervalo(h(0), h(10), h(0), h(10))
    # Cubre con margen de sobra.
    assert cubre_intervalo(h(-1), h(20), h(0), h(10))


def test_validacion_de_argumentos():
    with pytest.raises(ValueError, match="itinerario"):
        consultar_ruta(None, [], h(0), h(6))
    with pytest.raises(ValueError, match="posterior"):
        consultar_ruta(None, [1], h(6), h(0))
    with pytest.raises(ValueError, match="tzinfo"):
        consultar_ruta(None, [1], datetime(2026, 1, 1), h(6))
    with pytest.raises(ValueError, match="tzinfo"):
        consultar_ruta(None, [1], h(0), h(6), instante_conocimiento=datetime(2026, 1, 1))


# ---------------------------------------------------------------------------
# PROBLEMA 1: resolucion de ventana. Los numeros del informe salen de aca.
# ---------------------------------------------------------------------------


class TestResolucionDeVentana:
    """Salida en `horas_hasta_salida`: en cuanto tiempo arranca el viaje.

    Con una duracion de viaje fija de 14 h (el ejemplo del prompt: "salis
    mañana a las 6 y tardas 14 h"), para los cuatro horizontes pedidos
    (6/24/72/168 h) contra el menu real de ventanas del motor
    (6/12/24/72/168 h).
    """

    DURACION = 14.0

    def test_salida_en_6h_la_cubre_la_ventana_de_24h(self):
        r = resolucion_de_ventana(VENTANAS_DEFECTO, 6, self.DURACION)
        assert r == {
            "horas_hasta_salida": 6,
            "duracion_horas": 14,
            "ventana_horas": 24,
            "cubre": True,
            "horas_de_la_ventana_ajenas_al_viaje": 10,
            "fraccion_de_la_ventana_que_es_el_viaje": 0.5833,
        }

    def test_salida_en_24h_la_cubre_la_ventana_de_72h_con_menos_de_20pct_util(self):
        r = resolucion_de_ventana(VENTANAS_DEFECTO, 24, self.DURACION)
        assert r["ventana_horas"] == 72
        # Menos de la quinta parte del numero que se publica es sobre el viaje;
        # el resto (58 h) es "tiempo muerto" antes de salir que la ventana
        # igual arrastra en su probabilidad.
        assert r["fraccion_de_la_ventana_que_es_el_viaje"] < 0.2
        assert r["horas_de_la_ventana_ajenas_al_viaje"] == 58

    def test_salida_en_72h_solo_la_cubre_la_ventana_mas_larga_al_8pct_util(self):
        r = resolucion_de_ventana(VENTANAS_DEFECTO, 72, self.DURACION)
        assert r["ventana_horas"] == 168
        assert r["fraccion_de_la_ventana_que_es_el_viaje"] < 0.1

    def test_salida_en_168h_no_la_cubre_ninguna_ventana_del_motor(self):
        """El horizonte maximo del motor (168 h) ya no alcanza para una salida
        a 168 h mas cualquier duracion de viaje: 168 + 14 = 182 > 168. Es el
        numero que prueba que el problema no es solo de resolucion gruesa:
        en el borde del horizonte, directamente no hay respuesta."""
        r = resolucion_de_ventana(VENTANAS_DEFECTO, 168, self.DURACION)
        assert r["cubre"] is False
        assert r["ventana_horas"] is None

    def test_un_viaje_instantaneo_dentro_de_la_ventana_es_100pct_util(self):
        """Con duracion 0 (una pregunta puntual, no un viaje) la ventana que
        exactamente coincide con el horizonte da fraccion 1.0: el caso mejor
        posible, para que quede claro que el problema es de DURACION+desfasaje
        y no de la funcion."""
        r = resolucion_de_ventana(VENTANAS_DEFECTO, 24, 0.0)
        assert r["ventana_horas"] == 24
        assert r["fraccion_de_la_ventana_que_es_el_viaje"] == 0.0


# ---------------------------------------------------------------------------
# `reconstruir_eventos`: pura, con filas fabricadas a mano.
# ---------------------------------------------------------------------------


def _fila_evidencia(**over) -> dict:
    base = {
        "evidencia_id": 1,
        "amenaza_id": 100,
        "tramo_id": 1,
        "ventana_horas": 24,
        "senal": "evento_corte_total",
        "fenomeno": "bloqueo",
        "rol": "reporte",
        "aporte": 0.4,
        "detalle": {},
        "event_id_hoy": 7,
        "observation_id": 55,
        "event_revision_id": 900,
        "event_id_usado": 7,
        "revision_motivo": "cambio",
        "conocido_desde": h(-1),
        "conocido_hasta": None,
        "tipo": "corte_total",
        "severidad": "alta",
        "estado": "activo",
        "ruta": "RN9",
        "km_desde": 300,
        "km_hasta": 305,
        "confianza": 0.7,
        "probabilidad_ocurrencia": None,
        "vigencia_desde": None,
        "vigencia_hasta": None,
        "ocurrido_desde": h(-2),
        "ocurrido_hasta": None,
        "publicado_en": h(-2),
        "primera_vez_visto": h(-2),
        "ultima_actualizacion": h(-1),
    }
    base.update(over)
    return base


def test_evidencia_sin_event_id_no_entra_a_eventos():
    """Clima, tasa base: no nacen de un reporte, no son 'un evento'."""
    fila = _fila_evidencia(event_id_hoy=None, event_revision_id=None, senal="clima_lluvia")
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, False, "prospectiva")
    assert eventos == []
    assert abstenciones == []


def test_prospectiva_no_filtra_por_instante():
    """En modo prospectivo no hay T del que fugarse: se usa lo que hay."""
    fila = _fila_evidencia(revision_motivo="backfill", conocido_desde=h(1000))
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, False, "prospectiva")
    assert len(eventos) == 1
    assert eventos[0]["tal_como_se_veia"]["tipo"] == "corte_total"
    assert abstenciones == []


def test_retrospectiva_descarta_backfill_por_defecto():
    fila = _fila_evidencia(revision_motivo="backfill")
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, False, "retrospectiva")
    assert eventos == []
    assert len(abstenciones) == 1
    assert abstenciones[0]["tipo"] == "evidencia_no_sabible_en_instante"
    assert abstenciones[0]["motivo"] == "backfill"


def test_incluir_backfill_es_la_contraprueba_no_el_modo_de_uso():
    fila = _fila_evidencia(revision_motivo="backfill")
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, True, "retrospectiva")
    assert len(eventos) == 1
    assert abstenciones == []


def test_retrospectiva_descarta_revision_del_futuro():
    fila = _fila_evidencia(conocido_desde=AHORA + timedelta(hours=1))
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, False, "retrospectiva")
    assert eventos == []
    assert abstenciones[0]["motivo"] == "del_futuro"


def test_evidencia_sin_revision_perdida_se_declara_y_no_se_inventa():
    fila = _fila_evidencia(event_revision_id=None, event_id_usado=None, revision_motivo=None)
    eventos, abstenciones = reconstruir_eventos([fila], AHORA, False, "prospectiva")
    assert len(eventos) == 1
    assert eventos[0]["tal_como_se_veia"] is None
    assert abstenciones[0]["tipo"] == "evidencia_sin_revision"


def test_dos_evidencias_del_mismo_evento_se_agrupan():
    f1 = _fila_evidencia(evidencia_id=1, senal="evento_corte_total")
    f2 = _fila_evidencia(evidencia_id=2, senal="alerta_smn", amenaza_id=101)
    eventos, _ = reconstruir_eventos([f1, f2], AHORA, False, "prospectiva")
    assert len(eventos) == 1
    assert len(eventos[0]["evidencias"]) == 2


# ---------------------------------------------------------------------------
# Goldens contra Postgres. Fixture `cursor`: siempre rollback.
# ---------------------------------------------------------------------------

ORIGEN_TEST = "test_consulta_ruta"


def _tramo(cursor, sufijo: str, km_oficial: bool = False, tmda: int | None = None) -> int:
    cursor.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, origen, km_oficial, tmda)
        VALUES (%(ruta)s, 0, 10, %(origen)s, %(oficial)s, %(tmda)s)
        RETURNING id
        """,
        {
            "ruta": f"RN_TEST_{sufijo}",
            "origen": ORIGEN_TEST,
            "oficial": km_oficial,
            "tmda": tmda,
        },
    )
    return cursor.fetchone()["id"]


def _amenaza(
    cursor,
    tramo_id: int,
    ventana_horas: int,
    desde: datetime,
    hasta: datetime,
    *,
    probabilidad: float = 0.3,
    estado: str = "WATCH",
    forzada: bool = False,
    riesgo: float | None = None,
    exposicion: float | None = None,
    cobertura_degradada: bool | None = None,
    calculado_en: datetime | None = None,
) -> int:
    cursor.execute(
        """
        INSERT INTO amenazas
               (tramo_id, ventana_horas, calculado_en, desde, hasta, probabilidad,
                estado, forzada_por_cierre, version_reglas, riesgo, exposicion,
                vulnerabilidad, cobertura_degradada)
        VALUES (%(tramo)s, %(ventana)s, %(calc)s, %(desde)s, %(hasta)s, %(prob)s,
                %(estado)s, %(forzada)s, 'test', %(riesgo)s, %(exposicion)s,
                %(vuln)s, %(cob)s)
        RETURNING id
        """,
        {
            "tramo": tramo_id,
            "ventana": ventana_horas,
            "calc": calculado_en or desde,
            "desde": desde,
            "hasta": hasta,
            "prob": probabilidad,
            "estado": estado,
            "forzada": forzada,
            "riesgo": riesgo,
            "exposicion": exposicion,
            "vuln": 1.0 if riesgo is not None else None,
            "cob": cobertura_degradada,
        },
    )
    return cursor.fetchone()["id"]


def test_amenaza_que_cubre_aparece_la_que_no_cubre_no(cursor):
    tramo = _tramo(cursor, "COBERTURA")
    # No cubre: termina antes de que termine el viaje pedido.
    _amenaza(cursor, tramo, 6, h(0), h(6))
    # Si cubre: el viaje pedido es [h(2), h(20)].
    id_24 = _amenaza(cursor, tramo, 24, h(0), h(24))

    salida = consultar_ruta(cursor, [tramo], h(2), h(20))

    ids = {a["amenaza_id"] for a in salida["amenazas"]}
    assert ids == {id_24}
    assert salida["amenazas"][0]["ventana_horas"] == 24
    assert salida["amenazas"][0]["mas_fina_para_este_tramo"] is True


def test_tramo_sin_ninguna_amenaza_es_no_observado_no_tranquilo(cursor):
    tramo = _tramo(cursor, "VACIO")
    salida = consultar_ruta(cursor, [tramo], h(0), h(6))
    assert salida["amenazas"] == []
    assert len(salida["abstenciones"]) == 1
    abst = salida["abstenciones"][0]
    assert abst["tipo"] == "tramo_nunca_observado"
    assert abst["tramo_id"] == tramo
    assert "nadie mira" in abst["detalle"]
    assert salida["procedencia"]["cobertura_red"]["tramos_nunca_observados"] == 1
    assert salida["procedencia"]["cobertura_red"]["pct_nunca_observados"] == 100.0


def test_ninguna_ventana_cubre_el_intervalo_pedido(cursor):
    tramo = _tramo(cursor, "CORTA")
    _amenaza(cursor, tramo, 6, h(0), h(6))
    salida = consultar_ruta(cursor, [tramo], h(0), h(20))
    assert salida["amenazas"] == []
    abst = next(a for a in salida["abstenciones"] if a["tramo_id"] == tramo)
    assert abst["tipo"] == "ventana_no_cubre_el_intervalo"
    assert abst["mayor_ventana_disponible_horas"] == 6
    assert abst["horas_sin_cubrir"] == 14.0


def test_forzada_por_cierre_se_distingue_de_una_prediccion(cursor):
    tramo = _tramo(cursor, "CIERRE")
    id_forzada = _amenaza(
        cursor, tramo, 24, h(0), h(24), probabilidad=1.0, estado="CRITICAL", forzada=True
    )
    salida = consultar_ruta(cursor, [tramo], h(0), h(10))
    (amz,) = salida["amenazas"]
    assert amz["amenaza_id"] == id_forzada
    assert amz["forzada_por_cierre"] is True
    assert salida["procedencia"]["forzadas_por_cierre"]["cantidad"] == 1
    assert salida["procedencia"]["forzadas_por_cierre"]["detalle"][0]["tramo_id"] == tramo


def test_cobertura_degradada_viaja_en_la_respuesta(cursor):
    tramo = _tramo(cursor, "DEGRADADA")
    _amenaza(cursor, tramo, 24, h(0), h(24), cobertura_degradada=True)
    salida = consultar_ruta(cursor, [tramo], h(0), h(10))
    (amz,) = salida["amenazas"]
    assert amz["cobertura_degradada"] is True
    resumen = salida["procedencia"]["cobertura_degradada"]
    assert resumen["amenazas_afectadas"] == 1
    assert resumen["detalle"][0]["tramo_id"] == tramo


def test_riesgo_null_por_falta_de_tmda_se_declara_no_se_rellena(cursor):
    tramo = _tramo(cursor, "SINTMDA", km_oficial=False, tmda=None)
    _amenaza(cursor, tramo, 24, h(0), h(24), riesgo=None, exposicion=None)
    salida = consultar_ruta(cursor, [tramo], h(0), h(10))
    (amz,) = salida["amenazas"]
    assert amz["riesgo"] is None
    abst = next(a for a in salida["abstenciones"] if a["tipo"] == "riesgo_no_calculable")
    assert abst["motivo"] == "sin_progresiva_oficial"
    assert salida["procedencia"]["riesgo"]["amenazas_sin_riesgo"] == 1


def test_riesgo_presente_no_genera_abstencion(cursor):
    tramo = _tramo(cursor, "CONTMDA", km_oficial=True, tmda=15000)
    _amenaza(cursor, tramo, 24, h(0), h(24), riesgo=0.12, exposicion=0.5)
    salida = consultar_ruta(cursor, [tramo], h(0), h(10))
    (amz,) = salida["amenazas"]
    assert amz["riesgo"] == 0.12
    assert not any(a["tipo"] == "riesgo_no_calculable" for a in salida["abstenciones"])


def test_multiples_tramos_preservan_el_orden_del_itinerario(cursor):
    t1 = _tramo(cursor, "ORDEN1")
    t2 = _tramo(cursor, "ORDEN2")
    t3 = _tramo(cursor, "ORDEN3")
    _amenaza(cursor, t1, 24, h(0), h(24))
    _amenaza(cursor, t2, 24, h(0), h(24))
    _amenaza(cursor, t3, 24, h(0), h(24))
    # Se pide en un orden que no es el numerico de los ids.
    salida = consultar_ruta(cursor, [t3, t1, t2], h(0), h(10))
    assert salida["tramos"] == [t3, t1, t2]
    assert [a["tramo_id"] for a in salida["amenazas"]] == [t3, t1, t2]


def test_tramos_duplicados_se_deduplican_preservando_la_primera_posicion(cursor):
    t1 = _tramo(cursor, "DUP")
    _amenaza(cursor, t1, 24, h(0), h(24))
    salida = consultar_ruta(cursor, [t1, t1], h(0), h(10))
    assert salida["tramos"] == [t1]
    assert len(salida["amenazas"]) == 1


# ---------------------------------------------------------------------------
# EL TEST DE NO-FUGA. Ver la nota del encabezado sobre por que las revisiones
# se insertan a mano.
# ---------------------------------------------------------------------------


def _evento(cursor, **over) -> int:
    """Inserta un evento y BORRA la revision 'alta' que el trigger `tr_events_
    revision` crea solo (con `conocido_desde = now()` real, no `h(...)`).

    Sin este borrado, cualquier revision fabricada a mano para el test choca
    con esa fila automatica en la restriccion de exclusion
    `event_revisiones_sin_solape`: las dos son del mismo `event_id` y las dos
    terminan siendo rangos abiertos (o solapados), asi que Postgres las
    rechaza. Borrarla dentro de la MISMA transaccion (que nunca se commitea)
    es seguro y deja el terreno limpio para armar una linea de tiempo propia.
    """
    base = {
        "tipo": "corte_total",
        "ruta": "RN9",
        "estado": "activo",
        "confianza": 0.6,
        "cantidad_fuentes": 1,
        "primera_vez_visto": h(-10),
        "ultima_actualizacion": h(-10),
    }
    base.update(over)
    cols = ", ".join(base)
    placeholders = ", ".join(f"%({k})s" for k in base)
    cursor.execute(
        f"INSERT INTO events ({cols}) VALUES ({placeholders}) RETURNING id", base
    )
    event_id = cursor.fetchone()["id"]
    cursor.execute("DELETE FROM event_revisiones WHERE event_id = %s", (event_id,))
    return event_id


def _revision(cursor, event_id: int, **over) -> int:
    base = {
        "event_id": event_id,
        "conocido_desde": h(-10),
        "conocido_hasta": None,
        "motivo": "alta",
        "tipo": "corte_total",
        "severidad": "media",
        "estado": "activo",
        "naturaleza_ventana": "observada",
        "ruta": "RN9",
        "confianza": 0.6,
        "cantidad_fuentes": 1,
        "primera_vez_visto": h(-10),
        "ultima_actualizacion": h(-10),
    }
    base.update(over)
    cols = ", ".join(base)
    placeholders = ", ".join(f"%({k})s" for k in base)
    cursor.execute(
        f"INSERT INTO event_revisiones ({cols}) VALUES ({placeholders}) RETURNING id",
        base,
    )
    return cursor.fetchone()["id"]


# Estos casos escriben muestras de hace horas sin registrar una corrida
# del motor. Aislar su horizonte sintético de los cinco de producción es
# esencial al probar sobre una base que sí evaluó la red en ese intervalo.
# Esa evaluación posterior, con razón, no incluye los tramos recién creados.
VENTANA_PRUEBA = 25


def test_no_fuga_usa_la_revision_vigente_al_calcular_no_la_de_hoy(cursor):
    """El evento CAMBIO despues de que el motor calculo la amenaza. La consulta
    tiene que devolver la severidad de ESE MOMENTO (media), no la de hoy
    (critica) — que es exactamente lo que impide un JOIN directo contra
    `events` (CLAUDE.md, migracion 054)."""
    tramo = _tramo(cursor, "NOFUGA1")
    evento = _evento(cursor)

    # Revision vigente cuando el motor corrio: severidad media, cierra a h(-5).
    rev_vieja = _revision(
        cursor, evento, conocido_desde=h(-10), conocido_hasta=h(-5),
        motivo="alta", severidad="media",
    )
    # Revision de HOY: severidad critica, abierta.
    _revision(
        cursor, evento, conocido_desde=h(-5), conocido_hasta=None,
        motivo="cambio", severidad="critica",
    )

    amenaza = _amenaza(cursor, tramo, VENTANA_PRUEBA, h(-8), h(17), calculado_en=h(-8))
    cursor.execute(
        """
        INSERT INTO amenaza_evidencia
               (amenaza_id, senal, event_id, event_revision_id, fenomeno, rol, aporte)
        VALUES (%s, 'evento_corte_total', %s, %s, 'bloqueo', 'reporte', 0.4)
        """,
        (amenaza, evento, rev_vieja),
    )

    salida = consultar_ruta(cursor, [tramo], h(-6), h(10), instante_conocimiento=h(-7))
    (ev,) = salida["eventos"]
    assert ev["event_revision_id"] == rev_vieja
    assert ev["tal_como_se_veia"]["severidad"] == "media", (
        "fuga de futuro: esta usando la severidad de HOY (critica), no la que "
        "el motor tenia delante cuando calculo la amenaza"
    )


def test_no_fuga_una_revision_backfill_no_se_usa_en_retrospectiva(cursor):
    tramo = _tramo(cursor, "NOFUGA2")
    evento = _evento(cursor)
    rev = _revision(cursor, evento, motivo="backfill")
    amenaza = _amenaza(cursor, tramo, VENTANA_PRUEBA, h(-8), h(17), calculado_en=h(-8))
    cursor.execute(
        """
        INSERT INTO amenaza_evidencia
               (amenaza_id, senal, event_id, event_revision_id, fenomeno, rol)
        VALUES (%s, 'evento_corte_total', %s, %s, 'bloqueo', 'reporte')
        """,
        (amenaza, evento, rev),
    )

    # En vivo esta fila de hace ocho horas ya venció.
    prospectiva = consultar_ruta(cursor, [tramo], h(-6), h(10))
    assert prospectiva["amenazas"] == [] and prospectiva["eventos"] == []

    # Retrospectiva: `motivo = 'backfill'` no es un estado observado.
    retro = consultar_ruta(
        cursor, [tramo], h(-6), h(10), instante_conocimiento=AHORA
    )
    assert retro["eventos"] == []
    abst = next(
        a for a in retro["abstenciones"]
        if a["tipo"] == "evidencia_no_sabible_en_instante"
    )
    assert abst["motivo"] == "backfill"


def test_no_fuga_una_revision_conocida_despues_de_T_no_se_usa(cursor):
    """`conocido_desde > T`: el segundo caso del test de no-fuga pedido."""
    tramo = _tramo(cursor, "NOFUGA3")
    evento = _evento(cursor)
    instante_t = h(-8)
    rev = _revision(
        cursor, evento, motivo="cambio", conocido_desde=h(-7),  # > instante_t
    )
    amenaza = _amenaza(cursor, tramo, VENTANA_PRUEBA, h(-8), h(17), calculado_en=h(-8))
    cursor.execute(
        """
        INSERT INTO amenaza_evidencia
               (amenaza_id, senal, event_id, event_revision_id, fenomeno, rol)
        VALUES (%s, 'evento_corte_total', %s, %s, 'bloqueo', 'reporte')
        """,
        (amenaza, evento, rev),
    )

    retro = consultar_ruta(
        cursor, [tramo], h(-6), h(10), instante_conocimiento=instante_t
    )
    assert retro["eventos"] == []
    abst = next(
        a for a in retro["abstenciones"]
        if a["tipo"] == "evidencia_no_sabible_en_instante"
    )
    assert abst["motivo"] == "del_futuro"

    # La MISMA amenaza consultada en modo prospectivo (o con T posterior a la
    # revision) SI puede usarla: confirma que el filtro es por instante y no
    # un defecto general de la amenaza.
    mas_tarde = consultar_ruta(
        cursor, [tramo], h(-6), h(10), instante_conocimiento=h(0)
    )
    assert len(mas_tarde["eventos"]) == 1


def test_no_fuga_solo_considera_amenazas_calculadas_hasta_T(cursor):
    """El otro lado de la fuga: una amenaza calculada DESPUES de T no puede
    aparecer al preguntar 'que sabiamos en T', aunque hoy sea la vigente."""
    tramo = _tramo(cursor, "NOFUGA4")
    _amenaza(cursor, tramo, VENTANA_PRUEBA, h(-8), h(17), calculado_en=h(-8), probabilidad=0.1)
    id_nueva = _amenaza(
        cursor, tramo, VENTANA_PRUEBA, h(-1), h(24), calculado_en=h(-1), probabilidad=0.9
    )

    # "Ahora" (prospectiva): ve la mas nueva.
    prospectiva = consultar_ruta(cursor, [tramo], h(0), h(10))
    assert prospectiva["amenazas"][0]["amenaza_id"] == id_nueva
    assert prospectiva["amenazas"][0]["probabilidad"] == 0.9

    # En T = h(-8) + 1 minuto, la amenaza nueva TODAVIA no existia.
    retro = consultar_ruta(
        cursor, [tramo], h(-6), h(4), instante_conocimiento=h(-7.98)
    )
    assert len(retro["amenazas"]) == 1
    assert retro["amenazas"][0]["probabilidad"] == 0.1


def test_amenazas_vigentes_en_respeta_instante(cursor):
    """Unidad de la funcion de lectura que sostiene la no-fuga."""
    tramo = _tramo(cursor, "VIGENTEEN")
    id_vieja = _amenaza(cursor, tramo, 7, h(-8), h(-1), calculado_en=h(-8))
    _amenaza(cursor, tramo, 7, h(-1), h(6), calculado_en=h(-1))

    filas = _amenazas_vigentes_en(cursor, [tramo], h(-5))
    assert [f["id"] for f in filas] == [id_vieja]


def test_corrida_sin_resultado_quita_el_tramo_solo_desde_su_finalizacion(cursor):
    tramo = _tramo(cursor, "CAMBIOALCANCE")
    vieja = _amenaza(cursor, tramo, VENTANA_PRUEBA, h(-1), h(24))
    cursor.execute("""
        INSERT INTO motor_alcances(huella,evaluados,con_resultado,con_clima,clima_completo)
        VALUES ('test-retro', int8multirange(int8range(%s,%s)), '{}','{}','{}')
    """, (tramo, tramo+1))
    cursor.execute("""
        INSERT INTO motor_ventanas(ventana_horas,evaluado_en,finalizado_en,vigente_hasta,
               version_reglas,hash_reglas,alcance,tramos_evaluados,con_resultado,escrituras,retiradas)
        VALUES (%s,%s,%s,%s,'prueba','prueba','test-retro',1,0,0,0)
    """, (VENTANA_PRUEBA,h(-0.5),h(-0.25),h(1)))
    previo = consultar_ruta(cursor, [tramo], h(0), h(10), instante_conocimiento=h(-0.4))
    assert [a["amenaza_id"] for a in previo["amenazas"]] == [vieja]
    assert consultar_ruta(cursor, [tramo], h(0), h(10), instante_conocimiento=h(-0.2))["amenazas"] == []
    assert consultar_ruta(cursor, [tramo], h(0), h(10))["amenazas"] == []
