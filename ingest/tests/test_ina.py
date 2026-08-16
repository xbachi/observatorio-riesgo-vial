"""Tests de la fuente `ina` (INA - alerta hidrologico a5).

Lo que se testea no es "que ande la descarga" —eso lo dice una corrida real—
sino las cosas que si se rompen NO avisan:

  1. El filtro del catalogo. `nivel_alerta` cuelga de la ESTACION, no de la
     serie: si la seleccion vuelve a contar series, el universo pasa de 96
     estaciones a 1.319 filas y la mitad son la misma estacion repetida.
  2. La marca anti-fuga. Si la carga historica deja de llevar `carga` y
     `emitido_en`, un backtest mide anticipacion contra una serie validada a
     posteriori y contra el umbral de hoy, y da un numero lindisimo y falso.
  3. El decimado a pico diario. Es lo que acota el disco, y tiene que ser
     EXACTO para la pregunta que motiva la carga: ninguna excedencia se pierde.
  4. El presupuesto. Es la unica defensa contra llenar el disco.

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from sources.ina.carga import (
    ANIOS_POR_PEDIDO,
    LAG_HISTORICO,
    picos_diarios,
    presupuestar,
    todas,
    tramos,
)
from sources.ina.catalogo import (
    RADIO_RUTA_KM,
    VAR_ALTURA,
    Estacion,
    a_cm,
    a_estacion,
    cerca_de_ruta,
    normalizar_provincia,
    series_con_umbral,
)
from sources.ina.fuente import parsear_csv, prefijo_codigo

UTC = timezone.utc


def serie(id_serie, id_estacion, alerta=4.7, timeend="2026-08-14T00:00:00", count=100,
          geom=True, nombre="X"):
    return {
        "id": id_serie,
        "estacion": {
            "id": id_estacion,
            "nombre": nombre,
            "rio": "PARANAINF",
            "nivel_alerta": alerta,
            "nivel_evacuacion": 5.0,
            "nivel_aguas_bajas": 1.61,
            "cero_ign": 9.432,
            "red": {"nombre": "escalas Prefectura Nacional"},
            "geom": {"coordinates": [-60.52, -31.71]} if geom else None,
        },
        "var": {"var": "H"},
        "unidades": {"abrev": "m"},
        "date_range": {"timestart": "1902-02-22T11:16:48.000Z",
                       "timeend": timeend, "count": count},
    }


# ---------------------------------------------------------------------------
# Unidades: el INA publica metros, la tabla guarda centimetros
# ---------------------------------------------------------------------------


def test_los_umbrales_pasan_de_metros_a_centimetros():
    """`niveles_rio.nivel_cm` es cm y `estaciones_hidro.nivel_alerta_cm` tambien.

    Si alguno de los dos se quedara en metros la comparacion contra el umbral
    daria siempre "muy por encima" o siempre "muy por debajo" y nadie lo veria
    hasta que el motor emita una probabilidad absurda.
    """
    assert a_cm(4.7) == 470.0
    assert a_cm(0.0) == 0.0
    assert a_cm(None) is None


def test_el_codigo_de_estacion_va_prefijado_por_operador():
    """`niveles_rio` es de TODOS los operadores: ANA usa codigos de 8 digitos y
    el INA ids cortos. Hoy no chocarian; depender de eso es una bomba."""
    assert prefijo_codigo("29") == "ina:29"
    assert prefijo_codigo("29") != "77150000"


# ---------------------------------------------------------------------------
# Seleccion del catalogo
# ---------------------------------------------------------------------------


def test_el_umbral_cuelga_de_la_estacion_asi_que_se_devuelve_UNA_serie_por_estacion():
    """El error que este test evita es el que estaba en el diagnostico previo:
    leer "1.319 series con nivel_alerta" como 1.319 puntos de medicion. Una
    estacion publica varias series de altura instantanea (47 de las 96 lo
    hacen) y todas heredan el mismo `nivel_alerta`."""
    filas = [serie(2, 2, count=37509), serie(1520, 2, timeend=None, count=None)]
    elegidas = series_con_umbral(filas)
    assert len(elegidas) == 1
    assert elegidas[0]["id"] == 2  # la de mayor cobertura, no la vacia


def test_a_igualdad_de_fin_gana_la_de_mas_registros():
    filas = [serie(10, 5, count=100), serie(11, 5, count=9000)]
    assert series_con_umbral(filas)[0]["id"] == 11


def test_se_descarta_lo_que_no_tiene_umbral_o_no_tiene_coordenadas():
    """Sin umbral esto seria una fuente de nivel de rio mas, relativa como `ana`.
    Sin coordenadas no hay forma de decir a que tramo le habla."""
    filas = [serie(1, 1, alerta=None), serie(2, 2, geom=False), serie(3, 3)]
    assert [f["id"] for f in series_con_umbral(filas)] == [3]


def test_a_estacion_copia_los_umbrales_y_el_cero_ign():
    est = a_estacion(serie(29, 29))
    assert (est.nivel_alerta_cm, est.nivel_evacuacion_cm) == (470.0, 500.0)
    assert est.nivel_aguas_bajas_cm == 161.0
    assert est.cero_ign_m == 9.432  # el cero IGN va en METROS, no en cm
    assert est.codigo == "29" and est.serie_id == 29


def test_el_filtro_por_variable_es_altura_hidrometrica():
    """Mezclar `Hmd` (media diaria) o `Hmm` (media mensual) con `H` partiria la
    serie en resoluciones distintas bajo el mismo `codigo_estacion`."""
    assert VAR_ALTURA == 2


# ---------------------------------------------------------------------------
# Filtro por red vial
# ---------------------------------------------------------------------------


def _est(dist):
    return Estacion(
        codigo="1", serie_id=1, nombre="x", rio="r", provincia=None, red=None,
        lat=-31.7, lon=-60.5, nivel_alerta_cm=470.0, nivel_evacuacion_cm=None,
        nivel_aguas_bajas_cm=None, cero_ign_m=None, percentiles_ref=None,
        rango_desde=None, rango_hasta=None, registros_declarados=None,
        dist_ruta_km=dist,
    )


def test_el_radio_es_la_misma_tolerancia_que_el_dedup():
    """15 km es el solape de km con el que `core/dedup.py` decide que dos
    reportes hablan del mismo hecho. Otro numero significaria que la estacion
    "cubre" un tramo que el dedup considera otro lugar."""
    assert RADIO_RUTA_KM == 15.0


def test_el_borde_del_radio_es_inclusivo_y_lo_lejano_se_descarta():
    """Las 4 que caen fuera con 15 km son escalas de delta e isla (Guazucito
    39,9 km, Martin Garcia 38,5, Chana Mini 23,2, Canal Nuevo 19,7): no hay
    ruta ahi que se pueda cortar."""
    elegidas = cerca_de_ruta([_est(0.5), _est(15.0), _est(15.01), _est(39.9), _est(None)])
    assert [e.dist_ruta_km for e in elegidas] == [0.5, 15.0]


def test_normalizar_provincia_junta_las_tres_formas_del_catalogo():
    """El catalogo escribe la misma provincia de tres maneras. Sin normalizar,
    el desglose por provincia cuenta 'Entre Rios' tres veces."""
    assert normalizar_provincia("ENTRERIOS") == "Entre Ríos"
    assert normalizar_provincia("Entre Rios") == "Entre Ríos"
    assert normalizar_provincia("Entre Ríos") == "Entre Ríos"
    assert normalizar_provincia("BUENOSAIRES") == "Buenos Aires"
    assert normalizar_provincia(None) is None
    # Una provincia desconocida no se pierde: pasa tal cual.
    assert normalizar_provincia("Marte") == "Marte"


# ---------------------------------------------------------------------------
# Parseo
# ---------------------------------------------------------------------------


CSV = """id,tipo,series_id,timestart,timeend,nombre,descripcion,unit_id,timeupdate,valor
1,puntual,52,2015-01-01T03:00:00.000Z,2015-01-01T03:00:00.000Z,u,,,2022-11-14T11:53:51.222Z,0.62
2,puntual,52,2015-01-01T09:00:00.000Z,2015-01-01T09:00:00.000Z,u,,,2022-11-14T11:53:51.222Z,1.46
3,puntual,52,2015-01-01T15:00:00.000Z,2015-01-01T15:00:00.000Z,u,,,2022-11-14T11:53:51.222Z,0.90
4,puntual,29,2015-01-02T09:00:00.000Z,2015-01-02T09:00:00.000Z,u,,,2022-11-14T11:53:51.222Z,4.80
5,puntual,29,2015-01-02T12:00:00.000Z,2015-01-02T12:00:00.000Z,u,,,2022-11-14T11:53:51.222Z,
6,puntual,29,,,u,,,2022-11-14T11:53:51.222Z,3.10
"""


def test_el_csv_trae_la_zona_horaria_explicita():
    """A diferencia de ANA, que manda la hora SIN zona y obliga a una constante
    de proyecto (TZ_ANA), el INA manda el offset: no hay nada que adivinar."""
    filas = parsear_csv(CSV)
    de_52 = [f for f in filas if f["serie_id"] == 52]
    assert de_52[0]["medido_en"] == datetime(2015, 1, 1, 3, 0, tzinfo=UTC)


def test_se_descartan_las_filas_sin_valor_o_sin_instante():
    """Una fila de `niveles_rio` sin nivel no informa nada y ocupa lo mismo."""
    filas = parsear_csv(CSV)
    assert len(filas) == 4
    assert {f["serie_id"] for f in filas} == {29, 52}


# ---------------------------------------------------------------------------
# El pico diario: lo que acota el disco
# ---------------------------------------------------------------------------


def test_el_pico_diario_guarda_la_lectura_REAL_del_maximo_no_un_resumen():
    """Cada fila guardada tiene que ser una observacion real con su instante
    real: la serie guardada es una SUBSECUENCIA de la original, no un
    agregado. Si esto se convirtiera en un promedio, `nivel_cm` dejaria de
    significar "el rio estaba a esto en ese momento"."""
    acum: dict = {}
    leidas = picos_diarios(CSV, acum)
    assert leidas == 4
    # 2015-01-01 en ART: las 03:00Z y las 09:00Z y las 15:00Z son todas del
    # mismo dia local (00:00, 06:00 y 12:00 ART). Gana la de 1.46.
    dia = date(2015, 1, 1)
    assert acum[dia] == (datetime(2015, 1, 1, 9, 0, tzinfo=UTC), 1.46)


def test_el_pico_diario_no_pierde_ninguna_excedencia():
    """La razon por la que el decimado es legitimo: un dia cruzo el umbral si y
    solo si su MAXIMO lo cruzo. Este test es la propiedad, no un ejemplo."""
    csv_dia = "id,tipo,series_id,timestart,timeend,nombre,descripcion,unit_id,timeupdate,valor\n"
    for hora, valor in [(3, 4.10), (6, 4.90), (9, 4.20)]:
        csv_dia += f"{hora},puntual,29,2020-03-05T{hora:02d}:00:00.000Z,,u,,,,{valor}\n"
    acum: dict = {}
    picos_diarios(csv_dia, acum)
    umbral = 4.70
    assert any(v > umbral for _, v in acum.values())  # la excedencia sobrevive


def test_un_dia_partido_entre_dos_pedidos_no_genera_dos_filas():
    """El acumulador se comparte entre tramos justamente por esto: el corte de
    5 anios cae en un limite de anio UTC, que en ART es a las 21:00 del dia
    anterior. Sin acumulador compartido, ese dia entraria dos veces."""
    tramo_a = ("id,tipo,series_id,timestart,timeend,nombre,descripcion,unit_id,timeupdate,valor\n"
               "1,puntual,29,2000-12-31T23:00:00.000Z,,u,,,,3.00\n")
    tramo_b = ("id,tipo,series_id,timestart,timeend,nombre,descripcion,unit_id,timeupdate,valor\n"
               "2,puntual,29,2001-01-01T01:00:00.000Z,,u,,,,5.00\n")
    acum: dict = {}
    picos_diarios(tramo_a, acum)
    picos_diarios(tramo_b, acum)
    # Las dos lecturas son del 2000-12-31 en hora local: un solo dia, un solo pico.
    assert list(acum) == [date(2000, 12, 31)]
    assert acum[date(2000, 12, 31)][1] == 5.00


def test_nativa_guarda_todo_sin_decimar():
    acum: dict = {}
    assert todas(CSV, acum) == 4
    assert len(acum) == 4


def test_los_tramos_cubren_la_ventana_sin_huecos_ni_solapes():
    partes = tramos(date(1996, 1, 1), date(2026, 8, 9), anios=ANIOS_POR_PEDIDO)
    assert partes[0][0] == date(1996, 1, 1)
    assert partes[-1][1] == date(2026, 8, 9)
    for (_, fin), (inicio, _) in zip(partes, partes[1:]):
        assert inicio == fin + timedelta(days=1)


# ---------------------------------------------------------------------------
# Presupuesto: la unica defensa contra llenar el disco
# ---------------------------------------------------------------------------


def _catalogo(registros, r0, r1):
    return [{
        "codigo": "1", "serie_id": 1, "registros_declarados": registros,
        "rango_desde": r0, "rango_hasta": r1,
    }]


def test_el_presupuesto_topa_el_pico_diario_en_un_registro_por_dia():
    """Una estacion de 15 minutos declara ~35.000 registros por anio; con pico
    diario no puede escribir mas de 366 filas. Si el tope se cayera, el numero
    que decide si la carga entra en disco quedaria 96 veces alto."""
    cat = _catalogo(35000, date(2020, 1, 1), date(2020, 12, 31))
    p = presupuestar(cat, date(2020, 1, 1), date(2020, 12, 31), diaria=True)
    assert p.filas == 366
    assert p.filas_nativas == 35000


def test_sin_decimar_el_presupuesto_es_el_declarado():
    cat = _catalogo(35000, date(2020, 1, 1), date(2020, 12, 31))
    p = presupuestar(cat, date(2020, 1, 1), date(2020, 12, 31), diaria=False)
    assert p.filas == 35000


def test_el_presupuesto_prorratea_la_parte_del_rango_que_cae_en_la_ventana():
    cat = _catalogo(1000, date(2020, 1, 1), date(2021, 12, 31))
    p = presupuestar(cat, date(2021, 1, 1), date(2021, 12, 31), diaria=False)
    assert 480 <= p.filas <= 520  # ~la mitad

def test_una_estacion_fuera_de_la_ventana_no_presupuesta_nada():
    cat = _catalogo(1000, date(1990, 1, 1), date(1995, 12, 31))
    assert presupuestar(cat, date(2020, 1, 1), date(2021, 1, 1)).filas == 0


def test_el_presupuesto_estima_disco_no_solo_filas():
    """El numero que frena una carga es MB, no filas."""
    cat = _catalogo(1000, date(2020, 1, 1), date(2020, 12, 31))
    p = presupuestar(cat, date(2020, 1, 1), date(2020, 12, 31), diaria=False)
    assert p.bytes_estimados > p.filas  # bytes por fila > 1, y se calcula


# ---------------------------------------------------------------------------
# La marca anti-fuga
# ---------------------------------------------------------------------------


def test_el_lag_del_codigo_es_el_mismo_que_el_CHECK_de_la_migracion():
    """`niveles_rio_historico_sin_fuga` exige 7 dias. Si el codigo usara otro
    numero, o la carga fallaria siempre (lag menor) o dejaria un hueco entre lo
    historico y lo vivo (lag mayor) sin que nadie se entere."""
    sql = (__import__("pathlib").Path(__file__).resolve().parents[2]
           / "db" / "migrations" / "047_estaciones_hidro.sql").read_text(encoding="utf-8")
    assert "niveles_rio_historico_sin_fuga" in sql
    assert f"interval '{LAG_HISTORICO.days} days'" in sql


def test_la_carga_historica_no_puede_llegar_hasta_hoy():
    """Es la mitad estructural de la marca: si la ventana llegara hasta hoy, una
    fila historica podria declarar `emitido_en` casi igual a `medido_en` y un
    backtest la trataria como si hubiera estado disponible al momento del
    hecho."""
    from sources.ina.carga import cargar

    hoy = date(2026, 8, 16)
    with pytest.raises(ValueError, match="hoy -"):
        cargar(cur=None, desde=date(2020, 1, 1), hasta=hoy, hoy=hoy)
    with pytest.raises(ValueError, match="hoy -"):
        cargar(cur=None, desde=date(2020, 1, 1), hasta=hoy - timedelta(days=6), hoy=hoy)


# ---------------------------------------------------------------------------
# Esquema (necesitan base; el fixture siempre hace rollback)
# ---------------------------------------------------------------------------


def test_es_historico_es_generada_y_el_codigo_no_la_puede_desincronizar(cursor):
    """Igual que `weather_samples.es_reanalisis`: la escribe la base a partir de
    `carga`, asi que ningun INSERT nuevo se puede "olvidar" de setearla."""
    cursor.execute(
        """
        INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga,
                                 emitido_en, pais)
        VALUES ('test:1', now() - interval '60 days', 100, 'historico', now(), 'AR')
        RETURNING es_historico
        """
    )
    assert cursor.fetchone()["es_historico"] is True
    cursor.execute(
        """
        INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, pais)
        VALUES ('test:2', now(), 100, 'AR')
        RETURNING es_historico, carga
        """
    )
    fila = cursor.fetchone()
    assert fila["es_historico"] is False and fila["carga"] == "vivo"


def test_una_fila_historica_no_puede_declararse_disponible_al_medirse(cursor):
    """El CHECK que cierra la puerta. Sin el, alguien que quiera "que la serie
    se vea continua" pone `emitido_en = medido_en` y la fuga vuelve."""
    import psycopg

    cursor.execute("SAVEPOINT antes")
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            """
            INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga,
                                     emitido_en, pais)
            VALUES ('test:3', now() - interval '60 days', 100, 'historico',
                    now() - interval '60 days', 'AR')
            """
        )
    cursor.execute("ROLLBACK TO SAVEPOINT antes")


def test_los_umbrales_de_estaciones_hidro_tienen_que_estar_ordenados(cursor):
    """Evacuacion por debajo de alerta no es un dato raro: es un error de carga
    o una unidad sin convertir."""
    import psycopg

    cursor.execute("SAVEPOINT antes")
    with pytest.raises(psycopg.errors.CheckViolation):
        cursor.execute(
            """
            INSERT INTO estaciones_hidro (operador, codigo, nivel_alerta_cm,
                                          nivel_evacuacion_cm)
            VALUES ('test', 'z1', 470, 400)
            """
        )
    cursor.execute("ROLLBACK TO SAVEPOINT antes")


def test_la_carga_historica_no_pisa_lo_que_llego_en_vivo(cursor):
    """El `WHERE niveles_rio.es_historico` del DO UPDATE. Donde hay observacion
    propia, esa es la buena: llego con su `emitido_en` de verdad."""
    from sources.ina.carga import SQL_UPSERT

    momento = datetime.now(UTC) - timedelta(days=30)
    cursor.execute(
        """
        INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga, pais)
        VALUES ('test:4', %s, 111, 'vivo', 'AR')
        """,
        (momento,),
    )
    cursor.execute(
        SQL_UPSERT,
        {"codigo": "test:4", "nombre": None, "rio": None, "lat": None, "lon": None,
         "niveles": [999.0], "momentos": [momento]},
    )
    assert cursor.fetchall() == []  # el WHERE freno el pisado
    cursor.execute(
        "SELECT nivel_cm, carga FROM niveles_rio WHERE codigo_estacion = 'test:4'"
    )
    fila = cursor.fetchone()
    assert float(fila["nivel_cm"]) == 111.0 and fila["carga"] == "vivo"


def test_la_corrida_en_vivo_conserva_el_primer_emitido_en(cursor):
    """Cada corrida pide 3 dias con upsert, asi que casi toda fila se reescribe
    varias veces. Si `emitido_en` se refrescara en cada pasada, la
    disponibilidad correria hacia adelante y la latencia de la fuente —una de
    las metricas del observatorio— quedaria siempre en cero."""
    from sources.ina.fuente import SQL_UPSERT as UPSERT_VIVO

    momento = datetime.now(UTC) - timedelta(hours=2)
    fila = ("test:5", "X", "R", "AR", 100.0, momento, None, None, None, None)
    cursor.execute(UPSERT_VIVO, fila)
    assert cursor.fetchone()["insertada"] is True
    cursor.execute(
        "SELECT emitido_en FROM niveles_rio WHERE codigo_estacion = 'test:5'"
    )
    primero = cursor.fetchone()["emitido_en"]

    cursor.execute(UPSERT_VIVO, ("test:5", "X", "R", "AR", 222.0, momento,
                                 None, None, None, None))
    assert cursor.fetchone()["insertada"] is False
    cursor.execute(
        "SELECT nivel_cm, emitido_en FROM niveles_rio WHERE codigo_estacion = 'test:5'"
    )
    fila2 = cursor.fetchone()
    assert float(fila2["nivel_cm"]) == 222.0      # el valor SI se refresca
    assert fila2["emitido_en"] == primero          # la disponibilidad NO


def test_lo_que_llega_en_vivo_asciende_una_fila_historica(cursor):
    """Es el unico sentido en que una fila cambia de tipo. Al reves nunca: el
    upsert historico lleva `WHERE niveles_rio.es_historico`."""
    from sources.ina.fuente import SQL_UPSERT as UPSERT_VIVO

    momento = datetime.now(UTC) - timedelta(days=40)
    cursor.execute(
        """
        INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga,
                                 emitido_en, pais)
        VALUES ('test:6', %s, 111, 'historico', now(), 'AR')
        """,
        (momento,),
    )
    cursor.execute(UPSERT_VIVO, ("test:6", "X", "R", "AR", 222.0, momento,
                                 None, None, None, None))
    cursor.fetchone()
    cursor.execute(
        "SELECT nivel_cm, carga, es_historico FROM niveles_rio "
        "WHERE codigo_estacion = 'test:6'"
    )
    fila = cursor.fetchone()
    assert float(fila["nivel_cm"]) == 222.0
    assert fila["carga"] == "vivo" and fila["es_historico"] is False


# ---------------------------------------------------------------------------
# La banda de plausibilidad
# ---------------------------------------------------------------------------

CSV_CENTINELA = (
    "id,tipo,series_id,timestart,timeend,nombre,descripcion,unit_id,timeupdate,valor\n"
    "1,puntual,70,2017-12-16T07:00:00.000Z,,u,,,,13.62\n"
    "2,puntual,70,2017-12-17T07:00:00.000Z,,u,,,,1000000000000\n"
    "3,puntual,70,2017-12-18T07:00:00.000Z,,u,,,,13.40\n"
)


def test_el_centinela_de_mil_millones_de_kilometros_no_entra():
    """Caso REAL: la serie 70 (La Cruz, rio Uruguay) trae el 2017-12-17 un valor
    de 1e12 m; el siguiente maximo de la serie es 13,62 m. El INA no lo marca de
    ninguna forma. Sin este filtro el INSERT explota (numeric(10,2) desborda a
    partir de 10^8) y, si la columna fuera mas ancha, entraria como la crecida
    mas grande de la historia de la estacion."""
    from sources.ina.fuente import nivel_plausible

    assert nivel_plausible(13.62)
    assert not nivel_plausible(1e12)
    assert not nivel_plausible(9999.0)
    assert not nivel_plausible(-9999.0)


def test_la_banda_no_recorta_ningun_umbral_declarado_por_la_fuente():
    """El umbral de alerta mas alto de las 92 estaciones es 35,5 m y el minimo
    observado -0,74 m. Si la banda se apretara por debajo de eso empezaria a
    tirar datos reales en silencio."""
    from sources.ina.fuente import NIVEL_MAX_M, NIVEL_MIN_M, nivel_plausible

    assert nivel_plausible(35.5) and nivel_plausible(-0.74)
    assert NIVEL_MAX_M >= 4 * 35.5 and NIVEL_MIN_M <= -50.0


def test_el_centinela_no_se_lleva_puesto_el_pico_del_dia():
    """Es lo que mas importa del filtro: el acumulador se queda con el MAXIMO
    del dia, asi que un solo centinela contamina el pico y despues la tasa
    base."""
    acum: dict = {}
    picos_diarios(CSV_CENTINELA, acum)
    assert all(v < 100 for _, v in acum.values())
    assert date(2017, 12, 17) not in acum  # ese dia se queda sin dato, no con basura


def test_el_centinela_tampoco_entra_por_la_fuente_en_vivo():
    assert all(f["valor_m"] < 100 for f in parsear_csv(CSV_CENTINELA))


def test_se_detecta_el_umbral_que_no_corresponde_al_cero_de_la_regla(cursor):
    """Es el UNICO error de esta fuente que no se ve mirando el dato: la serie
    esta bien, el umbral esta bien, y compararlos es basura. Caso real:
    Federacion (76), rio Uruguay, `nivel_alerta` 3,90 m contra una serie cuya
    mediana es 34,20 m -- la estacion quedo dentro del embalse de Salto Grande y
    el umbral es el del rio anterior a la represa. Sin esta deteccion, esa
    estacion aporta 94,8 % de dias "en alerta" a la tasa base."""
    from sources.ina.catalogo import umbrales_sospechosos

    cursor.execute(
        """
        INSERT INTO estaciones_hidro (operador, codigo, nombre, rio, nivel_alerta_cm)
        VALUES ('ina', 'ztest-embalse', 'Represada', 'X', 390)
        """
    )
    momento = datetime.now(UTC) - timedelta(days=60)
    for i, nivel in enumerate([3400, 3420, 3450]):
        cursor.execute(
            """
            INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga,
                                     emitido_en, pais)
            VALUES ('ina:ztest-embalse', %s, %s, 'historico', now(), 'AR')
            """,
            (momento + timedelta(days=i), nivel),
        )
    codigos = [f["codigo"] for f in umbrales_sospechosos(cursor)]
    assert "ztest-embalse" in codigos


def test_una_estacion_sana_no_sale_como_sospechosa(cursor):
    from sources.ina.catalogo import umbrales_sospechosos

    cursor.execute(
        """
        INSERT INTO estaciones_hidro (operador, codigo, nombre, rio, nivel_alerta_cm)
        VALUES ('ina', 'ztest-sana', 'Normal', 'X', 470)
        """
    )
    momento = datetime.now(UTC) - timedelta(days=60)
    for i, nivel in enumerate([100, 150, 480]):  # sólo 1 de 3 sobre el umbral
        cursor.execute(
            """
            INSERT INTO niveles_rio (codigo_estacion, medido_en, nivel_cm, carga,
                                     emitido_en, pais)
            VALUES ('ina:ztest-sana', %s, %s, 'historico', now(), 'AR')
            """,
            (momento + timedelta(days=i), nivel),
        )
    codigos = [f["codigo"] for f in umbrales_sospechosos(cursor)]
    assert "ztest-sana" not in codigos
