"""Las tres metricas de calidad del backtest: lead time, error espacial, Brier.

Archivo aparte de `test_backtest.py` a proposito: ahi viven los tres resultados
originales (deteccion / prediccion / acierto) y aca lo que mide si eso SIRVE.

Lo que estos tests protegen, en una linea cada uno:

  * que el lead time no cuente un aviso emitido DESPUES del hecho, ni un aviso
    que se apoya en una revision que en ese momento no existia (no-fuga);
  * que "el inicio lo declaro la fuente" se lea de `event_revisiones` y no del
    `events` de hoy — y que una revision `backfill` NO cuente como declaracion,
    aunque `events` diga exactamente lo mismo;
  * que el error espacial no premie una escopeta: el minimo se publica junto a
    cuantos tramos se marcaron;
  * que el Brier no lea la AUSENCIA de un impacto como un cero.

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.backtest import (
    BINS_PROBABILIDAD,
    GLOSA_MOTIVO,
    MOTIVOS,
    MUESTRA_MINIMA_DISTRIBUCION,
    RADIO_ERROR_ESPACIAL_KM,
    _Distribucion,
    bin_de_probabilidad,
    calcular_brier,
    calcular_error_espacial,
    calcular_lead_time,
    correr,
    desenlace_de_amenaza,
    episodios_con_inicio_declarado,
    percentil,
    puntaje_brier,
    resumen_distribucion,
)

AHORA = datetime.now(timezone.utc)
GRACIA = timedelta(hours=6)


# ---------------------------------------------------------------------------
# ayudas
# ---------------------------------------------------------------------------


def _amenaza(id_: int, tramo: int, calculado_en, desde, hasta, **extra) -> dict:
    base = {
        "id": id_,
        "tramo_id": tramo,
        "ventana_horas": 24,
        "calculado_en": calculado_en,
        "desde": desde,
        "hasta": hasta,
        "estado": "WATCH",
        "probabilidad": 0.5,
        "forzada_por_cierre": False,
    }
    base.update(extra)
    return base


def _episodio(tramo: int, desde, hasta=None, hecho: int | None = 7, **extra) -> dict:
    base = {
        "tramo_id": tramo,
        "hecho_id": hecho,
        "desde": desde,
        "hasta": hasta or desde + timedelta(hours=2),
        "consecuencia": "corte_total",
        "region": "cuyo",
        "tipo_hecho": "corte_total",
        "verificado": False,
    }
    base.update(extra)
    return base


def _por_tramo(amenazas: list[dict]) -> dict[int, list[dict]]:
    salida: dict[int, list[dict]] = {}
    for a in amenazas:
        salida.setdefault(a["tramo_id"], []).append(a)
    return salida


def _lead(reales, amenazas, declarados, **kw):
    kw.setdefault("gracia", GRACIA)
    kw.setdefault("horas_de_historia", 10_000.0)
    kw.setdefault("ventana_maxima_horas", 24)
    kw.setdefault("motivos_base", [])
    return calcular_lead_time(
        reales, _por_tramo(amenazas), kw.pop("evidencia", {}), declarados, **kw
    )


# ---------------------------------------------------------------------------
# Distribuciones (puras)
# ---------------------------------------------------------------------------


def test_percentil_replica_percentile_cont_de_postgres():
    """El mismo dato en SQL y en Python tiene que dar el mismo numero, o cada
    tablero muestra un percentil distinto y nadie sabe cual creer."""
    datos = [1.0, 2.0, 3.0, 4.0]
    assert percentil(datos, 0.5) == 2.5
    assert percentil(datos, 0.0) == 1.0
    assert percentil(datos, 1.0) == 4.0
    # Interpolacion lineal: pos = 3 * 0.1 = 0.3 entre 1 y 2.
    assert round(percentil(datos, 0.1), 4) == 1.3
    assert percentil([], 0.5) is None
    assert percentil([7.0], 0.9) == 7.0


def test_la_distribucion_nunca_es_un_promedio():
    """Un promedio mezcla un pronostico de nieve a 48 h con un corte reportado
    10 minutos antes y no describe a ninguno de los dos."""
    r = resumen_distribucion([48.0, 0.16])
    assert "promedio" not in r and "media" not in r
    assert set(r) == {"n", "minimo", "p10", "mediana", "p90", "maximo"}
    assert r["minimo"] == 0.16 and r["maximo"] == 48.0


def test_sin_muestra_la_distribucion_es_none_y_no_cero():
    r = resumen_distribucion([])
    assert r["n"] == 0
    assert r["mediana"] is None and r["p10"] is None and r["p90"] is None


def test_una_celda_con_pocas_observaciones_no_publica_percentiles():
    """Con 3 datos, el p10 ES el minimo: no describe una cola, describe la
    muestra. La cuenta cruda sobrevive porque es cierta."""
    d = _Distribucion()
    for v in (1.0, 2.0, 3.0):
        d.sumar("cordillera", v)
    for v in range(MUESTRA_MINIMA_DISTRIBUCION):
        d.sumar("cuyo", float(v))
    r = d.resultado()
    assert r["cordillera"]["mediana"] is None
    assert r["cordillera"]["n"] == 3
    assert r["cordillera"]["observado"]["mediana"] == 2.0
    assert r["cuyo"]["mediana"] is not None


def test_bloqueada_la_metrica_el_desglose_tampoco_publica_percentiles():
    d = _Distribucion()
    for v in range(MUESTRA_MINIMA_DISTRIBUCION + 5):
        d.sumar("cuyo", float(v))
    assert d.resultado(bloqueado=True)["cuyo"]["mediana"] is None
    assert d.resultado(bloqueado=True)["cuyo"]["observado"]["mediana"] is not None


# ---------------------------------------------------------------------------
# LEAD TIME
# ---------------------------------------------------------------------------


def test_el_lead_time_se_mide_al_primer_cruce_que_habria_servido():
    inicio = AHORA
    ep = _episodio(1, inicio)
    amenazas = [
        _amenaza(1, 1, inicio - timedelta(hours=10), inicio - timedelta(hours=10), inicio + timedelta(hours=2)),
        _amenaza(2, 1, inicio - timedelta(hours=3), inicio - timedelta(hours=3), inicio + timedelta(hours=2)),
    ]
    r = _lead([ep], amenazas, {(7, inicio)})
    assert r["n"] == 1
    assert r["observado"]["mediana"] == 10.0


def test_un_aviso_emitido_despues_del_hecho_no_da_lead_time():
    """NO-FUGA. Es el corazon del asunto: un aviso emitido con el resultado a la
    vista no anticipo nada, y sumarlo daria lead time negativo o inventado."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    tarde = _amenaza(1, 1, inicio + timedelta(hours=1), inicio, inicio + timedelta(hours=5))
    r = _lead([ep], [tarde], {(7, inicio)})
    assert r["n"] == 0
    assert r["episodios_sin_aviso_previo"] == 1


def test_un_aviso_cuya_ventana_no_cubre_el_inicio_no_da_lead_time():
    """Avisar a las 8 para las 9 no es haber avisado de lo que paso a las 20."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    corta = _amenaza(
        1, 1, inicio - timedelta(hours=12), inicio - timedelta(hours=12),
        inicio - timedelta(hours=11),
    )
    assert _lead([ep], [corta], {(7, inicio)})["n"] == 0


def test_el_lead_time_de_una_ventana_no_declarada_no_es_lead_time():
    """Si `impacto.desde` es nuestro `primera_vez_visto`, la resta mide la
    distancia entre la corrida del motor y NUESTRA ingesta: sale positiva por el
    solo hecho de que el motor corrio antes de bajar el documento."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 1, inicio - timedelta(hours=4), inicio - timedelta(hours=4), inicio + timedelta(hours=1))
    r = _lead([ep], [aviso], set())  # nadie declaro el inicio
    assert r["n"] == 0
    assert r["de_nuestra_lectura"]["observado"]["n"] == 1
    assert r["de_nuestra_lectura"]["observado"]["mediana"] == 4.0
    assert "sin_ventana_declarada_por_la_fuente" in r["motivos"]
    # ...y no se promedian: la metrica sigue vacia.
    assert r["mediana"] is None


def test_el_lead_time_se_desglosa_por_fenomeno_y_por_rol():
    """Cada eje mide SU primer cruce: "la nieve nos dio 30 h y la crecida 4" son
    dos afirmaciones, no el promedio de las dos."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    nieve = _amenaza(1, 1, inicio - timedelta(hours=30), inicio - timedelta(hours=30), inicio + timedelta(hours=1))
    crecida = _amenaza(2, 1, inicio - timedelta(hours=4), inicio - timedelta(hours=4), inicio + timedelta(hours=1))
    evidencia = {
        1: {"fenomenos": ["nieve"], "roles": ["pronostico"], "del_futuro": 0},
        2: {"fenomenos": ["crecida"], "roles": ["observacion"], "del_futuro": 0},
    }
    r = _lead([ep], [nieve, crecida], {(7, inicio)}, evidencia=evidencia)
    assert r["por_fenomeno"]["nieve"]["observado"]["mediana"] == 30.0
    assert r["por_fenomeno"]["crecida"]["observado"]["mediana"] == 4.0
    assert r["por_rol"]["pronostico"]["observado"]["mediana"] == 30.0
    assert r["por_rol"]["observacion"]["observado"]["mediana"] == 4.0


def test_una_amenaza_sin_fenomeno_no_se_reparte_entre_los_fenomenos():
    """`amenaza_evidencia.fenomeno` es NULL en las señales de evento: repartirlo
    seria inventar la causa."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 1, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
    r = _lead([ep], [aviso], {(7, inicio)}, evidencia={1: {"fenomenos": None, "roles": None}})
    assert list(r["por_fenomeno"]) == ["sin_fenomeno"]
    assert list(r["por_rol"]) == ["sin_rol"]


def test_con_poca_historia_el_horizonte_esta_censurado_y_se_dice():
    """Con 38 h de historia no se puede observar un lead time de 72 h ni aunque
    el motor lo haya dado: el p90 seria un artefacto de cuando arranco todo."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 1, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
    r = _lead([ep], [aviso], {(7, inicio)}, horas_de_historia=38.0, ventana_maxima_horas=168)
    assert r["horizonte"]["censurado"] is True
    assert "horizonte_censurado_por_historia" in r["motivos"]
    assert r["mediana"] is None


def test_con_muestra_suficiente_y_sin_bloqueos_el_lead_time_se_publica():
    """La contraprueba: la metrica no esta rota, esta bloqueada por los datos."""
    inicio = AHORA
    reales, amenazas, declarados = [], [], set()
    for i in range(MUESTRA_MINIMA_DISTRIBUCION):
        arranque = inicio + timedelta(minutes=i)
        reales.append(_episodio(i, arranque, hecho=100 + i))
        amenazas.append(
            _amenaza(i, i, arranque - timedelta(hours=5), arranque - timedelta(hours=5),
                     arranque + timedelta(hours=1))
        )
        declarados.add((100 + i, arranque))
    r = _lead(reales, amenazas, declarados)
    assert r["motivos"] == []
    assert r["mediana"] == 5.0 and r["p10"] == 5.0 and r["p90"] == 5.0


# ---------------------------------------------------------------------------
# ERROR ESPACIAL
# ---------------------------------------------------------------------------


def _espacial(reales, amenazas, vecinos, **kw):
    kw.setdefault("gracia", GRACIA)
    kw.setdefault("motivos_base", [])
    return calcular_error_espacial(
        reales, _por_tramo(amenazas), kw.pop("evidencia", {}), vecinos,
        kw.pop("sin_geometria", set()), **kw
    )


def test_el_error_espacial_es_cero_cuando_el_tramo_marcado_es_el_del_impacto():
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 1, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
    r = _espacial([ep], [aviso], {1: [(1, 0.0)]})
    assert r["n"] == 1 and r["exactos"] == 1
    assert r["observado"]["mediana"] == 0.0


def test_con_varios_tramos_marcados_gana_el_mas_cercano_pero_la_amplitud_se_publica():
    """La lectura piadosa del minimo es una COTA INFERIOR del error. Sin
    `tramos_marcados` al lado, una escopeta que marca media provincia pasa por
    punteria."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    avisos = [
        _amenaza(i, tramo, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
        for i, tramo in enumerate((2, 3, 4), start=1)
    ]
    r = _espacial([ep], avisos, {1: [(2, 10.0), (3, 25.0), (4, 60.0)]})
    assert r["observado"]["mediana"] == 10.0
    assert r["exactos"] == 0
    assert r["tramos_marcados"]["maximo"] == 3.0


def test_un_aviso_fuera_del_radio_no_es_error_de_lugar_sino_ausencia_de_aviso():
    """Llamar "error espacial de 900 km" a un aviso en otra punta del pais seria
    inventar una distancia: no fue un intento de avisar de esto."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 9, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
    r = _espacial([ep], [aviso], {1: []})  # el vecino quedo fuera del radio
    assert r["n"] == 0
    assert r["sin_aviso_en_el_radio"] == 1
    assert r["radio_km"] == RADIO_ERROR_ESPACIAL_KM


def test_un_aviso_posterior_al_impacto_no_cuenta_como_punteria():
    """NO-FUGA del error espacial: si valiera un aviso emitido despues, se
    estaria midiendo la punteria de un tiro hecho con el resultado a la vista."""
    inicio = AHORA
    ep = _episodio(1, inicio)
    tarde = _amenaza(1, 2, inicio + timedelta(hours=1), inicio, inicio + timedelta(hours=5))
    r = _espacial([ep], [tarde], {1: [(2, 10.0)]})
    assert r["n"] == 0 and r["sin_aviso_en_el_radio"] == 1


def test_un_tramo_sin_geometria_es_un_hueco_contable_y_no_un_error_de_cero():
    inicio = AHORA
    ep = _episodio(1, inicio)
    aviso = _amenaza(1, 1, inicio - timedelta(hours=2), inicio - timedelta(hours=2), inicio + timedelta(hours=1))
    r = _espacial([ep], [aviso], {1: [(1, 0.0)]}, sin_geometria={1})
    assert r["n"] == 0
    assert r["episodios_sin_geometria_de_tramo"] == 1


# ---------------------------------------------------------------------------
# BRIER
# ---------------------------------------------------------------------------


def test_el_puntaje_brier_es_el_error_cuadratico_medio():
    assert puntaje_brier([(1.0, 1), (0.0, 0)]) == 0.0
    assert puntaje_brier([(1.0, 0)]) == 1.0
    assert puntaje_brier([(0.5, 1), (0.5, 0)]) == 0.25
    # Sin pares no es 0 (que seria "perfecto"): no existe.
    assert puntaje_brier([]) is None


def test_los_bins_de_calibracion_son_fijos_y_no_cuantiles_de_la_muestra():
    """Con cuantiles los bins se mueven en cada corrida y la serie deja de ser
    comparable con la de la semana anterior."""
    assert BINS_PROBABILIDAD[0] == 0.0 and BINS_PROBABILIDAD[-1] == 1.0
    assert bin_de_probabilidad(0.0) == "0.0-0.2"
    assert bin_de_probabilidad(0.401) == "0.4-0.6"
    assert bin_de_probabilidad(0.8) == "0.8-1.0"
    assert bin_de_probabilidad(1.0) == "0.8-1.0"


def test_la_ausencia_de_un_impacto_no_es_un_cero():
    """El error clasico que infla toda calibracion: un negativo no observado no
    es un negativo, es un punto ciego."""
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + timedelta(hours=6))
    assert desenlace_de_amenaza(a, [], [], GRACIA) is None


def test_el_cero_sale_de_un_negativo_observado_y_el_uno_de_un_impacto():
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + timedelta(hours=6))
    positivo = _episodio(1, AHORA + timedelta(hours=1))
    negativo = _episodio(1, AHORA, a["hasta"], hecho=None,
                         consecuencia="sin_impacto", verificado=True)
    assert desenlace_de_amenaza(a, [positivo], [], GRACIA) == 1
    assert desenlace_de_amenaza(a, [], [negativo], GRACIA) == 0
    # Si solapan los dos, gana el positivo: algo paso.
    assert desenlace_de_amenaza(a, [positivo], [negativo], GRACIA) == 1


def test_el_brier_cuenta_los_no_resueltos_aparte_y_no_los_puntua():
    amenazas = [
        _amenaza(1, 1, AHORA, AHORA, AHORA + timedelta(hours=6)),
        _amenaza(2, 2, AHORA, AHORA, AHORA + timedelta(hours=6)),
    ]
    positivos = {1: [_episodio(1, AHORA + timedelta(hours=1))]}
    r = calcular_brier(amenazas, positivos, {}, gracia=GRACIA, motivos_base=[])
    assert r["pares_resueltos"] == 1
    assert r["sin_resolver"] == 1
    assert r["positivos"] == 1 and r["negativos_observados"] == 0


def test_sin_ceros_observados_el_brier_no_se_publica_aunque_de_un_numero_lindo():
    """Sobre puros positivos, un modelo que diga p=1 siempre saca 0,0000. El
    numero crudo viaja con su sesgo declarado y sin llamarse cota."""
    amenazas = [
        _amenaza(i, i, AHORA, AHORA, AHORA + timedelta(hours=6), probabilidad=1.0)
        for i in range(40)
    ]
    positivos = {i: [_episodio(i, AHORA + timedelta(hours=1))] for i in range(40)}
    r = calcular_brier(amenazas, positivos, {}, gracia=GRACIA, motivos_base=[])
    assert r["brier_sobre_pares_resueltos"] == 0.0
    assert r["brier"] is None
    assert "negativos_observados_insuficientes" in r["motivos"]
    assert r["sesgo"] == "optimista"


def test_un_acierto_forzado_por_un_cierre_confirmado_es_circular_y_se_cuenta():
    """El motor no predijo: le dijeron. La regla no esta mal, pero puntuarla
    como prediccion mide la ingesta coincidiendo consigo misma."""
    amenazas = [
        _amenaza(i, i, AHORA, AHORA, AHORA + timedelta(hours=6),
                 probabilidad=1.0, forzada_por_cierre=True)
        for i in range(40)
    ]
    positivos = {i: [_episodio(i, AHORA + timedelta(hours=1))] for i in range(40)}
    r = calcular_brier(amenazas, positivos, {}, gracia=GRACIA, motivos_base=[])
    assert r["circulares"]["total"] == 40
    assert r["circulares"]["forzados_por_cierre"] == 40
    assert "pares_resueltos_circulares" in r["motivos"]


def test_un_impacto_derivado_del_mismo_hecho_de_su_evidencia_es_circular():
    """`impactos` (mitad positiva) se deriva de `events`, y el motor lee
    `events`: sin este control el Brier calibra el modelo contra su entrada."""
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + timedelta(hours=6))
    positivos = {1: [_episodio(1, AHORA + timedelta(hours=1), hecho=99)]}
    r = calcular_brier(
        [a], positivos, {}, gracia=GRACIA,
        eventos_por_amenaza={1: {99}}, motivos_base=[],
    )
    assert r["circulares"]["del_mismo_hecho"] == 1
    assert r["circulares"]["forzados_por_cierre"] == 0


def test_los_motivos_nuevos_estan_en_el_vocabulario_cerrado_y_con_glosa():
    for m in (
        "muestra_insuficiente",
        "sin_ventana_declarada_por_la_fuente",
        "horizonte_censurado_por_historia",
        "negativos_observados_insuficientes",
        "pares_resueltos_insuficientes",
        "pares_resueltos_circulares",
    ):
        assert m in MOTIVOS
        assert GLOSA_MOTIVO[m]


# ---------------------------------------------------------------------------
# Contra la base
# ---------------------------------------------------------------------------


def _crear_evento(cur, **campos) -> int:
    base = {
        "tipo": "corte_total",
        "ruta": "RN9",
        "km_desde": 100,
        "km_hasta": 110,
        "severidad": "alta",
        "confianza": 0.70,
        "cantidad_fuentes": 1,
    }
    base.update(campos)
    columnas = ", ".join(base)
    marcadores = ", ".join(
        f"%({c})s::tipo_evento" if c == "tipo"
        else f"%({c})s::severidad" if c == "severidad"
        else f"%({c})s"
        for c in base
    )
    cur.execute(
        f"INSERT INTO events ({columnas}) VALUES ({marcadores}) RETURNING id", base
    )
    return cur.fetchone()["id"]


def test_el_inicio_declarado_se_lee_de_las_revisiones_y_no_del_events_de_hoy(cursor):
    """NO-FUGA, y la mas importante de las tres.

    `events` guarda el estado de HOY. Si el lead time preguntara ahi "¿la fuente
    declaro cuando empezo?", cualquier `ocurrido_desde` cargado despues del hecho
    convertiria retroactivamente una ventana nuestra en una ventana declarada, y
    con eso el sistema se acreditaria una anticipacion que nunca dio.

    La prueba: el mismo evento, con el mismo `events.ocurrido_desde`, deja de
    contar cuando su unica revision pasa a ser `backfill` — o sea cuando ninguna
    revision OBSERVADA sostiene esa declaracion.
    """
    inicio = AHORA - timedelta(hours=5)
    evento = _crear_evento(cursor, ocurrido_desde=inicio)
    episodio = {"hecho_id": evento, "desde": inicio}

    assert episodios_con_inicio_declarado(cursor, [episodio]) == {(evento, inicio)}

    cursor.execute(
        "UPDATE event_revisiones SET motivo = 'backfill' WHERE event_id = %s",
        (evento,),
    )
    cursor.execute("SELECT ocurrido_desde FROM events WHERE id = %s", (evento,))
    assert cursor.fetchone()["ocurrido_desde"] == inicio, "events no cambio"
    assert episodios_con_inicio_declarado(cursor, [episodio]) == set()


def test_un_inicio_que_no_coincide_con_ninguna_declaracion_no_cuenta(cursor):
    """`impactos.desde` cae a `primera_vez_visto` cuando la fuente no informo el
    inicio. Ese instante no figura en ninguna revision como `ocurrido_desde`."""
    evento = _crear_evento(cursor, ocurrido_desde=AHORA - timedelta(hours=5))
    episodio = {"hecho_id": evento, "desde": AHORA - timedelta(hours=2)}
    assert episodios_con_inicio_declarado(cursor, [episodio]) == set()


def _tramo(cur) -> int:
    cur.execute("SELECT id FROM red_vial WHERE geom IS NOT NULL ORDER BY id LIMIT 1")
    return cur.fetchone()["id"]


def test_una_amenaza_que_se_apoya_en_una_revision_del_futuro_queda_afuera(cursor):
    """NO-FUGA en la otra direccion: la evidencia.

    Una amenaza cuya revision de respaldo empieza a ser conocida DESPUES de que
    la amenaza se calculo se apoya en algo que en ese momento no existia. Deberia
    ser imposible (hoy son 0) y si aparece fabrica anticipacion de la nada, que
    es exactamente lo que estas tres metricas miden. Las tres la descartan y lo
    reportan; las tres originales la dejan pasar a proposito, para que su serie
    siga siendo comparable.
    """
    ventana = AHORA - timedelta(days=2)
    antes = correr(cursor, desde=ventana)

    tramo = _tramo(cursor)
    evento = _crear_evento(cursor, ocurrido_desde=AHORA - timedelta(hours=3))
    cursor.execute(
        """
        INSERT INTO amenazas (tramo_id, ventana_horas, calculado_en, desde, hasta,
                              probabilidad, estado, version_reglas)
        VALUES (%s, 24, %s, %s, %s, 0.5, 'WATCH', 'test')
        RETURNING id
        """,
        (tramo, AHORA - timedelta(hours=6), AHORA - timedelta(hours=6),
         AHORA + timedelta(hours=18)),
    )
    amenaza = cursor.fetchone()["id"]
    # El trigger de la migracion 054 resuelve la revision: como ninguna contiene
    # `calculado_en` (la del evento arranca despues), cae a la vigente, que es
    # justamente la del futuro.
    cursor.execute(
        "INSERT INTO amenaza_evidencia (amenaza_id, senal, event_id) "
        "VALUES (%s, 'evento_corte_total', %s) RETURNING event_revision_id",
        (amenaza, evento),
    )
    assert cursor.fetchone()["event_revision_id"] is not None

    despues = correr(cursor, desde=ventana)
    assert (despues["honestidad"]["amenazas_con_revision_del_futuro"]
            == antes["honestidad"]["amenazas_con_revision_del_futuro"] + 1)
    for clave in ("lead_time", "error_espacial", "brier"):
        assert (despues[clave]["amenazas_descartadas_por_evidencia_del_futuro"]
                == antes[clave]["amenazas_descartadas_por_evidencia_del_futuro"] + 1)
        # Y no entra al conjunto que se usa para medir.
        assert despues[clave]["amenazas_usadas"] == antes[clave]["amenazas_usadas"]


def test_correr_publica_el_numero_si_y_solo_si_no_hay_motivos(cursor):
    """La invariante del bloqueo, que es una propiedad del CODIGO.

    Deliberadamente NO afirma "hoy las tres estan bloqueadas": eso es una
    afirmacion sobre los DATOS de la base y vive en `test_auditoria_datos.py`
    (ver el commit ae16151 y `CLAUDE.md`). Con 42 dias de historia y una
    completitud firmada las tres van a empezar a publicar, y ese dia el test
    tiene que seguir verde porque el codigo no cambio.

    Lo que si es del codigo y no puede aflojarse: que el numero y los motivos no
    puedan coexistir. Un `mediana: 4.3` con `motivos: [muestra_insuficiente]` al
    lado es la planilla copiada sin la nota al pie, que es exactamente lo que la
    lista de motivos existe para hacer imposible.
    """
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    for clave, valor in (("lead_time", "mediana"), ("error_espacial", "mediana"),
                         ("brier", "brier")):
        bloque = r[clave]
        assert bloque["definicion"]
        for m in bloque["motivos"]:
            assert m in MOTIVOS, f"{clave}: motivo fuera del vocabulario cerrado"
        # El si y solo si, en las dos direcciones.
        if bloque["motivos"]:
            assert bloque[valor] is None, clave
        else:
            assert bloque[valor] is not None, clave
        assert r["calculable_por_metrica"][clave] == (not bloque["motivos"]), clave
    # El resumen machine-readable cubre las seis metricas, bloqueadas o no.
    assert set(r["calculable_por_metrica"]) == {
        "deteccion", "prediccion", "acierto", "lead_time", "error_espacial", "brier",
    }


def test_el_bloqueo_de_las_tres_de_calidad_no_arrastra_el_calculable_global(cursor):
    """`calculable` habla de deteccion/prediccion/acierto. Los huecos de las
    otras tres (faltan ceros observados, faltan ventanas declaradas) no se
    cierran esperando dias, y meterlos ahi haria descartar corridas enteras."""
    r = correr(cursor, desde=AHORA - timedelta(days=30))
    assert "negativos_observados_insuficientes" not in r["motivos"]
    assert "muestra_insuficiente" not in r["motivos"]


def test_las_tres_metricas_se_persisten_en_la_corrida(cursor):
    """`backtest_corridas.resultados` es jsonb justamente porque las metricas
    cambian de forma: las tres nuevas viajan sin migrar columnas."""
    from core.backtest import guardar

    r = correr(cursor, desde=AHORA - timedelta(days=2))
    id_corrida = guardar(cursor, r)
    cursor.execute(
        "SELECT resultados FROM backtest_corridas WHERE id = %s", (id_corrida,)
    )
    guardado = cursor.fetchone()["resultados"]
    for clave in ("lead_time", "error_espacial", "brier"):
        assert clave in guardado
    assert guardado["brier"]["definicion"]


def test_gracia_no_ensancha_el_pronostico_y_el_fin_es_excluyente():
    h = timedelta(hours=1)
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + 6*h)
    for t in (AHORA - h, AHORA, a["hasta"], a["hasta"] + h):
        ep = _episodio(1, t)
        assert _lead([ep], [a], {(7, t)})["n"] == 0
        assert desenlace_de_amenaza(a, [ep], [], GRACIA) is None
    dentro = AHORA + h
    assert _lead([_episodio(1, dentro)], [a], {(7, dentro)})["n"] == 1
    assert _lead([_episodio(1, dentro)], [dict(a, eventos_de_origen={7})], {(7, dentro)})["n"] == 0


def test_negativos_consecutivos_sin_hueco_deben_cubrir_toda_la_ventana():
    h = timedelta(hours=1)
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + 6*h)
    x = _episodio(1, AHORA - h, AHORA + h, consecuencia="sin_impacto", verificado=True)
    y = _episodio(1, AHORA + h, AHORA + 7*h, consecuencia="sin_impacto", verificado=True)
    assert desenlace_de_amenaza(a, [], [x], GRACIA) is None
    assert desenlace_de_amenaza(a, [], [y, x], GRACIA) == 0
    assert desenlace_de_amenaza(a, [], [x, dict(y, verificado=False)], GRACIA) is None
    assert desenlace_de_amenaza(a, [], [x, dict(y, desde=y["desde"] + timedelta(seconds=1))], GRACIA) is None


def test_corte_parcial_no_valida_una_probabilidad_de_intransitabilidad():
    a = _amenaza(1, 1, AHORA, AHORA, AHORA + timedelta(hours=6))
    ep = _episodio(1, AHORA + timedelta(hours=1), consecuencia="corte_parcial")
    brier = calcular_brier([a], {1: [ep]}, {}, gracia=GRACIA)
    assert brier["sin_resolver"] == 1 and not brier["positivos"]
