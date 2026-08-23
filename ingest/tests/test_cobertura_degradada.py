"""Cobertura degradada: "no pasa nada" y "no estamos mirando" dejan de ser lo mismo.

`cobertura_fuentes.atraso_ciclos` existía desde la migración 039 y sólo lo leía
la pantalla. Un tramo cuya fuente vial llevaba diez ciclos sin publicar se
calculaba exactamente igual que uno al día: el silencio de una fuente caída
entraba al motor con la misma cara que la calma. Es el modo de falla clásico de
cualquier observatorio, y el proyecto ya lo rechaza para las alertas ("una
ausencia de alerta no autoriza el despacho") pero no lo aplicaba acá.

EL TEST QUE JUSTIFICA EL ARCHIVO NO ES EL GOLDEN, ES EL DE NO-REGRESIÓN.
`test_marcar_la_cobertura_NO_cambia_el_estado_ni_la_probabilidad` es el que
sostiene la decisión de diseño entera: la cobertura degradada **declara, no
decide**. No hay estado nuevo en el enum, no hay penalidad y no hay bloqueo; la
amenaza marcada es la MISMA amenaza, calculada con menos evidencia disponible.
Si alguna vez alguien "mejora" esto bajando la probabilidad o forzando un
estado, ese test se cae, y tiene que caerse: sería mezclar dos ejes —cuán
probable es el corte y cuánto pudimos mirar— que son independientes y que el
backtest necesita separados. Un tramo mal cubierto no es un tramo más peligroso.

El golden (`test_una_fuente_vial_atrasada_marca_la_amenaza_y_la_nombra`) usa
Postgres a través del fixture `cursor`, que siempre hace rollback: el atraso
sale de la vista real de la migración 039, no de un diccionario inventado, para
que el número que marca el motor sea EL MISMO que muestra `/cobertura`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.probabilidad import (
    Amenaza,
    Aporte,
    CLAVE_FUENTE_POR_SENAL,
    _leer_atraso_fuentes,
    anotar_cobertura,
    cargar_reglas,
    cobertura_de_aportes,
    fuentes_de_aporte,
    fuentes_degradadas,
    hash_reglas_contenido,
)

AHORA = datetime(2026, 8, 17, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def cfg():
    return cargar_reglas()


def _amenaza(aportes: list[Aporte], **extra) -> Amenaza:
    return Amenaza(
        tramo_id=1,
        ventana_horas=24,
        desde=AHORA,
        hasta=AHORA + timedelta(hours=24),
        probabilidad=extra.pop("probabilidad", 0.42),
        estado=extra.pop("estado", "WATCH"),
        forzada_por_cierre=False,
        aportes=aportes,
        **extra,
    )


def _aporte_evento(fuente: str, tipo: str = "corte_total") -> Aporte:
    """Un aporte de evento como lo arma `aporte_evento`: fuentes en el detalle."""
    return Aporte(
        senal=f"evento_{tipo}",
        valor=0.42,
        detalle={"event_id": 7, "tipo": tipo, "fuentes": [fuente]},
        fenomeno="bloqueo",
        rol="reporte",
    )


def _atraso(clave: str, ciclos: float | None, frecuencia: int = 30) -> dict:
    """Una fuente que corre Y trae datos: los dos atrasos son el mismo.

    Modela lo que devuelve `cobertura_fuentes`, que desde la migración 078 trae
    DOS familias de columnas: las de proceso (`ultima_corrida`, `atraso_ciclos`) y
    las de datos (`ultima_corrida_ok`, `atraso_ciclos_ok`). Para una fuente sana
    coinciden, y por eso los tests viejos siguen diciendo lo mismo que decían.
    Para una que corre y falla, no — y eso lo modela `_atraso_fallando`.
    """
    return {
        clave: {
            "clave": clave,
            "activa": True,
            "frecuencia_minutos": frecuencia,
            "ultima_corrida": None if ciclos is None else AHORA,
            "atraso_ciclos": ciclos,
            "ultima_corrida_ok": None if ciclos is None else AHORA,
            "atraso_ciclos_ok": ciclos,
            "corridas_fallidas": 0,
        }
    }


def _atraso_fallando(
    clave: str,
    ciclos_proceso: float,
    ciclos_datos: float | None,
    frecuencia: int = 30,
    fallidas: int = 12,
) -> dict:
    """Una fuente que CORRE al día y no trae nada: el caso `tomtom`/`clima`.

    `ciclos_datos = None` es "corrió muchas veces y nunca salió bien"; un número
    es "salió bien alguna vez, hace tanto". Los dos son ceguera y se nombran
    distinto, porque se arreglan en lugares distintos.
    """
    return {
        clave: {
            "clave": clave,
            "activa": True,
            "frecuencia_minutos": frecuencia,
            "ultima_corrida": AHORA,
            "atraso_ciclos": ciclos_proceso,
            "ultima_corrida_ok": None if ciclos_datos is None else AHORA,
            "atraso_ciclos_ok": ciclos_datos,
            "corridas_fallidas": fallidas,
        }
    }


# ---------------------------------------------------------------------------
# EL MAPEO fuente -> señal: el eslabón donde todo puede quedar mal en silencio
# ---------------------------------------------------------------------------


def test_la_senal_fija_resuelve_claves_de_sources_y_no_nombres_de_proveedor():
    """`CLAVE_FUENTE_POR_SENAL` tiene que ser cruzable contra `sources.clave`.

    Es el bug más fácil de escribir y el más difícil de ver: `FUENTE_POR_SENAL`
    (la tabla de la pantalla) dice "open-meteo", "viirs-firms", "glofas", y esas
    cadenas NO existen en `sources`. Con ellas el atraso saldría `None` para
    todas y la marca no se prendería nunca, sin error y sin log.
    """
    from core.registro import FUENTES

    for senal, claves in CLAVE_FUENTE_POR_SENAL.items():
        assert claves, senal
        for clave in claves:
            assert clave in FUENTES, (
                f"la señal '{senal}' apunta a '{clave}', que no es una clave de "
                "`sources` implementada"
            )


def test_las_senales_de_evento_sacan_la_fuente_del_detalle_y_no_de_la_tabla():
    """Un `evento_<tipo>` no está en el mapeo estático: sus fuentes son las reales."""
    ap = _aporte_evento("vialidad_nacional")
    assert ap.senal not in CLAVE_FUENTE_POR_SENAL
    assert fuentes_de_aporte(ap) == {"vialidad_nacional"}


def test_una_senal_con_dos_ojos_devuelve_los_dos():
    """`rio_umbral` llega por `ina` (umbral) y por `ina_wfs` (densidad)."""
    ap = Aporte(senal="rio_umbral", valor=0.3, fenomeno="crecida", rol="observacion")
    assert fuentes_de_aporte(ap) == {"ina", "ina_wfs"}


# ---------------------------------------------------------------------------
# EL TOPE
# ---------------------------------------------------------------------------


def test_el_tope_es_estricto_y_sale_del_yaml(cfg):
    tope = float(cfg["cobertura"]["atraso_maximo_ciclos"])
    assert fuentes_degradadas(_atraso("x", tope), {"x"}, cfg) == {}
    assert set(fuentes_degradadas(_atraso("x", tope + 0.01), {"x"}, cfg)) == {"x"}


def test_una_fuente_que_nunca_corrio_cuenta_como_ciega(cfg):
    """El caso `dvba`: activa, nombrada en las reglas, cero corridas."""
    ciegas = fuentes_degradadas(_atraso("dvba", None, frecuencia=720), {"dvba"}, cfg)
    assert ciegas["dvba"]["motivo"] == "sin_corridas"


# ---------------------------------------------------------------------------
# CORRER NO ES TRAER DATOS (migración 078)
# ---------------------------------------------------------------------------


def test_una_fuente_que_corre_al_dia_y_no_trae_datos_esta_ciega(cfg):
    """El caso `tomtom`, y es el que motivó la migración 078.

    Medido el 2026-08-17: 12 errores `401 Unauthorized` seguidos, último dato el
    15/08 15:26. `cobertura_fuentes` decía `atraso_ciclos = 2,02` contra un tope
    de 3 —o sea **sana**— porque medía que el PROCESO había corrido; el 401
    refrescaba `ultima_corrida` igual que un éxito. `atraso_ciclos_ok` daba 9,45.

    La aserción que importa es la segunda: con el criterio viejo esto NO se
    marcaba. Si algún día alguien vuelve a decidir sobre `atraso_ciclos`, este
    test se pone rojo.
    """
    tope = float(cfg["cobertura"]["atraso_maximo_ciclos"])
    atrasos = _atraso_fallando("tomtom", ciclos_proceso=2.02, ciclos_datos=9.45,
                               frecuencia=180, fallidas=13)
    ciegas = fuentes_degradadas(atrasos, {"tomtom"}, cfg)
    assert ciegas["tomtom"]["motivo"] == "atrasada"
    assert atrasos["tomtom"]["atraso_ciclos"] <= tope, (
        "el atraso de PROCESO estaba por debajo del tope: es lo que la hacía "
        "pasar por sana"
    )


def test_una_fuente_que_corrio_y_nunca_salio_bien_se_llama_distinto(cfg):
    """`nunca_ok` no es `sin_corridas`, y la diferencia es accionable.

    "No corre" manda a mirar el scheduler o el registro; "corre y siempre falla"
    manda a mirar una credencial o un formato. Llamarlos igual haría que el
    operador busque en el lugar equivocado.
    """
    atrasos = _atraso_fallando("x", ciclos_proceso=0.5, ciclos_datos=None)
    ciegas = fuentes_degradadas(atrasos, {"x"}, cfg)
    assert ciegas["x"]["motivo"] == "nunca_ok"
    assert ciegas["x"]["corridas_fallidas"] == 12


def test_el_detalle_publica_los_dos_atrasos_y_no_solo_el_que_decidio(cfg):
    """Sin el de proceso al lado, la marca no se puede diagnosticar.

    "9,47 ciclos sin datos" no distingue una fuente que nadie llama de una que se
    llama cada 3 horas y revienta. Los dos números juntos sí.
    """
    from core.probabilidad import cobertura_de_aportes

    atrasos = _atraso_fallando("vialidad_nacional", ciclos_proceso=1.0,
                              ciclos_datos=9.45, fallidas=13)
    cob = cobertura_de_aportes([_aporte_evento("vialidad_nacional")], [], atrasos, cfg)
    fila = next(f for f in cob["fuentes"] if f["clave"] == "vialidad_nacional")
    assert fila["atraso_ciclos_ok"] == 9.45
    assert fila["atraso_ciclos"] == 1.0
    assert fila["corridas_fallidas"] == 13


def test_una_fuente_sin_frecuencia_declarada_no_puede_atrasarse(cfg):
    """`reanalisis` es un backfill, no un latido: no tiene ciclo del que atrasarse."""
    atrasos = _atraso("reanalisis", None, frecuencia=0)
    assert fuentes_degradadas(atrasos, {"reanalisis"}, cfg) == {}


def test_una_fuente_que_no_alimenta_la_amenaza_no_la_marca(cfg):
    """El atraso de una fuente sólo pesa sobre los tramos que esa fuente mira."""
    amenaza = _amenaza([_aporte_evento("vialidad_nacional")])
    anotar_cobertura(amenaza, _atraso("vialidad_cordoba", 40.0), cfg)
    assert amenaza.cobertura_degradada is False


# ---------------------------------------------------------------------------
# LAS LECTURAS VERDES TAMBIÉN CUENTAN
# ---------------------------------------------------------------------------


def test_la_lectura_verde_de_una_fuente_ciega_marca_igual(cfg):
    """"La estación midió y no vio nada" exige que la estación siga publicando.

    Una lectura verde es la evidencia que sostiene la penalidad al pronóstico
    sin respaldo. Si viene de una fuente caída, no dice "no pasa nada": dice
    que la última vez que alguien miró fue hace mucho.
    """
    verde = Aporte(
        senal="viento_observado",
        valor=0.0,
        detalle={"estacion": "X", "nivel": "verde"},
        fenomeno="viento",
        rol="observacion",
    )
    amenaza = _amenaza([_aporte_evento("vialidad_nacional")], lecturas=[verde])
    anotar_cobertura(amenaza, _atraso("tiepre", 9.0, frecuencia=60), cfg)
    assert amenaza.cobertura_degradada is True
    assert amenaza.procedencia["cobertura"]["fuentes"][0]["clave"] == "tiepre"


# ---------------------------------------------------------------------------
# NO-REGRESIÓN: DECLARA, NO DECIDE. El test que sostiene el diseño.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("estado", "probabilidad"),
    [("INFO", 0.03), ("WATCH", 0.42), ("WARNING", 0.61), ("CRITICAL", 0.95)],
)
def test_marcar_la_cobertura_NO_cambia_el_estado_ni_la_probabilidad(
    cfg, estado, probabilidad
):
    """La amenaza marcada es la MISMA amenaza. Sin excepciones, en los 4 estados.

    Si este test se cae, no hay que arreglarlo: hay que revertir lo que lo
    rompió. Mezclar "cuán probable es el corte" con "cuánto pudimos mirar"
    destruye las dos métricas a la vez y hace inauditable el backtest, porque
    ninguna serie histórica podría distinguir una baja de riesgo real de una
    penalidad por cobertura.
    """
    aportes = [_aporte_evento("vialidad_nacional")]
    sana = _amenaza(list(aportes), estado=estado, probabilidad=probabilidad)
    ciega = _amenaza(list(aportes), estado=estado, probabilidad=probabilidad)

    anotar_cobertura(sana, _atraso("vialidad_nacional", 0.5), cfg)
    anotar_cobertura(ciega, _atraso("vialidad_nacional", 12.0), cfg)

    assert sana.cobertura_degradada is False
    assert ciega.cobertura_degradada is True
    # Lo único que puede diferir entre las dos es la marca y su detalle.
    assert ciega.estado == sana.estado == estado
    assert ciega.probabilidad == sana.probabilidad == probabilidad
    assert ciega.aportes == sana.aportes
    assert ciega.senales == sana.senales
    assert ciega.riesgo == sana.riesgo
    assert ciega.forzada_por_cierre == sana.forzada_por_cierre


def test_la_marca_no_pisa_lo_que_la_procedencia_ya_decia(cfg):
    """La 072 se cuelga de `procedencia` (061) sin llevarse puesto su contenido."""
    amenaza = _amenaza([_aporte_evento("vialidad_nacional")])
    amenaza.procedencia = {"composicion": "mixta", "clases": {"x": 1}}
    anotar_cobertura(amenaza, _atraso("vialidad_nacional", 12.0), cfg)
    assert amenaza.procedencia["composicion"] == "mixta"
    assert amenaza.procedencia["clases"] == {"x": 1}
    assert amenaza.procedencia["cobertura"]["degradada"] is True


def test_sin_evaluar_no_es_lo_mismo_que_cobertura_sana():
    """La amenaza recién construida arranca en `None`, no en `False`."""
    assert _amenaza([_aporte_evento("vialidad_nacional")]).cobertura_degradada is None


# ---------------------------------------------------------------------------
# EL DETALLE: nombrar la fuente, no sólo prender una luz
# ---------------------------------------------------------------------------


def test_el_detalle_nombra_la_fuente_con_su_atraso_senales_y_fenomenos(cfg):
    aportes = [_aporte_evento("vialidad_nacional")]
    cobertura = cobertura_de_aportes(
        aportes, [], _atraso("vialidad_nacional", 10.5), cfg
    )
    assert cobertura["degradada"] is True
    assert cobertura["fuentes_evaluadas"] == ["vialidad_nacional"]
    (fuente,) = cobertura["fuentes"]
    assert fuente["clave"] == "vialidad_nacional"
    assert fuente["motivo"] == "atrasada"
    assert fuente["atraso_ciclos"] == 10.5
    assert fuente["frecuencia_minutos"] == 30
    assert fuente["senales"] == ["evento_corte_total"]
    assert fuente["fenomenos"] == ["bloqueo"]


def test_el_denominador_incluye_las_fuentes_sanas(cfg):
    """"1 fuente ciega" no dice nada sin saber de cuántas."""
    aportes = [
        _aporte_evento("vialidad_nacional"),
        Aporte(senal="clima_lluvia", valor=0.2, fenomeno="lluvia", rol="pronostico"),
    ]
    atrasos = _atraso("vialidad_nacional", 10.0) | _atraso("clima", 0.4, frecuencia=480)
    cobertura = cobertura_de_aportes(aportes, [], atrasos, cfg)
    assert cobertura["fuentes_evaluadas"] == ["clima", "vialidad_nacional"]
    assert [f["clave"] for f in cobertura["fuentes"]] == ["vialidad_nacional"]


# ---------------------------------------------------------------------------
# GOLDEN, contra la base: el atraso sale de la vista de la migración 039
# ---------------------------------------------------------------------------


def test_una_fuente_vial_atrasada_marca_la_amenaza_y_la_nombra(cursor, cfg):
    """Fuente vial con atraso > tope ⇒ `cobertura_degradada = true` y la nombra.

    El atraso se lee de `cobertura_fuentes` y no se inventa: si alguien cambia
    la definición de `atraso_ciclos` en la vista, este test lo acompaña, que es
    exactamente lo que se quiere. Dos definiciones del atraso —una para la
    pantalla y otra para el motor— divergirían el día que alguien toque una.
    """
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES ('vialidad_de_prueba', 'Vialidad de prueba', 'scraper', 'oficial',
                30, true)
        RETURNING id
        """
    )
    source_id = cursor.fetchone()["id"]
    # Una corrida real (no dry-run) hace 10 horas: 20 ciclos de 30 min.
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, dry_run)
        VALUES (%s, now() - interval '10 hours', 'ok', false)
        """,
        (source_id,),
    )

    atrasos = _leer_atraso_fuentes(cursor)
    assert atrasos["vialidad_de_prueba"]["atraso_ciclos"] is not None
    assert float(atrasos["vialidad_de_prueba"]["atraso_ciclos"]) > 19

    amenaza = _amenaza([_aporte_evento("vialidad_de_prueba")])
    anotar_cobertura(amenaza, atrasos, cfg)

    assert amenaza.cobertura_degradada is True
    claves = [f["clave"] for f in amenaza.procedencia["cobertura"]["fuentes"]]
    assert claves == ["vialidad_de_prueba"]
    assert amenaza.estado == "WATCH", "la marca no puede tocar el estado"


def test_la_vista_no_confunde_una_corrida_fallida_con_un_dato(cursor, cfg):
    """GOLDEN DEL SQL, que es donde estaba el bug (migración 078).

    Se fabrica exactamente la forma de `tomtom`: una corrida OK vieja y varias
    fallidas recientes. Con la definición de la 039 —`max(iniciada_en)` sin filtrar
    por `estado`— la fuente salía **sana**, porque cada error refrescaba
    `ultima_corrida` igual que un éxito.

    Las tres aserciones importan por separado: que el atraso de proceso siga
    diciendo la verdad (el proceso corrió hace 5 min), que el de datos cuente
    desde el último éxito, y que la marca la decida el segundo. Y la cuarta es la
    que fija que esto era un bug y no una preferencia: con el criterio viejo, el
    atraso quedaba POR DEBAJO del tope.
    """
    tope = float(cfg["cobertura"]["atraso_maximo_ciclos"])
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES ('fuente_que_revienta', 'Fuente que revienta', 'api', 'tomtom',
                180, true)
        RETURNING id
        """
    )
    source_id = cursor.fetchone()["id"]
    # Un éxito hace 40 horas y cuatro errores, el último hace 5 minutos.
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, error_mensaje, dry_run)
        VALUES (%(s)s, now() - interval '40 hours', 'ok',    NULL,          false),
               (%(s)s, now() - interval '9 hours',  'error', 'HTTP 401',    false),
               (%(s)s, now() - interval '6 hours',  'error', 'HTTP 401',    false),
               (%(s)s, now() - interval '3 hours',  'error', 'HTTP 401',    false),
               (%(s)s, now() - interval '5 minutes','error', 'HTTP 401',    false)
        """,
        {"s": source_id},
    )

    atrasos = _leer_atraso_fuentes(cursor)
    info = atrasos["fuente_que_revienta"]

    # El proceso corrió hace 5 minutos, y eso sigue siendo cierto.
    assert float(info["atraso_ciclos"]) < 0.1
    # Los datos, en cambio, tienen 40 h: más de 13 ciclos de 180 min.
    assert float(info["atraso_ciclos_ok"]) > 13
    assert info["corridas_ok"] == 1 and info["corridas_fallidas"] == 4

    # Y ésta es la que dice que era un bug: con el criterio viejo, sana.
    assert float(info["atraso_ciclos"]) <= tope < float(info["atraso_ciclos_ok"])

    amenaza = _amenaza([_aporte_evento("fuente_que_revienta")])
    anotar_cobertura(amenaza, atrasos, cfg)
    assert amenaza.cobertura_degradada is True
    (fuente,) = amenaza.procedencia["cobertura"]["fuentes"]
    assert fuente["motivo"] == "atrasada"


def test_la_vista_separa_nunca_corrio_de_corrio_y_nunca_funciono(cursor, cfg):
    """`nunca_ok` contra `sin_corridas`: dos problemas, dos lugares donde mirar."""
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES ('fuente_siempre_rota', 'Fuente siempre rota', 'api', 'tomtom',
                60, true)
        RETURNING id
        """
    )
    source_id = cursor.fetchone()["id"]
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, error_mensaje, dry_run)
        VALUES (%(s)s, now() - interval '2 hours',  'error', 'credencial', false),
               (%(s)s, now() - interval '1 hour',   'error', 'credencial', false)
        """,
        {"s": source_id},
    )

    atrasos = _leer_atraso_fuentes(cursor)
    info = atrasos["fuente_siempre_rota"]
    assert info["ultima_corrida"] is not None, "corrió: eso no está en discusión"
    assert info["ultima_corrida_ok"] is None, "y nunca trajo nada"
    assert info["corridas_ok"] == 0

    ciegas = fuentes_degradadas(atrasos, {"fuente_siempre_rota"}, cfg)
    assert ciegas["fuente_siempre_rota"]["motivo"] == "nunca_ok"


def test_la_misma_fuente_al_dia_no_marca_nada(cursor, cfg):
    """El par del golden: sin él, un bug que marca SIEMPRE pasaría por aprobado."""
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES ('vialidad_de_prueba', 'Vialidad de prueba', 'scraper', 'oficial',
                30, true)
        RETURNING id
        """
    )
    source_id = cursor.fetchone()["id"]
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, dry_run)
        VALUES (%s, now() - interval '5 minutes', 'ok', false)
        """,
        (source_id,),
    )

    amenaza = _amenaza([_aporte_evento("vialidad_de_prueba")])
    anotar_cobertura(amenaza, _leer_atraso_fuentes(cursor), cfg)
    assert amenaza.cobertura_degradada is False


def test_se_persiste_la_marca_y_el_detalle_en_procedencia(cursor, cfg):
    """La columna de la 072 y el detalle en `procedencia` viajan en el mismo INSERT.

    Sin este test, un cambio en la lista de columnas de `_persistir` rompería la
    escritura y la única señal sería que la pantalla muestra "no evaluada" para
    siempre — un fallo silencioso dentro de la feature que existe para evitar
    fallos silenciosos.
    """
    from core.probabilidad import _persistir

    cursor.execute("SELECT id FROM red_vial ORDER BY id LIMIT 1")
    fila = cursor.fetchone()
    if fila is None:
        pytest.skip("`red_vial` vacía")

    amenaza = _amenaza([_aporte_evento("vialidad_nacional")])
    amenaza.tramo_id = fila["id"]
    amenaza.ventana_horas = 999  # ventana inventada: no colisiona con las reales
    anotar_cobertura(amenaza, _atraso("vialidad_nacional", 12.0), cfg)

    # La 134 sumo `hash_reglas` a la firma. Va el hash REAL de `cfg`: lo que la
    # columna tiene que poder contestar es con que reglas se calculo la fila.
    escritas = _persistir(
        cursor, [amenaza], AHORA, "test", hash_reglas_contenido(cfg), cfg, 999
    )
    assert escritas == 1

    cursor.execute(
        """
        SELECT cobertura_degradada, procedencia
          FROM amenazas
         WHERE ventana_horas = 999 AND calculado_en = %s
        """,
        (AHORA,),
    )
    guardada = cursor.fetchone()
    assert guardada["cobertura_degradada"] is True
    fuentes = guardada["procedencia"]["cobertura"]["fuentes"]
    assert [f["clave"] for f in fuentes] == ["vialidad_nacional"]


def test_pasar_a_calcularse_a_ciegas_fuerza_una_fila_nueva(cfg):
    """Es un cambio en lo que sabemos aunque la probabilidad no se mueva.

    Y es además lo que hace que la 072 se pueble sola: la fila vigente tiene
    `cobertura_degradada` NULL, así que la primera corrida después de migrar
    reescribe una vez cada tramo y después se asienta. Mismo mecanismo que usó
    `composicion` con la 061.
    """
    from core.probabilidad import cambio_significativo

    amenaza = _amenaza([_aporte_evento("vialidad_nacional")])
    anotar_cobertura(amenaza, _atraso("vialidad_nacional", 12.0), cfg)
    base = {
        "estado": amenaza.estado,
        "probabilidad": amenaza.probabilidad,
        "calculado_en": AHORA,
        "riesgo": None,
    }

    # Igual en todo salvo la marca: hay que escribir.
    assert cambio_significativo(base | {"cobertura_degradada": "false"}, amenaza, AHORA, cfg)
    # NULL (fila anterior a la 072) tampoco es "false": el backfill dispara.
    assert cambio_significativo(base | {"cobertura_degradada": None}, amenaza, AHORA, cfg)
    # Ya estaba marcada y nada más cambió: no se escribe de nuevo.
    assert not cambio_significativo(
        base | {"cobertura_degradada": "true"}, amenaza, AHORA, cfg
    )
    # Sin la clave (quien llamó no la sabe) no se puede concluir nada de ella.
    assert not cambio_significativo(base, amenaza, AHORA, cfg)


def test_el_dry_run_no_disimula_el_atraso(cursor, cfg):
    """Una prueba en seco no es ingesta: la migración 039 la excluye a propósito.

    Sin esto, correr `--dry-run` cada media hora dejaría a la fuente con cara de
    viva sin haber traído un solo documento — el mismo criterio con el que
    `cli.py stats` cuenta las corridas.
    """
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES ('vialidad_de_prueba', 'Vialidad de prueba', 'scraper', 'oficial',
                30, true)
        RETURNING id
        """
    )
    source_id = cursor.fetchone()["id"]
    cursor.execute(
        """
        INSERT INTO ingestion_runs (source_id, iniciada_en, estado, dry_run)
        VALUES (%s, now() - interval '10 hours', 'ok', false),
               (%s, now() - interval '1 minute',  'ok', true)
        """,
        (source_id, source_id),
    )

    amenaza = _amenaza([_aporte_evento("vialidad_de_prueba")])
    anotar_cobertura(amenaza, _leer_atraso_fuentes(cursor), cfg)
    assert amenaza.cobertura_degradada is True
