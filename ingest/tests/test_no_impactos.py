"""Tests de la MITAD NEGATIVA del catalogo (`core/impactos.registrar_no_impactos`).

Los puros no necesitan base. Los que si la necesitan usan el fixture `cursor`,
que SIEMPRE hace rollback: no dejan filas escritas ni pisan el catalogo real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from core.impactos import (
    Episodio,
    config_no_impactos,
    episodios_de_niveles,
    hay_solape,
    niveles_de_serie,
    refrescar_vigilancia,
    registrar_no_impactos,
    ventana_movil,
)

H = timedelta(hours=1)
T0 = datetime(2026, 8, 15, 0, 0, tzinfo=timezone.utc)


def _serie(*valores: float, desde: datetime = T0) -> dict[datetime, float]:
    return {desde + i * H: v for i, v in enumerate(valores)}


# ---------------------------------------------------------------------------
# Ventana movil
# ---------------------------------------------------------------------------


def test_ventana_movil_suma_hacia_atras():
    """La ventana de la hora H cubre [H-(n-1), H]: es el acumulado que el SMN
    mide 'en 12 h' evaluado al cierre de cada hora."""
    movil = ventana_movil(_serie(1, 2, 3, 4), horas=3, agregacion="suma")
    assert movil[T0] == (1.0, 1)
    assert movil[T0 + 2 * H] == (6.0, 3)
    assert movil[T0 + 3 * H] == (9.0, 3)  # 2+3+4, la primera hora ya salio


def test_ventana_movil_maximo_no_acumula():
    movil = ventana_movil(_serie(70, 40, 55), horas=3, agregacion="maximo")
    assert movil[T0 + 2 * H] == (70.0, 3)


def test_ventana_movil_con_hueco_subestima_pero_no_inventa():
    """Un hueco solo puede DEJAR DE cruzar un umbral, nunca cruzarlo de mas:
    el error va hacia menos negativos, que es la direccion segura."""
    serie = {T0: 10.0, T0 + 3 * H: 10.0}
    movil = ventana_movil(serie, horas=4, agregacion="suma")
    assert movil[T0 + 3 * H] == (20.0, 2)  # faltan dos horas y queda dicho


def test_ventana_movil_de_una_hora_es_la_serie():
    assert ventana_movil(_serie(80), horas=1, agregacion="maximo")[T0] == (80.0, 1)


def test_ventana_movil_rechaza_cero_horas():
    with pytest.raises(ValueError):
        ventana_movil(_serie(1), horas=0, agregacion="suma")


# ---------------------------------------------------------------------------
# Episodios
# ---------------------------------------------------------------------------


def _nivel(i: int, nivel: str, magnitud: float, ventana: int = 1, con_dato: int = 1):
    return (T0 + i * H, nivel, magnitud, ventana, con_dato)


def test_episodio_agrupa_horas_contiguas_y_se_queda_con_el_pico():
    eps = episodios_de_niveles(
        "rafaga", "km/h",
        [_nivel(0, "amarillo", 70), _nivel(1, "naranja", 95), _nivel(2, "amarillo", 68)],
    )
    assert len(eps) == 1
    ep = eps[0]
    assert (ep.desde, ep.hasta) == (T0, T0 + 3 * H)
    assert (ep.nivel, ep.magnitud, ep.pico_en) == ("naranja", 95, T0 + H)
    assert ep.horas == 3 and not ep.truncado


def test_episodio_ignora_las_horas_verdes():
    eps = episodios_de_niveles("rafaga", "km/h", [_nivel(0, "verde", 30), _nivel(1, "verde", 20)])
    assert eps == []


def test_episodio_une_el_hueco_corto_y_parte_el_largo():
    """Sin unir huecos, un mismo temporal se parte en varias filas y cada una se
    compara contra el mismo unico corte, inflando los negativos."""
    niveles = [_nivel(0, "amarillo", 70), _nivel(3, "amarillo", 72), _nivel(20, "amarillo", 80)]
    eps = episodios_de_niveles("rafaga", "km/h", niveles, hueco_maximo_horas=3)
    assert len(eps) == 2
    assert eps[0].desde == T0 and eps[0].hasta == T0 + 4 * H
    assert eps[1].desde == T0 + 20 * H


def test_episodio_se_trunca_al_tope():
    """Mismo motivo que MAX_HORAS_MEDICION: un episodio sin tope termina midiendo
    su duracion y no su intensidad."""
    niveles = [_nivel(i, "amarillo", 70) for i in range(30)]
    eps = episodios_de_niveles("rafaga", "km/h", niveles, episodio_maximo_horas=24)
    assert len(eps) == 2
    assert eps[0].truncado and eps[0].horas == 24


def test_episodio_respeta_el_nivel_minimo():
    niveles = [_nivel(0, "amarillo", 70), _nivel(1, "naranja", 95)]
    eps = episodios_de_niveles("rafaga", "km/h", niveles, nivel_minimo="naranja")
    assert len(eps) == 1 and eps[0].nivel == "naranja" and eps[0].horas == 1


def test_episodio_es_un_dataclass_congelado():
    ep = episodios_de_niveles("rafaga", "km/h", [_nivel(0, "amarillo", 70)])[0]
    assert isinstance(ep, Episodio)
    with pytest.raises(Exception):
        ep.magnitud = 1  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Solapes
# ---------------------------------------------------------------------------


def test_hay_solape():
    intervalos = [(T0, T0 + 2 * H)]
    assert hay_solape(intervalos, T0 + H, T0 + 3 * H)
    assert not hay_solape(intervalos, T0 + 2 * H, T0 + 3 * H)  # fin exclusivo
    assert not hay_solape([], T0, T0 + H)


# ---------------------------------------------------------------------------
# Clasificacion contra el umbral OFICIAL
# ---------------------------------------------------------------------------


def test_niveles_usa_el_umbral_de_la_region_y_no_uno_inventado():
    """40 mm/12 h es amarillo en centro-Buenos Aires y ya es NARANJA en la
    Patagonia norte: el umbral es regional y por eso hace falta la zona."""
    serie = _serie(*([4.0] * 12))  # 48 mm en 12 h
    bsas = niveles_de_serie("lluvia", serie, "centro_buenos_aires", "llanura", False, [12], "suma")
    pat = niveles_de_serie("lluvia", serie, "patagonia_norte", "llanura", False, [12], "suma")
    assert bsas[-1][1] == "amarillo"
    assert pat[-1][1] == "naranja"


def test_niveles_sin_region_no_clasifica_nada():
    """Region sin tabla = tramo SIN UMBRAL. Devolver `verde` afirmaria que no
    hay riesgo cuando lo que pasa es que no sabemos medirlo."""
    assert niveles_de_serie("lluvia", _serie(100.0), "inventada", "llanura", False, [12], "suma") == []


def test_rafaga_en_cordillera_necesita_mucho_mas_que_en_llanura():
    serie = _serie(80.0)
    llano = niveles_de_serie("rafaga", serie, "cuyo", "llanura", False, [1], "maximo")
    alto = niveles_de_serie("rafaga", serie, "cuyo", "cordillera", False, [1], "maximo")
    assert llano[0][1] == "amarillo"   # llanura: amarillo a 65 km/h
    assert alto[0][1] == "verde"       # cordillera: amarillo recien a 110 km/h


def test_no_se_aplica_la_escala_de_zonda_aunque_la_zona_tenga_zonda():
    """El criterio IANIGLA arranca en `amarillo: 0`, asi que aplicado a una serie
    horaria marcaria CADA hora con cualquier viento. Presupone que el evento ES
    un zonda, y eso no se puede saber desde `weather_samples` (falta la firma
    foehn). Ver el docstring de `niveles_de_serie`."""
    niveles = niveles_de_serie("rafaga", _serie(20.0), "cuyo", "llanura", True, [1], "maximo")
    assert niveles[0][1] == "verde"


def test_lluvia_gana_el_nivel_mas_alto_entre_las_dos_ventanas():
    """El SMN publica 12 h y 24 h con escalas distintas y no se interpolan: se
    evaluan las dos y queda anotado cual produjo el nivel."""
    serie = _serie(*([4.0] * 24))  # 96 mm en 24 h, 48 mm en 12 h
    niveles = niveles_de_serie("lluvia", serie, "patagonia_norte", "llanura", False, [12, 24], "suma")
    ultimo = niveles[-1]
    assert ultimo[1] == "rojo" and ultimo[3] == 24


# ---------------------------------------------------------------------------
# Config: la lista de fuentes viales es la pieza critica
# ---------------------------------------------------------------------------

# Fuentes que miran el CLIMA, el fuego o los rios. Si alguna se cuela en
# `fuentes_viales` la mitad negativa se vuelve circular: el alerta del SMN se
# emite JUSTO cuando se cruza el umbral, asi que todo cruce quedaria "observado"
# por la propia medicion que lo define, sin que nadie hubiera mirado la calzada.
FUENTES_QUE_NO_MIRAN_LA_CALZADA = {
    "smn_alertas", "smn_acp", "clima", "tiepre", "snmf", "focos_viirs", "fwi",
    "ina", "shn", "ana", "inundacion", "orsep", "reanalisis", "aparcaderos",
}


def test_ninguna_fuente_de_clima_cuenta_como_vigilancia_vial():
    viales = set(config_no_impactos()["fuentes_viales"])
    assert not (viales & FUENTES_QUE_NO_MIRAN_LA_CALZADA)


def test_solo_hay_fenomenos_con_umbral_oficial():
    """`visibilidad` y `temperatura_min` quedan afuera: el SMN no publica umbral
    y uno inventado haria que la calibracion mida nuestra propia eleccion."""
    assert set(config_no_impactos()["fenomenos"]) == {"lluvia", "rafaga", "nieve"}


def test_la_nieve_se_acumula_y_no_se_toma_el_maximo():
    """`cm_24h` del SMN es nieve ACUMULADA en 24 h; `nieve_cm` de Open-Meteo es
    la caida de la hora. Al reves que en la mitad positiva, donde el maximo
    horario mide intensidad de pico."""
    nieve = config_no_impactos()["fenomenos"]["nieve"]
    assert nieve["agregacion"] == "suma" and nieve["ventanas_horas"] == [24]


# ---------------------------------------------------------------------------
# Extremo a extremo contra la base (siempre con rollback)
# ---------------------------------------------------------------------------


def _escenario(cur, con_corrida: bool = True, con_hecho: bool = False) -> dict:
    """Arma un tramo observable con una rafaga de 95 km/h en llanura.

    Todo dentro de la transaccion del fixture, que hace rollback.

    La fuente vial del escenario es PROPIA (clave con sufijo unico) y viaja en
    el `cfg_ni` que se devuelve. No es cosmetica: el job resuelve
    `fuentes_viales` -> `sources.id` y con esos ids pregunta a `ingestion_runs`
    (liveness) y a `observations`/`events` (silencio). Apuntando a una fuente
    real, el escenario afirmaba sobre lo que el scheduler supervisado acababa de
    ingerir: `test_sin_fuente_andando_no_hay_negativo` fallaba o pasaba segun la
    hora del dia, porque el escenario no inserta ninguna corrida pero el
    scheduler si, y las corridas reales de `ruta0` caian dentro de la ventana de
    control. Con una fuente propia, el unico `ingestion_runs` y las unicas
    observaciones que el job puede ver son los que este escenario escribio.
    """
    ahora = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    # Suficientemente atras como para que el episodio ya este CERRADO: su fin
    # mas la gracia posterior tiene que haber pasado (`espera_cierre_horas`).
    pico = ahora - timedelta(hours=24)

    cur.execute(
        """
        INSERT INTO red_vial (ruta, km_desde, km_hasta, geom, origen, km_oficial)
        VALUES ('RNTEST', 0, 10,
                ST_GeogFromText('SRID=4326;LINESTRING(-60.0 -33.0, -60.1 -33.1)'),
                'test', false)
        RETURNING id
        """
    )
    tramo = cur.fetchone()["id"]

    cur.execute(
        """
        INSERT INTO celdas_clima (i, j, paso, lat, lon, geom)
        VALUES (-9999, -9999, 0.25, -33.05, -60.05,
                ST_GeogFromText('SRID=4326;POINT(-60.05 -33.05)'))
        RETURNING id
        """
    )
    celda = cur.fetchone()["id"]
    cur.execute(
        "INSERT INTO tramo_celda_clima (tramo_id, celda_id, metros) VALUES (%s, %s, 500)",
        (tramo, celda),
    )

    # Una zona real del SMN de llanura: el umbral de rafaga amarillo es 65 km/h.
    cur.execute(
        "SELECT id_smn FROM zonas_smn WHERE region = 'centro_buenos_aires' "
        "  AND coalesce(altitud, 'llanura') = 'llanura' LIMIT 1"
    )
    zona = cur.fetchone()
    if zona is None:
        pytest.skip("no hay zonas del SMN cargadas")
    cur.execute(
        "INSERT INTO tramo_zona_smn (tramo_id, zona_id, principal) VALUES (%s, %s, true)",
        (tramo, zona["id_smn"]),
    )

    clave_vial = f"vial_de_prueba_{uuid4().hex[:8]}"
    cur.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES (%s, 'Vialidad de prueba (no impactos)', 'scraper', 'oficial',
                30, true)
        RETURNING id
        """,
        (clave_vial,),
    )
    fuente_id = cur.fetchone()["id"]
    cur.execute(
        "INSERT INTO tramo_vigilancia (tramo_id, source_id, via, metros) "
        "VALUES (%s, %s, 'demostrada', 1000)",
        (tramo, fuente_id),
    )

    if con_corrida:
        cur.execute(
            "INSERT INTO ingestion_runs (source_id, iniciada_en, terminada_en, estado) "
            "VALUES (%s, %s, %s, 'ok')",
            (fuente_id, pico - timedelta(minutes=5), pico + timedelta(minutes=5)),
        )

    for hora, rafaga in ((pico - H, 40.0), (pico, 95.0), (pico + H, 45.0)):
        cur.execute(
            """
            INSERT INTO weather_samples (lat, lon, medido_en, emitido_en, rafaga_kmh,
                                         precipitacion_mm, nieve_cm, fuente, celda_id)
            VALUES (-33.05, -60.05, %s, %s, %s, 0, 0, 'test-om', %s)
            """,
            (hora, hora + timedelta(hours=1), rafaga, celda),
        )

    if con_hecho:
        cur.execute(
            """
            INSERT INTO events (tipo, estado, confianza, cantidad_fuentes,
                                primera_vez_visto, ultima_actualizacion, geom,
                                resumen, clave_estable)
            VALUES ('corte_total', 'vencido', 0.7, 1, %s, %s,
                    ST_GeogFromText('SRID=4326;POINT(-60.05 -33.05)'),
                    'corte de prueba', 'test-no-impactos')
            RETURNING id
            """,
            (pico + timedelta(hours=2), pico + timedelta(hours=3)),
        )
        evento = cur.fetchone()["id"]
        cur.execute(
            """
            INSERT INTO observations (source_id, event_id, tipo, descripcion_original)
            VALUES (%s, %s, 'corte_total', 'corte de prueba')
            """,
            (fuente_id, evento),
        )

    # `config_no_impactos` esta cacheada y devuelve SIEMPRE el mismo dict: se
    # copia el nivel de arriba en vez de mutarlo, o el cambio se filtraria a los
    # tests que leen la config real (`test_ninguna_fuente_de_clima_...`).
    cfg_ni = dict(config_no_impactos()) | {"fuentes_viales": [clave_vial]}

    return {
        "tramo": tramo,
        "celda": celda,
        "pico": pico,
        "fuente": fuente_id,
        "clave": clave_vial,
        "cfg_ni": cfg_ni,
    }


def test_escribe_el_negativo_cuando_hay_umbral_observabilidad_y_silencio(cursor):
    esc = _escenario(cursor)
    resumen = registrar_no_impactos(
        cursor, desde=esc["pico"] - timedelta(days=1), tramos=[esc["tramo"]],
        cfg_ni=esc["cfg_ni"],
    )
    cursor.execute(
        "SELECT * FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL", (esc["tramo"],)
    )
    filas = cursor.fetchall()
    assert len(filas) == 1
    fila = filas[0]
    assert fila["consecuencia"] == "sin_impacto"
    assert fila["fenomeno"] == "rafaga"
    assert float(fila["magnitud"]) == 95.0
    assert fila["magnitud_unidad"] == "km/h"
    assert fila["detalle"]["nivel_smn"] == "naranja"  # llanura: naranja a 90 km/h
    assert resumen["filas_nuevas"] == 1


def test_es_idempotente_y_no_duplica(cursor):
    esc = _escenario(cursor)
    desde = esc["pico"] - timedelta(days=1)
    primera = registrar_no_impactos(
        cursor, desde=desde, tramos=[esc["tramo"]], cfg_ni=esc["cfg_ni"]
    )
    segunda = registrar_no_impactos(
        cursor, desde=desde, tramos=[esc["tramo"]], cfg_ni=esc["cfg_ni"]
    )
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL",
        (esc["tramo"],),
    )
    assert cursor.fetchone()["n"] == 1
    assert primera["filas_nuevas"] == 1
    assert segunda["filas_nuevas"] == 0 and segunda["filas_intactas"] == 1


def test_sin_fuente_andando_no_hay_negativo(cursor):
    """El punto ciego TEMPORAL: la fuente cubre el tramo pero no corrio. Es lo
    que impide que el reanalisis (meses de clima sin ninguna corrida vial
    detras) fabrique negativos historicos."""
    esc = _escenario(cursor, con_corrida=False)
    resumen = registrar_no_impactos(
        cursor, desde=esc["pico"] - timedelta(days=1), tramos=[esc["tramo"]],
        cfg_ni=esc["cfg_ni"],
    )
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL",
        (esc["tramo"],),
    )
    assert cursor.fetchone()["n"] == 0
    assert resumen["descartados_sin_fuente_andando"] >= 1


def test_un_hecho_reportado_descarta_el_negativo(cursor):
    """El corte se reporto DOS HORAS DESPUES del pico de viento: la gracia
    posterior de 6 h lo une al mismo episodio y el negativo no se escribe."""
    esc = _escenario(cursor, con_hecho=True)
    resumen = registrar_no_impactos(
        cursor, desde=esc["pico"] - timedelta(days=1), tramos=[esc["tramo"]],
        cfg_ni=esc["cfg_ni"],
    )
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL",
        (esc["tramo"],),
    )
    assert cursor.fetchone()["n"] == 0
    assert resumen["descartados_por_hecho"] >= 1


def test_dry_run_no_escribe(cursor):
    esc = _escenario(cursor)
    resumen = registrar_no_impactos(
        cursor, desde=esc["pico"] - timedelta(days=1), dry_run=True,
        tramos=[esc["tramo"]], cfg_ni=esc["cfg_ni"],
    )
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL",
        (esc["tramo"],),
    )
    assert cursor.fetchone()["n"] == 0
    assert resumen["filas_nuevas"] == 1  # las habria escrito


def test_el_tramo_sin_vigilancia_no_es_observable(cursor):
    """El error mas caro posible: registrar 'no paso nada' donde nadie miraba."""
    esc = _escenario(cursor)
    cursor.execute("DELETE FROM tramo_vigilancia WHERE tramo_id = %s", (esc["tramo"],))
    resumen = registrar_no_impactos(
        cursor, desde=esc["pico"] - timedelta(days=1), tramos=[esc["tramo"]],
        cfg_ni=esc["cfg_ni"],
    )
    cursor.execute(
        "SELECT count(*) AS n FROM impactos WHERE tramo_id = %s AND hecho_id IS NULL",
        (esc["tramo"],),
    )
    assert cursor.fetchone()["n"] == 0
    assert resumen["tramos_excluidos_sin_observabilidad"] > 0


def test_refrescar_vigilancia_solo_deja_las_fuentes_declaradas(cursor):
    """Una fuente de clima que reporta sobre el tramo NO pasa a vigilarlo.

    Es la mitad de código de `test_ninguna_fuente_de_clima_cuenta_como_vigilancia_vial`:
    esa cuida el YAML, ésta cuida que el rebuild respete el YAML. Si `refrescar_vigilancia`
    saliera a buscar fuentes por otro lado —cualquier variante de "toda fuente con
    observaciones cerca del tramo"— la mitad negativa se volvería circular: el
    alerta del SMN se emite JUSTO cuando se cruza el umbral, así que todo cruce
    quedaría "observado" por la propia medición que lo define.

    El escenario tiene las dos fuentes con observaciones a la misma distancia del
    mismo tramo y sólo la vial declarada en `fuentes_viales`. Antes el test corría
    el rebuild con la config REAL y afirmaba sobre el resultado global: como el
    `DELETE` + `INSERT` reconstruye la tabla entera, lo que quedaba dependía de
    las observaciones que el scheduler hubiera ingerido, y la aserción se cumplía
    sola (el rebuild sólo puede insertar claves de `fuentes_viales`, así que
    repetía lo que ya prueba el test del YAML). De paso el rebuild pasó a ser
    barato: con una sola observación declarada ya no recorre las miles reales.
    """
    esc = _escenario(cursor)

    clave_clima = f"clima_de_prueba_{uuid4().hex[:8]}"
    cursor.execute(
        """
        INSERT INTO sources (clave, nombre, tipo, categoria_confianza,
                             frecuencia_minutos, activa)
        VALUES (%s, 'Clima de prueba (no mira la calzada)', 'api', 'oficial',
                60, true)
        RETURNING id
        """,
        (clave_clima,),
    )
    fuente_clima = cursor.fetchone()["id"]

    # Las dos reportan sobre el MISMO punto, a 500 m del tramo del escenario.
    for fuente in (esc["fuente"], fuente_clima):
        cursor.execute(
            """
            INSERT INTO observations (source_id, tipo, descripcion_original, geom)
            VALUES (%s, 'corte_total', 'observacion de prueba',
                    ST_GeogFromText('SRID=4326;POINT(-60.05 -33.05)'))
            """,
            (fuente,),
        )

    resumen = refrescar_vigilancia(cursor, cfg_ni=esc["cfg_ni"])

    # LA ASERCION CENTRAL, y va acotada AL TRAMO DEL ESCENARIO por una razon que
    # no es cosmetica: el tramo se creo dentro de esta transaccion, asi que nadie
    # mas en el mundo puede escribir vigilancia sobre el. Sobre la tabla ENTERA no
    # se puede afirmar nada: `job_impactos` del scheduler llama a
    # `refrescar_vigilancia` cada 30 min con la config real y COMMITEA. Si ese job
    # entra entre nuestro DELETE y esta lectura, sus filas —que nuestro DELETE ya
    # no ve, porque en READ COMMITTED el statement se quedo con su snapshot— pasan
    # a estar visibles y cualquier igualdad global se cae. Medido: el test pasaba
    # solo y fallaba en la suite completa, siempre en la asercion global.
    cursor.execute(
        """
        SELECT s.clave, v.via FROM tramo_vigilancia v
          JOIN sources s ON s.id = v.source_id
         WHERE v.tramo_id = %s
        """,
        (esc["tramo"],),
    )
    del_tramo = {(f["clave"], f["via"]) for f in cursor.fetchall()}
    assert del_tramo == {(esc["clave"], "demostrada")}

    # La de clima no quedo vigilando NADA, en ningun tramo. Tambien es a prueba de
    # carreras: la fuente es propia de esta transaccion, ninguna otra corrida la
    # puede insertar.
    cursor.execute(
        "SELECT count(*) AS n FROM tramo_vigilancia WHERE source_id = %s",
        (fuente_clima,),
    )
    assert cursor.fetchone()["n"] == 0

    # La original del archivo, sobre la tabla entera. Se conserva pero como red
    # secundaria: sobrevive a la carrera de arriba porque las filas del scheduler
    # tampoco pueden traer fuentes de clima (mismo codigo, misma config limpia).
    # No convertirla en `==`: eso es lo que se rompe.
    cursor.execute(
        """
        SELECT DISTINCT s.clave
          FROM tramo_vigilancia v JOIN sources s ON s.id = v.source_id
        """
    )
    claves = {f["clave"] for f in cursor.fetchall()}
    assert not (claves & FUENTES_QUE_NO_MIRAN_LA_CALZADA)
    assert clave_clima not in claves

    assert resumen["tramos_observables"] <= resumen["tramos_totales"]
    assert resumen["tramos_observables"] >= 1
